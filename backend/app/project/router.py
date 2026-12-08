"""FastAPI Router for Project Management Domain."""

import os
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.auth.models import User
from app.core.permissions import require_role
from app.project.schemas import (
    DashboardGlobalMetricsResponse,
    ProjectAssignmentCreateRequest,
    ProjectAssignmentSummary,
    ProjectCreateRequest,
    ProjectDatasetSummary,
    ProjectImagesResponse,
    ProjectJobCreateRequest,
    ProjectJobSummary,
    ProjectResponse,
    ProjectReviewActionRequest,
    ProjectReviewItemSummary,
    ProjectStatisticsResponse,
    ProjectUpdateRequest,
    ProjectAssetEligibilitySummary,
    ProjectBatchCreateRequest,
    ProjectBatchCreateResponse,
    AiPredictionResponse,
    AnnotationReviewResponse,
    AnnotationReviewActionRequest,
    DatasetVersionCreateRequest,
    DatasetVersionResponse,
)
from app.project.service import ProjectService

router = APIRouter(prefix="/api/v1/projects", tags=["Project Management"])


@router.get("/dashboard/metrics", response_model=DashboardGlobalMetricsResponse)
def get_dashboard_metrics(
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Get global platform aggregated metrics for the unified dashboard."""
    return ProjectService.get_global_dashboard_metrics(db)


@router.get("/dashboard/assignment-overview")
def get_global_assignment_overview(
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """Get project-level and annotator-level assignment distribution across all projects."""
    return ProjectService.get_project_assignment_overview(db)


@router.get("/{project_id}/assignment-overview")
def get_project_assignment_overview(
    project_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """Get project-level and annotator-level assignment distribution for one project."""
    try:
        return ProjectService.get_project_assignment_overview(db, project_id=project_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    req: ProjectCreateRequest,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    """Create a new Vision AI project with label taxonomy and target dataset criteria."""
    proj = ProjectService.create_project(db, req, user_id=current_user.id)
    resp = ProjectService.get_project(db, proj.id)
    if not resp:
        raise HTTPException(status_code=500, detail="Failed to retrieve created project")
    return resp


@router.get("", response_model=List[ProjectResponse])
def list_projects(
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """List all projects with aggregated progress and metrics."""
    return ProjectService.list_projects(db, skip=skip, limit=limit)


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Get project details and aggregated stats."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return proj


@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: uuid.UUID,
    req: ProjectUpdateRequest,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    """Update project metadata, targets, or status."""
    proj = ProjectService.update_project(db, project_id, req)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.get_project(db, project_id)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    """Delete or archive a project."""
    success = ProjectService.delete_project(db, project_id)
    if not success:
        raise HTTPException(status_code=404, detail="Project not found")
    return None


@router.get("/{project_id}/statistics", response_model=ProjectStatisticsResponse)
def get_project_statistics(
    project_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Get comprehensive end-to-end sourcing, curation, and annotation metrics for a project."""
    stats = ProjectService.get_project_statistics(db, project_id)
    if not stats:
        raise HTTPException(status_code=404, detail="Project not found")
    return stats


@router.get("/{project_id}/assets/eligibility", response_model=ProjectAssetEligibilitySummary)
def get_project_asset_eligibility(
    project_id: uuid.UUID,
    status_filter: Optional[str] = Query(None, alias="status"),
    source_type: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Get exact eligible asset counts and IDs for batching under this project."""
    try:
        return ProjectService.get_project_asset_eligibility(
            db, project_id, status_filter=status_filter, source_type=source_type, search=search
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/{project_id}/batches", response_model=ProjectBatchCreateResponse)
def create_dynamic_project_batches(
    project_id: uuid.UUID,
    req: ProjectBatchCreateRequest,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """Slice eligible project images into exclusive atomic annotation batches."""
    try:
        return ProjectService.create_dynamic_project_batches(
            db, project_id, req, current_user_id=current_user.id
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/images", response_model=ProjectImagesResponse)
def get_project_images(
    project_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(24, ge=1, le=100),
    status_filter: Optional[str] = Query(None, alias="status"),
    source_type: Optional[str] = Query(None),
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Browse the Project Image Library with pagination, source filters, and thumbnail URLs."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.list_project_images(
        db, project_id, page=page, page_size=page_size, status_filter=status_filter, source_type=source_type
    )


@router.post("/{project_id}/assignments")
def create_project_assignment(
    project_id: uuid.UUID,
    req: ProjectAssignmentCreateRequest,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """Create an annotation assignment directly from project images."""
    try:
        return ProjectService.create_project_assignment(db, project_id, req, current_user_id=current_user.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{project_id}/jobs")
def create_project_job(
    project_id: uuid.UUID,
    req: ProjectJobCreateRequest,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    """Spawn and link a collection job directly to this project."""
    try:
        job = ProjectService.create_project_job(db, project_id, req, current_user_id=current_user.id)
        return {
            "id": str(job.id),
            "job_id": str(job.id),
            "project_id": str(project_id),
            "name": job.name,
            "query": job.query,
            "status": str(job.status),
            "sources": job.sources,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/jobs", response_model=List[ProjectJobSummary])
def list_project_jobs(
    project_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """List all sourcing/curation jobs linked to this project."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.list_project_jobs(db, project_id)


@router.post("/{project_id}/jobs/{job_id}/start")
def start_project_job(
    project_id: uuid.UUID,
    job_id: uuid.UUID,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    from app.curation.services.job_service import JobService
    job = JobService(db).start(job_id)
    return {"id": str(job.id), "status": str(job.status)}


@router.post("/{project_id}/jobs/{job_id}/pause")
def pause_project_job(
    project_id: uuid.UUID,
    job_id: uuid.UUID,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    from app.curation.services.job_service import JobService
    job = JobService(db).pause(job_id)
    return {"id": str(job.id), "status": str(job.status)}


@router.post("/{project_id}/jobs/{job_id}/resume")
def resume_project_job(
    project_id: uuid.UUID,
    job_id: uuid.UUID,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    from app.curation.services.job_service import JobService
    job = JobService(db).resume(job_id)
    return {"id": str(job.id), "status": str(job.status)}


@router.post("/{project_id}/jobs/{job_id}/cancel")
def cancel_project_job(
    project_id: uuid.UUID,
    job_id: uuid.UUID,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    from app.curation.services.job_service import JobService
    job = JobService(db).cancel(job_id)
    return {"id": str(job.id), "status": str(job.status)}


@router.get("/{project_id}/datasets", response_model=List[ProjectDatasetSummary])
def list_project_datasets(
    project_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """List all annotation datasets linked to this project."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.list_project_datasets(db, project_id)


@router.get("/{project_id}/assignments", response_model=List[ProjectAssignmentSummary])
def list_project_assignments(
    project_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """List all annotation assignments created under this project."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.list_project_assignments(db, project_id)


@router.get("/{project_id}/reviews", response_model=List[ProjectReviewItemSummary])
def list_project_reviews(
    project_id: uuid.UUID,
    status_filter: Optional[str] = Query(None, alias="status"),
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """List annotation items for review/verification under this project."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.list_project_reviews(db, project_id, status_filter=status_filter)


@router.post("/{project_id}/reviews/{item_id}")
def review_project_item(
    project_id: uuid.UUID,
    item_id: int,
    req: ProjectReviewActionRequest,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """Approve or reject an annotated item in this project."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        return ProjectService.review_project_item(
            db,
            project_id=project_id,
            item_id=item_id,
            action=req.action,
            reviewer_id=current_user.id,
            reason=req.reason,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/predictions", response_model=List[AiPredictionResponse])
def list_project_predictions(
    project_id: uuid.UUID,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """List persistent AI model predictions for this project."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.list_project_predictions(db, project_id, limit=limit, offset=offset)


@router.get("/{project_id}/annotation-reviews", response_model=List[AnnotationReviewResponse])
def list_annotation_reviews(
    project_id: uuid.UUID,
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """List project annotation review records with review status."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.list_annotation_reviews(db, project_id, status=status_filter, limit=limit, offset=offset)


@router.post("/{project_id}/annotation-reviews/{review_id}/action", response_model=AnnotationReviewResponse)
def review_action(
    project_id: uuid.UUID,
    review_id: uuid.UUID,
    req: AnnotationReviewActionRequest,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """Approve, reject, or edit an annotation review record."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        return ProjectService.review_action(
            db,
            project_id=project_id,
            review_id=review_id,
            action=req.action,
            reviewer_id=current_user.id,
            comments=req.comments,
            annotation_data=req.annotation_data,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/versions", response_model=List[DatasetVersionResponse])
def list_project_versions(
    project_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """List frozen, immutable dataset versions for this project."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return ProjectService.list_project_versions(db, project_id)


@router.post("/{project_id}/versions", response_model=DatasetVersionResponse, status_code=status.HTTP_201_CREATED)
def create_project_version(
    project_id: uuid.UUID,
    req: DatasetVersionCreateRequest,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER"])),
    db: Session = Depends(get_db),
):
    """Freeze current project curated dataset and create an immutable version."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        return ProjectService.create_project_version(db, project_id, req)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{project_id}/export")
def export_project(
    project_id: uuid.UUID,
    export_format: str = "YOLO",
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Generate on-demand export archive for a project."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        return ProjectService.export_project(db, project_id, export_format)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{project_id}/xanylabeling-export")
def download_xanylabeling_verification_export(
    project_id: uuid.UUID,
    strict: bool = Query(False, description="Fail with 422 if any image/JSON pair fails validation"),
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Build and download a portable, validated X-AnyLabeling verification ZIP archive."""
    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        res = ProjectService.export_project(db, project_id, "XANYLABELING")
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    val_status = res.get("validation_status", "INVALID")
    if strict and val_status != "READY_FOR_VERIFICATION":
        raise HTTPException(
            status_code=422,
            detail={
                "message": f"Batch validation status is {val_status}",
                "validation_report": res.get("validation_report"),
            },
        )

    zip_path = Path(res["zip_path"])
    if not zip_path.exists():
        raise HTTPException(status_code=404, detail="Generated verification archive not found")

    return FileResponse(
        path=str(zip_path),
        filename=res["filename"],
        media_type="application/zip",
        headers={"X-Validation-Status": str(val_status)},
    )


@router.post("/{project_id}/xanylabeling/repair")
def repair_project_xanylabeling_annotations(
    project_id: uuid.UUID,
    source_dir: Optional[str] = Query(None, description="Optional local dataset directory to repair"),
    update_remote_annotations: bool = Query(False, description="Update NAS annotations/*.json relative imagePath"),
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER"])),
    db: Session = Depends(get_db),
):
    """Non-destructively repair a project's existing local or NAS annotations into a verified portable export."""
    from app.annotation.models import Dataset
    from app.curation.connectors.nas.base import open_client
    from app.curation.services.nas_config_service import get_active_storage_params
    from app.utils.xanylabeling_validator import repair_batch_directory, repair_nas_batch

    proj = ProjectService.get_project(db, project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    nas_root = Path(os.getenv("LOCAL_WORK_DIR", "/app/work_data"))
    exports_dir = nas_root / "exports" / "repaired"
    exports_dir.mkdir(parents=True, exist_ok=True)
    batch_id = f"batch_{proj.project_code}"

    target_source = Path(source_dir) if source_dir else None
    if target_source is None:
        ds = db.query(Dataset).filter(Dataset.project_id == project_id).first()
        if ds and ds.remote_path and Path(ds.remote_path).is_dir():
            target_source = Path(ds.remote_path)
        elif ds and (Path("/data/datasets") / ds.name).is_dir():
            target_source = Path("/data/datasets") / ds.name

    out_export_root = Path(tempfile.mkdtemp(prefix=f"repair_{proj.project_code}_")) / "xanylabeling_export"
    if target_source and target_source.is_dir():
        report = repair_batch_directory(
            source_dir=target_source,
            output_dir=out_export_root,
            batch_id=batch_id,
        )
    elif proj.nas_path:
        params = get_active_storage_params()
        if not params:
            raise HTTPException(status_code=400, detail="NAS storage is not configured")
        with open_client(params) as client:
            report = repair_nas_batch(
                nas_client=client,
                remote_dataset_dir=proj.nas_path,
                output_dir=out_export_root,
                batch_id=batch_id,
                update_remote_annotations=update_remote_annotations,
            )
    else:
        raise HTTPException(status_code=404, detail="No local or NAS source directory found to repair")

    zip_path = exports_dir / f"{proj.project_code}_repaired.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(out_export_root.parent):
            for fname in files:
                fpath = Path(root) / fname
                zf.write(fpath, fpath.relative_to(out_export_root.parent))

    return {
        "zip_path": str(zip_path),
        "filename": zip_path.name,
        "validation_report": report,
    }


@router.get("/{project_id}/versions/{version_id}/download")
def download_project_version(
    project_id: uuid.UUID,
    version_id: uuid.UUID,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Download exported version zip file."""
    from fastapi.responses import FileResponse
    from app.project.models import DatasetVersion
    ver = db.query(DatasetVersion).filter(DatasetVersion.id == version_id, DatasetVersion.project_id == project_id).first()
    if not ver:
        raise HTTPException(status_code=404, detail="Version not found")
    path = ver.storage_path
    if not path.endswith(".zip") and Path(f"{path}.zip").exists():
        path = f"{path}.zip"
    if not Path(path).exists():
        raise HTTPException(status_code=404, detail=f"Export file not found at {path}")
    return FileResponse(path, filename=Path(path).name, media_type="application/zip")




