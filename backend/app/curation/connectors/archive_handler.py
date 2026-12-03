"""Archive handling and extraction utility for all data connectors.

Provides safe, recursive extraction of archives (.zip, .tar, .tar.gz, .tgz,
.tar.bz2, .tbz2, .tar.xz, .txz, .gz) with Zip-Slip/Tar-Slip protection,
disk-space preservation, corrupt-file tolerance, and recursive discovery
of valid images across deeply nested directories (train, test, valid, etc.).
"""

from __future__ import annotations

import logging
import os
import shutil
import tarfile
import zipfile
from collections.abc import Iterator
from pathlib import Path

from PIL import Image

logger = logging.getLogger(__name__)

SUPPORTED_IMAGE_EXTENSIONS = frozenset(
    {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tiff", ".tif"}
)

ARCHIVE_EXTENSIONS = frozenset(
    {
        ".zip",
        ".tar",
        ".tar.gz",
        ".tgz",
        ".tar.bz2",
        ".tbz2",
        ".tar.xz",
        ".txz",
        ".gz",
        ".bz2",
        ".xz",
    }
)

# Archive magic byte signatures
MAGIC_ZIP = b"PK\x03\x04"
MAGIC_GZIP = b"\x1f\x8b"
MAGIC_BZIP2 = b"BZh"
MAGIC_XZ = b"\xfd7zXZ\x00"


def is_archive(path: Path) -> bool:
    """Returns True if path points to a supported archive file by extension or magic bytes."""
    if not path.is_file():
        return False

    name_lower = path.name.lower()
    for ext in ARCHIVE_EXTENSIONS:
        if name_lower.endswith(ext):
            return True

    # Check magic bytes for archives that may have missing or generic extensions
    try:
        with open(path, "rb") as f:
            header = f.read(8)
            if header.startswith(MAGIC_ZIP) or header.startswith(MAGIC_GZIP) or header.startswith(MAGIC_BZIP2) or header.startswith(MAGIC_XZ):
                return True
            if len(header) >= 2 and header[:2] == b"\x1f\x8b":
                return True
            # Check for POSIX tar magic 'ustar' at offset 257
            f.seek(257)
            if f.read(5) == b"ustar":
                return True
    except Exception:
        pass

    return False


def is_safe_path(target_dir: Path, path: Path) -> bool:
    """Ensures that extracting path does not escape target_dir (Zip-Slip/Tar-Slip protection)."""
    try:
        target_abs = target_dir.resolve()
        dest_abs = path.resolve()
        return dest_abs == target_abs or target_abs in dest_abs.parents
    except Exception:
        return False


def safe_extract_archive(
    archive_path: Path,
    target_dir: Path | None = None,
    *,
    remove_archive: bool = False,
    max_depth: int = 5,
    current_depth: int = 0,
) -> Path:
    """Safely extracts a ZIP or TAR archive into target_dir.

    Features:
    - Zip-Slip and Tar-Slip protection preventing extraction outside target_dir.
    - Recursive unpacking of nested archives up to max_depth.
    - Graceful handling of corrupted/truncated archives.
    - Optional automatic removal of source archive to preserve disk space.
    """
    if target_dir is None:
        target_dir = archive_path.parent / f"{archive_path.stem}_extracted"

    target_dir.mkdir(parents=True, exist_ok=True)

    extracted_any = False

    # 1. Try ZIP extraction
    if zipfile.is_zipfile(archive_path):
        try:
            with zipfile.ZipFile(archive_path, "r") as zf:
                for member in zf.infolist():
                    # Skip macOS resource fork metadata
                    if member.filename.startswith("__MACOSX/") or "/__MACOSX/" in member.filename:
                        continue
                    if os.path.basename(member.filename).startswith("._"):
                        continue

                    dest = target_dir / member.filename
                    if not is_safe_path(target_dir, dest):
                        logger.warning(
                            f"[ARCHIVE] Blocked Zip-Slip attempt for {member.filename} in {archive_path.name}"
                        )
                        continue

                    zf.extract(member, target_dir)
            extracted_any = True
        except (zipfile.BadZipFile, EOFError) as e:
            logger.warning(f"[ARCHIVE] Corrupt or truncated ZIP file {archive_path.name}: {e}")
        except Exception as e:
            logger.error(f"[ARCHIVE] Failed to extract ZIP {archive_path.name}: {e}")

    # 2. Try TAR extraction (.tar, .tar.gz, .tgz, .tar.bz2, etc.)
    elif tarfile.is_tarfile(archive_path):
        try:
            with tarfile.open(archive_path, "r:*") as tf:
                for member in tf.getmembers():
                    if member.name.startswith("__MACOSX/") or "/__MACOSX/" in member.name:
                        continue
                    if os.path.basename(member.name).startswith("._"):
                        continue

                    dest = target_dir / member.name
                    if not is_safe_path(target_dir, dest):
                        logger.warning(
                            f"[ARCHIVE] Blocked Tar-Slip attempt for {member.name} in {archive_path.name}"
                        )
                        continue

                    # Extract single member safely
                    tf.extract(member, target_dir, filter="data" if hasattr(tarfile, "data_filter") else None)
            extracted_any = True
        except (tarfile.TarError, EOFError) as e:
            logger.warning(f"[ARCHIVE] Corrupt or truncated TAR file {archive_path.name}: {e}")
        except Exception as e:
            logger.error(f"[ARCHIVE] Failed to extract TAR {archive_path.name}: {e}")

    if extracted_any and remove_archive:
        try:
            archive_path.unlink(missing_ok=True)
            logger.debug(f"[ARCHIVE] Cleaned up extracted archive: {archive_path.name}")
        except Exception as e:
            logger.warning(f"[ARCHIVE] Could not remove archive {archive_path.name}: {e}")

    # 3. Recursively extract any nested archives discovered inside target_dir
    if current_depth < max_depth:
        for nested in list(target_dir.rglob("*")):
            if nested.is_file() and is_archive(nested) and nested != archive_path:
                nested_target = nested.parent / f"{nested.stem}_extracted"
                safe_extract_archive(
                    nested,
                    nested_target,
                    remove_archive=True,
                    max_depth=max_depth,
                    current_depth=current_depth + 1,
                )

    return target_dir


def discover_valid_images(
    root_dir: Path,
    min_resolution: tuple[int, int] = (64, 64),
    extract_archives_first: bool = True,
) -> Iterator[tuple[Path, int, int]]:
    """Recursively walks root_dir, extracting any archives found, and yields
    all valid, uncorrupted images with dimensions meeting min_resolution.

    Yields:
        (image_file_path, width, height)
    """
    if not root_dir.exists():
        return

    min_w, min_h = min_resolution

    if extract_archives_first:
        # Check if root_dir itself is an archive
        if root_dir.is_file() and is_archive(root_dir):
            extracted = safe_extract_archive(root_dir, remove_archive=False)
            yield from discover_valid_images(extracted, min_resolution, extract_archives_first=False)
            return

        # Extract any nested archives inside directory
        for arch in list(root_dir.rglob("*")):
            if arch.is_file() and is_archive(arch):
                safe_extract_archive(arch, remove_archive=True)

    for file_path in sorted(root_dir.rglob("*")):
        if not file_path.is_file():
            continue

        # Skip hidden files and macOS metadata
        if file_path.name.startswith(".") or file_path.name.startswith("._") or "__MACOSX" in file_path.parts:
            continue

        if file_path.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
            continue

        try:
            with Image.open(file_path) as img:
                img.verify()
            with Image.open(file_path) as img:
                w, h = img.size

            if w < min_w or h < min_h:
                continue

            yield file_path, w, h

        except Exception as e:
            logger.debug(f"[ARCHIVE DISCOVERY] Skipping invalid/corrupt image {file_path.name}: {e}")
            continue


class LazyZipExtractor:
    """Producer-consumer lazy ZIP extractor.

    Reads the ZIP central directory once without unpacking the archive,
    interleaves image members across folders for diversity, and extracts
    only one micro-batch (e.g. 50 images + matching annotations) at a time
    into a scratch directory, cleaning up after each item/batch.
    """

    def __init__(
        self,
        zip_path: Path,
        scratch_dir: Path,
        *,
        interleave_folders: bool = True,
    ):
        self.zip_path = Path(zip_path)
        self.scratch_dir = Path(scratch_dir)
        self.interleave_folders = interleave_folders
        self._image_members: list[zipfile.ZipInfo] = []
        self._member_by_path: dict[str, zipfile.ZipInfo] = {}
        self._nested_zips: list[zipfile.ZipInfo] = []
        self._indexed = False

    @staticmethod
    def _is_ignored(name: str) -> bool:
        if not name or name.endswith("/"):
            return True
        if name.startswith("__MACOSX/") or "/__MACOSX/" in name:
            return True
        base = os.path.basename(name)
        if base.startswith("._") or base.startswith("."):
            return True
        parts = Path(name).parts
        if ".." in parts or name.startswith("/") or name.startswith("\\"):
            return True
        return False

    def _ensure_indexed(self) -> None:
        if self._indexed:
            return
        with zipfile.ZipFile(self.zip_path, "r") as zf:
            raw_images: list[zipfile.ZipInfo] = []
            for info in zf.infolist():
                if info.is_dir() or self._is_ignored(info.filename):
                    continue
                norm = Path(info.filename).as_posix()
                self._member_by_path[norm] = info
                lower = norm.lower()
                if lower.endswith(".zip"):
                    self._nested_zips.append(info)
                elif Path(lower).suffix in SUPPORTED_IMAGE_EXTENSIONS:
                    raw_images.append(info)

        raw_images.sort(key=lambda m: m.filename)
        if self.interleave_folders and len(raw_images) > 1:
            from collections import deque

            buckets: dict[str, deque[zipfile.ZipInfo]] = {}
            for m in raw_images:
                parent = str(Path(m.filename).parent)
                buckets.setdefault(parent, deque()).append(m)
            ordered: list[zipfile.ZipInfo] = []
            keys = list(buckets.keys())
            while keys:
                next_keys = []
                for k in keys:
                    q = buckets[k]
                    if q:
                        ordered.append(q.popleft())
                    if q:
                        next_keys.append(k)
                keys = next_keys
            self._image_members = ordered
        else:
            self._image_members = raw_images
        self._indexed = True

    @property
    def total_images(self) -> int:
        self._ensure_indexed()
        return len(self._image_members)

    @property
    def nested_zip_names(self) -> list[str]:
        self._ensure_indexed()
        return [m.filename for m in self._nested_zips]

    def _find_annotation_member(self, img_rel_posix: str) -> zipfile.ZipInfo | None:
        p = Path(img_rel_posix)
        stem = p.stem
        parent = p.parent

        for ext in (".xml", ".txt", ".json"):
            cand = (parent / f"{stem}{ext}").as_posix()
            if cand in self._member_by_path:
                return self._member_by_path[cand]

        for ann_dir in ("annotations", "labels", "label", "annotation"):
            adir = parent.parent / ann_dir if parent != Path(".") else Path(ann_dir)
            for ext in (".xml", ".txt", ".json"):
                cand = (adir / f"{stem}{ext}").as_posix()
                if cand in self._member_by_path:
                    return self._member_by_path[cand]

        for jname in ("annotations.json", "instances.json", "train.json", "val.json"):
            if jname in self._member_by_path:
                return self._member_by_path[jname]

        return None

    def _extract_member(self, zf: zipfile.ZipFile, info: zipfile.ZipInfo, dest_root: Path) -> Path | None:
        dest_path = (dest_root / info.filename).resolve()
        if not is_safe_path(dest_root, dest_path):
            return None
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info, "r") as src, open(dest_path, "wb") as dst:
            shutil.copyfileobj(src, dst)
        return dest_path

    def iter_images(
        self,
        start_index: int = 0,
        batch_size: int = 50,
    ) -> Iterator[tuple[int, Path, Path | None, str]]:
        """Yields (index, extracted_img_path, extracted_ann_path, rel_path) in lazy micro-batches.

        Only `batch_size` items are extracted into scratch_dir at a time; each
        batch directory is removed once its items are consumed or if iteration
        stops early.
        """
        self._ensure_indexed()
        n = len(self._image_members)
        if start_index >= n:
            return

        step = max(1, batch_size)
        for batch_start in range(start_index, n, step):
            batch_end = min(n, batch_start + step)
            batch_dir = self.scratch_dir / f"batch_{batch_start}_{batch_end}"
            batch_dir.mkdir(parents=True, exist_ok=True)
            try:
                extracted_batch: list[tuple[int, Path, Path | None, str]] = []
                with zipfile.ZipFile(self.zip_path, "r") as zf:
                    for idx in range(batch_start, batch_end):
                        info = self._image_members[idx]
                        rel_posix = Path(info.filename).as_posix()
                        img_path = self._extract_member(zf, info, batch_dir)
                        if img_path is None:
                            continue
                        ann_info = self._find_annotation_member(rel_posix)
                        ann_path = self._extract_member(zf, ann_info, batch_dir) if ann_info else None
                        extracted_batch.append((idx, img_path, ann_path, rel_posix))

                for item in extracted_batch:
                    yield item
            finally:
                shutil.rmtree(batch_dir, ignore_errors=True)


