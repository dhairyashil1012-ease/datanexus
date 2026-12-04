"""Centralized Model Registry and SQLAlchemy Mapper Configuration."""

import logging
from sqlalchemy.orm import configure_mappers

logger = logging.getLogger(__name__)
_mappers_configured = False


def ensure_mappers_configured() -> None:
    """Import all domain models and configure SQLAlchemy mappers across all services/workers."""
    global _mappers_configured
    if _mappers_configured:
        return

    import app.curation.db.models.job  # noqa: F401
    import app.curation.db.models.asset  # noqa: F401
    import app.curation.db.models.image_batch  # noqa: F401
    import app.curation.db.models.candidate_window  # noqa: F401
    import app.curation.db.models.candidate_reservation  # noqa: F401
    import app.curation.db.models.credential  # noqa: F401
    import app.curation.db.models.export_job  # noqa: F401
    import app.curation.db.models.nas_config  # noqa: F401
    import app.curation.db.models.job_source_task  # noqa: F401
    import app.curation.db.models  # noqa: F401
    import app.annotation.models  # noqa: F401
    import app.handoff.models  # noqa: F401
    import app.project.models  # noqa: F401

    try:
        configure_mappers()
        _mappers_configured = True
        logger.debug("All domain SQLAlchemy mappers successfully configured.")
    except Exception as e:
        logger.error(f"Error configuring SQLAlchemy mappers: {e}")
        raise
