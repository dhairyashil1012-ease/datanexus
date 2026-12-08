import hashlib
import json
import logging
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, Optional, Tuple, List
from sqlalchemy.orm import Session
from app.annotation.models import (
    Assignment,
    AssignmentItem,
    DatasetFile,
    AnnotationSubmission,
    ActiveImageClaim,
    Dataset,
)
from app.annotation.config import settings

logger = logging.getLogger(__name__)


def validate_xanylabeling_schema(data: Dict[str, Any], task_type: Optional[str] = None) -> Tuple[bool, Optional[str]]:
    """
    Validate that dictionary adheres to XAnyLabeling annotation schema and specific task contract.
    Supports:
      - OBJECT_DETECTION
      - INSTANCE_SEGMENTATION
      - SEMANTIC_SEGMENTATION
      - CLASSIFICATION / IMAGE_CLASSIFICATION
      - OCR / TEXT_RECOGNITION
      - KEYPOINT / KEYPOINT_POSE
    """
    if not isinstance(data, dict):
        return False, "Root annotation payload must be a JSON object"

    tt = (task_type or data.get("flags", {}).get("task_type") or "").upper().strip()

    # 1. Image Classification: shapes can be empty if image-level flags/categories exist
    if tt in ("CLASSIFICATION", "IMAGE_CLASSIFICATION"):
        flags = data.get("flags", {})
        shapes = data.get("shapes", [])
        has_flag_label = any(k for k, v in flags.items() if v is True and k != "task_type") or "category" in flags or "class" in flags or "label" in flags
        has_shape_label = any(isinstance(s, dict) and s.get("label") for s in shapes) if isinstance(shapes, list) else False
        if not has_flag_label and not has_shape_label and not shapes:
            return False, "Classification task requires at least one image-level category tag in 'flags' or 'shapes'"
        return True, None

    # For other tasks, shapes list is expected
    if "shapes" not in data or not isinstance(data.get("shapes"), list):
        return False, "Missing or invalid 'shapes' list in annotation JSON"

    shapes = data.get("shapes", [])

    # Negative / background images are permitted with empty shapes
    if len(shapes) == 0:
        if data.get("mask_base64") or data.get("mask_path"):
            pass
        elif data.get("flags", {}).get("background") or data.get("flags", {}).get("negative"):
            return True, None
        elif tt == "SEMANTIC_SEGMENTATION":
            if not data.get("mask_base64") and not data.get("mask_path") and not data.get("mask"):
                return False, "Semantic segmentation requires pixel mask ('mask_base64'/'mask_path') or semantic region shapes"

    # 2. Semantic Segmentation contract
    if tt in ("SEMANTIC_SEGMENTATION",):
        has_mask_ref = bool(data.get("mask_path") or data.get("mask_base64") or data.get("mask"))
        has_shapes = len(shapes) > 0 and all(isinstance(s, dict) and s.get("label") for s in shapes)
        if not has_mask_ref and not has_shapes:
            return False, "Semantic segmentation requires a valid pixel-level mask ('mask_base64' / 'mask_path') or semantic polygon regions"
        if data.get("mask_base64"):
            import base64
            try:
                raw_mask = base64.b64decode(data["mask_base64"])
                if len(raw_mask) < 8:
                    return False, "Semantic segmentation mask_base64 contains insufficient bytes"
            except Exception as e:
                return False, f"Semantic segmentation mask_base64 decode error: {e}"
        for idx, s in enumerate(shapes):
            if not isinstance(s, dict) or "label" not in s:
                return False, f"Semantic segmentation shape at index {idx} missing 'label'"
        return True, None

    # 3. Instance Segmentation contract
    elif tt in ("INSTANCE_SEGMENTATION", "SEGMENTATION"):
        for idx, s in enumerate(shapes):
            if not isinstance(s, dict):
                return False, f"Shape at index {idx} is not an object"
            if not s.get("label"):
                return False, f"Instance segmentation shape {idx} missing 'label'"
            st = s.get("shape_type", "polygon").lower()
            pts = s.get("points", [])
            if not isinstance(pts, list):
                return False, f"Instance segmentation shape {idx} missing points list"
            if st == "polygon" and len(pts) < 3:
                return False, f"Instance segmentation polygon at index {idx} requires at least 3 points, got {len(pts)}"
        return True, None

    # 4. Object Detection contract
    elif tt in ("OBJECT_DETECTION", "DETECTION"):
        for idx, s in enumerate(shapes):
            if not isinstance(s, dict):
                return False, f"Shape at index {idx} is not an object"
            if not s.get("label"):
                return False, f"Object detection shape {idx} missing 'label'"
            pts = s.get("points", [])
            if not isinstance(pts, list) or len(pts) < 2:
                return False, f"Object detection bounding box {idx} requires coordinate points (min 2 points), got {len(pts) if isinstance(pts, list) else 'invalid'}"
        return True, None

    # 5. OCR & Text Recognition contract
    elif tt in ("OCR", "TEXT_RECOGNITION", "OCR_TEXT_RECOGNITION"):
        for idx, s in enumerate(shapes):
            if not isinstance(s, dict):
                return False, f"Shape at index {idx} is not an object"
            desc = s.get("description") or s.get("flags", {}).get("text") or s.get("text") or s.get("label")
            if not desc:
                return False, f"OCR shape {idx} requires recognized text in 'description', 'flags.text', or 'label'"
            pts = s.get("points", [])
            if not isinstance(pts, list) or len(pts) < 2:
                return False, f"OCR text region {idx} requires bounding points"
        return True, None

    # 6. Keypoint & Pose Estimation contract
    elif tt in ("KEYPOINT", "KEYPOINT_POSE", "POSE"):
        for idx, s in enumerate(shapes):
            if not isinstance(s, dict):
                return False, f"Shape at index {idx} is not an object"
            if not s.get("label"):
                return False, f"Keypoint shape {idx} missing keypoint label"
            pts = s.get("points", [])
            if not isinstance(pts, list) or len(pts) == 0:
                return False, f"Keypoint shape {idx} requires points coordinate"
        return True, None

    # Default fallback: basic schema validation
    for idx, shape in enumerate(shapes):
        if not isinstance(shape, dict):
            return False, f"Shape at index {idx} is not an object"
        if "label" not in shape or not isinstance(shape["label"], str):
            return False, f"Shape at index {idx} is missing valid string 'label'"
        if "points" not in shape or not isinstance(shape["points"], list):
            return False, f"Shape at index {idx} is missing 'points' coordinate list"

    return True, None


def extract_or_generate_mask_bytes(sub_raw_content: str, clean_subpath: str, task_type: Optional[str] = None) -> Optional[bytes]:
    """
    Extract or generate pixel-level PNG mask bytes from annotation payload.
    Supports:
    1. Direct 'mask_base64' in JSON.
    2. Rasterization of semantic polygon contours into a genuine PNG mask.
    """
    if not sub_raw_content:
        return None
    try:
        raw_data = json.loads(sub_raw_content)
        # 1. Direct mask_base64
        if raw_data.get("mask_base64"):
            import base64
            mask_bytes = base64.b64decode(raw_data["mask_base64"])
            if len(mask_bytes) > 8:
                return mask_bytes

        # 2. Check task type
        tt = (task_type or raw_data.get("flags", {}).get("task_type") or "").upper().strip()
        if tt == "SEMANTIC_SEGMENTATION":
            img_w = raw_data.get("imageWidth") or 640
            img_h = raw_data.get("imageHeight") or 480
            shapes = raw_data.get("shapes", [])
            if shapes:
                import cv2
                import numpy as np
                import io
                from PIL import Image
                mask_arr = np.zeros((img_h, img_w), dtype=np.uint8)
                for s_idx, shape in enumerate(shapes):
                    pts = shape.get("points", [])
                    if pts and len(pts) >= 3:
                        pts_np = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
                        cls_id = int(shape.get("class_id", s_idx + 1))
                        cv2.fillPoly(mask_arr, [pts_np], color=cls_id)
                pil_mask = Image.fromarray(mask_arr, mode="L")
                buf = io.BytesIO()
                pil_mask.save(buf, format="PNG")
                return buf.getvalue()
    except Exception as exc:
        logger.warning(f"Error extracting mask bytes for {clean_subpath}: {exc}")
    return None


def upload_and_verify_annotation(
    db: Session,
    submission_id: int,
    mock_base_dir: Optional[Path] = None,
) -> bool:
    """
    Process an annotation submission:
    1. Verify ownership generation and lease.
    2. Check for remote conflicts.
    3. Write and verify upload on storage target.
    4. Update item status to VERIFIED_COMPLETE.
    5. Check if entire assignment is finished and mark COMPLETED.
    """
    sub = db.query(AnnotationSubmission).filter(AnnotationSubmission.id == submission_id).first()
    if not sub:
        raise ValueError(f"Submission {submission_id} not found")

    assignment = db.query(Assignment).filter(Assignment.id == sub.assignment_id).first()
    if not assignment:
        raise ValueError("Assignment missing for submission")

    if assignment.lease_generation != sub.ownership_generation:
        sub.validation_state = "STALE_GENERATION"
        sub.error = f"Submission ownership generation {sub.ownership_generation} does not match active lease {assignment.lease_generation}"
        db.commit()
        raise ValueError(sub.error)

    item = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.file_id == sub.file_id,
        )
        .first()
    )
    if not item:
        raise ValueError("Assignment item missing")

    file_record = db.query(DatasetFile).filter(DatasetFile.id == sub.file_id).first()
    dataset = db.query(Dataset).filter(Dataset.id == assignment.dataset_id).first()
    if not file_record or not dataset:
        raise ValueError("File or Dataset record missing")

    # Target path calculation
    # e.g., image: folder/sub/img01.jpg -> json: folder/sub/img01.json
    clean_subpath = file_record.normalized_path
    if clean_subpath.startswith("images/"):
        clean_subpath = clean_subpath[len("images/"):].lstrip("/")
    image_p = Path(clean_subpath)
    json_rel_path = image_p.with_suffix(".json").as_posix()

    from app.annotation.nas_service import is_local_dataset_path, resolve_local_storage_path

    rclone_cfg = Path(settings.RCLONE_CONFIG_PATH)
    local_dataset = is_local_dataset_path(dataset.remote_path)
    is_mock = mock_base_dir is not None or local_dataset or not rclone_cfg.exists() or rclone_cfg.stat().st_size == 0

    if settings.ANNOTATION_OUTPUT_POLICY == "SIDECAR_PUBLISH":
        target_rel_dir = dataset.remote_path.strip("/")
    else:
        # Save JSON directly in images directory alongside the image files
        target_rel_dir = f"{assignment.workspace_path}/images"

    target_json_path = f"{target_rel_dir}/{json_rel_path}"

    payload_bytes = sub.raw_content.encode("utf-8") if sub.raw_content else b"{}"
    calc_hash = hashlib.sha256(payload_bytes).hexdigest()

    # Extract/generate mask if semantic segmentation or mask payload is present
    task_type = None
    if assignment.dataset and assignment.dataset.project:
        task_type = assignment.dataset.project.task_type
    mask_bytes = extract_or_generate_mask_bytes(sub.raw_content, clean_subpath, task_type)
    mask_stem = image_p.stem

    if is_mock:
        final_file = resolve_local_storage_path(
            target_json_path,
            mock_base_dir=mock_base_dir,
            local_dataset=local_dataset,
        )
        final_file.parent.mkdir(parents=True, exist_ok=True)

        # Conflict check if publishing to dataset root
        if settings.ANNOTATION_OUTPUT_POLICY == "SIDECAR_PUBLISH" and final_file.exists():
            existing_hash = hashlib.sha256(final_file.read_bytes()).hexdigest()
            if existing_hash != calc_hash:
                item.item_state = "CONFLICT"
                item.error = "Remote sidecar annotation exists and has differing content"
                sub.validation_state = "CONFLICT"
                sub.error = item.error
                db.commit()
                return False

        final_file.write_bytes(payload_bytes)

        # Verify
        if not final_file.exists() or final_file.stat().st_size != len(payload_bytes):
            raise RuntimeError("Verification failed: written file size mismatch")

        if mask_bytes:
            mask_dest = resolve_local_storage_path(
                f"{assignment.workspace_path}/masks/{mask_stem}.png",
                mock_base_dir=mock_base_dir,
                local_dataset=local_dataset,
            )
            mask_dest.parent.mkdir(parents=True, exist_ok=True)
            mask_dest.write_bytes(mask_bytes)
            # Also in main dataset masks dir
            ds_mask_dest = resolve_local_storage_path(
                f"{dataset.remote_path.strip('/')}/masks/{mask_stem}.png",
                mock_base_dir=mock_base_dir,
                local_dataset=local_dataset,
            )
            ds_mask_dest.parent.mkdir(parents=True, exist_ok=True)
            ds_mask_dest.write_bytes(mask_bytes)

    else:
        # Real Rclone upload
        import tempfile
        with tempfile.NamedTemporaryFile("wb", delete=False) as tf:
            tf.write(payload_bytes)
            tmp_local = tf.name

        try:
            remote_target = f"{dataset.remote_name}:{target_json_path}"
            copy_cmd = [
                settings.RCLONE_BIN,
                "copyto",
                tmp_local,
                remote_target,
            ]
            if settings.RCLONE_CONFIG_PATH and Path(settings.RCLONE_CONFIG_PATH).exists():
                copy_cmd += ["--config", settings.RCLONE_CONFIG_PATH]

            res = subprocess.run(copy_cmd, capture_output=True, text=True, timeout=120)
            if res.returncode != 0:
                raise RuntimeError(f"Rclone annotation upload failed: {res.stderr[:500]}")

            # Verify existence and size via lsjson
            v_cmd = [
                settings.RCLONE_BIN,
                "lsjson",
                remote_target,
            ]
            if settings.RCLONE_CONFIG_PATH and Path(settings.RCLONE_CONFIG_PATH).exists():
                v_cmd += ["--config", settings.RCLONE_CONFIG_PATH]

            vres = subprocess.run(v_cmd, capture_output=True, text=True, timeout=60)
            if vres.returncode != 0:
                raise RuntimeError(f"Rclone verification failed: {vres.stderr[:500]}")

            vdata = json.loads(vres.stdout or "[]")
            if not vdata or int(vdata[0].get("Size", -1)) != len(payload_bytes):
                raise RuntimeError("Uploaded annotation size mismatch on remote target")

            # Upload mask file if present
            if mask_bytes:
                with tempfile.NamedTemporaryFile("wb", delete=False, suffix=".png") as mtf:
                    mtf.write(mask_bytes)
                    tmp_mask_local = mtf.name
                try:
                    for dest_mask_dir in [f"{assignment.workspace_path}/masks", f"{dataset.remote_path.strip('/')}/masks"]:
                        m_target = f"{dataset.remote_name}:{dest_mask_dir}/{mask_stem}.png"
                        m_copy_cmd = [settings.RCLONE_BIN, "copyto", tmp_mask_local, m_target]
                        if settings.RCLONE_CONFIG_PATH and Path(settings.RCLONE_CONFIG_PATH).exists():
                            m_copy_cmd += ["--config", settings.RCLONE_CONFIG_PATH]
                        subprocess.run(m_copy_cmd, capture_output=True, timeout=120)
                finally:
                    Path(tmp_mask_local).unlink(missing_ok=True)

        finally:
            Path(tmp_local).unlink(missing_ok=True)

    # Mark item submitted for admin review
    item.item_state = "SUBMITTED"
    item.error = None
    if sub.validation_state not in ("APPROVED", "REJECTED"):
        sub.validation_state = "VALID"
    sub.error = None
    db.flush()

    # Check if all items in assignment are completed
    uncompleted_count = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.item_state.in_(["PENDING", "DOWNLOADING", "ANNOTATING"]),
        )
        .count()
    )

    if uncompleted_count == 0 and assignment.status in ["IN_PROGRESS", "READY", "PREPARING"]:
        assignment.status = "SUBMITTED_FOR_REVIEW"
        logger.info(f"Assignment {assignment.id} fully uploaded & verified. Marked SUBMITTED_FOR_REVIEW awaiting master approval.")

    db.commit()
    return True


def upload_and_verify_annotations_batch(
    db: Session,
    submission_ids: List[int],
    mock_base_dir: Optional[Path] = None,
) -> bool:
    """
    Process multiple annotation submissions in ONE single batch operation:
    1. Collects all valid JSON files for the assignment.
    2. Stages them in a local cache directory.
    3. Executes ONE single Rclone copy command to the remote assignment images directory.
    4. Executes ONE single Rclone lsjson check to verify all files at once.
    5. Marks all items VERIFIED_COMPLETE in a single database transaction.
    Reduces NAS operations from 2*N (e.g. 600 requests) to just 2 requests total!
    """
    if not submission_ids:
        return True

    subs = (
        db.query(AnnotationSubmission)
        .filter(AnnotationSubmission.id.in_(submission_ids))
        .all()
    )
    if not subs:
        return True

    assignment_id = subs[0].assignment_id
    assignment = db.query(Assignment).filter(Assignment.id == assignment_id).first()
    if not assignment:
        raise ValueError(f"Assignment {assignment_id} missing")

    dataset = db.query(Dataset).filter(Dataset.id == assignment.dataset_id).first()
    if not dataset:
        raise ValueError("Dataset missing")

    file_ids = [s.file_id for s in subs]
    files_map = {
        f.id: f
        for f in db.query(DatasetFile).filter(DatasetFile.id.in_(file_ids)).all()
    }
    items_map = {
        it.file_id: it
        for it in db.query(AssignmentItem).filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.file_id.in_(file_ids),
        ).all()
    }

    # Staging directory for this batch
    cache_base = Path(os.getenv("CONTROLLER_CACHE_DIR", "/app/work_data/controller_cache"))
    batch_staging_dir = cache_base / f"assignment_{assignment.id}" / "staged_annotations"

    # Rebuild staging from this batch's database submissions only.
    # Prevent stale files from previous failed attempts being uploaded again.
    shutil.rmtree(batch_staging_dir, ignore_errors=True)
    batch_staging_dir.mkdir(parents=True, exist_ok=True)

    expected_files: Dict[str, int] = {}
    valid_subs = []

    for sub in subs:
        file_rec = files_map.get(sub.file_id)
        item = items_map.get(sub.file_id)
        if not file_rec or not item:
            continue

        if assignment.lease_generation != sub.ownership_generation:
            sub.validation_state = "STALE_GENERATION"
            sub.error = f"Stale lease generation {sub.ownership_generation}"
            continue

        clean_subpath = file_rec.normalized_path
        if clean_subpath.startswith("images/"):
            clean_subpath = clean_subpath[len("images/"):].lstrip("/")
        json_rel_path = Path(clean_subpath).with_suffix(".json").as_posix()

        local_file = batch_staging_dir / json_rel_path
        local_file.parent.mkdir(parents=True, exist_ok=True)
        payload_bytes = sub.raw_content.encode("utf-8") if sub.raw_content else b"{}"
        local_file.write_bytes(payload_bytes)

        expected_files[json_rel_path] = len(payload_bytes)
        valid_subs.append((sub, item, json_rel_path))

        # Extract and stage mask bytes if semantic segmentation or mask payload is present
        task_type = None
        if assignment.dataset and assignment.dataset.project:
            task_type = assignment.dataset.project.task_type
        mask_bytes = extract_or_generate_mask_bytes(sub.raw_content, clean_subpath, task_type)
        if mask_bytes:
            stem = Path(clean_subpath).stem
            mask_filename = f"{stem}.png"
            # Stage alongside JSON in batch_staging_dir
            (batch_staging_dir / mask_filename).write_bytes(mask_bytes)
            expected_files[mask_filename] = len(mask_bytes)
            # Stage in dedicated masks folder
            batch_masks_dir = cache_base / f"assignment_{assignment.id}" / "staged_masks"
            batch_masks_dir.mkdir(parents=True, exist_ok=True)
            (batch_masks_dir / mask_filename).write_bytes(mask_bytes)

    if not valid_subs:
        db.commit()
        return True

    from app.annotation.nas_service import is_local_dataset_path, resolve_local_storage_path

    rclone_cfg = Path(settings.RCLONE_CONFIG_PATH)
    local_dataset = is_local_dataset_path(dataset.remote_path)
    is_mock = mock_base_dir is not None or local_dataset or not rclone_cfg.exists() or rclone_cfg.stat().st_size == 0
    workspace_path = assignment.workspace_path or f"assignments/assignment_{assignment.id}"

    if is_mock:
        ws_dir = resolve_local_storage_path(
            workspace_path,
            mock_base_dir=mock_base_dir,
            local_dataset=local_dataset,
        )
        ws_images = ws_dir / "images"
        ws_masks = ws_dir / "masks"
        ds_masks = resolve_local_storage_path(
            f"{dataset.remote_path.strip('/')}/masks",
            mock_base_dir=mock_base_dir,
            local_dataset=local_dataset,
        )
        ws_images.mkdir(parents=True, exist_ok=True)
        for sub, item, json_rel_path in valid_subs:
            dst = ws_images / json_rel_path
            dst.parent.mkdir(parents=True, exist_ok=True)
            src = batch_staging_dir / json_rel_path
            shutil.copy2(str(src), str(dst))
            if not dst.exists() or dst.stat().st_size != expected_files[json_rel_path]:
                raise RuntimeError(f"Batch verification size mismatch for {dst}")
            stem = Path(json_rel_path).stem
            src_mask = batch_staging_dir / f"{stem}.png"
            if src_mask.exists():
                ws_masks.mkdir(parents=True, exist_ok=True)
                ds_masks.mkdir(parents=True, exist_ok=True)
                shutil.copy2(str(src_mask), str(ws_masks / f"{stem}.png"))
                shutil.copy2(str(src_mask), str(ds_masks / f"{stem}.png"))
        batch_masks_dir = cache_base / f"assignment_{assignment.id}" / "staged_masks"
        shutil.rmtree(batch_masks_dir, ignore_errors=True)
    else:
        # Real Rclone: Single batch copy + single verify
        config_path = str(rclone_cfg)
        try:
            from app.annotation.nas_service import resolve_rclone_config_path
            config_path = resolve_rclone_config_path()
        except Exception:
            pass

        remote_target = f"{dataset.remote_name}:{workspace_path}/images"

        copy_cmd = [
            settings.RCLONE_BIN,
            "copy",
            str(batch_staging_dir),
            remote_target,
            "--transfers", str(settings.RCLONE_TRANSFERS),
            "--checkers", str(settings.RCLONE_CHECKERS),
            "--timeout", settings.RCLONE_TIMEOUT,
            "--contimeout", settings.RCLONE_CONNECT_TIMEOUT,
        ]
        if os.path.exists(config_path) and os.path.getsize(config_path) > 0:
            copy_cmd += ["--config", config_path]

        res = subprocess.run(copy_cmd, capture_output=True, text=True, timeout=300)
        if res.returncode != 0:
            raise RuntimeError(f"Rclone batch annotation copy failed (code {res.returncode}): {res.stderr[:500]}")

        # Also copy masks to dedicated remote masks directories
        batch_masks_dir = cache_base / f"assignment_{assignment.id}" / "staged_masks"
        if batch_masks_dir.exists() and any(batch_masks_dir.iterdir()):
            for dest_dir in [f"{workspace_path}/masks", f"{dataset.remote_path.strip('/')}/masks"]:
                remote_masks_target = f"{dataset.remote_name}:{dest_dir}"
                copy_masks_cmd = [
                    settings.RCLONE_BIN, "copy", str(batch_masks_dir), remote_masks_target,
                    "--transfers", str(settings.RCLONE_TRANSFERS), "--checkers", str(settings.RCLONE_CHECKERS),
                    "--timeout", settings.RCLONE_TIMEOUT, "--contimeout", settings.RCLONE_CONNECT_TIMEOUT,
                ]
                if os.path.exists(config_path) and os.path.getsize(config_path) > 0:
                    copy_masks_cmd += ["--config", config_path]
                subprocess.run(copy_masks_cmd, capture_output=True, timeout=180)
            shutil.rmtree(batch_masks_dir, ignore_errors=True)

        # Verify only files belonging to this batch.
        # One Rclone process replaces one process per JSON file.
        import tempfile

        verify_manifest_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",

                delete=False,
            ) as manifest_file:

                for relative_path in sorted(expected_files):
                    if "\n" in relative_path or "\r" in relative_path:
                        raise RuntimeError(
                            "Annotation path contains an unsupported newline."
                        )

                    manifest_file.write(relative_path + "\n")

                verify_manifest_path = manifest_file.name

            verify_cmd = [
                settings.RCLONE_BIN,
                "check",
                str(batch_staging_dir),
                remote_target,
                "--one-way",
                "--size-only",
                "--files-from-raw",
                verify_manifest_path,
                "--checkers",
                str(settings.RCLONE_CHECKERS),
                "--timeout",
                settings.RCLONE_TIMEOUT,
                "--contimeout",
                settings.RCLONE_CONNECT_TIMEOUT,
            ]

            if os.path.exists(config_path) and os.path.getsize(config_path) > 0:
                verify_cmd += ["--config", config_path]

            verify_result = subprocess.run(
                verify_cmd,
                capture_output=True,
                text=True,
                timeout=300,
            )

            if verify_result.returncode != 0:
                raise RuntimeError(
                    "Batch annotation verification failed: "
                    f"{(verify_result.stderr or verify_result.stdout)[:1000]}"
                )

        finally:
            if verify_manifest_path:
                Path(verify_manifest_path).unlink(missing_ok=True)

        # Copy staged masks to remote masks directories
        batch_masks_dir = cache_base / f"assignment_{assignment.id}" / "staged_masks"
        if batch_masks_dir.exists() and any(batch_masks_dir.iterdir()):
            for dest_m_dir in [f"{workspace_path}/masks", f"{dataset.remote_path.strip('/')}/masks"]:
                remote_m_target = f"{dataset.remote_name}:{dest_m_dir}"
                m_copy_cmd = [
                    settings.RCLONE_BIN, "copy", str(batch_masks_dir), remote_m_target,
                    "--transfers", str(settings.RCLONE_TRANSFERS),
                    "--checkers", str(settings.RCLONE_CHECKERS),
                    "--timeout", settings.RCLONE_TIMEOUT,
                ]
                if os.path.exists(config_path) and os.path.getsize(config_path) > 0:
                    m_copy_cmd += ["--config", config_path]
                subprocess.run(m_copy_cmd, capture_output=True, timeout=180)
            shutil.rmtree(batch_masks_dir, ignore_errors=True)

    # Clean up local staging directory
    shutil.rmtree(batch_staging_dir, ignore_errors=True)

    # Update database items in one single commit (submitted for admin review)
    for sub, item, _ in valid_subs:
        item.item_state = "SUBMITTED"
        item.error = None
        if sub.validation_state not in ("APPROVED", "REJECTED"):
            sub.validation_state = "VALID"
        sub.error = None

    db.flush()

    # Check if assignment is ready for review
    uncompleted_count = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.item_state.in_(["PENDING", "DOWNLOADING", "ANNOTATING"]),
        )
        .count()
    )
    if uncompleted_count == 0 and assignment.status in ["IN_PROGRESS", "READY", "PREPARING"]:
        assignment.status = "SUBMITTED_FOR_REVIEW"
        logger.info(f"Assignment {assignment.id} fully uploaded & verified. Marked SUBMITTED_FOR_REVIEW awaiting master approval.")

    db.commit()
    logger.info(f"Batch upload completed successfully: {len(valid_subs)} annotations synced to {assignment.workspace_path}/images in 1 batch.")
    return True
