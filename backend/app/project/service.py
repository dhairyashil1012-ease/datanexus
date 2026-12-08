"""Project Management Service Layer."""

from datetime import datetime, timezone
import logging
import math
from pathlib import Path
import re
import uuid

_UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, desc, func, or_, select
from sqlalchemy.orm import Session

from app.project.models import Project, AiPrediction, AnnotationReview, DatasetVersion
from app.project.schemas import (
    DashboardGlobalMetricsResponse,
    ProjectAssignmentCreateRequest,
    ProjectAssignmentSummary,
    ProjectCreateRequest,
    ProjectDatasetSummary,
    ProjectImageItem,
    ProjectImagesResponse,
    ProjectJobCreateRequest,
    ProjectJobSummary,
    ProjectResponse,
    ProjectReviewItemSummary,
    ProjectStatisticsResponse,
    ProjectUpdateRequest,
    ProjectBatchCreateRequest,
    ProjectBatchCreateResponse,
    BatchDistributionItem,
    ProjectAssetEligibilitySummary,
    AiPredictionResponse,
    AnnotationReviewResponse,
    AnnotationReviewActionRequest,
    DatasetVersionCreateRequest,
    DatasetVersionResponse,
)
from app.curation.db.models.job import Job
from app.curation.db.models.job_source_task import JobSourceTask
from app.curation.db.models.asset import Asset
from app.curation.domain.enums import AssetStatus, JobSourceTaskStatus, JobStatus
from app.annotation.models import (
    AnnotationSubmission,
    Assignment,
    AssignmentItem,
    AuditEvent,
    Dataset,
    DatasetFile,
)
from app.auth.models import User

logger = logging.getLogger(__name__)


class ProjectService:

    @staticmethod
    def _generate_code(db: Session) -> str:
        """Generate unique human-readable code e.g. PRJ-A8F29."""
        prefix = "PRJ"
        for _ in range(10):
            token = uuid.uuid4().hex[:6].upper()
            code = f"{prefix}-{token}"
            existing = db.execute(select(Project.id).where(Project.project_code == code)).scalar_one_or_none()
            if not existing:
                return code
        return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"

    @classmethod
    def create_project(cls, db: Session, req: ProjectCreateRequest, user_id: Optional[int] = None) -> Project:
        code = req.project_code or cls._generate_code(db)
        storage_dest = (req.storage_destination or "nas").lower()
        nas_p = req.nas_path
        if storage_dest == "nas" and not nas_p:
            clean_proj_name = req.name.strip().lower().replace(" ", "_").replace("-", "_")
            nas_p = f"/ai_data_collection/test/{clean_proj_name}"

        # Normalize label_taxonomy if only target_labels provided or vice versa
        taxonomy = req.label_taxonomy or []
        labels = req.target_labels or []
        if not taxonomy and labels:
            taxonomy = [{"id": i, "name": lbl, "synonyms": [], "prompts": [lbl]} for i, lbl in enumerate(labels)]
        elif taxonomy and not labels:
            labels = [item.get("name") for item in taxonomy if item.get("name")]

        project = Project(
            project_code=code,
            name=req.name,
            description=req.description,
            task_type=req.task_type or "OBJECT_DETECTION",
            target_labels=labels,
            target_count=req.target_count or 100,
            storage_destination=storage_dest,
            nas_path=nas_p,
            label_taxonomy=taxonomy,
            ai_config=req.ai_config or {
                "sam3": {
                    "enabled": True,
                    "confidence_threshold": 0.5,
                    "mask_threshold": 0.5,
                    "mask_fineness": 0.001,
                },
                "vlm": {"enabled": False, "filter_prompt": ""},
                "dedup": {"enabled": True, "threshold": 0.95},
                "quality_filter": {"enabled": True, "min_blur_score": 100.0, "min_resolution": [640, 480]},
            },
            source_config=req.source_config or {"default_mode": "auto", "sources": []},
            dataset_goal=req.dataset_goal or {"target_images": req.target_count or 100, "min_resolution": "640x480"},
            status="DRAFT",
            created_by=user_id,
        )
        db.add(project)
        db.commit()
        db.refresh(project)

        # Auto-provision NAS folder if storage_destination == 'nas'
        if storage_dest == "nas" and nas_p:
            try:
                from app.curation.services.nas_config_service import NasConfigService
                from app.curation.connectors.nas.base import open_client
                service = NasConfigService(db)
                saved = service.get()
                if saved:
                    params = service.params_for(saved)
                    with open_client(params) as client:
                        clean = nas_p.strip().strip("/")
                        if hasattr(client, "create_dir"):
                            client.create_dir(clean)
                        elif hasattr(client, "_mkdirs"):
                            client._mkdirs(clean)
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(f"Could not auto-provision NAS folder {nas_p}: {e}")

        return project

    @classmethod
    def get_project(cls, db: Session, project_id: uuid.UUID) -> Optional[ProjectResponse]:
        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            return None
        return cls._enrich_project_response(db, project)

    @classmethod
    def list_projects(cls, db: Session, skip: int = 0, limit: int = 50) -> List[ProjectResponse]:
        projects = db.execute(
            select(Project)
            .order_by(desc(Project.created_at))
            .offset(skip)
            .limit(limit)
        ).scalars().all()

        return [cls._enrich_project_response(db, p) for p in projects]

    @classmethod
    def _enrich_project_response(cls, db: Session, p: Project) -> ProjectResponse:
        # Total jobs linked
        total_jobs = db.execute(
            select(func.count(Job.id)).where(Job.project_id == p.id)
        ).scalar() or 0

        # Curated images count across all project jobs
        curated_statuses = (
            AssetStatus.COMPLETED,
            AssetStatus.NAS_VERIFIED,
            AssetStatus.READY_FOR_UPLOAD,
            AssetStatus.STANDARDIZED,
            AssetStatus.PROMOTED,
        )
        curated_count = db.execute(
            select(func.count(Asset.id))
            .join(Job, Job.id == Asset.job_id)
            .where(and_(Job.project_id == p.id, Asset.status.in_(curated_statuses)))
        ).scalar() or 0

        # Total annotation datasets linked
        total_datasets = db.execute(
            select(func.count(Dataset.id)).where(Dataset.project_id == p.id)
        ).scalar() or 0

        # Annotated images count across linked datasets
        annotated_count = db.execute(
            select(func.count(AssignmentItem.id))
            .join(Assignment, Assignment.id == AssignmentItem.assignment_id)
            .join(Dataset, Dataset.id == Assignment.dataset_id)
            .where(and_(Dataset.project_id == p.id, AssignmentItem.item_state == "COMPLETED"))
        ).scalar() or 0

        # Counts for predictions, reviews, versions
        from app.project.models import AiPrediction, AnnotationReview, DatasetVersion
        total_preds = db.execute(
            select(func.count(AiPrediction.id)).where(AiPrediction.project_id == p.id)
        ).scalar() or 0

        total_revs = db.execute(
            select(func.count(AnnotationReview.id)).where(AnnotationReview.project_id == p.id)
        ).scalar() or 0

        total_vers = db.execute(
            select(func.count(DatasetVersion.id)).where(DatasetVersion.project_id == p.id)
        ).scalar() or 0

        return ProjectResponse(
            id=p.id,
            project_code=p.project_code,
            name=p.name,
            description=p.description,
            task_type=p.task_type,
            target_labels=p.target_labels or [],
            label_taxonomy=p.label_taxonomy or [],
            target_count=p.target_count,
            storage_destination=p.storage_destination or "nas",
            nas_path=p.nas_path,
            ai_config=p.ai_config or {},
            source_config=p.source_config or {},
            dataset_goal=p.dataset_goal or {},
            status=p.status,
            created_by=p.created_by,
            created_at=p.created_at,
            updated_at=p.updated_at,
            total_jobs=total_jobs,
            curated_images_count=curated_count,
            annotated_images_count=annotated_count,
            total_datasets=total_datasets,
            total_predictions=total_preds,
            total_reviews=total_revs,
            total_versions=total_vers,
        )

    @classmethod
    def update_project(cls, db: Session, project_id: uuid.UUID, req: ProjectUpdateRequest) -> Optional[Project]:
        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            return None

        if req.name is not None:
            project.name = req.name
        if req.description is not None:
            project.description = req.description
        if req.task_type is not None:
            project.task_type = req.task_type
        if req.target_labels is not None:
            project.target_labels = req.target_labels
        if req.label_taxonomy is not None:
            project.label_taxonomy = req.label_taxonomy
        if req.target_count is not None:
            project.target_count = req.target_count
        if req.storage_destination is not None:
            project.storage_destination = req.storage_destination
        if req.nas_path is not None:
            project.nas_path = req.nas_path
        if req.ai_config is not None:
            project.ai_config = req.ai_config
        if req.source_config is not None:
            project.source_config = req.source_config
        if req.dataset_goal is not None:
            project.dataset_goal = req.dataset_goal
        if req.status is not None:
            project.status = req.status

        project.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(project)
        return project

    @classmethod
    def delete_project(cls, db: Session, project_id: uuid.UUID) -> bool:
        import time
        from sqlalchemy.exc import OperationalError
        from app.curation.db.models.candidate_reservation import CandidateReservation
        from app.curation.db.models.candidate_window import CandidateWindow
        from app.curation.db.models.image_batch import ImageBatch
        from app.curation.db.models.export_job import ExportJob
        from app.curation.domain.enums import JOB_SOURCE_TASK_TERMINAL_STATUSES, JOB_TERMINAL_STATUSES
        from app.curation.services.cancellation_service import CancellationService
        from app.core.redis_client import get_redis
        from app.annotation.models import (
            ActiveImageClaim,
            BackgroundDeclaration,
            SyncJob,
            DatasetDirectory,
        )

        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            return False

        # 0. Stop any active sourcing jobs/tasks first so workers don't race/deadlock
        # against the cascade delete below.
        jobs = db.execute(select(Job).where(Job.project_id == project_id)).scalars().all()
        job_ids = [j.id for j in jobs]
        if job_ids:
            try:
                cancellation = CancellationService(get_redis())
                for jid in job_ids:
                    cancellation.mark_cancelled(str(jid))
                    cancellation.revoke_active_tasks(str(jid))
            except Exception as exc:
                logger.warning(f"Failed to signal Redis cancellation for project {project_id}: {exc}")

            active_job_ids = [j.id for j in jobs if j.status not in JOB_TERMINAL_STATUSES]
            if active_job_ids:
                db.execute(
                    JobSourceTask.__table__.update()
                    .where(
                        JobSourceTask.job_id.in_(active_job_ids),
                        JobSourceTask.status.notin_(list(JOB_SOURCE_TASK_TERMINAL_STATUSES)),
                    )
                    .values(status=JobSourceTaskStatus.CANCELLED)
                )
                db.execute(
                    Job.__table__.update()
                    .where(Job.id.in_(active_job_ids))
                    .values(status=JobStatus.CANCELLED)
                )
                db.commit()

        # Retry the cascade delete if an in-flight worker transaction
        # collides with a PostgreSQL deadlock while draining.
        max_attempts = 8
        for attempt in range(1, max_attempts + 1):
            try:
                project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
                if not project:
                    return True

                # 1. Cascade delete all jobs associated with the project
                current_job_ids = list(
                    db.execute(
                        select(Job.id)
                        .where(Job.project_id == project_id)
                        .order_by(Job.id)
                    ).scalars().all()
                )
                if current_job_ids:
                    # Delete child rows of jobs (delete Asset before ImageBatch so
                    # Asset.batch_id ON DELETE SET NULL does not lock-invert).
                    db.execute(CandidateReservation.__table__.delete().where(CandidateReservation.job_id.in_(current_job_ids)))
                    db.execute(CandidateWindow.__table__.delete().where(CandidateWindow.job_id.in_(current_job_ids)))
                    db.execute(AiPrediction.__table__.delete().where(AiPrediction.job_id.in_(current_job_ids)))
                    db.execute(Asset.__table__.delete().where(Asset.job_id.in_(current_job_ids)))
                    db.execute(ImageBatch.__table__.delete().where(ImageBatch.job_id.in_(current_job_ids)))
                    db.execute(ExportJob.__table__.delete().where(ExportJob.job_id.in_(current_job_ids)))
                    db.execute(JobSourceTask.__table__.delete().where(JobSourceTask.job_id.in_(current_job_ids)))
                    db.execute(Job.__table__.delete().where(Job.id.in_(current_job_ids)))

                # Also delete project-level predictions, reviews, versions
                db.execute(AnnotationReview.__table__.delete().where(AnnotationReview.project_id == project_id))
                db.execute(AiPrediction.__table__.delete().where(AiPrediction.project_id == project_id))
                db.execute(DatasetVersion.__table__.delete().where(DatasetVersion.project_id == project_id))

                # 2. Cascade delete all datasets associated with the project
                datasets = db.execute(select(Dataset).where(Dataset.project_id == project_id)).scalars().all()
                dataset_ids = [d.id for d in datasets]
                if dataset_ids:
                    assignments = db.execute(select(Assignment.id).where(Assignment.dataset_id.in_(dataset_ids))).scalars().all()
                    assignment_ids = list(assignments)
                    files = db.execute(select(DatasetFile.id).where(DatasetFile.dataset_id.in_(dataset_ids))).scalars().all()
                    file_ids = list(files)

                    conds_sub = []
                    conds_bg = []
                    conds_claim = []
                    if assignment_ids:
                        conds_sub.append(AnnotationSubmission.assignment_id.in_(assignment_ids))
                        conds_bg.append(BackgroundDeclaration.assignment_id.in_(assignment_ids))
                        conds_claim.append(ActiveImageClaim.assignment_id.in_(assignment_ids))
                    if file_ids:
                        conds_sub.append(AnnotationSubmission.file_id.in_(file_ids))
                        conds_bg.append(BackgroundDeclaration.file_id.in_(file_ids))
                        conds_claim.append(ActiveImageClaim.file_id.in_(file_ids))

                    if conds_sub:
                        db.execute(AnnotationSubmission.__table__.delete().where(or_(*conds_sub)))
                    if conds_bg:
                        db.execute(BackgroundDeclaration.__table__.delete().where(or_(*conds_bg)))
                    if conds_claim:
                        db.execute(ActiveImageClaim.__table__.delete().where(or_(*conds_claim)))

                    if assignment_ids:
                        db.execute(AssignmentItem.__table__.delete().where(AssignmentItem.assignment_id.in_(assignment_ids)))
                        db.execute(Assignment.__table__.delete().where(Assignment.id.in_(assignment_ids)))

                    sync_jobs = db.execute(select(SyncJob)).scalars().all()
                    for j in sync_jobs:
                        if isinstance(j.payload, dict) and j.payload.get("dataset_id") in dataset_ids:
                            db.delete(j)

                    db.execute(DatasetFile.__table__.delete().where(DatasetFile.dataset_id.in_(dataset_ids)))
                    db.execute(DatasetDirectory.__table__.delete().where(DatasetDirectory.dataset_id.in_(dataset_ids)))
                    db.execute(Dataset.__table__.delete().where(Dataset.id.in_(dataset_ids)))

                # 3. Delete the project itself
                db.delete(project)
                db.commit()
                return True
            except OperationalError as exc:
                db.rollback()
                if "deadlock detected" in str(exc).lower() and attempt < max_attempts:
                    logger.warning(
                        f"Deadlock deleting project {project_id} (attempt {attempt}/{max_attempts}); retrying..."
                    )
                    time.sleep(min(2.0, 0.5 * attempt))
                    continue
                raise

    @classmethod
    def get_project_statistics(cls, db: Session, project_id: uuid.UUID) -> Optional[ProjectStatisticsResponse]:
        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            return None

        # Sourcing & Curation metrics
        jobs = db.execute(select(Job).where(Job.project_id == project_id)).scalars().all()
        total_jobs = len(jobs)
        active_jobs = sum(1 for j in jobs if j.status in (JobStatus.RUNNING, JobStatus.DISCOVERING))
        completed_jobs = sum(1 for j in jobs if j.status == JobStatus.COMPLETED)
        failed_jobs = sum(1 for j in jobs if j.status == JobStatus.FAILED)

        total_discovered = sum(j.discovered_count or 0 for j in jobs)
        total_downloaded = sum(j.downloaded_count or 0 for j in jobs)
        total_filtered_out = sum((j.rejected_count or 0) + (j.duplicate_count or 0) for j in jobs)
        total_curated = sum(j.accepted_count or 0 for j in jobs)

        # Annotation metrics
        datasets = db.execute(select(Dataset).where(Dataset.project_id == project_id)).scalars().all()
        dataset_ids = [d.id for d in datasets]
        total_datasets = len(datasets)

        total_assignments = 0
        total_annotation_items = 0
        items_pending = 0
        items_in_progress = 0
        items_submitted = 0
        items_approved = 0
        items_rejected = 0

        if dataset_ids:
            assignments = db.execute(select(Assignment).where(Assignment.dataset_id.in_(dataset_ids))).scalars().all()
            total_assignments = len(assignments)

            assignment_ids = [a.id for a in assignments]
            if assignment_ids:
                items = db.execute(
                    select(AssignmentItem).where(AssignmentItem.assignment_id.in_(assignment_ids))
                ).scalars().all()
                total_annotation_items = len(items)
                items_pending = sum(1 for it in items if it.item_state in ("PENDING", "LEASED"))
                items_in_progress = sum(1 for it in items if it.item_state == "IN_PROGRESS")
                items_submitted = sum(1 for it in items if it.item_state == "SUBMITTED")
                items_approved = sum(1 for it in items if it.item_state == "COMPLETED")
                items_rejected = sum(1 for it in items if it.item_state == "REJECTED")

        # Also account for AI automated annotation reviews
        from app.project.models import AnnotationReview
        ai_revs = db.execute(select(AnnotationReview).where(AnnotationReview.project_id == project_id)).scalars().all()
        if ai_revs:
            total_annotation_items += len(ai_revs)
            items_pending += sum(1 for r in ai_revs if r.review_status == "PENDING")
            items_approved += sum(1 for r in ai_revs if r.review_status == "APPROVED")
            items_rejected += sum(1 for r in ai_revs if r.review_status == "REJECTED")

        # Progress calculation
        target = max(1, project.target_count)
        collection_progress_pct = round(min(100.0, (total_curated / target) * 100.0), 2)
        annotation_progress_pct = (
            round(min(100.0, (items_approved / target) * 100.0), 2)
            if target > 0
            else 0.0
        )

        return ProjectStatisticsResponse(
            project_id=project.id,
            status=project.status,
            target_count=project.target_count,
            total_jobs=total_jobs,
            active_jobs=active_jobs,
            completed_jobs=completed_jobs,
            failed_jobs=failed_jobs,
            total_discovered=total_discovered,
            total_downloaded=total_downloaded,
            total_filtered_out=total_filtered_out,
            total_curated=total_curated,
            total_datasets=total_datasets,
            total_assignments=total_assignments,
            total_annotation_items=total_annotation_items,
            items_pending=items_pending,
            items_in_progress=items_in_progress,
            items_submitted=items_submitted,
            items_approved=items_approved,
            items_rejected=items_rejected,
            collection_progress_pct=collection_progress_pct,
            annotation_progress_pct=annotation_progress_pct,
        )

    @classmethod
    def list_project_images(
        cls,
        db: Session,
        project_id: uuid.UUID,
        page: int = 1,
        page_size: int = 48,
        status_filter: Optional[str] = None,
        source_type: Optional[str] = None,
        search: Optional[str] = None,
    ) -> ProjectImagesResponse:
        page = max(1, page)
        page_size = max(1, min(1000, page_size))
        offset = (page - 1) * page_size

        # Query assets joined with jobs for this project
        stmt = (
            select(Asset, Job.name.label("job_name"))
            .join(Job, Job.id == Asset.job_id)
            .where(Job.project_id == project_id)
        )

        if status_filter and status_filter.upper() != "ALL":
            stmt = stmt.where(Asset.status == status_filter.lower())
        if source_type and source_type.upper() != "ALL":
            stmt = stmt.where(Asset.source_type == source_type.lower())
        if search and search.strip():
            q = f"%{search.strip().lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(Asset.original_name).like(q),
                    func.lower(Asset.source_item_id).like(q),
                    func.lower(Asset.nas_path).like(q),
                    func.lower(Job.name).like(q),
                )
            )

        count_stmt = (
            select(func.count(Asset.id))
            .join(Job, Job.id == Asset.job_id)
            .where(Job.project_id == project_id)
        )
        if status_filter and status_filter.upper() != "ALL":
            count_stmt = count_stmt.where(Asset.status == status_filter.lower())
        if source_type and source_type.upper() != "ALL":
            count_stmt = count_stmt.where(Asset.source_type == source_type.lower())
        if search and search.strip():
            q = f"%{search.strip().lower()}%"
            count_stmt = count_stmt.where(
                or_(
                    func.lower(Asset.original_name).like(q),
                    func.lower(Asset.source_item_id).like(q),
                    func.lower(Asset.nas_path).like(q),
                    func.lower(Job.name).like(q),
                )
            )

        total = db.execute(count_stmt).scalar() or 0

        rows = db.execute(
            stmt.order_by(desc(Asset.discovered_at)).offset(offset).limit(page_size)
        ).all()

        items = []
        for asset, job_name in rows:
            items.append(
                ProjectImageItem(
                    asset_id=asset.id,
                    job_id=asset.job_id,
                    job_name=job_name,
                    source_type=str(asset.source_type),
                    source_url=asset.source_url,
                    file_path=asset.nas_path or asset.original_name or f"{asset.id}.jpg",
                    thumbnail_url=f"/api/v1/curation/assets/{asset.id}/file",
                    file_size_bytes=0,
                    width=asset.width,
                    height=asset.height,
                    status=str(asset.status),
                    relevance_score=asset.relevance_score,
                    dedup_score=None,
                    annotation_path=asset.annotation_nas_path,
                    has_annotations=bool(asset.annotation_nas_path),
                    created_at=asset.discovered_at or datetime.now(timezone.utc),
                )
            )

        total_pages = math.ceil(total / page_size) if total > 0 else 1

        return ProjectImagesResponse(
            project_id=project_id,
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
        )

    @classmethod
    def create_project_assignment(
        cls,
        db: Session,
        project_id: uuid.UUID,
        req: ProjectAssignmentCreateRequest,
        current_user_id: int,
    ) -> dict:
        """Create annotation assignment and lease directly from project assets."""
        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            raise ValueError(f"Project {project_id} not found")

        # Find or create linked Dataset for this project
        dataset = None
        if req.dataset_name:
            dataset = db.execute(
                select(Dataset).where(and_(Dataset.project_id == project_id, Dataset.name == req.dataset_name))
            ).scalar_one_or_none()

        if not dataset:
            # Fall back to first dataset linked to project or create default
            dataset = db.execute(
                select(Dataset).where(Dataset.project_id == project_id).order_by(desc(Dataset.id))
            ).scalars().first()

        if not dataset:
            default_name = f"dataset_{project.project_code.lower()}_{uuid.uuid4().hex[:6]}"
            dataset = Dataset(
                project_id=project.id,
                name=default_name,
                title=f"{project.name} Annotation Dataset",
                remote_name="nas_default",
                remote_path=f"/data/datasets/{default_name}",
                project_status="ACTIVE",
                catalog_state="READY",
            )
            db.add(dataset)
            db.flush()

        # Select assets to assign
        if req.asset_ids:
            assets = db.execute(
                select(Asset)
                .join(Job, Job.id == Asset.job_id)
                .where(and_(Job.project_id == project_id, Asset.id.in_(req.asset_ids)))
            ).scalars().all()
        else:
            curated_statuses = (
                AssetStatus.COMPLETED,
                AssetStatus.NAS_VERIFIED,
                AssetStatus.READY_FOR_UPLOAD,
                AssetStatus.STANDARDIZED,
                AssetStatus.PROMOTED,
            )
            limit = req.max_items or 50
            assets = db.execute(
                select(Asset)
                .join(Job, Job.id == Asset.job_id)
                .where(and_(Job.project_id == project_id, Asset.status.in_(curated_statuses)))
                .limit(limit)
            ).scalars().all()

        # Create Assignment
        assignment = Assignment(
            dataset_id=dataset.id,
            directory_scope="/",
            scope_type="RECURSIVE",
            annotator_id=req.annotator_user_id,
            creator_id=current_user_id,
            requested_count=len(assets),
            allocated_count=len(assets),
            status="READY",
            catalog_version="1",
        )
        db.add(assignment)
        db.flush()

        # Add DatasetFiles and AssignmentItems
        item_count = 0
        for idx, a in enumerate(assets):
            rel_path = a.nas_path or a.original_name or f"{a.id}.jpg"
            clean_rel = "/" + rel_path.lstrip("/")
            file = DatasetFile(
                dataset_id=dataset.id,
                normalized_path=clean_rel,
                basename=clean_rel.split("/")[-1],
                extension=".jpg",
                category="IMAGE",
                catalog_version="1",
                file_state="ELIGIBLE",
            )
            db.add(file)
            db.flush()

            item = AssignmentItem(
                assignment_id=assignment.id,
                file_id=file.id,
                ordinal=idx + 1,
                item_state="PENDING",
            )
            db.add(item)
            item_count += 1

        # Advance project status to ANNOTATION if in DRAFT/READY
        if project.status in ("DRAFT", "READY_FOR_ANNOTATION", "COLLECTION"):
            project.status = "ANNOTATION"

        db.commit()
        db.refresh(assignment)

        return {
            "assignment_id": assignment.id,
            "project_id": str(project.id),
            "dataset_id": dataset.id,
            "items_assigned": item_count,
            "annotator_user_id": req.annotator_user_id,
            "status": assignment.status,
        }

    @classmethod
    def get_project_asset_eligibility(
        cls,
        db: Session,
        project_id: uuid.UUID,
        status_filter: Optional[str] = None,
        source_type: Optional[str] = None,
        search: Optional[str] = None,
    ) -> ProjectAssetEligibilitySummary:
        """Calculates exact asset counts and returns eligible IDs across all pages."""
        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            raise ValueError(f"Project {project_id} not found")

        # 1. Base query for all assets in project (only lightweight columns needed)
        base_stmt = (
            select(Asset.id, Asset.status, Asset.checksum_sha256)
            .join(Job, Job.id == Asset.job_id)
            .where(Job.project_id == project_id)
        )
        if status_filter and status_filter.upper() != "ALL":
            base_stmt = base_stmt.where(Asset.status == status_filter.lower())
        if source_type and source_type.upper() != "ALL":
            base_stmt = base_stmt.where(Asset.source_type == source_type.lower())
        if search and search.strip():
            q = f"%{search.strip().lower()}%"
            base_stmt = base_stmt.where(
                or_(
                    func.lower(Asset.original_name).like(q),
                    func.lower(Asset.source_item_id).like(q),
                    func.lower(Asset.nas_path).like(q),
                    func.lower(Job.name).like(q),
                )
            )

        all_matching_assets = db.execute(base_stmt).all()
        total_assets = len(all_matching_assets)

        # 2. Find assets that have already been assigned to active assignments
        # In our schema, DatasetFiles have fingerprints matching Asset.checksum_sha256 or basename matching asset.id
        active_assignments_stmt = (
            select(AssignmentItem.file_id)
            .join(Assignment, Assignment.id == AssignmentItem.assignment_id)
            .join(Dataset, Dataset.id == Assignment.dataset_id)
            .where(
                Dataset.project_id == project_id,
                Assignment.status != "CANCELLED",
            )
        )
        active_file_ids = set(db.execute(active_assignments_stmt).scalars().all())

        assigned_asset_ids = set()
        if active_file_ids:
            # Match by normalized_path containing asset.id or fingerprint in O(N + M)
            claimed_files = db.execute(
                select(DatasetFile.basename, DatasetFile.fingerprint)
                .where(DatasetFile.id.in_(active_file_ids))
            ).all()
            claimed_fingerprints = {fp for _, fp in claimed_files if fp}
            claimed_uuids = set()
            claimed_stems = set()
            for bname, _ in claimed_files:
                if not bname:
                    continue
                m = _UUID_RE.search(bname)
                if m:
                    claimed_uuids.add(m.group(0).lower())
                else:
                    claimed_stems.add(Path(bname).stem.lower())

            for aid_val, _, sha_val in all_matching_assets:
                aid_str = str(aid_val).lower()
                if aid_str in claimed_uuids or (sha_val and sha_val in claimed_fingerprints) or aid_str in claimed_stems:
                    assigned_asset_ids.add(aid_val)

        # 3. Categorize assets
        eligible_ids = []
        completed_count = 0
        excluded_count = 0

        curated_statuses = {
            AssetStatus.COMPLETED,
            AssetStatus.NAS_VERIFIED,
            AssetStatus.READY_FOR_UPLOAD,
            AssetStatus.STANDARDIZED,
            AssetStatus.PROMOTED,
        }

        for aid_val, st_val, _ in all_matching_assets:
            if aid_val in assigned_asset_ids:
                continue
            if st_val in curated_statuses:
                eligible_ids.append(aid_val)
            elif st_val == AssetStatus.COMPLETED:
                completed_count += 1
            else:
                excluded_count += 1

        return ProjectAssetEligibilitySummary(
            project_id=project_id,
            total_assets=total_assets,
            eligible_assets=len(eligible_ids),
            assigned_assets=len(assigned_asset_ids),
            completed_assets=completed_count,
            excluded_assets=excluded_count,
            eligible_asset_ids=eligible_ids,
        )

    @classmethod
    def create_dynamic_project_batches(
        cls,
        db: Session,
        project_id: uuid.UUID,
        req: ProjectBatchCreateRequest,
        current_user_id: int,
    ) -> ProjectBatchCreateResponse:
        """Atomically slices eligible assets into dynamic batches of size N and registers them."""
        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            raise ValueError(f"Project {project_id} not found")

        if req.images_per_batch <= 0:
            raise ValueError("Images per batch must be greater than 0")

        # 1. Resolve Dataset for Project
        dataset = None
        if req.dataset_id:
            dataset = db.execute(
                select(Dataset).where(and_(Dataset.id == req.dataset_id, Dataset.project_id == project_id))
            ).scalar_one_or_none()

        if not dataset:
            dataset = db.execute(
                select(Dataset).where(Dataset.project_id == project_id).order_by(desc(Dataset.id))
            ).scalars().first()

        if not dataset:
            # Fall back to dataset with matching name or create new
            default_name = f"dataset_{project.project_code.lower()}_{uuid.uuid4().hex[:6]}"
            dataset = Dataset(
                project_id=project.id,
                name=default_name,
                title=f"{project.name} Annotation Dataset",
                remote_name="nas_default",
                remote_path=f"/data/datasets/{default_name}",
                project_status="ACTIVE",
                catalog_state="READY",
            )
            db.add(dataset)
            db.flush()

        # 2. Resolve Asset IDs to include
        if req.select_all_matching:
            eligibility = cls.get_project_asset_eligibility(
                db, project_id, status_filter=req.status_filter, source_type=req.source_type, search=req.search
            )
            selected_uuids = eligibility.eligible_asset_ids
        elif req.asset_ids:
            selected_uuids = req.asset_ids
        else:
            raise ValueError("No assets selected for batching")

        if not selected_uuids:
            raise ValueError("Zero eligible assets found for batch creation")

        # 3. Retrieve and validate candidate assets from DB (with row lock to prevent concurrent double-claim)
        curated_statuses = (
            AssetStatus.COMPLETED,
            AssetStatus.NAS_VERIFIED,
            AssetStatus.READY_FOR_UPLOAD,
            AssetStatus.STANDARDIZED,
            AssetStatus.PROMOTED,
        )
        assets_stmt = (
            select(Asset)
            .join(Job, Job.id == Asset.job_id)
            .where(
                and_(
                    Job.project_id == project_id,
                    Asset.id.in_(selected_uuids),
                    Asset.status.in_(curated_statuses),
                )
            )
            .order_by(Asset.discovered_at.asc())
        )
        try:
            assets_stmt = assets_stmt.with_for_update(of=Asset, skip_locked=True)
        except Exception:
            pass
        assets = db.execute(assets_stmt).scalars().all()

        if not assets:
            raise ValueError("None of the specified assets are in eligible curated status")

        # 4. Strictly exclude any image already assigned (active, submitted, rejected, or completed)
        from app.annotation.models import ActiveImageClaim

        active_items_stmt = (
            select(DatasetFile.basename)
            .join(AssignmentItem, AssignmentItem.file_id == DatasetFile.id)
            .join(Assignment, Assignment.id == AssignmentItem.assignment_id)
            .where(
                Assignment.dataset_id == dataset.id,
                Assignment.status != "CANCELLED",
            )
        )
        claimed_stmt = (
            select(DatasetFile.basename)
            .join(ActiveImageClaim, ActiveImageClaim.file_id == DatasetFile.id)
            .where(DatasetFile.dataset_id == dataset.id)
        )
        active_stems = {
            Path(bn).stem
            for bn in (
                list(db.execute(active_items_stmt).scalars().all())
                + list(db.execute(claimed_stmt).scalars().all())
            )
            if bn
        }

        filtered_assets = [a for a in assets if str(a.id) not in active_stems]

        if not filtered_assets:
            raise ValueError("All selected assets are already assigned to annotators")

        requested_total = req.max_images if req.max_images is not None else len(filtered_assets)
        if requested_total <= 0:
            raise ValueError("Total number of images must be a positive integer")
        if req.images_per_batch > requested_total:
            raise ValueError(
                f"Batch size ({req.images_per_batch}) cannot exceed total images to assign ({requested_total})"
            )
        if len(filtered_assets) < requested_total:
            raise ValueError(
                f"Requested {requested_total} images, but only {len(filtered_assets)} unassigned images are available."
            )

        filtered_assets = filtered_assets[:requested_total]

        total_assets = len(filtered_assets)
        batch_size = req.images_per_batch
        num_batches = math.ceil(total_assets / batch_size)

        # 5. Require a valid active annotator
        if not req.annotator_user_id:
            raise ValueError("An annotator must be selected to assign batches.")
        user = db.execute(
            select(User).where(User.id == req.annotator_user_id, User.is_active.is_(True))
        ).scalar_one_or_none()
        if not user:
            raise ValueError(f"Annotator user #{req.annotator_user_id} not found or inactive")
        annotator_username = user.username
        assignee_id = user.id

        # 6. Create Batch Records & Slices
        created_batches: List[BatchDistributionItem] = []
        batch_prefix = req.batch_title_prefix.strip() or "Batch"

        # Find current highest batch index for naming continuity
        existing_count = db.execute(
            select(func.count(Assignment.id)).where(Assignment.dataset_id == dataset.id)
        ).scalar() or 0

        for b_idx in range(num_batches):
            start_idx = b_idx * batch_size
            end_idx = min(start_idx + batch_size, total_assets)
            batch_assets = filtered_assets[start_idx:end_idx]
            batch_num = existing_count + b_idx + 1
            batch_title = f"{batch_prefix} {batch_num} ({len(batch_assets)} images)"

            # Create Assignment (Batch)
            assignment = Assignment(
                dataset_id=dataset.id,
                directory_scope="images",
                scope_type="RECURSIVE",
                annotator_id=assignee_id,
                creator_id=current_user_id,
                requested_count=len(batch_assets),
                allocated_count=len(batch_assets),
                batch_size=batch_size,
                status="READY" if req.annotator_user_id else "DRAFT",
                catalog_version="v1",
                workspace_path=f"data/datasets/{dataset.name}/{annotator_username or 'unassigned'}/assignment_{batch_num}",
            )
            db.add(assignment)
            db.flush()

            # Reuse existing DatasetFiles (matching actual image extension) or create with real extension
            for ord_idx, a in enumerate(batch_assets, start=1):
                file = db.execute(
                    select(DatasetFile).where(
                        DatasetFile.dataset_id == dataset.id,
                        DatasetFile.category == "IMAGE",
                        DatasetFile.normalized_path.like(f"images/{a.id}.%"),
                    )
                ).scalar_one_or_none()
                if file is None:
                    ext = Path(str(a.nas_path)).suffix.lower() if a.nas_path else ".jpg"
                    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
                        ext = ".jpg"
                    ds_img_dir = Path("/data/datasets") / dataset.name / "images"
                    if ds_img_dir.is_dir():
                        for cand in ds_img_dir.glob(f"{a.id}.*"):
                            if cand.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"):
                                ext = cand.suffix.lower()
                                break
                    clean_rel = f"images/{a.id}{ext}"
                    file = DatasetFile(
                        dataset_id=dataset.id,
                        normalized_path=clean_rel,
                        basename=f"{a.id}{ext}",
                        extension=ext,
                        category="IMAGE",
                        catalog_version=dataset.current_catalog_version or "v1",
                        file_state="ELIGIBLE",
                        fingerprint=a.checksum_sha256,
                    )
                    db.add(file)
                    db.flush()

                item = AssignmentItem(
                    assignment_id=assignment.id,
                    file_id=file.id,
                    ordinal=ord_idx,
                    item_state="PENDING",
                )
                db.add(item)

                if req.annotator_user_id:
                    existing_claim = db.execute(
                        select(ActiveImageClaim).where(ActiveImageClaim.file_id == file.id)
                    ).scalar_one_or_none()
                    if existing_claim is None:
                        db.add(
                            ActiveImageClaim(
                                file_id=file.id,
                                assignment_id=assignment.id,
                                annotator_id=assignee_id,
                                claim_generation=1,
                            )
                        )
                    file.file_state = "ASSIGNED"

            if req.annotator_user_id:
                from app.annotation.models import SyncJob

                db.add(
                    SyncJob(
                        job_type="PREPARE_ASSIGNMENT",
                        status="QUEUED",
                        payload={
                            "assignment_id": assignment.id,
                            "dataset_id": dataset.id,
                            "annotator_id": assignee_id,
                            "file_count": len(batch_assets),
                        },
                        idempotency_key=f"prepare_assign_{assignment.id}",
                    )
                )

            created_batches.append(
                BatchDistributionItem(
                    batch_index=batch_num,
                    batch_title=batch_title,
                    assignment_id=assignment.id,
                    dataset_id=dataset.id,
                    image_count=len(batch_assets),
                    status=assignment.status,
                    annotator_id=req.annotator_user_id,
                    annotator_username=annotator_username,
                )
            )

        # Advance project status to ANNOTATION
        if project.status in ("DRAFT", "READY_FOR_ANNOTATION", "COLLECTION"):
            project.status = "ANNOTATION"

        db.commit()

        return ProjectBatchCreateResponse(
            project_id=project_id,
            dataset_id=dataset.id,
            dataset_name=dataset.name,
            total_images_batched=total_assets,
            images_per_batch_requested=batch_size,
            total_batches_created=len(created_batches),
            batches=created_batches,
        )

    @classmethod
    def create_project_job(
        cls,
        db: Session,
        project_id: uuid.UUID,
        req: ProjectJobCreateRequest,
        current_user_id: int,
    ) -> Job:
        """Create and launch a sourcing job directly linked to this project with automatic taxonomy inheritance."""
        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            raise ValueError(f"Project {project_id} not found")

        from app.curation.services.job_service import JobService
        from app.curation.domain.enums import SourceType

        # 1. Automatic Query and Concept Resolution from Project Taxonomy
        derived_query = (req.query or "").strip()
        if not derived_query:
            # Derive authoritative query from project label taxonomy
            taxonomy = project.label_taxonomy or []
            if taxonomy:
                primary_class = taxonomy[0]
                # Combine class name, search prompts and synonyms
                prompts = primary_class.get("prompts") or []
                synonyms = primary_class.get("synonyms") or []
                cname = primary_class.get("name") or project.name
                
                # Check for all class names if multiple classes
                if len(taxonomy) > 1:
                    class_names = [t.get("name") for t in taxonomy if t.get("name")]
                    derived_query = ", ".join(class_names)
                elif prompts:
                    derived_query = prompts[0]
                elif cname:
                    derived_query = cname
            elif project.target_labels:
                derived_query = ", ".join(project.target_labels)
            else:
                derived_query = project.name

        # 2. Source resolution: If request does not specify sources, inherit from project source_config
        req_sources = req.sources
        if not req_sources and project.source_config:
            proj_sources = project.source_config.get("sources") or []
            if proj_sources and project.source_config.get("default_mode") == "custom":
                req_sources = proj_sources

        source_enums = []
        if req_sources:
            for s in req_sources:
                try:
                    source_enums.append(SourceType(s))
                except Exception:
                    pass

        # 3. Inherit complete project configurations (immutable snapshot on the job)
        job_config = dict(req.config or {})

        # Inherit advanced source settings if configured on project
        if project.source_config and "advanced" in project.source_config:
            for adv_k, adv_v in project.source_config["advanced"].items():
                if adv_k not in job_config:
                    job_config[adv_k] = adv_v

        if "nas_path" not in job_config and project.nas_path:
            job_config["nas_path"] = project.nas_path
        if "storage_destination" not in job_config and project.storage_destination:
            job_config["storage_destination"] = project.storage_destination
        if "task_type" not in job_config and project.task_type:
            job_config["task_type"] = project.task_type
        if "label_taxonomy" not in job_config and project.label_taxonomy:
            job_config["label_taxonomy"] = project.label_taxonomy
        if "target_labels" not in job_config and project.target_labels:
            job_config["target_labels"] = project.target_labels
        if "ai_config" not in job_config and project.ai_config:
            job_config["ai_config"] = project.ai_config

        # Store resolved search queries and synonyms inside config snapshot for Celery workers & AI pipeline
        job_config["_project_taxonomy_snapshot"] = project.label_taxonomy or []
        job_config["_project_task_contract"] = project.task_type

        # If sources is None or empty, pass None to JobService so auto-fan-out across available sources is triggered
        job_svc = JobService(db)
        job = job_svc.create(
            query=derived_query,
            sources=source_enums if source_enums else None,
            name=req.name or f"{project.name} - {derived_query[:30]}",
            target_count=req.target_count or project.target_count,
            config=job_config,
            project_id=project.id,
        )
        db.flush()

        # Advance project status to COLLECTION if in DRAFT or ACTIVE
        if project.status in ("DRAFT", "ACTIVE"):
            project.status = "COLLECTION"

        # Start the job so the data collection pipeline immediately runs
        try:
            job = job_svc.start(job.id)
        except Exception as exc:
            logger.error(f"Error starting job {job.id}: {exc}")

        db.commit()
        db.refresh(job)
        return job

    @classmethod
    def list_project_jobs(cls, db: Session, project_id: uuid.UUID) -> List[ProjectJobSummary]:
        jobs = db.execute(
            select(Job).where(Job.project_id == project_id).order_by(desc(Job.created_at))
        ).scalars().all()
        return [
            ProjectJobSummary(
                id=j.id,
                project_id=j.project_id,
                name=j.name,
                query=j.query,
                status=str(j.status),
                sources=j.sources or [],
                target_count=j.target_count or 0,
                total_discovered=j.discovered_count or 0,
                total_downloaded=j.downloaded_count or 0,
                total_filtered_out=(j.rejected_count or 0) + (j.duplicate_count or 0),
                total_accepted=j.accepted_count or 0,
                created_at=j.created_at or datetime.now(timezone.utc),
                updated_at=j.updated_at or datetime.now(timezone.utc),
            )
            for j in jobs
        ]

    @classmethod
    def list_project_datasets(cls, db: Session, project_id: uuid.UUID) -> List[ProjectDatasetSummary]:
        datasets = db.execute(
            select(Dataset).where(Dataset.project_id == project_id).order_by(desc(Dataset.created_at))
        ).scalars().all()
        summaries = []
        for d in datasets:
            file_count = db.execute(
                select(func.count(DatasetFile.id)).where(DatasetFile.dataset_id == d.id)
            ).scalar() or 0
            assignment_count = db.execute(
                select(func.count(Assignment.id)).where(Assignment.dataset_id == d.id)
            ).scalar() or 0
            summaries.append(
                ProjectDatasetSummary(
                    id=d.id,
                    project_id=d.project_id,
                    name=d.name,
                    title=d.title,
                    description=d.description,
                    remote_path=d.remote_path,
                    project_status=d.project_status,
                    catalog_state=d.catalog_state,
                    file_count=file_count,
                    assignment_count=assignment_count,
                    created_at=d.created_at,
                    updated_at=d.updated_at,
                )
            )
        return summaries

    @classmethod
    def get_project_assignment_overview(cls, db: Session, project_id: Optional[uuid.UUID] = None) -> Dict[str, Any]:
        """Return project-level and per-annotator batch/image distribution metrics."""
        proj_query = select(Project)
        if project_id is not None:
            proj_query = proj_query.where(Project.id == project_id)
        projects = db.execute(proj_query.order_by(desc(Project.created_at))).scalars().all()
        if project_id is not None and not projects:
            raise ValueError(f"Project {project_id} not found")

        project_summaries = []
        annotator_rows = []

        for proj in projects:
            elig = cls.get_project_asset_eligibility(db, proj.id)
            ds_ids = db.execute(select(Dataset.id).where(Dataset.project_id == proj.id)).scalars().all()

            assigns = []
            if ds_ids:
                assigns = db.execute(
                    select(Assignment, User.username)
                    .outerjoin(User, User.id == Assignment.annotator_id)
                    .where(Assignment.dataset_id.in_(ds_ids), Assignment.status != "CANCELLED")
                    .order_by(Assignment.id.asc())
                ).all()

            total_assigned = sum(a.allocated_count for a, _ in assigns)
            total_images = total_assigned + elig.eligible_assets
            annotator_ids = {a.annotator_id for a, _ in assigns}

            proj_completed = 0
            proj_pending_review = 0
            proj_accepted = 0
            proj_rejected = 0

            # Batch-fetch item_state counts for all assignments in this project in 1 query
            counts_by_assign: Dict[int, Dict[str, int]] = {}
            if assigns:
                a_ids = [a.id for a, _ in assigns]
                sc_all = db.execute(
                    select(AssignmentItem.assignment_id, AssignmentItem.item_state, func.count(AssignmentItem.id))
                    .where(AssignmentItem.assignment_id.in_(a_ids))
                    .group_by(AssignmentItem.assignment_id, AssignmentItem.item_state)
                ).all()
                for aid_val, st, cnt in sc_all:
                    counts_by_assign.setdefault(aid_val, {})[str(st).upper()] = int(cnt)

            per_ann: Dict[int, Dict[str, Any]] = {}
            for a, uname in assigns:
                sc = counts_by_assign.get(a.id, {})
                acc = sc.get("VERIFIED_COMPLETE", 0) + sc.get("COMPLETED", 0)
                rej = sc.get("REJECTED", 0)
                pend_rev = sc.get("SUBMITTED", 0) + sc.get("UPLOAD_PENDING", 0) + sc.get("BACKGROUND_DECLARED", 0)
                comp = acc + pend_rev
                rem = max(0, a.allocated_count - acc - pend_rev)

                proj_completed += comp
                proj_pending_review += pend_rev
                proj_accepted += acc
                proj_rejected += rej

                entry = per_ann.setdefault(
                    a.annotator_id,
                    {
                        "annotator_id": a.annotator_id,
                        "annotator_username": uname or f"User #{a.annotator_id}",
                        "project_id": str(proj.id),
                        "project_name": proj.name,
                        "total_assigned": 0,
                        "batches_count": 0,
                        "batches": [],
                        "completed": 0,
                        "pending_review": 0,
                        "accepted": 0,
                        "rejected": 0,
                        "remaining_work": 0,
                    },
                )
                entry["total_assigned"] += a.allocated_count
                entry["batches_count"] += 1
                entry["batches"].append({
                    "assignment_id": a.id,
                    "image_count": a.allocated_count,
                    "status": a.status,
                    "pending_review": pend_rev,
                    "updated_at": a.updated_at.isoformat() if getattr(a, "updated_at", None) else None,
                })
                entry["completed"] += comp
                entry["pending_review"] += pend_rev
                entry["accepted"] += acc
                entry["rejected"] += rej
                entry["remaining_work"] += rem

            project_summaries.append({
                "project_id": str(proj.id),
                "project_name": proj.name,
                "total_images": total_images,
                "assigned_images": total_assigned,
                "unassigned_images": elig.eligible_assets,
                "annotators_count": len(annotator_ids),
                "batches_count": len(assigns),
                "completed_images": proj_completed,
                "pending_review_images": proj_pending_review,
                "accepted_images": proj_accepted,
                "rejected_images": proj_rejected,
            })
            annotator_rows.extend(per_ann.values())

        return {"projects": project_summaries, "annotators": annotator_rows}

    @classmethod
    def list_project_assignments(cls, db: Session, project_id: uuid.UUID) -> List[ProjectAssignmentSummary]:
        datasets = db.execute(select(Dataset.id).where(Dataset.project_id == project_id)).scalars().all()
        if not datasets:
            return []

        assignments = db.execute(
            select(Assignment, Dataset.name.label("dataset_name"), User.username.label("annotator_username"))
            .join(Dataset, Dataset.id == Assignment.dataset_id)
            .outerjoin(User, User.id == Assignment.annotator_id)
            .where(Assignment.dataset_id.in_(datasets))
            .order_by(desc(Assignment.id))
        ).all()

        summaries = []
        for a, dataset_name, annotator_username in assignments:
            items = db.execute(
                select(AssignmentItem.item_state, func.count(AssignmentItem.id))
                .where(AssignmentItem.assignment_id == a.id)
                .group_by(AssignmentItem.item_state)
            ).all()
            state_counts = {state: count for state, count in items}

            pending_count = state_counts.get("PENDING", 0) + state_counts.get("LEASED", 0) + state_counts.get("DOWNLOADING", 0)
            in_progress_count = state_counts.get("IN_PROGRESS", 0) + state_counts.get("ANNOTATING", 0)
            completed_count = (
                state_counts.get("COMPLETED", 0)
                + state_counts.get("VERIFIED_COMPLETE", 0)
                + state_counts.get("SUBMITTED", 0)
                + state_counts.get("UPLOAD_PENDING", 0)
                + state_counts.get("BACKGROUND_DECLARED", 0)
            )
            rejected_count = state_counts.get("REJECTED", 0)

            summaries.append(
                ProjectAssignmentSummary(
                    id=a.id,
                    project_id=project_id,
                    dataset_id=a.dataset_id,
                    dataset_name=dataset_name,
                    annotator_id=a.annotator_id,
                    annotator_username=annotator_username or f"User #{a.annotator_id}",
                    requested_count=a.requested_count,
                    allocated_count=a.allocated_count,
                    status=a.status,
                    pending_count=pending_count,
                    in_progress_count=in_progress_count,
                    completed_count=completed_count,
                    rejected_count=rejected_count,
                    created_at=a.created_at,
                    updated_at=a.updated_at,
                )
            )
        return summaries

    @classmethod
    def get_project_assignment_overview(cls, db: Session, project_id: Optional[uuid.UUID] = None) -> Dict[str, Any]:
        """Return project-level and per-annotator batch/image distribution metrics."""
        proj_query = select(Project)
        if project_id is not None:
            proj_query = proj_query.where(Project.id == project_id)
        projects = db.execute(proj_query.order_by(desc(Project.created_at))).scalars().all()
        if project_id is not None and not projects:
            raise ValueError(f"Project {project_id} not found")

        project_summaries = []
        annotator_rows = []

        for proj in projects:
            elig = cls.get_project_asset_eligibility(db, proj.id)
            ds_ids = db.execute(select(Dataset.id).where(Dataset.project_id == proj.id)).scalars().all()

            assigns = []
            if ds_ids:
                assigns = db.execute(
                    select(Assignment, User.username)
                    .outerjoin(User, User.id == Assignment.annotator_id)
                    .where(Assignment.dataset_id.in_(ds_ids), Assignment.status != "CANCELLED")
                    .order_by(Assignment.id.asc())
                ).all()

            total_assigned = sum(a.allocated_count for a, _ in assigns)
            total_images = total_assigned + elig.eligible_assets
            annotator_ids = {a.annotator_id for a, _ in assigns}

            proj_completed = 0
            proj_pending_review = 0
            proj_accepted = 0
            proj_rejected = 0

            # Batch-fetch item_state counts for all assignments in this project in 1 query
            counts_by_assign: Dict[int, Dict[str, int]] = {}
            if assigns:
                a_ids = [a.id for a, _ in assigns]
                sc_all = db.execute(
                    select(AssignmentItem.assignment_id, AssignmentItem.item_state, func.count(AssignmentItem.id))
                    .where(AssignmentItem.assignment_id.in_(a_ids))
                    .group_by(AssignmentItem.assignment_id, AssignmentItem.item_state)
                ).all()
                for aid_val, st, cnt in sc_all:
                    counts_by_assign.setdefault(aid_val, {})[str(st).upper()] = int(cnt)

            per_ann: Dict[int, Dict[str, Any]] = {}
            for a, uname in assigns:
                sc = counts_by_assign.get(a.id, {})
                acc = sc.get("VERIFIED_COMPLETE", 0) + sc.get("COMPLETED", 0)
                rej = sc.get("REJECTED", 0)
                pend_rev = sc.get("SUBMITTED", 0) + sc.get("UPLOAD_PENDING", 0) + sc.get("BACKGROUND_DECLARED", 0)
                comp = acc + pend_rev
                rem = max(0, a.allocated_count - acc - pend_rev)

                proj_completed += comp
                proj_pending_review += pend_rev
                proj_accepted += acc
                proj_rejected += rej

                entry = per_ann.setdefault(
                    a.annotator_id,
                    {
                        "annotator_id": a.annotator_id,
                        "annotator_username": uname or f"User #{a.annotator_id}",
                        "project_id": str(proj.id),
                        "project_name": proj.name,
                        "total_assigned": 0,
                        "batches_count": 0,
                        "batches": [],
                        "completed": 0,
                        "pending_review": 0,
                        "accepted": 0,
                        "rejected": 0,
                        "remaining_work": 0,
                    },
                )
                entry["total_assigned"] += a.allocated_count
                entry["batches_count"] += 1
                entry["batches"].append({
                    "assignment_id": a.id,
                    "image_count": a.allocated_count,
                    "status": a.status,
                    "pending_review": pend_rev,
                    "updated_at": a.updated_at.isoformat() if getattr(a, "updated_at", None) else None,
                })
                entry["completed"] += comp
                entry["pending_review"] += pend_rev
                entry["accepted"] += acc
                entry["rejected"] += rej
                entry["remaining_work"] += rem

            project_summaries.append({
                "project_id": str(proj.id),
                "project_name": proj.name,
                "total_images": total_images,
                "assigned_images": total_assigned,
                "unassigned_images": elig.eligible_assets,
                "annotators_count": len(annotator_ids),
                "batches_count": len(assigns),
                "completed_images": proj_completed,
                "pending_review_images": proj_pending_review,
                "accepted_images": proj_accepted,
                "rejected_images": proj_rejected,
            })
            annotator_rows.extend(per_ann.values())

        return {"projects": project_summaries, "annotators": annotator_rows}

    @classmethod
    def list_project_reviews(
        cls, db: Session, project_id: uuid.UUID, status_filter: Optional[str] = None
    ) -> List[ProjectReviewItemSummary]:
        reviews: List[ProjectReviewItemSummary] = []
        datasets = db.execute(select(Dataset.id).where(Dataset.project_id == project_id)).scalars().all()
        if datasets:
            stmt = (
                select(
                    AssignmentItem,
                    DatasetFile,
                    Assignment.annotator_id,
                    User.username.label("annotator_username"),
                )
                .join(Assignment, Assignment.id == AssignmentItem.assignment_id)
                .join(DatasetFile, DatasetFile.id == AssignmentItem.file_id)
                .outerjoin(User, User.id == Assignment.annotator_id)
                .where(Assignment.dataset_id.in_(datasets))
            )

            if status_filter:
                stmt = stmt.where(AssignmentItem.item_state == status_filter)
            else:
                stmt = stmt.where(AssignmentItem.item_state.in_(("SUBMITTED", "COMPLETED", "REJECTED", "IN_PROGRESS")))

            rows = db.execute(stmt.order_by(desc(AssignmentItem.updated_at)).limit(100)).all()

            for item, file, annotator_id, annotator_username in rows:
                sub = db.execute(
                    select(AnnotationSubmission)
                    .where(
                        and_(
                            AnnotationSubmission.assignment_id == item.assignment_id,
                            AnnotationSubmission.file_id == item.file_id,
                        )
                    )
                    .order_by(desc(AnnotationSubmission.id))
                ).scalars().first()

                image_url = f"/api/v1/annotation/assignments/{item.assignment_id}/images/{item.file_id}"

                reviews.append(
                    ProjectReviewItemSummary(
                        id=item.id,
                        assignment_id=item.assignment_id,
                        file_id=item.file_id,
                        ordinal=item.ordinal,
                        file_path=file.normalized_path,
                        image_url=image_url,
                        item_state=item.item_state,
                        annotator_id=annotator_id,
                        annotator_username=annotator_username or f"User #{annotator_id}",
                        submission_id=sub.id if sub else None,
                        raw_content=sub.raw_content if sub else None,
                        validation_state=sub.validation_state if sub else None,
                        created_at=item.updated_at,
                        updated_at=item.updated_at,
                    )
                )

        # Also query AI automated annotation reviews from AnnotationReview
        from app.project.models import AnnotationReview
        ai_stmt = (
            select(AnnotationReview, Asset)
            .join(Asset, Asset.id == AnnotationReview.asset_id)
            .where(AnnotationReview.project_id == project_id)
        )
        if status_filter:
            ai_stmt = ai_stmt.where(AnnotationReview.review_status == status_filter.upper())
        
        ai_rows = db.execute(ai_stmt.order_by(desc(AnnotationReview.created_at)).limit(100)).all()
        for rev, asset in ai_rows:
            import json
            raw_str = json.dumps(rev.annotation_data) if isinstance(rev.annotation_data, dict) else str(rev.annotation_data or "")
            reviews.append(
                ProjectReviewItemSummary(
                    id=abs(hash(str(rev.id))) % 2147483647,
                    assignment_id=0,
                    file_id=0,
                    ordinal=1,
                    file_path=f"images/{asset.id}.jpg",
                    image_url=f"/api/v1/curation/assets/{asset.id}/thumbnail",
                    item_state=rev.review_status,
                    annotator_id=0,
                    annotator_username=f"SAM 3 ({rev.task_type})",
                    submission_id=None,
                    raw_content=raw_str,
                    validation_state="VALID",
                    created_at=rev.created_at,
                    updated_at=rev.updated_at,
                )
            )

        return reviews

    @classmethod
    def review_project_item(
        cls,
        db: Session,
        project_id: uuid.UUID,
        item_id: int,
        action: str,
        reviewer_id: int,
        reason: Optional[str] = None,
    ) -> dict:
        item = db.execute(select(AssignmentItem).where(AssignmentItem.id == item_id)).scalar_one_or_none()
        action_upper = action.upper()
        if not item:
            # Check AnnotationReview
            from app.project.models import AnnotationReview
            revs = db.execute(select(AnnotationReview).where(AnnotationReview.project_id == project_id)).scalars().all()
            found_rev = None
            for r in revs:
                if (abs(hash(str(r.id))) % 2147483647) == item_id:
                    found_rev = r
                    break
            if found_rev:
                found_rev.review_status = "APPROVED" if action_upper == "APPROVE" else "REJECTED"
                found_rev.reviewed_by = reviewer_id
                found_rev.reviewed_at = datetime.now(timezone.utc)
                db.commit()
                return {"status": "ok", "action": action_upper, "item_id": item_id}
            raise ValueError("Review item not found")

        if action_upper == "APPROVE":
            item.item_state = "COMPLETED"
            item.error = None
        elif action_upper == "REJECT":
            item.item_state = "REJECTED"
            item.error = reason or "Rejected during review verification"
        else:
            raise ValueError(f"Invalid review action: {action}. Must be APPROVE or REJECT.")

        item.updated_at = datetime.now(timezone.utc)

        audit = AuditEvent(
            user_id=reviewer_id,
            action=f"ITEM_REVIEW_{action_upper}",
            resource_type="ASSIGNMENT_ITEM",
            resource_id=str(item.id),
            details={"assignment_id": item.assignment_id, "file_id": item.file_id, "reason": reason},
        )
        db.add(audit)
        db.commit()
        db.refresh(item)

        return {
            "item_id": item.id,
            "status": item.item_state,
            "action": action_upper,
            "error": item.error,
        }

    @classmethod
    def get_global_dashboard_metrics(cls, db: Session) -> DashboardGlobalMetricsResponse:
        total_projects = db.execute(select(func.count(Project.id))).scalar() or 0
        active_projects = db.execute(
            select(func.count(Project.id)).where(Project.status.in_(("COLLECTION", "ANNOTATION", "ACTIVE")))
        ).scalar() or 0

        total_jobs = db.execute(select(func.count(Job.id))).scalar() or 0
        active_jobs = db.execute(
            select(func.count(Job.id)).where(Job.status.in_((JobStatus.RUNNING, JobStatus.DISCOVERING)))
        ).scalar() or 0

        total_assets_discovered = db.execute(select(func.coalesce(func.sum(Job.discovered_count), 0))).scalar() or 0
        total_assets_curated = db.execute(select(func.coalesce(func.sum(Job.accepted_count), 0))).scalar() or 0

        total_datasets = db.execute(select(func.count(Dataset.id))).scalar() or 0
        total_assignments = db.execute(select(func.count(Assignment.id))).scalar() or 0

        total_annotated_items = db.execute(
            select(func.count(AssignmentItem.id)).where(AssignmentItem.item_state == "COMPLETED")
        ).scalar() or 0

        total_pending_review = db.execute(
            select(func.count(AssignmentItem.id)).where(AssignmentItem.item_state == "SUBMITTED")
        ).scalar() or 0

        active_annotators_count = db.execute(
            select(func.count(func.distinct(Assignment.annotator_id))).where(
                Assignment.status.in_(("READY", "IN_PROGRESS"))
            )
        ).scalar() or 0

        recent_projs = cls.list_projects(db, skip=0, limit=5)

        recent_audits = db.execute(
            select(AuditEvent).order_by(desc(AuditEvent.created_at)).limit(10)
        ).scalars().all()

        recent_activity = []
        for a in recent_audits:
            recent_activity.append({
                "id": a.id,
                "action": a.action,
                "resource_type": a.resource_type,
                "resource_id": a.resource_id,
                "user_id": a.user_id,
                "created_at": a.created_at.isoformat() if a.created_at else None,
                "details": a.details,
            })

        return DashboardGlobalMetricsResponse(
            total_projects=total_projects,
            active_projects=active_projects,
            total_jobs=total_jobs,
            active_jobs=active_jobs,
            total_assets_discovered=int(total_assets_discovered),
            total_assets_curated=int(total_assets_curated),
            total_datasets=total_datasets,
            total_assignments=total_assignments,
            total_annotated_items=total_annotated_items,
            total_pending_review=total_pending_review,
            active_annotators_count=active_annotators_count,
            nas_storage_status="ONLINE",
            recent_projects=recent_projs,
            recent_activity=recent_activity,
        )

    @classmethod
    def list_project_predictions(
        cls, db: Session, project_id: uuid.UUID, limit: int = 100, offset: int = 0
    ) -> List[Any]:
        from app.project.models import AiPrediction
        return db.execute(
            select(AiPrediction)
            .where(AiPrediction.project_id == project_id)
            .order_by(desc(AiPrediction.created_at))
            .offset(offset)
            .limit(limit)
        ).scalars().all()

    @classmethod
    def list_annotation_reviews(
        cls, db: Session, project_id: uuid.UUID, status: Optional[str] = None, limit: int = 100, offset: int = 0
    ) -> List[Any]:
        from app.project.models import AnnotationReview
        stmt = select(AnnotationReview).where(AnnotationReview.project_id == project_id)
        if status and status.upper() != "ALL":
            stmt = stmt.where(AnnotationReview.review_status == status.upper())
        return db.execute(stmt.order_by(desc(AnnotationReview.created_at)).offset(offset).limit(limit)).scalars().all()

    @classmethod
    def review_action(
        cls,
        db: Session,
        project_id: uuid.UUID,
        review_id: uuid.UUID,
        action: str,
        reviewer_id: Optional[int],
        comments: Optional[str] = None,
        annotation_data: Optional[dict] = None,
    ) -> Any:
        from app.project.models import AnnotationReview
        rev = db.execute(
            select(AnnotationReview).where(
                and_(AnnotationReview.id == review_id, AnnotationReview.project_id == project_id)
            )
        ).scalar_one_or_none()
        if not rev:
            raise ValueError(f"Review {review_id} not found for project {project_id}")

        action_upper = action.upper()
        if action_upper == "APPROVE":
            rev.review_status = "APPROVED"
        elif action_upper == "REJECT":
            rev.review_status = "REJECTED"
        elif action_upper == "EDIT":
            rev.review_status = "EDITED"
            if annotation_data:
                rev.annotation_data = annotation_data
            rev.revision_number += 1
        else:
            raise ValueError(f"Invalid review action: {action}")

        rev.reviewed_by = reviewer_id
        rev.comments = comments or rev.comments
        rev.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(rev)
        return rev

    @classmethod
    def list_project_versions(cls, db: Session, project_id: uuid.UUID) -> List[Any]:
        from app.project.models import DatasetVersion
        return db.execute(
            select(DatasetVersion)
            .where(DatasetVersion.project_id == project_id)
            .order_by(desc(DatasetVersion.created_at))
        ).scalars().all()

    @classmethod
    def create_project_version(
        cls, db: Session, project_id: uuid.UUID, req: Any
    ) -> Any:
        from app.project.models import DatasetVersion, Project
        project = db.execute(select(Project).where(Project.id == project_id)).scalar_one_or_none()
        if not project:
            raise ValueError(f"Project {project_id} not found")

        curated_statuses = (
            AssetStatus.COMPLETED,
            AssetStatus.NAS_VERIFIED,
            AssetStatus.READY_FOR_UPLOAD,
            AssetStatus.STANDARDIZED,
            AssetStatus.PROMOTED,
        )
        total_imgs = db.execute(
            select(func.count(Asset.id))
            .join(Job, Job.id == Asset.job_id)
            .where(and_(Job.project_id == project.id, Asset.status.in_(curated_statuses)))
        ).scalar() or 0

        total_annos = db.execute(
            select(func.count(AssignmentItem.id))
            .join(Assignment, Assignment.id == AssignmentItem.assignment_id)
            .join(Dataset, Dataset.id == Assignment.dataset_id)
            .where(and_(Dataset.project_id == project.id, AssignmentItem.item_state == "COMPLETED"))
        ).scalar() or 0

        version_path = f"{project.nas_path or '/data/datasets'}/versions/{req.version_tag}"
        manifest = {
            "project_name": project.name,
            "project_code": project.project_code,
            "task_type": project.task_type,
            "version_tag": req.version_tag,
            "export_format": req.export_format,
            "total_images": total_imgs,
            "total_annotations": total_annos,
            "taxonomy": project.label_taxonomy or project.target_labels,
            "storage_path": version_path,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        # Build actual physical export package
        try:
            from app.project.export_engine import ExportEngine
            export_res = ExportEngine.build_export(db, project_id, req.export_format)
            if export_res:
                manifest.update(export_res)
                version_path = export_res.get("zip_path", version_path)
        except Exception as exc:
            logger.warning(f"Note: automatic export build: {exc}")

        dv = DatasetVersion(
            project_id=project.id,
            version_tag=req.version_tag,
            task_type=project.task_type,
            total_images=total_imgs,
            total_annotations=total_annos,
            export_format=req.export_format.upper(),
            storage_path=version_path,
            manifest=manifest,
        )
        db.add(dv)
        db.commit()
        db.refresh(dv)
        return dv

    @classmethod
    def export_project(
        cls,
        db: Session,
        project_id: uuid.UUID,
        export_format: str,
        output_zip_path: Optional[Path] = None,
    ) -> Dict[str, Any]:
        """Export project images and annotations strictly formatted for target task/format."""
        from app.project.export_engine import ExportEngine
        return ExportEngine.build_export(db, project_id, export_format, output_zip_path)
