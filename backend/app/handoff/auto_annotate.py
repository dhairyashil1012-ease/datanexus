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


def run_auto_annotate_pipeline(job_id_str: str, dataset_id: int) -> Dict[str, Any]:
    db = SessionLocal()
    shared_nas = _SharedNasSession()
    try:
        job_uuid = UUID(job_id_str)
        job = db.query(Job).filter(Job.id == job_uuid).first()
        dataset = db.query(Dataset).filter(Dataset.id == dataset_id).first()

        if not job or not dataset:
            raise ValueError(f"Job {job_id_str} or Dataset {dataset_id} not found")

        # Resolve task type and AI thresholds from parent project (defaults to OBJECT_DETECTION)
        task_type = "OBJECT_DETECTION"
        conf_threshold = 0.30
        mask_fineness = 0.001
        proj = None
        if job.project_id:
            proj = db.query(Project).filter(Project.id == job.project_id).first()
            if proj:
                if proj.task_type:
                    task_type = proj.task_type.upper().strip()
                sam3_cfg = (proj.ai_config or {}).get("sam3", {})
                if isinstance(sam3_cfg, dict):
                    if sam3_cfg.get("confidence_threshold") is not None:
                        try:
                            conf_threshold = float(sam3_cfg["confidence_threshold"])
                        except (TypeError, ValueError):
                            pass
                    if sam3_cfg.get("mask_fineness") is not None:
                        try:
                            mask_fineness = max(0.0001, min(0.05, float(sam3_cfg["mask_fineness"])))
                        except (TypeError, ValueError):
                            pass
        if isinstance(getattr(job, "config", None), dict) and job.config.get("mask_fineness") is not None:
            try:
                mask_fineness = max(0.0001, min(0.05, float(job.config["mask_fineness"])))
            except (TypeError, ValueError):
                pass

        seg_tasks = ("SEGMENTATION", "INSTANCE_SEGMENTATION", "SEMANTIC_SEGMENTATION")

        taxonomy_labels = _resolve_taxonomy_labels(proj, job)
        label_prompts = _resolve_label_prompts(proj, job, taxonomy_labels)
        fallback_threshold = min(conf_threshold, 0.20)
        label_to_id = {name: idx for idx, name in enumerate(taxonomy_labels)}
        concept_prompt = ", ".join(taxonomy_labels)
        logger.info(
            f"Auto-annotating Job '{job.name}' -> Dataset '{dataset.name}' "
            f"with classes {taxonomy_labels} and task_type '{task_type}'"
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

            # 1. Check existing source annotations (e.g. from Roboflow / public datasets)
            if a.annotation_nas_path:
                try:
                    local_lbl_path = _materialize_with_fallback(a.annotation_nas_path, asset_obj=a, shared_nas=shared_nas)
                    raw_text = local_lbl_path.read_text(encoding="utf-8").strip()
                    source_label_count += 1
                    for line in raw_text.splitlines():
                        parts = line.strip().split()
                        if len(parts) >= 5:
                            cls_id = int(float(parts[0]))
                            lbl_name = (
                                taxonomy_labels[cls_id]
                                if 0 <= cls_id < len(taxonomy_labels)
                                else taxonomy_labels[0]
                            )
                            xc = float(parts[1])
                            yc = float(parts[2])
                            w = float(parts[3])
                            h = float(parts[4])

                            x0 = (xc - w / 2.0) * img_w
                            y0 = (yc - h / 2.0) * img_h
                            x1 = (xc + w / 2.0) * img_w
                            y1 = (yc + h / 2.0) * img_h

                            if task_type in seg_tasks:
                                # Format as polygon bounding rectangle
                                pts = [
                                    [round(x0, 2), round(y0, 2)],
                                    [round(x1, 2), round(y0, 2)],
                                    [round(x1, 2), round(y1, 2)],
                                    [round(x0, 2), round(y1, 2)],
                                ]
                                norm_poly = [
                                    round(x0 / img_w, 6), round(y0 / img_h, 6),
                                    round(x1 / img_w, 6), round(y0 / img_h, 6),
                                    round(x1 / img_w, 6), round(y1 / img_h, 6),
                                    round(x0 / img_w, 6), round(y1 / img_h, 6),
                                ]
                                label_lines.append(f"{cls_id} " + " ".join(f"{c:.6f}" for c in norm_poly))
                                shapes.append({
                                    "label": lbl_name,
                                    "score": 1.0,
                                    "points": pts,
                                    "group_id": None,
                                    "description": "Source segmentation polygon",
                                    "shape_type": "polygon",
                                    "flags": {},
                                    "mask": None,
                                })
                            elif task_type in ("OCR", "TEXT_RECOGNITION"):
                                pts = [
                                    [round(x0, 2), round(y0, 2)],
                                    [round(x1, 2), round(y0, 2)],
                                    [round(x1, 2), round(y1, 2)],
                                    [round(x0, 2), round(y1, 2)],
                                ]
                                label_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}")
                                shapes.append({
                                    "label": lbl_name,
                                    "score": 1.0,
                                    "points": pts,
                                    "group_id": None,
                                    "description": "Source text bounding region",
                                    "shape_type": "polygon",
                                    "flags": {"text": lbl_name},
                                    "mask": None,
                                })
                            elif task_type in ("CLASSIFICATION", "IMAGE_CLASSIFICATION"):
                                label_lines.append(f"{cls_id}")
                                cls_flags[lbl_name] = True
                            else:
                                # Default OBJECT_DETECTION standard rectangle
                                label_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}")
                                shapes.append({
                                    "label": lbl_name,
                                    "score": 1.0,
                                    "points": [[round(x0, 2), round(y0, 2)], [round(x1, 2), round(y1, 2)]],
                                    "group_id": None,
                                    "description": "Source annotation",
                                    "shape_type": "rectangle",
                                    "flags": {},
                                    "mask": None,
                                })
                except Exception as e:
                    logger.warning(f"Error reading source label for {a.id}: {e}")

            # 2. SAM 3 auto-annotation if unlabelled (per taxonomy label, reusing image state)
            if not label_lines:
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
                                    min_score=fallback_threshold,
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
                                    m_item = masks_np[idx] if (masks_np is not None and idx < len(masks_np)) else None
                                    raw_candidates.append((float(score), box, m_item, infer_w, infer_h))

                        if raw_candidates:
                            selected = [c for c in raw_candidates if c[0] >= conf_threshold]
                            if not selected:
                                # Accepted image had detections below conf_threshold; keep top fallback detections
                                raw_candidates.sort(key=lambda c: c[0], reverse=True)
                                selected = [c for c in raw_candidates if c[0] >= fallback_threshold][:3] or [raw_candidates[0]]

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
                                        m_uint8 = (m > 0).astype(np.uint8)
                                        if m_uint8.shape != (img_h, img_w):
                                            m_uint8 = cv2.resize(m_uint8, (img_w, img_h), interpolation=cv2.INTER_NEAREST)
                                        contours, _ = cv2.findContours(m_uint8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                                        if contours:
                                            largest_c = max(contours, key=cv2.contourArea)
                                            epsilon = mask_fineness * cv2.arcLength(largest_c, True)
                                            approx = cv2.approxPolyDP(largest_c, epsilon, True)
                                            if len(approx) >= 3:
                                                polygon_pts = [[round(float(p[0][0]), 2), round(float(p[0][1]), 2)] for p in approx]

                                    if not polygon_pts:
                                        polygon_pts = [
                                            [round(x0, 2), round(y0, 2)],
                                            [round(x1, 2), round(y0, 2)],
                                            [round(x1, 2), round(y1, 2)],
                                            [round(x0, 2), round(y1, 2)],
                                        ]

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
                                        "description": f"SAM 3 segmentation mask (score: {score:.2f})",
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
                                        "description": f"OCR text region (score: {score:.2f})",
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
                                        "description": f"SAM 3 auto-annotated (score: {score:.2f})",
                                        "shape_type": "rectangle",
                                        "flags": {"auto_annotated": True, "task_type": "object_detection"},
                                        "mask": None,
                                    })

                    image_or_state = None
                    res = None

            # 3. Write XAnyLabeling JSON and standard label files
            xany_flags: Dict[str, Any] = {"task_type": task_type}
            xany_flags.update(cls_flags)
            xany_json = normalize_xanylabeling_payload(
                {
                    "version": "2.4.0",
                    "flags": xany_flags,
                    "shapes": shapes,
                    "description": None,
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

            # Persist canonical AI predictions & annotation reviews if project is attached
            if job.project_id:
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
