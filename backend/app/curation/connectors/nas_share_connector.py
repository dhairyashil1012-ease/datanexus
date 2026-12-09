"""NasShareConnector — images that already live on the user's NAS, as a job source.

There are no labels to query, so discovery works like the other unlabelled
sources: files whose path or file name mentions the query come first (a folder
called "cars/" is a strong signal), then the rest of the share in a deterministic
pseudo-random order, and the relevance filter makes the final call on each image.

Only root-relative file paths ever leave this class in `external_ref` (it is stored
in Celery messages and task checkpoints). Credentials stay in the connection params
held in memory by the worker that built this connector."""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Iterator
from pathlib import Path

from app.curation.connectors.adaptive_frame_selector import (
    AdaptiveFrameConfig,
    AdaptiveFrameSelector,
)
from app.curation.connectors.base import (
    DiscoveryPage,
    OnProgressFn,
    RawAssetDraft,
    ShouldStopFn,
    SourceItem,
    register_connector,
)
from app.curation.connectors.nas.base import (
    IMAGE_EXTENSIONS,
    NasConnectionParams,
    NasNotFoundError,
    normalize_relpath,
    open_client,
)
from app.curation.connectors.query_terms import expand_terms, singularize
from app.core.exceptions import CandidateWindowFull, ConnectorError, FatalConnectorError, JobStopped, TransientConnectorError
from app.curation.domain.enums import SourceType

logger = logging.getLogger(__name__)

_SHARD_SIZE = 50
# Upper bound on files listed per discovery, so pointing a job at a share with
# millions of files cannot make discovery run for hours.
_MAX_SCAN_FILES = 200_000
VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v"}
_MAX_FRAMES_PER_VIDEO = 120


def _path_words(rel_path: str) -> set[str]:
    return {singularize(w) for w in re.split(r"[\s._/\\-]+", rel_path.lower()) if w}


@register_connector(SourceType.NAS_SHARE)
class NasShareConnector:
    def __init__(
        self,
        params: NasConnectionParams,
        min_resolution: tuple[int, int] = (64, 64),
        source_folder: str | None = None,
        video_fps: float = 1.0,
        max_frames_per_video: int = _MAX_FRAMES_PER_VIDEO,
        adaptive_config: AdaptiveFrameConfig | None = None,
    ):
        self.params = params
        self.min_w, self.min_h = min_resolution
        self.source_folder = source_folder
        self.video_fps = max(0.05, float(video_fps or 1.0))
        self.max_frames_per_video = max(1, int(max_frames_per_video or _MAX_FRAMES_PER_VIDEO))
        self.adaptive_config = adaptive_config or AdaptiveFrameConfig()
        self.last_video_stats: list[dict] = []

    @property
    def dataset_identifier(self) -> str:
        p = self.params
        return f"nas:{p.protocol}://{p.host or 'local'}/{p.share.strip('/')}"

    def discover(self, query: str, cursor: str | None, limit: int) -> DiscoveryPage:
        base = normalize_relpath(self.source_folder if self.source_folder is not None else self.params.base_path)
        scan_exts = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
        try:
            with open_client(self.params) as client:
                files = [f.path for f in client.walk(base, True, scan_exts, max_files=_MAX_SCAN_FILES)]
        except ConnectorError as e:
            return DiscoveryPage(items=[], next_cursor=None, exhausted=True, error_reason=self.params.redact(str(e)))

        # Filtered images are stored on this same NAS; never feed them back in as candidates.
        storage = normalize_relpath(self.params.storage_path)
        if storage and not (base == storage or base.startswith(storage + "/")):
            files = [p for p in files if not (p == storage or p.startswith(storage + "/"))]

        if not files:
            where = f"'{base}'" if base else "the NAS root"
            return DiscoveryPage(
                items=[], next_cursor=None, exhausted=True, error_reason=f"No images found in {where}"
            )

        terms = set(expand_terms(query))
        matched = sorted(p for p in files if terms and _path_words(p) & terms)
        matched_set = set(matched)
        # Hash order: deterministic (so top-up rounds re-derive the same list and
        # only extend it) but not biased toward whichever folder sorts first.
        rest = sorted((p for p in files if p not in matched_set), key=lambda p: hashlib.sha1(p.encode()).hexdigest())

        chosen_matched = matched[:limit]
        chosen_rest = rest[: max(0, limit - len(chosen_matched))]

        items: list[SourceItem] = []
        for group, unlabelled in ((chosen_matched, False), (chosen_rest, True)):
            for start in range(0, len(group), _SHARD_SIZE):
                items.append(
                    SourceItem(
                        source_type=SourceType.NAS_SHARE,
                        external_ref={"paths": group[start : start + _SHARD_SIZE], "unlabelled": unlabelled},
                        license_hint="user-provided",
                        dataset_identifier=self.dataset_identifier,
                    )
                )
        return DiscoveryPage(items=items, next_cursor=None, exhausted=True)

    def fetch(
        self,
        item: SourceItem,
        workdir: Path,
        checkpoint: dict,
        should_stop: ShouldStopFn,
        on_progress: OnProgressFn,
        admit_candidate=None,
    ) -> Iterator[RawAssetDraft]:
        from PIL import Image

        paths: list[str] = item.external_ref["paths"]
        unlabelled = bool(item.external_ref.get("unlabelled"))
        workdir.mkdir(parents=True, exist_ok=True)

        with open_client(self.params) as client:
            for i, rel in enumerate(paths):
                if i < checkpoint.get("index", 0):
                    continue
                if should_stop():
                    on_progress({"checkpoint": {"index": i}})
                    raise JobStopped("should_stop() signalled during NAS share shard walk")

                identity = f"{self.params.protocol}://{self.params.host}/{self.params.share.strip('/')}/{rel}"
                source_item_id = f"nas_{hashlib.sha1(identity.encode()).hexdigest()[:32]}"
                suffix = Path(rel).suffix.lower() or ".jpg"
                dest = workdir / f"{hashlib.sha1(rel.encode()).hexdigest()[:16]}{suffix}"

                if suffix in VIDEO_EXTENSIONS:
                    selector = AdaptiveFrameSelector(self.adaptive_config, video_path=rel)
                    try:
                        import cv2
                        client.download(rel, dest)
                        cap = cv2.VideoCapture(str(dest))
                        native_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
                        step = max(1, int(round(native_fps / self.video_fps)))
                        frame_idx = 0
                        saved_frames = 0
                        while cap.isOpened() and saved_frames < self.max_frames_per_video:
                            ret, frame = cap.read()
                            if not ret:
                                break
                            selector.stats.decoded_frames += 1
                            if frame_idx % step == 0:
                                h_f, w_f = frame.shape[:2]
                                if w_f >= self.min_w and h_f >= self.min_h:
                                    ts_s = round(float(frame_idx) / float(native_fps), 3)
                                    selected, changed_frac, sel_reason = selector.evaluate_candidate(frame, ts_s)
                                    if not selected:
                                        frame_idx += 1
                                        continue

                                    frame_source_id = f"{source_item_id}_f{frame_idx}"
                                    frame_admission = None
                                    if admit_candidate is not None:
                                        frame_admission = admit_candidate(frame_source_id)
                                        raw_st = getattr(frame_admission, "status", "")
                                        f_status = str(getattr(raw_st, "value", raw_st)).upper()
                                        if f_status == "DUPLICATE":
                                            frame_idx += 1
                                            continue
                                        if f_status == "WINDOW_FULL":
                                            on_progress({"checkpoint": {"index": i}})
                                            raise CandidateWindowFull(
                                                getattr(frame_admission, "window_id", None),
                                                getattr(frame_admission, "window_index", None),
                                                i,
                                            )
                                        if f_status == "INACTIVE":
                                            raise JobStopped(f"Candidate admission closed for {frame_source_id}")
                                        if f_status != "ADMITTED":
                                            frame_idx += 1
                                            continue

                                    frame_path = workdir / f"{dest.stem}_f{frame_idx}.jpg"
                                    cv2.imwrite(str(frame_path), frame)
                                    saved_frames += 1
                                    frame_meta = {
                                        "nas_path": rel,
                                        "matched_by": "vlm" if unlabelled else "path",
                                        "frame_index": frame_idx,
                                        "video_timestamp_s": ts_s,
                                        "selection_reason": sel_reason,
                                        "changed_fraction": round(changed_frac, 5),
                                    }
                                    if frame_admission is not None:
                                        frame_meta["candidate_reservation_id"] = str(frame_admission.reservation_id)
                                        frame_meta["candidate_window_id"] = str(frame_admission.window_id)
                                        frame_meta["candidate_window_index"] = int(frame_admission.window_index)
                                    on_progress({"downloaded": 1})
                                    yield RawAssetDraft(
                                        source_item_id=frame_source_id,
                                        source_url=f"nas://{self.params.host or 'local'}/{self.params.share.strip('/')}/{rel}",
                                        dataset_identifier=item.dataset_identifier,
                                        license=item.license_hint,
                                        local_tmp_path=frame_path,
                                        original_name=f"{Path(rel).stem}_f{frame_idx}.jpg",
                                        width=w_f,
                                        height=h_f,
                                        metadata=frame_meta,
                                    )
                                    frame_path.unlink(missing_ok=True)
                            frame_idx += 1
                        cap.release()
                    except (JobStopped, CandidateWindowFull):
                        raise
                    except NasNotFoundError:
                        logger.warning(f"NAS video missing during fetch: {rel}")
                    except Exception as vid_exc:
                        logger.warning(f"Failed extracting frames from NAS video {rel}: {vid_exc}")
                    finally:
                        dest.unlink(missing_ok=True)
                        stats_dict = selector.stats.to_dict()
                        self.last_video_stats.append(stats_dict)
                        logger.info(
                            f"[ADAPTIVE VIDEO] {rel}: decoded={stats_dict['decoded_frames']} "
                            f"candidates={stats_dict['candidate_frames']} selected={stats_dict['selected_frames']} "
                            f"skipped={stats_dict['skipped_frames']}"
                        )
                    on_progress({"checkpoint": {"index": i + 1}})
                    continue

                admission = None
                if admit_candidate is not None:
                    admission = admit_candidate(source_item_id)
                    raw_status = getattr(admission, "status", "")
                    status = str(getattr(raw_status, "value", raw_status)).upper()
                    if status == "DUPLICATE":
                        on_progress({"checkpoint": {"index": i + 1}})
                        continue
                    if status == "WINDOW_FULL":
                        on_progress({"checkpoint": {"index": i}})
                        raise CandidateWindowFull(
                            getattr(admission, "window_id", None),
                            getattr(admission, "window_index", None),
                            i,
                        )
                    if status == "INACTIVE":
                            raise JobStopped(f"Candidate admission closed for {source_item_id}")
                    if status != "ADMITTED":
                        continue
                try:
                    client.download(rel, dest)
                    with Image.open(dest) as img:
                        img.verify()
                    with Image.open(dest) as img:
                        w, h = img.size
                    if w < self.min_w or h < self.min_h:
                        dest.unlink(missing_ok=True)
                        if admission is not None and getattr(admission, "reservation_id", None):
                            from app.curation.services.candidate_reservation_service import mark_candidate_failed
                            mark_candidate_failed(admission.reservation_id)
                        on_progress({"rejected": 1})
                        continue
                except NasNotFoundError:
                    if admission is not None and getattr(admission, "reservation_id", None):
                        from app.curation.services.candidate_reservation_service import mark_candidate_failed
                        mark_candidate_failed(admission.reservation_id)
                    on_progress({"rejected": 1})
                    continue
                except TransientConnectorError:
                    dest.unlink(missing_ok=True)
                    raise
                except ConnectorError:
                    dest.unlink(missing_ok=True)
                    raise
                except Exception as e:
                    logger.warning(f"NAS image {rel} could not be read as an image: {e}")
                    dest.unlink(missing_ok=True)
                    if admission is not None and getattr(admission, "reservation_id", None):
                        from app.curation.services.candidate_reservation_service import mark_candidate_failed
                        mark_candidate_failed(admission.reservation_id)
                    on_progress({"rejected": 1})
                    continue

                metadata = {"nas_path": rel, "matched_by": "vlm" if unlabelled else "path"}
                if admission is not None:
                    metadata["candidate_reservation_id"] = str(admission.reservation_id)
                    metadata["candidate_window_id"] = str(admission.window_id)
                    metadata["candidate_window_index"] = int(admission.window_index)

                draft = RawAssetDraft(
                    source_item_id=source_item_id,
                    source_url=f"nas://{self.params.host or 'local'}/{self.params.share.strip('/')}/{rel}",
                    dataset_identifier=item.dataset_identifier,
                    license=item.license_hint,
                    local_tmp_path=dest,
                    original_name=Path(rel).name,
                    width=w,
                    height=h,
                    metadata=metadata,
                )
                on_progress({"checkpoint": {"index": i + 1}, "downloaded": 1})
                yield draft
                # The driver has promoted the file to staging by the time we resume,
                # so the temp copy is dead weight — free it now, not at end of task.
                dest.unlink(missing_ok=True)
