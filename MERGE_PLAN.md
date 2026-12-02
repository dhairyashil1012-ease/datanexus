# MERGE PLAN: Establishing the Unified DATANEXUS Platform

**Document Version:** 1.0  
**Project:** DATANEXUS Unified Platform  
**Target Architecture:** Monolithic Multi-Domain Monorepo  
**Execution Date:** November 2026  
**Status:** Executed & Production Ready

---

## 1. Architectural Strategy & Guiding Principles

The merger of the **Data Automation Platform** (sourcing, filtering, deduplication) and the **Annotation Platform** (dataset management, annotator leases, desktop client synchronization) into **DATANEXUS** followed three strict architectural directives:
1. **Consolidation, Not Replacement:** Existing business logic, tested algorithms (SAM 3.1 inference, perceptual hashing, Rclone sync queues), and data stores were unified without destructive rewrites.
2. **Single System of Record:** One shared PostgreSQL 16 database, one central user authentication system, and one canonical project entity governing the end-to-end data lifecycle.
3. **100% Backward Compatibility:** Complete preservation of the API contract for the Annotator Desktop Application (`local-app`), ensuring active annotators experience uninterrupted workflow.

```text
                                 DATANEXUS PLATFORM
                                         │
                             ┌───────────┴───────────┐
                             │     NGINX GATEWAY     │
                             │  (Ports 80/8080/8081) │
                             └───────────┬───────────┘
                                         │
                 ┌───────────────────────┼───────────────────────┐
                 │                       │                       │
           REST & WS API           WEB ADMIN SPA           DESKTOP AGENT
        (FastAPI Backend)         (React 19 Vite)          (Tkinter GUI)
                 │                       │                       │
                 └───────────────────────┼───────────────────────┘
                                         │
                      ┌──────────────────┴──────────────────┐
                      │      CORE APPLICATION SERVICES      │
                      ├──────────────────┬──────────────────┤
                      │  Sourcing/Crawl  │  Annotation Mgmt │
                      │  SAM 3.1 Filter  │  Lease / Claims  │
                      │  Deduplication   │  Review Queue    │
                      │  Project Domain  │  Auth & RBAC     │
                      └──────────────────┬──────────────────┘
                                         │
                      ┌──────────────────┴──────────────────┐
                      │          PERSISTENCE LAYER          │
                      ├─────────────────────────────────────┤
                      │  PostgreSQL 16 (curation+annotation)│
                      │  Redis 7 (Queues, Locks, Caching)   │
                      │  Shared Remote/Local NAS Storage    │
                      └─────────────────────────────────────┘
```

---

## 2. Monorepo Directory Organization

The unified platform is organized under a clean monorepo architecture:

```text
unified_platform/
├── backend/                        # Unified Python 3.13 Backend
│   ├── app/
│   │   ├── annotation/             # Annotation domain (models, routers, schemas)
│   │   ├── auth/                   # Centralized authentication & user management
│   │   ├── compat/                 # 13 backward-compatibility desktop endpoints
│   │   ├── core/                   # Security, Redis, logging, config, rate limiting
│   │   ├── curation/               # Data sourcing, scraping, filtering, deduplication
│   │   ├── db/                     # Unified session factory & DeclarativeBase
│   │   ├── handoff/                # Curation-to-Annotation dispatch service
│   │   ├── project/                # Top-level DataNexus Project domain
│   │   ├── workers/                # Celery worker queues & Rclone Sync Worker
│   │   └── main.py                 # Single FastAPI entrypoint
│   ├── alembic/                    # Unified linear schema migrations
│   ├── tests/                      # Comprehensive integration test suite (27 suites)
│   ├── Dockerfile                  # Python 3.13 Debian image with OpenCV/Rclone/Deno
│   └── pyproject.toml              # Unified package dependencies (uv-managed)
├── frontend/                       # Unified React 19 Single Page Application
│   ├── src/
│   │   ├── api/                    # Typed API client services
│   │   ├── components/             # Radix UI + Tailwind design system
│   │   ├── pages/                  # Projects, Jobs, Datasets, Annotation, NAS, Users
│   │   └── router.tsx              # Role-aware SPA routing
│   └── vite.config.ts              # Production build configuration
├── local-app/                      # Annotator Desktop Client
│   ├── annotator_agent/            # API client, token handling, local SQLite cache
│   └── desktop_app.py              # Tkinter GUI application
├── nginx/                          # Unified Gateway
│   ├── nginx.conf                  # Port 80, 8080, and 8081 routing rules
│   └── Dockerfile                  # Production Nginx 1.27 image
├── scripts/                        # Operational Runbook Scripts
│   ├── start.sh / stop.sh          # Single-command lifecycle scripts
│   ├── health.sh                   # Comprehensive endpoint health probe
│   ├── migrate_legacy_data.sh      # Legacy database migration runner
│   └── verify_migrations.py        # Database integrity verification
└── docker-compose.yml              # Unified 9-container production deployment
```

---

## 3. The Unified DataNexus Project Model

### 3.1 Canonical Entity Design
In DataNexus, an administrator creates a project **once**. That project serves as the root parent for all downstream operations:

```text
DATANEXUS PROJECT (curation.projects)
    ├── Metadata: code, name, description, task_type, label_taxonomy
    ├── Sourcing Jobs (curation.jobs -> project_id)
    │     ├── Public Scrapes (COCO, Kaggle, Roboflow)
    │     ├── Video / Crawl Sessions
    │     └── Discovered & Accepted Raw Assets
    ├── Unified Image Library (Aggregated across linked jobs)
    ├── Annotation Datasets (annotation.datasets -> project_id)
    │     ├── Cataloged Image Files (annotation.dataset_items)
    │     └── Annotation Batches & Leases
    ├── Annotator Assignments (annotation.assignments)
    │     └── Worker Claims, Progress & Submissions
    └── Review Queue & Final Verified Exports
```

### 3.2 Preserving the Manual Selection Requirement
DataNexus strictly avoids automatic, blind handoffs from scraping to annotation.
1. Raw images are collected, filtered by SAM 3.1, and deduplicated.
2. Filtered assets reside in the project's **Image Library**.
3. The administrator reviews the collected library within the Project interface.
4. The administrator explicitly selects datasets/batches and clicks **"Dispatch to Annotation"**.
5. Only then is an annotation dataset generated and partitioned into user assignments.
6. The project identity is maintained throughout; no secondary project is ever created.

---

## 4. Consolidated Authentication & Role-Based Access Control

### 4.1 Security Architecture
- **Password Hashing:** Argon2id (`argon2-cffi`) standardized across all accounts.
- **Token Format:** Cryptographic JWT access tokens containing user ID, username, and assigned roles.
- **Transport Security:** HTTP-only cookies for web portal sessions; Bearer token headers for desktop application API calls.
- **CSRF Protection:** Double-submit cookie pattern protecting all mutating web requests.
- **Rate Limiting:** Redis-backed sliding window rate limiter (max 5 failed attempts per 5 minutes per IP/username).

### 4.2 Role Hierarchy

| Role | Scope & Permissions |
|---|---|
| **SUPER_ADMIN** | Full system control: system configuration, DB operations, secret keys, global audit logs. |
| **ADMIN** | Project creation, sourcing job execution, dataset management, annotator assignment, user enrollment. |
| **ANNOTATION_MANAGER** | Dataset review, batch creation, annotator assignment, review queue approval/rejection. |
| **DATA_ENGINEER** | Data collection job creation, connector credentials, scraping pipelines, export triggering. |
| **ANNOTATOR** | Desktop app login, batch download, X-AnyLabeling annotation, submission sync. |
| **REVIEWER** | Web review queue inspection, image-by-image verification, QA sign-off. |

---

## 5. Unified NAS Storage & Synchronization Architecture

1. **Centralized Configuration:** Configured once via environment variables (`DEFAULT_REMOTE_NAME=nas_default`, `DATASET_ROOT=/data/datasets`, `RCLONE_CONFIG_PATH=/app/secrets/rclone.conf`).
2. **Concurrency Control:** `NasWriterLock` implemented via Redis distributed locking with automatic heartbeats, preventing race conditions during concurrent worker uploads.
3. **Multi-Protocol Rclone Integration:** Supports SFTP, SMB, NFS, WebDAV, and direct POSIX directory mounts.
4. **Resilience & Staging:** Incoming assets and submitted annotations land in local NVMe staging (`/data/staging`) before verified asynchronous transfer to NAS storage.

---

## 6. Single Web Administrator Portal

The web frontend was rebuilt into a unified **React 19 Single Page Application**:
- Replaced 12 legacy Jinja2 server-rendered views with modular, responsive React 19 components.
- Single unified navigation sidebar providing access to:
  - **Dashboard:** Unified statistics (jobs, datasets, annotators, NAS status).
  - **DataNexus Projects:** Lifecycle management, taxonomy configuration, cross-pipeline visibility.
  - **Data Collection:** Job creation, source connectors, live scraping logs.
  - **Datasets:** Catalog browser, image indexing, version management.
  - **Annotation & Assignments:** Batch allocation, annotator assignment, status monitoring.
  - **Review Queue:** Admin verification interface for submitted work.
  - **Users & Devices:** Account creation, role assignment, device heartbeat telemetry.
  - **NAS Storage Browser:** Remote directory inspection and storage health checks.
  - **Operations & Logs:** Background task execution logs and Celery Flower monitoring.

---

## 7. Annotator Desktop Application Integration

The Python Tkinter annotator application (`local-app/desktop_app.py`) was fully preserved:
- Continues to run on annotator workstations without code modifications.
- Connects seamlessly to the unified Nginx gateway on port `8080`.
- The backend's `app/compat/router.py` provides exact byte-for-byte routing for the 13 required desktop endpoints.
- Annotators log in, download assigned batches, launch X-AnyLabeling locally, save annotations, and sync results back to the central server.

---

## 8. Gateway & Network Routing Plan

Nginx operates as the sole public gateway:
- **Port 80:** Public Web UI (React SPA) and general `/api/` routing.
- **Port 8080:** Dedicated Annotator Desktop compatibility and legacy administrative route handling.
- **Port 8081:** Direct management UI portal.
- **Reverse Proxying:**
  - `/api/*` -> FastAPI backend (`unified_api:8000`)
  - `/ws/*` -> WebSocket progress streaming (`unified_api:8000`)
  - `/flower/*` -> Celery Flower monitoring (`unified_flower:5555`)
  - `/*` -> Static React production bundle (`/usr/share/nginx/html`)

---

*Merge Plan fully executed and operational in the DATANEXUS platform.*
