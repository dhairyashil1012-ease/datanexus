# 5. New Engineer Onboarding Guide & Knowledge Check

Welcome to **DataNexus (`unified_platform`)**! This guide explains the system in plain English first, then connects each concept to the exact files in the codebase.

---

## 5.1 Plain-English Mental Model

Imagine an assembly line for building AI vision datasets:
1. **Project Setup (`app/project/`):** A Data Engineer creates a Project (e.g., *"Road Sign Detection"*) with target labels and a target image count.
2. **Data Sourcing & Curation (`app/curation/`):** Think of this as automated web/dataset harvesting. Celery workers (`worker-io`) fan out to Kaggle, Roboflow, YouTube, and DuckDuckGo to download candidate images. Then `worker-gpu` acts like a quality-control inspector—using CLIP to check if the image actually matches the prompt, and pHash/CLIP vectors to throw away duplicates.
3. **Handoff & Auto-Annotation (`app/handoff/`):** With one click (*"Send to Annotation"*), the system promotes those curated images into an Annotation Dataset and runs **SAM 3.1** on GPU to pre-draw bounding boxes/polygons so human annotators don't start from scratch.
4. **Human Annotation (`app/annotation/`, `compat/`, `local-app/`):** Annotation Managers split datasets into non-overlapping batches (*Assignments*) and send them to Annotators using the `local-app` desktop app (which wraps X-AnyLabeling).
5. **Sync & Export (`workers/sync_worker/`, `project/export_engine.py`):** A dedicated `sync-worker` safely copies completed labels back to NAS storage, reviewers approve/edit them in the Web UI, and engineers freeze an immutable YOLO/COCO dataset version for model training.

---

## 5.2 Key Engineering Concepts Used Here

### 1. Why two background worker systems (Celery + `sync-worker`)?
- **Celery + Redis (`worker-io`, `worker-gpu`, `beat`):** Great for high-throughput, fan-out/fan-in pipelines (discovering 1,000 URLs, downloading, running GPU inference) and periodic cron jobs (`watchdog-scan`).
- **PostgreSQL `sync-worker` (`app/workers/sync_worker/worker.py`):** Inherited from the annotation platform (`admin-web`). Uses PostgreSQL `FOR UPDATE SKIP LOCKED` on `annotation.sync_jobs` so NAS file scans, workspace staging, and `rclone` uploads are **ACID-transactional** and survive Redis restarts.

### 2. Why `active_image_claims` + `FOR UPDATE SKIP LOCKED`?
If two managers click *"Assign 100 images"* at the exact same millisecond, `FOR UPDATE SKIP LOCKED` tells PostgreSQL: *"Lock the first 100 unlocked rows for Manager A; Manager B should skip those locked rows and grab the next 100."* On top of that, `active_image_claims` has `file_id` as its Primary Key, making double-assignment physically impossible at the database level.

### 3. Why `app/compat/router.py` exists?
The desktop app (`local-app`) expects routes like `/api/v1/assignments` and `/api/v1/heartbeat`, whereas the unified Web UI uses `/api/v1/annotation/assignments` and `/api/v1/users/heartbeat`. Instead of rewriting the desktop app, `compat/router.py` mounts the exact same FastAPI handlers under `/api/v1`.

### 4. Why `dispose_engine_for_fork()` in Celery?
Celery uses `prefork` worker processes. If a parent process opens a PostgreSQL connection pool and then `fork()`s, child processes inherit the same socket file descriptors and corrupt each other's queries. `dispose_engine_for_fork()` (`backend/app/db/session.py:38`) discards inherited connections in each child on `worker_process_init`.

---

## 5.3 Knowledge Check Q&A (Can You Answer These?)

1. **How does the application start?**  
   `./scripts/start.sh` builds `frontend/dist` (if missing) and runs `docker compose up -d --build`. The `api` container runs `alembic upgrade head`, seeds `admin` via `python -m app.cli create-admin`, and starts `uvicorn app.main:app` on port 8000 behind Nginx.
2. **What happens when a user clicks "Send to Annotation" on a completed curation job?**  
   `POST /api/v1/handoff/jobs/{job_id}/send-to-annotation` calls `send_job_to_annotation()` (`app/handoff/service.py`). It idempotently creates `annotation.datasets` + `annotation.dataset_sources`, then dispatches `auto_annotate_dataset_task` (`app/handoff/auto_annotate.py`) to materialize images, convert existing labels or run SAM 3.1, and mark the dataset `READY`.
3. **Where is the database schema defined and migrated?**  
   SQLAlchemy models live in `app/project/models.py`, `app/auth/models.py`, `app/curation/db/models/*`, `app/annotation/models.py`, and `app/handoff/models.py`. All models are registered in `app/db/registry.py` and migrated linearly via `backend/alembic/versions/0001` -> `0002` -> `0003`.
4. **How do live progress updates reach the browser?**  
   Workers publish JSON events to Redis Pub/Sub (`ProgressPublisher`), and `backend/app/curation/api/ws/job_progress_ws.py` forwards those messages over WebSocket (`/ws/v1/jobs/{job_id}`).
5. **How are third-party API keys (Kaggle, Roboflow, YouTube) stored?**  
   Encrypted with Fernet (`CredentialCipher` in `app/core/security.py`) in `curation.credentials`.
6. **How would you add a new API endpoint?**  
   Add a Pydantic schema in the domain's `schemas.py`, business logic in `service.py`, route in `router.py` with `Depends(require_role([...]))` and `Depends(get_db)`, and add a corresponding typed function in `frontend/src/api/`.

---

## 5.4 Areas Requiring Additional Investigation (Before Making Changes)

- **Individual Curation Connectors (`app/curation/connectors/*.py`):** Inspect the specific connector you plan to modify (e.g., `youtube_connector.py` rate-limit handling or `web_connector.py` `img2dataset` args).
- **Filtering & Deduplication Internals (`app/curation/filtering/`):** Inspect `sam3_filter.py`, `vlm_filter.py`, and `dedup.py` before tuning thresholds or GPU memory limits.
- **Sync Worker Transfer & Staging (`app/workers/sync_worker/transfer.py` & `staging.py`):** Inspect rclone retry/verification logic before changing NAS storage policies.
- **Live Test Execution:** We did not execute `pytest` or `docker compose up` during this read-only analysis; run `cd backend && uv run pytest tests/ -v` against a running DB/Redis to verify live test status.
