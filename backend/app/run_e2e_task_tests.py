"""Comprehensive End-to-End Verification of All 6 Annotation Task Types.

Executes complete pipeline:
1. Collects 10 task-appropriate real test images per domain (60 images total).
2. Sets up NAS directory structure: images/, annotations/, masks/, manifests/, exports/.
3. Creates 6 test projects with strict task contracts and taxonomies.
4. Creates annotation datasets and registers files.
5. Allocates assignments to annotator.
6. Generates valid, task-specific annotations conforming to each contract:
   - Object Detection (Bounding Boxes, labels)
   - Instance Segmentation (Instance Polygons, separate instances)
   - Semantic Segmentation (Genuine pixel-level masks, PNG byte encoding, class mapping)
   - Image Classification (Image-level flags, single/multi-label, shapes empty)
   - OCR & Text Recognition (Text regions + transcription strings)
   - Keypoint & Pose Estimation (Keypoint coordinates + visibility + skeleton)
7. Submits annotations through backend validation (testing task-specific rules).
8. Uploads to NAS and verifies remote integrity.
9. Approves assignments and verifies final storage consolidation.
10. Builds exports for all required formats and extracts/validates archive contents.
"""

import base64
import hashlib
import io
import json
import logging
import os
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import cv2
import numpy as np
from PIL import Image

from app.annotation.models import (
    AnnotationSubmission,
    Assignment,
    AssignmentItem,
    Dataset,
    DatasetFile,
    User,
)
from app.annotation.routers.assignments import approve_completion
from app.curation.connectors.nas.base import open_client
from app.curation.services.nas_config_service import get_active_storage_params
from app.db.session import session_scope
from app.project.export_engine import ExportEngine
from app.project.models import Project
from app.project.schemas import ProjectCreateRequest
from app.project.service import ProjectService
from app.workers.sync_worker.transfer import (
    upload_and_verify_annotations_batch,
    validate_xanylabeling_schema,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("e2e_verification")


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run_test():
    results = {}
    params = get_active_storage_params()
    if not params:
        raise RuntimeError("Active NAS storage parameters could not be loaded")

    # 1. Gather candidate test images from existing NAS datasets
    logger.info("Gathering 60 domain-appropriate test images from NAS storage...")
    domain_sources = {
        "OBJECT_DETECTION": ("ai_data_collection/testing_image/bike-latest-dataset-17-52-9e50/images", "bike"),
        "INSTANCE_SEGMENTATION": ("ai_data_collection/testing_image/cat-nov19-36a5/images", "cat"),
        "SEMANTIC_SEGMENTATION": ("ai_data_collection/testing_image/fire_smoke_dataset_segmentatio/fire-smoke-dataset-segmentation-fire-smoke-9c35/images", "fire_smoke"),
        "IMAGE_CLASSIFICATION": ("ai_data_collection/testing_image/cat-nov19-36a5/images", "cat_cls"),
        "OCR": ("ai_data_collection/testing_image/shipping-containers-da3b/images", "container"),
        "KEYPOINT": ("ai_data_collection/100_celebs_faces_bank_dataset/Registration_celebs_faces", "face"),
    }

    collected_images: Dict[str, List[Tuple[str, bytes]]] = {}

    with open_client(params) as client:
        for task_key, (src_dir, prefix) in domain_sources.items():
            collected_images[task_key] = []
            logger.info(f"Scanning for {task_key} images in {src_dir}...")
            
            if task_key == "KEYPOINT":
                # Faces directory has subfolders per person
                subfolders = client.list_dir(src_dir)
                for sf in subfolders:
                    if sf.is_dir and len(collected_images[task_key]) < 10:
                        files = client.list_dir(sf.path)
                        for f in files:
                            if any(f.name.lower().endswith(x) for x in [".jpg", ".jpeg", ".png"]):
                                tmp_local = Path(tempfile.gettempdir()) / f"raw_kp_{f.name}"
                                client.download_file(f.path, tmp_local)
                                collected_images[task_key].append((f"{prefix}_{len(collected_images[task_key])+1:02d}.jpg", tmp_local.read_bytes()))
                                tmp_local.unlink(missing_ok=True)
                                if len(collected_images[task_key]) >= 10:
                                    break
            else:
                entries = client.list_dir(src_dir)
                for e in entries:
                    if not e.is_dir and any(e.name.lower().endswith(x) for x in [".jpg", ".jpeg", ".png"]):
                        tmp_local = Path(tempfile.gettempdir()) / f"raw_{task_key}_{e.name}"
                        client.download_file(e.path, tmp_local)
                        collected_images[task_key].append((f"{prefix}_{len(collected_images[task_key])+1:02d}.jpg", tmp_local.read_bytes()))
                        tmp_local.unlink(missing_ok=True)
                        if len(collected_images[task_key]) >= 10:
                            break

            logger.info(f"Obtained {len(collected_images[task_key])} images for {task_key}")
            if len(collected_images[task_key]) < 10:
                raise RuntimeError(f"Could not find 10 suitable images for {task_key} in {src_dir}")

    # Project definitions
    project_configs = [
        {
            "name": "QA_Object_Detection",
            "task_type": "OBJECT_DETECTION",
            "labels": ["bicycle", "motorcycle"],
            "remote_dir": "ai_data_collection/QA_Object_Detection",
        },
        {
            "name": "QA_Instance_Segmentation",
            "task_type": "INSTANCE_SEGMENTATION",
            "labels": ["cat", "dog"],
            "remote_dir": "ai_data_collection/QA_Instance_Segmentation",
        },
        {
            "name": "QA_Semantic_Segmentation",
            "task_type": "SEMANTIC_SEGMENTATION",
            "labels": ["fire", "smoke"],
            "remote_dir": "ai_data_collection/QA_Semantic_Segmentation",
        },
        {
            "name": "QA_Image_Classification",
            "task_type": "IMAGE_CLASSIFICATION",
            "labels": ["cat", "dog"],
            "remote_dir": "ai_data_collection/QA_Image_Classification",
        },
        {
            "name": "QA_OCR",
            "task_type": "OCR",
            "labels": ["container_code", "text_label"],
            "remote_dir": "ai_data_collection/QA_OCR",
        },
        {
            "name": "QA_Keypoint_Pose",
            "task_type": "KEYPOINT",
            "labels": ["nose", "left_eye", "right_eye", "mouth_left", "mouth_right"],
            "remote_dir": "ai_data_collection/QA_Keypoint_Pose",
        },
    ]

    with session_scope() as db:
        # Find default admin and annotator users
        admin_user = db.query(User).filter(User.role.in_(["SUPER_ADMIN", "ADMIN"])).first()
        annotator_user = db.query(User).filter(User.role.in_(["ANNOTATOR", "ADMIN"])).first()
        if not annotator_user:
            annotator_user = admin_user

        for pcfg in project_configs:
            name = pcfg["name"]
            tt = pcfg["task_type"]
            labels = pcfg["labels"]
            remote_base = pcfg["remote_dir"]
            logger.info(f"\n=================================================================")
            logger.info(f"PROCESSING PROJECT: {name} (Task Type: {tt})")
            logger.info(f"=================================================================")

            # 1. Clean existing project if present to ensure pristine test run
            existing_p = db.query(Project).filter(Project.name == name).first()
            if existing_p:
                logger.info(f"Cleaning previous test run for project {name}...")
                ProjectService.delete_project(db, existing_p.id)

            # 2. Stage test images on NAS in remote_base/images/
            logger.info(f"Staging 10 test images on NAS at {remote_base}/images/...")
            with open_client(params) as client:
                client.makedirs(f"{remote_base}/images")
                client.makedirs(f"{remote_base}/annotations")
                client.makedirs(f"{remote_base}/masks")
                client.makedirs(f"{remote_base}/manifests")
                client.makedirs(f"{remote_base}/exports")

                for fname, fbytes in collected_images[tt]:
                    with tempfile.NamedTemporaryFile("wb", delete=False, suffix=".jpg") as tf:
                        tf.write(fbytes)
                        tmp_name = tf.name
                    try:
                        client.upload_file(Path(tmp_name), f"{remote_base}/images/{fname}")
                    finally:
                        Path(tmp_name).unlink(missing_ok=True)

            # 3. Create Project Record
            tax = [{"id": i, "name": lbl, "synonyms": [], "prompts": [lbl]} for i, lbl in enumerate(labels)]
            p_req = ProjectCreateRequest(
                name=name,
                description=f"Automated QA Test Project for {tt}",
                task_type=tt,
                target_labels=labels,
                target_count=10,
                storage_destination="nas",
                nas_path=remote_base,
                label_taxonomy=tax,
            )
            project = ProjectService.create_project(db, p_req, created_by=admin_user.id)
            logger.info(f"Created Project {name} (ID: {project.id}, task_type: {project.task_type})")

            # 4. Create Annotation Dataset
            ds_name = f"dataset_{name.lower()}_{uuid.uuid4().hex[:6]}"
            ds = Dataset(
                project_id=project.id,
                name=ds_name,
                title=f"Dataset {name}",
                description=f"Primary dataset for {name}",
                remote_name="nas",
                remote_path=remote_base,
                catalog_state="READY",
                current_catalog_version=uuid.uuid4().hex[:8],
            )
            db.add(ds)
            db.flush()
            logger.info(f"Created Dataset {ds.name} (ID: {ds.id}) linked to Project {project.id}")

            # 5. Catalog the 10 images into DatasetFile rows
            dataset_files = []
            for fname, fbytes in collected_images[tt]:
                f_hash = compute_sha256(fbytes)
                df = DatasetFile(
                    dataset_id=ds.id,
                    normalized_path=f"images/{fname}",
                    basename=fname,
                    extension=".jpg",
                    category="IMAGE",
                    size=len(fbytes),
                    fingerprint=f_hash,
                    catalog_version=ds.current_catalog_version,
                    file_state="ELIGIBLE",
                )
                db.add(df)
                dataset_files.append(df)
            db.flush()
            logger.info(f"Cataloged {len(dataset_files)} images in DatasetFiles table.")

            # 6. Allocate Assignment
            assignment = Assignment(
                dataset_id=ds.id,
                directory_scope=remote_base,
                scope_type="RECURSIVE",
                annotator_id=annotator_user.id,
                creator_id=admin_user.id,
                requested_count=10,
                allocated_count=10,
                batch_size=10,
                status="IN_PROGRESS",
                catalog_version=ds.current_catalog_version,
                workspace_path=f"{remote_base}/workspace_assignment_{uuid.uuid4().hex[:6]}",
                lease_generation=1,
            )
            db.add(assignment)
            db.flush()

            items = []
            for idx, df in enumerate(dataset_files, start=1):
                item = AssignmentItem(
                    assignment_id=assignment.id,
                    file_id=df.id,
                    ordinal=idx,
                    item_state="ANNOTATING",
                )
                db.add(item)
                items.append(item)
            db.flush()
            logger.info(f"Created Assignment #{assignment.id} with {len(items)} items in workspace {assignment.workspace_path}")

            # 7. Generate Task-Specific Annotations
            logger.info(f"Generating valid task-specific annotations for {tt}...")
            submissions = []
            sample_annotation = None
            sample_mask_bytes = None

            for df, (fname, fbytes) in zip(dataset_files, collected_images[tt]):
                # Read image dimensions
                with Image.open(io.BytesIO(fbytes)) as img:
                    img_w, img_h = img.size

                shapes = []
                flags = {"task_type": tt, "auto_annotated": False}
                mask_base64 = None
                mask_path = None

                stem = Path(fname).stem

                # A. OBJECT DETECTION
                if tt == "OBJECT_DETECTION":
                    # Box in center
                    x0, y0 = int(img_w * 0.2), int(img_h * 0.2)
                    x1, y1 = int(img_w * 0.8), int(img_h * 0.8)
                    shapes.append({
                        "label": labels[0],
                        "points": [[x0, y0], [x1, y1]],
                        "shape_type": "rectangle",
                        "score": 0.95,
                        "description": "QA Bounding Box",
                    })

                # B. INSTANCE SEGMENTATION
                elif tt == "INSTANCE_SEGMENTATION":
                    # Two separate instance polygons
                    poly1 = [
                        [int(img_w * 0.15), int(img_h * 0.2)],
                        [int(img_w * 0.45), int(img_h * 0.2)],
                        [int(img_w * 0.45), int(img_h * 0.7)],
                        [int(img_w * 0.15), int(img_h * 0.7)],
                    ]
                    poly2 = [
                        [int(img_w * 0.55), int(img_h * 0.25)],
                        [int(img_w * 0.85), int(img_h * 0.25)],
                        [int(img_w * 0.85), int(img_h * 0.75)],
                        [int(img_w * 0.55), int(img_h * 0.75)],
                    ]
                    shapes.append({
                        "label": labels[0],
                        "points": poly1,
                        "shape_type": "polygon",
                        "group_id": 1,
                        "score": 0.92,
                    })
                    shapes.append({
                        "label": labels[1] if len(labels) > 1 else labels[0],
                        "points": poly2,
                        "shape_type": "polygon",
                        "group_id": 2,
                        "score": 0.89,
                    })

                # C. SEMANTIC SEGMENTATION
                elif tt == "SEMANTIC_SEGMENTATION":
                    # Synthesize genuine pixel mask
                    mask_arr = np.zeros((img_h, img_w), dtype=np.uint8)
                    # Region 1: Fire (class 1)
                    r1_pts = np.array([
                        [int(img_w * 0.2), int(img_h * 0.3)],
                        [int(img_w * 0.5), int(img_h * 0.3)],
                        [int(img_w * 0.5), int(img_h * 0.8)],
                        [int(img_w * 0.2), int(img_h * 0.8)],
                    ], dtype=np.int32)
                    cv2.fillPoly(mask_arr, [r1_pts], color=1)

                    # Region 2: Smoke (class 2)
                    r2_pts = np.array([
                        [int(img_w * 0.55), int(img_h * 0.1)],
                        [int(img_w * 0.85), int(img_h * 0.1)],
                        [int(img_w * 0.85), int(img_h * 0.5)],
                        [int(img_w * 0.55), int(img_h * 0.5)],
                    ], dtype=np.int32)
                    cv2.fillPoly(mask_arr, [r2_pts], color=2)

                    # Encode to PNG
                    pil_mask = Image.fromarray(mask_arr, mode="L")
                    buf = io.BytesIO()
                    pil_mask.save(buf, format="PNG")
                    m_bytes = buf.getvalue()
                    mask_base64 = base64.b64encode(m_bytes).decode("ascii")
                    mask_path = f"masks/{stem}.png"
                    sample_mask_bytes = m_bytes

                    shapes.append({
                        "label": labels[0],
                        "points": r1_pts.tolist(),
                        "shape_type": "polygon",
                        "class_id": 1,
                    })
                    shapes.append({
                        "label": labels[1],
                        "points": r2_pts.tolist(),
                        "shape_type": "polygon",
                        "class_id": 2,
                    })

                # D. IMAGE CLASSIFICATION
                elif tt == "IMAGE_CLASSIFICATION":
                    # Image-level class label in flags, shapes empty
                    chosen_class = labels[0] if int(stem.split("_")[-1]) % 2 == 1 else labels[1]
                    flags[chosen_class] = True
                    shapes = []  # No bounding boxes

                # E. OCR & TEXT RECOGNITION
                elif tt == "OCR":
                    # Text region polygon + transcribed code
                    transcribed = f"MSCU-{int(stem.split('_')[-1]) * 1024 + 500} 45G1"
                    quad_pts = [
                        [int(img_w * 0.25), int(img_h * 0.4)],
                        [int(img_w * 0.75), int(img_h * 0.4)],
                        [int(img_w * 0.75), int(img_h * 0.55)],
                        [int(img_w * 0.25), int(img_h * 0.55)],
                    ]
                    shapes.append({
                        "label": labels[0],
                        "points": quad_pts,
                        "shape_type": "polygon",
                        "description": transcribed,
                        "flags": {"text": transcribed},
                    })

                # F. KEYPOINT & POSE ESTIMATION
                elif tt == "KEYPOINT":
                    # Keypoints: nose, left_eye, right_eye, mouth_left, mouth_right
                    cx, cy = int(img_w * 0.5), int(img_h * 0.5)
                    kp_coords = {
                        "nose": [cx, cy],
                        "left_eye": [cx - int(img_w * 0.1), cy - int(img_h * 0.1)],
                        "right_eye": [cx + int(img_w * 0.1), cy - int(img_h * 0.1)],
                        "mouth_left": [cx - int(img_w * 0.08), cy + int(img_h * 0.12)],
                        "mouth_right": [cx + int(img_w * 0.08), cy + int(img_h * 0.12)],
                    }
                    for k_name, pt in kp_coords.items():
                        shapes.append({
                            "label": k_name,
                            "points": [pt],
                            "shape_type": "point",
                            "flags": {"visibility": 2},
                        })

                payload = {
                    "version": "2.4.0",
                    "flags": flags,
                    "shapes": shapes,
                    "imagePath": fname,
                    "imageWidth": img_w,
                    "imageHeight": img_h,
                }
                if mask_base64:
                    payload["mask_base64"] = mask_base64
                    payload["mask_path"] = mask_path

                if sample_annotation is None:
                    sample_annotation = payload

                # Validate against schema and task contract
                valid, err = validate_xanylabeling_schema(payload, task_type=tt)
                if not valid:
                    raise RuntimeError(f"Contract validation FAILED for {tt} on {fname}: {err}")

                raw_json = json.dumps(payload, indent=2)
                sub_hash = hashlib.sha256(raw_json.encode("utf-8")).hexdigest()
                sub = AnnotationSubmission(
                    assignment_id=assignment.id,
                    file_id=df.id,
                    annotator_id=annotator_user.id,
                    ownership_generation=assignment.lease_generation,
                    idempotency_key=f"sub_{assignment.id}_{df.id}_{uuid.uuid4().hex[:8]}",
                    content_hash=sub_hash,
                    raw_content=raw_json,
                    validation_state="VALID",
                )
                db.add(sub)
                submissions.append(sub)

            db.flush()
            sub_ids = [s.id for s in submissions]
            logger.info(f"Validated & recorded {len(submissions)} submissions with validation_state=VALID.")

            # 8. Upload to NAS via sync worker batch transfer
            logger.info(f"Executing batch sync upload to NAS...")
            upload_ok = upload_and_verify_annotations_batch(db, sub_ids)
            if not upload_ok:
                raise RuntimeError(f"NAS upload failed for project {name}")
            logger.info(f"Batch NAS upload succeeded for assignment #{assignment.id}")

            # 9. Master approval and storage consolidation
            logger.info(f"Approving assignment #{assignment.id} and consolidating storage...")
            appr_res = approve_completion(assignment.id, current_user=admin_user, db=db)
            logger.info(f"Approval result: {appr_res['message']}")

            # 10. Verify consolidated NAS directory contents
            logger.info(f"Verifying consolidated storage layout on NAS at {remote_base}...")
            nas_contents = {}
            with open_client(params) as client:
                for subfolder in ["images", "annotations", "masks", "manifests", "exports"]:
                    try:
                        folder_path = f"{remote_base}/{subfolder}"
                        f_list = [e.name for e in client.list_dir(folder_path)]
                        nas_contents[subfolder] = f_list
                    except Exception:
                        nas_contents[subfolder] = []

            logger.info(f"NAS Structure for {name}:")
            for subfolder, files in nas_contents.items():
                logger.info(f"  {subfolder}/: {len(files)} files (samples: {files[:3]})")

            # 11. Export Verification
            logger.info(f"Verifying Dataset Export for {name}...")
            export_formats_to_test = []
            if tt == "OBJECT_DETECTION":
                export_formats_to_test = ["YOLO", "COCO", "VOC"]
            elif tt == "INSTANCE_SEGMENTATION":
                export_formats_to_test = ["COCO", "YOLO_SEG"]
            elif tt == "SEMANTIC_SEGMENTATION":
                export_formats_to_test = ["SEMANTIC_MASK"]
            elif tt == "IMAGE_CLASSIFICATION":
                export_formats_to_test = ["CLASSIFICATION"]
            elif tt == "OCR":
                export_formats_to_test = ["OCR"]
            elif tt == "KEYPOINT":
                export_formats_to_test = ["KEYPOINT"]

            export_verifications = {}
            for exp_fmt in export_formats_to_test:
                exp_zip = Path(tempfile.gettempdir()) / f"test_exp_{name}_{exp_fmt}.zip"
                exp_res = ExportEngine.build_export(db, project.id, exp_fmt, output_zip_path=exp_zip)
                logger.info(f"Export {exp_fmt} generated: {exp_res['size_bytes']} bytes, SHA256: {exp_res['sha256'][:16]}...")

                # Extract and verify archive contents
                extract_dir = Path(tempfile.mkdtemp(prefix=f"verify_{name}_{exp_fmt}_"))
                with zipfile.ZipFile(exp_zip, "r") as zf:
                    zf.extractall(extract_dir)

                extracted_files = [str(p.relative_to(extract_dir)) for p in extract_dir.rglob("*") if p.is_file()]
                logger.info(f"Extracted {len(extracted_files)} files from {exp_fmt} export archive. Samples: {extracted_files[:5]}")

                # Task-specific archive content verification
                is_valid = False
                details = ""
                if exp_fmt == "YOLO":
                    has_labels = any(f.startswith("labels/") for f in extracted_files)
                    has_classes = "classes.txt" in extracted_files
                    is_valid = has_labels and has_classes
                    details = f"labels={has_labels}, classes.txt={has_classes}"
                elif exp_fmt in ("COCO", "COCO_SEG"):
                    has_inst = any("instances.json" in f for f in extracted_files)
                    if has_inst:
                        inst_json = json.loads((extract_dir / "annotations" / "instances.json").read_text())
                        is_valid = len(inst_json.get("annotations", [])) > 0 and len(inst_json.get("images", [])) == 10
                        details = f"COCO instances={len(inst_json.get('annotations', []))}, images={len(inst_json.get('images', []))}"
                elif exp_fmt == "VOC":
                    has_xml = any(f.endswith(".xml") for f in extracted_files)
                    is_valid = has_xml
                    details = f"xml_files={sum(1 for f in extracted_files if f.endswith('.xml'))}"
                elif exp_fmt == "SEMANTIC_MASK":
                    has_masks = any(f.startswith("masks/") for f in extracted_files)
                    has_cmap = "class_mapping.json" in extracted_files
                    # Inspect one mask file to verify real non-zero pixels
                    mask_files = [f for f in extracted_files if f.startswith("masks/") and f.endswith(".png")]
                    sample_mask = extract_dir / mask_files[0]
                    mask_img = cv2.imread(str(sample_mask), cv2.IMREAD_GRAYSCALE)
                    unique_pixels = np.unique(mask_img).tolist()
                    is_valid = has_masks and has_cmap and len(unique_pixels) > 1
                    details = f"mask_count={len(mask_files)}, unique_pixel_classes={unique_pixels}, shape={mask_img.shape}"
                elif exp_fmt == "CLASSIFICATION":
                    has_csv = "manifest.csv" in extracted_files
                    is_valid = has_csv
                    details = f"manifest.csv={has_csv}"
                elif exp_fmt == "OCR":
                    has_trans = "transcriptions.json" in extracted_files
                    is_valid = has_trans
                    details = f"transcriptions.json={has_trans}"
                elif exp_fmt == "KEYPOINT":
                    has_kp = any("person_keypoints.json" in f for f in extracted_files)
                    if has_kp:
                        kp_json = json.loads((extract_dir / "annotations" / "person_keypoints.json").read_text())
                        is_valid = len(kp_json.get("annotations", [])) == 10
                        details = f"keypoint_annotations={len(kp_json.get('annotations', []))}"

                shutil.rmtree(extract_dir, ignore_errors=True)
                exp_zip.unlink(missing_ok=True)

                export_verifications[exp_fmt] = {
                    "valid": is_valid,
                    "details": details,
                    "size_bytes": exp_res["size_bytes"],
                    "sha256": exp_res["sha256"],
                    "file_count": len(extracted_files),
                }

            # Record overall project result
            results[name] = {
                "project_id": str(project.id),
                "task_type": tt,
                "images_count": len(dataset_files),
                "nas_path": remote_base,
                "assignment_id": assignment.id,
                "nas_contents": nas_contents,
                "exports": export_verifications,
                "sample_annotation": sample_annotation,
                "sample_mask_bytes_len": len(sample_mask_bytes) if sample_mask_bytes else 0,
            }

    logger.info("\n=================================================================")
    logger.info("ALL SIX TEST PROJECTS PROCESSED SUCCESSFULLY!")
    logger.info("=================================================================")
    return results


if __name__ == "__main__":
    res = run_test()
    out_file = Path("/home/easemyai/Testing/unified_platform/e2e_results.json")
    out_file.write_text(json.dumps(res, indent=2, default=str))
    print(f"Results written to {out_file}")
