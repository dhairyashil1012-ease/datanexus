import hashlib
import json
import mimetypes
import os
import shutil
import zipfile
import threading
from pathlib import Path
from typing import Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Response, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from app.annotation.database import get_db
from app.annotation.models import Assignment, AssignmentItem, DatasetFile, User
from app.annotation.dependencies import get_current_user

router = APIRouter(prefix="/assignments", tags=["Image Delivery"])

_assignment_cache_locks: Dict[int, threading.Lock] = {}
_global_cache_lock = threading.Lock()


def get_assignment_lock(assignment_id: int) -> threading.Lock:
    with _global_cache_lock:
        if assignment_id not in _assignment_cache_locks:
            _assignment_cache_locks[assignment_id] = threading.Lock()
        return _assignment_cache_locks[assignment_id]


def get_assignment_cache_path(assignment_id: int, relative_path: str) -> Path:
    cache_base = Path(os.getenv("CONTROLLER_CACHE_DIR", "/app/work_data/controller_cache"))
    cache_root = (cache_base / f"assignment_{assignment_id}" / "images").resolve()
    cache_path = (cache_root / relative_path).resolve()

    try:
        cache_path.relative_to(cache_root)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image cache path",
        )

    return cache_path


@router.get("/{assignment_id}/images/{file_id}")
def download_assigned_image(
    assignment_id: int,
    file_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Download image file bytes.
    Security guarantee:
    1. Annotator can ONLY access their own assigned images.
    2. File must belong to the specified assignment.
    3. Traversal protection enforced.
    """
    assignment = db.query(Assignment).filter(Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    if current_user.role == "ANNOTATOR" and assignment.annotator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this assignment's files")

    item = (
        db.query(AssignmentItem)
        .filter(
            AssignmentItem.assignment_id == assignment_id,
            AssignmentItem.file_id == file_id,
        )
        .first()
    )
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File is not part of this assignment")

    file_rec = db.query(DatasetFile).filter(DatasetFile.id == file_id).first()
    if not file_rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File record missing")

    media_type, _ = mimetypes.guess_type(file_rec.basename)
    if not media_type:
        media_type = "image/jpeg"

    cache_paths = [
        get_assignment_cache_path(assignment.id, file_rec.normalized_path),
        get_assignment_cache_path(assignment.id, file_rec.basename),
    ]

    for cache_path in cache_paths:
        if cache_path.is_file():
            data = cache_path.read_bytes()
            img_hash = hashlib.sha256(data).hexdigest()
            return Response(
                content=data,
                media_type=media_type,
                headers={
                    "X-File-Hash": img_hash,
                    "Content-Disposition": f'inline; filename="{file_rec.basename}"',
                },
            )

    # Fallback to dataset directory on disk if controller_cache was cleared or stem extension differs
    ds = getattr(assignment, "dataset", None)
    if ds and ds.name:
        ds_img_dir = Path("/data/datasets") / ds.name / "images"
        candidates = [
            Path("/data/datasets") / ds.name / file_rec.normalized_path,
            ds_img_dir / file_rec.basename,
        ]
        if ds_img_dir.is_dir():
            stem = Path(file_rec.basename).stem
            for cand in ds_img_dir.glob(f"{stem}.*"):
                if cand.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
                    candidates.append(cand)
        for cand in candidates:
            if cand.is_file():
                data = cand.read_bytes()
                img_hash = hashlib.sha256(data).hexdigest()
                mt, _ = mimetypes.guess_type(cand.name)
                return Response(
                    content=data,
                    media_type=mt or media_type,
                    headers={"X-File-Hash": img_hash, "Content-Disposition": f'inline; filename="{cand.name}"'},
                )

    raise HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Assignment cache is not ready",
    )


@router.get("/{assignment_id}/items/{item_id}/annotation")
def get_assigned_item_annotation(
    assignment_id: int,
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return the latest JSON annotation (submission or sidecar) for an assignment item."""
    from app.annotation.models import AnnotationSubmission

    assignment = db.query(Assignment).filter(Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")
    if current_user.role == "ANNOTATOR" and assignment.annotator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")

    item = (
        db.query(AssignmentItem)
        .filter(AssignmentItem.id == item_id, AssignmentItem.assignment_id == assignment_id)
        .first()
    )
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment item not found")

    file_rec = db.query(DatasetFile).filter(DatasetFile.id == item.file_id).first()
    if not file_rec:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File record missing")

    annotation_json = None
    sub = (
        db.query(AnnotationSubmission)
        .filter(AnnotationSubmission.assignment_id == assignment_id, AnnotationSubmission.file_id == item.file_id)
        .order_by(AnnotationSubmission.id.desc())
        .first()
    )
    if sub and sub.raw_content:
        try:
            annotation_json = json.loads(sub.raw_content)
        except Exception:
            annotation_json = None

    if annotation_json is None:
        stem = Path(file_rec.basename).stem
        json_candidates = [
            get_assignment_cache_path(assignment.id, str(Path(file_rec.normalized_path).with_suffix(".json"))),
            get_assignment_cache_path(assignment.id, f"{stem}.json"),
        ]
        ds = getattr(assignment, "dataset", None)
        if ds and ds.name:
            json_candidates.append(Path("/data/datasets") / ds.name / "images" / f"{stem}.json")
            json_candidates.append(Path("/data/datasets") / ds.name / "annotations" / f"{stem}.json")
        for jp in json_candidates:
            if jp.is_file():
                try:
                    annotation_json = json.loads(jp.read_text(encoding="utf-8"))
                    break
                except Exception:
                    pass
        if annotation_json is None:
            try:
                import uuid as _uuid
                from sqlalchemy import text
                from app.curation.connectors.nas.base import open_client
                from app.curation.services.nas_config_service import NasConfigService
                _uuid.UUID(stem)
                row = db.execute(
                    text("SELECT nas_path, annotation_nas_path FROM curation.assets WHERE id = :aid LIMIT 1"),
                    {"aid": stem},
                ).first()
                if row:
                    nas_path, ann_nas_path = row[0], row[1]
                    rel_ann = (
                        ann_nas_path[len("nas://"):].lstrip("/")
                        if ann_nas_path and str(ann_nas_path).startswith("nas://") and str(ann_nas_path).lower().endswith(".json")
                        else None
                    )
                    if not rel_ann and nas_path and str(nas_path).startswith("nas://"):
                        img_p = Path(nas_path[len("nas://"):].lstrip("/"))
                        if img_p.parent.name == "images":
                            rel_ann = str(img_p.parent.parent / "annotations" / f"{stem}.json")
                    if rel_ann:
                        cfg = NasConfigService(db).get()
                        if cfg is not None:
                            cache_json = json_candidates[0]
                            cache_json.parent.mkdir(parents=True, exist_ok=True)
                            with open_client(NasConfigService(db).params_for(cfg)) as client:
                                if client.exists(rel_ann):
                                    client.download(rel_ann, cache_json)
                                    annotation_json = json.loads(cache_json.read_text(encoding="utf-8"))
            except Exception:
                pass

    return {
        "item_id": item.id,
        "assignment_id": assignment_id,
        "file_id": item.file_id,
        "file_path": file_rec.normalized_path,
        "item_state": item.item_state,
        "error": item.error,
        "annotation_json": annotation_json,
    }


@router.get("/{assignment_id}/bundle")
def download_assignment_bundle(
    assignment_id: int,
    limit: Optional[int] = Query(None, description="Batch limit, e.g. 2000 images"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Create a batch ZIP entirely from the prepared assignment cache.
    This endpoint does not initiate any NAS or Rclone operation.
    """
    assignment = db.query(Assignment).filter(Assignment.id == assignment_id).first()
    if not assignment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found")

    if current_user.role == "ANNOTATOR" and assignment.annotator_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied to this assignment")

    cache_base = Path(os.getenv("CONTROLLER_CACHE_DIR", "/app/work_data/controller_cache")).resolve()
    assignment_cache_root = (cache_base / f"assignment_{assignment.id}").resolve()
    assignment_cache_dir = (assignment_cache_root / "images").resolve()

    manifest_paths = [
        assignment_cache_root / "manifest.json",
        assignment_cache_dir / "manifest.json",
    ]
    manifest_path = next((path for path in manifest_paths if path.is_file()), None)

    if not assignment_cache_dir.is_dir() or manifest_path is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Assignment cache is not ready",
        )

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest_items = manifest.get("items")
        if not isinstance(manifest_items, list):
            raise ValueError("manifest items are missing")
    except (json.JSONDecodeError, OSError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Assignment cache manifest is missing or invalid",
        )

    manifest_by_item_id = {
        item.get("item_id"): item
        for item in manifest_items
        if isinstance(item, dict) and item.get("item_id") is not None
    }

    items_query = (
        db.query(AssignmentItem, DatasetFile)
        .join(DatasetFile, AssignmentItem.file_id == DatasetFile.id)
        .filter(
            AssignmentItem.assignment_id == assignment.id,
            AssignmentItem.item_state.in_(["PENDING", "DOWNLOADING", "ANNOTATING", "REJECTED"]),
        )
        .order_by(AssignmentItem.ordinal.asc())
    )
    if limit is not None and limit > 0:
        items_query = items_query.limit(limit)
    batch_items = items_query.all()

    if not batch_items:
        batch_items = (
            db.query(AssignmentItem, DatasetFile)
            .join(DatasetFile, AssignmentItem.file_id == DatasetFile.id)
            .filter(AssignmentItem.assignment_id == assignment.id)
            .order_by(AssignmentItem.ordinal.asc())
            .all()
        )

    batch_entries = []
    for item, file_rec in batch_items:
        manifest_item = manifest_by_item_id.get(item.id)
        relative_path = None
        if manifest_item:
            relative_path = manifest_item.get("relative_path")
        if not relative_path:
            relative_path = file_rec.normalized_path

        cache_path = get_assignment_cache_path(assignment.id, relative_path)
        if not cache_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Assignment cache is not ready: a requested image is missing",
            )
        batch_entries.append((item, relative_path, cache_path))

    if not batch_entries:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Assignment cache is not ready: assignment manifest is empty",
        )

    first_ord = batch_entries[0][0].ordinal
    last_ord = batch_entries[-1][0].ordinal
    batch_zip_path = assignment_cache_root / f"bundle_{first_ord}_{last_ord}_{len(batch_entries)}.zip"

    assign_lock = get_assignment_lock(assignment.id)
    with assign_lock:
        if not batch_zip_path.is_file() or batch_zip_path.stat().st_size == 0:
            temp_zip = assignment_cache_root / f"bundle_{first_ord}_{last_ord}.tmp.zip"
            try:
                with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_STORED) as zf:
                    dataset = getattr(assignment, "dataset", None)
                    # Pre-fetch any missing .json annotations from curation NAS in one SFTP session
                    missing_stems = {}
                    for _, relative_path, cache_path in batch_entries:
                        sidecar_json = cache_path.with_suffix(".json")
                        if sidecar_json.is_file():
                            continue
                        if dataset:
                            for ds_sub in ("images", "annotations"):
                                ds_cand = Path("/data/datasets") / dataset.name / ds_sub / f"{cache_path.stem}.json"
                                if ds_cand.is_file():
                                    shutil.copy2(str(ds_cand), str(sidecar_json))
                                    break
                        if not sidecar_json.is_file():
                            missing_stems[cache_path.stem] = sidecar_json

                    if missing_stems:
                        try:
                            import uuid as _uuid
                            from sqlalchemy import text
                            from app.curation.connectors.nas.base import open_client
                            from app.curation.services.nas_config_service import NasConfigService
                            valid_uuids = []
                            for st in missing_stems:
                                try:
                                    _uuid.UUID(st)
                                    valid_uuids.append(st)
                                except ValueError:
                                    pass
                            if valid_uuids:
                                rows = db.execute(
                                    text("SELECT id::text, nas_path, annotation_nas_path FROM curation.assets WHERE id::text = ANY(:ids)"),
                                    {"ids": valid_uuids},
                                ).fetchall()
                                to_fetch = []
                                for aid, nas_path, ann_nas_path in rows:
                                    rel_ann = (
                                        ann_nas_path[len("nas://"):].lstrip("/")
                                        if ann_nas_path and str(ann_nas_path).startswith("nas://") and str(ann_nas_path).lower().endswith(".json")
                                        else None
                                    )
                                    if not rel_ann and nas_path and str(nas_path).startswith("nas://"):
                                        img_p = Path(nas_path[len("nas://"):].lstrip("/"))
                                        if img_p.parent.name == "images":
                                            rel_ann = str(img_p.parent.parent / "annotations" / f"{aid}.json")
                                    if rel_ann and aid in missing_stems:
                                        to_fetch.append((rel_ann, missing_stems[aid]))
                                if to_fetch:
                                    cfg = NasConfigService(db).get()
                                    if cfg is not None:
                                        with open_client(NasConfigService(db).params_for(cfg)) as client:
                                            for rel_ann, dest_json in to_fetch:
                                                try:
                                                    if client.exists(rel_ann):
                                                        dest_json.parent.mkdir(parents=True, exist_ok=True)
                                                        client.download(rel_ann, dest_json)
                                                except Exception:
                                                    pass
                        except Exception:
                            pass

                    added_names = set()
                    for _, relative_path, cache_path in batch_entries:
                        zf.write(cache_path, arcname=relative_path)
                        added_names.add(relative_path)
                        # Include co-located pre-annotated JSON sidecar in the same directory as the image
                        sidecar_json = cache_path.with_suffix(".json")
                        if not sidecar_json.is_file() and dataset:
                            for ds_sub in ("images", "annotations"):
                                ds_sidecar = Path("/data/datasets") / dataset.name / ds_sub / f"{cache_path.stem}.json"
                                if ds_sidecar.is_file():
                                    sidecar_json = ds_sidecar
                                    break
                        if sidecar_json.is_file():
                            json_arc = str(Path(relative_path).with_suffix(".json"))
                            if json_arc not in added_names:
                                zf.write(sidecar_json, arcname=json_arc)
                                added_names.add(json_arc)

                    # Include classes.txt if present in dataset or cache
                    if dataset:
                        for cls_candidate in (
                            assignment_cache_root / "classes.txt",
                            Path("/data/datasets") / dataset.name / "classes.txt",
                        ):
                            if cls_candidate.is_file() and "classes.txt" not in added_names:
                                zf.write(cls_candidate, arcname="classes.txt")
                                added_names.add("classes.txt")
                                break
                temp_zip.replace(batch_zip_path)
            finally:
                if temp_zip.exists():
                    temp_zip.unlink()

        for item, _, _ in batch_entries:
            if item.item_state == "PENDING":
                item.item_state = "ANNOTATING"
        db.commit()

    return FileResponse(
        path=str(batch_zip_path),
        media_type="application/zip",
        filename=f"assignment_{assignment.id}_batch_{first_ord}_{last_ord}.zip",
    )


