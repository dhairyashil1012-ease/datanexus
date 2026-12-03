# 2. End-to-End Execution Flows & Feature Breakdown

This document traces the **actual execution paths** implemented in `unified_platform/backend/app/` and `frontend/src/`.

---

## 2.1 Workflow 1: User Authentication & Session/CSRF Security

### Sequence Diagram
```mermaid
sequenceDiagram
    actor User
    participant FE as React SPA (apiFetch)
    participant API as FastAPI (auth/router.py)
    participant Redis as Redis (rate_limit.py)
    participant DB as PostgreSQL (annotation.users)

    User->>FE: Submit username & password
    FE->>API: POST /api/v1/auth/login
    API->>Redis: check_login_rate_limit(client_ip)
    alt >= 5 failed attempts in 300s
        Redis-->>API: count >= 5
        API-->>FE: 429 Too Many Requests
    else Under limit
        API->>DB: SELECT * FROM annotation.users WHERE username = ?
        API->>API: verify_password() [Argon2id]
        alt Invalid password or missing user
            API->>Redis: record_failed_login(client_ip)
            API->>DB: INSERT INTO annotation.audit_events (LOGIN_FAILED)
            API-->>FE: 401 Unauthorized
        else Valid & active
            API->>Redis: clear_login_rate_limit(client_ip)
            API->>API: create_access_token() [HS256 JWT] + generate_csrf_token()
            API->>DB: INSERT INTO annotation.audit_events (LOGIN_SUCCESS)
            API-->>FE: 200 OK + Set-Cookie(nas_session=httponly, nas_csrf=readable) + JSON(access_token)
        end
    end
```

### Step-by-Step Trace
1. **Trigger:** User submits credentials in `LoginPage.tsx` (or `AnnotationServerClient.login()` in `local-app/annotator_agent/api_client.py`).
2. **Entry Point:** `login()` in `backend/app/auth/router.py` (`POST /api/v1/auth/login`).
3. **Input:** `LoginRequest(username, password)`.
4. **Processing:**
   - `check_login_rate_limit(client_ip)` checks Redis key `rate_limit:login:<ip>` (`backend/app/core/rate_limit.py`).
   - Queries `annotation.users` and verifies Argon2id hash via `verify_password()` (`backend/app/core/security.py`).
   - On failure: increments Redis counter (`expire=300s`), writes `AuditEvent(action="LOGIN_FAILED")`, returns HTTP 401.
   - On success: clears rate limit, signs HS256 JWT (`create_access_token`), generates 32-byte URL-safe CSRF token (`generate_csrf_token`).
5. **Storage:** Writes `AuditEvent` to `annotation.audit_events`.
6. **Response:** Sets `nas_session` (`HttpOnly`, `SameSite=Lax`) and `nas_csrf` (`HttpOnly=False`) cookies, plus returns `TokenResponse` JSON. Subsequent cookie-authenticated `POST/PATCH/DELETE` requests must echo `nas_csrf` in the `X-CSRF-Token` header (`get_current_user_optional()` in `backend/app/core/permissions.py`).

---

## 2.2 Workflow 2: Project Creation & Curation Sourcing Job Lifecycle

### Sequence Diagram
```mermaid
sequenceDiagram
    actor Engineer as Data Engineer
    participant API as FastAPI (project/router.py & curation/api/v1/jobs.py)
    participant JS as JobService & JobStateMachine
    participant DB as PostgreSQL (curation schema)
    participant Redis as Redis (Broker + Pub/Sub)
    participant WIO as Celery worker-io
    participant WGPU as Celery worker-gpu

    Engineer->>API: POST /api/v1/projects (name, task_type, target_labels, ai_config)
    API->>DB: INSERT INTO curation.projects
    Engineer->>API: POST /api/v1/projects/{id}/jobs (query, sources, target_count)
    API->>JS: JobService.create()
    JS->>DB: INSERT INTO curation.jobs (status=DRAFT) + curation.job_source_tasks
    Engineer->>API: POST /api/v1/projects/{id}/jobs/{job_id}/start
    API->>JS: JobService.start(job_id)
    JS->>JS: JobStateMachine.transition(DRAFT -> DISCOVERING)
    JS->>Redis: Enqueue discovery_tasks per source (chord -> on_source_finished)
    WIO->>Redis: Consume discovery queue -> discover_*()
    WIO->>DB: INSERT candidate Asset rows (status=DISCOVERED)
    WIO->>Redis: Enqueue ingest_tasks (download queue)
    WIO->>WIO: Download to work_data / staging -> standardize_tasks (standardize queue)
    WGPU->>Redis: Consume filtering queue (CLIP relevance + pHash/CLIP dedup)
    WGPU->>DB: Update Asset (status=completed / rejected / duplicate) + Job counters
    WGPU->>Redis: Publish progress JSON to Pub/Sub channel
    Redis-->>API: WebSocket /ws/v1/jobs/{job_id} forwards live updates
```

### Step-by-Step Trace
1. **Trigger:** Data Engineer creates a Project and spawns a Sourcing Job via Web UI (`ProjectNewPage.tsx` -> `ProjectDetailPage.tsx`).
2. **Entry Point:** `create_project()` and `create_project_job()` / `start_project_job()` in `backend/app/project/router.py`, delegating to `JobService` (`backend/app/curation/services/job_service.py`).
3. **State Machine:** Every job status change goes through `JobStateMachine.transition()` (`backend/app/curation/domain/state_machine.py`):
   - `DRAFT` -> `DISCOVERING` -> `RUNNING` -> `COMPLETED` / `COMPLETED_PARTIAL` / `FAILED` / `PAUSED` / `CANCELLING` -> `CANCELLED`.
4. **Orchestration:**
   - In **Automatic** source mode (`JobService.create()` lines 135-147), `build_orchestration_tiers()` sequences sources into tiers: Tier 1 (Web Images) -> Tier 2 (Videos) -> Tier 3 (Dataset Resources).
   - In **Manual** mode, all selected sources run concurrently.
   - Celery `chord(group)(on_source_finished.s(job_id, job_source_task_id))` fans out discovery/download tasks across `worker-io` and fans in on completion.
5. **Filtering & Dedup (`worker-gpu`):** Runs CLIP relevance scoring and hybrid deduplication (pHash Hamming distance, CLIP cosine similarity, SSIM, ORB inliers) before promoting accepted assets.

---

## 2.3 Workflow 3: Sourcing-to-Annotation Handoff & SAM 3.1 Auto-Annotation

### Sequence Diagram
```mermaid
sequenceDiagram
    actor User as Data Engineer
    participant API as FastAPI (handoff/api.py)
    participant Handoff as handoff/service.py
    participant DB as PostgreSQL (curation + annotation)
    participant WGPU as Celery worker-gpu (auto_annotate_dataset_task)
    participant SAM3 as Sam3Verifier (SAM 3.1)
    participant Disk as /data/datasets/{dataset.name}

    User->>API: POST /api/v1/handoff/jobs/{job_id}/send-to-annotation
    API->>Handoff: send_job_to_annotation(db, job_id)
    Handoff->>DB: Check annotation.dataset_sources (idempotency)
    alt Not yet handed off
        Handoff->>DB: INSERT annotation.datasets (catalog_state=SCANNING)
        Handoff->>DB: INSERT annotation.dataset_sources (dataset_id, job_id)
        Handoff->>DB: INSERT annotation.audit_events
        Handoff->>WGPU: auto_annotate_dataset_task.delay(job_id, dataset_id)
        Handoff-->>User: 200 OK (is_new=true, dataset_id)
        WGPU->>DB: Query completed curation.assets
        WGPU->>Disk: Materialize images -> /data/datasets/{name}/images/{asset.id}.jpg
        alt Asset has annotation_nas_path
            WGPU->>WGPU: Convert existing YOLO labels -> XAnyLabeling JSON + YOLO TXT
        else Unlabelled image
            WGPU->>SAM3: Run SAM 3.1 inference with job.query concept prompt
            WGPU->>DB: INSERT curation.ai_predictions + curation.annotation_reviews (PENDING)
            WGPU->>Disk: Write XAnyLabeling JSON + YOLO TXT
        end
        WGPU->>DB: Populate annotation.dataset_directories & annotation.dataset_files
        WGPU->>DB: UPDATE annotation.datasets SET catalog_state='READY'
    else Already linked
        Handoff-->>User: 200 OK (is_new=false, existing dataset_id)
    end
```

### Key Implementation Details (`backend/app/handoff/service.py` & `auto_annotate.py`)
- **Idempotency:** Checks `annotation.dataset_sources` by `job_id` first; repeated clicks return the existing `dataset_id` without duplicating records.
- **Why `CATALOG_SCAN` is NOT queued here:** As documented in `handoff/service.py` lines 77-80, `auto_annotate_dataset_task` materializes files and directly populates `dataset_directories` and `dataset_files` to `READY`. Queueing `CATALOG_SCAN` prematurely would cause `sync_worker` to scan an empty directory and mark files `MISSING`.

---

## 2.4 Workflow 4: Atomic Assignment, Desktop App Annotation & Sync Worker

### Sequence Diagram
```mermaid
sequenceDiagram
    actor Mgr as Annotation Manager
    actor Ann as Annotator (local-app)
    participant API as FastAPI (compat/router.py -> annotation/routers)
    participant Svc as assignment_service.py
    participant DB as PostgreSQL (annotation schema)
    participant SyncW as sync-worker (worker.py)

    Mgr->>API: POST /api/v1/annotation/assignments (dataset_id, annotator_id, count)
    API->>Svc: create_atomic_assignment()
    Svc->>DB: SELECT ... FROM annotation.dataset_files FOR UPDATE SKIP LOCKED
    Svc->>DB: INSERT annotation.assignments (status=PREPARING)
    Svc->>DB: INSERT annotation.active_image_claims (PK=file_id) + assignment_items
    Svc->>DB: INSERT annotation.sync_jobs (PREPARE_ASSIGNMENT, status=QUEUED)
    SyncW->>DB: claim_next_job() [FOR UPDATE SKIP LOCKED]
    SyncW->>SyncW: prepare_assignment_workspace() -> copy/stage files
    SyncW->>DB: UPDATE assignments SET status='READY'

    Ann->>API: GET /api/v1/assignments (via port 8083->8080)
    Ann->>API: GET /api/v1/assignments/{id}/bundle (ZIP stream)
    Ann->>Ann: Annotate locally in X-AnyLabeling
    Ann->>API: POST /api/v1/submissions/bulk (ownership_generation, idempotency_key, json)
    API->>DB: INSERT annotation.annotation_submissions + SyncJob(UPLOAD_ANNOTATION)
    SyncW->>DB: claim_next_job()
    SyncW->>SyncW: upload_and_verify_annotations_batch() -> write to NAS/rclone
```

### Concurrency & Lease Safety
- **Zero Double-Assignment:** `annotation.active_image_claims` has `file_id` as its **Primary Key** (`backend/app/annotation/models.py:176`). Combined with `FOR UPDATE SKIP LOCKED` in `create_atomic_assignment()` (`backend/app/annotation/assignment_service.py:137`), two managers cannot assign the same image to two annotators concurrently.
- **Lease Generation (`ownership_generation`):** Each `Assignment` has a `lease_generation` counter. When `local-app` submits annotations, it sends `ownership_generation`; if the assignment was reassigned or revoked, stale submissions are rejected (`CONFLICT`).

---

## 2.5 Workflow 5: Dataset Versioning & Export (`backend/app/project/service.py` & `export_engine.py`)

1. **Trigger:** User clicks Create Version or Export in `ProjectExportTab.tsx` (`POST /api/v1/projects/{project_id}/versions` or `/export`).
2. **Processing:** `ProjectService.create_project_version()` / `export_project()` aggregates approved/verified annotations and images for the project, packages them into YOLO/COCO/JSON archive via `export_engine.py`, records an immutable `DatasetVersion` row in `curation.dataset_versions` with `version_tag` and `storage_path`, and exposes `GET /api/v1/projects/{project_id}/versions/{version_id}/download` (`FileResponse`).
