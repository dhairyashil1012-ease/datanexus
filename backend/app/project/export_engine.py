"""Unified Multi-Task Dataset Export Engine.

Supports all six project annotation contracts:
1. OBJECT_DETECTION (YOLO txt, COCO instances, Pascal VOC XML)
2. INSTANCE_SEGMENTATION (COCO instances polygon/RLE, YOLOv8-seg)
3. SEMANTIC_SEGMENTATION (Pixel-level PNG mask dataset + class mapping)
4. IMAGE_CLASSIFICATION (Directory per class + CSV/JSONL manifest)
5. OCR & TEXT_RECOGNITION (ICDAR text polygon format + transcriptions JSON)
6. KEYPOINT & POSE_ESTIMATION (COCO Keypoints format)
"""

import base64
import csv
import hashlib
import io
import json
import logging
import os
import shutil
import tempfile
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import zipfile

import numpy as np
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.annotation.models import (
    AnnotationSubmission,
    Assignment,
    AssignmentItem,
    Dataset,
    DatasetFile,
)
from app.curation.connectors.nas.base import open_client
from app.curation.db.models.asset import Asset
from app.curation.db.models.job import Job
from app.curation.services.nas_config_service import get_active_storage_params
from app.project.models import Project
from app.utils.xanylabeling_validator import (
    inspect_image_file,
    normalize_xanylabeling_payload,
    validate_batch,
)

logger = logging.getLogger(__name__)


def _compute_sha256(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


class ExportEngine:
    @classmethod
    def build_export(
        cls,
        db: Session,
        project_id: uuid.UUID,
        export_format: str,
        output_zip_path: Optional[Path] = None,
        train_split: float = 0.8,
    ) -> Dict[str, Any]:
        project = db.get(Project, project_id)
        if not project:
            raise ValueError(f"Project {project_id} not found")

        task_type = (project.task_type or "OBJECT_DETECTION").upper().strip()
        fmt = export_format.upper().strip()

        # Build class mapping
        class_registry: List[str] = []
        if project.label_taxonomy:
            for item in project.label_taxonomy:
                name = item.get("name") if isinstance(item, dict) else str(item)
                if name and name not in class_registry:
                    class_registry.append(name)
        elif project.target_labels:
            class_registry = list(project.target_labels)
        if not class_registry:
            class_registry = [project.name.lower()]

        # Collect images and annotations
        collected_items = cls._gather_project_data(db, project)
        if not collected_items:
            raise ValueError(f"No images found for project {project_id} to export")

        staging_dir = Path(tempfile.mkdtemp(prefix=f"export_{project.name}_"))
        validation_report: Optional[Dict[str, Any]] = None
        try:
            if fmt in ("XANYLABELING", "XANYLABELING_VERIFICATION", "VERIFICATION"):
                validation_report = cls._export_xanylabeling_verification(
                    collected_items,
                    class_registry,
                    staging_dir,
                    batch_id="batch_001",
                    task_type=task_type,
                )

            elif task_type in ("OBJECT_DETECTION", "DETECTION"):
                if fmt in ("VOC", "PASCAL_VOC"):
                    cls._export_voc(collected_items, class_registry, staging_dir)
                elif fmt in ("COCO", "COCO_DETECTION"):
                    cls._export_coco_detection(collected_items, class_registry, staging_dir, project.name)
                else:  # Default YOLO
                    cls._export_yolo_detection(collected_items, class_registry, staging_dir)

            elif task_type in ("INSTANCE_SEGMENTATION", "SEGMENTATION"):
                if fmt in ("YOLO", "YOLO_SEG", "YOLOV8_SEG"):
                    cls._export_yolo_segmentation(collected_items, class_registry, staging_dir)
                else:  # Default COCO Instances
                    cls._export_coco_instance_seg(collected_items, class_registry, staging_dir, project.name)

            elif task_type in ("SEMANTIC_SEGMENTATION",):
                cls._export_semantic_segmentation(collected_items, class_registry, staging_dir, project.name)

            elif task_type in ("CLASSIFICATION", "IMAGE_CLASSIFICATION"):
                cls._export_classification(collected_items, class_registry, staging_dir, fmt)

            elif task_type in ("OCR", "TEXT_RECOGNITION", "OCR_TEXT_RECOGNITION"):
                cls._export_ocr(collected_items, class_registry, staging_dir, project.name)

            elif task_type in ("KEYPOINT", "KEYPOINT_POSE", "POSE"):
                cls._export_keypoint(collected_items, class_registry, staging_dir, project.name)

            else:
                cls._export_yolo_detection(collected_items, class_registry, staging_dir)

            # Package into ZIP archive
            if output_zip_path is None:
                nas_root = Path(os.getenv("LOCAL_WORK_DIR", "/app/work_data"))
                exports_dir = nas_root / "exports"
                exports_dir.mkdir(parents=True, exist_ok=True)
                output_zip_path = exports_dir / f"{project.project_code}_{fmt}_{datetime.now().strftime('%Y%m%d%H%M%S')}.zip"

            output_zip_path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(output_zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for root, _, files in os.walk(staging_dir):
                    for file in files:
                        p = Path(root) / file
                        arcname = p.relative_to(staging_dir)
                        zf.write(p, arcname)

            size_bytes = output_zip_path.stat().st_size
            sha256 = _compute_sha256(output_zip_path)

            # If NAS storage is active and project has nas_path, also copy export to NAS
            try:
                params = get_active_storage_params()
                if params and project.nas_path:
                    remote_export_path = f"{project.nas_path.strip('/')}/exports/{output_zip_path.name}"
                    with open_client(params) as client:
                        client.makedirs(f"{project.nas_path.strip('/')}/exports")
                        client.upload_file(output_zip_path, remote_export_path)
            except Exception as e:
                logger.warning(f"Could not copy export zip to NAS storage: {e}")

            result: Dict[str, Any] = {
                "zip_path": str(output_zip_path),
                "filename": output_zip_path.name,
                "size_bytes": size_bytes,
                "sha256": sha256,
                "total_images": len(collected_items),
                "export_format": fmt,
                "task_type": task_type,
            }
            if validation_report is not None:
                result["validation_status"] = validation_report.get("status")
                result["validation_report"] = validation_report
            return result

        finally:
            shutil.rmtree(staging_dir, ignore_errors=True)

    @classmethod
    def _gather_project_data(cls, db: Session, project: Project) -> List[Dict[str, Any]]:
        """Collect image files and annotation payloads from datasets and jobs."""
        items: List[Dict[str, Any]] = []
        params = get_active_storage_params()

        # 1. Look for Annotation Datasets
        datasets = db.query(Dataset).filter(Dataset.project_id == project.id).all()
        for ds in datasets:
            files = db.query(DatasetFile).filter(DatasetFile.dataset_id == ds.id, DatasetFile.category == "IMAGE").all()
            for f in files:
                # Find latest submission
                sub = (
                    db.query(AnnotationSubmission)
                    .filter(AnnotationSubmission.file_id == f.id)
                    .order_by(AnnotationSubmission.id.desc())
                    .first()
                )
                sub_json = json.loads(sub.raw_content) if (sub and sub.raw_content) else None

                # Fall back to AnnotationReview (auto-annotated / reviewed) if no human submission yet
                if sub_json is None:
                    from app.project.models import AnnotationReview
                    try:
                        stem_uuid = uuid.UUID(Path(f.basename).stem)
                        rev = (
                            db.query(AnnotationReview)
                            .filter(
                                AnnotationReview.project_id == project.id,
                                AnnotationReview.asset_id == stem_uuid,
                            )
                            .order_by(AnnotationReview.revision_number.desc(), AnnotationReview.created_at.desc())
                            .first()
                        )
                        if rev and rev.annotation_data:
                            sub_json = rev.annotation_data
                    except (ValueError, TypeError):
                        pass

                # Fall back to local JSON sidecar if still None
                if sub_json is None:
                    local_sidecar_candidates = []
                    if ds.remote_path:
                        local_sidecar_candidates.append(
                            Path(ds.remote_path) / "images" / f"{Path(f.basename).stem}.json"
                        )
                    local_sidecar_candidates.append(
                        Path("/data/datasets") / ds.name / "images" / f"{Path(f.basename).stem}.json"
                    )
                    for sidecar_path in local_sidecar_candidates:
                        if sidecar_path.exists():
                            try:
                                sub_json = json.loads(sidecar_path.read_text(encoding="utf-8"))
                                break
                            except Exception:
                                pass

                # Resolve image content from local dataset directory or NAS
                img_bytes = None
                img_path = None
                local_img_candidates = []
                if ds.remote_path:
                    local_img_candidates.extend([
                        Path(ds.remote_path) / f.normalized_path,
                        Path(ds.remote_path) / "images" / f.basename,
                    ])
                local_img_candidates.extend([
                    Path("/data/datasets") / ds.name / f.normalized_path,
                    Path("/data/datasets") / ds.name / "images" / f.basename,
                ])
                for cand_path in local_img_candidates:
                    if cand_path.is_file():
                        img_path = cand_path
                        img_bytes = cand_path.read_bytes()
                        break

                if img_bytes is None:
                    try:
                        if params and ds.remote_path:
                            with open_client(params) as client:
                                # Try direct dataset path
                                remote_file = f"{ds.remote_path.strip('/')}/{f.normalized_path.strip('/')}"
                                if not client.exists(remote_file):
                                    remote_file = f"{ds.remote_path.strip('/')}/images/{f.basename}"
                                if client.exists(remote_file):
                                    local_tmp = Path(tempfile.gettempdir()) / f"exp_img_{f.id}_{f.basename}"
                                    client.download_file(remote_file, local_tmp)
                                    img_bytes = local_tmp.read_bytes()
                                    img_path = local_tmp
                    except Exception as e:
                        logger.debug(f"Could not download file {f.basename} via NAS client: {e}")

                # Mask bytes resolution
                mask_bytes = None
                if sub_json and sub_json.get("mask_base64"):
                    try:
                        mask_bytes = base64.b64decode(sub_json["mask_base64"])
                    except Exception:
                        pass
                if not mask_bytes and params:
                    try:
                        with open_client(params) as client:
                            remote_mask = f"{ds.remote_path.strip('/')}/masks/{Path(f.basename).stem}.png"
                            if client.exists(remote_mask):
                                local_m_tmp = Path(tempfile.gettempdir()) / f"exp_mask_{f.id}_{Path(f.basename).stem}.png"
                                client.download_file(remote_mask, local_m_tmp)
                                mask_bytes = local_m_tmp.read_bytes()
                    except Exception:
                        pass

                items.append({
                    "id": f.id,
                    "filename": f.basename,
                    "stem": Path(f.basename).stem,
                    "image_bytes": img_bytes,
                    "image_path": img_path,
                    "annotation_json": sub_json,
                    "mask_bytes": mask_bytes,
                })

        # 2. Look for curation Jobs / Assets if datasets had none
        if not items:
            jobs = db.query(Job).filter(Job.project_id == project.id).all()
            for j in jobs:
                assets = db.query(Asset).filter(Asset.job_id == j.id).all()
                for a in assets:
                    img_bytes = None
                    img_path = Path(a.nas_path) if a.nas_path and os.path.exists(a.nas_path) else None
                    if img_path is not None:
                        img_bytes = img_path.read_bytes()
                    elif params and a.nas_path and str(a.nas_path).startswith("nas://"):
                        try:
                            remote_p = str(a.nas_path)[6:]
                            with open_client(params) as client:
                                local_tmp = Path(tempfile.gettempdir()) / f"exp_asset_{a.id}_{Path(remote_p).name}"
                                client.download_file(remote_p, local_tmp)
                                img_path = local_tmp
                                img_bytes = local_tmp.read_bytes()
                        except Exception:
                            pass

                    ann_json = None
                    if a.annotation_nas_path:
                        ann_str = str(a.annotation_nas_path)
                        if os.path.exists(ann_str) and ann_str.lower().endswith(".json"):
                            try:
                                ann_json = json.loads(Path(ann_str).read_text(encoding="utf-8"))
                            except Exception:
                                pass
                        elif params and ann_str.startswith("nas://"):
                            remote_json_p = ann_str[6:].rsplit(".", 1)[0] + ".json"
                            try:
                                with open_client(params) as client:
                                    if client.exists(remote_json_p):
                                        tmp_j = Path(tempfile.gettempdir()) / f"exp_ann_{a.id}.json"
                                        client.download_file(remote_json_p, tmp_j)
                                        ann_json = json.loads(tmp_j.read_text(encoding="utf-8"))
                            except Exception:
                                pass

                    orig_filename = Path(str(a.nas_path)).name if a.nas_path else f"{a.id}.jpg"
                    items.append({
                        "id": str(a.id),
                        "filename": orig_filename,
                        "stem": Path(orig_filename).stem,
                        "image_bytes": img_bytes,
                        "image_path": img_path,
                        "annotation_json": ann_json,
                        "mask_bytes": None,
                    })

        return items

    @classmethod
    def _export_yolo_detection(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path):
        imgs_dir = staging / "images"
        labels_dir = staging / "labels"
        imgs_dir.mkdir(parents=True, exist_ok=True)
        labels_dir.mkdir(parents=True, exist_ok=True)

        for it in items:
            dest_img = imgs_dir / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            lines = []
            ann = it.get("annotation_json") or {}
            w = ann.get("imageWidth") or 640
            h = ann.get("imageHeight") or 480
            label_map = {c.strip().lower(): idx for idx, c in enumerate(classes)}
            for s in ann.get("shapes", []):
                lbl = str(s.get("label") or "").strip()
                if lbl.lower() not in label_map:
                    if lbl:
                        logger.warning(f"Skipping unknown label '{lbl}' in {it['filename']} (not in {classes})")
                    continue
                cls_idx = label_map[lbl.lower()]
                pts = s.get("points", [])
                if len(pts) >= 2:
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    x_min, x_max = min(xs), max(xs)
                    y_min, y_max = min(ys), max(ys)
                    bw = x_max - x_min
                    bh = y_max - y_min
                    xc = (x_min + bw / 2.0) / w
                    yc = (y_min + bh / 2.0) / h
                    wn = bw / w
                    hn = bh / h
                    lines.append(f"{cls_idx} {xc:.6f} {yc:.6f} {wn:.6f} {hn:.6f}")

            (labels_dir / f"{it['stem']}.txt").write_text("\n".join(lines))

        (staging / "classes.txt").write_text("\n".join(classes))

    @classmethod
    def _export_voc(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path):
        imgs_dir = staging / "images"
        ann_dir = staging / "Annotations"
        imgs_dir.mkdir(parents=True, exist_ok=True)
        ann_dir.mkdir(parents=True, exist_ok=True)

        for it in items:
            dest_img = imgs_dir / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            ann = it.get("annotation_json") or {}
            w = ann.get("imageWidth") or 640
            h = ann.get("imageHeight") or 480

            root = ET.Element("annotation")
            ET.SubElement(root, "filename").text = it["filename"]
            size = ET.SubElement(root, "size")
            ET.SubElement(size, "width").text = str(w)
            ET.SubElement(size, "height").text = str(h)
            ET.SubElement(size, "depth").text = "3"

            for s in ann.get("shapes", []):
                obj = ET.SubElement(root, "object")
                ET.SubElement(obj, "name").text = s.get("label", classes[0])
                ET.SubElement(obj, "difficult").text = "0"
                bndbox = ET.SubElement(obj, "bndbox")
                pts = s.get("points", [])
                if len(pts) >= 2:
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    ET.SubElement(bndbox, "xmin").text = str(int(round(min(xs))))
                    ET.SubElement(bndbox, "ymin").text = str(int(round(min(ys))))
                    ET.SubElement(bndbox, "xmax").text = str(int(round(max(xs))))
                    ET.SubElement(bndbox, "ymax").text = str(int(round(max(ys))))

            tree = ET.ElementTree(root)
            tree.write(str(ann_dir / f"{it['stem']}.xml"), encoding="utf-8", xml_declaration=True)

    @classmethod
    def _export_coco_detection(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path, proj_name: str):
        imgs_dir = staging / "images"
        ann_dir = staging / "annotations"
        imgs_dir.mkdir(parents=True, exist_ok=True)
        ann_dir.mkdir(parents=True, exist_ok=True)

        categories = [{"id": idx + 1, "name": name, "supercategory": "none"} for idx, name in enumerate(classes)]
        images = []
        annotations = []
        ann_id = 1

        for img_id, it in enumerate(items, start=1):
            dest_img = imgs_dir / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            ann = it.get("annotation_json") or {}
            w = ann.get("imageWidth") or 640
            h = ann.get("imageHeight") or 480
            images.append({
                "id": img_id,
                "file_name": it["filename"],
                "width": w,
                "height": h,
            })

            for s in ann.get("shapes", []):
                lbl = s.get("label", classes[0])
                cat_id = (classes.index(lbl) + 1) if lbl in classes else 1
                pts = s.get("points", [])
                if len(pts) >= 2:
                    xs = [p[0] for p in pts]
                    ys = [p[1] for p in pts]
                    x_min, x_max = min(xs), max(xs)
                    y_min, y_max = min(ys), max(ys)
                    bw = x_max - x_min
                    bh = y_max - y_min
                    annotations.append({
                        "id": ann_id,
                        "image_id": img_id,
                        "category_id": cat_id,
                        "bbox": [round(x_min, 2), round(y_min, 2), round(bw, 2), round(bh, 2)],
                        "area": round(bw * bh, 2),
                        "iscrowd": 0,
                    })
                    ann_id += 1

        coco_data = {
            "info": {"description": f"{proj_name} COCO Export", "year": datetime.now().year},
            "licenses": [],
            "images": images,
            "annotations": annotations,
            "categories": categories,
        }
        (ann_dir / "instances.json").write_text(json.dumps(coco_data, indent=2))

    @classmethod
    def _export_coco_instance_seg(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path, proj_name: str):
        imgs_dir = staging / "images"
        ann_dir = staging / "annotations"
        imgs_dir.mkdir(parents=True, exist_ok=True)
        ann_dir.mkdir(parents=True, exist_ok=True)

        categories = [{"id": idx + 1, "name": name, "supercategory": "object"} for idx, name in enumerate(classes)]
        images = []
        annotations = []
        ann_id = 1

        for img_id, it in enumerate(items, start=1):
            dest_img = imgs_dir / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            ann = it.get("annotation_json") or {}
            w = ann.get("imageWidth") or 640
            h = ann.get("imageHeight") or 480
            images.append({
                "id": img_id,
                "file_name": it["filename"],
                "width": w,
                "height": h,
            })

            for s in ann.get("shapes", []):
                lbl = s.get("label", classes[0])
                cat_id = (classes.index(lbl) + 1) if lbl in classes else 1
                pts = s.get("points", [])
                if len(pts) >= 3:
                    poly = []
                    xs = []
                    ys = []
                    for pt in pts:
                        poly.extend([round(float(pt[0]), 2), round(float(pt[1]), 2)])
                        xs.append(float(pt[0]))
                        ys.append(float(pt[1]))
                    x_min, x_max = min(xs), max(xs)
                    y_min, y_max = min(ys), max(ys)
                    bw = x_max - x_min
                    bh = y_max - y_min
                    annotations.append({
                        "id": ann_id,
                        "image_id": img_id,
                        "category_id": cat_id,
                        "segmentation": [poly],
                        "bbox": [round(x_min, 2), round(y_min, 2), round(bw, 2), round(bh, 2)],
                        "area": round(bw * bh * 0.75, 2),
                        "iscrowd": 0,
                    })
                    ann_id += 1

        coco_data = {
            "info": {"description": f"{proj_name} Instance Segmentation COCO Export", "year": datetime.now().year},
            "images": images,
            "annotations": annotations,
            "categories": categories,
        }
        (ann_dir / "instances.json").write_text(json.dumps(coco_data, indent=2))

    @classmethod
    def _export_yolo_segmentation(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path):
        imgs_dir = staging / "images"
        labels_dir = staging / "labels"
        imgs_dir.mkdir(parents=True, exist_ok=True)
        labels_dir.mkdir(parents=True, exist_ok=True)

        for it in items:
            dest_img = imgs_dir / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            lines = []
            ann = it.get("annotation_json") or {}
            w = ann.get("imageWidth") or 640
            h = ann.get("imageHeight") or 480
            label_map = {c.strip().lower(): idx for idx, c in enumerate(classes)}
            for s in ann.get("shapes", []):
                lbl = str(s.get("label") or "").strip()
                if lbl.lower() not in label_map:
                    if lbl:
                        logger.warning(f"Skipping unknown label '{lbl}' in {it['filename']} (not in {classes})")
                    continue
                cls_idx = label_map[lbl.lower()]
                pts = s.get("points", [])
                if len(pts) >= 3:
                    coords = [f"{pt[0] / w:.6f} {pt[1] / h:.6f}" for pt in pts]
                    lines.append(f"{cls_idx} " + " ".join(coords))

            (labels_dir / f"{it['stem']}.txt").write_text("\n".join(lines))

        (staging / "classes.txt").write_text("\n".join(classes))

    @classmethod
    def _export_semantic_segmentation(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path, proj_name: str):
        imgs_dir = staging / "images"
        masks_dir = staging / "masks"
        imgs_dir.mkdir(parents=True, exist_ok=True)
        masks_dir.mkdir(parents=True, exist_ok=True)

        class_map = {name: idx + 1 for idx, name in enumerate(classes)}
        class_map["background"] = 0
        manifest_items = []

        for it in items:
            dest_img = imgs_dir / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            ann = it.get("annotation_json") or {}
            w = ann.get("imageWidth") or 640
            h = ann.get("imageHeight") or 480

            mask_path = masks_dir / f"{it['stem']}.png"
            if it.get("mask_bytes"):
                mask_path.write_bytes(it["mask_bytes"])
            else:
                # Synthesize from shapes
                import cv2
                mask_arr = np.zeros((h, w), dtype=np.uint8)
                for s in ann.get("shapes", []):
                    pts = s.get("points", [])
                    lbl = s.get("label", classes[0])
                    cid = class_map.get(lbl, 1)
                    if len(pts) >= 3:
                        pts_np = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
                        cv2.fillPoly(mask_arr, [pts_np], color=cid)
                    elif len(pts) == 2:
                        x0, y0 = int(round(pts[0][0])), int(round(pts[0][1]))
                        x1, y1 = int(round(pts[1][0])), int(round(pts[1][1]))
                        cv2.rectangle(mask_arr, (x0, y0), (x1, y1), color=cid, thickness=-1)

                Image.fromarray(mask_arr, mode="L").save(mask_path, format="PNG")

            manifest_items.append({
                "image": it["filename"],
                "mask": f"{it['stem']}.png",
                "width": w,
                "height": h,
                "mask_sha256": _compute_sha256(mask_path),
            })

        (staging / "classes.txt").write_text("\n".join(["background"] + classes))
        (staging / "class_mapping.json").write_text(json.dumps(class_map, indent=2))
        (staging / "manifest.json").write_text(json.dumps({"dataset": proj_name, "samples": manifest_items}, indent=2))

    @classmethod
    def _export_classification(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path, fmt: str):
        # 1. Directory per class
        for c in classes:
            (staging / c).mkdir(parents=True, exist_ok=True)

        csv_rows = [["filename", "class_name", "class_id", "class_names", "class_ids"]]
        jsonl_lines = []
        label_map = {c.strip().lower(): c for c in classes}

        for it in items:
            ann = it.get("annotation_json") or {}
            matched_labels: List[str] = []
            flags = ann.get("flags", {})
            for c in classes:
                if flags.get(c) is True and c not in matched_labels:
                    matched_labels.append(c)
            for flag_key in ("class", "category", "label"):
                val = flags.get(flag_key)
                if isinstance(val, str) and val.strip().lower() in label_map:
                    canon = label_map[val.strip().lower()]
                    if canon not in matched_labels:
                        matched_labels.append(canon)
            for s in ann.get("shapes", []):
                lbl = str(s.get("label") or "").strip().lower()
                if lbl in label_map and label_map[lbl] not in matched_labels:
                    matched_labels.append(label_map[lbl])

            if not matched_labels:
                matched_labels = [classes[0]]

            for assigned_class in matched_labels:
                dest_img = staging / assigned_class / it["filename"]
                if it.get("image_bytes"):
                    dest_img.write_bytes(it["image_bytes"])
                elif it.get("image_path") and Path(it["image_path"]).exists():
                    shutil.copy2(it["image_path"], dest_img)

            primary_class = matched_labels[0]
            primary_id = classes.index(primary_class)
            matched_ids = [classes.index(c) for c in matched_labels]
            csv_rows.append([
                it["filename"],
                primary_class,
                str(primary_id),
                ",".join(matched_labels),
                ",".join(str(i) for i in matched_ids),
            ])
            jsonl_lines.append(json.dumps({
                "filename": it["filename"],
                "label": primary_class,
                "class_id": primary_id,
                "labels": matched_labels,
                "class_ids": matched_ids,
            }))

        with open(staging / "manifest.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerows(csv_rows)

        (staging / "manifest.jsonl").write_text("\n".join(jsonl_lines))

    @classmethod
    def _export_ocr(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path, proj_name: str):
        imgs_dir = staging / "images"
        labels_dir = staging / "labels"
        imgs_dir.mkdir(parents=True, exist_ok=True)
        labels_dir.mkdir(parents=True, exist_ok=True)

        transcriptions = {}
        for it in items:
            dest_img = imgs_dir / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            ann = it.get("annotation_json") or {}
            lines = []
            img_texts = []
            for s in ann.get("shapes", []):
                pts = s.get("points", [])
                text = s.get("description") or s.get("flags", {}).get("text") or s.get("text") or s.get("label") or ""
                img_texts.append({"points": pts, "text": text})
                if len(pts) >= 4:
                    poly_str = ",".join(f"{int(round(p[0]))},{int(round(p[1]))}" for p in pts[:4])
                    lines.append(f"{poly_str},{text}")
                elif len(pts) == 2:
                    x0, y0 = int(round(pts[0][0])), int(round(pts[0][1]))
                    x1, y1 = int(round(pts[1][0])), int(round(pts[1][1]))
                    lines.append(f"{x0},{y0},{x1},{y0},{x1},{y1},{x0},{y1},{text}")

            (labels_dir / f"{it['stem']}.txt").write_text("\n".join(lines))
            transcriptions[it["filename"]] = img_texts

        (staging / "transcriptions.json").write_text(json.dumps(transcriptions, indent=2))

    @classmethod
    def _export_keypoint(cls, items: List[Dict[str, Any]], classes: List[str], staging: Path, proj_name: str):
        imgs_dir = staging / "images"
        ann_dir = staging / "annotations"
        imgs_dir.mkdir(parents=True, exist_ok=True)
        ann_dir.mkdir(parents=True, exist_ok=True)

        keypoint_names = classes if len(classes) > 1 else [
            "nose", "left_eye", "right_eye", "left_ear", "right_ear",
            "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
            "left_wrist", "right_wrist", "left_hip", "right_hip"
        ]

        categories = [{
            "id": 1,
            "name": "person",
            "supercategory": "person",
            "keypoints": keypoint_names,
            "skeleton": [[1, 2], [1, 3], [2, 4], [3, 5], [6, 7], [6, 8], [7, 9]],
        }]

        images = []
        annotations = []
        ann_id = 1

        for img_id, it in enumerate(items, start=1):
            dest_img = imgs_dir / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            ann = it.get("annotation_json") or {}
            w = ann.get("imageWidth") or 640
            h = ann.get("imageHeight") or 480
            images.append({
                "id": img_id,
                "file_name": it["filename"],
                "width": w,
                "height": h,
            })

            # Form keypoints list: [x, y, v] per category keypoint
            kp_dict = {}
            all_xs = []
            all_ys = []
            for s in ann.get("shapes", []):
                lbl = s.get("label", "").lower()
                pts = s.get("points", [])
                if pts:
                    kp_dict[lbl] = (pts[0][0], pts[0][1], 2)
                    all_xs.append(pts[0][0])
                    all_ys.append(pts[0][1])

            keypoints_flat = []
            for kp_name in keypoint_names:
                if kp_name.lower() in kp_dict:
                    kx, ky, kv = kp_dict[kp_name.lower()]
                    keypoints_flat.extend([round(float(kx), 1), round(float(ky), 1), int(kv)])
                else:
                    keypoints_flat.extend([0, 0, 0])

            x_min = min(all_xs) if all_xs else 0
            x_max = max(all_xs) if all_xs else w
            y_min = min(all_ys) if all_ys else 0
            y_max = max(all_ys) if all_ys else h

            annotations.append({
                "id": ann_id,
                "image_id": img_id,
                "category_id": 1,
                "keypoints": keypoints_flat,
                "num_keypoints": len(kp_dict),
                "bbox": [round(x_min, 2), round(y_min, 2), round(x_max - x_min, 2), round(y_max - y_min, 2)],
                "area": round((x_max - x_min) * (y_max - y_min), 2),
                "iscrowd": 0,
            })
            ann_id += 1

        coco_data = {
            "info": {"description": f"{proj_name} Keypoint COCO Export", "year": datetime.now().year},
            "images": images,
            "annotations": annotations,
            "categories": categories,
        }
        (ann_dir / "person_keypoints.json").write_text(json.dumps(coco_data, indent=2))

    @classmethod
    def _export_xanylabeling_verification(
        cls,
        items: List[Dict[str, Any]],
        classes: List[str],
        staging: Path,
        batch_id: str = "batch_001",
        task_type: str = "OBJECT_DETECTION",
    ) -> Dict[str, Any]:
        """Package verified, portable co-located image + X-AnyLabeling JSON pairs.

        Layout::

            xanylabeling_export/
              batch_001/
                image_001.jpg
                image_001.json
                classes.txt
                validation_report.json
        """
        batch_dir = staging / "xanylabeling_export" / batch_id
        batch_dir.mkdir(parents=True, exist_ok=True)

        used_stems: set[str] = set()
        discovered_labels: set[str] = set(str(c) for c in classes if c)
        pre_errors: List[Dict[str, Any]] = []

        for it in items:
            raw_filename = Path(str(it.get("filename") or f"{it.get('id', 'img')}.jpg")).name
            orig_stem = Path(raw_filename).stem
            orig_ext = Path(raw_filename).suffix or ".jpg"

            dest_stem = orig_stem
            if dest_stem in used_stems:
                suffix_idx = 1
                while f"{orig_stem}_{suffix_idx}" in used_stems:
                    suffix_idx += 1
                dest_stem = f"{orig_stem}_{suffix_idx}"
            used_stems.add(dest_stem)

            dest_img_name = f"{dest_stem}{orig_ext}"
            dest_json_name = f"{dest_stem}.json"
            dest_img_path = batch_dir / dest_img_name

            if it.get("image_bytes"):
                dest_img_path.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img_path)
            else:
                pre_errors.append({
                    "image": dest_img_name,
                    "json": dest_json_name,
                    "error": "Referenced image does not exist",
                })
                continue

            actual_w, actual_h, img_err = inspect_image_file(dest_img_path)
            if img_err or actual_w is None or actual_h is None:
                dest_img_path.unlink(missing_ok=True)
                pre_errors.append({
                    "image": dest_img_name,
                    "json": dest_json_name,
                    "error": img_err or "Corrupt or unreadable image",
                })
                continue

            raw_ann = it.get("annotation_json")
            ann_dict = dict(raw_ann) if isinstance(raw_ann, dict) else {}
            if not isinstance(ann_dict.get("flags"), dict):
                ann_dict["flags"] = {}
            ann_dict["flags"].setdefault("task_type", task_type)

            normalized = normalize_xanylabeling_payload(
                ann_dict,
                relative_image_path=dest_img_name,
                width=actual_w,
                height=actual_h,
            )
            for sh in normalized.get("shapes", []):
                lbl = sh.get("label")
                if isinstance(lbl, str) and lbl.strip():
                    discovered_labels.add(lbl.strip())

            (batch_dir / dest_json_name).write_text(
                json.dumps(normalized, indent=2, allow_nan=False),
                encoding="utf-8",
            )

        if discovered_labels:
            (batch_dir / "classes.txt").write_text(
                "\n".join(sorted(discovered_labels)) + "\n",
                encoding="utf-8",
            )

        report = validate_batch(
            batch_dir,
            batch_id=batch_id,
            allowed_labels=None,
            require_non_empty=True,
        )
        if pre_errors:
            report["errors"].extend(pre_errors)
            report["invalid_pairs"] += len(pre_errors)
            report["total_images"] = max(
                report["total_images"],
                report["valid_pairs"] + report["invalid_pairs"],
            )
            report["status"] = "PARTIALLY_VALID" if report["valid_pairs"] > 0 else "INVALID"

        (batch_dir / "validation_report.json").write_text(
            json.dumps(report, indent=2),
            encoding="utf-8",
        )
        return report
