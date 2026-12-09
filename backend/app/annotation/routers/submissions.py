import json
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from app.annotation.database import get_db
from app.annotation.models import (
    Assignment,
    AssignmentItem,
    DatasetFile,
    AnnotationSubmission,
    BackgroundDeclaration,
    SyncJob,
    User,
    AuditEvent,
)
from app.annotation.schemas import (
    AnnotationSubmissionRequest,
    AnnotationSubmissionOut,
    BulkAnnotationSubmissionRequest,
    BulkAnnotationSubmissionOut,
    BackgroundDeclarationRequest,
    BulkBackgroundDeclarationRequest,
    BackgroundApprovalRequest,
)
from app.annotation.dependencies import get_current_user, require_role
from app.workers.sync_worker.transfer import validate_xanylabeling_schema
from app.annotation.config import settings

router = APIRouter(prefix="/submissions", tags=["Submissions & Validation"])


@router.post("", response_model=AnnotationSubmissionOut)
def submit_annotation(
    req: AnnotationSubmissionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    # 1. Idempotency check
    existing = db.query(AnnotationSubmission).filter(AnnotationSubmission.idempotency_key == req.idempotency_key).first()
    if existing:
        return existing

    # 2. Assignment ownership check
    assignment = db.query(Assignment).filter(Assignment.id == req.assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    if current_user.role == "ANNOTATOR" and assignment.annotator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot submit for another user's assignment")

    if assignment.lease_generation != req.ownership_generation:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Stale lease generation {req.ownership_generation}; active generation is {assignment.lease_generation}",
        )

    # 3. Item check
    item = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.file_id == req.file_id,
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file is not part of this assignment")

    if (item.item_state or "").upper() in ("VERIFIED_COMPLETE", "COMPLETED", "DUMPED"):
        latest_existing = (
            db.query(AnnotationSubmission)
            .filter(AnnotationSubmission.assignment_id == assignment.id, AnnotationSubmission.file_id == req.file_id)
            .order_by(AnnotationSubmission.id.desc())
            .first()
        )
        if latest_existing:
            return latest_existing
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Item is already finalized ({item.item_state})",
        )

    # 4. JSON validation
    project_task_type = None
    if assignment.dataset and assignment.dataset.project:
        project_task_type = assignment.dataset.project.task_type
    valid, err_msg = validate_xanylabeling_schema(req.annotation_json, task_type=project_task_type)
    validation_state = "VALID" if valid else "INVALID_SCHEMA"

    raw_json_str = json.dumps(req.annotation_json, indent=2)
    if len(raw_json_str.encode("utf-8")) > settings.MAX_UPLOAD_SIZE_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Annotation payload exceeds maximum allowed size")

    sub = AnnotationSubmission(
        assignment_id=assignment.id,
        file_id=req.file_id,
        annotator_id=current_user.id,
        ownership_generation=req.ownership_generation,
        idempotency_key=req.idempotency_key,
        content_hash=req.content_hash,
        raw_content=raw_json_str,
        validation_state=validation_state,
        error=err_msg,
    )
    db.add(sub)
    db.flush()

    if valid:
        item.item_state = "UPLOAD_PENDING"
        item.error = None
        # Enqueue background upload & remote verify job
        upload_job = SyncJob(
            job_type="UPLOAD_ANNOTATION",
            status="QUEUED",
            payload={"submission_id": sub.id, "assignment_id": assignment.id, "file_id": req.file_id},
            idempotency_key=f"upload_sub_{sub.id}",
        )
        db.add(upload_job)
        db.flush()
        remaining_unsubmitted = (
            db.query(AssignmentItem)
            .filter(
                AssignmentItem.assignment_id == assignment.id,
                AssignmentItem.item_state.in_(["PENDING", "DOWNLOADING", "ANNOTATING", "REJECTED"]),
            )
            .count()
        )
        if remaining_unsubmitted == 0:
            assignment.status = "SUBMITTED_FOR_REVIEW"
        elif assignment.status in ("PREPARING", "READY"):
            assignment.status = "IN_PROGRESS"
    else:
        item.item_state = "FAILED"
        item.error = err_msg

    db.commit()
    db.refresh(sub)
    return sub


@router.post("/bulk", response_model=BulkAnnotationSubmissionOut)
def submit_annotations_bulk(
    req: BulkAnnotationSubmissionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assignment = db.query(Assignment).filter(Assignment.id == req.assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    if current_user.role == "ANNOTATOR" and assignment.annotator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot submit for another user's assignment")

    if assignment.lease_generation != req.ownership_generation:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Stale lease generation {req.ownership_generation}; active generation is {assignment.lease_generation}",
        )

    # Pre-fetch items map
    file_ids = [it.file_id for it in req.items]
    items_map = {
        item.file_id: item
        for item in db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.file_id.in_(file_ids),
        )
        .all()
    }

    submitted_sub_ids = []
    already_submitted_count = 0
    validation_errors = []

    project_task_type = None
    if assignment.dataset and assignment.dataset.project:
        project_task_type = assignment.dataset.project.task_type

    for item_data in req.items:
        fid = item_data.file_id
        item = items_map.get(fid)
        if not item:
            validation_errors.append({"file_id": fid, "error": "Image file is not part of this assignment"})
            continue

        if (item.item_state or "").upper() in ("VERIFIED_COMPLETE", "COMPLETED", "DUMPED"):
            already_submitted_count += 1
            continue

        existing = db.query(AnnotationSubmission).filter(AnnotationSubmission.idempotency_key == item_data.idempotency_key).first()
        if existing:
            # If the item was previously rejected and the annotator re-submitted identical content,
            # allow it to enter review again without touching finalized items.
            if (item.item_state or "").upper() in ("PENDING", "DOWNLOADING", "ANNOTATING", "REJECTED", "FAILED"):
                item.item_state = "UPLOAD_PENDING"
                item.error = None
                submitted_sub_ids.append(existing.id)
            else:
                already_submitted_count += 1
            continue

        valid, err_msg = validate_xanylabeling_schema(item_data.annotation_json, task_type=project_task_type)
        raw_json_str = json.dumps(item_data.annotation_json, indent=2)

        if not valid:
            item.item_state = "FAILED"
            item.error = err_msg
            validation_errors.append({"file_id": fid, "error": err_msg})
            continue

        sub = AnnotationSubmission(
            assignment_id=assignment.id,
            file_id=fid,
            annotator_id=current_user.id,
            ownership_generation=req.ownership_generation,
            idempotency_key=item_data.idempotency_key,
            content_hash=item_data.content_hash,
            raw_content=raw_json_str,
            validation_state="VALID",
            error=None,
        )
        db.add(sub)
        db.flush()

        item.item_state = "UPLOAD_PENDING"
        item.error = None
        submitted_sub_ids.append(sub.id)

    # Enqueue a SINGLE batch sync job to upload all JSON files to NAS in 1 shot!
    if submitted_sub_ids:
        batch_job = SyncJob(
            job_type="BATCH_UPLOAD_ANNOTATIONS",
            status="QUEUED",
            payload={"assignment_id": assignment.id, "submission_ids": submitted_sub_ids},
            idempotency_key=f"batch_sub_{assignment.id}_{submitted_sub_ids[0]}_{len(submitted_sub_ids)}",
        )
        db.add(batch_job)

    if submitted_sub_ids or already_submitted_count > 0:
        remaining_unsubmitted = (
            db.query(AssignmentItem)
            .filter(
                AssignmentItem.assignment_id == assignment.id,
                AssignmentItem.item_state.in_(["PENDING", "DOWNLOADING", "ANNOTATING", "REJECTED"]),
            )
            .count()
        )
        if remaining_unsubmitted == 0 and assignment.status != "COMPLETED":
            assignment.status = "SUBMITTED_FOR_REVIEW"
        elif assignment.status in ("PREPARING", "READY"):
            assignment.status = "IN_PROGRESS"

    db.commit()

    return BulkAnnotationSubmissionOut(
        submitted_count=len(submitted_sub_ids) + already_submitted_count,
        errors_count=len(validation_errors),
        validation_errors=validation_errors,
    )


@router.post("/background")
def declare_background_image(
    req: BackgroundDeclarationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assignment = db.query(Assignment).filter(Assignment.id == req.assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    if current_user.role == "ANNOTATOR" and assignment.annotator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot declare for another user's assignment")

    item = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.file_id == req.file_id,
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File is not part of this assignment")

    decl = BackgroundDeclaration(
        assignment_id=assignment.id,
        file_id=req.file_id,
        annotator_id=current_user.id,
        reason=req.reason,
        approval_state="PENDING_ASSIGNMENT_APPROVAL",
    )
    db.add(decl)
    item.item_state = "BACKGROUND_DECLARED"
    item.error = None
    db.commit()
    return {"message": "Background declaration recorded as part of assignment.", "declaration_id": decl.id}


@router.post("/background/bulk")
def declare_bulk_background(
    req: BulkBackgroundDeclarationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    assignment = db.query(Assignment).filter(Assignment.id == req.assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    if current_user.role == "ANNOTATOR" and assignment.annotator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cannot declare for another user's assignment")

    items = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.file_id.in_(req.file_ids),
        )
        .all()
    )
    declared_count = 0
    for item in items:
        decl = db.query(BackgroundDeclaration).filter(
            BackgroundDeclaration.assignment_id == assignment.id,
            BackgroundDeclaration.file_id == item.file_id,
        ).first()
        if not decl:
            decl = BackgroundDeclaration(
                assignment_id=assignment.id,
                file_id=item.file_id,
                annotator_id=current_user.id,
                reason=req.reason,
                approval_state="PENDING_ASSIGNMENT_APPROVAL",
            )
            db.add(decl)
        item.item_state = "BACKGROUND_DECLARED"
        item.error = None
        declared_count += 1

    unfinished_count = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.item_state.in_(["PENDING", "DOWNLOADING", "ANNOTATING"]),
        )
        .count()
    )
    if unfinished_count == 0 and assignment.status in ["IN_PROGRESS", "READY", "PREPARING"]:
        assignment.status = "SUBMITTED_FOR_REVIEW"

    db.commit()
    return {
        "message": f"Successfully declared {declared_count} background images.",
        "count": declared_count,
        "remaining_unannotated_in_assignment": unfinished_count,
    }


@router.get("/reviews")
def list_review_queue(
    current_user: User = Depends(require_role(["ADMIN", "MANAGER"])),
    db: Session = Depends(get_db),
):
    # Only genuine sync upload failures and conflicts require individual item inspection
    items = (
        db.query(AssignmentItem, DatasetFile, Assignment)
        .join(DatasetFile, AssignmentItem.file_id == DatasetFile.id)
        .join(Assignment, AssignmentItem.assignment_id == Assignment.id)
        .filter(AssignmentItem.item_state.in_(["FAILED", "CONFLICT"]))
        .all()
    )

    out = []
    for itm, f, assign in items:
        out.append({
            "item_id": itm.id,
            "assignment_id": assign.id,
            "annotator_id": assign.annotator_id,
            "file_id": f.id,
            "file_path": f.normalized_path,
            "state": itm.item_state,
            "error": itm.error,
        })
    return out


@router.post("/reviews/{item_id}/approve-background")
def approve_background(
    item_id: int,
    req: BackgroundApprovalRequest,
    current_user: User = Depends(require_role(["ADMIN", "MANAGER"])),
    db: Session = Depends(get_db),
):
    item = db.query(AssignmentItem).filter(AssignmentItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    decl = (
        db.query(BackgroundDeclaration)
        .filter(
            BackgroundDeclaration.assignment_id == item.assignment_id,
            BackgroundDeclaration.file_id == item.file_id,
        )
        .order_by(BackgroundDeclaration.id.desc())
        .first()
    )

    if req.approved:
        item.item_state = "VERIFIED_COMPLETE"
        item.error = None
        if decl:
            decl.approval_state = "APPROVED"
            decl.approved_by = current_user.id
            from datetime import datetime, timezone
            decl.approved_at = datetime.now(timezone.utc)
    else:
        item.item_state = "ANNOTATING"
        item.error = "Background declaration rejected by manager"
        if decl:
            decl.approval_state = "REJECTED"
            decl.approved_by = current_user.id
            from datetime import datetime, timezone
            decl.approved_at = datetime.now(timezone.utc)

    # Check if assignment is now completed
    uncompleted = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == item.assignment_id,
            AssignmentItem.item_state.in_(["PENDING", "DOWNLOADING", "ANNOTATING"]),
        )
        .count()
    )
    if uncompleted == 0:
        assignment = db.query(Assignment).filter(Assignment.id == item.assignment_id).first()
        if assignment:
            assignment.status = "COMPLETED"
            from app.annotation.models import ActiveImageClaim, DatasetFile
            file_ids = [
                row.file_id
                for row in db.query(ActiveImageClaim.file_id)
                .filter(ActiveImageClaim.assignment_id == assignment.id)
                .all()
            ]
            db.query(ActiveImageClaim).filter(ActiveImageClaim.assignment_id == assignment.id).delete(
                synchronize_session=False
            )
            if file_ids:
                db.query(DatasetFile).filter(DatasetFile.id.in_(file_ids)).update(
                    {DatasetFile.file_state: "ASSIGNED"},
                    synchronize_session=False,
                )

    db.commit()
    return {"message": f"Background decision recorded: approved={req.approved}"}


from pydantic import BaseModel as _BaseModel


class ItemReviewDecisionRequest(_BaseModel):
    decision: str  # "ACCEPT" or "REJECT"
    comment: Optional[str] = None


@router.get("/review-summary")
def get_review_summary(
    assignment_id: Optional[int] = None,
    state_filter: Optional[str] = None,
    current_user: User = Depends(require_role(["ADMIN", "MANAGER"])),
    db: Session = Depends(get_db),
):
    """Return per-assignment annotator progress and submitted/rejected items for admin review."""
    from datetime import datetime, timezone
    from app.annotation.models import Dataset

    q = db.query(Assignment).filter(Assignment.status != "CANCELLED")
    if assignment_id is not None:
        q = q.filter(Assignment.id == assignment_id)
    assignments = q.order_by(Assignment.id.desc()).all()

    if not assignments:
        return {"assignments": [], "items": []}

    a_ids = [a.id for a in assignments]
    ds_map = {
        d.id: (d.title or d.name)
        for d in db.query(Dataset).filter(Dataset.id.in_({a.dataset_id for a in assignments})).all()
    }
    u_map = {
        u.id: u.username
        for u in db.query(User).filter(User.id.in_({a.annotator_id for a in assignments})).all()
    }
    assign_map = {a.id: a for a in assignments}

    item_rows = (
        db.query(AssignmentItem, DatasetFile)
        .join(DatasetFile, AssignmentItem.file_id == DatasetFile.id)
        .filter(AssignmentItem.assignment_id.in_(a_ids))
        .order_by(AssignmentItem.assignment_id.desc(), AssignmentItem.ordinal.asc())
        .all()
    )

    # Latest submission per (assignment_id, file_id)
    subs = (
        db.query(AnnotationSubmission)
        .filter(AnnotationSubmission.assignment_id.in_(a_ids))
        .order_by(AnnotationSubmission.id.desc())
        .all()
    )
    latest_sub: dict[tuple[int, int], AnnotationSubmission] = {}
    for s in subs:
        key = (s.assignment_id, s.file_id)
        if key not in latest_sub:
            latest_sub[key] = s

    summary_counts: dict[int, dict[str, int]] = {
        a.id: {"total_assigned": a.allocated_count, "completed": 0, "accepted": 0, "rejected": 0, "pending_review": 0}
        for a in assignments
    }

    review_items = []
    for itm, f in item_rows:
        st = (itm.item_state or "").upper()
        sc = summary_counts[itm.assignment_id]
        if st in ("VERIFIED_COMPLETE", "COMPLETED"):
            sc["accepted"] += 1
            sc["completed"] += 1
        elif st == "REJECTED":
            sc["rejected"] += 1
        elif st in ("SUBMITTED", "UPLOAD_PENDING", "BACKGROUND_DECLARED"):
            sc["pending_review"] += 1
            sc["completed"] += 1

        if state_filter and st != state_filter.upper():
            continue
        if not state_filter and st not in ("SUBMITTED", "UPLOAD_PENDING", "REJECTED", "VERIFIED_COMPLETE", "COMPLETED", "BACKGROUND_DECLARED"):
            continue

        a = assign_map[itm.assignment_id]
        sub = latest_sub.get((itm.assignment_id, itm.file_id))
        shapes_count = 0
        labels: list[str] = []
        if sub and sub.raw_content:
            try:
                parsed = json.loads(sub.raw_content)
                shapes = parsed.get("shapes") or []
                shapes_count = len(shapes)
                labels = sorted({str(s.get("label")) for s in shapes if isinstance(s, dict) and s.get("label")})
            except Exception:
                pass

        review_items.append({
            "item_id": itm.id,
            "assignment_id": a.id,
            "dataset_id": a.dataset_id,
            "dataset_name": ds_map.get(a.dataset_id, f"Dataset #{a.dataset_id}"),
            "annotator_id": a.annotator_id,
            "annotator_username": u_map.get(a.annotator_id, f"User #{a.annotator_id}"),
            "file_id": f.id,
            "file_path": f.normalized_path,
            "item_state": st,
            "rejection_comment": itm.error,
            "submission_id": sub.id if sub else None,
            "shapes_count": shapes_count,
            "labels": labels,
            "submitted_at": sub.created_at.isoformat() if sub and sub.created_at else None,
        })

    assignment_summaries = [
        {
            "assignment_id": a.id,
            "dataset_id": a.dataset_id,
            "dataset_name": ds_map.get(a.dataset_id, f"Dataset #{a.dataset_id}"),
            "annotator_id": a.annotator_id,
            "annotator_username": u_map.get(a.annotator_id, f"User #{a.annotator_id}"),
            "status": a.status,
            **summary_counts[a.id],
        }
        for a in assignments
    ]
    return {"assignments": assignment_summaries, "items": review_items}


def _store_review_bucket_file(
    db: Session,
    assignment: Assignment,
    file_rec: Optional[DatasetFile],
    latest_sub: Optional[AnnotationSubmission],
    bucket: str,
    comment: Optional[str] = None,
) -> None:
    """Store reviewed image + JSON annotation into accepted/ or rejected/ folder."""
    import os
    import shutil
    from pathlib import Path
    from app.annotation.models import Dataset

    if not file_rec:
        return
    ds = db.query(Dataset).filter(Dataset.id == assignment.dataset_id).first()
    if not ds or not ds.name:
        return

    base_dir = Path("/data/datasets") / ds.name / "review_buckets" / f"assignment_{assignment.id}"
    target_dir = base_dir / bucket
    other_dir = base_dir / ("rejected" if bucket == "accepted" else "accepted")
    target_dir.mkdir(parents=True, exist_ok=True)

    stem = Path(file_rec.basename).stem
    # Remove from opposite bucket if moved
    if other_dir.is_dir():
        for old_f in other_dir.glob(f"{stem}.*"):
            try:
                old_f.unlink()
            except Exception:
                pass

    # Locate image bytes on disk
    cache_base = Path(os.getenv("CONTROLLER_CACHE_DIR", "/app/work_data/controller_cache"))
    img_candidates = [
        cache_base / f"assignment_{assignment.id}" / "images" / file_rec.normalized_path,
        cache_base / f"assignment_{assignment.id}" / "images" / file_rec.basename,
        Path("/data/datasets") / ds.name / file_rec.normalized_path,
        Path("/data/datasets") / ds.name / "images" / file_rec.basename,
    ]
    src_img = next((p for p in img_candidates if p.is_file()), None)
    if src_img is not None:
        shutil.copy2(str(src_img), str(target_dir / src_img.name))

    # Write JSON annotation into bucket
    ann_data = None
    if latest_sub and latest_sub.raw_content:
        try:
            ann_data = json.loads(latest_sub.raw_content)
        except Exception:
            ann_data = None
    if ann_data is None:
        json_candidates = [
            cache_base / f"assignment_{assignment.id}" / "images" / f"{stem}.json",
            Path("/data/datasets") / ds.name / "images" / f"{stem}.json",
        ]
        src_json = next((p for p in json_candidates if p.is_file()), None)
        if src_json is not None:
            try:
                ann_data = json.loads(src_json.read_text(encoding="utf-8"))
            except Exception:
                ann_data = None
    if isinstance(ann_data, dict):
        if bucket == "rejected" and comment:
            flags = dict(ann_data.get("flags") or {}) if isinstance(ann_data.get("flags"), dict) else {}
            flags["review_comment"] = comment
            ann_data["flags"] = flags
        (target_dir / f"{stem}.json").write_text(json.dumps(ann_data, indent=2), encoding="utf-8")


def _dump_item_files(db: Session, assignment: Assignment, file_rec: Optional[object]) -> dict:
    """Move image from annotation/images/ to sibling annotation/dump/, then delete matching JSON."""
    if not file_rec:
        return {"moved": False, "json_deleted": False, "reason": "missing_file_record"}

    from app.annotation.models import Dataset

    dataset = db.query(Dataset).filter(Dataset.id == assignment.dataset_id).first()
    if not dataset:
        return {"moved": False, "json_deleted": False, "reason": "missing_dataset"}

    from pathlib import Path
    import os
    import shutil
    import subprocess
    from app.annotation.config import settings
    from app.annotation.nas_service import (
        is_local_dataset_path,
        resolve_local_storage_path,
        resolve_rclone_config_path,
    )

    clean_subpath = (file_rec.normalized_path or file_rec.basename or "").lstrip("/")
    if clean_subpath.startswith("images/"):
        clean_subpath = clean_subpath[len("images/"):].lstrip("/")
    img_basename = Path(clean_subpath).name
    json_basename = Path(clean_subpath).with_suffix(".json").name
    json_rel = Path(clean_subpath).with_suffix(".json").as_posix()

    local_dataset = is_local_dataset_path(dataset.remote_path)
    rclone_cfg = Path(settings.RCLONE_CONFIG_PATH)
    is_local = local_dataset or not rclone_cfg.exists() or rclone_cfg.stat().st_size == 0

    if is_local:
        main_rel = (assignment.workspace_path or dataset.remote_path or "").strip("/")
        main_dir = resolve_local_storage_path(main_rel, local_dataset=local_dataset)
        images_dir = main_dir / "images"
        dump_dir = main_dir / "dump"
        dump_dir.mkdir(parents=True, exist_ok=True)

        candidates = [
            images_dir / clean_subpath,
            images_dir / "images" / clean_subpath,
            images_dir / img_basename,
        ]
        src_img = next((p for p in candidates if p.is_file()), None)
        dest_img = dump_dir / img_basename
        moved = False
        if src_img is not None:
            shutil.move(str(src_img), str(dest_img))
            moved = dest_img.is_file()
        elif dest_img.is_file():
            moved = True

        json_deleted = False
        if moved:
            for jp in [
                images_dir / json_rel,
                images_dir / "images" / json_rel,
                images_dir / json_basename,
                main_dir / json_basename,
            ]:
                if jp.is_file():
                    jp.unlink()
                    json_deleted = True

        # Also mirror dump move/delete onto the SFTP NAS main dataset directory if curation nas_path exists
        nas_moved = False
        nas_json_deleted = False
        if dataset.project_id:
            try:
                from sqlalchemy import text
                row = db.execute(
                    text(
                        "SELECT a.nas_path FROM curation.assets a "
                        "JOIN curation.jobs j ON j.id = a.job_id "
                        "WHERE j.project_id = :pid AND a.nas_path LIKE :suffix LIMIT 1"
                    ),
                    {"pid": str(dataset.project_id), "suffix": f"%/{img_basename}"},
                ).first()
                nas_path = row[0] if row else None
                if nas_path and nas_path.startswith("nas://") and "/images/" in nas_path:
                    from app.curation.connectors.nas.base import open_client
                    from app.curation.services.nas_config_service import NasConfigService
                    main_nas_dir = nas_path[len("nas://"):].rsplit("/images/", 1)[0].strip("/")
                    cfg = NasConfigService(db).get()
                    if cfg is not None:
                        params = NasConfigService(db).params_for(cfg)
                        with open_client(params) as client:
                            src_img_rel = f"{main_nas_dir}/images/{img_basename}"
                            dst_img_rel = f"{main_nas_dir}/dump/{img_basename}"
                            if client.exists(src_img_rel):
                                if hasattr(client, "_mkdirs"):
                                    client._mkdirs(f"{main_nas_dir}/dump")
                                client._rename(src_img_rel, dst_img_rel)
                                nas_moved = client.exists(dst_img_rel)
                            elif client.exists(dst_img_rel):
                                nas_moved = True
                            if nas_moved:
                                for jp_rel in (
                                    f"{main_nas_dir}/annotations/{json_basename}",
                                    f"{main_nas_dir}/images/{json_basename}",
                                ):
                                    if client.exists(jp_rel):
                                        client.delete(jp_rel)
                                        nas_json_deleted = True
            except Exception as nas_exc:
                logger.warning(f"SFTP NAS dump mirror warning for {img_basename}: {nas_exc}")

        return {
            "moved": moved or nas_moved,
            "json_deleted": json_deleted or nas_json_deleted,
            "nas_moved": nas_moved,
            "nas_json_deleted": nas_json_deleted,
        }

    # Remote Rclone NAS
    config_path = resolve_rclone_config_path()
    main_remote_dir = (assignment.workspace_path or dataset.remote_path or "").strip("/")
    remote_images = f"{dataset.remote_name}:{main_remote_dir}/images"
    remote_dump = f"{dataset.remote_name}:{main_remote_dir}/dump"
    cfg_args = ["--config", config_path] if os.path.exists(config_path) and os.path.getsize(config_path) > 0 else []

    subprocess.run([settings.RCLONE_BIN, "mkdir", remote_dump, *cfg_args], capture_output=True, text=True, timeout=60)
    move_res = subprocess.run(
        [settings.RCLONE_BIN, "moveto", f"{remote_images}/{clean_subpath}", f"{remote_dump}/{img_basename}", *cfg_args],
        capture_output=True,
        text=True,
        timeout=120,
    )
    moved = move_res.returncode == 0
    json_deleted = False
    if moved:
        del_res = subprocess.run(
            [settings.RCLONE_BIN, "deletefile", f"{remote_images}/{json_rel}", *cfg_args],
            capture_output=True,
            text=True,
            timeout=60,
        )
        json_deleted = del_res.returncode == 0
    return {"moved": moved, "json_deleted": json_deleted}


@router.post("/reviews/{item_id}/decide")
def decide_item_review(
    item_id: int,
    req: ItemReviewDecisionRequest,
    current_user: User = Depends(require_role(["ADMIN", "MANAGER"])),
    db: Session = Depends(get_db),
):
    """Admin accepts, rejects (with mandatory comment), or dumps a submitted annotation item."""
    from app.annotation.models import ActiveImageClaim, AuditEvent, DatasetFile

    decision = (req.decision or "").strip().upper()
    if decision not in ("ACCEPT", "APPROVED", "REJECT", "REJECTED", "DUMP", "DUMPED"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Decision must be ACCEPT, REJECT, or DUMP")

    is_accept = decision in ("ACCEPT", "APPROVED")
    is_dump = decision in ("DUMP", "DUMPED")
    comment = (req.comment or "").strip()
    if not is_accept and not is_dump and not comment:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A rejection comment explaining what needs to be corrected is mandatory.",
        )

    item = db.query(AssignmentItem).filter(AssignmentItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment item not found")

    assignment = db.query(Assignment).filter(Assignment.id == item.assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    file_rec = db.query(DatasetFile).filter(DatasetFile.id == item.file_id).first()
    latest_sub = (
        db.query(AnnotationSubmission)
        .filter(
            AnnotationSubmission.assignment_id == item.assignment_id,
            AnnotationSubmission.file_id == item.file_id,
        )
        .order_by(AnnotationSubmission.id.desc())
        .first()
    )

    if is_dump:
        try:
            _dump_item_files(db, assignment, file_rec)
        except Exception as exc:
            logger.warning(f"Dump file operation warning for item {item.id}: {exc}")
        item.item_state = "DUMPED"
        item.error = None
        if latest_sub:
            latest_sub.validation_state = "DUMPED"
            latest_sub.error = None
        db.query(ActiveImageClaim).filter(ActiveImageClaim.file_id == item.file_id).delete(
            synchronize_session=False
        )
        db.add(
            AuditEvent(
                user_id=current_user.id,
                action="ANNOTATION_DUMPED",
                resource_type="ASSIGNMENT_ITEM",
                resource_id=item.id,
                details=f"Admin {current_user.username} dumped file #{item.file_id} in assignment #{assignment.id}.",
            )
        )
    elif is_accept:
        item.item_state = "VERIFIED_COMPLETE"
        item.error = None
        if latest_sub:
            latest_sub.validation_state = "APPROVED"
            latest_sub.error = None
        _store_review_bucket_file(db, assignment, file_rec, latest_sub, "accepted")

        db.add(
            AuditEvent(
                user_id=current_user.id,
                action="ANNOTATION_ACCEPTED",
                resource_type="ASSIGNMENT_ITEM",
                resource_id=item.id,
                details=f"Admin {current_user.username} accepted file #{item.file_id} in assignment #{assignment.id}.",
            )
        )
    else:
        item.item_state = "REJECTED"
        item.error = comment
        if latest_sub:
            latest_sub.validation_state = "REJECTED"
            latest_sub.error = comment
        _store_review_bucket_file(db, assignment, file_rec, latest_sub, "rejected", comment=comment)

        existing_claim = db.query(ActiveImageClaim).filter(ActiveImageClaim.file_id == item.file_id).first()
        if not existing_claim:
            db.add(
                ActiveImageClaim(
                    file_id=item.file_id,
                    assignment_id=assignment.id,
                    annotator_id=assignment.annotator_id,
                    claim_generation=assignment.lease_generation,
                )
            )
        db.add(
            AuditEvent(
                user_id=current_user.id,
                action="ANNOTATION_REJECTED",
                resource_type="ASSIGNMENT_ITEM",
                resource_id=item.id,
                details=f"Admin {current_user.username} rejected file #{item.file_id} in assignment #{assignment.id}: {comment}",
            )
        )

    db.flush()

    # Check if all items in the assignment have been reviewed (accepted, rejected, or dumped)
    unreviewed_count = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.item_state.notin_(["VERIFIED_COMPLETE", "COMPLETED", "REJECTED", "DUMPED"]),
        )
        .count()
    )
    rejected_count = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.item_state == "REJECTED",
        )
        .count()
    )

    rework_dispatched = False
    if unreviewed_count == 0:
        if rejected_count == 0:
            assignment.status = "COMPLETED"
            file_ids = [
                row.file_id
                for row in db.query(ActiveImageClaim.file_id)
                .filter(ActiveImageClaim.assignment_id == assignment.id)
                .all()
            ]
            db.query(ActiveImageClaim).filter(ActiveImageClaim.assignment_id == assignment.id).delete(
                synchronize_session=False
            )
            if file_ids:
                db.query(DatasetFile).filter(DatasetFile.id.in_(file_ids)).update(
                    {DatasetFile.file_state: "ASSIGNED"},
                    synchronize_session=False,
                )
            try:
                from app.annotation.assignment_service import consolidate_assignment_to_main_directory
                consolidate_assignment_to_main_directory(db, assignment)
            except Exception as exc:
                logger.warning(f"Consolidation warning for assignment {assignment.id}: {exc}")
        else:
            # Automatically dispatch rejected items back to the original annotator
            assignment.status = "READY"
            assignment.lease_generation = (assignment.lease_generation or 1) + 1
            rework_dispatched = True
    elif not is_accept and not is_dump:
        assignment.status = "IN_PROGRESS"

    db.commit()
    return {
        "status": "ok",
        "item_id": item.id,
        "item_state": item.item_state,
        "assignment_status": assignment.status,
        "comment": item.error,
        "rework_dispatched": rework_dispatched,
        "rejected_count": rejected_count,
    }


@router.post("/assignments/{assignment_id}/dispatch-rejected")
def dispatch_rejected_to_annotator(
    assignment_id: int,
    current_user: User = Depends(require_role(["ADMIN", "MANAGER"])),
    db: Session = Depends(get_db),
):
    """Explicitly dispatch all REJECTED items in an assignment back to the original annotator."""
    import os
    import shutil
    from pathlib import Path
    from app.annotation.models import ActiveImageClaim, AuditEvent, Dataset

    assignment = db.query(Assignment).filter(Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    rejected_items = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.item_state == "REJECTED",
        )
        .all()
    )
    if not rejected_items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No rejected images found in this assignment to send back.",
        )

    ds = db.query(Dataset).filter(Dataset.id == assignment.dataset_id).first()
    cache_base = Path(os.getenv("CONTROLLER_CACHE_DIR", "/app/work_data/controller_cache"))
    cache_root = cache_base / f"assignment_{assignment.id}"
    cache_images = cache_root / "images"
    cache_images.mkdir(parents=True, exist_ok=True)

    # Clear old cached bundle zips so the annotator gets a fresh bundle with only the rework items
    for old_zip in cache_root.glob("bundle_*.zip"):
        try:
            old_zip.unlink()
        except Exception:
            pass

    for itm in rejected_items:
        # Transition from REJECTED -> ANNOTATING so it leaves the Pending-Dispatch queue
        # and enters the annotator's active rework queue (preserving itm.error as the comment).
        itm.item_state = "ANNOTATING"
        if not itm.error:
            itm.error = "Returned by admin for correction"

        existing_claim = db.query(ActiveImageClaim).filter(ActiveImageClaim.file_id == itm.file_id).first()
        if not existing_claim:
            db.add(
                ActiveImageClaim(
                    file_id=itm.file_id,
                    assignment_id=assignment.id,
                    annotator_id=assignment.annotator_id,
                    claim_generation=(assignment.lease_generation or 1) + 1,
                )
            )

        # Ensure controller_cache has the rejected image + its latest JSON sidecar
        f_rec = db.query(DatasetFile).filter(DatasetFile.id == itm.file_id).first()
        if f_rec and ds and ds.name:
            stem = Path(f_rec.basename).stem
            rej_dir = Path("/data/datasets") / ds.name / "review_buckets" / f"assignment_{assignment.id}" / "rejected"
            dst_img = cache_images / f_rec.normalized_path
            dst_img.parent.mkdir(parents=True, exist_ok=True)
            for cand in (rej_dir / f_rec.basename, Path("/data/datasets") / ds.name / f_rec.normalized_path):
                if cand.is_file():
                    shutil.copy2(str(cand), str(dst_img))
                    break
            for jcand in (rej_dir / f"{stem}.json", Path("/data/datasets") / ds.name / "images" / f"{stem}.json"):
                if jcand.is_file():
                    shutil.copy2(str(jcand), str(dst_img.with_suffix(".json")))
                    break

    assignment.status = "READY"
    assignment.lease_generation = (assignment.lease_generation or 1) + 1

    db.add(
        AuditEvent(
            user_id=current_user.id,
            action="REJECTED_ITEMS_DISPATCHED",
            resource_type="ASSIGNMENT",
            resource_id=assignment.id,
            details=f"Admin {current_user.username} dispatched {len(rejected_items)} rejected image(s) in assignment #{assignment.id} back to annotator #{assignment.annotator_id}.",
        )
    )
    db.commit()
    return {
        "status": "ok",
        "assignment_id": assignment.id,
        "annotator_id": assignment.annotator_id,
        "dispatched_count": len(rejected_items),
        "assignment_status": assignment.status,
    }

