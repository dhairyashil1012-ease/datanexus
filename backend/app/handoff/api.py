"""API router for Curation-to-Annotation Hand-off."""

import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.auth.models import User
from app.core.permissions import require_role
from app.handoff.schemas import HandoffResponse, HandoffStatusOut
from app.handoff.service import send_job_to_annotation, get_job_handoff_status
from app.annotation.models import Dataset

router = APIRouter(prefix="/api/v1/handoff", tags=["Curation-to-Annotation Hand-off"])


@router.post("/jobs/{job_id}/send-to-annotation", response_model=HandoffResponse)
def trigger_send_to_annotation(
    job_id: uuid.UUID,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    """Register a completed sourcing job as an annotation dataset with a catalog scan."""
    result = send_job_to_annotation(db, job_id, current_user_id=current_user.id)
    return HandoffResponse(**result)


@router.get("/jobs/{job_id}/status", response_model=HandoffStatusOut)
def check_job_handoff_status(
    job_id: uuid.UUID,
    current_user: User = Depends(require_role(["DATA_ENGINEER", "ANNOTATION_MANAGER", "SUPER_ADMIN", "ADMIN", "ANNOTATOR"])),
    db: Session = Depends(get_db),
):
    """Check if a sourcing job has been sent to annotation."""
    link = get_job_handoff_status(db, job_id)
    if not link:
        return HandoffStatusOut(job_id=job_id)

    ds = db.query(Dataset).filter(Dataset.id == link.dataset_id).first()
    return HandoffStatusOut(
        job_id=job_id,
        dataset_id=link.dataset_id,
        dataset_name=ds.name if ds else None,
        created_at=link.created_at,
    )
