# 00: Source Code & Systems Audit

**Execution Phase:** Phase 1 – Unified Vision AI Data & Annotation Platform  
**Document Version:** 1.0.0  
**Audit Date:** 2026-11-20  
**Architect:** Principal Software Architect, Systems Analyst & QA Engineer  
**Workspace:** `/home/easemyai/Testing/unified_platform`

---

## 1. Component Inventory

The platform consists of three core components:

```
unified_platform/
├── admin-web/               # [Component 1] NAS Annotation Platform Server (FastAPI + Jinja2 + Sync Worker)
├── local-app/               # [Component 2] Annotator Desktop Application (Tkinter + Annotator Agent + XAnyLabeling)
└── data_sourcing_automation/# [Component 3] Data Sourcing Platform V3 (FastAPI + React 19 + Celery + SAM3)
```

### Component 1: `admin-web/` (NAS Annotation Platform Server)
- **Primary Function:** Central coordination of annotation batches, image leasing, XAnyLabeling schema validation, and Rclone NAS synchronization.
- **Entry Points:** `controller/app/main.py` (FastAPI Web Controller on port 8000/8080) and `sync_worker/worker.py` (Background polling worker).
- **Frontend:** Server-Side Rendered (SSR) Jinja2 templates (`controller/app/templates/*.html`, 12 HTML templates, 34 dashboard routes) with vanilla JavaScript.
- **Database:** PostgreSQL 16 Alpine (`annotation_db`), SQLAlchemy 2.0 (`DeclarativeBase`), Alembic (2 revisions: `0001_initial_schema`, `0002_approvals_notifications`), 12 relational tables with **BigInteger auto-incrementing primary keys**.
- **Asynchronous Processing:** Custom PostgreSQL-backed queue (`sync_jobs` table) consumed via `SELECT ... FOR UPDATE SKIP LOCKED`.
- **Storage & NAS Transfer:** Rclone CLI (`/secrets/rclone.conf`) over SFTP/SMB/WebDAV.
- **Security:** Multi-user RBAC (`ADMIN`, `MANAGER`, `ANNOTATOR`), Argon2id password hashing, HS256 JWT tokens via cookie `nas_session` or Bearer header, workstation device enrollment (`devices` table).

### Component 2: `local-app/` (Annotator Desktop Application)
- **Primary Function:** Offline-resilient desktop client for human annotators, managing local image caching, lease renewals, and launching **X-AnyLabeling**.
- **Location:** Recovered from `/home/easemyai/Testing/annotation_automation_extracted/nas_annotation_automation/local-app` and imported into root.
- **Entry Points:** `desktop_app.py` (Tkinter GUI desktop application), `run_gui.sh`, `run_agent.sh`.
- **Client Agent:** `annotator_agent/agent.py` orchestrating background download, cache management, and synchronization.
- **HTTP Client:** `annotator_agent/api_client.py` (`AnnotationServerClient`) communicating with server REST API via `httpx`.
- **Local Storage:** SQLite database at `state/agent_cache.db` (`annotator_agent/local_cache.py`) and local image batch folders.

### Component 3: `data_sourcing_automation/` (Data Automation Platform V3)
- **Primary Function:** Autonomous multimodal data harvesting across 12+ sources, GPU relevance filtering (SmolVLM, YOLO-World, CLIP, SAM3), deduplication, and transactional NAS offload.
- **Entry Points:** `app/main.py` (FastAPI REST & WebSocket gateway), Celery IO worker, Celery GPU worker (`filtering` queue on RTX A4000), Celery Beat, Flower dashboard.
- **Frontend:** Modern Single Page Application (SPA) in `frontend/` built with React 19, TypeScript, Vite, Tailwind CSS v4, Radix UI, TanStack React Query v5, and native WebSockets.
- **Database:** PostgreSQL 16 Alpine (`data_automation`), SQLAlchemy 2.0, Alembic (14 revisions), 10 relational tables with **UUIDv4 primary keys**.
- **Broker & Caching:** Redis 7 Alpine (`redis://localhost:6379/0`).
- **Security:** Static API Key (`API_KEYS=dev-local-key`). No user accounts, no passwords, no RBAC.

---

## 2. Desktop App API Compatibility Contract (Mandatory)

The annotator desktop application (`local-app/desktop_app.py` and `local-app/annotator_agent/api_client.py`) communicates with the central server using the exact HTTP endpoints listed below. **These endpoints represent an immutable contract** and must continue functioning with identical request formats, headers, and response payloads.

| Method | Endpoint Path | Calling Function in `api_client.py` | Headers Sent | Request Body / Query Params | Expected Response Format |
|---|---|---|---|---|---|
| **POST** | `/api/v1/auth/login` | `login(username, password)` | `Content-Type: application/json` | `{"username": str, "password": str}` | JSON: `{"access_token": str, "token_type": "bearer", ...}` |
| **GET** | `/api/v1/assignments` | `get_my_assignments()` | `Authorization: Bearer <token>` | None | JSON: List of assignment objects assigned to current user |
| **GET** | `/api/v1/datasets` | `get_datasets()` | `Authorization: Bearer <token>` | None | JSON: List of registered datasets with titles, names, statuses |
| **GET** | `/api/v1/nas/status` | `get_nas_status()` | `Authorization: Bearer <token>` | None | JSON: `{"connected": bool, "latency_ms": float, ...}` |
| **GET** | `/api/v1/assignments/{id}/manifest` | `get_assignment_manifest(id)` | `Authorization: Bearer <token>` | None | JSON: Batch manifest object containing file IDs, names, SHA-256 hashes |
| **GET** | `/api/v1/assignments/{id}/images/{file_id}`| `download_image(id, file_id)`| `Authorization: Bearer <token>` | None | Raw binary image bytes; Header `X-File-Hash: <sha256>` |
| **GET** | `/api/v1/assignments/{id}/bundle` | `download_assignment_bundle(id, dest, limit)` | `Authorization: Bearer <token>` | Optional query: `?limit=N` | Streaming ZIP archive containing all images and manifest |
| **POST** | `/api/v1/submissions` | `submit_annotation(...)` | `Authorization: Bearer <token>` | `{"assignment_id": int, "file_id": int, "ownership_generation": int, "idempotency_key": str, "content_hash": str, "annotation_json": dict}` | JSON: `{"status": "VALID", "submission_id": int}` |
| **POST** | `/api/v1/submissions/bulk` | `submit_annotations_bulk(...)` | `Authorization: Bearer <token>` | `{"assignment_id": int, "ownership_generation": int, "items": list[dict]}` | JSON: Bulk submission confirmation with item statuses |
| **POST** | `/api/v1/submissions/background` | `declare_background(...)` | `Authorization: Bearer <token>` | `{"assignment_id": int, "file_id": int, "reason": str}` | JSON: Background declaration confirmation |
| **POST** | `/api/v1/submissions/background/bulk`| `declare_bulk_background(...)`| `Authorization: Bearer <token>` | `{"assignment_id": int, "file_ids": list[int], "reason": str}` | JSON: Bulk background declaration confirmation |
| **POST** | `/api/v1/heartbeat` | `send_heartbeat(...)` | `Authorization: Bearer <token>` | `{"device_identifier": str, "active_assignment_id": int, "active_batch_progress": dict}` | JSON: `{"status": "ok", "lease_renewed": bool, "lease_expires_at": str}` |
| **POST** | `/api/v1/assignments/{id}/submit-completion` | `submit_completion(id)` | `Authorization: Bearer <token>` | None | JSON: `{"status": "PENDING_APPROVAL", ...}` |

---

## 3. Complete API Route Catalog & Namespace Collisions

### 3.1 Route Collisions Analysis

| Colliding Path | Application A (`admin-web`) Handler | Application B (`data_sourcing_automation`) Handler | Collision Severity | Resolution in Unified Platform |
|---|---|---|---|---|
| **`/api/v1/jobs`** | `POST /{job_id}/retry` (Retry failed sync job) | `GET /`, `POST /`, `GET /{id}`, `PATCH /{id}`, `DELETE /{id}`, `POST /{id}/start`, `pause`, `resume`, `cancel`, `reopen`, `progress` | **CRITICAL COLLISION** | Namespace App B sourcing jobs to `/api/v1/curation/jobs`. Namespace App A sync jobs to `/api/v1/annotation/sync-jobs`. Provide compatibility route if needed. |
| **`/api/v1/nas`** | `GET /browse`, `GET /directory-summary`, `POST /test`, `GET /status` | `GET /status`, `GET /config`, `PUT /config`, `DELETE /config`, `POST /test`, `POST /transfer`, `GET /folders`, `POST /verify-folder` | **CRITICAL COLLISION** | Consolidate NAS management under `/api/v1/storage/*`. Keep `/api/v1/nas/status` as a compatibility route for the desktop app. |
| **`/api/v1/health`** | `GET /liveness`, `GET /readiness` | `GET /health`, `GET /healthz`, `GET /readyz` | **MINOR OVERLAP** | Consolidate under `/api/v1/system/health` and `/api/v1/system/ready` with root `/healthz` and `/readyz` aliases. |

### 3.2 Application A Complete Route List
- **Auth & Users:** `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`, `POST /api/v1/auth/change-password`, `GET /api/v1/users`, `POST /api/v1/users`, `PATCH /api/v1/users/{id}`, `POST /api/v1/devices/enroll`, `POST /api/v1/heartbeat`.
- **Datasets:** `GET /api/v1/datasets`, `GET /api/v1/datasets/{id}`, `DELETE /api/v1/datasets/{id}`, `POST /api/v1/datasets/{id}/scan`, `GET /api/v1/datasets/{id}/directories`, `GET /api/v1/datasets/{id}/eligible-count`, `POST /api/v1/datasets/{id}/consolidate`.
- **Assignments & Images:** `GET /api/v1/assignments`, `GET /api/v1/assignments/{id}`, `GET /api/v1/assignments/{id}/items`, `GET /api/v1/assignments/{id}/manifest`, `POST /api/v1/assignments/{id}/pause`, `POST /api/v1/assignments/{id}/resume`, `POST /api/v1/assignments/{id}/cancel`, `POST /api/v1/assignments/{id}/submit-completion`, `POST /api/v1/assignments/{id}/approve-completion`, `POST /api/v1/assignments/{id}/deny-completion`, `GET /api/v1/assignments/{id}/images/{file_id}`, `GET /api/v1/assignments/{id}/bundle`.
- **Submissions & Reviews:** `POST /api/v1/submissions`, `POST /api/v1/submissions/bulk`, `POST /api/v1/submissions/background`, `POST /api/v1/submissions/background/bulk`, `GET /api/v1/submissions/reviews`, `POST /api/v1/submissions/reviews/{id}/approve-background`.
- **Sync Jobs:** `POST /api/v1/jobs/{job_id}/retry`.
- **NAS:** `GET /api/v1/nas/browse`, `GET /api/v1/nas/directory-summary`, `POST /api/v1/nas/test`, `GET /api/v1/nas/status`.
- **Notifications:** `GET /api/v1/notifications`.
- **Dashboard SSR:** 34 routes in `controller/app/routers/dashboard.py` (rendered HTML).

### 3.3 Application B Complete Route List
- **Sourcing Jobs:** `POST /api/v1/jobs`, `GET /api/v1/jobs`, `GET /api/v1/jobs/{id}`, `PATCH /api/v1/jobs/{id}`, `DELETE /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/start`, `POST /api/v1/jobs/{id}/pause`, `POST /api/v1/jobs/{id}/resume`, `POST /api/v1/jobs/{id}/cancel`, `POST /api/v1/jobs/{id}/reopen`, `GET /api/v1/jobs/{id}/progress`.
- **Assets:** `GET /api/v1/jobs/{job_id}/assets`, `GET /api/v1/assets/{id}`, `GET /api/v1/assets/{id}/file`, `GET /api/v1/assets/{id}/thumbnail`, `DELETE /api/v1/assets/{id}`.
- **Credentials:** `GET /api/v1/credentials`, `POST /api/v1/credentials`, `PATCH /api/v1/credentials/{id}`, `DELETE /api/v1/credentials/{id}`.
- **Sources:** `GET /api/v1/sources`.
- **Stats:** `GET /api/v1/stats/overview`.
- **Exports:** `POST /api/v1/exports/jobs/{job_id}/export`, `GET /api/v1/exports/{id}`, `GET /api/v1/exports/{id}/download`.
- **NAS Config & Transfer:** `GET /api/v1/nas/status`, `GET /api/v1/nas/config`, `PUT /api/v1/nas/config`, `DELETE /api/v1/nas/config`, `POST /api/v1/nas/test`, `POST /api/v1/nas/transfer`, `GET /api/v1/nas/folders`, `POST /api/v1/nas/verify-folder`.
- **WebSockets:** `/api/ws/jobs/{job_id}/progress`.

---

## 4. Conflict & Difference Analysis

### 4.1 Python Version Discrepancy
- **Application A:** Uses `python:3.12-slim` in `admin-web/Dockerfile`.
- **Application B:** Uses `python:3.13-slim` in `docker/Dockerfile.api` and `Dockerfile.worker`, and pins `requires-python = ">=3.13,<3.14"` in `pyproject.toml`.
- **Resolution:** Standardize on **Python 3.13** across the entire unified platform. All libraries used by Application A (`fastapi`, `sqlalchemy`, `pydantic`, `argon2-cffi`, `pyjwt`, `psycopg`) run reliably on Python 3.13.

### 4.2 Database Entity & Primary Key Conflict
- **Application A:** Auto-incrementing 64-bit integer (`BigInteger`) primary keys on tables `users`, `datasets`, `dataset_files`, `assignments`, etc.
- **Application B:** Random 128-bit `UUIDv4` primary keys on tables `jobs`, `assets`, `image_batches`, `candidate_reservations`, etc.
- **Resolution:** Do **NOT** convert or rewrite primary keys. Enforce **Multi-Schema Partitioning** inside database `unified_platform`:
  - `curation.*` (All Application B tables with UUID PKs)
  - `annotation.*` (All Application A tables with BigInteger PKs)
  - Link them via `annotation.dataset_sources` (`dataset_id` BigInt FK -> `job_id` UUID FK).

### 4.3 Background Worker Models
- **Application A:** Polling loop querying PostgreSQL table `sync_jobs` with `SELECT ... FOR UPDATE SKIP LOCKED` and executing Rclone transfers.
- **Application B:** Distributed Celery cluster querying Redis 7 queues (`discovery`, `download`, `standardize`, `filtering`, `cleanup`, `orchestration`, `export`).
- **Resolution for Phase 1:** Keep both worker systems operational as discrete services: Celery handles high-throughput scraping and GPU filtering; `sync_worker` handles Rclone dataset scans and workspace staging. Both point to the single unified database and single Redis.

### 4.4 Port Allocations on Host Server
- Prior to merge, both applications used port-shifted bindings:
  - PostgreSQL: App A bound `54321`, App B bound `5437` (or `5436`).
  - Web Server: App A bound `8080`, App B bound `8011` (or `8010`).
  - Frontend: App B bound `3002` (or `3001`).
  - Flower: App B bound `5556` (or `5555`).
  - Redis: App B bound `6380` (or `6378`).
- **Unified Standard:**
  - Nginx Gateway: Single host entry on port `80` (and `8080` routed to Nginx for desktop app compatibility).
  - Internal Docker services: PostgreSQL (`5432`), Redis (`6379`), FastAPI (`8000`), Flower (`5555`), Frontend (`80`).

---

## 5. Confirmed Bugs & Technical Debt in Source Code

1. **Insecure Wildcard CORS in App A:** `controller/app/main.py:32-37` sets `allow_origin_regex=r".*"` with `allow_credentials=True`. This allows unauthorized origins to make credentialed requests. Must be replaced with explicit origin validation.
2. **Hardcoded Insecure Secrets in App A Config:** `controller/app/config.py:10,18` falls back to `"insecure-dev-secret-key-change-in-production"` and `"annotation_pass"`. Must require explicit production `.env` settings.
3. **No Authentication in App B:** All routes in `data_sourcing_automation/app/api/v1/` are completely unauthenticated when an API key is not enforced. Must be protected by unified JWT/RBAC.
4. **Discrepancy in Port Documentation:** `data_sourcing_automation/README.md` documents ports 5436, 8010, 6378, 3001, but `docker-compose.yml` bound 5437, 8011, 6380, 3002.
5. **Committed Secrets & Stray Backup Files:**
   - `admin-web/.env` and `admin-web/secrets/rclone.conf` were committed in source.
   - `local-app/.app_credentials.json` and `state/agent_token.json` exist.
   - Multiple `.bak_*` files (`transfer.py.bak_*`, `docker-compose.yml.bak.*`) exist in active directories.
   - Must be excluded via `.gitignore` and clean `.env.example` templates provided.
