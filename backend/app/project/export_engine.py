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
        try:
            if task_type in ("OBJECT_DETECTION", "DETECTION"):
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

            return {
                "zip_path": str(output_zip_path),
                "filename": output_zip_path.name,
                "size_bytes": size_bytes,
                "sha256": sha256,
                "total_images": len(collected_items),
                "export_format": fmt,
                "task_type": task_type,
            }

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

                # Resolve image content from NAS or local
                img_bytes = None
                img_path = None
                try:
                    if params:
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
                    if a.nas_path and os.path.exists(a.nas_path):
                        img_bytes = Path(a.nas_path).read_bytes()
                    ann_json = None
                    if a.annotation_nas_path and os.path.exists(a.annotation_nas_path):
                        try:
                            ann_json = json.loads(Path(a.annotation_nas_path).read_text())
                        except Exception:
                            pass
                    items.append({
                        "id": str(a.id),
                        "filename": f"{a.id}.jpg",
                        "stem": str(a.id),
                        "image_bytes": img_bytes,
                        "image_path": Path(a.nas_path) if a.nas_path else None,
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
            for s in ann.get("shapes", []):
                lbl = s.get("label", classes[0])
                cls_idx = classes.index(lbl) if lbl in classes else 0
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
            for s in ann.get("shapes", []):
                lbl = s.get("label", classes[0])
                cls_idx = classes.index(lbl) if lbl in classes else 0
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

        csv_rows = [["filename", "class_name", "class_id"]]
        jsonl_lines = []

        for it in items:
            ann = it.get("annotation_json") or {}
            # Determine class
            assigned_class = classes[0]
            flags = ann.get("flags", {})
            for c in classes:
                if flags.get(c) is True:
                    assigned_class = c
                    break
            if assigned_class == classes[0]:
                for s in ann.get("shapes", []):
                    if s.get("label") in classes:
                        assigned_class = s.get("label")
                        break

            dest_img = staging / assigned_class / it["filename"]
            if it.get("image_bytes"):
                dest_img.write_bytes(it["image_bytes"])
            elif it.get("image_path") and Path(it["image_path"]).exists():
                shutil.copy2(it["image_path"], dest_img)

            cls_id = classes.index(assigned_class)
            csv_rows.append([it["filename"], assigned_class, str(cls_id)])
            jsonl_lines.append(json.dumps({"filename": it["filename"], "label": assigned_class, "class_id": cls_id}))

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
