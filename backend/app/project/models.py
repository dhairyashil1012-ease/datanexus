"""Project Management Domain Models."""

from datetime import datetime
import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.curation.db.models.job import Job
    from app.curation.db.models.asset import Asset
    from app.annotation.models import Dataset


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (
        Index("idx_projects_status", "status"),
        Index("idx_projects_code", "project_code"),
        {"schema": "curation", "extend_existing": True},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_code: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    task_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="OBJECT_DETECTION"
    )
    target_labels: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    target_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DRAFT"
    )

    # Project-centric storage, taxonomy and AI configurations
    storage_destination: Mapped[str] = mapped_column(
        String(32), nullable=False, default="nas"
    )
    nas_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    label_taxonomy: Mapped[list[Dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    ai_config: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    source_config: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    dataset_goal: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )

    created_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("annotation.users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    jobs: Mapped[List["Job"]] = relationship(
        "Job", back_populates="project"
    )
    datasets: Mapped[List["Dataset"]] = relationship(
        "Dataset", back_populates="project"
    )
    predictions: Mapped[List["AiPrediction"]] = relationship(
        "AiPrediction", back_populates="project", cascade="all, delete-orphan"
    )
    reviews: Mapped[List["AnnotationReview"]] = relationship(
        "AnnotationReview", back_populates="project", cascade="all, delete-orphan"
    )
    versions: Mapped[List["DatasetVersion"]] = relationship(
        "DatasetVersion", back_populates="project", cascade="all, delete-orphan"
    )



class AiPrediction(Base):
    """Canonical model inference predictions from SAM 3.1 or VLM."""
    __tablename__ = "ai_predictions"
    __table_args__ = (
        Index("idx_ai_predictions_project", "project_id"),
        Index("idx_ai_predictions_job", "job_id"),
        Index("idx_ai_predictions_asset", "asset_id"),
        Index("idx_ai_predictions_status", "status"),
        {"schema": "curation"},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curation.projects.id", ondelete="CASCADE"), nullable=True
    )
    job_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curation.jobs.id", ondelete="CASCADE"), nullable=True
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curation.assets.id", ondelete="CASCADE"), nullable=False
    )
    model_name: Mapped[str] = mapped_column(
        String(64), nullable=False, default="sam3.1_multiplex"
    )
    model_version: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    class_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    class_name: Mapped[str] = mapped_column(String(128), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    image_width: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    image_height: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    bbox_xyxy: Mapped[Optional[list[float]]] = mapped_column(JSONB, nullable=True)
    mask_polygon: Mapped[Optional[list[Any]]] = mapped_column(JSONB, nullable=True)
    segmentation_format: Mapped[str] = mapped_column(
        String(32), nullable=False, default="polygon"
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending_review"
    )
    prediction_metadata: Mapped[Dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    project: Mapped[Optional["Project"]] = relationship("Project", back_populates="predictions")
    reviews: Mapped[List["AnnotationReview"]] = relationship("AnnotationReview", back_populates="prediction")


class AnnotationReview(Base):
    """Human review, acceptance, edits, and rejections of annotations."""
    __tablename__ = "annotation_reviews"
    __table_args__ = (
        Index("idx_annotation_reviews_project", "project_id"),
        Index("idx_annotation_reviews_asset", "asset_id"),
        Index("idx_annotation_reviews_status", "review_status"),
        {"schema": "curation"},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curation.projects.id", ondelete="CASCADE"), nullable=False
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curation.assets.id", ondelete="CASCADE"), nullable=False
    )
    prediction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curation.ai_predictions.id", ondelete="SET NULL"), nullable=True
    )
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    annotation_data: Mapped[Dict[str, Any]] = mapped_column(JSONB, nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING"
    )  # PENDING, APPROVED, REJECTED, EDITED
    reviewed_by: Mapped[Optional[int]] = mapped_column(
        BigInteger, ForeignKey("annotation.users.id", ondelete="SET NULL"), nullable=True
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    comments: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    # Relationships
    project: Mapped["Project"] = relationship("Project", back_populates="reviews")
    prediction: Mapped[Optional["AiPrediction"]] = relationship("AiPrediction", back_populates="reviews")


class DatasetVersion(Base):
    """Immutable, reproducible frozen dataset snapshots."""
    __tablename__ = "dataset_versions"
    __table_args__ = (
        Index("idx_dataset_versions_project", "project_id"),
        UniqueConstraint("project_id", "version_tag", name="uq_project_version_tag"),
        {"schema": "curation"},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curation.projects.id", ondelete="CASCADE"), nullable=False
    )
    version_tag: Mapped[str] = mapped_column(String(32), nullable=False)
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    total_images: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_annotations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    export_format: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    manifest: Mapped[Dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # Relationships
    project: Mapped["Project"] = relationship("Project", back_populates="versions")
