# 3. Database Architecture, Storage & API Reference

## 3.1 Database Architecture (Dual-Schema PostgreSQL 16)

- **Database:** `unified_platform` (PostgreSQL 16 Alpine, container `unified_db`, host port `5436` -> container `5432`).
- **Connection Management:** Single synchronous SQLAlchemy 2.0 engine in `backend/app/db/session.py` (`pool_size=15`, `max_overflow=15`, `pool_pre_ping=True`, `pool_recycle=1800`).
  - FastAPI requests use `get_db()` dependency.
  - Celery workers use `session_scope()` context manager (auto-commit/rollback) and call `dispose_engine_for_fork()` on `worker_process_init` so preforked child processes never share parent sockets.
- **Migrations:** Linear Alembic history in `backend/alembic/versions/`:
  1. `0001_initial_unified_schemas.py`: Creates `curation` and `annotation` schemas and 23 core tables.
  2. `0002_add_project_management.py`: Adds `curation.projects` and `project_id` FKs on `curation.jobs` and `annotation.datasets`.
  3. `0003_project_centric_refactor.py`: Adds storage/taxonomy/AI config columns to `curation.projects`, plus `curation.ai_predictions`, `curation.annotation_reviews`, and `curation.dataset_versions`.

### Schema Partitioning & Entity-Relationship Diagram

```mermaid
erDiagram
    PROJECTS ||--o{ JOBS : "owns"
    PROJECTS ||--o{ DATASETS : "owns"
    PROJECTS ||--o{ AI_PREDICTIONS : "has"
    PROJECTS ||--o{ ANNOTATION_REVIEWS : "has"
    PROJECTS ||--o{ DATASET_VERSIONS : "snapshots"

    JOBS ||--o{ JOB_SOURCE_TASKS : "fans out"
    JOBS ||--o{ ASSETS : "collects"
    JOBS ||--o{ IMAGE_BATCHES : "groups"
    JOBS ||--o{ EXPORT_JOBS : "exports"
    JOBS ||--o{ DATASET_SOURCES : "handed off via"

    DATASETS ||--o| DATASET_SOURCES : "linked from"
    DATASETS ||--o{ DATASET_DIRECTORIES : "indexes"
    DATASETS ||--o{ DATASET_FILES : "catalogs"
    DATASETS ||--o{ ASSIGNMENTS : "allocates"

    USERS ||--o{ DEVICES : "enrolls"
    USERS ||--o{ ASSIGNMENTS : "assigned to"
    ASSIGNMENTS ||--o{ ASSIGNMENT_ITEMS : "contains"
    ASSIGNMENTS ||--o{ ACTIVE_IMAGE_CLAIMS : "locks"
    DATASET_FILES ||--o| ACTIVE_IMAGE_CLAIMS : "claimed by (PK=file_id)"
    ASSIGNMENTS ||--o{ ANNOTATION_SUBMISSIONS : "receives"
```

### Complete Table Inventory

#### `curation` Schema (UUID Primary Keys, except `nas_config`)
1. `projects` — Top-level Vision AI project (`project_code`, `task_type`, `target_labels`, `label_taxonomy`, `ai_config`, `source_config`, `dataset_goal`, `storage_destination`, `nas_path`).
2. `jobs` — Sourcing/curation jobs (`query`, `sources`, `target_count`, `status`, `schedule_cron`, `parent_job_id`, counters).
3. `job_source_tasks` — Per-connector execution state and checkpoints (`_pending_items`, `_completed_items`).
4. `assets` — Individual collected images/items (`source_type`, `source_item_id`, `phash`, `embedding` [512-d CLIP], `nas_path`, `annotation_nas_path`, `status`, `relevance_score`).
5. `image_batches` — Batch grouping for download/filtering/NAS offload.
6. `candidate_windows` — Sliding candidate download windows.
7. `candidate_reservations` — Reserved candidate slots per window.
8. `nas_transfer_batches` — Tracked NAS offload batches.
9. `credentials` — Fernet-encrypted third-party API keys (`CredentialCipher`).
10. `export_jobs` — Curation-level export jobs.
11. `nas_config` — Singleton NAS protocol configuration (SFTP/SMB/FTP/WebDAV/NFS/Local).
12. `ai_predictions` — Canonical SAM 3.1 / VLM inference predictions (`bbox_xyxy`, `mask_polygon`, `confidence`).
13. `annotation_reviews` — Human review decisions (`PENDING`, `APPROVED`, `REJECTED`, `EDITED`, `revision_number`).
14. `dataset_versions` — Immutable frozen dataset snapshots (`version_tag`, `storage_path`).

#### `annotation` Schema (BigInteger Primary Keys)
1. `users` — Unified user accounts (`username`, `password_hash` [Argon2id], `role`, `is_active`).
2. `devices` — Enrolled annotator desktop devices (`device_identifier`, `token_hash`, `last_seen_at`).
3. `datasets` — Registered annotation datasets (`name`, `remote_name`, `remote_path`, `catalog_state`, `current_catalog_version`, `project_id`).
4. `dataset_sources` — Cross-schema bridge (`dataset_id` FK -> `annotation.datasets`, `job_id` FK -> `curation.jobs`).
5. `dataset_directories` — Precomputed direct & recursive file counts per directory.
6. `dataset_files` — Cataloged files (`normalized_path`, `category`, `file_state`: `ELIGIBLE`/`ASSIGNED`/`MISSING`, `fingerprint`).
7. `assignments` — Annotator work batches (`directory_scope`, `scope_type`, `status`, `lease_generation`, `lease_expires_at`, `idempotency_key`).
8. `assignment_items` — Individual files in an assignment (`ordinal`, `item_state`).
9. `active_image_claims` — Global exclusivity lock (`file_id` PK).
10. `annotation_submissions` — Submitted JSON/YOLO annotations (`ownership_generation`, `idempotency_key`, `content_hash`, `validation_state`).
11. `background_declarations` — Annotator declarations that an image has no target objects (`PENDING_APPROVAL`/`APPROVED`/`REJECTED`).
12. `sync_jobs` — PostgreSQL-backed durable queue (`CATALOG_SCAN`, `PREPARE_ASSIGNMENT`, `UPLOAD_ANNOTATION`, `BATCH_UPLOAD_ANNOTATIONS`, `CLEANUP_EXPIRED`).
13. `audit_events` — Security and operational audit trail (`LOGIN_SUCCESS`, `LOGIN_FAILED`, `JOB_HANDOFF_TO_ANNOTATION`, etc.).

---

## 3.2 Storage Architecture

- **High-speed local scratch (`unified_work_data` -> `/app/work_data`):** In-flight downloads and video frame extraction.
- **Local staging (`unified_staging_data` -> `/app/staging`):** Watermark-controlled staging (`local_staging_max_bytes=50GB`, high watermark 80%, resume 65%).
- **NAS / Dataset storage (`unified_nas_data` -> `/data` and `/app/nas_data`):**
  - `DATASET_ROOT=/data/datasets`
  - `RCLONE_CONFIG_PATH=/app/secrets/rclone.conf`
  - `sync-worker` auto-selects `LocalMockCatalogAdapter` if `rclone.conf` is missing/empty, or `RcloneCatalogAdapter` when configured.

---

## 3.3 API Endpoints Summary

All routes are served under FastAPI (`backend/app/main.py`) and proxied by Nginx at `/api/*` and `/ws/*`.

| Domain / Prefix | Implementation File | Key Endpoints | Auth / Roles |
|---|---|---|---|
| **Health** | `app/main.py` | `GET /health`, `GET /healthz`, `GET /ready` | Public |
| **Auth** | `app/auth/router.py` | `POST /api/v1/auth/login`, `/logout`, `GET /me`, `POST /change-password` | Public login; JWT/Cookie for others |
| **Users & Devices** | `app/auth/users_router.py` | `GET/POST /api/v1/users`, `PATCH/DELETE /users/{id}`, `POST /devices/enroll`, `POST /heartbeat` | `SUPER_ADMIN`, `ANNOTATION_MANAGER` (list); `ANNOTATOR` (heartbeat) |
| **Projects** | `app/project/router.py` | `GET /dashboard/metrics`, `CRUD /api/v1/projects`, `/{id}/statistics`, `/{id}/images`, `/{id}/jobs`, `/{id}/assignments`, `/{id}/reviews`, `/{id}/predictions`, `/{id}/annotation-reviews`, `/{id}/versions`, `/{id}/export` | Role-gated (`DATA_ENGINEER`, `SUPER_ADMIN`, `REVIEWER`, `ANNOTATOR`) |
| **Curation** | `app/curation/api/v1/*.py` | `/api/v1/curation/jobs` (CRUD + start/pause/resume/cancel/reopen/progress), `/assets`, `/credentials`, `/sources`, `/stats`, `/exports`, `/nas` | `SUPER_ADMIN`, `DATA_ENGINEER`, `REVIEWER`, `ANNOTATOR` |
| **Annotation** | `app/annotation/routers/*.py` | `/api/v1/annotation/datasets`, `/assignments`, `/images`, `/submissions`, `/nas`, `/sync-jobs`, `/health` | JWT / Cookie / API Key |
| **Handoff** | `app/handoff/api.py` | `POST /api/v1/handoff/jobs/{job_id}/send-to-annotation`, `GET /jobs/{job_id}/status` | `DATA_ENGINEER`, `SUPER_ADMIN` |
| **Desktop Compat** | `app/compat/router.py` | Re-mounts annotation routers + `/heartbeat` + `/devices/enroll` directly under `/api/v1/*` | JWT Bearer (from `local-app`) |
| **WebSocket** | `app/curation/api/ws/job_progress_ws.py` | `WS /ws/v1/jobs/{job_id}`, `WS /ws/jobs/{job_id}/progress` | Query `token`/`api_key` or `nas_session` cookie |

---

## 3.4 External Integrations

1. **Data Sourcing Connectors (`backend/app/curation/connectors/`):**
   - `kaggle_connector.py` (`kaggle`, `kagglehub`)
   - `roboflow_connector.py` (`roboflow`)
   - `youtube_connector.py` (`yt-dlp` + `deno` + `scenedetect` + `ffmpeg`)
   - `web_connector.py` (`ddgs` DuckDuckGo search + `img2dataset`)
   - Public dataset connectors: `coco_connector.py`, `open_images_connector.py`, `pascal_voc_connector.py`, `kitti_connector.py`, `nuimages_connector.py`, `davis_connector.py`, `sun_rgbd_connector.py`, `visual_genome_connector.py`
   - `nas_share_connector.py` + `connectors/nas/*` (`sftp_client.py`, `smb_client.py`, `ftp_client.py`, `webdav_client.py`, `nfs_client.py`, `local_client.py`)
2. **AI Models (`backend/app/curation/filtering/` & `backend/sam3/`):**
   - **CLIP** (`ultralytics/CLIP`): Zero-shot relevance filtering and 512-d image embeddings for semantic deduplication.
   - **Meta SAM 3.1** (`sam3_filter.py` / `Sam3Verifier`): Concept-prompted segmentation & bounding-box auto-annotation during handoff.
3. **NAS Sync (`rclone`):** Executed via subprocess in `sync_worker/catalog_adapter.py` and `transfer.py` with configurable concurrency (`RCLONE_TRANSFERS=2`), bandwidth (`25M`), and timeouts (`1800s`).
