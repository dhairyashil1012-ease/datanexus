# 1. Project Overview, Business Problem & Architecture

## 1.1 Project Overview

**Name:** DataNexus — Unified Vision AI Data & Annotation Platform (`unified_platform`)  
**Primary Objective:** Provide an end-to-end, production-oriented platform that automates visual dataset sourcing (from web search, YouTube, Kaggle, Roboflow, public datasets, and NAS shares), curates and deduplicates images using AI models (CLIP, pHash, SAM 3.1), hands off curated datasets into an annotation catalog, orchestrates human labeling via a desktop client (`local-app` + X-AnyLabeling), and exports versioned training datasets (e.g., YOLO).

---

## 1.2 Business Problem & Why This Project Was Developed

Computer Vision teams typically struggle with two disconnected toolchains:
1. **Data Sourcing & Curation (formerly `data_sourcing_automation` / App B):** Finding, downloading, deduplicating, and relevance-filtering thousands of images from heterogeneous sources (Kaggle, Roboflow, YouTube frames, DuckDuckGo web search, public benchmarks, and private NAS).
2. **Dataset Cataloging & Human Annotation (formerly `admin-web` + `desktop-app` / App A):** Managing large NAS image directories, atomically assigning non-overlapping batches to annotators without double-work, verifying submissions, and syncing labels back to storage.

`unified_platform` consolidates both systems into a **single monorepo** with:
- A **single FastAPI backend** (`backend/app/main.py`)
- A **unified PostgreSQL 16 database** partitioned into two schemas (`curation` and `annotation`) linked by `annotation.dataset_sources` and `curation.projects`
- A **React 19 SPA** (`frontend/`) replacing legacy Jinja2 templates
- **100% backward compatibility** for the existing `local-app` desktop annotator client via `app/compat/router.py`

---

## 1.3 Target Users & RBAC Roles

Defined in `backend/app/core/permissions.py` (`ROLE_ALIASES`) and `backend/app/auth/models.py`:

| Role | Legacy Alias | Primary Responsibilities |
|---|---|---|
| `SUPER_ADMIN` | `ADMIN` | Full unrestricted platform access, user/role management, project deletion, system settings. |
| `DATA_ENGINEER` | — | Creates projects, configures source credentials, runs sourcing/curation jobs, triggers hand-offs, freezes dataset versions, exports datasets. |
| `ANNOTATION_MANAGER` | `MANAGER` | Manages annotation datasets, creates atomic assignments for annotators, reviews/approves/rejects submissions. |
| `ANNOTATOR` | — | Uses `local-app` (Tkinter + X-AnyLabeling) or Web UI to pull assigned image batches, label them, and submit annotations. |

---

## 1.4 Technology Stack

- **Backend:** Python 3.13 (`>=3.13,<3.14`), FastAPI, Uvicorn, Pydantic v2 (`pydantic-settings`), SQLAlchemy 2.0, Alembic, `psycopg` (v3).
- **Task Queues & Caching:** Celery 5.4+ (Redis broker & result backend), Celery Beat, Flower, Redis 7, plus a custom PostgreSQL `FOR UPDATE SKIP LOCKED` `sync-worker`.
- **AI / Computer Vision:** PyTorch 2.6.0 (CUDA 12.4), TorchVision 0.21.0, Ultralytics CLIP, Meta SAM 3 (`sam3` editable local package), OpenCV (`opencv-python-headless`), Pillow, `imagehash`, `scenedetect`, `transformers`, `timm`.
- **Data Connectors & Transfer:** `yt-dlp` (+ `deno` runtime), `kaggle`, `kagglehub`, `roboflow`, `ddgs`, `img2dataset`, `rclone`, `smbprotocol`, `paramiko` (SFTP).
- **Security:** `argon2-cffi` (Argon2id), `pyjwt` (HS256), `cryptography` (Fernet `CredentialCipher`), Redis-backed login rate limiting, HTTP-only cookie + CSRF double-submit token.
- **Frontend:** React 19, TypeScript, Vite 8, Tailwind CSS v4, Radix UI, TanStack React Query v5, React Router v7, React Hook Form + Zod, Sonner, Lucide Icons.
- **Desktop Client (`local-app/`):** Python Tkinter GUI + `httpx` client + local SQLite/filesystem cache + X-AnyLabeling integration.
- **Infrastructure:** Docker Compose (9 services), Nginx (reverse proxy on ports 80/8080/8081 mapped to host 8082/8083/8084), PostgreSQL 16 Alpine, Redis 7 Alpine.

---

## 1.5 Complete Project Directory Tree & Component Responsibilities

```text
unified_platform/
├── backend/                          # Active Unified FastAPI + Celery + Sync Worker
│   ├── alembic/                      # Linear DB migrations (0001 -> 0002 -> 0003)
│   ├── app/
│   │   ├── main.py                   # Single FastAPI entrypoint (lifespan, CORS, routers, /health, /ready)
│   │   ├── cli.py                    # Admin CLI (create-admin)
│   │   ├── core/                     # Unified config, security, RBAC, rate limiting, Redis, logging
│   │   ├── db/                       # Unified SQLAlchemy engine, SessionLocal, session_scope, model registry
│   │   ├── auth/                     # User & Device models, /api/v1/auth, /api/v1/users
│   │   ├── project/                  # Project-centric domain: Project, AiPrediction, AnnotationReview, DatasetVersion, ExportEngine
│   │   ├── curation/                 # Sourcing & curation pipeline (API, 13+ connectors, filtering, storage, Celery tasks)
│   │   ├── annotation/               # Dataset catalog, atomic assignments, submissions, audit events
│   │   ├── handoff/                  # Cross-schema bridge (DatasetSource) + SAM 3.1 auto-annotation pipeline
│   │   ├── compat/                   # Desktop client backward-compatibility router (/api/v1/*)
│   │   └── workers/                  # Unified Celery entrypoint + PostgreSQL sync_worker (rclone/local NAS)
│   ├── sam3/                         # Local editable Meta SAM 3 package
│   ├── tests/                        # 6 pytest integration/unit test suites
│   ├── Dockerfile                    # CPU image (Python 3.13 + rclone + ffmpeg + deno + uv)
│   └── pyproject.toml                # Unified Python dependencies
├── frontend/                         # Active React 19 SPA (Vite + Tailwind + Radix UI)
│   └── src/
│       ├── api/                      # Typed fetch client with Bearer/Cookie/CSRF/X-API-Key handling
│       ├── components/               # AppShell, Sidebar, Topbar, UI primitives
│       ├── lib/                      # AuthContext, WebSocket client, env helpers
│       └── pages/                    # Dashboard, Projects, Curation Jobs, Annotation Datasets/Assignments/Review, Team, Activity, Settings
├── local-app/                        # Active Annotator Desktop Client (Tkinter + annotator_agent)
├── nginx/                            # Active Reverse Proxy (serves frontend/dist + proxies /api, /ws, /flower, /health)
├── scripts/                          # Operational scripts (start.sh, stop.sh, health.sh, verify_migrations.py)
├── secrets/                          # rclone.conf mount for NAS access
├── docker-compose.yml                # 9-service orchestration stack
├── .env.example / .env               # Environment configuration
│
├── admin-web/                        # [LEGACY] Pre-merge Annotation Web App (not used by docker-compose.yml)
├── data_sourcing_automation/         # [LEGACY] Pre-merge Data Sourcing App (not used by docker-compose.yml)
├── desktop-app/                      # [LEGACY] Pre-merge Desktop App copy
├── PROJECT_ANALYSIS/                 # Historical merge audit & design docs
└── docs/                             # Historical refactoring & architecture audit docs
```

### Key File Role Mapping

| Responsibility | Primary Files |
|---|---|
| **Starts the application** | `docker-compose.yml` (`api`, `worker-io`, `worker-gpu`, `beat`, `sync-worker`, `flower`, `nginx`), `backend/app/main.py` |
| **Initializes the system** | `backend/app/main.py` (`lifespan`), `backend/app/db/registry.py` (`ensure_mappers_configured`), `backend/app/cli.py` (`create-admin`) |
| **Business logic** | `backend/app/project/service.py`, `backend/app/curation/services/job_service.py`, `backend/app/handoff/service.py`, `backend/app/handoff/auto_annotate.py`, `backend/app/annotation/assignment_service.py` |
| **Database communication** | `backend/app/db/session.py`, `backend/app/project/models.py`, `backend/app/auth/models.py`, `backend/app/curation/db/models/*`, `backend/app/annotation/models.py`, `backend/app/handoff/models.py` |
| **Exposes APIs** | `backend/app/auth/router.py`, `users_router.py`, `backend/app/project/router.py`, `backend/app/curation/api/router.py`, `backend/app/annotation/api.py`, `backend/app/handoff/api.py`, `backend/app/compat/router.py`, `backend/app/curation/api/ws/job_progress_ws.py` |
| **Background tasks** | `backend/app/workers/celery_app.py`, `backend/app/curation/tasks/*.py`, `backend/app/workers/sync_worker/worker.py` |
| **External integrations** | `backend/app/curation/connectors/*.py`, `backend/app/workers/sync_worker/transfer.py`, `backend/app/workers/sync_worker/catalog_adapter.py` |
| **Configuration** | `backend/app/core/config.py`, `backend/app/annotation/config.py` (wrapper), `.env` |
| **Errors & logging** | `backend/app/core/logging.py`, `backend/app/core/exceptions.py`, `backend/app/curation/core/exceptions.py` |

### Confirmed Legacy / Unused / Duplicate Artifacts Inside `backend/app/`
1. **`backend/app/annotation/main.py`, `backend/app/annotation/routers/dashboard.py`, `backend/app/annotation/templates/*.html`, `backend/app/annotation/static/*`**: Legacy Jinja2 server-rendered UI from `admin-web`. `dashboard.py` is **not** mounted in `backend/app/annotation/api.py` or `backend/app/main.py`.
2. **`backend/app/curation/main.py`**: Legacy standalone FastAPI entrypoint for curation; superseded by `backend/app/main.py`.
3. **`backend/app/curation/core/config.py`**: Legacy `Settings` class with pre-merge defaults (`localhost:5432/data_automation`); unified configuration lives in `backend/app/core/config.py`.
4. **Root `admin-web/`, `data_sourcing_automation/`, `desktop-app/`**: Pre-merge standalone repositories retained alongside `unified_platform`. `docker-compose.yml` builds exclusively from `./backend`, `./frontend`, and `./nginx`.

---

## 1.6 Complete System Architecture (Actual Implemented Components)

```mermaid
flowchart TB
    subgraph Clients
        WebUser["Web User (Browser)"]
        DesktopUser["Annotator Desktop (local-app + X-AnyLabeling)"]
    end

    subgraph Gateway["Nginx Reverse Proxy (unified_gateway: 8082->80, 8083->8080, 8084->8081)"]
        SPA["React 19 SPA (frontend/dist)"]
        Proxy["Reverse Proxy (/api, /ws, /flower, /health)"]
    end

    subgraph Backend["FastAPI Backend (unified_api:8000)"]
        Auth["Auth & Users (/api/v1/auth, /users)"]
        Proj["Projects (/api/v1/projects)"]
        CurAPI["Curation (/api/v1/curation)"]
        AnnAPI["Annotation (/api/v1/annotation)"]
        Handoff["Handoff (/api/v1/handoff)"]
        Compat["Desktop Compat (/api/v1)"]
        WS["WebSocket (/ws/v1/jobs/{id})"]
    end

    subgraph DataStores["Data & Broker Layer"]
        PG[("PostgreSQL 16 (unified_db:5436)\nSchemas: curation | annotation")]
        Redis[("Redis 7 (unified_redis:6378)\nBroker | Rate Limit | Pub/Sub | Locks")]
        Storage["Volumes: unified_nas_data (/data),\nunified_work_data, unified_staging_data"]
    end

    subgraph Workers["Background Workers"]
        WIO["Celery worker-io\n(discovery, download, standardize, cleanup, orchestration, export)"]
        WGPU["Celery worker-gpu [profile: gpu]\n(filtering: CLIP, SAM 3.1, auto-annotate)"]
        Beat["Celery beat\n(watchdog, schedules, orphan cleanup)"]
        SyncW["sync-worker\n(PG FOR UPDATE SKIP LOCKED + rclone/local)"]
        Flower["Celery Flower (:5555)"]
    end

    subgraph External["External Sources & NAS"]
        Sources["Kaggle, Roboflow, YouTube (yt-dlp),\nDuckDuckGo (ddgs), COCO/VOC/KITTI, NAS"]
        NAS["Remote NAS (SFTP/SMB/Rclone)"]
    end

    WebUser -->|HTTP/WS| Proxy
    WebUser -->|Static| SPA
    DesktopUser -->|HTTP :8083->8080| Proxy
    Proxy --> Auth & Proj & CurAPI & AnnAPI & Handoff & Compat & WS

    Auth & Proj & CurAPI & AnnAPI & Handoff & Compat --> PG
    Auth & CurAPI & WS <--> Redis
    CurAPI -->|Delay Tasks| Redis
    Redis --> WIO & WGPU
    Beat -->|Cron Tasks| Redis
    WIO & WGPU --> PG
    WIO & WGPU <--> Storage
    WIO --> Sources
    SyncW <-->|SKIP LOCKED| PG
    SyncW <--> Storage
    SyncW <--> NAS
    Flower <--> Redis
```

### Component Failure Modes
- **PostgreSQL (`unified_db`) down:** API endpoints fail with 500s; `sync-worker` and Celery tasks fail on DB sessions; `/ready` only checks Redis, so `/ready` may still report `ready` even if DB is unreachable.
- **Redis (`unified_redis`) down:** `/ready` returns `degraded`; login rate limiting gracefully bypasses (`check_login_rate_limit` catches exceptions and logs a warning); Celery task dispatch and WebSocket live progress stop working.
- **`worker-gpu` not running (since it uses `profiles: ["gpu"]`):** Filtering tasks and `auto_annotate_dataset_task` stay queued unless `docker compose --profile gpu up` is used; note `handoff/service.py` falls back to inline `run_auto_annotate_pipeline` only if `.delay()` itself raises an exception (not if Redis accepts the message with no GPU consumer).
- **`sync-worker` down:** `SyncJob` rows (`CATALOG_SCAN`, `PREPARE_ASSIGNMENT`, `UPLOAD_ANNOTATION`) remain `QUEUED` in `annotation.sync_jobs`, stalling dataset scans and NAS annotation uploads until `sync-worker` restarts.
