# 11: Phased Integration Roadmap & Implementation Plan

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Architect:** Senior Software Architect & Integration Architect  
**Objective:** Non-Destructive, Step-by-Step Transition Plan from Two Isolated Apps to a Single Unified Solution

---

## 1. Roadmap Principles & Safety Guards

To guarantee zero regression of existing functionality, the integration roadmap adheres to four foundational rules:
1. **Zero Downtime & Non-Destructive Progression:** Every phase is backward-compatible. Existing database tables, schemas, and API paths continue operating during intermediate phases.
2. **Phase Verification Gates:** No phase proceeds until automated test suites pass and manual verification criteria are met.
3. **Explicit Rollback Strategies:** Every phase includes an automated rollback plan to revert to the previous stable state if anomalies emerge.
4. **Preservation of Core Logic:** Custom algorithms (such as App A's lease state machine, XAnyLabeling validation, and App B's SmolVLM/SAM3 filtering) are preserved without logic alterations.

---

## 2. Phased Implementation Timeline

```mermaid
gantt
    title Unified Platform Phased Integration Roadmap
    dateFormat  YYYY-MM-DD
    section Phase 0: Preparation
    Repository hygiene & test baseline    :p0, 2026-11-21, 2d
    section Phase 1: Infrastructure
    Unified Docker Compose & networking   :p1, after p0, 3d
    section Phase 2: Database
    PostgreSQL schema partitioning        :p2, after p1, 4d
    section Phase 3: Security & Auth
    Unified JWT, Argon2id & RBAC          :p3, after p2, 4d
    section Phase 4: API Consolidation
    FastAPI gateway & shared services     :p4, after p3, 5d
    section Phase 5: Worker Unification
    Celery task migration for App A       :p5, after p4, 4d
    section Phase 6: Frontend Unification
    Port Jinja2 views to React 19 SPA     :p6, after p5, 7d
    section Phase 7: Closed Loop & AI
    Auto-cataloging & SAM3 pre-annotation :p7, after p6, 5d
    section Phase 8: Hardening & Cutover
    Soak testing & production switchover  :p8, after p7, 3d
```

---

## 3. Detailed Phase Breakdown

### Phase 0: Pre-Integration Preparation & Test Baselines
- **Objectives:** Clean repository hygiene, archive unreferenced files, establish baseline automated test suites for both applications.
- **Actions:**
  1. Safely archive dangling backup files (`transfer.py.bak_*`, `docker-compose.yml.bak.*`, loose `generate_*_pdf.py` scripts) into a dedicated `archive/` directory.
  2. Execute baseline test suites in both projects (`pytest` in `admin-web` and `tests/` in `data_sourcing_automation`) to establish passing metrics.
  3. Freeze dependency lockfiles (`uv.lock` and `requirements.txt`).
- **Verification Gate:** 100% of existing unit tests pass on both standalone applications.

---

### Phase 1: Shared Infrastructure & Network Normalization
- **Objectives:** Create a unified root `docker-compose.yml` that orchestrates both systems on a single internal Docker bridge network without host port conflicts.
- **Actions:**
  1. Author unified root `docker-compose.yml`.
  2. Map single PostgreSQL container to internal port `5432` / host port `5436`.
  3. Map single Redis container to internal port `6379` / host port `6378`.
  4. Ensure RTX A4000 GPU reservation is mounted to `worker-gpu`.
  5. Configure shared host volume mounts (`/nas` mapped to physical NAS, `/work` mapped to local NVMe SSD).
- **Verification Gate:** `docker compose up -d` boots all containers with green healthchecks; neither database nor redis logs show port bind errors.

---

### Phase 2: Database Consolidation & Schema Partitioning
- **Objectives:** Migrate both applications to run inside a single PostgreSQL 16 database (`unified_platform`), partitioned into schemas `curation` and `annotation`.
- **Actions:**
  1. Create database `unified_platform` with `CREATE SCHEMA curation;` and `CREATE SCHEMA annotation;`.
  2. Configure App B's SQLAlchemy models to use `__table_args__ = {"schema": "curation"}`.
  3. Configure App A's SQLAlchemy models to use `__table_args__ = {"schema": "annotation"}`.
  4. Update Alembic `env.py` in both projects to operate on their respective schemas (`include_schemas=True`).
  5. Run Alembic migrations to head in both schemas.
  6. Execute data import scripts from existing `annotation_db` and `data_automation` dumps.
- **Verification Gate:** App A reads/writes cleanly to `annotation.*`; App B reads/writes cleanly to `curation.*`.

---

### Phase 3: Unified Identity, Security & Role-Based Access Control
- **Objectives:** Extend Application A's Argon2id user accounts and JWT tokens across the entire platform, replacing App B's static API key.
- **Actions:**
  1. Move `controller/app/auth.py`, `controller/app/models.py:User`, and `Device` into a shared core security module (`app/core/security/`).
  2. Define four global roles: `SUPER_ADMIN`, `DATA_ENGINEER`, `ANNOTATION_MANAGER`, `ANNOTATOR`.
  3. Protect all App B curation endpoints (`/api/v1/jobs`, `/assets`, `/credentials`, `/nas`) with FastAPI security dependencies requiring `DATA_ENGINEER` or `SUPER_ADMIN`.
  4. Protect App A annotation endpoints (`/api/v1/datasets`, `/assignments`) with `ANNOTATION_MANAGER` or `ADMIN`.
  5. Retain workstation device token authentication for `scripts/manager.py`.
- **Verification Gate:** Calling `/api/v1/jobs` with an invalid token returns HTTP 401; an `ANNOTATOR` token calling `/api/v1/jobs` returns HTTP 403; valid tokens succeed.

---

### Phase 4: API Gateway & Backend Consolidation
- **Objectives:** Consolidate both FastAPI backends into a single modular application served by Uvicorn behind Nginx.
- **Actions:**
  1. Mount routers under clear, standardized namespaces:
     - `/api/v1/auth/*`
     - `/api/v1/users/*`
     - `/api/v1/curation/*`
     - `/api/v1/annotation/*`
     - `/api/v1/storage/*`
     - `/api/ws/*`
  2. Implement shared `MediaService` that serves cached images and generates thumbnails on demand.
  3. Configure unified Nginx reverse proxy routing `/` to the React SPA and `/api/*` to FastAPI.
- **Verification Gate:** Swagger UI at `/docs` renders all curation, annotation, storage, and authentication endpoints in a single unified schema.

---

### Phase 5: Worker Cluster Unification (Celery + Redis)
- **Objectives:** Migrate Application A's PostgreSQL queue tasks (`sync_jobs`) into the Celery task cluster, retiring `sync_worker/worker.py`.
- **Actions:**
  1. Create Celery tasks in `app/tasks/annotation_tasks.py`:
     - `@celery_app.task(queue="annotation_io") def run_catalog_scan(...)`
     - `@celery_app.task(queue="annotation_io") def prepare_assignment_workspace(...)`
     - `@celery_app.task(queue="annotation_io") def upload_and_verify_annotation(...)`
     - `@celery_app.task(queue="annotation_io") def sweep_expired_leases(...)`
  2. Replace `sync_jobs` INSERT calls in API routers with `run_catalog_scan.delay(...)`.
  3. Add lease sweep task to Celery Beat periodic schedule (every 60s).
- **Verification Gate:** Creating an assignment or submitting annotations enqueues and executes tasks via Celery; visible in Flower dashboard.

---

### Phase 6: Unified Frontend Single Page Application (React 19)
- **Objectives:** Port Application A's Jinja2 HTML views into React 19 components inside App B's existing frontend SPA.
- **Actions:**
  1. Author `DatasetsPage.tsx` with interactive directory tree, scan controls, and recursive file counts.
  2. Author `AssignmentsPage.tsx` with batch creation modal, lease progress bars, and annotator assignment filters.
  3. Author `ReviewQueuePage.tsx` with image preview grid for approving background/negative declarations.
  4. Author `UsersAdminPage.tsx` for managing user roles, creating accounts, and revoking devices.
  5. Update `AppShell.tsx` and `Sidebar.tsx` with consolidated navigation groups (Curation, Annotation, Infrastructure, Audit).
- **Verification Gate:** Users can execute the complete annotation management lifecycle directly within the React SPA without accessing Jinja2 templates.

---

### Phase 7: Closed-Loop Automation & Model-Assisted Pre-Annotation
- **Objectives:** Connect Curation completion directly to Annotation, and leverage SAM3/YOLO-World for pre-annotation.
- **Actions:**
  1. In `app/services/job_service.py`, trigger automated dataset registration when an ingestion job reaches `COMPLETED`.
  2. Implement `@celery_app.task(queue="curation_gpu") def generate_pre_annotations_task(...)`:
     - Runs YOLO-World and SAM3 over accepted images.
     - Formats output bounding boxes and polygon masks into XAnyLabeling JSON schema.
     - Writes pre-annotation JSON files into annotator workspace directories.
- **Verification Gate:** Human annotator opens XAnyLabeling on a newly assigned batch and verifies that pre-existing polygon masks are rendered and editable.

---

### Phase 8: Hardening, End-to-End Testing & Production Cutover
- **Objectives:** Execute long-duration soak testing, verify failure recoveries, and cut over production DNS/ports.
- **Actions:**
  1. Run 24-hour ingestion and annotation soak test under maximum GPU and I/O concurrency.
  2. Simulate network disconnects between host and remote NAS; verify `NasWriterLock` and Rclone backoff recovery.
  3. Validate database backup and restore scripts on the unified schema.
  4. Decommission legacy standalone containers and remove dead code.
- **Verification Gate:** Zero errors, zero dropped tasks, zero memory leaks over 24 hours of continuous multi-user operation.

---

## 4. File & Module Modification Matrix

| File / Component Path | Status | Planned Modifications & Responsibilities |
|---|---|---|
| `docker-compose.yml` (Root) | **NEW** | Root orchestrator starting unified `postgres`, `redis`, `api`, `worker-io`, `worker-gpu`, `beat`, `flower`, and `frontend`. |
| `.env.example` (Root) | **NEW** | Unified environment template with clean variable names and zero secret fallbacks. |
| `app/main.py` | **MODIFY** | Mount unified router collection; add global CORS security with explicit origins. |
| `app/core/security/` | **NEW / PORT** | Port Argon2id hashing, JWT generation, and RBAC from `admin-web/controller/app/auth.py`. |
| `app/db/models/` (Curation) | **MODIFY** | Add `__table_args__ = {"schema": "curation"}` across all App B models. |
| `app/db/models/` (Annotation) | **PORT / MODIFY** | Port 12 models from App A; add `__table_args__ = {"schema": "annotation"}`. |
| `app/api/v1/jobs.py`, `assets.py` | **MODIFY** | Wrap endpoints with unified RBAC dependencies (`require_role("DATA_ENGINEER")`). |
| `controller/app/routers/*` | **PORT** | Port dataset, assignment, submission, and review routers into `app/api/v1/annotation/`. |
| `app/tasks/annotation_tasks.py` | **NEW** | Celery tasks replacing App A's `sync_worker/worker.py` loops. |
| `app/services/job_service.py` | **MODIFY** | Add post-completion hook triggering automatic dataset catalog creation in `annotation`. |
| `frontend/src/router.tsx` | **MODIFY** | Add routes for Datasets, Assignments, Reviews, and Users. |
| `frontend/src/components/layout/Sidebar.tsx` | **MODIFY** | Add unified multi-section navigation structure. |
| `frontend/src/pages/DatasetsPage.tsx` | **NEW** | React implementation of App A's dataset directory browser. |
| `frontend/src/pages/AssignmentsPage.tsx` | **NEW** | React implementation of App A's assignment management. |
| `frontend/src/pages/ReviewQueuePage.tsx` | **NEW** | React implementation of App A's background review queue. |
| `frontend/src/pages/UsersAdminPage.tsx` | **NEW** | React implementation of App A's user administration. |
| `admin-web/scripts/manager.py` | **MODIFY** | Update API URL constants to point to unified `/api/v1/annotation/*` gateway. |
| `sync_worker/worker.py` | **DEPRECATE** | Replaced by Celery IO worker. |
| `controller/app/templates/*.html` | **DEPRECATE** | Replaced by React 19 SPA. |
