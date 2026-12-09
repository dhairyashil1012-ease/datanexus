"""Automatic Annotation and Catalog Synchronization Pipeline.

Bridges collected curation assets into annotation datasets:
1. Materializes accepted images to dataset storage.
2. Extracts and standardizes existing source bounding boxes (e.g. Roboflow).
3. Executes Meta SAM 3 (SAM 3.1) vision model inference on GPU for unlabelled images.
4. Generates both XAnyLabeling JSON sidecars and YOLO-format TXT label files.
5. Populates annotation.dataset_directories and annotation.dataset_files.
6. Sets dataset catalog_state to READY and links project_id.
"""

import io
import json
import logging
import hashlib
import posixpath
import tempfile
from pathlib import Path
from typing import Dict, Any, Optional, List
from uuid import UUID

import cv2
import numpy as np
from PIL import Image, ImageOps

from app.utils.xanylabeling_validator import (
    normalize_xanylabeling_payload,
    validate_batch,
    validate_pair,
)

from app.curation.db.session import SessionLocal
from app.curation.db.models.asset import Asset
from app.curation.db.models.job import Job
from app.curation.services.threshold_utils import resolve_auto_annotate_thresholds
from app.curation.storage import asset_files
from app.curation.filtering.sam3_filter import Sam3Verifier
from app.annotation.models import Dataset, DatasetDirectory, DatasetFile
from app.project.models import Project, AiPrediction, AnnotationReview

import re

logger = logging.getLogger(__name__)


class _SharedNasSession:
    """Reuses a single NAS client connection across all assets in an auto-annotate run
    so we don't open thousands of rapid SFTP handshakes (which triggers EOF during negotiation)."""

    def __init__(self):
        self._client = None

    def get_client(self):
        if self._client is not None:
            return self._client
        from app.curation.services.nas_config_service import get_active_storage_params
        from app.curation.connectors.nas.base import open_client

        params = get_active_storage_params()
        if params is None:
            return None
        client = open_client(params)
        client.connect()
        self._client = client
        return self._client

    def reset(self):
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None

    def download_to_cache(self, nas_path: str) -> Path:
        if not asset_files.is_remote(nas_path):
            return Path(nas_path)
        cached = asset_files._cache_file(nas_path)
        if cached.exists() and cached.stat().st_size > 0:
            return cached
        rel = asset_files.remote_rel(nas_path)
        import time
        last_exc = None
        for attempt in range(3):
            try:
                client = self.get_client()
                if client is None:
                    return Path(asset_files.materialize(nas_path))
                client.download(rel, cached)
                return cached
            except Exception as exc:
                last_exc = exc
                self.reset()
                if attempt < 2:
                    time.sleep(1.0 * (attempt + 1))
        raise last_exc  # type: ignore[misc]

    def upload_file(self, local_path: Path, remote_rel_path: str) -> None:
        import time
        last_exc = None
        for attempt in range(2):
            try:
                client = self.get_client()
                if client is None:
                    return
                client.upload(local_path, remote_rel_path)
                return
            except Exception as exc:
                last_exc = exc
                self.reset()
                if attempt == 0:
                    time.sleep(1.0)
        if last_exc is not None:
            raise last_exc


def _materialize_with_fallback(nas_path: str, asset_obj=None, shared_nas: Optional[_SharedNasSession] = None) -> Path:
    if not nas_path:
        raise FileNotFoundError("Empty NAS path")
    fetch_fn = shared_nas.download_to_cache if shared_nas is not None else asset_files.materialize
    try:
        return Path(fetch_fn(nas_path))
    except Exception as exc:
        if "/batch_" in nas_path or "/window_" in nas_path:
            alt_path = re.sub(r"/batch_\d+/window_\d+/images/", "/images/", nas_path)
            alt_path = re.sub(r"/batch_\d+/window_\d+/annotations/", "/annotations/", alt_path)
            if alt_path != nas_path:
                try:
                    p = Path(fetch_fn(alt_path))
                    if asset_obj is not None:
                        if "/images/" in alt_path:
                            asset_obj.nas_path = alt_path
                        elif "/annotations/" in alt_path:
                            asset_obj.annotation_nas_path = alt_path
                    return p
                except Exception:
                    pass
        raise exc


def _expand_prompt_terms(raw: str) -> List[str]:
    """Expand composite slugs like 'fire_&_smoke' into clean SAM 3 concept prompts."""
    from app.curation.filtering import query_expansion

    normalized = raw.replace("_", " ").strip()
    parts = [p.strip() for p in re.split(r"\s*(?:,|&|\band\b|\bor\b)\s*", normalized, flags=re.IGNORECASE) if p.strip()]
    expanded: List[str] = []
    for part in parts or [normalized]:
        derived = query_expansion.derive_classes(part)
        candidates = derived if derived else [part]
        for c in candidates:
            c_clean = c.strip()
            if c_clean and c_clean.lower() not in [e.lower() for e in expanded]:
                expanded.append(c_clean)
    return expanded or ([normalized] if normalized else [])


def _resolve_label_prompts(proj: Optional[Project], job: Job, taxonomy_labels: List[str]) -> Dict[str, List[str]]:
    """Map each taxonomy class name to clean SAM 3 search prompts."""
    prompt_map: Dict[str, List[str]] = {}
    taxonomy_items = (proj.label_taxonomy or []) if proj else []

    for label_name in taxonomy_labels:
        raw_prompts: List[str] = []
        for item in taxonomy_items:
            if isinstance(item, dict) and str(item.get("name", "")).strip() == label_name:
                for key in ("prompts", "synonyms"):
                    vals = item.get(key) or []
                    if isinstance(vals, list):
                        raw_prompts.extend(str(v).strip() for v in vals if v and str(v).strip())
                break
        if not raw_prompts:
            raw_prompts = [label_name]

        expanded: List[str] = []
        for rp in raw_prompts:
            for term in _expand_prompt_terms(rp):
                if term.lower() not in [e.lower() for e in expanded]:
                    expanded.append(term)

        # If project has a single combined label (e.g. 'fire_&_smoke') and job.query has
        # distinct subjects (e.g. 'Fire and Smoke'), include those too.
        if len(taxonomy_labels) == 1 and job.query:
            for term in _expand_prompt_terms(str(job.query)):
                if term.lower() not in [e.lower() for e in expanded]:
                    expanded.append(term)

        prompt_map[label_name] = expanded or [label_name]
    return prompt_map


def _resolve_taxonomy_labels(proj: Optional[Project], job: Job) -> List[str]:
    """Resolve ordered class names from project taxonomy/target_labels or job query."""
    labels: List[str] = []
    if proj:
        if proj.label_taxonomy:
            for item in proj.label_taxonomy:
                name = item.get("name") if isinstance(item, dict) else str(item)
                if name and name.strip() and name.strip() not in labels:
                    labels.append(name.strip())
        elif proj.target_labels:
            for item in proj.target_labels:
                if item and str(item).strip() and str(item).strip() not in labels:
                    labels.append(str(item).strip())
    if not labels and job.query:
        for part in str(job.query).split(","):
            p = part.strip()
            if p and p not in labels:
                labels.append(p)
    return labels or ["object"]


_SAFE_DATASET_ALIASES: Dict[str, tuple[str, ...]] = {
    "ball": (
        "sports ball", "soccer ball", "football", "basketball",
        "tennis ball", "volleyball", "baseball", "cricket ball", "golf ball",
    ),
    "airplane": ("aeroplane",),
    "aeroplane": ("airplane",),
    "motorcycle": ("motorbike",),
    "motorbike": ("motorcycle",),
    "tv": ("tvmonitor", "television"),
    "tvmonitor": ("tv", "television"),
    "couch": ("sofa",),
    "sofa": ("couch",),
    "potted plant": ("pottedplant",),
    "pottedplant": ("potted plant",),
    "dining table": ("diningtable",),
    "diningtable": ("dining table",),
    "person": ("pedestrian",),
    "pedestrian": ("person",),
}


def _norm_label(text: str) -> str:
    """Normalize a label string to lowercase single-spaced words."""
    cleaned = re.sub(r"[_/\-]+", " ", str(text or "").strip().lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _singular_phrase(norm_text: str) -> str:
    from app.curation.connectors.query_terms import singularize

    parts = norm_text.split()
    if not parts:
        return ""
    return " ".join([*parts[:-1], singularize(parts[-1])])


def _build_taxonomy_entries(
    proj: Optional[Project],
    taxonomy_labels: List[str],
) -> List[Dict[str, Any]]:
    """Build normalized match sets for every project taxonomy class."""
    taxonomy_items = (proj.label_taxonomy or []) if proj else []
    entries: List[Dict[str, Any]] = []

    for idx, name in enumerate(taxonomy_labels):
        raw_terms = [name]
        for item in taxonomy_items:
            if isinstance(item, dict) and str(item.get("name", "")).strip() == name:
                for key in ("synonyms", "prompts"):
                    vals = item.get(key) or []
                    if isinstance(vals, list):
                        raw_terms.extend(str(v).strip() for v in vals if v and str(v).strip())
                break

        aliases: set[str] = set()
        for term in raw_terms:
            norm = _norm_label(term)
            if not norm:
                continue
            aliases.add(norm)
            aliases.add(_singular_phrase(norm))
            for extra in _SAFE_DATASET_ALIASES.get(norm, ()) + _SAFE_DATASET_ALIASES.get(_singular_phrase(norm), ()):
                aliases.add(extra)
                aliases.add(_singular_phrase(extra))

        entries.append({"id": idx, "name": name, "aliases": aliases})
    return entries


def _map_source_class(
    raw_label: str,
    taxonomy_entries: List[Dict[str, Any]],
) -> Optional[tuple[int, str]]:
    """Strictly map a source annotation class name to a project taxonomy class.

    Returns (cls_id, taxonomy_name), or None if no project class matches.
    Never guesses or falls back to taxonomy_labels[0].
    """
    norm = _norm_label(raw_label)
    if not norm or norm.isdigit():
        return None
    sing = _singular_phrase(norm)
    for entry in taxonomy_entries:
        if norm in entry["aliases"] or sing in entry["aliases"]:
            return int(entry["id"]), str(entry["name"])
    return None


def _resolve_source_classes(asset_obj: Asset) -> List[str]:
    """Return usable non-numeric class names stored on an Asset, or [] if untrusted/absent."""
    src_type = getattr(asset_obj, "source_type", None)
    src_type_val = src_type.value if hasattr(src_type, "value") else str(src_type or "")
    # DAVIS annotations use video sequence names (e.g. 'kid-football', 'boxing-fisheye')
    # where unrelated foreground objects share the same sequence label.
    if src_type_val.lower() == "davis":
        return []

    raw_classes = list(getattr(asset_obj, "classes", None) or [])
    cleaned = [str(c).strip() for c in raw_classes if c is not None and str(c).strip()]
    if not cleaned:
        meta = getattr(asset_obj, "asset_metadata", None) or {}
        if isinstance(meta, dict) and isinstance(meta.get("source_labels"), list):
            cleaned = [str(c).strip() for c in meta["source_labels"] if c is not None and str(c).strip()]
    if not cleaned or all(c.isdigit() for c in cleaned):
        return []
    return cleaned


def _append_mapped_annotation(
    *,
    cls_id: int,
    lbl_name: str,
    img_w: int,
    img_h: int,
    task_type: str,
    seg_tasks: tuple[str, ...],
    label_lines: List[str],
    shapes: List[Dict[str, Any]],
    cls_flags: Dict[str, Any],
    polygon_pts: Optional[List[List[float]]] = None,
    bbox_xyxy: Optional[tuple[float, float, float, float]] = None,
) -> None:
    """Append a normalized annotation shape/line only when geometry matches the task contract."""
    if task_type in ("CLASSIFICATION", "IMAGE_CLASSIFICATION"):
        if str(cls_id) not in label_lines:
            label_lines.append(str(cls_id))
            cls_flags[lbl_name] = True
        return

    if task_type in seg_tasks:
        # Strict segmentation contract: require genuine polygon vertices (>=3), never convert bboxes.
        if not polygon_pts or len(polygon_pts) < 3:
            return
        clamped = [
            [round(max(0.0, min(float(img_w), float(px))), 2), round(max(0.0, min(float(img_h), float(py))), 2)]
            for px, py in polygon_pts
        ]
        norm_coords = []
        for px, py in clamped:
            norm_coords.append(f"{px / img_w:.6f}")
            norm_coords.append(f"{py / img_h:.6f}")
        label_lines.append(f"{cls_id} " + " ".join(norm_coords))
        shapes.append({
            "label": lbl_name,
            "score": 1.0,
            "points": clamped,
            "group_id": None,
            "shape_type": "polygon",
            "flags": {},
            "mask": None,
        })
        return

    if bbox_xyxy is None and polygon_pts and len(polygon_pts) >= 3:
        xs = [float(p[0]) for p in polygon_pts]
        ys = [float(p[1]) for p in polygon_pts]
        bbox_xyxy = (min(xs), min(ys), max(xs), max(ys))
    if bbox_xyxy is None:
        return

    x0, y0, x1, y1 = bbox_xyxy
    x0 = max(0.0, min(float(img_w), float(x0)))
    y0 = max(0.0, min(float(img_h), float(y0)))
    x1 = max(0.0, min(float(img_w), float(x1)))
    y1 = max(0.0, min(float(img_h), float(y1)))
    bw, bh = x1 - x0, y1 - y0
    if bw <= 1.0 or bh <= 1.0:
        return
    xc = (x0 + bw / 2.0) / img_w
    yc = (y0 + bh / 2.0) / img_h
    wn = bw / img_w
    hn = bh / img_h

    if task_type in ("OCR", "TEXT_RECOGNITION"):
        pts = [
            [round(x0, 2), round(y0, 2)],
            [round(x1, 2), round(y0, 2)],
            [round(x1, 2), round(y1, 2)],
            [round(x0, 2), round(y1, 2)],
        ]
        label_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {wn:.6f} {hn:.6f}")
        shapes.append({
            "label": lbl_name,
            "score": 1.0,
            "points": pts,
            "group_id": None,
            "shape_type": "polygon",
            "flags": {"text": lbl_name},
            "mask": None,
        })
    else:
        label_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {wn:.6f} {hn:.6f}")
        shapes.append({
            "label": lbl_name,
            "score": 1.0,
            "points": [[round(x0, 2), round(y0, 2)], [round(x1, 2), round(y1, 2)]],
            "group_id": None,
            "shape_type": "rectangle",
            "flags": {},
            "mask": None,
        })


def _extract_source_annotations(
    asset_obj: Asset,
    local_lbl_path: Path,
    img_w: int,
    img_h: int,
    task_type: str,
    seg_tasks: tuple[str, ...],
    taxonomy_entries: List[Dict[str, Any]],
) -> tuple[List[str], List[Dict[str, Any]], Dict[str, Any], bool]:
    """Extract and validate pre-existing source annotations mapped strictly to project taxonomy."""
    label_lines: List[str] = []
    shapes: List[Dict[str, Any]] = []
    cls_flags: Dict[str, Any] = {}

    src_type = getattr(asset_obj, "source_type", None)
    src_type_val = src_type.value if hasattr(src_type, "value") else str(src_type or "")
    if src_type_val.lower() == "davis":
        return label_lines, shapes, cls_flags, False

    raw_text = local_lbl_path.read_text(encoding="utf-8", errors="replace").strip()
    if not raw_text:
        return label_lines, shapes, cls_flags, False

    suffix = local_lbl_path.suffix.lower()
    ann_fmt = getattr(asset_obj, "annotation_format", None)
    ann_fmt_val = (ann_fmt.value if hasattr(ann_fmt, "value") else str(ann_fmt or "")).lower()

    # 1. JSON source (support COCO JSON; ignore previously auto-generated X-AnyLabeling JSON)
    if suffix == ".json" or raw_text.startswith("{"):
        try:
            payload = json.loads(raw_text)
        except Exception:
            return label_lines, shapes, cls_flags, False
        if isinstance(payload, dict) and "annotations" in payload and "categories" in payload:
            cat_map = {
                c.get("id"): str(c.get("name", ""))
                for c in (payload.get("categories") or [])
                if isinstance(c, dict)
            }
            for ann in payload.get("annotations") or []:
                if not isinstance(ann, dict):
                    continue
                raw_cat = cat_map.get(ann.get("category_id"), "")
                mapped = _map_source_class(raw_cat, taxonomy_entries)
                if mapped is None:
                    continue
                cls_id, lbl_name = mapped
                poly_pts: Optional[List[List[float]]] = None
                seg_data = ann.get("segmentation")
                if isinstance(seg_data, list) and seg_data:
                    best_poly = max((p for p in seg_data if isinstance(p, list)), key=len, default=[])
                    if len(best_poly) >= 6 and len(best_poly) % 2 == 0:
                        poly_pts = [
                            [float(best_poly[k]), float(best_poly[k + 1])]
                            for k in range(0, len(best_poly), 2)
                        ]
                bbox_xyxy = None
                raw_bbox = ann.get("bbox")
                if isinstance(raw_bbox, list) and len(raw_bbox) >= 4:
                    bx, by, bw, bh = (float(raw_bbox[0]), float(raw_bbox[1]), float(raw_bbox[2]), float(raw_bbox[3]))
                    bbox_xyxy = (bx, by, bx + bw, by + bh)
                _append_mapped_annotation(
                    cls_id=cls_id, lbl_name=lbl_name, img_w=img_w, img_h=img_h,
                    task_type=task_type, seg_tasks=seg_tasks,
                    label_lines=label_lines, shapes=shapes, cls_flags=cls_flags,
                    polygon_pts=poly_pts, bbox_xyxy=bbox_xyxy,
                )
        return label_lines, shapes, cls_flags, bool(label_lines or cls_flags)

    # 2. Pascal VOC XML source (bounding-box only; skipped automatically for seg_tasks)
    if suffix == ".xml" or ann_fmt_val == "voc_xml" or raw_text.startswith("<"):
        if task_type in seg_tasks:
            return label_lines, shapes, cls_flags, False
        try:
            from app.curation.services.format_conversion import parse_voc_xml

            _, _, boxes = parse_voc_xml(local_lbl_path)
            for box in boxes:
                mapped = _map_source_class(box.class_name, taxonomy_entries)
                if mapped is None:
                    continue
                cls_id, lbl_name = mapped
                _append_mapped_annotation(
                    cls_id=cls_id, lbl_name=lbl_name, img_w=img_w, img_h=img_h,
                    task_type=task_type, seg_tasks=seg_tasks,
                    label_lines=label_lines, shapes=shapes, cls_flags=cls_flags,
                    bbox_xyxy=(box.xmin, box.ymin, box.xmax, box.ymax),
                )
        except Exception:
            pass
        return label_lines, shapes, cls_flags, bool(label_lines or cls_flags)

    # 3. YOLO txt source (requires non-numeric Asset.classes mapping to avoid mislabeling)
    source_classes = _resolve_source_classes(asset_obj)
    if not source_classes:
        return label_lines, shapes, cls_flags, False

    for line in raw_text.splitlines():
        parts = line.strip().split()
        if len(parts) < 5:
            continue
        try:
            src_cls_idx = int(float(parts[0]))
        except (TypeError, ValueError):
            continue
        if not (0 <= src_cls_idx < len(source_classes)):
            continue
        mapped = _map_source_class(source_classes[src_cls_idx], taxonomy_entries)
        if mapped is None:
            continue
        cls_id, lbl_name = mapped

        # YOLO-seg polygon format: cls x1 y1 x2 y2 x3 y3 ... (>= 3 points => >= 7 tokens)
        if len(parts) >= 7 and (len(parts) - 1) % 2 == 0:
            try:
                coords = [float(v) for v in parts[1:]]
                poly_pts = [
                    [coords[k] * img_w, coords[k + 1] * img_h]
                    for k in range(0, len(coords), 2)
                ]
                _append_mapped_annotation(
                    cls_id=cls_id, lbl_name=lbl_name, img_w=img_w, img_h=img_h,
                    task_type=task_type, seg_tasks=seg_tasks,
                    label_lines=label_lines, shapes=shapes, cls_flags=cls_flags,
                    polygon_pts=poly_pts,
                )
            except (TypeError, ValueError):
                continue
        elif len(parts) == 5:
            # Box-only YOLO line: skip in segmentation tasks so SAM 3 produces real masks
            if task_type in seg_tasks:
                continue
            try:
                xc, yc, bw, bh = float(parts[1]), float(parts[2]), float(parts[3]), float(parts[4])
                x0 = (xc - bw / 2.0) * img_w
                y0 = (yc - bh / 2.0) * img_h
                x1 = (xc + bw / 2.0) * img_w
                y1 = (yc + bh / 2.0) * img_h
                _append_mapped_annotation(
                    cls_id=cls_id, lbl_name=lbl_name, img_w=img_w, img_h=img_h,
                    task_type=task_type, seg_tasks=seg_tasks,
                    label_lines=label_lines, shapes=shapes, cls_flags=cls_flags,
                    bbox_xyxy=(x0, y0, x1, y1),
                )
            except (TypeError, ValueError):
                continue

    return label_lines, shapes, cls_flags, bool(label_lines or cls_flags)


def run_auto_annotate_pipeline(job_id_str: str, dataset_id: int) -> Dict[str, Any]:
    db = SessionLocal()
    shared_nas = _SharedNasSession()
    try:
        job_uuid = UUID(job_id_str)
        job = db.query(Job).filter(Job.id == job_uuid).first()
        dataset = db.query(Dataset).filter(Dataset.id == dataset_id).first()

        if not job or not dataset:
            raise ValueError(f"Job {job_id_str} or Dataset {dataset_id} not found")

        # Resolve task type and AI thresholds from parent project & job config
        task_type = "OBJECT_DETECTION"
        proj = None
        if job.project_id:
            proj = db.query(Project).filter(Project.id == job.project_id).first()
            if proj and proj.task_type:
                task_type = proj.task_type.upper().strip()
        conf_threshold, mask_threshold, mask_fineness = resolve_auto_annotate_thresholds(
            getattr(job, "config", None),
            proj.ai_config if proj else None,
            default_conf=0.30,
            default_mask=0.50,
            default_fineness=0.001,
        )

        seg_tasks = ("SEGMENTATION", "INSTANCE_SEGMENTATION", "SEMANTIC_SEGMENTATION")

        taxonomy_labels = _resolve_taxonomy_labels(proj, job)
        taxonomy_entries = _build_taxonomy_entries(proj, taxonomy_labels)
        label_prompts = _resolve_label_prompts(proj, job, taxonomy_labels)
        label_to_id = {name: idx for idx, name in enumerate(taxonomy_labels)}
        concept_prompt = ", ".join(taxonomy_labels)
        logger.info(
            f"Auto-annotating Job '{job.name}' -> Dataset '{dataset.name}' "
            f"with classes {taxonomy_labels}, task_type '{task_type}', "
            f"conf_threshold={conf_threshold:.2f}, mask_threshold={mask_threshold:.2f}, mask_fineness={mask_fineness:.4f}"
        )

        target_roots = [
            Path("/data/datasets") / dataset.name,
            Path("/tmp/nas_annotation_mock/data/datasets") / dataset.name,
        ]
        classes_txt_bytes = ("\n".join(taxonomy_labels) + "\n").encode("utf-8")
        for tr in target_roots:
            (tr / "images").mkdir(parents=True, exist_ok=True)
            (tr / "classes.txt").write_bytes(classes_txt_bytes)
            (tr / "images" / "classes.txt").write_bytes(classes_txt_bytes)

        assets = (
            db.query(Asset)
            .filter(
                Asset.job_id == job_uuid,
                Asset.status.in_(["completed", "nas_verified", "ready_for_upload", "uploading", "relevance_passed"]),
            )
            .order_by(Asset.discovered_at.asc())
            .all()
        )

        logger.info(f"Processing {len(assets)} completed assets for Dataset {dataset.id}")

        verifier: Optional[Sam3Verifier] = None
        source_label_count = 0
        sam3_count = 0
        skipped_unreachable = 0
        processed_assets: List[Asset] = []
        asset_img_filenames: Dict[Any, str] = {}
        pair_validation_errors: List[Dict[str, Any]] = []
        _supported_exts = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
        _pil_format_map = {
            ".jpg": "JPEG",
            ".jpeg": "JPEG",
            ".png": "PNG",
            ".bmp": "BMP",
            ".webp": "WEBP",
        }

        for a in assets:
            local_cached_img = next(
                (
                    target_roots[0] / "images" / f"{a.id}{ext}"
                    for ext in _supported_exts
                    if (target_roots[0] / "images" / f"{a.id}{ext}").exists()
                    and (target_roots[0] / "images" / f"{a.id}{ext}").stat().st_size > 0
                ),
                None,
            )
            local_img_path = None
            if local_cached_img is not None:
                local_img_path = local_cached_img
            else:
                try:
                    local_img_path = _materialize_with_fallback(a.nas_path, asset_obj=a, shared_nas=shared_nas)
                except Exception as mat_err:
                    logger.warning(f"Skipping asset {a.id}: failed to materialize {a.nas_path}: {mat_err}")
                    skipped_unreachable += 1
                    continue

            nas_ext = Path(str(a.nas_path)).suffix.lower() if a.nas_path else ""
            src_ext = nas_ext if nas_ext in _supported_exts else local_img_path.suffix.lower()
            target_ext = src_ext if src_ext in _supported_exts else ".jpg"
            target_pil_fmt = _pil_format_map[target_ext]

            img_bytes = local_img_path.read_bytes()
            img_size = len(img_bytes)

            with Image.open(local_img_path) as pil_im:
                transposed = ImageOps.exif_transpose(pil_im)
                exif_rotated = transposed is not pil_im
                if exif_rotated:
                    pil_im = transposed
                pil_im.load()
                img_w, img_h = pil_im.size
                needs_reencode = (
                    pil_im.format != target_pil_fmt
                    or exif_rotated
                    or (target_pil_fmt in ("JPEG", "BMP") and pil_im.mode != "RGB")
                )
                if needs_reencode:
                    buf = io.BytesIO()
                    if target_pil_fmt in ("JPEG", "BMP"):
                        out_im = pil_im.convert("RGB")
                    elif pil_im.mode not in ("RGB", "RGBA", "L"):
                        out_im = pil_im.convert("RGBA")
                    else:
                        out_im = pil_im
                    save_kwargs = {"quality": 95} if target_pil_fmt in ("JPEG", "WEBP") else {}
                    out_im.save(buf, format=target_pil_fmt, **save_kwargs)
                    img_bytes = buf.getvalue()
                    img_size = len(img_bytes)

            img_filename = f"{a.id}{target_ext}"
            processed_assets.append(a)
            asset_img_filenames[a.id] = img_filename
            for tr in target_roots:
                dst_img = tr / "images" / img_filename
                if not dst_img.exists() or dst_img.stat().st_size != img_size:
                    dst_img.write_bytes(img_bytes)

            label_lines: List[str] = []
            shapes: List[Dict[str, Any]] = []
            cls_flags: Dict[str, Any] = {}

            # 1. Check existing source annotations (strictly class-mapped & polygon-checked)
            if a.annotation_nas_path:
                try:
                    local_lbl_path = _materialize_with_fallback(a.annotation_nas_path, asset_obj=a, shared_nas=shared_nas)
                    src_lines, src_shapes, src_flags, used_source = _extract_source_annotations(
                        a,
                        local_lbl_path,
                        img_w,
                        img_h,
                        task_type,
                        seg_tasks,
                        taxonomy_entries,
                    )
                    if used_source:
                        label_lines = src_lines
                        shapes = src_shapes
                        cls_flags = src_flags
                        source_label_count += 1
                except Exception as e:
                    logger.warning(f"Error reading source label for {a.id}: {e}")

            # 2. SAM 3 auto-annotation if unlabelled (per taxonomy label, reusing image state)
            if not label_lines and not cls_flags:
                if verifier is None:
                    verifier = Sam3Verifier()
                sam3_count += 1
                with Image.open(local_img_path) as pil_im:
                    pil_rgb = pil_im.convert("RGB")
                    image_or_state: Any = pil_rgb
                    if getattr(verifier, "_processor", None) is not None:
                        try:
                            image_or_state = verifier._processor.set_image(verifier._load_pil(pil_rgb))
                        except Exception:
                            image_or_state = pil_rgb

                    for cls_id, label_name in enumerate(taxonomy_labels):
                        prompts_for_label = label_prompts.get(label_name, [label_name])
                        raw_candidates: List[tuple[float, Any, Any, int, int]] = []

                        for prompt_text in prompts_for_label:
                            if isinstance(verifier, Sam3Verifier):
                                res = verifier.infer_concept(
                                    image_or_state,
                                    prompt_text,
                                    need_masks=(task_type in seg_tasks),
                                    min_score=conf_threshold,
                                    mask_threshold=mask_threshold,
                                )
                            else:
                                res = verifier.infer_concept(image_or_state, prompt_text)
                            if res.get("state") is not None:
                                image_or_state = res["state"]
                            scores = res.get("scores", np.array([]))
                            boxes = res.get("boxes")
                            masks = res.get("masks")
                            infer_size = res.get("image_size") or (img_w, img_h)
                            infer_w, infer_h = infer_size

                            if boxes is not None and len(scores) > 0:
                                boxes_np = boxes.detach().cpu().numpy() if hasattr(boxes, "detach") else np.asarray(boxes)
                                masks_np = (
                                    masks.detach().cpu().numpy()
                                    if (masks is not None and hasattr(masks, "detach"))
                                    else (np.asarray(masks) if masks is not None else None)
                                )
                                for idx, (score, box) in enumerate(zip(scores, boxes_np)):
                                    if float(score) < conf_threshold:
                                        continue
                                    m_item = masks_np[idx] if (masks_np is not None and idx < len(masks_np)) else None
                                    raw_candidates.append((float(score), box, m_item, infer_w, infer_h))

                        if raw_candidates:
                            selected = raw_candidates

                            for score, box, m_item, infer_w, infer_h in selected:
                                scale_x = float(img_w) / float(infer_w) if infer_w else 1.0
                                scale_y = float(img_h) / float(infer_h) if infer_h else 1.0

                                x0, y0, x1, y1 = box
                                x0 = max(0.0, min(float(img_w), float(x0) * scale_x))
                                y0 = max(0.0, min(float(img_h), float(y0) * scale_y))
                                x1 = max(0.0, min(float(img_w), float(x1) * scale_x))
                                y1 = max(0.0, min(float(img_h), float(y1) * scale_y))
                                bw = x1 - x0
                                bh = y1 - y0

                                if bw <= 2 or bh <= 2:
                                    continue

                                xc = (x0 + bw / 2.0) / img_w
                                yc = (y0 + bh / 2.0) / img_h
                                w_norm = bw / img_w
                                h_norm = bh / img_h

                                # --- SEGMENTATION / MASK TASK ---
                                if task_type in seg_tasks:
                                    polygon_pts: List[List[float]] = []
                                    if m_item is not None:
                                        m = m_item
                                        if m.ndim == 3:
                                            m = m[0]
                                        m_uint8 = (m > mask_threshold).astype(np.uint8) if m.dtype.kind == "f" else (m > 0).astype(np.uint8)
                                        if m_uint8.shape != (img_h, img_w):
                                            m_uint8 = cv2.resize(m_uint8, (img_w, img_h), interpolation=cv2.INTER_NEAREST)
                                        contours, _ = cv2.findContours(m_uint8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                                        if contours:
                                            largest_c = max(contours, key=cv2.contourArea)
                                            if cv2.contourArea(largest_c) > 1.0:
                                                epsilon = mask_fineness * cv2.arcLength(largest_c, True)
                                                approx = cv2.approxPolyDP(largest_c, epsilon, True)
                                                if len(approx) >= 3:
                                                    polygon_pts = [[round(float(p[0][0]), 2), round(float(p[0][1]), 2)] for p in approx]

                                    if not polygon_pts:
                                        # Never emit a 4-point bounding box disguised as a segmentation mask
                                        continue

                                    norm_poly_coords = []
                                    for pt in polygon_pts:
                                        norm_poly_coords.append(f"{pt[0] / img_w:.6f}")
                                        norm_poly_coords.append(f"{pt[1] / img_h:.6f}")

                                    label_lines.append(f"{cls_id} " + " ".join(norm_poly_coords))
                                    shapes.append({
                                        "label": label_name,
                                        "score": round(float(score), 4),
                                        "points": polygon_pts,
                                        "group_id": None,
                                        "shape_type": "polygon",
                                        "flags": {"auto_annotated": True, "task_type": "segmentation"},
                                        "mask": None,
                                    })

                                # --- OCR / TEXT RECOGNITION TASK ---
                                elif task_type in ("OCR", "TEXT_RECOGNITION"):
                                    pts = [
                                        [round(x0, 2), round(y0, 2)],
                                        [round(x1, 2), round(y0, 2)],
                                        [round(x1, 2), round(y1, 2)],
                                        [round(x0, 2), round(y1, 2)],
                                    ]
                                    label_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {w_norm:.6f} {h_norm:.6f} {label_name}")
                                    shapes.append({
                                        "label": label_name,
                                        "score": round(float(score), 4),
                                        "points": pts,
                                        "group_id": None,
                                        "shape_type": "polygon",
                                        "flags": {"auto_annotated": True, "text": label_name},
                                        "mask": None,
                                    })

                                # --- CLASSIFICATION TASK ---
                                elif task_type in ("CLASSIFICATION", "IMAGE_CLASSIFICATION"):
                                    if str(cls_id) not in label_lines:
                                        label_lines.append(str(cls_id))
                                        cls_flags[label_name] = True

                                # --- OBJECT DETECTION (DEFAULT) ---
                                else:
                                    label_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {w_norm:.6f} {h_norm:.6f}")
                                    shapes.append({
                                        "label": label_name,
                                        "score": round(float(score), 4),
                                        "points": [[round(x0, 2), round(y0, 2)], [round(x1, 2), round(y1, 2)]],
                                        "group_id": None,
                                        "shape_type": "rectangle",
                                        "flags": {"auto_annotated": True, "task_type": "object_detection"},
                                        "mask": None,
                                    })

                    image_or_state = None
                    res = None

            # 3. Write XAnyLabeling JSON and standard label files
            is_cls_task = task_type in ("CLASSIFICATION", "IMAGE_CLASSIFICATION")
            if (is_cls_task and not cls_flags and not shapes) or (not is_cls_task and not shapes):
                from app.curation.domain.enums import AssetStatus
                a.status = AssetStatus.RELEVANCE_REJECTED
                a.annotation_nas_path = None
                logger.info(f"[AUTO ANNOTATE] Rejected asset {a.id}: SAM 3.1 produced 0 valid detections/masks for {taxonomy_labels}")
                continue

            xany_flags: Dict[str, Any] = {"task_type": task_type}
            xany_flags.update(cls_flags)
            xany_json = normalize_xanylabeling_payload(
                {
                    "version": "2.4.0",
                    "flags": xany_flags,
                    "shapes": shapes,
                },
                relative_image_path=str(img_filename),
                width=int(img_w),
                height=int(img_h),
            )
            json_bytes = json.dumps(xany_json, indent=2, allow_nan=False).encode("utf-8")

            json_filename = f"{a.id}.json"
            for tr in target_roots:
                (tr / "images" / json_filename).write_bytes(json_bytes)

            pair_errs = validate_pair(
                target_roots[0] / "images" / img_filename,
                target_roots[0] / "images" / json_filename,
            )
            if pair_errs:
                logger.warning(f"Validation errors for {img_filename} / {json_filename}: {pair_errs}")
                for pe in pair_errs:
                    pair_validation_errors.append({
                        "image": img_filename,
                        "json": json_filename,
                        "error": pe,
                    })

            # Upload generated X-AnyLabeling JSON to remote NAS annotations/ if asset is on NAS
            if a.nas_path and (str(a.nas_path).startswith("nas://") or asset_files.is_remote(str(a.nas_path))):
                try:
                    remote_img = str(a.nas_path)[6:] if str(a.nas_path).startswith("nas://") else str(a.nas_path)
                    remote_ann_json = remote_img.replace("/images/", "/annotations/").rsplit(".", 1)[0] + ".json"
                    # Build NAS JSON referencing the exact relative path from annotations/ to images/
                    nas_rel_img_path = posixpath.relpath(remote_img, posixpath.dirname(remote_ann_json))
                    nas_xany_json = dict(xany_json)
                    nas_xany_json["imagePath"] = nas_rel_img_path
                    nas_json_bytes = json.dumps(nas_xany_json, indent=2, allow_nan=False).encode("utf-8")
                    with tempfile.NamedTemporaryFile(prefix="nas_xany_", suffix=".json", delete=False) as tmp_jf:
                        tmp_jf.write(nas_json_bytes)
                        tmp_json_path = Path(tmp_jf.name)
                    try:
                        shared_nas.upload_file(tmp_json_path, remote_ann_json)
                        a.annotation_nas_path = asset_files.make_remote_path(remote_ann_json)
                    finally:
                        tmp_json_path.unlink(missing_ok=True)
                except Exception as nas_err:
                    logger.warning(f"Could not upload annotation to NAS for asset {a.id}: {nas_err}")

            # Persist canonical AI predictions & annotation reviews (idempotent across re-runs)
            if job.project_id:
                db.query(AiPrediction).filter(
                    AiPrediction.project_id == job.project_id,
                    AiPrediction.asset_id == a.id,
                ).delete(synchronize_session=False)
                db.query(AnnotationReview).filter(
                    AnnotationReview.project_id == job.project_id,
                    AnnotationReview.asset_id == a.id,
                ).delete(synchronize_session=False)
                for shp in shapes:
                    pts = shp.get("points")
                    bbox = None
                    if shp.get("shape_type") == "rectangle" and pts and len(pts) == 2:
                        bbox = [pts[0][0], pts[0][1], pts[1][0], pts[1][1]]
                    elif pts and len(pts) >= 3:
                        xs = [p[0] for p in pts]
                        ys = [p[1] for p in pts]
                        bbox = [min(xs), min(ys), max(xs), max(ys)]

                    shp_label = shp.get("label", taxonomy_labels[0])
                    pred = AiPrediction(
                        project_id=job.project_id,
                        job_id=job.id,
                        asset_id=a.id,
                        model_name="sam3.1_multiplex",
                        class_id=label_to_id.get(shp_label, 0),
                        class_name=shp_label,
                        confidence=float(shp.get("score", 1.0)),
                        image_width=img_w,
                        image_height=img_h,
                        bbox_xyxy=bbox,
                        mask_polygon=pts if shp.get("shape_type") == "polygon" else None,
                        segmentation_format="polygon" if shp.get("shape_type") == "polygon" else "box",
                        status="pending_review",
                        prediction_metadata={"shape_type": shp.get("shape_type"), "flags": shp.get("flags", {})},
                    )
                    db.add(pred)

                rev = AnnotationReview(
                    project_id=job.project_id,
                    asset_id=a.id,
                    task_type=task_type,
                    annotation_data=xany_json,
                    review_status="PENDING",
                    revision_number=1,
                )
                db.add(rev)

        # 4. Synchronize database tables
        db.query(DatasetFile).filter(DatasetFile.dataset_id == dataset.id).delete(synchronize_session=False)
        db.query(DatasetDirectory).filter(DatasetDirectory.dataset_id == dataset.id).delete(synchronize_session=False)
        db.commit()

        dir_images = DatasetDirectory(
            dataset_id=dataset.id,
            normalized_path="images",
            parent_path=None,
            direct_image_count=len(processed_assets),
            direct_json_count=len(processed_assets),
            direct_txt_count=0,
            direct_other_count=0,
            recursive_image_count=len(processed_assets),
            recursive_json_count=len(processed_assets),
            recursive_txt_count=0,
            recursive_other_count=0,
        )
        db.add(dir_images)
        db.flush()

        db_files = []
        for a in processed_assets:
            img_filename = asset_img_filenames.get(a.id, f"{a.id}.jpg")
            img_ext = Path(img_filename).suffix.lower() or ".jpg"
            img_p = Path("/data/datasets") / dataset.name / "images" / img_filename
            sz = img_p.stat().st_size if img_p.exists() else 0

            db_files.append(
                DatasetFile(
                    dataset_id=dataset.id,
                    normalized_path=f"images/{img_filename}",
                    basename=img_filename,
                    extension=img_ext,
                    category="IMAGE",
                    size=sz,
                    file_state="ELIGIBLE",
                    fingerprint=a.checksum_sha256,
                    catalog_version="v1",
                )
            )

            json_filename = f"{a.id}.json"
            json_p = Path("/data/datasets") / dataset.name / "images" / json_filename
            json_sz = json_p.stat().st_size if json_p.exists() else 0
            db_files.append(
                DatasetFile(
                    dataset_id=dataset.id,
                    normalized_path=f"images/{json_filename}",
                    basename=json_filename,
                    extension=".json",
                    category="JSON",
                    size=json_sz,
                    file_state="ELIGIBLE",
                    fingerprint=None,
                    catalog_version="v1",
                )
            )

        db.bulk_save_objects(db_files)

        dataset.catalog_state = "READY"
        dataset.current_catalog_version = "v1"
        dataset.project_id = job.project_id
        db.commit()

        validation_report = validate_batch(
            target_roots[0] / "images",
            batch_id=dataset.name,
            require_non_empty=bool(processed_assets),
        )
        for tr in target_roots:
            try:
                (tr / "validation_report.json").write_text(
                    json.dumps(validation_report, indent=2),
                    encoding="utf-8",
                )
            except Exception as rep_err:
                logger.warning(f"Could not write validation_report.json to {tr}: {rep_err}")

        logger.info(
            f"Auto-annotation pipeline finished: {len(db_files)} files created for Dataset {dataset.id} "
            f"(validation={validation_report.get('status')})"
        )
        return {
            "status": "ok",
            "dataset_id": dataset.id,
            "total_assets": len(processed_assets),
            "skipped_unreachable": skipped_unreachable,
            "source_labels": source_label_count,
            "sam3_inferred": sam3_count,
            "total_files": len(db_files),
            "validation_status": validation_report.get("status"),
            "validation_report": validation_report,
        }
    finally:
        shared_nas.reset()
        db.close()


def annotate_single_image_with_sam3(
    verifier: Any,
    image_path: Path,
    *,
    task_type: str,
    taxonomy_labels: List[str],
    label_prompts: Dict[str, List[str]],
    conf_threshold: float,
    mask_threshold: float,
    mask_fineness: float,
    output_json_path: Optional[Path] = None,
    relative_image_path: Optional[str] = None,
    extra_flags: Optional[Dict[str, Any]] = None,
) -> tuple[bool, float, Optional[Dict[str, Any]]]:
    """Run SAM 3.1 once on an image to both verify relevance and build contract-compliant X-AnyLabeling JSON."""
    import torch
    from contextlib import nullcontext

    task_norm = str(task_type or "OBJECT_DETECTION").upper().strip()
    seg_tasks = {"SEGMENTATION", "INSTANCE_SEGMENTATION", "SEMANTIC_SEGMENTATION"}
    autocast_ctx = (
        torch.autocast("cuda", dtype=torch.bfloat16)
        if torch.cuda.is_available()
        else nullcontext()
    )

    with Image.open(image_path) as pil_im:
        pil_rgb = ImageOps.exif_transpose(pil_im).convert("RGB")
        img_w, img_h = pil_rgb.size

    shapes: List[Dict[str, Any]] = []
    cls_flags: Dict[str, Any] = {}
    max_score = 0.0

    with torch.inference_mode(), autocast_ctx:
        state = verifier._processor.set_image(verifier._load_pil(pil_rgb))
        for label_name in taxonomy_labels:
            prompts_for_label = label_prompts.get(label_name, [label_name])
            for prompt_text in prompts_for_label:
                res = verifier.infer_concept(
                    state,
                    prompt_text,
                    need_masks=(task_norm in seg_tasks),
                    min_score=conf_threshold,
                    mask_threshold=mask_threshold,
                )
                if res.get("state") is not None:
                    state = res["state"]
                scores = res.get("scores", np.array([]))
                boxes = res.get("boxes")
                masks = res.get("masks")
                infer_w, infer_h = res.get("image_size") or (img_w, img_h)
                if boxes is None or len(scores) == 0:
                    continue

                boxes_np = boxes.detach().cpu().numpy() if hasattr(boxes, "detach") else np.asarray(boxes)
                masks_np = (
                    masks.detach().cpu().numpy()
                    if (masks is not None and hasattr(masks, "detach"))
                    else (np.asarray(masks) if masks is not None else None)
                )
                scale_x = float(img_w) / float(infer_w) if infer_w else 1.0
                scale_y = float(img_h) / float(infer_h) if infer_h else 1.0

                for b_idx, (score, box) in enumerate(zip(scores, boxes_np)):
                    score_f = float(score)
                    if score_f > max_score:
                        max_score = score_f
                    if score_f < conf_threshold:
                        continue
                    x0, y0, x1, y1 = box
                    x0 = max(0.0, min(float(img_w), float(x0) * scale_x))
                    y0 = max(0.0, min(float(img_h), float(y0) * scale_y))
                    x1 = max(0.0, min(float(img_w), float(x1) * scale_x))
                    y1 = max(0.0, min(float(img_h), float(y1) * scale_y))
                    if (x1 - x0) <= 2 or (y1 - y0) <= 2:
                        continue

                    if task_norm in seg_tasks:
                        m_item = masks_np[b_idx] if (masks_np is not None and b_idx < len(masks_np)) else None
                        polygon_pts: List[List[float]] = []
                        if m_item is not None:
                            m = m_item[0] if m_item.ndim == 3 else m_item
                            m_uint8 = (m > mask_threshold).astype(np.uint8) if m.dtype.kind == "f" else (m > 0).astype(np.uint8)
                            if m_uint8.shape != (img_h, img_w):
                                m_uint8 = cv2.resize(m_uint8, (img_w, img_h), interpolation=cv2.INTER_NEAREST)
                            contours, _ = cv2.findContours(m_uint8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                            if contours:
                                largest_c = max(contours, key=cv2.contourArea)
                                if cv2.contourArea(largest_c) > 1.0:
                                    approx = cv2.approxPolyDP(largest_c, mask_fineness * cv2.arcLength(largest_c, True), True)
                                    if len(approx) >= 3:
                                        polygon_pts = [[round(float(p[0][0]), 2), round(float(p[0][1]), 2)] for p in approx]
                        if not polygon_pts:
                            continue
                        shapes.append({
                            "label": label_name,
                            "score": round(score_f, 4),
                            "points": polygon_pts,
                            "group_id": None,
                            "shape_type": "polygon",
                            "flags": {"auto_annotated": True, "task_type": "segmentation"},
                            "mask": None,
                        })
                    elif task_norm in ("OCR", "TEXT_RECOGNITION"):
                        shapes.append({
                            "label": label_name,
                            "score": round(score_f, 4),
                            "points": [
                                [round(x0, 2), round(y0, 2)],
                                [round(x1, 2), round(y0, 2)],
                                [round(x1, 2), round(y1, 2)],
                                [round(x0, 2), round(y1, 2)],
                            ],
                            "group_id": None,
                            "shape_type": "polygon",
                            "flags": {"auto_annotated": True, "text": label_name},
                            "mask": None,
                        })
                    elif task_norm in ("CLASSIFICATION", "IMAGE_CLASSIFICATION"):
                        cls_flags[label_name] = True
                    else:
                        shapes.append({
                            "label": label_name,
                            "score": round(score_f, 4),
                            "points": [[round(x0, 2), round(y0, 2)], [round(x1, 2), round(y1, 2)]],
                            "group_id": None,
                            "shape_type": "rectangle",
                            "flags": {"auto_annotated": True, "task_type": "object_detection"},
                            "mask": None,
                        })

    is_cls_task = task_norm in ("CLASSIFICATION", "IMAGE_CLASSIFICATION")
    if (is_cls_task and not cls_flags and not shapes) or (not is_cls_task and not shapes):
        return False, max_score, None

    xany_flags: Dict[str, Any] = {"task_type": task_norm}
    if isinstance(extra_flags, dict):
        xany_flags.update(extra_flags)
    xany_flags.update(cls_flags)
    rel_img = relative_image_path or image_path.name
    xany_json = normalize_xanylabeling_payload(
        {
            "version": "2.4.0",
            "flags": xany_flags,
            "shapes": shapes,
            "imagePath": rel_img,
            "imageData": None,
            "imageHeight": img_h,
            "imageWidth": img_w,
        },
        relative_image_path=rel_img,
        width=img_w,
        height=img_h,
    )
    if output_json_path is not None:
        output_json_path.parent.mkdir(parents=True, exist_ok=True)
        output_json_path.write_text(json.dumps(xany_json, indent=2), encoding="utf-8")

    return True, max_score, xany_json


def annotate_assets_locally(db: Any, job: Job, asset_ids: List[str]) -> int:
    """Generate contract-compliant X-AnyLabeling JSON files for staged local assets using SAM 3.1."""
    import torch
    from app.curation.domain.enums import AssetStatus
    from app.curation.filtering.sam3_filter import Sam3Verifier

    if not asset_ids:
        return 0

    proj = db.query(Project).filter(Project.id == job.project_id).first() if job.project_id else None
    raw_task_type = (
        (job.config.get("task_type") if isinstance(job.config, dict) else None)
        or (proj.task_type if proj else None)
        or "OBJECT_DETECTION"
    )
    task_type = str(raw_task_type).upper().strip()

    taxonomy_labels = _resolve_taxonomy_labels(proj, job)
    label_prompts = _resolve_label_prompts(proj, job, taxonomy_labels)
    conf_threshold, mask_threshold, mask_fineness = resolve_auto_annotate_thresholds(
        getattr(job, "config", None),
        proj.ai_config if proj else None,
    )

    asset_uuids = []
    for aid in asset_ids:
        try:
            asset_uuids.append(UUID(str(aid)))
        except Exception as exc:
            logger.warning(f"[AUTO ANNOTATE] Invalid asset UUID {aid!r}: {exc}")
    if not asset_uuids:
        return 0

    assets = db.query(Asset).filter(Asset.id.in_(asset_uuids)).all()
    if not assets:
        return 0

    verifier = Sam3Verifier(default_threshold=conf_threshold)

    generated = 0
    for idx_a, a in enumerate(assets):
        if not a.nas_path or str(a.nas_path).startswith("nas://"):
            continue
        img_path = Path(a.nas_path)
        if not img_path.is_file():
            continue
        if (
            a.annotation_nas_path
            and Path(a.annotation_nas_path).suffix.lower() == ".json"
            and Path(a.annotation_nas_path).is_file()
        ):
            continue

        try:
            ann_dir = (img_path.parent.parent / "annotations") if img_path.parent.name == "images" else (img_path.parent / "annotations")
            json_path = ann_dir / f"{a.id}.json"
            rel_img_path = f"../images/{img_path.name}" if img_path.parent.name == "images" else img_path.name

            ok, _, _ = annotate_single_image_with_sam3(
                verifier,
                img_path,
                task_type=task_type,
                taxonomy_labels=taxonomy_labels,
                label_prompts=label_prompts,
                conf_threshold=conf_threshold,
                mask_threshold=mask_threshold,
                mask_fineness=mask_fineness,
                output_json_path=json_path,
                relative_image_path=rel_img_path,
            )
            if not ok:
                a.status = AssetStatus.RELEVANCE_REJECTED
                a.annotation_nas_path = None
                logger.info(f"[AUTO ANNOTATE] Rejected asset {a.id}: SAM 3.1 produced 0 valid detections/masks for {taxonomy_labels}")
                continue

            a.annotation_nas_path = str(json_path)
            generated += 1

            if (idx_a + 1) % 50 == 0 and torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception as exc:
            logger.warning(f"[AUTO ANNOTATE] Failed generating JSON for asset {a.id}: {exc}")

    db.commit()
    return generated
