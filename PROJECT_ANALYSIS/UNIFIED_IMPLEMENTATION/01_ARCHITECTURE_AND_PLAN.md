# 01: Architecture & Implementation Plan

**Execution Phase:** Phase 1 – Unified Vision AI Data & Annotation Platform  
**Document Version:** 1.0.0  
**Date:** 2026-11-20  
**Architect:** Principal Software Architect, Senior Backend/DevOps/Frontend Architect  
**Workspace:** `/home/easemyai/Testing/unified_platform`

---

## 1. System Architecture Blueprint

The unified platform consolidates three isolated components into a single **Modular Monolith with Specialized Asynchronous Workers**, fronted by a unified **Nginx Gateway** and a single **React 19 Single Page Application**.

```mermaid
flowchart TD
    subgraph ClientTier["Client Tier"]
        Browser["Web Browser (React 19 SPA)\nPort 80 (HTTPS ready)"]
        DesktopApp["Desktop App / X-AnyLabeling\nPort 8080 / Port 80"]
    end

    subgraph GatewayTier["Nginx Gateway (Single Address)"]
        Nginx["Nginx Reverse Proxy\n(nginx/nginx.conf)\nPorts 80 & 8080"]
    end

    subgraph BackendTier["Unified FastAPI Backend (Python 3.13)"]
        API["FastAPI Application\n(backend/app/main.py)"]
        AuthModule["app/auth/ (Argon2id + JWT + RBAC)"]
        CurationModule["app/curation/ (Jobs, Assets, Sources, VLM)"]
        AnnotationModule["app/annotation/ (Datasets, Leases, Submissions)"]
        HandoffModule["app/handoff/ (Job -> Dataset Linking)"]
        CompatLayer["app/compat/ (Desktop App Compatibility Routes)"]
    end

    subgraph DataTier["Data & Cache Tier"]
        DB[("PostgreSQL 16\nunified_platform DB")]
        SchemaCuration["schema: curation\n(UUID PKs)"]
        SchemaAnnotation["schema: annotation\n(BigInt PKs)"]
        BridgeTable["annotation.dataset_sources\n(Cross-Schema Link)"]
        Redis[("Redis 7\nBroker, Pub/Sub, Locks, Rate Limits")]
        
        DB --- SchemaCuration
        DB --- SchemaAnnotation
        SchemaCuration <--> BridgeTable <--> SchemaAnnotation
    end

    subgraph WorkerTier["Specialized Background Workers"]
        WorkerIO["Celery IO Worker (Concurrency: 8)\nQueues: discovery, download, standardize, cleanup, export"]
        WorkerGPU["Celery GPU Worker (Concurrency: 1)\nQueue: filtering (NVIDIA RTX A4000 CUDA)"]
        Beat["Celery Beat Scheduler"]
        SyncWorker["Annotation Sync Worker\n(sync_worker/ - PostgreSQL Queue & Rclone)"]
        Flower["Celery Flower (Port 5555 / via Nginx /flower)"]
    end

    subgraph StorageTier["Physical Storage"]
        LocalSSD[("Local NVMe SSD (/work)\nStaging & Cache")]
        NAS[("Enterprise NAS (/nas)\nRaw Images, Workspaces, Labels")]
    end

    Browser <-->|HTTP / WS| Nginx
    DesktopApp <-->|HTTP REST| Nginx
    
    Nginx -->|Serve Static SPA /| Browser
    Nginx -->|Proxy /api/* & /ws/*| API
    Nginx -->|Proxy /flower/ (Super Admin)| Flower
    
    API --> AuthModule
    API --> CurationModule
    API --> AnnotationModule
    API --> HandoffModule
    API --> CompatLayer
    
    API --> DB
    API --> Redis
    
    Redis --> WorkerIO
    Redis --> WorkerGPU
    Beat --> Redis
    
    WorkerIO <--> DB
    WorkerGPU <--> DB
    SyncWorker <--> DB
    
    WorkerIO --> LocalSSD
    WorkerGPU --> LocalSSD
    WorkerIO --> NAS
    SyncWorker --> NAS
```

---

## 2. Target Directory & Package Structure

```
unified_platform/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                  # Single unified FastAPI entry point
│   │   ├── cli.py                   # Administrative CLI (create-admin, maintenance)
│   │   ├── core/                    # Unified config, security, exceptions, logging
│   │   │   ├── config.py            # Pydantic v2 BaseSettings loading .env
│   │   │   ├── security.py          # Argon2id password hasher & JWT manager
│   │   │   ├── permissions.py       # Role-Based Access Control dependency (require_role)
│   │   │   ├── rate_limit.py        # Redis-backed login rate limiter
│   │   │   ├── logging.py           # Structured logging
│   │   │   └── redis_client.py      # Shared Redis connection pool
│   │   ├── auth/                    # Unified user identity, accounts, tokens, and roles
│   │   │   ├── router.py            # /api/v1/auth/* endpoints
│   │   │   ├── users_router.py      # /api/v1/users/* endpoints
│   │   │   ├── models.py            # User and Device models in schema 'annotation'
│   │   │   └── schemas.py           # Pydantic validation schemas
│   │   ├── curation/                # All data sourcing, filtering, connectors, and tasks
│   │   │   ├── api/                 # /api/v1/curation/* (jobs, sources, assets, exports, nas, stats)
│   │   │   ├── models/              # Job, Asset, ImageBatch, CandidateWindow, etc. (schema: curation)
│   │   │   ├── schemas/             # Pydantic request/response models
│   │   │   ├── services/            # JobService, CandidateReservationService, NasWriter, etc.
│   │   │   ├── domain/              # State machines & domain enums
│   │   │   ├── connectors/          # 12+ Source connectors (Roboflow, Kaggle, COCO, etc.) & NAS clients
│   │   │   ├── filtering/           # SmolVLM, YOLO-World, CLIP, SAM3, pHash deduplication
│   │   │   ├── storage/             # Window staging, local filesystem, NasWriter
│   │   │   └── tasks/               # Celery discovery, ingest, standardize, filtering, cleanup tasks
│   │   ├── annotation/              # All annotation coordination, leases, validation
│   │   │   ├── api/                 # /api/v1/annotation/* (datasets, assignments, submissions, reviews)
│   │   │   ├── models/              # Dataset, DatasetDirectory, DatasetFile, Assignment, etc. (schema: annotation)
│   │   │   ├── schemas/             # Pydantic schemas for datasets, assignments, submissions
│   │   │   ├── services/            # AssignmentService, NasService, schema validator
│   │   │   └── nas/                 # Rclone configuration synchronizer
│   │   ├── handoff/                 # Minimal Sourcing-to-Annotation Hand-off
│   │   │   ├── api.py               # POST /api/v1/handoff/jobs/{job_id}/send-to-annotation
│   │   │   ├── service.py           # Hand-off business logic (dataset creation, catalog trigger, linking)
│   │   │   └── models.py            # annotation.dataset_sources link model
│   │   ├── compat/                  # Desktop App API Compatibility Layer (exact legacy paths)
│   │   │   └── router.py            # Preserves original /api/v1/assignments, /submissions, /heartbeat, etc.
│   │   ├── db/                      # Persistence configuration
│   │   │   ├── session.py           # Unified SQLAlchemy 2.0 engine & sessionmaker
│   │   │   └── base.py              # DeclarativeBase with schema support
│   │   └── workers/                 # Asynchronous background executors
│   │       ├── celery_app.py        # Celery application (IO Worker, GPU Worker, Beat)
│   │       └── sync_worker/         # Annotation Sync Worker (worker.py, staging.py, transfer.py)
│   ├── alembic/                     # Single Alembic migration environment (include_schemas=True)
│   │   ├── env.py
│   │   └── versions/
│   ├── tests/                       # Unified test suites (unit, integration, e2e)
│   ├── pyproject.toml               # Python 3.13 project specification (uv-managed)
│   ├── uv.lock                      # Frozen lockfile
│   ├── Dockerfile                   # Lightweight image for API, IO Worker, Beat, and Sync Worker
│   └── Dockerfile.gpu               # CUDA-accelerated image for GPU Worker (Torch, SAM3)
│
├── frontend/                        # Unified React 19 Single Page Application
│   ├── src/
│   │   ├── main.tsx
│   │   ├── router.tsx
│   │   ├── api/                     # Unified client (curation, annotation, auth, handoff, nas)
│   │   ├── components/
│   │   │   ├── layout/              # AppShell, Sidebar (grouped), Topbar, Breadcrumbs
│   │   │   ├── ui/                  # 17 Radix UI / Tailwind primitives
│   │   │   ├── curation/            # Sourcing job cards, source pickers, asset grids
│   │   │   └── annotation/          # Dataset directory trees, batch tables, review queues
│   │   └── pages/
│   │       ├── LoginPage.tsx
│   │       ├── DashboardPage.tsx    # Unified executive overview
│   │       ├── curation/            # JobsPage, JobDetailPage, JobCreatePage, JobAssetsPage, etc.
│   │       ├── annotation/          # DatasetsPage, DatasetDetailPage, AssignmentsPage, ReviewQueuePage, etc.
│   │       └── admin/               # UsersAdminPage, SystemHealthPage, AuditLogPage
│   ├── package.json
│   ├── vite.config.ts
│   └── tailwind.config.js
│
├── desktop-app/                     # Annotator desktop client (former local-app)
│   ├── desktop_app.py               # Tkinter GUI application
│   ├── annotator_agent/             # API client & local SQLite caching
│   └── config.env                   # Points to unified Nginx address
│
├── nginx/
│   └── nginx.conf                   # Reverse proxy routing /, /api/*, /ws/*, /flower/
├── docker-compose.yml               # Unified orchestrator (single Postgres, single Redis, all services)
├── scripts/
│   ├── backup.sh                    # Unified database backup script
│   ├── restore.sh                   # Unified database restore script
│   ├── migrate_legacy_data.sh       # Safe data migration from legacy databases
│   ├── start.sh                     # Platform startup helper
│   ├── stop.sh                      # Platform stop helper
│   └── health.sh                    # Service health check script
├── .env.example                     # Unified template with complete documentation
└── README.md                        # Production operations and architecture manual
```

---

## 3. Database Schema & Migration Strategy

### 3.1 PostgreSQL Configuration
- **Database Engine:** PostgreSQL 16 Alpine.
- **Unified Database Name:** `unified_platform`.
- **Schemas:**
  1. `curation`: Stores all data sourcing and curation entities.
  2. `annotation`: Stores all dataset cataloging, lease tracking, annotator submissions, and audit events.
  3. `public`: Reserved for shared extensions (`pgcrypto`, `uuid-ossp`, `pg_stat_statements`).

### 3.2 Cross-Schema Bridge Entity: `annotation.dataset_sources`
To establish traceability from an annotation dataset back to its origin sourcing job without modifying existing primary keys, a dedicated mapping table is created:

```sql
CREATE TABLE annotation.dataset_sources (
    id BIGSERIAL PRIMARY KEY,
    dataset_id BIGINT NOT NULL REFERENCES annotation.datasets(id) ON DELETE CASCADE,
    job_id UUID NOT NULL REFERENCES curation.jobs(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ DEFAULT now() NOT NULL,
    created_by BIGINT REFERENCES annotation.users(id),
    CONSTRAINT uq_dataset_sources_dataset_job UNIQUE (dataset_id, job_id)
);

CREATE INDEX idx_dataset_sources_job_id ON annotation.dataset_sources(job_id);
CREATE INDEX idx_dataset_sources_dataset_id ON annotation.dataset_sources(dataset_id);
```

### 3.3 Alembic Migration Linear History
A single Alembic configuration in `backend/alembic/` governs both schemas using `include_schemas=True`:
1. `0001_curation_baseline.py`: Creates all 10 curation schema tables (`curation.jobs`, `assets`, etc.).
2. `0002_annotation_baseline.py`: Creates all 12 annotation schema tables (`annotation.users`, `datasets`, etc.).
3. `0003_dataset_sources_bridge.py`: Creates `annotation.dataset_sources` and adds role enum values.

---

## 4. Unified Authentication & Role-Based Access Control (RBAC)

### 4.1 Authentication Mechanisms
- **Password Hashing:** Argon2id via `argon2-cffi` (`time_cost=2`, `memory_cost=65536`, `parallelism=2`).
- **Token Format:** Signed JWT (HS256) with 7-day expiration.
- **Web Browser Clients:** Token stored in secure HTTP-only cookie (`nas_session`), `SameSite=Lax`. Protected against CSRF via double-submit CSRF cookie (`csrf_token`).
- **Desktop App & API Clients:** `Authorization: Bearer <token>` header flow preserved with zero alterations.
- **WebSocket Streaming:** Authenticated during connection handshake using cookie or query parameter token.
- **Brute-Force Protection:** Redis-backed rate limiter on `POST /api/v1/auth/login` (5 attempts per minute per IP).

### 4.2 Role Hierarchy

| Role Name | Scope & Permissions | Route Access |
|---|---|---|
| **`SUPER_ADMIN`** | Complete system authority. User and device provisioning, role modifications, system settings, storage credentials, access to Flower dashboard, full audit logs. | `*` (All routes) |
| **`DATA_ENGINEER`** | Data sourcing lifecycle. Ingestion job creation, source parameters, AI filtering thresholds, dataset exports, triggering "Send to Annotation" hand-off. | `/api/v1/curation/*`, `/api/v1/handoff/*`, `/ws/*` |
| **`ANNOTATION_MANAGER`** | Annotation lifecycle. Dataset registration, catalog scans, batch assignments, manager review approvals for background/negative declarations, read-only view of curation jobs. | `/api/v1/annotation/*`, `/api/v1/curation/jobs` (read-only) |
| **`ANNOTATOR`** | Workstation annotation. Access to own assigned batches, image streaming, JSON submissions, background declarations, workstation heartbeat. | `/api/v1/assignments/*`, `/api/v1/submissions/*`, `/api/v1/heartbeat` |

---

## 5. API Route Namespaces & Compatibility Mapping

### 5.1 Route Namespaces
- `/api/v1/auth/*`: Authentication, login, logout, profile.
- `/api/v1/users/*`: User account and device administration.
- `/api/v1/curation/*`: Data sourcing jobs, candidate assets, connectors, stats, exports.
- `/api/v1/annotation/*`: Annotation datasets, assignments, submissions, review queue, sync jobs.
- `/api/v1/handoff/*`: Hand-off endpoints (job -> dataset registration).
- `/api/v1/storage/*`: NAS connection status, diagnostics, and configuration.
- `/api/v1/system/*`: Health and readiness probes (`/health`, `/ready`).
- `/ws/*`: WebSocket progress streaming.

### 5.2 Desktop App Compatibility Layer (`app/compat/`)
To ensure `local-app/desktop_app.py` operates without code changes, the following legacy paths are mapped directly to their handlers:
- `POST /api/v1/auth/login` -> calls `auth.login()`
- `GET /api/v1/assignments` -> calls `annotation.list_my_assignments()`
- `GET /api/v1/datasets` -> calls `annotation.list_datasets()`
- `GET /api/v1/nas/status` -> calls `storage.get_nas_status()`
- `GET /api/v1/assignments/{id}/manifest` -> calls `annotation.get_manifest()`
- `GET /api/v1/assignments/{id}/images/{file_id}` -> calls `annotation.download_image()`
- `GET /api/v1/assignments/{id}/bundle` -> calls `annotation.download_bundle()`
- `POST /api/v1/submissions` -> calls `annotation.submit_annotation()`
- `POST /api/v1/submissions/bulk` -> calls `annotation.submit_annotations_bulk()`
- `POST /api/v1/submissions/background` -> calls `annotation.declare_background()`
- `POST /api/v1/submissions/background/bulk` -> calls `annotation.declare_bulk_background()`
- `POST /api/v1/heartbeat` -> calls `auth.heartbeat()`
- `POST /api/v1/assignments/{id}/submit-completion` -> calls `annotation.submit_completion()`

---

## 6. Frontend Unified Page Architecture (React 19 SPA)

The frontend Single Page Application is expanded to cover all capabilities of both platforms with a unified visual hierarchy:

```
frontend/src/
├── components/layout/
│   ├── AppShell.tsx                 # Root layout with topbar and collapsible sidebar
│   ├── Sidebar.tsx                  # Grouped navigation (Dashboard, Curation, Annotation, Admin)
│   ├── Topbar.tsx                   # User avatar, role badge, global NAS status pill, theme toggle
│   └── RoleGuard.tsx                # Client-side route protection based on user role
├── pages/
│   ├── LoginPage.tsx                # Universal login form (sets cookie + CSRF)
│   ├── DashboardPage.tsx            # Executive overview (Active sourcing + Annotation metrics)
│   ├── curation/
│   │   ├── JobsPage.tsx             # List and filter sourcing jobs
│   │   ├── JobDetailPage.tsx        # Live progress bar (WebSocket) + "Send to Annotation" button
│   │   ├── JobCreatePage.tsx        # Multi-source job wizard with query expansion
│   │   ├── JobAssetsPage.tsx        # Image gallery with metadata inspection
│   │   ├── SourcesPage.tsx          # 12+ Connector catalog and configurations
│   │   └── CredentialsPage.tsx      # API key management for Kaggle, Roboflow, YouTube
│   ├── annotation/
│   │   ├── DatasetsPage.tsx         # Replaces datasets.html: directory tree, scan trigger, file counts
│   │   ├── DatasetDetailPage.tsx   # Replaces dataset_detail.html: recursive directory explorer & batch creation
│   │   ├── ProjectCreatePage.tsx    # Replaces project_create.html: register NAS folder as dataset
│   │   ├── AssignmentsPage.tsx      # Replaces assignments.html: batch table, progress, leases
│   │   ├── AssignmentDetailPage.tsx # Replaces assignment_detail.html: per-image claim inspection
│   │   ├── ReviewQueuePage.tsx      # Replaces review.html: manager approval for background declarations
│   │   └── SyncOperationsPage.tsx   # Replaces jobs.html: sync worker queue and retry controls
│   └── admin/
│       ├── UsersAdminPage.tsx       # Replaces users.html: user creation, roles, device revocation
│       ├── AuditLogPage.tsx         # Replaces audit.html: filterable relational audit events
│       └── NasSettingsPage.tsx      # Unified NAS connection testing and configuration
```

---

## 7. Deployment Topology (Docker Compose)

The entire platform is orchestrated by a single `docker-compose.yml`:

| Service | Image / Build Target | Role & Resources | Ports Exposed |
|---|---|---|---|
| **`nginx`** | `nginx:1.25-alpine` | Reverse proxy gateway, SSL termination, static SPA server | `0.0.0.0:80:80`, `0.0.0.0:8080:80` |
| **`api`** | `backend/Dockerfile` | FastAPI backend (Uvicorn, 4 workers) | Internal `8000` |
| **`worker-io`**| `backend/Dockerfile` | Celery IO Worker (8 concurrency; discovery, download, standardize, cleanup, export) | Internal |
| **`worker-gpu`**| `backend/Dockerfile.gpu` | Celery GPU Worker (1 concurrency; SmolVLM, YOLO-World, SAM3 on RTX A4000) | Internal (NVIDIA GPU reservation) |
| **`beat`** | `backend/Dockerfile` | Celery Beat periodic scheduler | Internal |
| **`sync-worker`**| `backend/Dockerfile` | Annotation Sync Worker (Rclone catalog scans & verified uploads) | Internal |
| **`flower`** | `backend/Dockerfile` | Celery task monitoring dashboard | Internal `5555` (proxied via `/flower/` for `SUPER_ADMIN`) |
| **`postgres`** | `postgres:16-alpine` | Single PostgreSQL engine (`unified_platform` DB) | `127.0.0.1:5436:5432` (admin localhost only) |
| **`redis`** | `redis:7-alpine` | Central broker, pub/sub, distributed locks, rate limiter | `127.0.0.1:6378:6379` (admin localhost only) |

**Volume Safety:** Named volumes for the unified platform use brand new identifiers (`unified_postgres_data`, `unified_redis_data`, `unified_model_cache`) to guarantee that legacy Docker volumes remain completely untouched.
