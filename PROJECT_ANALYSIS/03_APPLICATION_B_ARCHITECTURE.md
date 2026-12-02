# 03: Application B – Architecture Analysis (Data Automation Platform V3)

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Application Directory:** `/home/easemyai/Testing/unified_platform/data_sourcing_automation`  
**Application Name:** Data Automation Platform V3 (`data_sourcing_automation`)

---

## 1. Application Overview & Entry Points

The Data Automation Platform V3 is a high-throughput, distributed data collection, filtering, deduplication, and dataset management system. It autonomously discovers media across 12+ heterogeneous sources (Roboflow, Kaggle, COCO, OpenImages, YouTube, Web, etc.), stages candidate files, executes hardware-accelerated multimodal relevance filtering (SmolVLM, YOLO-World, CLIP, SAM3), performs perceptual and semantic deduplication, and commits verified datasets to remote NAS storage via transactional, checksummed SFTP pipelines.

### 1.1 Application Entry Points

1. **FastAPI Backend & WebSocket Gateway:**
   - **File:** `app/main.py`
   - **Invocation:** `uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port 8000` (executed in Docker container `unified-api`).
   - **Initialization Flow:** Configures structured JSON logging, imports discovery task modules to register source discovery hooks, applies CORS middleware, mounts REST routes (`/api/v1/jobs`, `/assets`, `/credentials`, `/sources`, `/stats`, `/exports`, `/nas`), and registers the WebSocket route (`/api/ws/jobs/{job_id}/progress`).

2. **Celery IO Worker (High-Concurrency Networking & Staging):**
   - **File:** `app/tasks/celery_app.py`
   - **Invocation:** `uv run --no-sync celery -A app.tasks.celery_app worker --loglevel=info --concurrency=8 -Q discovery,download,standardize,cleanup,orchestration,export` (executed in container `unified-worker`).
   - **Operation:** Executes network-heavy tasks: source querying, downloading candidate media to SSD staging, resizing/standardizing images, packaging dataset exports, and offloading to NAS.

3. **Celery GPU Worker (CUDA Hardware-Accelerated Filtering):**
   - **File:** `app/tasks/celery_app.py`
   - **Invocation:** `uv run --no-sync celery -A app.tasks.celery_app worker --loglevel=info --concurrency=1 -Q filtering` (executed in container `unified-worker-gpu`).
   - **Hardware Binding:** Pinned to host NVIDIA RTX A4000 GPU via Docker `deploy.resources.reservations.devices`. Limits VRAM allocation via `TORCH_CUDA_MEMORY_FRACTION=0.55` and caps CPU threads via `TORCH_NUM_THREADS=2`.
   - **Operation:** Evaluates images using SmolVLM, runs zero-shot object bounding-box detection with YOLO-World, generates visual embeddings with CLIP, and evaluates segmentation masks with SAM3.

4. **Celery Beat (Periodic Scheduler & Watchdog):**
   - **File:** `app/tasks/celery_app.py`
   - **Invocation:** `uv run --no-sync celery -A app.tasks.celery_app beat --loglevel=info` (executed in container `unified-beat`).
   - **Operation:** Schedules cron-based recurring ingestion jobs, runs periodic watchdog scans to revive stalled tasks, sweeps unoffloaded assets, and performs storage garbage collection.

5. **Flower Task Dashboard:**
   - **Invocation:** `uv run --no-sync celery -A app.tasks.celery_app flower --port=5555` (executed in container `unified-flower`, exposed on host port 5556).

6. **Frontend Single Page Application (SPA):**
   - **Files:** `frontend/src/main.tsx`, `frontend/src/router.tsx`, `docker/nginx.frontend.conf`
   - **Runtime:** Built via Vite (`npm run build`), served as static assets through Nginx 1.25 Alpine (container `unified-frontend`, exposed on host port 3002).

---

## 2. Frontend Architecture (React 19 SPA)

The frontend is a modern, responsive Single Page Application built with **React 19, TypeScript, Vite, Tailwind CSS v4, and Radix UI primitives**.

```
data_sourcing_automation/frontend/src/
├── main.tsx                         # React 19 root entry with QueryClientProvider & Toaster
├── router.tsx                       # React Router v7 route definitions
├── api/                             # Type-safe REST client modules (Axios / Fetch)
│   ├── client.ts                    # Base HTTP client with API key interceptor
│   ├── jobs.ts                      # Job creation, control, and listing APIs
│   ├── assets.ts                    # Asset exploration and thumbnail endpoints
│   ├── credentials.ts               # Third-party API token management
│   ├── exports.ts                   # Archive export creation & download
│   ├── nas.ts                       # NAS configuration & connectivity testing
│   ├── sources.ts                   # Source catalog & parameter schemas
│   └── stats.ts                     # System-wide metrics & counters
├── components/
│   ├── layout/                      # AppShell, Topbar, Sidebar, ErrorBoundary
│   ├── ui/                          # 17 Radix UI / Tailwind component wrappers
│   ├── jobs/                        # JobCreateForm, SourcePicker, SourceConfigFields (12 sources)
│   ├── assets/                      # AssetGrid, AssetCard, AssetDetailDialog, FilterBar
│   ├── credentials/                 # CredentialList, CredentialFormDialog
│   ├── exports/                     # ExportStatusPanel, ExportTriggerDialog
│   └── nas/                         # NasConfigForm, NasTestConnectionTab, StatusPills
├── hooks/                           # 26 Custom React Query & WebSocket hooks
│   ├── useJobProgressSocket.ts      # Native WebSocket hook with auto-reconnection
│   ├── useJobs.ts                   # React Query infinite & paginated job queries
│   ├── useJobControl.ts             # Mutations for start, pause, resume, cancel, reopen
│   └── useNasStatus.ts              # Periodic polling hook for NAS health
└── pages/
    ├── DashboardPage.tsx            # High-level overview KPIs and active pipeline graphs
    ├── JobsPage.tsx                 # Searchable, filterable list of all sourcing jobs
    ├── JobCreatePage.tsx            # Multi-source job wizard with query expansion
    ├── JobDetailPage.tsx            # Live progress bar, source breakdown table, event logs
    ├── JobAssetsPage.tsx            # Infinite-scroll asset gallery with filter & inspection
    ├── NasPage.tsx                  # Remote storage configuration & diagnostic ping
    ├── CredentialsPage.tsx          # Manage API keys for Kaggle, Roboflow, YouTube, etc.
    └── NotFoundPage.tsx             # 404 handler
```

### 2.1 State Management & Data Fetching
- **Server State:** Managed entirely through **TanStack React Query v5** (`@tanstack/react-query`). Query caching, background refetching, and optimistic updates eliminate the need for Redux or Zustand.
- **Real-Time Progress Streaming:** The `useJobProgressSocket` hook connects directly to `ws://host:8010/api/ws/jobs/{job_id}/progress`. Incoming messages dispatch cache invalidations to `queryClient.setQueryData`, causing UI progress bars and counters to update with zero visible latency.
- **Form Management:** Implemented via `react-hook-form` with `@hookform/resolvers` and strict `zod` schema validation (`components/jobs/jobCreateSchema.ts`, `components/nas/nasConfigSchema.ts`).

---

## 3. Backend Architecture & Domain Modeling

The backend follows a strictly layered **Domain-Driven Design (DDD)** pattern:

```
app/
├── api/             # HTTP & WebSocket routing layer (FastAPI)
├── services/        # Application services & business logic orchestrators
├── domain/          # Finite State Machines (FSM), domain invariants, validation rules
├── db/              # Persistence layer (Repositories, SQLAlchemy Models, Alembic)
├── filtering/       # Multimodal AI inference (SmolVLM, YOLO-World, CLIP, SAM3, pHash)
├── connectors/      # Outbound API clients for external datasets & NAS protocols
├── storage/         # Local staging filesystem management & NAS atomic transfer engine
└── tasks/           # Celery distributed task definitions & scheduling hooks
```

### 3.1 Domain State Machines (`app/domain/`)
Application B prevents invalid workflow transitions through three deterministic finite state machines:
1. **`JobStateMachine` (`state_machine.py`)**:
   - Legal Transitions:
     - `DRAFT` -> `SCHEDULED` | `DISCOVERING`
     - `SCHEDULED` -> `DISCOVERING`
     - `DISCOVERING` -> `RUNNING` | `PAUSED` | `CANCELLED` | `FAILED`
     - `RUNNING` -> `PAUSED` | `COMPLETED` | `CANCELLED` | `FAILED`
     - `PAUSED` -> `RUNNING` | `CANCELLED`
     - `COMPLETED` / `CANCELLED` / `FAILED` -> `DISCOVERING` (via `reopen`)
2. **`BatchStateMachine` (`batch_state_machine.py`)**:
   - Controls lifecycle of an image batch (target 600 images) through `ACQUIRING` -> `FILTERING` -> `OFFLOADING` -> `COMPLETED` | `FAILED`.
3. **`AssetStateMachine` (`asset_state_machine.py`)**:
   - Manages individual asset states: `DRAFT` -> `CANDIDATE` -> `ACCEPTED` | `REJECTED` | `DUPLICATE` | `ERROR` -> `OFFLOADED`.

### 3.2 REST API Endpoints Reference

| Method | Endpoint Path | Function | Auth | Description |
|---|---|---|---|---|
| **GET** | `/healthz`, `/api/v1/health` | `health()` | Public | Basic process liveness probe. |
| **GET** | `/readyz` | `readyz()` | Public | Validates both PostgreSQL and Redis connectivity. |
| **GET** | `/api/v1/jobs` | `list_jobs()` | API Key | Returns paginated list of jobs with status, counters, and metadata. |
| **POST** | `/api/v1/jobs` | `create_job()` | API Key | Creates new ingestion job with query, sources, targets, and filter config. |
| **GET** | `/api/v1/jobs/{job_id}` | `get_job()` | API Key | Retrieves detailed job configuration, source tasks, and batch list. |
| **PATCH** | `/api/v1/jobs/{job_id}` | `update_job()` | API Key | Updates job parameters (e.g. deadline, name, schedule cron). |
| **DELETE**| `/api/v1/jobs/{job_id}` | `delete_job()` | API Key | Deletes job record, cascades source tasks, and purges local staging. |
| **POST** | `/api/v1/jobs/{job_id}/start` | `start_job()` | API Key | Triggers job transition to `DISCOVERING` and dispatches Celery discovery. |
| **POST** | `/api/v1/jobs/{job_id}/pause` | `pause_job()` | API Key | Pauses running job and suspends Celery task dispatch. |
| **POST** | `/api/v1/jobs/{job_id}/resume` | `resume_job()` | API Key | Resumes paused job from saved checkpoints. |
| **POST** | `/api/v1/jobs/{job_id}/cancel` | `cancel_job()` | API Key | Halts execution, revokes pending tasks, and marks job `CANCELLED`. |
| **POST** | `/api/v1/jobs/{job_id}/reopen` | `reopen_job()` | API Key | Reopens terminal job to fetch additional images or top up target count. |
| **GET** | `/api/v1/jobs/{job_id}/progress` | `get_job_progress()` | API Key | Returns detailed progress snapshot (accepted, rejected, offloaded counts). |
| **GET** | `/api/v1/jobs/{job_id}/assets` | `list_assets()` | API Key | Query assets belonging to a job with filtering by status and source. |
| **GET** | `/api/v1/assets/{asset_id}` | `get_asset()` | API Key | Retrieves single asset metadata (dimensions, hash, confidence, embedding). |
| **GET** | `/api/v1/assets/{asset_id}/file` | `get_asset_file()` | API Key | Streams original full-resolution image from SSD staging or NAS cache. |
| **GET** | `/api/v1/assets/{asset_id}/thumbnail` | `get_asset_thumbnail()` | API Key | Generates and streams 256px web thumbnail. |
| **DELETE**| `/api/v1/assets/{asset_id}` | `delete_asset()` | API Key | Deletes asset record and purges remote NAS file. |
| **GET** | `/api/v1/credentials` | `list_credentials()` | API Key | Lists stored API keys for external data sources (secrets redacted). |
| **POST** | `/api/v1/credentials` | `create_credential()` | API Key | Stores encrypted third-party credentials (Kaggle key, Roboflow token). |
| **PATCH** | `/api/v1/credentials/{id}` | `update_credential()` | API Key | Updates existing stored credential. |
| **DELETE**| `/api/v1/credentials/{id}` | `delete_credential()` | API Key | Revokes stored credential. |
| **GET** | `/api/v1/sources` | `list_sources()` | API Key | Returns all 12 available connectors with configuration parameter schemas. |
| **GET** | `/api/v1/stats/overview` | `overview()` | API Key | System-wide statistics: total assets, disk utilization, GPU throughput. |
| **POST** | `/api/v1/exports/jobs/{job_id}/export` | `create_export()` | API Key | Initiates async packaging of job assets into a downloadable archive. |
| **GET** | `/api/v1/exports/{export_id}` | `get_export()` | API Key | Checks status and progress of an export packaging job. |
| **GET** | `/api/v1/exports/{export_id}/download` | `download_export()` | API Key | Downloads generated ZIP/TAR archive. |
| **GET** | `/api/v1/nas/status` | `get_nas_status()` | API Key | Checks NAS connectivity, mount status, free space, and latency. |
| **GET** | `/api/v1/nas/config` | `get_nas_config()` | API Key | Retrieves active NAS connection configuration (SFTP/SMB/NFS). |
| **PUT** | `/api/v1/nas/config` | `save_nas_config()` | API Key | Saves or updates singleton NAS configuration record in DB. |
| **DELETE**| `/api/v1/nas/config` | `delete_nas_config()` | API Key | Resets NAS configuration. |
| **POST** | `/api/v1/nas/test` | `test_nas_connection()`| API Key | Runs end-to-end handshake test against configured NAS server. |
| **POST** | `/api/v1/nas/transfer` | `transfer_nas_images()` | API Key | Manually triggers offload batch for staging files. |
| **GET** | `/api/v1/nas/folders` | `list_nas_folders()` | API Key | Explores directory structure on remote NAS. |
| **POST** | `/api/v1/nas/verify-folder` | `verify_nas_folder()` | API Key | Verifies checksums of all remote files in a specified folder. |
| **WS** | `/api/ws/jobs/{job_id}/progress` | `job_progress_ws()` | Public/Key | Real-time WebSocket channel streaming JSON progress events. |

---

## 4. Database Architecture & Schema

Application B stores its operational state in PostgreSQL 16 (default database: `data_automation`, host port: `5437`). All tables use **UUIDv4 primary keys**, timestamps with time zones (`TIMESTAMPTZ`), and PostgreSQL `JSONB` columns for unstructured configurations.

### 4.1 Database Models (10 Entities)

```mermaid
erDiagram
    jobs ||--o{ job_source_tasks : "spawns"
    jobs ||--o{ image_batches : "partitions_into"
    jobs ||--o{ candidate_windows : "schedules"
    jobs ||--o{ assets : "produces"
    jobs ||--o{ export_jobs : "exports"
    
    image_batches ||--o{ candidate_windows : "contains"
    image_batches ||--o{ assets : "groups"
    image_batches ||--o{ nas_transfer_batches : "offloads_via"
    
    candidate_windows ||--o{ candidate_reservations : "allocates"
    candidate_windows ||--o{ assets : "promotes"
    
    job_source_tasks ||--o{ candidate_reservations : "discovers"
    job_source_tasks ||--o{ assets : "sources"
    
    candidate_reservations ||--o| assets : "manifests_as"
    
    credentials
    nas_config
```

#### Detailed Table Definitions (`app/db/models/`)

1. **`jobs`**:
   - `id` (UUID, PK, default `uuid4`)
   - `name` (VARCHAR(255), optional)
   - `query` (TEXT, e.g. "construction vehicles at sunset")
   - `sources` (JSONB, array of source names e.g. `["roboflow", "web", "coco"]`)
   - `target_count` (INTEGER, target total accepted images)
   - `deadline_at` (TIMESTAMPTZ)
   - `scheduled_start_at` (TIMESTAMPTZ)
   - `schedule_cron` (VARCHAR(128))
   - `schedule_timezone` (VARCHAR(64), default "UTC")
   - `next_run_at`, `last_run_at` (TIMESTAMPTZ)
   - `parent_job_id` (UUID, self-referencing FK)
   - `status` (VARCHAR(32), JobStatus enum)
   - `completion_reason` (VARCHAR(32), JobCompletionReason enum)
   - `config` (JSONB, filters, thresholds, source credentials)
   - `created_at`, `updated_at` (TIMESTAMPTZ)

2. **`job_source_tasks`**:
   - `id` (UUID, PK)
   - `job_id` (UUID, FK -> `jobs.id` on delete CASCADE)
   - `source_type` (VARCHAR(32), e.g. `roboflow`, `kaggle`, `coco`)
   - `status` (VARCHAR(32), JobSourceTaskStatus enum)
   - `checkpoint` (JSONB, stores pagination cursors, query offsets)
   - `discovered_count`, `downloaded_count`, `accepted_count`, `rejected_count`, `error_count` (INTEGER)
   - `last_heartbeat_at` (TIMESTAMPTZ)
   - `retries` (INTEGER)
   - `error_message` (TEXT)
   - `created_at`, `updated_at` (TIMESTAMPTZ)

3. **`image_batches`**:
   - `id` (UUID, PK)
   - `job_id` (UUID, FK -> `jobs.id` on delete CASCADE)
   - `batch_index` (INTEGER, sequential batch 1, 2, 3...)
   - `target_image_count` (INTEGER, default 600)
   - `accepted_image_count`, `rejected_image_count`, `duplicate_image_count`, `uncertain_image_count`, `error_image_count` (INTEGER)
   - `local_staging_path` (TEXT, e.g. `/work/staging/job_X/batch_1`)
   - `manifest_path` (TEXT)
   - `status` (VARCHAR(32), BatchStatus enum)
   - `batch_metadata` (JSONB)
   - `created_at`, `updated_at` (TIMESTAMPTZ)

4. **`candidate_windows`**:
   - `id` (UUID, PK)
   - `batch_id` (UUID, FK -> `image_batches.id` on delete CASCADE)
   - `job_id` (UUID, FK -> `jobs.id` on delete CASCADE)
   - `window_index` (INTEGER)
   - `candidate_limit` (INTEGER, bounded candidate slice)
   - `status` (VARCHAR(32), WindowStatus enum)
   - `created_at`, `updated_at`, `completed_at` (TIMESTAMPTZ)

5. **`candidate_reservations`**:
   - `id` (UUID, PK)
   - `window_id` (UUID, FK -> `candidate_windows.id` on delete CASCADE)
   - `batch_id` (UUID, FK -> `image_batches.id` on delete CASCADE)
   - `job_id` (UUID, FK -> `jobs.id` on delete CASCADE)
   - `job_source_task_id` (UUID, FK -> `job_source_tasks.id` on delete CASCADE)
   - `source_type` (VARCHAR(32))
   - `source_item_id` (VARCHAR(512), unique identifier from remote API)
   - `status` (VARCHAR(32), e.g. `RESERVED`, `DOWNLOADED`, `PROMOTED`, `EXPIRED`)
   - `asset_id` (UUID, FK -> `assets.id`, nullable)
   - `lease_expires_at` (TIMESTAMPTZ)
   - `created_at`, `updated_at` (TIMESTAMPTZ)

6. **`assets`**:
   - `id` (UUID, PK)
   - `job_id` (UUID, FK -> `jobs.id` on delete CASCADE)
   - `job_source_task_id` (UUID, FK -> `job_source_tasks.id`)
   - `image_batch_id` (UUID, FK -> `image_batches.id`, nullable)
   - `candidate_window_id` (UUID, FK -> `candidate_windows.id`, nullable)
   - `source_type` (VARCHAR(32))
   - `source_item_id` (VARCHAR(512))
   - `source_url` (TEXT)
   - `dataset_identifier` (VARCHAR(255))
   - `license` (VARCHAR(255))
   - `original_name` (VARCHAR(500))
   - `width`, `height` (INTEGER)
   - `file_format` (VARCHAR(16), e.g. `JPEG`, `PNG`)
   - `checksum_sha256` (VARCHAR(64), indexed)
   - `phash` (VARCHAR(16), perceptual hash for duplicate detection)
   - `embedding` (JSONB / Array of floats, 512-dim CLIP visual embedding)
   - `status` (VARCHAR(32), AssetStatus enum)
   - `rejection_reason` (TEXT)
   - `confidence_score` (DOUBLE PRECISION)
   - `deduplication_cluster_id` (VARCHAR(64))
   - `local_staging_path` (TEXT)
   - `nas_path` (TEXT)
   - `nas_offloaded_at` (TIMESTAMPTZ)
   - `created_at`, `updated_at` (TIMESTAMPTZ)

7. **`nas_transfer_batches`**:
   - `id` (UUID, PK)
   - `job_id` (UUID, FK -> `jobs.id` on delete CASCADE)
   - `image_batch_id` (UUID, FK -> `image_batches.id`)
   - `candidate_window_id` (UUID, FK -> `candidate_windows.id`, nullable)
   - `status` (VARCHAR(32), e.g. `PENDING`, `IN_PROGRESS`, `VERIFIED`, `FAILED`)
   - `asset_count` (INTEGER)
   - `total_bytes` (BigInteger)
   - `started_at`, `completed_at` (TIMESTAMPTZ)
   - `error_message` (TEXT)

8. **`export_jobs`**:
   - `id` (UUID, PK)
   - `job_id` (UUID, FK -> `jobs.id` on delete CASCADE)
   - `format` (VARCHAR(32), e.g. `ZIP`, `TAR`, `YOLO`, `COCO`)
   - `destination` (TEXT)
   - `status` (VARCHAR(32), ExportStatus enum)
   - `asset_count` (INTEGER)
   - `archive_path` (TEXT)
   - `created_at`, `completed_at` (TIMESTAMPTZ)
   - `error_message` (TEXT)

9. **`nas_config`**:
   - `id` (INTEGER, PK, default 1 - singleton)
   - `protocol` (VARCHAR(16), values: `sftp`, `smb`, `nfs`, `local`, `ftp`, `webdav`)
   - `host` (VARCHAR(255))
   - `port` (INTEGER, nullable)
   - `share` (VARCHAR(512))
   - `base_path` (VARCHAR(1024))
   - `storage_path` (VARCHAR(1024))
   - `use_as_storage` (BOOLEAN, default False)
   - `auth_mode` (VARCHAR(16), e.g. `password`, `key`, `anonymous`)
   - `username`, `domain` (VARCHAR(255))
   - `encrypted_password` (LargeBinary / bytea)
   - `use_tls`, `verify_tls` (BOOLEAN)

10. **`credentials`**:
    - `id` (UUID, PK)
    - `service_name` (VARCHAR(64), e.g. `kaggle`, `roboflow`, `youtube`)
    - `credential_type` (VARCHAR(32), e.g. `api_key`, `oauth_token`, `username_password`)
    - `key_identifier` (VARCHAR(255))
    - `encrypted_secret` (LargeBinary / bytea)
    - `is_active` (BOOLEAN, default True)
    - `created_at`, `updated_at` (TIMESTAMPTZ)

---

## 5. Hardware Acceleration & AI Filtering Architecture

The distinguishing core of Application B is its **GPU worker subsystem (`app/filtering/`)**, running on a dedicated host NVIDIA RTX A4000 GPU (16 GB GDDR6 VRAM).

```mermaid
flowchart TD
    Asset["Candidate Asset (Local SSD)"] --> PreFilter{"Dimension & Format Check"}
    PreFilter -- Invalid --> RejFormat["REJECTED: Corrupt / Too Small"]
    
    PreFilter -- Valid --> PHash["Perceptual Hash (pHash)"]
    PHash --> DedupeCheck{"Hamming Distance <= 3?"}
    DedupeCheck -- Match --> RejDup["DUPLICATE: Perceptual Match"]
    
    DedupeCheck -- Unique --> StageGPU["Stage to GPU VRAM"]
    
    StageGPU --> SmolVLM["SmolVLM (500M Multimodal VLM)\nEvaluates user prompt & scene context"]
    StageGPU --> YOLOWorld["YOLO-World (Zero-Shot Detection)\nIdentifies bounding boxes of target classes"]
    StageGPU --> CLIP["CLIP ViT-B/32 (Visual Embedding)\nGenerates 512-dim normalized vector"]
    StageGPU --> SAM3["SAM3 Engine\nInstance segmentation validation"]
    
    SmolVLM --> FilterVote{"Relevance Gate Decision"}
    YOLOWorld --> FilterVote
    CLIP --> CosineDedupe{"Cosine Similarity > 0.92\nagainst cluster?"}
    
    CosineDedupe -- Too Similar --> RejCosine["DUPLICATE: Semantic Near-Clone"]
    CosineDedupe -- Novel --> FilterVote
    
    FilterVote -- Fails Threshold --> RejRelevance["REJECTED: Irrelevant to Query"]
    FilterVote -- Passes Threshold --> Accept["ACCEPTED: Promoted to Transfer Queue"]
```

### 5.1 AI Models & Engines Used
1. **SmolVLM (HuggingFace Transformers):** Compact multimodal vision-language model (500M parameters). Reads the user's natural language query (e.g. "damaged shipping containers with rust") and answers yes/no relevance verification with confidence scoring.
2. **YOLO-World (Ultralytics / Open-Vocabulary Detection):** Zero-shot object detector capable of locating user-specified objects without retraining. Used to verify minimum bounding box count and class presence.
3. **CLIP (OpenAI / HuggingFace ViT-B/32):** Generates 512-dimensional semantic visual embeddings. Embeddings are stored in PostgreSQL (`assets.embedding`) and checked using cosine similarity against previously accepted batch items to avoid visual repetition.
4. **SAM3 (Segment Anything Model 3 - `sam3/` submodule):** Advanced foundation model for zero-shot promptable segmentation and tracking. Validates boundary sharpness and foreground saliency.
5. **pHash (ImageHash):** Computes 64-bit DCT perceptual hash. Enables near-instant O(1) Hamming distance duplicate detection before GPU invocation.

---

## 6. Distributed Celery & Redis Task Architecture

### 6.1 Redis Structure & Queues
Redis 7 Alpine (host port `6380`) serves as the central message broker, distributed lock manager, and state cache:
- **Broker URL:** `redis://redis:6379/0`
- **Queues:**
  - `discovery`: Multi-source connector queries.
  - `download`: HTTP media retrieval.
  - `standardize`: Image dimension, format, and color-space normalization.
  - `filtering`: Pinned exclusively to `worker-gpu`.
  - `nas_offload`: NAS file copy and remote verification.
  - `cleanup`: SSD staging garbage collection.
  - `orchestration`: Job state transitions and top-up rounds.
  - `export`: Archive compression.
- **Pub/Sub Channel:** `job_progress:{job_id}` streams metrics from workers to FastAPI WebSocket handlers.

### 6.2 Concurrency & Resource Guards
To prevent container resource crashes on shared hosts, Application B enforces strict memory and thread caps:
- `TORCH_NUM_THREADS = "2"`: Prevents PyTorch from allocating OpenMP threads across all 64 host CPU cores, eliminating kernel thread context switching overhead.
- `TORCH_CUDA_MEMORY_FRACTION = "0.55"`: Caps PyTorch GPU VRAM at ~8.8 GB, guaranteeing that the host OS and other services (e.g. Ollama) cannot suffer CUDA Out-Of-Memory (OOM) failures.
- `NasWriterLock`: Distributed Redis lock ensuring global NAS upload concurrency = 1 to prevent overloading remote storage network controllers.
