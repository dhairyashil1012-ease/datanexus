# 4. Deployment, Security, Reliability & Testing

## 4.1 Docker & Deployment Architecture (`docker-compose.yml`)

The platform runs as **9 orchestrated services** on bridge network `unified_net` (`worker-gpu` is behind `profiles: ["gpu"]`):

| Service | Container Name | Command / Role | Ports (Host -> Container) |
|---|---|---|---|
| `db` | `unified_db` | `postgres:16-alpine` | `5436 -> 5432` |
| `redis` | `unified_redis` | `redis:7-alpine` (`--port 6378`) | `6378 -> 6378` |
| `api` | `unified_api` | `alembic upgrade head` -> `create-admin` -> `uvicorn app.main:app` | `8000` (internal) |
| `worker-io` | `unified_worker_io` | Celery worker (`-Q discovery,download,standardize,cleanup,orchestration,export -c 4`) | — |
| `worker-gpu` | `unified_worker_gpu` | Celery worker (`-Q filtering -c 1`, NVIDIA GPU reservation, `profiles: ["gpu"]`) | — |
| `beat` | `unified_beat` | Celery Beat scheduler (`watchdog-scan`, `scan-schedules`, `purge-orphan-work-dirs`, `batch-lifecycle-reconcile`) | — |
| `sync-worker` | `unified_sync_worker` | `python -m app.workers.sync_worker.worker` | — |
| `flower` | `unified_flower` | Celery Flower (`--port=5555 --url_prefix=flower`) | `5555 -> 5555` |
| `nginx` | `unified_gateway` | Serves `frontend/dist` + proxies `/api`, `/ws`, `/flower`, `/health` | `8082->80`, `8083->8080`, `8084->8081` |

### Startup Commands
- **Full Docker stack:** `./scripts/start.sh` (builds `frontend/dist` if missing, runs `docker compose up -d --build`, waits on `scripts/health.sh`).
- **With GPU worker:** `docker compose --profile gpu up -d --build`.
- **Stop stack:** `./scripts/stop.sh`.
- **Local development (without Docker):**
  - Backend: `cd backend && uv run uvicorn app.main:app --reload --port 8000`
  - Frontend: `cd frontend && npm run dev` (Vite dev server)
  - Note: Local dev still requires PostgreSQL (port `5436`) and Redis (port `6378`), typically via `docker compose up -d db redis`.

---

## 4.2 Security Architecture

1. **Password Hashing (`backend/app/core/security.py`):** Argon2id (`time_cost=2`, `memory_cost=65536`, `parallelism=2`).
2. **Session & Token Auth (`backend/app/core/permissions.py`):**
   - Accepts Bearer JWT, `nas_session` HttpOnly cookie, `?token=` (for WebSockets), or `X-API-Key`.
   - Cookie-based `POST`/`PUT`/`PATCH`/`DELETE` requests enforce double-submit CSRF validation (`nas_csrf` cookie == `X-CSRF-Token` header).
3. **Rate Limiting (`backend/app/core/rate_limit.py`):** Redis-backed login throttling (5 attempts per 300s per client IP).
4. **Credential Encryption (`CredentialCipher`):** Fernet symmetric encryption for third-party API keys stored in `curation.credentials`.
5. **Audit Logging:** Auth events (`LOGIN_SUCCESS`, `LOGIN_FAILED`, `LOGOUT`, `PASSWORD_CHANGED`), user management, and handoffs are persisted to `annotation.audit_events`.

---

## 4.3 Confirmed Issues, Risks & Technical Debt

### Confirmed Issues in Repository
1. **Port mismatch between `docker-compose.yml` and `scripts/health.sh` / `README.md`:**
   - `docker-compose.yml` maps Nginx to host ports `8082:80`, `8083:8080`, `8084:8081`.
   - `scripts/health.sh` line 16 polls `http://localhost:8080/health`, which fails if nothing else is listening on `8080`.
2. **Duplicate fields in `backend/app/core/config.py`:**
   - `nas_root`, `work_root`, `nas_cache_max_gb`, `nas_sftp_max_concurrency`, `nas_sftp_upload_pacing_s`, `nas_offload_cooldown_s`, and `nas_log_file` are defined twice in `Settings` (lines 59–65 and lines 143–149).
3. **Insecure default keys in `config.py` & `docker-compose.yml`:**
   - `app_secret_key` defaults to `"insecure-dev-secret-key-change-in-production"` in `config.py` and `"unified-vision-platform-production-key-928471"` in `docker-compose.yml`.
   - `credential_encryption_key` has a hardcoded fallback in `config.py:56`.
   - `api` container seeds `admin` / `AdminSecret123!` on every startup (`docker-compose.yml:52`).
4. **Legacy API-key fallback maps to `SUPER_ADMIN` (`permissions.py:46-53`):**
   - Any request presenting `X-API-Key: dev-local-key` (the default in `config.py:55`) without a JWT resolves to the first active `SUPER_ADMIN` user in the DB. If `API_KEYS` is not overridden in production, this is a critical privilege escalation risk.
5. **Unauthenticated Flower dashboard:** `flower` on port `5555` has no authentication configured.
6. **`/ready` endpoint (`app/main.py:120-132`) only checks Redis:** It does not verify PostgreSQL connectivity.
7. **Legacy code still present:** `app/annotation/main.py`, `app/annotation/routers/dashboard.py`, `app/annotation/templates/`, `app/curation/main.py`, `app/curation/core/config.py`, plus root `admin-web/`, `data_sourcing_automation/`, and `desktop-app/`.

---

## 4.4 Testing Strategy (`backend/tests/` & `frontend/`)

### Backend Tests (`backend/tests/`)
Run with: `cd backend && uv run pytest tests/ -v` (requires PostgreSQL at `localhost:5436/unified_platform` and Redis at `localhost:6378` unless `TEST_DATABASE_URL` is overridden).

| Test File | Scope |
|---|---|
| `test_auth_rbac.py` | Argon2id hashing, JWT lifecycle, login rate limiting, CSRF, RBAC role isolation, `cli.py` |
| `test_project_management.py` | Project CRUD, statistics, jobs, datasets, predictions, reviews, versions, export |
| `test_handoff.py` | Curation-to-annotation handoff idempotency, `DatasetSource` creation, RBAC |
| `test_desktop_compat.py` | Desktop compatibility routes (`/api/v1/*`) |
| `test_workers.py` | Celery task routing, `NasWriterLock`, `sync_worker` `SKIP LOCKED` claiming |
| `test_live_desktop_stack.py` | End-to-end integration against a running stack |

*Note:* Frontend has `vitest`, `@testing-library/react`, `msw`, and `playwright` configured in `frontend/package.json` (`src/test/setup.ts`).

---

## 4.5 Glossary of Technical Terms

- **Argon2id:** Memory-hard password hashing algorithm resistant to GPU/ASIC cracking.
- **Celery Chord:** A Celery workflow primitive that runs a group of tasks in parallel (fan-out) and triggers a single callback task once all finish (fan-in).
- **CSRF Double-Submit Cookie:** Security pattern where the server sets a readable cookie (`nas_csrf`) and requires the client to echo it in a custom header (`X-CSRF-Token`) on state-changing requests.
- **`FOR UPDATE SKIP LOCKED`:** PostgreSQL row-level locking clause that lets multiple workers claim distinct rows concurrently without blocking each other.
- **Lease Generation (`lease_generation`):** Monotonically increasing version number on an `Assignment` used to reject stale submissions after reassignment.
- **pHash (Perceptual Hash):** Fingerprint of an image's visual structure used to detect near-duplicate images even after resizing or re-encoding.
- **SAM 3.1 (Segment Anything Model 3):** Meta's vision foundation model used here for concept-prompted auto-annotation.
