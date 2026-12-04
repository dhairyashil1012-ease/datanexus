"""Single synchronous SQLAlchemy engine/session shared by FastAPI and Celery workers."""

from collections.abc import Iterator
from contextlib import contextmanager
import logging
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
    max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "8")),
    pool_timeout=45,
    pool_recycle=1800,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


def _init_mappers():
    try:
        from app.db.registry import ensure_mappers_configured
        ensure_mappers_configured()
    except Exception as exc:
        logger.warning(f"Mapper configuration deferred: {exc}")

_init_mappers()


def dispose_engine_for_fork() -> None:
    """Drop every pooled connection inherited from parent process on prefork worker initialization."""
    engine.dispose(close=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: yields a request-scoped database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Context manager for Celery tasks and background scripts: commits on success, rolls back on error."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except BaseException:
        try:
            db.rollback()
        except Exception:
            try:
                db.invalidate()
            except Exception:
                pass
        raise
    finally:
        try:
            db.close()
        except Exception:
            try:
                db.invalidate()
            except Exception:
                pass
