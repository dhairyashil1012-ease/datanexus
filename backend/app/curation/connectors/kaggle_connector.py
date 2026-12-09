"""KaggleConnector — ports kaggle_downloader.py's KaggleDownloader into the
platform's DownloadConnector protocol.

Reused near-verbatim from the legacy script (already correct, proven logic):
- _recursive_unzip(): Zip-Slip-safe recursive extraction (member_path.resolve()
  prefix check, depth-capped at 4).
- _find_annotation(): 3-pattern annotation pairing (same-stem, sibling
  annotations/ dir, dataset-level COCO json).
- _make_id(): deterministic md5(slug + rel_path)[:16] id scheme, reused
  directly as Asset.source_item_id.

Refactored: no argparse/input()/sys.exit; credentials come from CredentialService
(scoped into os.environ for the call, since kagglehub/kaggle read env vars
globally with no per-call override); should_stop()/on_progress() wired into
the per-image walk loop so pause/cancel/resume work; kagglehub/kaggle calls
wrapped with retry/backoff instead of failing outright on a transient error.
"""

import hashlib
import logging
import os
import zipfile
from collections.abc import Iterator
from pathlib import Path

from app.curation.connectors.archive_handler import LazyZipExtractor, is_archive, safe_extract_archive
from app.curation.connectors.base import (
    DiscoveryPage,
    OnProgressFn,
    RawAssetDraft,
    ShouldStopFn,
    SourceItem,
    exclusive_cache_lock,
    register_connector,
)
from app.core.config import get_settings
from app.core.exceptions import CandidateWindowFull, FatalConnectorError, JobStopped, TransientConnectorError
from app.curation.domain.enums import SourceType

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tiff", ".tif"}

# Kaggle's own dataset tags for image/vision content — used to prioritize
# search results (see discover()'s docstring for why this matters for
# generic object-word queries like "hammer" or "axe").
_IMAGE_RELATED_TAGS = {"image", "computer vision", "object detection"}


def make_source_item_id(slug: str, rel_path: str) -> str:
    """Deterministic ID — ported verbatim from kaggle_downloader.py::_make_id()."""
    return hashlib.md5(f"{slug}/{rel_path}".encode()).hexdigest()[:16]


@register_connector(SourceType.KAGGLE)
class KaggleConnector:
    def __init__(self, min_resolution: tuple[int, int] = (64, 64)):
        self.min_w, self.min_h = min_resolution

    # -- Discovery -------------------------------------------------------------

    def discover(self, query: str, cursor: str | None, limit: int = 20) -> DiscoveryPage:
        """Search Kaggle for datasets matching the job's query. Falls back to
        an empty page (not fatal) if the `kaggle` package/credentials aren't
        available — a direct-slug job doesn't need discovery at all.

        Kaggle's dataset search matches literal text anywhere in a dataset's
        title/description, not just image datasets — a generic single-word
        query like "hammer" or "axe" ranks tabular/unrelated datasets (an
        IPL auction dataset, a virus-infection prediction dataset, etc.)
        right alongside the handful of real image datasets. With the
        platform's default of only 5 datasets per job (job.config["kaggle"]
        ["max_datasets"]), those unrelated hits can crowd out every actual
        image dataset, so the query appears to "not work." Results are
        stable-sorted so datasets Kaggle itself tags image/computer-vision/
        object-detection are tried first — untagged datasets are still kept
        (just after), since Kaggle's tagging is user-submitted and
        inconsistent (a real image dataset can lack the "image" tag).

        Note: `kaggle.api.authenticate()` calls the bare builtin `exit(1)`
        (i.e. raises SystemExit) when no credentials are configured, instead
        of raising a catchable exception — this is the `kaggle` package's own
        behavior (its `__init__.py` guards the same call with
        `except (Exception, SystemExit)`). Only catching `Exception` here
        would let that SystemExit propagate up through the Celery task and
        kill the whole worker process, taking every other in-flight job down
        with it — exactly the cross-source isolation failure the platform is
        supposed to prevent. Missing/invalid Kaggle credentials must degrade
        to "no results from this source," not a worker crash.
        """
        try:
            import kaggle as kaggle_pkg
        except ImportError:
            return DiscoveryPage(items=[], next_cursor=None, exhausted=True)

        # Synchronize KAGGLE_KEY and KAGGLE_API_TOKEN
        k_key = os.environ.get("KAGGLE_KEY")
        k_tok = os.environ.get("KAGGLE_API_TOKEN")
        if k_key and not k_tok:
            os.environ["KAGGLE_API_TOKEN"] = k_key
        elif k_tok and not k_key:
            os.environ["KAGGLE_KEY"] = k_tok

        try:
            kaggle_pkg.api.authenticate()
        except (Exception, SystemExit) as e:
            logger.warning(f"Kaggle search unavailable (missing/invalid credentials?): {e}")
            return DiscoveryPage(items=[], next_cursor=None, exhausted=True)

        raw = self._search_with_singular_fallback(kaggle_pkg, query)
        max_bytes = getattr(get_settings(), "kaggle_max_dataset_bytes", 5 * 1024 * 1024 * 1024)
        filtered_raw = []
        skipped_oversized = 0
        for ds in raw:
            total_bytes = getattr(ds, "totalBytes", None)
            if total_bytes and max_bytes and int(total_bytes) > max_bytes:
                skipped_oversized += 1
                continue
            filtered_raw.append(ds)
        if skipped_oversized:
            logger.info(
                f"Kaggle discovery skipped {skipped_oversized} oversized dataset(s) (> {max_bytes / (1024**3):.1f} GB)"
            )
        raw = sorted(
            filtered_raw,
            key=lambda ds: (
                not self._is_image_related(ds),
                not getattr(ds, "_from_vision_query", False),
                self._looks_tabular_slug(str(getattr(ds, "ref", ""))),
                int(getattr(ds, "totalBytes", 0) or 0),
            ),
        )

        items = []
        for ds in raw[:limit]:
            slug = str(ds.ref)
            license_name = str(getattr(ds, "licenseName", "Unknown"))
            items.append(
                SourceItem(
                    source_type=SourceType.KAGGLE,
                    external_ref={"slug": slug},
                    license_hint=license_name,
                    dataset_identifier=slug,
                )
            )
        return DiscoveryPage(items=items, next_cursor=None, exhausted=True)

    @staticmethod
    def _is_image_related(ds) -> bool:
        return any(getattr(t, "ref", None) in _IMAGE_RELATED_TAGS for t in (getattr(ds, "tags", None) or []))

    @staticmethod
    def _looks_tabular_slug(ref: str) -> bool:
        lowered = ref.lower()
        return any(tok in lowered for tok in ("csv", "shows", "movies", "reviews", "price", "prices", "sales", "tweets"))

    @staticmethod
    def _search_with_singular_fallback(kaggle_pkg, query: str) -> list:
        """Kaggle's dataset search matches literally rather than stemmed —
        e.g. "red shirts" returns 0 datasets while "red shirt" returns 11 for
        the exact same underlying content. Retry once with a naive
        singularized form of the last word before giving up, so a plural
        user query doesn't silently starve this source of every candidate."""
        try:
            raw = kaggle_pkg.api.dataset_list(search=query, file_type="all") or []
        except Exception as e:
            logger.warning(f"Kaggle search failed for {query!r}: {e}")
            raw = []

        # Also query "<query> image dataset" / "<query> object detection" so generic terms
        # like "TV" or "phone" don't get crowded out by CSV/tabular spreadsheets.
        seen_refs = {str(getattr(d, "ref", "")) for d in raw}
        extra_hits: list = []
        for suffix in ("images", "object detection"):
            if suffix in query.lower():
                continue
            try:
                sub = kaggle_pkg.api.dataset_list(search=f"{query} {suffix}", file_type="all") or []
                for d in sub:
                    ref = str(getattr(d, "ref", ""))
                    if ref and ref not in seen_refs:
                        seen_refs.add(ref)
                        try:
                            setattr(d, "_from_vision_query", True)
                        except Exception:
                            pass
                        extra_hits.append(d)
            except Exception:
                pass
        if extra_hits:
            raw = [*extra_hits, *raw]

        if raw:
            return raw

        words = query.split()
        if not words or not words[-1].lower().endswith("s") or len(words[-1]) <= 1:
            return raw

        singular_query = " ".join([*words[:-1], words[-1][:-1]])
        try:
            fallback_raw = kaggle_pkg.api.dataset_list(search=singular_query, file_type="all")
        except Exception as e:
            logger.warning(f"Kaggle fallback search failed for {singular_query!r}: {e}")
            return raw
        if fallback_raw:
            logger.info(
                f"Kaggle: 0 results for {query!r}, found {len(fallback_raw)} for singularized {singular_query!r}"
            )
        return fallback_raw

    # -- Download ----------------------------------------------------------------

    def fetch(
        self,
        item: SourceItem,
        workdir: Path,
        checkpoint: dict,
        should_stop: ShouldStopFn,
        on_progress: OnProgressFn,
        admit_candidate=None,
    ) -> Iterator[RawAssetDraft]:
        settings = get_settings()
        shared_kaggle_cache = settings.work_root / "_shared_cache" / "kaggle"
        shared_kaggle_cache.mkdir(parents=True, exist_ok=True)
        os.environ["KAGGLEHUB_CACHE"] = str(shared_kaggle_cache)
        os.environ["KAGGLEHUB_CACHE_DIR"] = str(shared_kaggle_cache)

        slug = item.external_ref["slug"]
        license_name = item.license_hint or "Unknown"
        logger.info(f"Downloading Kaggle dataset: {slug}")

        if should_stop():
            raise JobStopped(f"should_stop() signalled before Kaggle download started for {slug}")

        dataset_url = f"https://www.kaggle.com/datasets/{slug}"
        cached_path = self._download_dataset_archive(slug, shared_kaggle_cache)

        walk_index = checkpoint.get("walk_index", 0) if checkpoint else 0
        batch_size = getattr(settings, "kaggle_lazy_batch_size", 50)

        # Prefer lazy batch-by-batch ZIP streaming when .zip archives are present
        zip_files = sorted(
            f for f in cached_path.rglob("*")
            if f.is_file() and f.suffix.lower() == ".zip"
        )
        if zip_files:
            yield from self._stream_zips_lazily(
                zip_files=zip_files,
                scratch_root=workdir / f"lazy_zip_{slug.replace('/', '_')}",
                slug=slug,
                dataset_url=dataset_url,
                license_name=license_name,
                start_index=walk_index,
                batch_size=batch_size,
                should_stop=should_stop,
                on_progress=on_progress,
                admit_candidate=admit_candidate,
            )
            return

        # Fallback for already-extracted directories or non-zip archives
        self._recursive_unzip(cached_path)
        yield from self._walk_and_yield(
            cached_path, slug, dataset_url, license_name, walk_index, should_stop, on_progress,
            admit_candidate=admit_candidate,
        )

    def _download_dataset_archive(self, slug: str, shared_kaggle_cache: Path) -> Path:
        """Download dataset keeping .zip intact when possible (`unzip=False`),
        falling back to `kagglehub.dataset_download()`. Uses an exclusive per-slug
        lock so concurrent workers never download or read a half-written archive."""
        zip_cache_dir = shared_kaggle_cache / "archives" / slug.replace("/", "__")
        existing_zips = [z for z in zip_cache_dir.glob("*.zip") if z.stat().st_size > 0] if zip_cache_dir.exists() else []
        if existing_zips:
            return zip_cache_dir

        lock_dir = shared_kaggle_cache / "locks"
        lock_dir.mkdir(parents=True, exist_ok=True)
        lock_path = lock_dir / f"{slug.replace('/', '__')}.lock"
        with exclusive_cache_lock(lock_path):
            existing_zips = [z for z in zip_cache_dir.glob("*.zip") if z.stat().st_size > 0] if zip_cache_dir.exists() else []
            if existing_zips:
                return zip_cache_dir

            try:
                import kaggle as kaggle_pkg

                k_key = os.environ.get("KAGGLE_KEY")
                k_tok = os.environ.get("KAGGLE_API_TOKEN")
                if k_key and not k_tok:
                    os.environ["KAGGLE_API_TOKEN"] = k_key
                elif k_tok and not k_key:
                    os.environ["KAGGLE_KEY"] = k_tok

                kaggle_pkg.api.authenticate()
                zip_cache_dir.mkdir(parents=True, exist_ok=True)
                kaggle_pkg.api.dataset_download_files(slug, path=str(zip_cache_dir), unzip=False, quiet=True)
                if any(zip_cache_dir.rglob("*.zip")):
                    return zip_cache_dir
            except (Exception, SystemExit) as e:
                logger.debug(f"Kaggle API unzip=False unavailable for {slug}, falling back to kagglehub: {e}")

            import kagglehub

            try:
                return Path(kagglehub.dataset_download(slug))
            except Exception as e:
                raise self._classify_error(e, slug)

    def _stream_zips_lazily(
        self,
        zip_files: list[Path],
        scratch_root: Path,
        slug: str,
        dataset_url: str,
        license_name: str,
        start_index: int,
        batch_size: int,
        should_stop: ShouldStopFn,
        on_progress: OnProgressFn,
        admit_candidate=None,
    ) -> Iterator[RawAssetDraft]:
        """Producer-consumer lazy extraction across one or more .zip archives."""
        import zipfile
        from PIL import Image

        global_idx = 0
        for zpath in zip_files:
            if not zipfile.is_zipfile(zpath):
                logger.warning(f"[KAGGLE] Removing corrupt/non-zip archive {zpath} for {slug}")
                zpath.unlink(missing_ok=True)
                continue
            try:
                extractor = LazyZipExtractor(zpath, scratch_root / zpath.stem, interleave_folders=True)
                total_in_zip = extractor.total_images
            except zipfile.BadZipFile:
                logger.warning(f"[KAGGLE] BadZipFile on {zpath} for {slug}; removing corrupt cache file")
                zpath.unlink(missing_ok=True)
                continue

            # Skip entire zip if start_index is past it
            if start_index >= global_idx + total_in_zip:
                global_idx += total_in_zip
                continue

            local_start = max(0, start_index - global_idx)
            for local_idx, src_img, ann_path, rel_posix in extractor.iter_images(
                start_index=local_start,
                batch_size=batch_size,
            ):
                cur_idx = global_idx + local_idx
                if should_stop():
                    on_progress({"checkpoint": {"walk_index": cur_idx}})
                    raise JobStopped("should_stop() signalled during lazy Kaggle ZIP stream")

                try:
                    with Image.open(src_img) as img:
                        img.verify()
                    with Image.open(src_img) as img:
                        w, h = img.size
                    if w < self.min_w or h < self.min_h:
                        continue
                except Exception as e:
                    logger.debug(f"Skipping corrupt or unreadable image {src_img}: {e}")
                    continue

                source_item_id = make_source_item_id(slug, rel_posix)
                admission = None
                if admit_candidate is not None:
                    admission = admit_candidate(source_item_id)
                    raw_status = getattr(admission, "status", "")
                    status = str(getattr(raw_status, "value", raw_status)).upper()
                    if status == "DUPLICATE":
                        on_progress({"checkpoint": {"walk_index": cur_idx + 1}})
                        continue
                    if status == "WINDOW_FULL":
                        on_progress({"checkpoint": {"walk_index": cur_idx}})
                        raise CandidateWindowFull(
                            getattr(admission, "window_id", None),
                            getattr(admission, "window_index", None),
                            cur_idx,
                        )
                    if status == "INACTIVE":
                        raise JobStopped(f"Candidate admission closed for {source_item_id}")
                    if status != "ADMITTED":
                        continue

                metadata = {"original_path": rel_posix}
                if admission is not None:
                    metadata["candidate_reservation_id"] = str(admission.reservation_id)
                    metadata["candidate_window_id"] = str(admission.window_id)
                    metadata["candidate_window_index"] = int(admission.window_index)

                draft = RawAssetDraft(
                    source_item_id=source_item_id,
                    source_url=dataset_url,
                    dataset_identifier=slug,
                    license=license_name,
                    local_tmp_path=src_img,
                    original_name=src_img.name,
                    annotation_tmp_path=ann_path,
                    annotation_format=self._guess_annotation_format(ann_path),
                    width=w,
                    height=h,
                    metadata=metadata,
                )
                on_progress({"checkpoint": {"walk_index": cur_idx + 1}, "downloaded": 1})
                yield draft

            global_idx += total_in_zip

    # -- Ported verbatim from kaggle_downloader.py --------------------------------

    def _recursive_unzip(self, directory: Path, depth: int = 0):
        if depth > 4:
            return
        for file_path in list(directory.rglob("*")):
            if file_path.is_file() and is_archive(file_path):
                extract_dir = file_path.parent / file_path.stem
                if extract_dir.exists():
                    file_path.unlink(missing_ok=True)
                    continue
                logger.info(f"  Extracting archive: {file_path.name}")
                try:
                    safe_extract_archive(file_path, extract_dir, remove_archive=True, max_depth=4)
                except Exception as e:
                    logger.error(f"  Archive extraction error {file_path.name}: {e}")

    def _walk_and_yield(
        self,
        root: Path,
        slug: str,
        dataset_url: str,
        license_name: str,
        start_index: int,
        should_stop: ShouldStopFn,
        on_progress: OnProgressFn,
        admit_candidate=None,
    ) -> Iterator[RawAssetDraft]:
        from PIL import Image

        image_files = sorted(
            f for f in root.rglob("*")
            if f.is_file() and f.suffix.lower() in IMAGE_EXTENSIONS and not f.name.startswith(".")
        )
        logger.info(f"  Found {len(image_files)} image file(s) in dataset")

        for i, src_img in enumerate(image_files):
            if i < start_index:
                continue
            if should_stop():
                on_progress({"checkpoint": {"walk_index": i}})
                raise JobStopped("should_stop() signalled during Kaggle walk")

            try:
                with Image.open(src_img) as img:
                    img.verify()
                with Image.open(src_img) as img:
                    w, h = img.size
                if w < self.min_w or h < self.min_h:
                    continue
            except Exception as e:
                logger.debug(f"Skipping corrupt or unreadable image {src_img}: {e}")
                continue

            rel_path = src_img.relative_to(root)
            source_item_id = make_source_item_id(slug, str(rel_path))

            admission = None
            if admit_candidate is not None:
                admission = admit_candidate(source_item_id)
                raw_status = getattr(admission, "status", "")
                status = str(getattr(raw_status, "value", raw_status)).upper()
                if status == "DUPLICATE":
                    on_progress({"checkpoint": {"walk_index": i + 1}})
                    continue
                if status == "WINDOW_FULL":
                    on_progress({"checkpoint": {"walk_index": i}})
                    raise CandidateWindowFull(
                        getattr(admission, "window_id", None),
                        getattr(admission, "window_index", None),
                        i,
                    )
                if status == "INACTIVE":
                    raise JobStopped(f"Candidate admission closed for {source_item_id}")
                if status != "ADMITTED":
                    continue

            ann_path = self._find_annotation(src_img, root)
            ann_fmt = self._guess_annotation_format(ann_path)
            classes: list[str] = []
            if ann_fmt == "yolo_txt" and ann_path is not None:
                from app.curation.services.format_conversion import load_yolo_class_names

                classes = (
                    load_yolo_class_names(ann_path.parent)
                    or load_yolo_class_names(ann_path.parent.parent)
                    or load_yolo_class_names(root)
                    or []
                )
            metadata = {"original_path": str(rel_path)}
            if admission is not None:
                metadata["candidate_reservation_id"] = str(admission.reservation_id)
                metadata["candidate_window_id"] = str(admission.window_id)
                metadata["candidate_window_index"] = int(admission.window_index)

            draft = RawAssetDraft(
                source_item_id=source_item_id,
                source_url=dataset_url,
                dataset_identifier=slug,
                license=license_name,
                local_tmp_path=src_img,
                original_name=src_img.name,
                annotation_tmp_path=ann_path,
                annotation_format=ann_fmt,
                width=w,
                height=h,
                classes=classes,
                metadata=metadata,
            )
            on_progress({"checkpoint": {"walk_index": i + 1}, "downloaded": 1})
            yield draft

    def _find_annotation(self, image_file: Path, root: Path) -> Path | None:
        stem = image_file.stem
        parent = image_file.parent

        for ext in (".xml", ".txt", ".json"):
            c = parent / f"{stem}{ext}"
            if c.exists():
                return c

        for ann_dir in ("annotations", "labels", "label", "annotation"):
            adir = parent.parent / ann_dir
            if adir.exists():
                for ext in (".xml", ".txt", ".json"):
                    c = adir / f"{stem}{ext}"
                    if c.exists():
                        return c

        for jname in ("annotations.json", "instances.json", "train.json", "val.json"):
            c = root / jname
            if c.exists():
                return c

        return None

    @staticmethod
    def _guess_annotation_format(ann_path: Path | None) -> str | None:
        if ann_path is None:
            return None
        suffix = ann_path.suffix.lower()
        if suffix == ".txt":
            return "yolo_txt"
        if suffix == ".xml":
            return "voc_xml"
        if suffix == ".json":
            return "coco_json"
        return None

    @staticmethod
    def _classify_error(e: Exception, slug: str) -> Exception:
        msg = str(e).lower()
        if "403" in msg or "401" in msg:
            return FatalConnectorError(
                f"Kaggle dataset '{slug}' requires accepting dataset rules on kaggle.com "
                f"before API access is allowed (403/401 from Kaggle API): {e}"
            )
        if "404" in msg or "not found" in msg:
            return FatalConnectorError(f"Kaggle dataset '{slug}' not found (404): {e}")
        return TransientConnectorError(f"Kaggle download failed for '{slug}': {e}")
