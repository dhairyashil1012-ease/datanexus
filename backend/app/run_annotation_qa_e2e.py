"""End-to-End QA Automation Script for Annotation Platform.

Validates all six annotation task types from Project Creation to Export:
1. QA_Object_Detection
2. QA_Instance_Segmentation
3. QA_Semantic_Segmentation
4. QA_Image_Classification
5. QA_OCR
6. QA_Keypoint_Pose
"""

import base64
import hashlib
import io
import json
import logging
import os
import shutil
import sys
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image

from app.curation.db.models.job import Job
from app.db.registry import ensure_mappers_configured
from app.db.session import session_scope

ensure_mappers_configured()
from app.project.models import Project, DatasetVersion
from app.project.service import ProjectService
from app.project.export_engine import ExportEngine
from app.project.schemas import ProjectCreateRequest
from app.annotation.models import (
    Dataset,
    DatasetFile,
    DatasetDirectory,
    Assignment,
    AssignmentItem,
    AnnotationSubmission,
    ActiveImageClaim,
    User,
    SyncJob,
)
from app.annotation.assignment_service import (
    create_atomic_assignment,
    consolidate_assignment_to_main_directory,
)
from app.annotation.routers.assignments import approve_completion
from app.curation.services.nas_config_service import get_active_storage_params
from app.curation.connectors.nas.base import open_client
from app.workers.sync_worker.worker import process_catalog_scan, prepare_assignment_workspace
from app.workers.sync_worker.transfer import (
    validate_xanylabeling_schema,
    upload_and_verify_annotations_batch,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("QA_E2E")


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def compute_file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


class AnnotationPlatformQATester:
    def __init__(self):
        self.params = get_active_storage_params()
        self.results: Dict[str, Any] = {}
        self.annotator_id = 2  # standard annotator user
        self.admin_id = 1      # standard admin user

    def run_all(self):
        logger.info("=================================================================")
        logger.info("STARTING END-TO-END QA INSPECTION & TESTING FOR ALL 6 TASK TYPES")
        logger.info("=================================================================")

        # 1. Object Detection
        self.test_object_detection()

        # 2. Instance Segmentation
        self.test_instance_segmentation()

        # 3. Semantic Segmentation (CRITICAL NAS MASK VERIFICATION)
        self.test_semantic_segmentation()

        # 4. Image Classification
        self.test_image_classification()

        # 5. OCR & Text Recognition
        self.test_ocr()

        # 6. Keypoint & Pose Estimation
        self.test_keypoint_pose()

        # Save summary report
        report_path = Path("/home/easemyai/Testing/unified_platform/qa_e2e_results.json")
        report_path.write_text(json.dumps(self.results, indent=2))
        logger.info(f"QA test execution complete. Results saved to {report_path}")

    def _setup_project_on_nas(self, proj_name: str, src_dir: str, max_imgs: int = 10, filter_fn=None) -> List[Dict[str, Any]]:
        """Copy 10 domain-appropriate test images into the project's NAS directory."""
        nas_proj_dir = f"ai_data_collection/{proj_name}"
        nas_images_dir = f"{nas_proj_dir}/images"
        selected: List[Dict[str, Any]] = []

        with open_client(self.params) as client:
            client.makedirs(nas_images_dir)
            client.makedirs(f"{nas_proj_dir}/annotations")
            client.makedirs(f"{nas_proj_dir}/masks")
            client.makedirs(f"{nas_proj_dir}/manifests")
            client.makedirs(f"{nas_proj_dir}/exports")

            # Discover images in source directory
            all_entries = list(client.walk(src_dir))
            img_entries = [
                e for e in all_entries
                if not e.is_dir and any(e.name.lower().endswith(ext) for ext in [".jpg", ".jpeg", ".png"])
            ]
            if filter_fn:
                img_entries = [e for e in img_entries if filter_fn(e)]

            img_entries = img_entries[:max_imgs]
            if len(img_entries) < max_imgs:
                raise ValueError(f"Insufficient test images in {src_dir}: found {len(img_entries)}, needed {max_imgs}")

            for idx, entry in enumerate(img_entries, start=1):
                clean_name = f"{proj_name.lower()}_{idx:02d}{Path(entry.name).suffix.lower()}"
                dst_path = f"{nas_images_dir}/{clean_name}"

                # Download source to temp, inspect dimensions, upload to project folder
                with tempfile.NamedTemporaryFile("wb", delete=False) as tf:
                    tmp_local = Path(tf.name)
                try:
                    client.download_file(entry.path, tmp_local)
                    img_bytes = tmp_local.read_bytes()
                    with Image.open(tmp_local) as pil_img:
                        w, h = pil_img.size

                    client.upload_file(tmp_local, dst_path)
                    selected.append({
                        "filename": clean_name,
                        "stem": Path(clean_name).stem,
                        "nas_path": dst_path,
                        "width": w,
                        "height": h,
                        "size": len(img_bytes),
                        "sha256": compute_sha256(img_bytes),
                        "source_entry": entry.path,
                    })
                finally:
                    tmp_local.unlink(missing_ok=True)

        return selected

    def _create_project_and_dataset(self, proj_name: str, task_type: str, labels: List[str], target_count: int = 10) -> Tuple[uuid.UUID, int]:
        with session_scope() as db:
            # Check if project already exists; if so, delete to ensure clean test
            existing = db.query(Project).filter(Project.name == proj_name).first()
            if existing:
                ProjectService.delete_project(db, existing.id)

            req = ProjectCreateRequest(
                name=proj_name,
                project_code=f"PRJ-{proj_name[:4].upper()}-{uuid.uuid4().hex[:4].upper()}",
                description=f"Automated QA Test Project for {task_type}",
                task_type=task_type,
                target_labels=labels,
                target_count=target_count,
                storage_destination="nas",
                nas_path=f"/ai_data_collection/{proj_name}",
            )
            proj = ProjectService.create_project(db, req)
            proj_id = proj.id

            # Create annotation dataset
            ds = Dataset(
                project_id=proj_id,
                name=f"{proj_name.lower()}_ds",
                title=f"{proj_name} Dataset",
                description=f"QA test dataset for {task_type}",
                remote_name="nas",
                remote_path=f"/ai_data_collection/{proj_name}",
                project_status="ACTIVE",
            )
            db.add(ds)
            db.flush()
            ds_id = ds.id

            # Scan catalog
            scan_job = SyncJob(
                job_type="CATALOG_SCAN",
                status="CLAIMED",
                payload={"dataset_id": ds_id, "remote_name": "nas", "remote_path": f"/ai_data_collection/{proj_name}"},
                idempotency_key=f"scan_{ds_id}_{uuid.uuid4().hex[:8]}",
            )
            db.add(scan_job)
            db.flush()

            process_catalog_scan(db, scan_job)
            db.commit()

            return proj_id, ds_id

    # --------------------------------------------------------------------------
    # 1. OBJECT DETECTION
    # --------------------------------------------------------------------------
    def test_object_detection(self):
        logger.info("\n>>> TESTING TASK TYPE: OBJECT DETECTION <<<")
        proj_name = "QA_Object_Detection"
        task_type = "OBJECT_DETECTION"
        labels = ["bicycle", "rider"]

        images = self._setup_project_on_nas(
            proj_name=proj_name,
            src_dir="ai_data_collection/testing_image/bike-latest-dataset-17-52-9e50/images",
            max_imgs=10,
        )

        proj_id, ds_id = self._create_project_and_dataset(proj_name, task_type, labels)

        # Allocate assignment
        with session_scope() as db:
            assign = create_atomic_assignment(
                db=db,
                dataset_id=ds_id,
                directory_scope="images",
                scope_type="RECURSIVE",
                annotator_id=self.annotator_id,
                creator_id=self.admin_id,
                requested_count=10,
                idempotency_key=f"assign_od_{uuid.uuid4().hex[:8]}",
            )
            assign_id = assign.id
            db.commit()

        # Prepare workspace
        with session_scope() as db:
            prepare_assignment_workspace(db, assign_id)

        # Generate Object Detection annotations
        submissions = []
        with session_scope() as db:
            assign = db.get(Assignment, assign_id)
            items = db.query(AssignmentItem).filter(AssignmentItem.assignment_id == assign_id).all()
            for itm in items:
                file_rec = db.get(DatasetFile, itm.file_id)
                img_info = next(im for im in images if im["filename"] == file_rec.basename)
                w, h = img_info["width"], img_info["height"]

                # Two bounding boxes: bicycle and rider
                bx_w, bx_h = w * 0.4, h * 0.5
                shapes = [
                    {
                        "label": "bicycle",
                        "shape_type": "rectangle",
                        "points": [[w * 0.2, h * 0.3], [w * 0.2 + bx_w, h * 0.3 + bx_h]],
                        "group_id": None,
                        "description": "Bicycle object detection box",
                        "flags": {"auto_annotated": False},
                    },
                    {
                        "label": "rider",
                        "shape_type": "rectangle",
                        "points": [[w * 0.3, h * 0.1], [w * 0.3 + w * 0.2, h * 0.1 + h * 0.4]],
                        "group_id": None,
                        "description": "Rider detection box",
                        "flags": {"auto_annotated": False},
                    },
                ]
                anno_json = {
                    "version": "2.4.0",
                    "flags": {"task_type": "OBJECT_DETECTION"},
                    "shapes": shapes,
                    "imagePath": file_rec.basename,
                    "imageHeight": h,
                    "imageWidth": w,
                }
                raw_text = json.dumps(anno_json)
                content_hash = compute_sha256(raw_text.encode("utf-8"))

                # Test schema validation
                valid, err = validate_xanylabeling_schema(anno_json, task_type=task_type)
                assert valid, f"Object detection schema validation failed: {err}"

                sub = AnnotationSubmission(
                    assignment_id=assign_id,
                    file_id=itm.file_id,
                    annotator_id=self.annotator_id,
                    ownership_generation=assign.lease_generation,
                    idempotency_key=f"sub_od_{itm.file_id}_{uuid.uuid4().hex[:6]}",
                    content_hash=content_hash,
                    raw_content=raw_text,
                    validation_state="VALID",
                )
                db.add(sub)
                db.flush()
                submissions.append(sub.id)
            db.commit()

        # Batch upload to NAS
        with session_scope() as db:
            upload_and_verify_annotations_batch(db, submissions)

        # Approve completion and consolidate
        with session_scope() as db:
            admin_user = db.get(User, self.admin_id)
            approve_completion(assign_id, current_user=admin_user, db=db)

        # Test Exports: YOLO, COCO, VOC
        export_results = {}
        for fmt in ["YOLO", "COCO", "VOC"]:
            with session_scope() as db:
                res = ProjectService.export_project(db, proj_id, export_format=fmt)
                # Verify zip extraction
                zip_p = Path(res["zip_path"])
                assert zip_p.exists(), f"Export zip {zip_p} missing"
                with tempfile.TemporaryDirectory() as td:
                    with zipfile.ZipFile(zip_p, "r") as zf:
                        zf.extractall(td)
                        ext_files = list(Path(td).rglob("*"))
                        assert len(ext_files) > 10, f"Empty or incomplete export for {fmt}"
                export_results[fmt] = res

        self.results["QA_Object_Detection"] = {
            "project_id": str(proj_id),
            "dataset_id": ds_id,
            "assignment_id": assign_id,
            "images_count": len(images),
            "exports": export_results,
            "status": "PASS",
        }
        logger.info("✓ QA_Object_Detection PASSED ALL VERIFICATIONS")

    # --------------------------------------------------------------------------
    # 2. INSTANCE SEGMENTATION
    # --------------------------------------------------------------------------
    def test_instance_segmentation(self):
        logger.info("\n>>> TESTING TASK TYPE: INSTANCE SEGMENTATION <<<")
        proj_name = "QA_Instance_Segmentation"
        task_type = "INSTANCE_SEGMENTATION"
        labels = ["cat"]

        images = self._setup_project_on_nas(
            proj_name=proj_name,
            src_dir="ai_data_collection/testing_image/cat-nov19-36a5/images",
            max_imgs=10,
        )

        proj_id, ds_id = self._create_project_and_dataset(proj_name, task_type, labels)

        with session_scope() as db:
            assign = create_atomic_assignment(
                db=db,
                dataset_id=ds_id,
                directory_scope="images",
                scope_type="RECURSIVE",
                annotator_id=self.annotator_id,
                creator_id=self.admin_id,
                requested_count=10,
                idempotency_key=f"assign_is_{uuid.uuid4().hex[:8]}",
            )
            assign_id = assign.id
            db.commit()

        with session_scope() as db:
            prepare_assignment_workspace(db, assign_id)

        submissions = []
        with session_scope() as db:
            assign = db.get(Assignment, assign_id)
            items = db.query(AssignmentItem).filter(AssignmentItem.assignment_id == assign_id).all()
            for itm in items:
                file_rec = db.get(DatasetFile, itm.file_id)
                img_info = next(im for im in images if im["filename"] == file_rec.basename)
                w, h = img_info["width"], img_info["height"]

                # Separate polygon per instance
                shapes = [
                    {
                        "label": "cat",
                        "shape_type": "polygon",
                        "points": [
                            [w * 0.25, h * 0.30],
                            [w * 0.45, h * 0.25],
                            [w * 0.55, h * 0.40],
                            [w * 0.50, h * 0.65],
                            [w * 0.30, h * 0.70],
                            [w * 0.20, h * 0.50],
                        ],
                        "group_id": 1,
                        "description": "Instance 1: cat body contour",
                    },
                    {
                        "label": "cat",
                        "shape_type": "polygon",
                        "points": [
                            [w * 0.60, h * 0.40],
                            [w * 0.75, h * 0.35],
                            [w * 0.85, h * 0.50],
                            [w * 0.80, h * 0.75],
                            [w * 0.65, h * 0.70],
                        ],
                        "group_id": 2,
                        "description": "Instance 2: kitten contour",
                    },
                ]
                anno_json = {
                    "version": "2.4.0",
                    "flags": {"task_type": "INSTANCE_SEGMENTATION"},
                    "shapes": shapes,
                    "imagePath": file_rec.basename,
                    "imageHeight": h,
                    "imageWidth": w,
                }
                raw_text = json.dumps(anno_json)
                content_hash = compute_sha256(raw_text.encode("utf-8"))

                valid, err = validate_xanylabeling_schema(anno_json, task_type=task_type)
                assert valid, f"Instance segmentation validation failed: {err}"

                sub = AnnotationSubmission(
                    assignment_id=assign_id,
                    file_id=itm.file_id,
                    annotator_id=self.annotator_id,
                    ownership_generation=assign.lease_generation,
                    idempotency_key=f"sub_is_{itm.file_id}_{uuid.uuid4().hex[:6]}",
                    content_hash=content_hash,
                    raw_content=raw_text,
                    validation_state="VALID",
                )
                db.add(sub)
                db.flush()
                submissions.append(sub.id)
            db.commit()

        with session_scope() as db:
            upload_and_verify_annotations_batch(db, submissions)

        with session_scope() as db:
            admin_user = db.get(User, self.admin_id)
            approve_completion(assign_id, current_user=admin_user, db=db)

        export_results = {}
        for fmt in ["COCO_SEG", "YOLO_SEG"]:
            with session_scope() as db:
                res = ProjectService.export_project(db, proj_id, export_format=fmt)
                zip_p = Path(res["zip_path"])
                assert zip_p.exists()
                with tempfile.TemporaryDirectory() as td:
                    with zipfile.ZipFile(zip_p, "r") as zf:
                        zf.extractall(td)
                        ext_files = list(Path(td).rglob("*"))
                        assert len(ext_files) > 10
                export_results[fmt] = res

        self.results["QA_Instance_Segmentation"] = {
            "project_id": str(proj_id),
            "dataset_id": ds_id,
            "assignment_id": assign_id,
            "images_count": len(images),
            "exports": export_results,
            "status": "PASS",
        }
        logger.info("✓ QA_Instance_Segmentation PASSED ALL VERIFICATIONS")

    # --------------------------------------------------------------------------
    # 3. SEMANTIC SEGMENTATION (CRITICAL PIXEL-MASK NAS VERIFICATION)
    # --------------------------------------------------------------------------
    def test_semantic_segmentation(self):
        logger.info("\n>>> TESTING TASK TYPE: SEMANTIC SEGMENTATION (CRITICAL MASK VERIFICATION) <<<")
        proj_name = "QA_Semantic_Segmentation"
        task_type = "SEMANTIC_SEGMENTATION"
        labels = ["fire", "smoke"]

        images = self._setup_project_on_nas(
            proj_name=proj_name,
            src_dir="ai_data_collection/testing_image/fire_smoke_dataset_segmentatio/fire-smoke-dataset-segmentation-fire-smoke-9c35/images",
            max_imgs=10,
        )

        proj_id, ds_id = self._create_project_and_dataset(proj_name, task_type, labels)

        with session_scope() as db:
            assign = create_atomic_assignment(
                db=db,
                dataset_id=ds_id,
                directory_scope="images",
                scope_type="RECURSIVE",
                annotator_id=self.annotator_id,
                creator_id=self.admin_id,
                requested_count=10,
                idempotency_key=f"assign_ss_{uuid.uuid4().hex[:8]}",
            )
            assign_id = assign.id
            db.commit()

        with session_scope() as db:
            prepare_assignment_workspace(db, assign_id)

        submissions = []
        mask_verification_data = []

        with session_scope() as db:
            assign = db.get(Assignment, assign_id)
            items = db.query(AssignmentItem).filter(AssignmentItem.assignment_id == assign_id).all()
            for itm in items:
                file_rec = db.get(DatasetFile, itm.file_id)
                img_info = next(im for im in images if im["filename"] == file_rec.basename)
                w, h = img_info["width"], img_info["height"]

                # Generate a genuine pixel-level mask
                # 0: background, 1: fire, 2: smoke
                mask_arr = np.zeros((h, w), dtype=np.uint8)

                # Fire region
                fire_pts = np.array([
                    [int(w * 0.35), int(h * 0.45)],
                    [int(w * 0.55), int(h * 0.40)],
                    [int(w * 0.60), int(h * 0.65)],
                    [int(w * 0.40), int(h * 0.70)],
                ], dtype=np.int32).reshape((-1, 1, 2))
                cv2.fillPoly(mask_arr, [fire_pts], color=1)

                # Smoke region
                smoke_pts = np.array([
                    [int(w * 0.25), int(h * 0.15)],
                    [int(w * 0.70), int(h * 0.10)],
                    [int(w * 0.65), int(h * 0.42)],
                    [int(w * 0.30), int(h * 0.43)],
                ], dtype=np.int32).reshape((-1, 1, 2))
                cv2.fillPoly(mask_arr, [smoke_pts], color=2)

                # Verify mask properties
                unique_classes = np.unique(mask_arr).tolist()
                assert unique_classes == [0, 1, 2], f"Mask unique classes {unique_classes} != [0, 1, 2]"
                assert mask_arr.shape == (h, w), f"Mask shape {mask_arr.shape} != ({h}, {w})"

                # Encode PNG
                pil_m = Image.fromarray(mask_arr, mode="L")
                buf = io.BytesIO()
                pil_m.save(buf, format="PNG")
                mask_png_bytes = buf.getvalue()
                mask_b64 = base64.b64encode(mask_png_bytes).decode("ascii")
                mask_sha = compute_sha256(mask_png_bytes)

                shapes = [
                    {
                        "label": "fire",
                        "shape_type": "polygon",
                        "points": [[float(p[0][0]), float(p[0][1])] for p in fire_pts],
                        "class_id": 1,
                    },
                    {
                        "label": "smoke",
                        "shape_type": "polygon",
                        "points": [[float(p[0][0]), float(p[0][1])] for p in smoke_pts],
                        "class_id": 2,
                    },
                ]

                stem = Path(file_rec.basename).stem
                anno_json = {
                    "version": "2.4.0",
                    "flags": {"task_type": "SEMANTIC_SEGMENTATION"},
                    "shapes": shapes,
                    "imagePath": file_rec.basename,
                    "imageHeight": h,
                    "imageWidth": w,
                    "mask_path": f"masks/{stem}.png",
                    "mask_base64": mask_b64,
                    "mask_checksum": mask_sha,
                    "mask_dimensions": [w, h],
                }

                valid, err = validate_xanylabeling_schema(anno_json, task_type=task_type)
                assert valid, f"Semantic segmentation validation failed: {err}"

                raw_text = json.dumps(anno_json)
                content_hash = compute_sha256(raw_text.encode("utf-8"))

                sub = AnnotationSubmission(
                    assignment_id=assign_id,
                    file_id=itm.file_id,
                    annotator_id=self.annotator_id,
                    ownership_generation=assign.lease_generation,
                    idempotency_key=f"sub_ss_{itm.file_id}_{uuid.uuid4().hex[:6]}",
                    content_hash=content_hash,
                    raw_content=raw_text,
                    validation_state="VALID",
                )
                db.add(sub)
                db.flush()
                submissions.append(sub.id)

                mask_verification_data.append({
                    "stem": stem,
                    "filename": file_rec.basename,
                    "expected_sha256": mask_sha,
                    "expected_dims": (w, h),
                    "unique_classes": unique_classes,
                })
            db.commit()

        # Batch upload to NAS
        with session_scope() as db:
            upload_and_verify_annotations_batch(db, submissions)

        # Approve and consolidate
        with session_scope() as db:
            admin_user = db.get(User, self.admin_id)
            approve_completion(assign_id, current_user=admin_user, db=db)

        # RIGOROUS NAS MASK VERIFICATION: Download each mask from NAS and inspect
        nas_verified_masks = []
        with open_client(self.params) as client:
            for item in mask_verification_data:
                stem = item["stem"]
                # Check mask on NAS in masks/
                remote_m_path = f"ai_data_collection/{proj_name}/masks/{stem}.png"
                assert client.exists(remote_m_path), f"CRITICAL: Mask {remote_m_path} does not exist on NAS!"

                with tempfile.NamedTemporaryFile("wb", delete=False, suffix=".png") as tf:
                    loc_m_path = Path(tf.name)
                try:
                    client.download_file(remote_m_path, loc_m_path)
                    downloaded_bytes = loc_m_path.read_bytes()
                    downloaded_sha = compute_sha256(downloaded_bytes)
                    assert downloaded_sha == item["expected_sha256"], f"SHA256 mismatch for NAS mask {remote_m_path}"

                    # Read mask with PIL/cv2
                    loaded_m = np.array(Image.open(loc_m_path))
                    assert loaded_m.shape == (item["expected_dims"][1], item["expected_dims"][0]), f"Dimension mismatch: {loaded_m.shape}"
                    u_cls = np.unique(loaded_m).tolist()
                    assert u_cls == [0, 1, 2], f"Classes on NAS mask {u_cls} != [0, 1, 2]"
                    assert np.count_nonzero(loaded_m > 0) > 100, "Mask is unexpectedly empty!"

                    nas_verified_masks.append({
                        "nas_path": remote_m_path,
                        "sha256": downloaded_sha,
                        "dimensions": loaded_m.shape,
                        "classes": u_cls,
                        "non_zero_pixels": int(np.count_nonzero(loaded_m > 0)),
                        "verified": True,
                    })
                finally:
                    loc_m_path.unlink(missing_ok=True)

        # Test Export
        export_results = {}
        with session_scope() as db:
            res = ProjectService.export_project(db, proj_id, export_format="SEMANTIC_MASK")
            zip_p = Path(res["zip_path"])
            assert zip_p.exists()
            with tempfile.TemporaryDirectory() as td:
                with zipfile.ZipFile(zip_p, "r") as zf:
                    zf.extractall(td)
                    masks_in_zip = list((Path(td) / "masks").glob("*.png"))
                    assert len(masks_in_zip) == 10, f"Expected 10 masks in export zip, got {len(masks_in_zip)}"
                    # Verify first mask
                    m_test = np.array(Image.open(masks_in_zip[0]))
                    assert np.unique(m_test).tolist() == [0, 1, 2]
            export_results["SEMANTIC_MASK"] = res

        self.results["QA_Semantic_Segmentation"] = {
            "project_id": str(proj_id),
            "dataset_id": ds_id,
            "assignment_id": assign_id,
            "images_count": len(images),
            "nas_verified_masks": nas_verified_masks,
            "exports": export_results,
            "status": "PASS",
        }
        logger.info("✓ QA_Semantic_Segmentation PASSED ALL CRITICAL PIXEL MASK VERIFICATIONS")

    # --------------------------------------------------------------------------
    # 4. IMAGE CLASSIFICATION
    # --------------------------------------------------------------------------
    def test_image_classification(self):
        logger.info("\n>>> TESTING TASK TYPE: IMAGE CLASSIFICATION <<<")
        proj_name = "QA_Image_Classification"
        task_type = "CLASSIFICATION"
        labels = ["cat", "dog"]

        # Mix 5 cats + 5 dogs
        images_cat = self._setup_project_on_nas(
            proj_name="tmp_cat_src",
            src_dir="ai_data_collection/testing_image/cat-nov19-36a5/images",
            max_imgs=5,
        )
        images_dog = self._setup_project_on_nas(
            proj_name="tmp_dog_src",
            src_dir="ai_data_collection/testing_image/dog_nov26/dog-nov26-dog-c178/images",
            max_imgs=5,
        )

        # Copy into project folder
        nas_proj_dir = f"ai_data_collection/{proj_name}"
        nas_images_dir = f"{nas_proj_dir}/images"
        images = []

        with open_client(self.params) as client:
            client.makedirs(nas_images_dir)
            client.makedirs(f"{nas_proj_dir}/annotations")
            client.makedirs(f"{nas_proj_dir}/manifests")
            client.makedirs(f"{nas_proj_dir}/exports")

            for idx, c in enumerate(images_cat, start=1):
                clean_name = f"cat_{idx:02d}.jpg"
                dst = f"{nas_images_dir}/{clean_name}"
                client.copy_file(c["nas_path"], dst)
                images.append({"filename": clean_name, "stem": f"cat_{idx:02d}", "width": c["width"], "height": c["height"], "class": "cat"})

            for idx, d in enumerate(images_dog, start=1):
                clean_name = f"dog_{idx:02d}.jpg"
                dst = f"{nas_images_dir}/{clean_name}"
                client.copy_file(d["nas_path"], dst)
                images.append({"filename": clean_name, "stem": f"dog_{idx:02d}", "width": d["width"], "height": d["height"], "class": "dog"})

            client.delete_tree("ai_data_collection/tmp_cat_src")
            client.delete_tree("ai_data_collection/tmp_dog_src")

        proj_id, ds_id = self._create_project_and_dataset(proj_name, task_type, labels)

        with session_scope() as db:
            assign = create_atomic_assignment(
                db=db,
                dataset_id=ds_id,
                directory_scope="images",
                scope_type="RECURSIVE",
                annotator_id=self.annotator_id,
                creator_id=self.admin_id,
                requested_count=10,
                idempotency_key=f"assign_ic_{uuid.uuid4().hex[:8]}",
            )
            assign_id = assign.id
            db.commit()

        with session_scope() as db:
            prepare_assignment_workspace(db, assign_id)

        submissions = []
        with session_scope() as db:
            assign = db.get(Assignment, assign_id)
            items = db.query(AssignmentItem).filter(AssignmentItem.assignment_id == assign_id).all()
            for itm in items:
                file_rec = db.get(DatasetFile, itm.file_id)
                img_info = next(im for im in images if im["filename"] == file_rec.basename)
                assigned_class = img_info["class"]

                # Image classification contract: image-level flags, NO mandatory bounding boxes
                anno_json = {
                    "version": "2.4.0",
                    "flags": {
                        "task_type": "CLASSIFICATION",
                        assigned_class: True,
                    },
                    "shapes": [],
                    "imagePath": file_rec.basename,
                    "imageHeight": img_info["height"],
                    "imageWidth": img_info["width"],
                }
                raw_text = json.dumps(anno_json)
                content_hash = compute_sha256(raw_text.encode("utf-8"))

                valid, err = validate_xanylabeling_schema(anno_json, task_type=task_type)
                assert valid, f"Classification validation failed: {err}"

                sub = AnnotationSubmission(
                    assignment_id=assign_id,
                    file_id=itm.file_id,
                    annotator_id=self.annotator_id,
                    ownership_generation=assign.lease_generation,
                    idempotency_key=f"sub_ic_{itm.file_id}_{uuid.uuid4().hex[:6]}",
                    content_hash=content_hash,
                    raw_content=raw_text,
                    validation_state="VALID",
                )
                db.add(sub)
                db.flush()
                submissions.append(sub.id)
            db.commit()

        with session_scope() as db:
            upload_and_verify_annotations_batch(db, submissions)

        with session_scope() as db:
            admin_user = db.get(User, self.admin_id)
            approve_completion(assign_id, current_user=admin_user, db=db)

        # Test Export
        export_results = {}
        with session_scope() as db:
            res = ProjectService.export_project(db, proj_id, export_format="CLASSIFICATION")
            zip_p = Path(res["zip_path"])
            assert zip_p.exists()
            with tempfile.TemporaryDirectory() as td:
                with zipfile.ZipFile(zip_p, "r") as zf:
                    zf.extractall(td)
                    # Check folder per class and manifest
                    cats_dir = Path(td) / "cat"
                    dogs_dir = Path(td) / "dog"
                    manifest_csv = Path(td) / "manifest.csv"
                    assert cats_dir.exists() and len(list(cats_dir.glob("*.jpg"))) == 5
                    assert dogs_dir.exists() and len(list(dogs_dir.glob("*.jpg"))) == 5
                    assert manifest_csv.exists()
            export_results["CLASSIFICATION"] = res

        self.results["QA_Image_Classification"] = {
            "project_id": str(proj_id),
            "dataset_id": ds_id,
            "assignment_id": assign_id,
            "images_count": len(images),
            "exports": export_results,
            "status": "PASS",
        }
        logger.info("✓ QA_Image_Classification PASSED ALL VERIFICATIONS")

    # --------------------------------------------------------------------------
    # 5. OCR & TEXT RECOGNITION
    # --------------------------------------------------------------------------
    def test_ocr(self):
        logger.info("\n>>> TESTING TASK TYPE: OCR & TEXT RECOGNITION <<<")
        proj_name = "QA_OCR"
        task_type = "OCR"
        labels = ["text_region"]

        images = self._setup_project_on_nas(
            proj_name=proj_name,
            src_dir="ai_data_collection/testing_image/shipping-containers-da3b/images",
            max_imgs=10,
        )

        proj_id, ds_id = self._create_project_and_dataset(proj_name, task_type, labels)

        with session_scope() as db:
            assign = create_atomic_assignment(
                db=db,
                dataset_id=ds_id,
                directory_scope="images",
                scope_type="RECURSIVE",
                annotator_id=self.annotator_id,
                creator_id=self.admin_id,
                requested_count=10,
                idempotency_key=f"assign_ocr_{uuid.uuid4().hex[:8]}",
            )
            assign_id = assign.id
            db.commit()

        with session_scope() as db:
            prepare_assignment_workspace(db, assign_id)

        container_codes = [
            "MSKU 729104-5", "TGHU 183920-1", "CMAU 542019-8", "MEDU 839201-4",
            "PONU 128492-0", "HLXU 492810-7", "OOCU 918230-6", "SUDU 382910-2",
            "TEMU 582910-3", "TRHU 938201-9",
        ]

        submissions = []
        with session_scope() as db:
            assign = db.get(Assignment, assign_id)
            items = db.query(AssignmentItem).filter(AssignmentItem.assignment_id == assign_id).all()
            for idx, itm in enumerate(items):
                file_rec = db.get(DatasetFile, itm.file_id)
                img_info = next(im for im in images if im["filename"] == file_rec.basename)
                w, h = img_info["width"], img_info["height"]
                code = container_codes[idx % len(container_codes)]

                # OCR Contract: oriented text region + ground-truth transcribed string
                shapes = [
                    {
                        "label": "text_region",
                        "shape_type": "polygon",
                        "points": [
                            [w * 0.40, h * 0.25],
                            [w * 0.85, h * 0.25],
                            [w * 0.85, h * 0.35],
                            [w * 0.40, h * 0.35],
                        ],
                        "description": code,
                        "flags": {"auto_annotated": False, "text": code},
                    }
                ]
                anno_json = {
                    "version": "2.4.0",
                    "flags": {"task_type": "OCR"},
                    "shapes": shapes,
                    "imagePath": file_rec.basename,
                    "imageHeight": h,
                    "imageWidth": w,
                }
                raw_text = json.dumps(anno_json)
                content_hash = compute_sha256(raw_text.encode("utf-8"))

                valid, err = validate_xanylabeling_schema(anno_json, task_type=task_type)
                assert valid, f"OCR validation failed: {err}"

                sub = AnnotationSubmission(
                    assignment_id=assign_id,
                    file_id=itm.file_id,
                    annotator_id=self.annotator_id,
                    ownership_generation=assign.lease_generation,
                    idempotency_key=f"sub_ocr_{itm.file_id}_{uuid.uuid4().hex[:6]}",
                    content_hash=content_hash,
                    raw_content=raw_text,
                    validation_state="VALID",
                )
                db.add(sub)
                db.flush()
                submissions.append(sub.id)
            db.commit()

        with session_scope() as db:
            upload_and_verify_annotations_batch(db, submissions)

        with session_scope() as db:
            admin_user = db.get(User, self.admin_id)
            approve_completion(assign_id, current_user=admin_user, db=db)

        export_results = {}
        with session_scope() as db:
            res = ProjectService.export_project(db, proj_id, export_format="OCR")
            zip_p = Path(res["zip_path"])
            assert zip_p.exists()
            with tempfile.TemporaryDirectory() as td:
                with zipfile.ZipFile(zip_p, "r") as zf:
                    zf.extractall(td)
                    t_json = Path(td) / "transcriptions.json"
                    assert t_json.exists()
                    t_data = json.loads(t_json.read_text())
                    assert len(t_data) == 10
            export_results["OCR"] = res

        self.results["QA_OCR"] = {
            "project_id": str(proj_id),
            "dataset_id": ds_id,
            "assignment_id": assign_id,
            "images_count": len(images),
            "exports": export_results,
            "status": "PASS",
        }
        logger.info("✓ QA_OCR PASSED ALL VERIFICATIONS")

    # --------------------------------------------------------------------------
    # 6. KEYPOINT & POSE ESTIMATION
    # --------------------------------------------------------------------------
    def test_keypoint_pose(self):
        logger.info("\n>>> TESTING TASK TYPE: KEYPOINT & POSE ESTIMATION <<<")
        proj_name = "QA_Keypoint_Pose"
        task_type = "KEYPOINT"
        labels = ["left_eye", "right_eye", "nose", "left_mouth", "right_mouth"]

        images = self._setup_project_on_nas(
            proj_name=proj_name,
            src_dir="ai_data_collection/100_celebs_faces_bank_dataset/Registration_celebs_faces",
            max_imgs=10,
        )

        proj_id, ds_id = self._create_project_and_dataset(proj_name, task_type, labels)

        with session_scope() as db:
            assign = create_atomic_assignment(
                db=db,
                dataset_id=ds_id,
                directory_scope="images",
                scope_type="RECURSIVE",
                annotator_id=self.annotator_id,
                creator_id=self.admin_id,
                requested_count=10,
                idempotency_key=f"assign_kp_{uuid.uuid4().hex[:8]}",
            )
            assign_id = assign.id
            db.commit()

        with session_scope() as db:
            prepare_assignment_workspace(db, assign_id)

        submissions = []
        with session_scope() as db:
            assign = db.get(Assignment, assign_id)
            items = db.query(AssignmentItem).filter(AssignmentItem.assignment_id == assign_id).all()
            for itm in items:
                file_rec = db.get(DatasetFile, itm.file_id)
                img_info = next(im for im in images if im["filename"] == file_rec.basename)
                w, h = img_info["width"], img_info["height"]

                # Keypoint Contract: Landmark point coordinates with visibility states
                shapes = [
                    {"label": "left_eye", "shape_type": "point", "points": [[w * 0.38, h * 0.40]], "flags": {"visibility": 2}},
                    {"label": "right_eye", "shape_type": "point", "points": [[w * 0.62, h * 0.40]], "flags": {"visibility": 2}},
                    {"label": "nose", "shape_type": "point", "points": [[w * 0.50, h * 0.52]], "flags": {"visibility": 2}},
                    {"label": "left_mouth", "shape_type": "point", "points": [[w * 0.42, h * 0.65]], "flags": {"visibility": 2}},
                    {"label": "right_mouth", "shape_type": "point", "points": [[w * 0.58, h * 0.65]], "flags": {"visibility": 2}},
                ]
                anno_json = {
                    "version": "2.4.0",
                    "flags": {"task_type": "KEYPOINT"},
                    "shapes": shapes,
                    "imagePath": file_rec.basename,
                    "imageHeight": h,
                    "imageWidth": w,
                }
                raw_text = json.dumps(anno_json)
                content_hash = compute_sha256(raw_text.encode("utf-8"))

                valid, err = validate_xanylabeling_schema(anno_json, task_type=task_type)
                assert valid, f"Keypoint validation failed: {err}"

                sub = AnnotationSubmission(
                    assignment_id=assign_id,
                    file_id=itm.file_id,
                    annotator_id=self.annotator_id,
                    ownership_generation=assign.lease_generation,
                    idempotency_key=f"sub_kp_{itm.file_id}_{uuid.uuid4().hex[:6]}",
                    content_hash=content_hash,
                    raw_content=raw_text,
                    validation_state="VALID",
                )
                db.add(sub)
                db.flush()
                submissions.append(sub.id)
            db.commit()

        with session_scope() as db:
            upload_and_verify_annotations_batch(db, submissions)

        with session_scope() as db:
            admin_user = db.get(User, self.admin_id)
            approve_completion(assign_id, current_user=admin_user, db=db)

        export_results = {}
        with session_scope() as db:
            res = ProjectService.export_project(db, proj_id, export_format="KEYPOINT")
            zip_p = Path(res["zip_path"])
            assert zip_p.exists()
            with tempfile.TemporaryDirectory() as td:
                with zipfile.ZipFile(zip_p, "r") as zf:
                    zf.extractall(td)
                    kp_json = Path(td) / "annotations" / "person_keypoints.json"
                    assert kp_json.exists()
                    kp_data = json.loads(kp_json.read_text())
                    assert len(kp_data["annotations"]) == 10
            export_results["KEYPOINT"] = res

        self.results["QA_Keypoint_Pose"] = {
            "project_id": str(proj_id),
            "dataset_id": ds_id,
            "assignment_id": assign_id,
            "images_count": len(images),
            "exports": export_results,
            "status": "PASS",
        }
        logger.info("✓ QA_Keypoint_Pose PASSED ALL VERIFICATIONS")


if __name__ == "__main__":
    tester = AnnotationPlatformQATester()
    tester.run_all()
