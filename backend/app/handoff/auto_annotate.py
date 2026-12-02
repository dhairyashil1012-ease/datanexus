"""Automatic Annotation and Catalog Synchronization Pipeline.

Bridges collected curation assets into annotation datasets:
1. Materializes accepted images to dataset storage.
2. Extracts and standardizes existing source bounding boxes (e.g. Roboflow).
3. Executes Meta SAM 3 (SAM 3.1) vision model inference on GPU for unlabelled images.
4. Generates both XAnyLabeling JSON sidecars and YOLO-format TXT label files.
5. Populates annotation.dataset_directories and annotation.dataset_files.
6. Sets dataset catalog_state to READY and links project_id.
"""

import json
import logging
import hashlib
from pathlib import Path
from typing import Dict, Any, Optional, List
from uuid import UUID

import cv2
import numpy as np
from PIL import Image

from app.curation.db.session import SessionLocal
from app.curation.db.models.asset import Asset
from app.curation.db.models.job import Job
from app.curation.storage import asset_files
from app.curation.filtering.sam3_filter import Sam3Verifier
from app.annotation.models import Dataset, DatasetDirectory, DatasetFile
from app.project.models import Project, AiPrediction, AnnotationReview

import re

logger = logging.getLogger(__name__)


def _materialize_with_fallback(nas_path: str, asset_obj=None) -> Path:
    if not nas_path:
        raise FileNotFoundError("Empty NAS path")
    try:
        return Path(asset_files.materialize(nas_path))
    except Exception as exc:
        if "/batch_" in nas_path or "/window_" in nas_path:
            alt_path = re.sub(r"/batch_\d+/window_\d+/images/", "/images/", nas_path)
            alt_path = re.sub(r"/batch_\d+/window_\d+/annotations/", "/annotations/", alt_path)
            if alt_path != nas_path:
                try:
                    p = Path(asset_files.materialize(alt_path))
                    if asset_obj is not None:
                        if "/images/" in alt_path:
                            asset_obj.nas_path = alt_path
                        elif "/annotations/" in alt_path:
                            asset_obj.annotation_nas_path = alt_path
                    return p
                except Exception:
                    pass
        raise exc


def run_auto_annotate_pipeline(job_id_str: str, dataset_id: int) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        job_uuid = UUID(job_id_str)
        job = db.query(Job).filter(Job.id == job_uuid).first()
        dataset = db.query(Dataset).filter(Dataset.id == dataset_id).first()

        if not job or not dataset:
            raise ValueError(f"Job {job_id_str} or Dataset {dataset_id} not found")

        # Resolve task type and AI thresholds from parent project (defaults to OBJECT_DETECTION)
        task_type = "OBJECT_DETECTION"
        conf_threshold = 0.30
        proj = None
        if job.project_id:
            proj = db.query(Project).filter(Project.id == job.project_id).first()
            if proj:
                if proj.task_type:
                    task_type = proj.task_type.upper().strip()
                sam3_cfg = (proj.ai_config or {}).get("sam3", {})
                if isinstance(sam3_cfg, dict) and sam3_cfg.get("confidence_threshold") is not None:
                    try:
                        conf_threshold = float(sam3_cfg["confidence_threshold"])
                    except (TypeError, ValueError):
                        pass

        seg_tasks = ("SEGMENTATION", "INSTANCE_SEGMENTATION", "SEMANTIC_SEGMENTATION")

        concept_prompt = job.query or "object"
        logger.info(
            f"Auto-annotating Job '{job.name}' -> Dataset '{dataset.name}' "
            f"with concept '{concept_prompt}' and task_type '{task_type}'"
        )

        target_roots = [
            Path("/data/datasets") / dataset.name,
            Path("/tmp/nas_annotation_mock/data/datasets") / dataset.name,
        ]
        for tr in target_roots:
            (tr / "images").mkdir(parents=True, exist_ok=True)
            (tr / "labels").mkdir(parents=True, exist_ok=True)

        assets = (
            db.query(Asset)
            .filter(
                Asset.job_id == job_uuid,
                Asset.status.in_(["completed", "nas_verified", "ready_for_upload", "relevance_passed"]),
            )
            .order_by(Asset.discovered_at.asc())
            .all()
        )

        logger.info(f"Processing {len(assets)} completed assets for Dataset {dataset.id}")

        verifier: Optional[Sam3Verifier] = None
        source_label_count = 0
        sam3_count = 0

        for a in assets:
            local_img_path = _materialize_with_fallback(a.nas_path, asset_obj=a)
            img_bytes = local_img_path.read_bytes()
            img_size = len(img_bytes)

            with Image.open(local_img_path) as pil_im:
                img_w, img_h = pil_im.size

            img_filename = f"{a.id}.jpg"
            for tr in target_roots:
                dst_img = tr / "images" / img_filename
                if not dst_img.exists() or dst_img.stat().st_size != img_size:
                    dst_img.write_bytes(img_bytes)

            label_lines: List[str] = []
            shapes: List[Dict[str, Any]] = []

            # 1. Check existing source annotations (e.g. from Roboflow / public datasets)
            if a.annotation_nas_path:
                try:
                    local_lbl_path = _materialize_with_fallback(a.annotation_nas_path, asset_obj=a)
                    raw_text = local_lbl_path.read_text(encoding="utf-8").strip()
                    source_label_count += 1
                    for line in raw_text.splitlines():
                        parts = line.strip().split()
                        if len(parts) >= 5:
                            cls_id = int(float(parts[0]))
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
                                    "label": concept_prompt,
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
                                    "label": concept_prompt,
                                    "score": 1.0,
                                    "points": pts,
                                    "group_id": None,
                                    "description": "Source text bounding region",
                                    "shape_type": "polygon",
                                    "flags": {"text": concept_prompt},
                                    "mask": None,
                                })
                            elif task_type in ("CLASSIFICATION", "IMAGE_CLASSIFICATION"):
                                label_lines.append(f"{cls_id}")
                                shapes.append({
                                    "label": concept_prompt,
                                    "score": 1.0,
                                    "points": [],
                                    "group_id": None,
                                    "description": "Source classification label",
                                    "shape_type": "classification",
                                    "flags": {"class": concept_prompt},
                                    "mask": None,
                                })
                            else:
                                # Default OBJECT_DETECTION standard rectangle
                                label_lines.append(f"{cls_id} {xc:.6f} {yc:.6f} {w:.6f} {h:.6f}")
                                shapes.append({
                                    "label": concept_prompt,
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

            # 2. SAM 3 auto-annotation if unlabelled
            if not label_lines:
                if verifier is None:
                    verifier = Sam3Verifier()
                sam3_count += 1
                with Image.open(local_img_path) as pil_im:
                    pil_rgb = pil_im.convert("RGB")
                    res = verifier.infer_concept(pil_rgb, concept_prompt)
                    scores = res.get("scores", np.array([]))
                    boxes = res.get("boxes")
                    masks = res.get("masks")
                    infer_size = res.get("image_size") or (img_w, img_h)
                    infer_w, infer_h = infer_size
                    scale_x = float(img_w) / float(infer_w) if infer_w else 1.0
                    scale_y = float(img_h) / float(infer_h) if infer_h else 1.0

                    if boxes is not None and len(scores) > 0:
                        boxes_np = boxes.detach().cpu().numpy()
                        masks_np = masks.detach().cpu().numpy() if masks is not None else None

                        for idx, (score, box) in enumerate(zip(scores, boxes_np)):
                            if score < conf_threshold:
                                continue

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
                                # Extract real contour from SAM 3 mask if available
                                if masks_np is not None and idx < len(masks_np):
                                    m = masks_np[idx]
                                    if m.ndim == 3:
                                        m = m[0]
                                    m_uint8 = (m > 0).astype(np.uint8)
                                    if m_uint8.shape != (img_h, img_w):
                                        m_uint8 = cv2.resize(m_uint8, (img_w, img_h), interpolation=cv2.INTER_NEAREST)
                                    contours, _ = cv2.findContours(m_uint8, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                                    if contours:
                                        largest_c = max(contours, key=cv2.contourArea)
                                        # Approximate polygon to reduce point count
                                        epsilon = 0.005 * cv2.arcLength(largest_c, True)
                                        approx = cv2.approxPolyDP(largest_c, epsilon, True)
                                        if len(approx) >= 3:
                                            polygon_pts = [[round(float(p[0][0]), 2), round(float(p[0][1]), 2)] for p in approx]

                                # Fallback to 4-point polygon if contour is empty
                                if not polygon_pts:
                                    polygon_pts = [
                                        [round(x0, 2), round(y0, 2)],
                                        [round(x1, 2), round(y0, 2)],
                                        [round(x1, 2), round(y1, 2)],
                                        [round(x0, 2), round(y1, 2)],
                                    ]

                                # YOLO Segmentation format: class x1 y1 x2 y2 ... (normalized 0-1)
                                norm_poly_coords = []
                                for pt in polygon_pts:
                                    norm_poly_coords.append(f"{pt[0] / img_w:.6f}")
                                    norm_poly_coords.append(f"{pt[1] / img_h:.6f}")

                                label_lines.append(f"0 " + " ".join(norm_poly_coords))
                                shapes.append({
                                    "label": concept_prompt,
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
                                label_lines.append(f"0 {xc:.6f} {yc:.6f} {w_norm:.6f} {h_norm:.6f} {concept_prompt}")
                                shapes.append({
                                    "label": concept_prompt,
                                    "score": round(float(score), 4),
                                    "points": pts,
                                    "group_id": None,
                                    "description": f"OCR text region (score: {score:.2f})",
                                    "shape_type": "polygon",
                                    "flags": {"auto_annotated": True, "text": concept_prompt},
                                    "mask": None,
                                })

                            # --- CLASSIFICATION TASK ---
                            elif task_type in ("CLASSIFICATION", "IMAGE_CLASSIFICATION"):
                                if "0" not in label_lines:
                                    label_lines.append("0")
                                    shapes.append({
                                        "label": concept_prompt,
                                        "score": round(float(score), 4),
                                        "points": [],
                                        "group_id": None,
                                        "description": f"Classification class tag (score: {score:.2f})",
                                        "shape_type": "classification",
                                        "flags": {"auto_annotated": True, "class": concept_prompt},
                                        "mask": None,
                                    })

                            # --- OBJECT DETECTION (DEFAULT) ---
                            else:
                                label_lines.append(f"0 {xc:.6f} {yc:.6f} {w_norm:.6f} {h_norm:.6f}")
                                shapes.append({
                                    "label": concept_prompt,
                                    "score": round(float(score), 4),
                                    "points": [[round(x0, 2), round(y0, 2)], [round(x1, 2), round(y1, 2)]],
                                    "group_id": None,
                                    "description": f"SAM 3 auto-annotated (score: {score:.2f})",
                                    "shape_type": "rectangle",
                                    "flags": {"auto_annotated": True, "task_type": "object_detection"},
                                    "mask": None,
                                })

                            # Persist durable canonical prediction in curation.ai_predictions
                            try:
                                pred = AiPrediction(
                                    project_id=job.project_id,
                                    job_id=job.id,
                                    asset_id=a.id,
                                    model_name="sam3.1_multiplex",
                                    class_id=0,
                                    class_name=concept_prompt,
                                    confidence=round(float(score), 4),
                                    image_width=img_w,
                                    image_height=img_h,
                                    bbox_xyxy=[round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)],
                                    mask_polygon=polygon_pts if task_type in seg_tasks else None,
                                    segmentation_format="polygon" if task_type in seg_tasks else "bbox",
                                    status="pending_review",
                                    prediction_metadata={"task_type": task_type, "score": float(score)},
                                )
                                db.add(pred)
                            except Exception as pred_err:
                                logger.warning(f"Error persisting AiPrediction for {a.id}: {pred_err}")

            # 3. Write XAnyLabeling JSON and standard label files
            xany_json = {
                "version": "0.4.0",
                "flags": {"task_type": task_type},
                "shapes": shapes,
                "imagePath": img_filename,
                "imageData": None,
                "imageHeight": img_h,
                "imageWidth": img_w,
            }
            json_bytes = json.dumps(xany_json, indent=2).encode("utf-8")
            txt_bytes = ("\n".join(label_lines) + "\n").encode("utf-8") if label_lines else b""

            lbl_filename = f"{a.id}.txt"
            json_filename = f"{a.id}.json"
            for tr in target_roots:
                (tr / "images" / json_filename).write_bytes(json_bytes)
                (tr / "labels" / lbl_filename).write_bytes(txt_bytes)

            # Upload generated annotation to remote NAS alongside images if asset is on NAS
            if a.nas_path and (str(a.nas_path).startswith("nas://") or asset_files.is_remote(str(a.nas_path))):
                try:
                    from app.curation.services.nas_config_service import get_active_storage_params
                    from app.curation.connectors.nas.base import open_client
                    params = get_active_storage_params()
                    with open_client(params) as client:
                        remote_img = str(a.nas_path)[6:] if str(a.nas_path).startswith("nas://") else str(a.nas_path)
                        remote_ann_txt = remote_img.replace("/images/", "/annotations/").rsplit(".", 1)[0] + ".txt"
                        remote_ann_json = remote_img.replace("/images/", "/annotations/").rsplit(".", 1)[0] + ".json"
                        txt_path = target_roots[0] / "labels" / lbl_filename
                        json_path = target_roots[0] / "images" / json_filename
                        if txt_path.exists():
                            client.upload(txt_path, remote_ann_txt)
                            a.annotation_nas_path = asset_files.make_remote_path(remote_ann_txt)
                        if json_path.exists():
                            client.upload(json_path, remote_ann_json)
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

                    pred = AiPrediction(
                        project_id=job.project_id,
                        job_id=job.id,
                        asset_id=a.id,
                        model_name="sam3.1_multiplex",
                        class_name=shp.get("label", concept_prompt),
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
            direct_image_count=len(assets),
            direct_json_count=len(assets),
            direct_txt_count=0,
            direct_other_count=0,
            recursive_image_count=len(assets),
            recursive_json_count=len(assets),
            recursive_txt_count=0,
            recursive_other_count=0,
        )
        dir_labels = DatasetDirectory(
            dataset_id=dataset.id,
            normalized_path="labels",
            parent_path=None,
            direct_image_count=0,
            direct_json_count=0,
            direct_txt_count=len(assets),
            direct_other_count=0,
            recursive_image_count=0,
            recursive_json_count=0,
            recursive_txt_count=len(assets),
            recursive_other_count=0,
        )
        db.add(dir_images)
        db.add(dir_labels)
        db.flush()

        db_files = []
        for a in assets:
            img_filename = f"{a.id}.jpg"
            img_p = Path("/data/datasets") / dataset.name / "images" / img_filename
            sz = img_p.stat().st_size if img_p.exists() else 0

            db_files.append(
                DatasetFile(
                    dataset_id=dataset.id,
                    normalized_path=f"images/{img_filename}",
                    basename=img_filename,
                    extension=".jpg",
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

            lbl_filename = f"{a.id}.txt"
            lbl_p = Path("/data/datasets") / dataset.name / "labels" / lbl_filename
            lbl_sz = lbl_p.stat().st_size if lbl_p.exists() else 0
            db_files.append(
                DatasetFile(
                    dataset_id=dataset.id,
                    normalized_path=f"labels/{lbl_filename}",
                    basename=lbl_filename,
                    extension=".txt",
                    category="TXT",
                    size=lbl_sz,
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

        logger.info(f"Auto-annotation pipeline finished: {len(db_files)} files created for Dataset {dataset.id}")
        return {
            "status": "ok",
            "dataset_id": dataset.id,
            "total_assets": len(assets),
            "source_labels": source_label_count,
            "sam3_inferred": sam3_count,
            "total_files": len(db_files),
        }
    finally:
        db.close()
