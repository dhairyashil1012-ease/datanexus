"""Central registry for source discovery and download Celery tasks.

Separating task registration from JobService eliminates circular imports between
services and Celery task definitions.
"""

from typing import Dict, Optional, Set
from app.curation.domain.enums import SourceType

_SOURCE_DISCOVERY_TASKS: Dict[SourceType, str] = {}
_SOURCE_DOWNLOAD_TASKS: Dict[SourceType, str] = {}


def register_source_discovery_task(source_type: SourceType, task_dotted_path: str) -> None:
    """Register a Celery discovery task path for a given SourceType."""
    _SOURCE_DISCOVERY_TASKS[source_type] = task_dotted_path


def register_source_download_task(source_type: SourceType, task_dotted_path: str) -> None:
    """Register a Celery download task path for a given SourceType."""
    _SOURCE_DOWNLOAD_TASKS[source_type] = task_dotted_path


def _ensure_discovery_tasks_registered() -> None:
    """Trigger import of discovery_tasks module to populate registry if empty."""
    if len(_SOURCE_DISCOVERY_TASKS) < 10:
        import app.curation.tasks.discovery_tasks  # noqa: F401


def get_source_discovery_tasks() -> Dict[SourceType, str]:
    """Get mapping of all registered discovery tasks."""
    _ensure_discovery_tasks_registered()
    return _SOURCE_DISCOVERY_TASKS


def get_source_discovery_task(source_type: SourceType) -> Optional[str]:
    """Lookup discovery task for a source type."""
    _ensure_discovery_tasks_registered()
    return _SOURCE_DISCOVERY_TASKS.get(source_type)


def get_implemented_sources() -> Set[SourceType]:
    """Return all sources with registered discovery tasks."""
    _ensure_discovery_tasks_registered()
    return set(_SOURCE_DISCOVERY_TASKS.keys())
