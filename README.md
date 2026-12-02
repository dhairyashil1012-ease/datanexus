# Unified Vision AI Data & Annotation Platform (Phase 1)

A production-ready platform combining automated high-throughput data sourcing, multimodal AI curation (CLIP/SAM 3.1), distributed task orchestration, and fine-grained visual dataset annotation with 100% backward compatibility for annotator desktop clients (`local-app` / X-AnyLabeling).

---

## Architecture Overview

```
                                  [ Annotator Desktop App ]
                                  (local-app / X-AnyLabeling)
                                              │
                      Port 80 (Web SPA)       │ Port 8080 (Desktop Compat)
                              │               │
                              ▼               ▼
                    ┌───────────────────────────────────┐
                    │       Nginx Gateway Proxy         │
                    │   (unified_platform-nginx:80/8080)│
                    └─────────────────┬─────────────────┘
                                      │ /api, /ws, /
        ┌─────────────────────────────┴─────────────────────────────┐
        ▼                                                           ▼
┌───────────────────────────────┐                       ┌───────────────────────┐
│     React 19 Frontend SPA     │                       │    FastAPI Backend    │
│  (Tailwind + Vite + Lucide)   │                       │ (102 OpenAPI routes)  │
└───────────────────────────────┘                       └───────────┬───────────┘
                                                                    │
                 ┌──────────────────────────────────────────────────┴───────────────────────┐
                 │                                                                          │
                 ▼                                                                          ▼
┌─────────────────────────────────┐                                        ┌─────────────────────────────────┐
│    PostgreSQL 16 Database       │                                        │         Redis 7 Cache           │
│    (Database: unified_platform) │                                        │         (Port 6378)             │
├────────────────┬────────────────┤                                        ├─────────────────────────────────┤
│ Schema:        │ Schema:        │                                        │ • Rate Limiting (Sliding Win)   │
│ curation       │ annotation     │                                        │ • NasWriterLock (Concurrency=1) │
│ (10 tables,    │ (13 tables,    │                                        │ • Celery Message Broker         │
│  UUID PKs)     │  BigInt PKs)   │                                        └────────────────┬────────────────┘
├────────────────┴────────────────┤                                                         │
│ Cross-Schema Link:              │                                                         ▼
│ annotation.dataset_sources      │                                        ┌─────────────────────────────────┐
└─────────────────────────────────┘                                        │    Background Task Workers      │
                                                                           ├─────────────────────────────────┤
                                                                           │ • Celery worker-io (7 queues)   │
                                                                           │ • Celery worker-gpu (filtering) │
                                                                           │ • Celery beat (cron scheduling) │
                                                                           │ • Celery flower (dashboard)     │
                                                                           │ • PostgreSQL sync-worker        │
                                                                           │   (SKIP LOCKED catalog scans)   │
                                                                           └─────────────────────────────────┘
```

---

## Key Features

1. **Dual-Schema Database Architecture**:
   - `curation` schema: Stores data collection jobs, candidate assets, metadata, filters, and licensing with UUID primary keys.
   - `annotation` schema: Stores datasets, directories, files, assignments, submissions, audit events, users, and devices with BigInteger primary keys.
   - `annotation.dataset_sources`: Cross-schema relational bridge maintaining bidirectional traceability between sourcing pipelines and annotation datasets.
2. **Unified Authentication & RBAC**:
   - Argon2id password hashing and HS256 JWT sessions.
   - HTTP-only cookie (`nas_session`) with CSRF double-submit token (`nas_csrf` / `X-CSRF-Token`).
   - Redis-backed sliding-window rate limiting on login (5 attempts / 5 minutes).
   - 4 discrete roles: `SUPER_ADMIN`, `DATA_ENGINEER`, `ANNOTATION_MANAGER`, `ANNOTATOR`.
3. **100% Desktop App API Compatibility**:
   - Unmodified `local-app` connects directly to `http://localhost:8080`.
   - All 13 client endpoints mapped seamlessly without code changes in the annotator client.
4. **Minimal Sourcing-to-Annotation Hand-off**:
   - One-click "Send to Annotation" button on completed data curation jobs.
   - Idempotently creates annotation dataset, links cross-schema records, and enqueues an automated catalog scan.
5. **Modern React 19 Frontend**:
   - Replaced all 12 legacy Jinja2 server-rendered views with responsive Tailwind + Lucide + Vite components.
   - Live WebSocket progress updates for sourcing jobs and sync queue.
6. **Containerized Operations**:
   - Complete Docker Compose stack with 9 orchestrated services.
   - Dedicated volumes for database and cache persistence (`unified_db_postgres_data`, `unified_db_redis_data`).

---

## Directory Layout

```
unified_platform/
├── backend/
│   ├── app/
│   │   ├── annotation/        # Annotation models, schemas, and routers
│   │   ├── curation/          # Data sourcing & curation models, schemas, and routers
│   │   ├── auth/              # Unified authentication and user management
│   │   ├── compat/            # Desktop app compatibility router
│   │   ├── core/              # Config, security, rate limiting, logging, permissions
│   │   ├── db/                # Unified SQLAlchemy engine and session factory
│   │   ├── handoff/           # Sourcing-to-annotation handoff service & router
│   │   ├── workers/           # Celery application and PostgreSQL sync worker
│   │   ├── cli.py             # Management CLI (create-admin, create-user)
│   │   └── main.py            # Single FastAPI entry point (102 routes)
│   ├── alembic/               # Unified migrations across dual schemas
│   ├── tests/                 # Full automated test suite (23 integration tests)
│   ├── Dockerfile             # Multi-stage CPU container
│   ├── Dockerfile.gpu         # CUDA-enabled worker container
│   └── pyproject.toml         # Python 3.13 unified package manifest
├── frontend/
│   ├── src/
│   │   ├── api/               # API client with token and CSRF handling
│   │   ├── components/        # UI components, Sidebar, Topbar, Layout
│   │   ├── lib/               # Auth provider and state context
│   │   ├── pages/             # All 12 ported annotation views + curation views
│   │   └── App.tsx            # React router definitions
│   ├── package.json           # React 19 + TypeScript + Vite + Tailwind
│   └── vite.config.ts
├── nginx/
│   ├── nginx.conf             # Dual-port gateway (80 & 8080) reverse proxy
│   └── Dockerfile             # Multi-stage Nginx build serving React SPA
├── local-app/                 # Annotator desktop client (Tkinter + X-AnyLabeling)
├── scripts/
│   ├── start.sh               # Boot entire Docker Compose stack
│   ├── stop.sh                # Graceful stack shutdown
│   ├── health.sh              # System health and container verification
│   ├── verify_migrations.py   # Database schema & constraint verification
│   └── migrate_legacy_data.sh # Migration helper
├── docker-compose.yml         # 9-service unified orchestration stack
├── .env.example               # Environment variables template
└── README.md
```

---

## Quickstart

### Prerequisites
- Docker Engine 24+ & Docker Compose v2+
- Node.js 20+ & npm 10+ (for local frontend development)
- Python 3.13 & uv (for local backend development)

### 1. Launch the Stack
Start the unified platform with a single command:
```bash
./scripts/start.sh
```
This builds the frontend production bundle, launches all 9 containers, applies database migrations, seeds default users, and verifies gateway health.

### 2. Verify Platform Health
```bash
./scripts/health.sh
```

### 3. Accessing the Platform

| Service | URL | Credentials |
|---|---|---|
| **Web UI (React SPA)** | `http://localhost/` | `admin` / `AdminSecret123!` |
| **Annotator Desktop Port** | `http://localhost:8080/` | Configured in desktop app |
| **API Documentation (Swagger)** | `http://localhost/docs` | Login via Authorize dialog |
| **Celery Flower Dashboard** | `http://localhost:5555/` | Open access (internal dev) |

---

## Desktop App Connection Guide

The annotator desktop app (`local-app`) connects directly without any client code modifications:

1. In `local-app/desktop_app.py` or `local-app/annotator_agent/config.py`:
   ```python
   SERVER_URL = "http://localhost:8080"
   ```
2. Log in using the annotator account:
   - **Username:** `annotator`
   - **Password:** `AnnotatorSecret123!`
3. The desktop app will automatically:
   - Authenticate via `POST /api/v1/auth/login`
   - Poll assignments via `GET /api/v1/assignments/my`
   - Fetch assignment manifests via `GET /api/v1/assignments/{id}/manifest`
   - Launch X-AnyLabeling with downloaded assets
   - Submit annotations via `POST /api/v1/assignments/{id}/annotations`
   - Send regular heartbeats via `POST /api/v1/users/heartbeat`

---

## Sourcing-to-Annotation Hand-off

To transfer a completed data collection job into an annotation dataset:
1. Navigate to the Curation Jobs page in the Web UI: `http://localhost/curation/jobs`.
2. Open a completed sourcing job.
3. Click the **"Send to Annotation"** button.
4. The backend will:
   - Atomically create an entry in `annotation.datasets`.
   - Record cross-schema lineage in `annotation.dataset_sources`.
   - Enqueue a `CATALOG_SCAN` `SyncJob` in `annotation.sync_jobs`.
   - Return status `linked` with the new dataset ID.
5. The dataset is immediately accessible under the Annotation menu for directory exploration and annotator task assignment.

---

## Testing

Run the full automated test suite using `pytest`:
```bash
cd backend
uv run pytest tests/ -v
```

Tests verify:
- Argon2id password security, JWT lifecycle, rate-limiting, and RBAC isolation.
- Desktop app compatibility layer against the real client SDK.
- Background worker task routing, `NasWriterLock` distributed concurrency, and sync worker atomicity.
- Sourcing-to-annotation handoff idempotency and schema links.
- Live end-to-end integration against the running Docker stack on ports 80 and 8080.
