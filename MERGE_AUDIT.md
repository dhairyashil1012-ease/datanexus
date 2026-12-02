# MERGE AUDIT: Data Automation Platform & Annotation Platform

**Document Version:** 1.0  
**Project:** DATANEXUS Unified Platform  
**Target Architecture:** Consolidated Vision AI Data Sourcing & Annotation Platform  
**Audit Date:** November 2026  
**Status:** Completed & Validated

---

## 1. Executive Overview

This audit document provides a comprehensive technical analysis of the two independently developed source codebases:
1. **Data Automation Platform (Data Sourcing & Curation V3)** — Located at `data_sourcing_automation/` (and standalone at `../data_automation_v3`).
2. **Annotation Automation Platform (NAS Annotation Automation)** — Located at `admin-web/` and `local-app/` (from `../annotation_automation_extracted/`).

The primary objective is the complete consolidation of these two systems into a single, cohesive, production-grade platform called **DATANEXUS**. This audit catalogs the architectures, dependencies, database schemas, API conventions, file structures, and potential collisions to ensure zero loss of functionality during and after the merge.

---

## 2. Source Codebase A: Data Automation Platform

### 2.1 System Purpose
Automated, high-throughput image discovery, acquisition, standardized preprocessing, AI relevance filtering, perceptual deduplication, and NAS delivery across 10+ heterogeneous public and private sources.

### 2.2 Application Structure & Technologies
- **Backend Framework:** FastAPI 0.115+ (Python 3.13)
- **Frontend Framework:** React 19 (TypeScript, Vite 8, Tailwind CSS, Radix UI, TanStack React Query, Lucide Icons)
- **Database & ORM:** PostgreSQL 16 using SQLAlchemy 2.0 (Async/Sync) with Psycopg 3. UUIDv4 primary keys across all domain entities.
- **Task Queue & Message Broker:** Celery 5.4+ with Redis 7. Distributed across specialized queues (`discovery`, `download`, `standardize`, `filtering`, `cleanup`, `orchestration`, `export`).
- **AI/ML Runtime:** PyTorch 2.6+ (CUDA 12.4), Meta Segment Anything Model (SAM 3.1 / SAM 2.1), Ultralytics YOLO-World, CLIP.
- **Storage & NAS:** Local staging cache (`work_data/`), direct filesystem mounts to NAS (`nas_data/`), and SMB/NFS integration.
- **Authentication:** Legacy API Key / Session token authorization with role headers.
- **Real-Time Communication:** WebSockets (`/ws/jobs/{job_id}/progress`) for streaming job lifecycle events and real-time logs.

### 2.3 Directory Structure
```text
data_sourcing_automation/
├── app/
│   ├── api/
│   │   ├── routers/        # jobs, credentials, crawl_sessions, metrics, health
│   │   └── ws/             # job_progress_ws.py
│   ├── connectors/         # coco, kaggle, roboflow, youtube, direct_url, etc.
│   ├── core/               # config, logging, redis, security, exceptions
│   ├── db/
│   │   ├── models/         # job, asset, job_source_task, api_credential, etc.
│   │   └── session.py      # SQLAlchemy session management
│   ├── domain/             # state_machine, deduplication, filtering, scoring
│   ├── tasks/              # Celery task definitions (download, filter, export)
│   └── main.py             # FastAPI entrypoint
├── frontend/               # React 19 SPA
├── sam3/                   # Segment Anything Model 3.1 weights & inference engine
├── tests/                  # 1,044 unit and integration tests
├── Dockerfile              # Python 3.13 Debian base
└── docker-compose.yml      # Multi-service stack (API, workers, DB, Redis, Flower)
```

### 2.4 Functional Inventory
- **Dashboard:** Live job statistics, ingestion velocity charts, source distribution, and storage utilization.
- **Job Creation:** Multi-source configuration (COCO, Kaggle, Roboflow, YouTube, Bing, Google, Unsplash, Direct URLs).
- **Quality & Relevance Filtering:** SAM 3.1 mask prediction and CLIP-based prompt alignment (97.7% precision thresholding).
- **Deduplication:** Perceptual hashing (pHash) and feature vector cosine similarity distance.
- **NAS Delivery:** Batch export packing, metadata manifest generation, and structured filesystem directory delivery.

---

## 3. Source Codebase B: Annotation Platform

### 3.1 System Purpose
Centralized coordination of human image annotation workflows, atomic single-owner image leases, remote NAS synchronization via Rclone, desktop client dispatch, and administrator verification review.

### 3.2 Application Structure & Technologies
- **Backend Framework:** FastAPI 0.111+ (Python 3.12)
- **Administrator Interface:** Server-Side Rendered (SSR) HTML using Jinja2 templates, Bootstrap 5, and vanilla JavaScript.
- **Desktop Application:** Cross-platform Python desktop GUI using Tkinter (`desktop_app.py`), integrating X-AnyLabeling, backed by a local SQLite cache.
- **Database & ORM:** PostgreSQL 16 using SQLAlchemy 2.0 with Psycopg 2/3. BigInteger auto-incrementing integer primary keys.
- **NAS Synchronization:** Queue-driven sync worker communicating via Rclone (SFTP, SMB, WebDAV, local). Distributed lock via `NasWriterLock`.
- **Authentication & RBAC:** Argon2id password hashing, JWT Bearer tokens, CSRF protection. User roles: `SUPER_ADMIN`, `ADMIN`, `ANNOTATION_MANAGER`, `ANNOTATOR`, `REVIEWER`.
- **Database Migrations:** Alembic with 2 version revisions (`0001_initial_schema`, `0002_approvals_notifications`).

### 3.3 Directory Structure
```text
nas_annotation_automation/
├── admin-web/
│   ├── alembic/            # Database schema revisions
│   ├── controller/
│   │   ├── app/
│   │   │   ├── routers/    # users, auth, assignments, datasets, images, nas
│   │   │   ├── templates/  # 12 Jinja2 SSR web dashboard templates
│   │   │   └── main.py     # FastAPI server entrypoint
│   │   └── static/         # CSS, JS, Bootstrap assets
│   ├── sync_worker/        # Rclone NAS queue consumer
│   └── docker-compose.yml
└── local-app/
    ├── annotator_agent/    # Client API client, token handler, local SQLite cache
    ├── desktop_app.py      # Tkinter GUI application
    └── requirements_agent.txt
```

### 3.4 Functional Inventory
- **Administrator Dashboard:** Active annotator counts, dataset sizes, pending review counts, and storage status.
- **Dataset Catalog Management:** Scanning remote NAS directories, cataloging image paths, recording SHA-256 hashes, and version tracking.
- **Batching & Assignments:** Chunking datasets into discrete batches and assigning them to specific annotators with lease TTLs.
- **Annotator Desktop Client:** Desktop check-out, local workspace syncing, launching X-AnyLabeling, JSON schema validation, and upload queue.
- **Review Queue:** Visual review of submitted annotations, approval/rejection marking, and audit logging.

---

## 4. Conflict Analysis & Overlapping Capabilities

### 4.1 Technology & Environment Conflicts

| Dimension | Data Automation Platform | Annotation Platform | Resolution in DataNexus |
|---|---|---|---|
| **Python Version** | Python 3.13.1 | Python 3.12.3 | **Python 3.13 Standardized** across unified backend and workers. |
| **Primary Key Convention** | UUIDv4 (`uuid.uuid4`) | BigInteger (`BigInteger`, autoincrement) | **Partitioned Schemas:** `curation` retains UUID PKs; `annotation` retains BigInt PKs; cross-schema links managed explicitly. |
| **Web Frontend** | React 19 SPA (Vite + Tailwind) | Jinja2 Server-Side Templates | **Consolidated React 19 SPA:** All 12 Jinja2 views ported to high-performance React 19 components. |
| **Background Workers** | Celery 5.4 + Redis 7 | Custom Python Rclone Sync Loop | **Hybrid Worker Architecture:** Celery handles CPU/GPU sourcing pipelines; dedicated Sync Worker handles Rclone NAS transfers. |
| **Authentication** | API Key / Custom Tokens | Argon2id + JWT + CSRF | **Consolidated Security:** Argon2id + JWT + Role-Based Access Control unified across the entire platform. |

### 4.2 API Route Namespace Collisions

During audit, multiple overlapping endpoints were identified:
- **`/api/v1/jobs`**: Existed in both systems. In Data Automation, it represented sourcing crawl jobs; in Annotation, it represented NAS sync jobs.
  - *Resolution:* Sourcing jobs mapped to `/api/v1/curation/jobs`; sync jobs mapped to `/api/v1/annotation/sync-jobs`.
- **`/api/v1/nas`**: Both systems implemented separate NAS status and browsing endpoints.
  - *Resolution:* Consolidated into unified NAS services under `/api/v1/annotation/nas` and `/api/v1/curation/nas`.
- **`/api/v1/health`**: Both had independent health check formats.
  - *Resolution:* Root health checks unified at `/health` and `/ready`.

### 4.3 Desktop App API Compatibility Contract
The annotator desktop app (`local-app`) depends on 13 exact endpoints:
1. `POST /api/auth/token` (Form login)
2. `GET /api/v1/auth/me` (Profile retrieval)
3. `GET /api/v1/nas/status` (NAS connectivity status)
4. `POST /api/v1/users/heartbeat` (Device telemetry & lease extension)
5. `GET /api/v1/assignments/my` (Annotator task query)
6. `GET /api/v1/assignments/{id}/manifest` (Batch image list)
7. `POST /api/v1/submissions/assignments/{id}/items/{file_id}` (Single label upload)
8. `POST /api/v1/submissions/assignments/{id}/bulk` (Bulk label upload)
9. `POST /api/v1/submissions/assignments/{id}/background` (Single background mark)
10. `POST /api/v1/submissions/assignments/{id}/background-bulk` (Bulk background mark)
11. `POST /api/v1/submissions/assignments/{id}/complete` (Batch completion)
12. `GET /api/v1/datasets/` (Dataset catalog list)
13. `GET /api/v1/datasets/{id}/manifest` (Dataset manifest download)

*Constraint:* None of these routes could be modified or broken without breaking deployed annotator desktop installations.

---

## 5. Target DataNexus Architecture Recommendation

1. **Monorepo Structure:**
   - `backend/`: Unified FastAPI backend with modular domains (`curation`, `annotation`, `project`, `auth`, `handoff`, `compat`, `workers`).
   - `frontend/`: Single React 19 SPA serving all management and administrative interfaces.
   - `local-app/`: Standalone desktop client communicating via Nginx gateway.
   - `nginx/`: Reverse proxy routing ports 80, 8080, and 8081.
   - `scripts/`: Production operations, deployment, and healthcheck utilities.
2. **Database Architecture:**
   - Single PostgreSQL 16 database (`unified_platform`) with schema separation: `curation` schema and `annotation` schema.
   - Unified project table (`curation.projects`) acting as the top-level parent entity.
3. **Gateway Strategy:**
   - Single Nginx entrypoint exposing ports 80 (Web UI), 8080 (Desktop App & Legacy Compat), and 8081 (Direct UI).

---

## 6. Migration Risks & Mitigations

1. **Risk:** Disruption to live desktop annotators during backend restructuring.  
   *Mitigation:* Authored `app/compat/router.py` providing exact byte-for-byte endpoint aliasing for all 13 legacy routes on port 8080.
2. **Risk:** Data corruption due to concurrent NAS access.  
   *Mitigation:* Preserved Redis-backed `NasWriterLock` ensuring single-writer exclusivity across workers.
3. **Risk:** Database primary key collision between UUID and BigInteger.  
   *Mitigation:* Isolated schemas (`curation` and `annotation`) with explicit bridging tables (`dataset_sources`).

---

*Audit completed and certified for DATANEXUS implementation.*
