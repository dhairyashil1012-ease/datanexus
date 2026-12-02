"""Pydantic schemas for Curation-to-Annotation Hand-off."""

from datetime import datetime
import uuid
from typing import Optional
from pydantic import BaseModel


class HandoffResponse(BaseModel):
    status: str
    is_new: bool
    dataset_id: int
    dataset_name: str
    job_id: uuid.UUID
    catalog_scan_job_id: Optional[int] = None
    message: str


class HandoffStatusOut(BaseModel):
    job_id: uuid.UUID
    dataset_id: Optional[int] = None
    dataset_name: Optional[str] = None
    created_at: Optional[datetime] = None
