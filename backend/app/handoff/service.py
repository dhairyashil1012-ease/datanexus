"""Hand-off service: bridges completed Curation Jobs into Annotation Datasets."""

import logging
import uuid
from typing import Optional, Dict, Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.slugify import job_folder_name
from app.handoff.models import DatasetSource
from app.annotation.models import Dataset, SyncJob, AuditEvent
from app.curation.db.models.job import Job
from app.curation.domain.enums import JobStatus

logger = logging.getLogger(__name__)
settings = get_settings()


def send_job_to_annotation(
    db: Session,
    job_id: uuid.UUID,
    current_user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Idempotently registers a Curation Job as an Annotation Dataset and enqueues catalog scanning."""
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Sourcing job {job_id} not found")

    # Check for existing hand-off
    existing_link = db.query(DatasetSource).filter(DatasetSource.job_id == job_id).first()
    if existing_link:
        ds = db.query(Dataset).filter(Dataset.id == existing_link.dataset_id).first()
        if ds:
            return {
                "status": "ok",
                "is_new": False,
                "dataset_id": ds.id,
                "dataset_name": ds.name,
                "job_id": job.id,
                "catalog_scan_job_id": None,
                "message": f"Job already linked to Dataset '{ds.name}' (ID: {ds.id})",
            }

    # Generate folder name and paths
    folder_name = job_folder_name(job.name, job.id)
    remote_path = f"{settings.dataset_root}/{folder_name}"

    # Ensure dataset name uniqueness
    base_name = folder_name
    counter = 1
    while db.query(Dataset).filter(Dataset.name == folder_name).first() is not None:
        folder_name = f"{base_name}-{counter}"
        counter += 1

    ds = Dataset(
        name=folder_name,
        title=job.name or f"Job {str(job.id)[:8]}",
        description=f"Auto-generated from Curation Job {job.id} (Query: {job.query})",
        remote_name=settings.default_remote_name,
        remote_path=remote_path,
        catalog_state="SCANNING",
        project_status="ACTIVE",
        project_id=job.project_id,
    )
    db.add(ds)
    db.flush()  # populate ds.id

    link = DatasetSource(
        dataset_id=ds.id,
        job_id=job.id,
        created_by=current_user_id,
    )
    db.add(link)

    # Note: Catalog scan is not queued ahead of time here because auto_annotate_dataset_task
    # materializes files, runs model inference, and directly populates dataset_files and
    # dataset_directories to READY status. Queueing CATALOG_SCAN prematurely causes sync_worker
    # to scan an empty disk directory and wipe the dataset catalog before inference completes.

    # Trigger automatic annotation & catalog population on GPU worker
    try:
        from app.curation.tasks.filtering_tasks import auto_annotate_dataset_task
        auto_annotate_dataset_task.delay(str(job.id), ds.id)
    except Exception as e:
        logger.warning(f"Could not enqueue auto_annotate_dataset_task via Celery: {e}. Executing inline...")
        try:
            from app.handoff.auto_annotate import run_auto_annotate_pipeline
            run_auto_annotate_pipeline(str(job.id), ds.id)
        except Exception as e2:
            logger.error(f"Failed running inline auto_annotate_pipeline: {e2}")

    if current_user_id:
        audit = AuditEvent(
            user_id=current_user_id,
            action="JOB_HANDOFF_TO_ANNOTATION",
            resource_type="dataset",
            resource_id=str(ds.id),
            details={"job_id": str(job.id), "dataset_name": ds.name},
        )
        db.add(audit)

    db.commit()
    db.refresh(ds)

    logger.info(f"Successfully handed off Job {job.id} -> Dataset {ds.id} ({ds.name})")

    return {
        "status": "ok",
        "is_new": True,
        "dataset_id": ds.id,
        "dataset_name": ds.name,
        "job_id": job.id,
        "catalog_scan_job_id": None,
        "message": f"Successfully created Dataset '{ds.name}' and enqueued auto-annotation pipeline",
    }


def get_job_handoff_status(db: Session, job_id: uuid.UUID) -> Optional[DatasetSource]:
    return db.query(DatasetSource).filter(DatasetSource.job_id == job_id).first()


def get_dataset_source_job(db: Session, dataset_id: int) -> Optional[DatasetSource]:
    return db.query(DatasetSource).filter(DatasetSource.dataset_id == dataset_id).first()
