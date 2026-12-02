# 01: Application A – Architecture Analysis (NAS Annotation Platform)

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Application Directory:** `/home/easemyai/Testing/unified_platform/admin-web`  
**Application Name:** NAS Annotation Platform (`admin-web`)

---

## 1. Application Overview & Entry Points

The NAS Annotation Platform is a centralized multi-computer coordination and lease-management system designed to manage large-scale computer vision datasets residing on remote Network Attached Storage (NAS). It prevents duplicate work across distributed human annotators by enforcing single-active ownership leases on images, validates annotation files (XAnyLabeling polygon schema) before committing them back to storage, and tracks historical audit logs.

### 1.1 Application Entry Points

1. **Web Controller (API & UI Server):**
   - **File:** `controller/app/main.py`
   - **Invocation:** `uvicorn controller.app.main:app --host 0.0.0.0 --port 8000` (executed in Docker container `annotation_controller` or locally via `run_web.sh`).
   - **Initialization Flow:** Configures logging, invokes `sync_rclone_config_from_env()` to generate or update `/secrets/rclone.conf`, registers CORS middleware, mounts static files at `/static`, binds 10 application routers, and registers the global exception handler.

2. **Durable Sync Worker (Background Worker):**
   - **File:** `sync_worker/worker.py`
   - **Invocation:** `python -m sync_worker.worker` (executed in Docker container `annotation_sync_worker`).
   - **Initialization Flow:** Generates unique worker identity (`worker_<hostname>_<pid>`), establishes PostgreSQL connection via `SessionLocal()`, runs an infinite polling loop (with 2-second backoff when idle) claiming jobs from `sync_jobs` using `SELECT ... FOR UPDATE SKIP LOCKED`.

3. **Annotator Workstation CLI & Manager:**
   - **File:** `scripts/manager.py` (and launcher `scripts/start_annotation.sh`)
   - **Invocation:** Python CLI executed on annotator client machines (`manager.py setup`, `manager.py start`, `manager.py status`, `manager.py review`, `manager.py sync`).
   - **Operation:** Maintains local workstation SQLite state database (`state/state.db`), synchronizes images and workspace manifests from the central server, tracks local XAnyLabeling execution, and submits batches.

4. **Host Orchestration Helper:**
   - **File:** `run_web.sh`
   - **Invocation:** Bash script for host-level startup, checking Docker readiness, verifying directory permissions, creating `/srv/annotation-cache`, and running `docker compose up -d`.

---

## 2. Frontend Architecture

Application A utilizes a **Server-Side Rendered (SSR)** frontend powered by **FastAPI and Jinja2 templates**, augmented with client-side vanilla JavaScript for interactive modals, AJAX status polling, and form submissions.

### 2.1 View Structure & Templates
All templates reside in `controller/app/templates/` and inherit from `base.html`:

| Template File | URL Route (`dashboard.py`) | Functionality & User Experience |
|---|---|---|
| `base.html` | Base layout | Common HTML5 shell, navigation bar, flash messages, user badge, responsive styles. |
| `login.html` | `GET /dashboard/login` | Simple credentials login form with CSRF session cookie management. |
| `dashboard.html` | `GET /dashboard` | Executive KPI dashboard: Total datasets, active annotators, active leases, completion rates, throughput cards. |
| `datasets.html` | `GET /dashboard/datasets` | Dataset catalog listing, scanning state indicators, trigger scan action, folder size overview. |
| `project_create.html` | `GET /dashboard/projects/new` | Multi-step form to register a new remote NAS folder as a tracked dataset. |
| `dataset_detail.html` | `GET /dashboard/datasets/{id}` | Detailed directory tree, file counts (images, JSONs, TXTs), scan history, batch creation trigger. |
| `assignments.html` | `GET /dashboard/assignments` | Table of all assignment batches, assigned annotators, progress bars, lease expiration counters. |
| `assignment_detail.html` | `GET /dashboard/assignments/{id}`| Granular image list in an assignment, claim status, submission verification states, background declarations. |
| `review.html` | `GET /dashboard/reviews` | Manager review queue for background/negative images submitted without annotations. |
| `operations.html` | `GET /dashboard/operations` | NAS operational controls, connection tester, Rclone status, directory browser. |
| `jobs.html` | `GET /dashboard/jobs` | Background job queue monitoring (`sync_jobs` table), error inspection, manual retry buttons. |
| `users.html` | `GET /dashboard/users` | User and device administration, role modification, device enrollment, access revocation. |
| `audit.html` | `GET /dashboard/audit` | Paginated immutable audit trail (`audit_events` table) with filterable action types and IP addresses. |

### 2.2 Frontend State & Networking
- **Session Management:** The frontend relies on HTTP-only, SameSite cookies named `nas_session` storing a signed JWT access token.
- **Client Scripting:** Lightweight vanilla JavaScript is embedded directly in `<script>` tags inside each template. Interactive features (such as live scanning status or retry buttons) make asynchronous `fetch()` calls to the corresponding `/api/v1/*` endpoints and update the DOM directly.
- **Zero External CDN Dependencies:** All CSS and assets are served locally from `controller/app/static/` to ensure full functionality in air-gapped or restricted-intranet enterprise environments.

---

## 3. Backend Architecture & API Endpoints

The backend is organized as a modular FastAPI application using dependency injection (`controller/app/dependencies.py`), declarative SQLAlchemy ORM models, Pydantic schemas, and specialized service singletons.

### 3.1 Modular Router Breakdown

```
controller/app/routers/
├── auth.py          # API Token issuance, logout, user profile, password changes
├── dashboard.py     # HTML template view rendering & web form handlers (34 routes)
├── datasets.py      # Dataset CRUD, catalog scanning triggers, directory queries
├── assignments.py   # Assignment batch lifecycle (pause, resume, cancel, submit)
├── images.py        # Image streaming & zip bundle downloads for annotators
├── submissions.py   # Bulk annotation submission, schema validation, review queue
├── sync_jobs.py     # Background job queue inspection and manual retry
├── nas.py           # NAS storage browsing, connectivity tests, status diagnostics
├── users.py         # User accounts, device enrollment, heartbeats
└── health.py        # Kubernetes-style /liveness and /readiness probes
```

### 3.2 Complete REST API Route Reference

| Method | Endpoint Path | Handler Function | Auth Required | Description |
|---|---|---|---|---|
| **GET** | `/api/v1/health/liveness` | `liveness()` | Public | Basic process liveness probe (returns `{"status": "ok"}`). |
| **GET** | `/api/v1/health/readiness` | `readiness()` | Public | Checks database connectivity via `SELECT 1`. Returns 503 if DB is unreachable. |
| **POST** | `/api/v1/auth/login` | `login()` | Public | Validates username/password, returns JWT bearer token and sets session cookie. |
| **POST** | `/api/v1/auth/logout` | `logout()` | Any Auth | Clears session cookie and invalidates user session. |
| **GET** | `/api/v1/auth/me` | `get_me()` | Any Auth | Returns current authenticated user record and role. |
| **POST** | `/api/v1/auth/change-password` | `change_password()` | Any Auth | Verifies old password and updates Argon2id password hash. |
| **GET** | `/api/v1/users` | `list_users()` | `ADMIN` | Lists all users with pagination and active filter. |
| **POST** | `/api/v1/users` | `create_user()` | `ADMIN` | Creates new user account with specified role (`ANNOTATOR`, `MANAGER`, `ADMIN`). |
| **PATCH** | `/api/v1/users/{user_id}` | `update_user()` | `ADMIN` | Updates role, active status, or resets password. |
| **POST** | `/api/v1/users/devices/enroll` | `enroll_device()` | Any Auth | Enrolls an annotator workstation device identifier and returns device token. |
| **POST** | `/api/v1/users/heartbeat` | `heartbeat()` | Any Auth | Updates `last_seen_at` timestamp on device and renews active image leases. |
| **GET** | `/api/v1/datasets/{dataset_id}` | `get_dataset()` | `MANAGER`/`ADMIN` | Retrieves metadata, status, directory counts, and catalog version of a dataset. |
| **DELETE**| `/api/v1/datasets/{dataset_id}` | `delete_dataset()` | `ADMIN` | Soft-deletes or removes dataset record and cascades metadata. |
| **POST** | `/api/v1/datasets/{dataset_id}/scan` | `trigger_catalog_scan()` | `MANAGER`/`ADMIN` | Enqueues a `CATALOG_SCAN` job in `sync_jobs` queue. |
| **GET** | `/api/v1/datasets/{dataset_id}/directories` | `list_dataset_directories()` | `MANAGER`/`ADMIN` | Returns indexed directory tree with recursive image and JSON counts. |
| **GET** | `/api/v1/datasets/{dataset_id}/eligible-count`| `get_eligible_count()` | `MANAGER`/`ADMIN` | Returns count of images eligible for assignment (unclaimed and unannotated). |
| **POST** | `/api/v1/datasets/{dataset_id}/consolidate` | `consolidate_dataset_workspaces()` | `ADMIN` | Copies verified annotations from annotator workspaces back to master dataset. |
| **GET** | `/api/v1/assignments/{assignment_id}` | `get_assignment()` | Any Auth | Retrieves assignment details, progress metrics, and lease status. |
| **GET** | `/api/v1/assignments/{assignment_id}/items` | `get_assignment_items()` | Assigned User | Returns list of images assigned in this batch with their lease status. |
| **GET** | `/api/v1/assignments/{assignment_id}/manifest` | `get_assignment_manifest()` | Assigned User | Downloads JSON manifest needed by workstation CLI `manager.py`. |
| **POST** | `/api/v1/assignments/{assignment_id}/pause` | `pause()` | `MANAGER`/`ADMIN` | Temporarily pauses assignment; prevents lease renewal. |
| **POST** | `/api/v1/assignments/{assignment_id}/resume`| `resume()` | `MANAGER`/`ADMIN` | Resumes paused assignment. |
| **POST** | `/api/v1/assignments/{assignment_id}/cancel`| `cancel()` | `MANAGER`/`ADMIN` | Cancels assignment and immediately releases all image claims back to pool. |
| **POST** | `/api/v1/assignments/{assignment_id}/submit-completion`| `submit_completion()` | Assigned User | Submits assignment for manager approval once all images are annotated/declared. |
| **POST** | `/api/v1/assignments/{assignment_id}/approve-completion`| `approve_completion()`| `MANAGER`/`ADMIN` | Approves assignment and triggers upload verification to NAS. |
| **POST** | `/api/v1/assignments/{assignment_id}/deny-completion` | `deny_completion()` | `MANAGER`/`ADMIN` | Rejects completion, returning assignment to in-progress state with feedback. |
| **GET** | `/api/v1/images/{assignment_id}/images/{file_id}`| `download_assigned_image()` | Assigned User | Streams raw image file from NAS/cache to annotator. |
| **GET** | `/api/v1/images/{assignment_id}/bundle` | `download_assignment_bundle()` | Assigned User | Streams full ZIP bundle containing all batch images and manifest. |
| **POST** | `/api/v1/submissions/bulk` | `submit_annotations_bulk()` | Assigned User | Submits batch of annotation JSON payloads with validation and idempotency checks. |
| **POST** | `/api/v1/submissions/background` | `declare_background_image()`| Assigned User | Declares single image as negative/background (contains no target objects). |
| **POST** | `/api/v1/submissions/background/bulk` | `declare_bulk_background()`| Assigned User | Bulk declaration of background images. |
| **GET** | `/api/v1/submissions/reviews` | `list_review_queue()` | `MANAGER`/`ADMIN` | Lists pending background image declarations requiring manager sign-off. |
| **POST** | `/api/v1/submissions/reviews/{item_id}/approve-background`| `approve_background()`| `MANAGER`/`ADMIN` | Manager approves background declaration. |
| **POST** | `/api/v1/sync-jobs/{job_id}/retry` | `retry_job()` | `ADMIN` | Resets a failed background job back to `QUEUED` state. |
| **GET** | `/api/v1/nas/browse` | `browse_nas()` | `MANAGER`/`ADMIN` | Browses remote directories via Rclone listing. |
| **GET** | `/api/v1/nas/directory-summary` | `directory_summary()` | `MANAGER`/`ADMIN` | Calculates remote file counts and sizes for a selected folder. |
| **POST** | `/api/v1/nas/test` | `test_connection()` | `ADMIN` | Validates Rclone NAS connectivity and credentials. |
| **GET** | `/api/v1/nas/status` | `get_nas_status()` | `ADMIN` | Returns health, latency, and mounted remote configuration. |
| **GET** | `/api/v1/notifications` | `get_notifications_api()` | Any Auth | Returns pending notifications and alerts for current user. |

---

## 4. Database Architecture & Schema

Application A stores all operational metadata, catalog indexes, active leases, submissions, and audit events in PostgreSQL 16 (default database: `annotation_db`).

### 4.1 ORM Implementation & Connection Pooling
- **Configuration File:** `controller/app/database.py`
- **Engine Settings:** SQLAlchemy 2.0 `create_engine` with `pool_pre_ping=True`, `pool_size=10`, `max_overflow=20`. Supports SQLite fallback for testing environments.
- **Session Dependency:** `get_db()` yields `SessionLocal()` instances with deterministic cleanup in `finally: db.close()`.

### 4.2 Database Tables (12 Entities)

```mermaid
erDiagram
    users ||--o{ devices : "enrolls"
    users ||--o{ assignments : "works_on"
    users ||--o{ audit_events : "triggers"
    users ||--o{ background_declarations : "reviews"
    
    datasets ||--o{ dataset_directories : "contains"
    datasets ||--o{ dataset_files : "catalogs"
    datasets ||--o{ assignments : "partitions_into"
    
    dataset_directories ||--o{ dataset_files : "groups"
    
    dataset_files ||--o| active_image_claims : "leases"
    dataset_files ||--o{ assignment_items : "referenced_by"
    dataset_files ||--o{ annotation_submissions : "annotated_by"
    dataset_files ||--o{ background_declarations : "declared_as"
    
    assignments ||--o{ assignment_items : "contains"
    assignments ||--o{ annotation_submissions : "records"
    assignments ||--o{ background_declarations : "tracks"
    
    sync_jobs ||--o{ audit_events : "logged_in"
```

#### Detailed Table Definitions (`controller/app/models.py`)

1. **`users`**:
   - `id` (BigInteger, PK, autoincrement)
   - `username` (VARCHAR(64), unique, indexed)
   - `password_hash` (VARCHAR(255))
   - `role` (VARCHAR(32), values: `ADMIN`, `MANAGER`, `ANNOTATOR`)
   - `is_active` (BOOLEAN, default True)
   - `created_at`, `updated_at` (TIMESTAMPTZ)

2. **`devices`**:
   - `id` (BigInteger, PK)
   - `user_id` (BigInteger, FK -> `users.id` on delete RESTRICT)
   - `device_identifier` (VARCHAR(128), unique, indexed)
   - `name` (VARCHAR(128))
   - `token_hash` (VARCHAR(255))
   - `is_active` (BOOLEAN)
   - `last_seen_at` (TIMESTAMPTZ)
   - `created_at` (TIMESTAMPTZ)

3. **`datasets`**:
   - `id` (BigInteger, PK)
   - `name` (VARCHAR(128), unique)
   - `title` (VARCHAR(255))
   - `description` (TEXT)
   - `assigned_under` (VARCHAR(128))
   - `project_status` (VARCHAR(32), default `ACTIVE`)
   - `remote_name` (VARCHAR(64), e.g. `annotation_nas`)
   - `remote_path` (TEXT, e.g. `ai_data_collection/dataset_v1`)
   - `catalog_state` (VARCHAR(32), values: `IDLE`, `SCANNING`, `READY`, `ERROR`)
   - `current_catalog_version` (VARCHAR(64))
   - `created_at`, `updated_at` (TIMESTAMPTZ)

4. **`dataset_directories`**:
   - `id` (BigInteger, PK)
   - `dataset_id` (BigInteger, FK -> `datasets.id` on delete CASCADE)
   - `normalized_path` (TEXT)
   - `parent_path` (TEXT)
   - `direct_image_count`, `direct_json_count`, `direct_txt_count`, `direct_other_count` (INTEGER)
   - `recursive_image_count`, `recursive_json_count`, `recursive_txt_count`, `recursive_other_count` (INTEGER)
   - `total_bytes` (BigInteger)
   - `mtime_epoch` (BigInteger)
   - `is_excluded` (BOOLEAN)

5. **`dataset_files`**:
   - `id` (BigInteger, PK)
   - `dataset_id` (BigInteger, FK -> `datasets.id` on delete CASCADE)
   - `directory_id` (BigInteger, FK -> `dataset_directories.id` on delete CASCADE)
   - `relative_path` (TEXT, indexed)
   - `file_name` (VARCHAR(255))
   - `extension` (VARCHAR(32))
   - `file_type` (VARCHAR(32), values: `IMAGE`, `JSON`, `TXT`, `OTHER`)
   - `file_size_bytes` (BigInteger)
   - `mtime_epoch` (BigInteger)
   - `content_hash_sha256` (VARCHAR(64))
   - `is_eligible_for_annotation` (BOOLEAN, indexed)
   - `is_annotated` (BOOLEAN, default False)
   - `active_ownership_generation` (BigInteger, default 0)
   - `created_at`, `updated_at` (TIMESTAMPTZ)

6. **`assignments`**:
   - `id` (BigInteger, PK)
   - `dataset_id` (BigInteger, FK -> `datasets.id` on delete RESTRICT)
   - `annotator_id` (BigInteger, FK -> `users.id` on delete RESTRICT)
   - `batch_number` (INTEGER)
   - `status` (VARCHAR(32), values: `ASSIGNED`, `IN_PROGRESS`, `PAUSED`, `PENDING_APPROVAL`, `COMPLETED`, `CANCELLED`)
   - `total_items`, `completed_items` (INTEGER)
   - `workspace_remote_path` (TEXT)
   - `manifest_hash` (VARCHAR(64))
   - `created_at`, `updated_at`, `expires_at` (TIMESTAMPTZ)

7. **`assignment_items`**:
   - `id` (BigInteger, PK)
   - `assignment_id` (BigInteger, FK -> `assignments.id` on delete CASCADE)
   - `file_id` (BigInteger, FK -> `dataset_files.id` on delete RESTRICT)
   - `annotator_id` (BigInteger, FK -> `users.id` on delete RESTRICT)
   - `status` (VARCHAR(32), values: `LEASED`, `VERIFIED_COMPLETE`, `BACKGROUND_DECLARED`, `CANCELLED`, `EXPIRED`)
   - `lease_expires_at` (TIMESTAMPTZ)
   - `ownership_generation` (BigInteger)
   - `created_at`, `updated_at` (TIMESTAMPTZ)

8. **`active_image_claims`**:
   - `file_id` (BigInteger, PK, FK -> `dataset_files.id` on delete CASCADE)
   - `assignment_id` (BigInteger, FK -> `assignments.id` on delete CASCADE)
   - `annotator_id` (BigInteger, FK -> `users.id` on delete CASCADE)
   - `ownership_generation` (BigInteger)
   - `lease_expires_at` (TIMESTAMPTZ, indexed)
   - `claimed_at` (TIMESTAMPTZ)

9. **`annotation_submissions`**:
   - `id` (BigInteger, PK)
   - `assignment_id` (BigInteger, FK -> `assignments.id`)
   - `file_id` (BigInteger, FK -> `dataset_files.id`)
   - `annotator_id` (BigInteger, FK -> `users.id`)
   - `ownership_generation` (BigInteger)
   - `idempotency_key` (VARCHAR(128), unique)
   - `content_hash` (VARCHAR(64))
   - `raw_content` (TEXT)
   - `validation_state` (VARCHAR(32), values: `VALID`, `INVALID_SYNTAX`, `INVALID_SCHEMA`, `CONFLICT`)
   - `error` (TEXT)
   - `created_at` (TIMESTAMPTZ)

10. **`background_declarations`**:
    - `id` (BigInteger, PK)
    - `assignment_id`, `file_id`, `annotator_id` (BigInteger FKs)
    - `reason` (TEXT)
    - `approval_state` (VARCHAR(32), values: `PENDING_APPROVAL`, `APPROVED`, `REJECTED`)
    - `approved_by` (BigInteger FK -> `users.id`)
    - `approved_at` (TIMESTAMPTZ)
    - `created_at` (TIMESTAMPTZ)

11. **`sync_jobs`**:
    - `id` (BigInteger, PK)
    - `job_type` (VARCHAR(64), values: `CATALOG_SCAN`, `PREPARE_ASSIGNMENT`, `UPLOAD_ANNOTATION`, `CLEANUP_EXPIRED`)
    - `status` (VARCHAR(32), values: `QUEUED`, `CLAIMED`, `RETRYING`, `FAILED`, `COMPLETED`)
    - `payload` (JSON)
    - `attempts`, `max_retries` (INTEGER)
    - `error` (TEXT)
    - `next_attempt_at` (TIMESTAMPTZ, indexed with status)
    - `claimed_worker` (VARCHAR(64))
    - `claimed_at` (TIMESTAMPTZ)
    - `idempotency_key` (VARCHAR(128), unique)
    - `created_at`, `updated_at` (TIMESTAMPTZ)

12. **`audit_events`**:
    - `id` (BigInteger, PK)
    - `user_id` (BigInteger, FK -> `users.id`, nullable)
    - `action` (VARCHAR(64))
    - `resource_type`, `resource_id` (VARCHAR(64))
    - `details` (JSON)
    - `ip_address` (VARCHAR(45))
    - `created_at` (TIMESTAMPTZ)

### 4.3 Database Migrations (Alembic)
Application A manages its schema via Alembic in `alembic/versions/`:
- `0001_initial_schema.py`: Creates tables `users`, `devices`, `datasets`, `dataset_directories`, `dataset_files`, `assignments`, `assignment_items`, `active_image_claims`, `annotation_submissions`, `sync_jobs`, and `audit_events`.
- `0002_approvals_notifications.py`: Adds `background_declarations` table, adds approval metadata columns, and creates indexes for notification queries.

---

## 5. Authentication, Authorization & Security

### 5.1 Password Hashing
- Implemented in `controller/app/auth.py`.
- Algorithm: **Argon2id** via `argon2-cffi`.
- Parameters: `time_cost=2`, `memory_cost=65536` (64 MiB RAM), `parallelism=2`, `hash_len=32`, `salt_len=16`.
- High defense against brute-force and GPU/ASIC rainbow attacks.

### 5.2 Token Generation & Session Management
- Algorithm: **HMAC-SHA256 (HS256)** via `PyJWT`.
- Signing Secret: `settings.APP_SECRET_KEY` (configured in `.env`).
- Expiration: Default 7 days (`settings.ACCESS_TOKEN_EXPIRE_MINUTES = 10080`).
- Token Carriers: Accepted both via `Authorization: Bearer <token>` header (for CLI/API) and HTTP-only cookie `nas_session` (for browser UI).

### 5.3 Role-Based Access Control (RBAC)
Application A implements three discrete security tiers enforced by FastAPI dependencies in `controller/app/dependencies.py`:
1. **`ADMIN`**: Complete system access. User and device provisioning, setting reconfiguration, manual sync job retries, project deletion, workspace consolidation.
2. **`MANAGER`**: Dataset registration, triggering catalog scans, creating assignments, approving/denying assignment completion, reviewing background declarations.
3. **`ANNOTATOR`**: Restricted access. Can only query assigned items, download assigned images, submit annotations, declare background images, and enroll personal workstation devices.

### 5.4 Device Enrollment & Lease Safety
- Workstations running `scripts/manager.py` enroll via `POST /api/v1/users/devices/enroll`.
- The device receives a unique `device_identifier` and token.
- Periodic heartbeat calls (`POST /api/v1/users/heartbeat` every 30s) renew active image leases (`LEASE_DURATION_SECONDS = 120s`). If a machine crashes or disconnects for > 180s (duration + grace), its lease expires, and images can be reassigned without data loss.

---

## 6. Background Workers & Task Processing

Application A does not use Celery or Redis. Instead, it relies on a **PostgreSQL-backed durable work queue** implemented in `sync_worker/worker.py` and `controller/app/models.py:SyncJob`.

### 6.1 Job Claiming Mechanism
- Worker instances claim tasks atomically using `SELECT ... FOR UPDATE SKIP LOCKED`:
```python
query = (
    db.query(SyncJob)
    .filter(
        SyncJob.status.in_(["QUEUED", "RETRYING"]),
        SyncJob.next_attempt_at <= now_utc,
    )
    .order_by(SyncJob.id.asc())
    .with_for_update(skip_locked=True)
)
```
- This ensures zero race conditions or duplicate execution even if multiple worker containers run simultaneously across different hosts.

### 6.2 Supported Job Types

| Job Type | Triggered By | Operations Performed |
|---|---|---|
| `CATALOG_SCAN` | Dataset scan button / API | Executes `rclone lsf / lsjson` against remote NAS. Parses directory paths, computes recursive file counts, calculates directory hashes, and bulk upserts `dataset_directories` and `dataset_files`. |
| `PREPARE_ASSIGNMENT` | New assignment creation | Prepares target folder structure on NAS at `ai_annotation/workspaces/workspace_<id>/`. Generates batch manifest JSON and seeds `assignment_items`. |
| `UPLOAD_ANNOTATION` | Annotator completion submission | Verifies ownership generation, performs XAnyLabeling JSON schema validation, writes annotation JSON to remote NAS, and marks items `VERIFIED_COMPLETE`. |
| `CLEANUP_EXPIRED` | Periodic maintenance | Queries `active_image_claims` where `lease_expires_at < now()`, removes stale claims, and resets `dataset_files.is_annotated` status. |

---

## 7. Storage, NAS Integration & File Formats

### 7.1 Rclone Integration
Application A interfaces with network storage primarily through the **Rclone binary** (`settings.RCLONE_BIN = "rclone"`).
- **Configuration File:** `/secrets/rclone.conf` (synchronized from `.env` on startup by `sync_rclone_config_from_env()`).
- **Remote Protocols Supported:** SFTP, SMB, Local, S3, WebDAV (configured via `NAS_STORAGE_TYPE`).
- **Transfer Policies:**
  - Bandwidth limit: `RCLONE_BANDWIDTH = 25M`
  - Max transfers: `RCLONE_TRANSFERS = 2`
  - SFTP concurrency cap: `RCLONE_SFTP_CONCURRENCY = 2`
  - Timeout: `RCLONE_TIMEOUT = 30s`, connection timeout: `10s`

### 7.2 Directory Topology on NAS
```
[NAS Root]
├── ai_data_collection/                     # DATASET_ROOT (Master unannotated / source images)
│   └── <dataset_name>/
│       ├── raw_images/
│       │   ├── img_0001.jpg
│       │   └── ...
│       └── metadata.json
│
└── ai_annotation/                          # ANNOTATION_WORKSPACE_ROOT
    └── workspaces/
        └── workspace_<assignment_id>/      # Isolates active annotator batch
            ├── manifest.json               # Leased file IDs, hashes, annotator metadata
            └── annotations/                # Verified submitted JSON files
                ├── img_0001.json           # XAnyLabeling polygon format
                └── ...
```

### 7.3 Annotation Data Format
Application A validates submissions against the **XAnyLabeling polygon/shape schema** (`sync_worker/transfer.py:validate_xanylabeling_schema`):
- Root must be a JSON object containing a `shapes` list.
- Each shape must contain a string `label` and a list of `points` `[[x1, y1], [x2, y2], ...]`.
- Any invalid JSON syntax or missing coordinates results in rejection with status `INVALID_SCHEMA`.
