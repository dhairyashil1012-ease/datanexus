"""Data Sourcing & Curation API aggregator."""

from fastapi import APIRouter, Depends
from app.core.permissions import require_role
from app.curation.api.v1 import (
    jobs,
    assets,
    credentials,
    sources,
    stats,
    exports,
    nas,
)

router = APIRouter(
    prefix="/api/v1/curation",
    dependencies=[Depends(require_role(["SUPER_ADMIN", "ADMIN", "DATA_ENGINEER", "REVIEWER", "ANNOTATOR"]))],
)

router.include_router(jobs.router)
router.include_router(assets.router)
router.include_router(credentials.router)
router.include_router(sources.router)
router.include_router(stats.router)
router.include_router(exports.router)
router.include_router(nas.router)

__all__ = ["router"]
