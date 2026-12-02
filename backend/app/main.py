"""Single Unified FastAPI Backend Entrypoint.

Unifies:
1. Authentication & Users (/api/v1/auth, /api/v1/users)
2. Sourcing & Curation API (/api/v1/curation)
3. Annotation API (/api/v1/annotation)
4. Sourcing-to-Annotation Handoff (/api/v1/handoff)
5. Desktop App Compatibility Layer (/api/v1)
6. WebSockets (/ws)
"""

from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.redis_client import get_redis
from app.db.session import engine

# Models & Registries
import app.project.models  # noqa: F401

# Routers
from app.project.router import router as project_router
from app.auth.router import router as auth_router
from app.auth.users_router import router as users_router
from app.handoff.api import router as handoff_router
from app.curation.api.router import router as curation_router
from app.curation.api.ws.job_progress_ws import router as ws_router
from app.annotation.api import router as annotation_router
from app.compat.router import router as compat_router

configure_logging()
logger = logging.getLogger("unified_backend")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Unified Vision AI Platform...")
    # Ensure domain mappers are configured across all models
    from app.db.registry import ensure_mappers_configured
    ensure_mappers_configured()

    # Ensure source discovery tasks are registered for all 13 connectors
    try:
        import app.curation.tasks.discovery_tasks  # noqa: F401
        logger.info("Registered all curation source discovery connectors.")
    except Exception as e:
        logger.warning(f"Could not import curation discovery tasks: {e}")

    # Verify Redis connectivity
    try:
        r = get_redis()
        r.ping()
        logger.info("Connected to Redis successfully.")
    except Exception as e:
        logger.warning(f"Could not connect to Redis at startup: {e}")

    # Verify DB connectivity
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        logger.info("Connected to PostgreSQL successfully.")
    except Exception as e:
        logger.warning(f"Database connectivity warning: {e}")

    yield

    logger.info("Shutting down Unified Vision AI Platform...")


app = FastAPI(
    title="DataNexus — Unified AI Data & Annotation Platform",
    description="DataNexus unified API combining Data Sourcing & Curation V3 with NAS Annotation Management and Desktop Compatibility.",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

# CORS Middleware
origins = settings.cors_allowed_origins_list
if not origins:
    origins = ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount Routers
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(project_router)
app.include_router(curation_router)
app.include_router(annotation_router)
app.include_router(handoff_router)
app.include_router(compat_router)
app.include_router(ws_router)


@app.get("/health", tags=["Health"])
@app.get("/healthz", tags=["Health"])
def health_check():
    return {
        "status": "ok",
        "service": "unified_platform_backend",
        "version": "1.0.0",
    }


@app.get("/ready", tags=["Health"])
def readiness_check():
    try:
        r = get_redis()
        r.ping()
        redis_ok = True
    except Exception:
        redis_ok = False

    return {
        "status": "ready" if redis_ok else "degraded",
        "redis": "connected" if redis_ok else "disconnected",
    }
