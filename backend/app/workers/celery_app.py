"""Unified Celery Application Entry Point.

Exposes the Celery instance for worker and beat runners.
Usage:
  celery -A app.workers.celery_app worker -Q discovery,download,standardize,cleanup,orchestration,export -c 8
  celery -A app.workers.celery_app worker -Q filtering -c 1
  celery -A app.workers.celery_app beat
"""

from app.curation.tasks.celery_app import celery_app
from app.db.registry import ensure_mappers_configured

ensure_mappers_configured()

__all__ = ["celery_app"]
