# 06: Infrastructure, Dependencies & Conflict Analysis

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Architect:** Senior Software Architect & Systems Infrastructure Architect  
**Scope:** Host Infrastructure, Docker Topologies, Ports, Networking, and Resource Conflict Analysis

---

## 1. Current Infrastructure Topologies

### 1.1 Application A (`admin-web`) Service Matrix

| Service | Container Name | Image / Base | Internal Port | Host Port Binding | Protocol | Volume Mounts |
|---|---|---|---|---|---|---|
| `postgres` | `annotation_postgres` | `postgres:16-alpine` | `5432` | `127.0.0.1:54321:5432` | TCP | `postgres_data:/var/lib/postgresql/data` |
| `migrate` | `annotation_migrate` | Custom Dockerfile (`Dockerfile`) | Ephemeral | None | — | `./alembic:/app/alembic` |
| `controller` | `annotation_controller`| Custom Dockerfile (`Dockerfile`) | `8000` | `0.0.0.0:8080:8000` (configurable via `CONTROLLER_PORT`) | HTTP | `./secrets:/secrets`, `./controller:/app/controller`, `./sync_worker:/app/sync_worker`, `./scripts:/app/scripts`, `/srv/annotation-cache:/var/cache/annotation` |
| `sync_worker` | `annotation_sync_worker`| Custom Dockerfile (`Dockerfile`) | None | None | — | Same volumes as controller |

- **Docker Compose Project Name:** `nas_dataannotation_workspace_fix`
- **Network:** `backend_net` (Bridge driver, internal=false)

### 1.2 Application B (`data_sourcing_automation`) Service Matrix

| Service | Container Name | Image / Base | Internal Port | Host Port Binding | Protocol | Volume Mounts & Resources |
|---|---|---|---|---|---|---|
| `postgres` | `unified-postgres` | `postgres:16-alpine` | `5432` | `0.0.0.0:5437:5432` | TCP | `postgres_data:/var/lib/postgresql/data` |
| `redis` | `unified-redis` | `redis:7-alpine` | `6379` | `0.0.0.0:6380:6379` | TCP | None (in-memory broker) |
| `api` | `unified-api` | `unified_platform-api:latest` (`docker/Dockerfile.api`) | `8000` | `0.0.0.0:8011:8000` | HTTP / WS | `./app:/srv/app`, `./sam3:/srv/sam3`, `./nas_data:/nas`, `./work_data:/work`, `./logs:/srv/logs`, `model_cache:/root/.cache` |
| `worker` | `unified-worker` | `unified_platform-worker:latest` (`docker/Dockerfile.worker`) | None | None | Celery IO | Same volumes as API; Concurrency: 8 |
| `worker-gpu` | `unified-worker-gpu` | `unified_platform-worker-gpu:latest` (`docker/Dockerfile.worker`) | None | None | Celery GPU | Same volumes + model_cache; Concurrency: 1; **GPU Device: NVIDIA RTX A4000** |
| `beat` | `unified-beat` | `unified_platform-beat:latest` (`docker/Dockerfile.worker`) | None | None | Celery Beat | Same volumes as API |
| `flower` | `unified-flower` | `unified_platform-flower:latest` (`docker/Dockerfile.worker`) | `5555` | `0.0.0.0:5556:5555` | HTTP | None |
| `frontend` | `unified-frontend` | `unified_platform-frontend:latest` (`docker/Dockerfile.frontend`) | `80` | `0.0.0.0:3002:80` | HTTP | `./frontend/dist:/usr/share/nginx/html:ro` |

- **Docker Compose Project Name:** `unified_platform`
- **Network:** Default bridge network created by Docker Compose

---

## 2. Port Allocation & Collision Matrix

When running both applications simultaneously on the same host machine (`easemyai` Linux server), the active port bindings are:

| Port Role / Protocol | Application A Host Port | Application B Host Port | Default / Conflicting Port | Collision Status | Resolution in Unified Stack |
|---|---|---|---|---|---|
| **PostgreSQL Database** | `54321` (bound to 127.0.0.1) | `5437` (bound to 0.0.0.0) | `5432` / `5436` | **No Collision (Port-shifted)** | Consolidate to single PostgreSQL 16 container on port `5436` with dual schemas. |
| **API Web Server** | `8080` (FastAPI controller) | `8011` (FastAPI backend) | `8000` / `8010` | **No Collision (Port-shifted)** | Route both behind unified Nginx reverse proxy on port `8000`. |
| **Frontend UI** | Rendered via `8080` (SSR) | `3002` (Nginx static SPA) | `3001` / `80` | **No Collision (Port-shifted)** | Serve unified React SPA on port `3000` / `80` via reverse proxy. |
| **Redis Broker** | None | `6380` (bound to 0.0.0.0) | `6379` / `6378` | **No Collision** | Keep Redis 7 container on port `6379` internal / `6379` host. |
| **Celery Flower** | None | `5556` (bound to 0.0.0.0) | `5555` | **No Collision** | Keep Flower on host port `5555`. |

> [!NOTE]
> While neither application currently experiences port collisions due to past port-shifting efforts (e.g. 54321 vs 5437, 8080 vs 8011), running two duplicate PostgreSQL databases and two separate web servers consumes unnecessary RAM, file descriptors, and CPU cycles.

---

## 3. Dependency Audit & Compatibility Analysis

### 3.1 Python Runtime & Packaging

| Package / Tool | Application A | Application B | Conflict Severity | Mitigation Strategy |
|---|---|---|---|---|
| **Python Version** | Python 3.11 / 3.12 | Python 3.11 / 3.12 | **Low** (Compatible) | Standardize on Python 3.11 for CUDA 12 / PyTorch stability. |
| **Package Manager** | `pip` (`requirements.txt`) | `uv` (`pyproject.toml` + `uv.lock`) | **Medium** (Tooling split) | Adopt `uv` for the unified project. It manages locks, virtualenvs, and resolves pip dependencies 10x faster. |
| **FastAPI** | `>=0.115.0` | `0.115.0+` (FastAPI 0.1.0 in metadata) | **Low** (Fully Compatible) | Both run modern FastAPI with starlette async routing. |
| **Pydantic** | `>=2.8.0` (Pydantic v2) | `>=2.8.0` + `pydantic-settings` | **Low** (Fully Compatible) | Standardize on Pydantic v2 `BaseModel` and `pydantic-settings.BaseSettings`. |
| **SQLAlchemy** | `>=2.0.30` | `>=2.0.36` | **Low** (Fully Compatible) | Both use SQLAlchemy 2.0 `DeclarativeBase` with typed `Mapped` columns. |
| **PostgreSQL Driver** | `psycopg2-binary` + `psycopg[binary]>=3.2.0` | `psycopg[binary]>=3.2.0` (`postgresql+psycopg://`) | **Low** (Fully Compatible) | Standardize on `psycopg3` (`psycopg[binary]>=3.2.0`) across all connections. |
| **Password Hashing**| `argon2-cffi>=23.1.0` | None (Static API keys) | **None** | Adopt `argon2-cffi` from App A for unified user authentication. |
| **JWT Library** | `pyjwt>=2.8.0` | None | **None** | Adopt `pyjwt` from App A for unified session tokens. |
| **Async Task Engine**| Custom SQL polling (`sync_jobs`) | `celery>=5.4.0` | **Architectural Divergence** | Migrate App A's `sync_jobs` tasks into dedicated Celery queues (`annotation_io`). |
| **Machine Learning**| None | `torch`, `torchvision`, `ultralytics`, `transformers`, `clip`, `sam3` | **High Host Impact** | Isolate ML dependencies to the GPU worker container; API and IO workers stay lightweight. |

---

## 4. Environment Variables Inventory & Collisions

### 4.1 Comparative Variable Naming
Both projects configure runtime parameters via `.env` files in their respective roots. Several critical keys collide in name but have different structural meanings:

| Variable Key | Application A Meaning | Application B Meaning | Potential Conflict & Unified Resolution |
|---|---|---|---|
| `DATABASE_URL` | `postgresql://user:pass@host:54321/annotation_db` | `postgresql+psycopg://postgres:postgres@host:5437/data_automation` | **Collides:** In a unified stack, points to `postgresql+psycopg://postgres:***@postgres:5432/unified_platform`. |
| `POSTGRES_PORT`| Defaults to `5432` / host `54321` | Defaults to `5436` / host `5437` | **Collides:** Standardize on internal `5432`, external `5436`. |
| `POSTGRES_DB` | `annotation_db` | `data_automation` | **Collides:** Standardize on `unified_platform`. |
| `NAS_ROOT` | Derived from `DATASET_ROOT` | `/nas` mount (or `./nas_data`) | **Collides:** Unify to `/nas` container mount, mapped to physical host NAS. |
| `API_PORT` | `CONTROLLER_PORT=8080` | `API_PORT=8010` / host `8011` | **Collides:** Unify backend API to `8010`. |
| `PUBLIC_BASE_URL`| `http://localhost:8000` | N/A (Frontend Vite proxy) | Unify to single domain / origin entry point. |
| `APP_SECRET_KEY` | HS256 JWT signing key | N/A (Uses `API_KEYS`) | Retain for unified JWT issuance. |

---

## 5. Host Hardware & Shared Resource Constraints

The host machine is an enterprise Linux workstation with an **NVIDIA RTX A4000 GPU (16 GB GDDR6 VRAM)**, 64 logical CPU threads, and shared NVMe SSD storage. Running both platforms simultaneously introduces four key physical bottlenecks:

### 5.1 GPU VRAM Starvation
- **Constraint:** The RTX A4000 has 16,384 MiB of physical VRAM.
- **App B Consumption:**
  - SmolVLM: ~2.5 GB VRAM
  - YOLO-World: ~1.8 GB VRAM
  - CLIP ViT-B/32: ~1.2 GB VRAM
  - SAM3 Engine: ~3.5 GB VRAM
  - Total Peak Filtering Allocation: ~9.0 GB VRAM.
- **Safety Control in App B:** `TORCH_CUDA_MEMORY_FRACTION = "0.55"` (allocates at most 8.8 GB).
- **Risk:** If a future pre-annotation worker (running SAM3 for App A annotators) is spawned without coordination, the two workers will collide and trigger CUDA OOM.
- **Rule:** All GPU inference must be serialized through the single Celery GPU queue (`filtering`).

### 5.2 CPU Thread Saturation
- **Issue:** By default, PyTorch and OpenBLAS inspect host CPU cores (64 cores) and spawn 64 threads per worker process.
- **Impact:** App B's Celery worker pool (8 processes) would spawn `8 * 64 = 512` active OS threads, causing catastrophic CPU context switching and stalling the FastAPI web controller.
- **Enforced Fix in Code:** App B explicitly injects `TORCH_NUM_THREADS = "2"` in `app/tasks/celery_app.py:_cap_torch_threads()`. This configuration MUST be preserved in the unified system.

### 5.3 Local NVMe SSD Disk Space
- **App B Staging:** Stores multi-gigabyte candidate batches at `/work/staging/` before promotion.
- **App A Caching:** Caches downloaded dataset images at `/var/cache/annotation/` (`/srv/annotation-cache`).
- **Disk Saturation Risk:** If both applications stage dozens of concurrent batches on the local NVMe drive, the disk could fill to 100%, causing database write freezes.
- **Enforced Fix:** Both applications have disk limiters:
  - App A: `STAGING_MAX_DISK_PERCENT = 90`
  - App B: Bounded candidate reservations (max 2,400 active items across the cluster) and immediate unlink of local staging files upon verified NAS offload.

### 5.4 NAS Network & SFTP Concurrency
- **App A:** Uses Rclone with `RCLONE_SFTP_CONCURRENCY = 2` and `RCLONE_BANDWIDTH = 25M`.
- **App B:** Uses Paramiko SFTP with `NasWriterLock` (global concurrency = 1) and pacing delay `nas_sftp_upload_pacing_s = 0.2s`.
- **Risk:** Remote NAS appliances (especially embedded Synology, QNAP, or consumer TrueNAS servers) crash when flooded with simultaneous SFTP connections.
- **Unified Rule:** All NAS writes (both curation batch offloading and annotation uploads) must route through the unified `NasWriter` distributed lock or Rclone bandwidth limiter.
