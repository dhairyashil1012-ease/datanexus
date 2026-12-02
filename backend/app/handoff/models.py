"""Model for cross-schema linking between Curation Jobs and Annotation Datasets."""

from datetime import datetime, timezone
import uuid
from typing import Optional
from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


PK_TYPE = BigInteger().with_variant(Integer, "sqlite")


class DatasetSource(Base):
    """Maps an Annotation Dataset back to its originating Curation Sourcing Job."""

    __tablename__ = "dataset_sources"
    __table_args__ = {"schema": "annotation"}

    id: Mapped[int] = mapped_column(PK_TYPE, primary_key=True, autoincrement=True)
    dataset_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("annotation.datasets.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("curation.jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    created_by: Mapped[Optional[int]] = mapped_column(
        BigInteger,
        ForeignKey("annotation.users.id", ondelete="SET NULL"),
        nullable=True,
    )
