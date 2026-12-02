"""Desktop App Compatibility Layer.

Ensures that the desktop annotator application (local-app/annotator_agent)
can communicate with the unified backend on its legacy /api/v1 routes
without any client-side modifications.
"""

from fastapi import APIRouter
from app.annotation.routers import (
    assignments,
    datasets,
    images,
    nas,
    submissions,
    sync_jobs,
)
from app.auth.users_router import (
    heartbeat,
    enroll_device,
)

router = APIRouter(prefix="/api/v1", tags=["Desktop Compatibility Layer"])

# Mount compatibility endpoints
router.include_router(assignments.router)
router.include_router(images.router)
router.include_router(datasets.router)
router.include_router(submissions.router)
router.include_router(nas.router)
router.include_router(sync_jobs.router)

# Direct compatibility aliases for desktop app
router.add_api_route("/heartbeat", heartbeat, methods=["POST"])
router.add_api_route("/devices/enroll", enroll_device, methods=["POST"])

__all__ = ["router"]
