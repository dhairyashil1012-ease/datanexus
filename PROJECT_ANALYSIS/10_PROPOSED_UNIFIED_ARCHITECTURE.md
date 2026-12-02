# 10: Proposed Unified System Architecture

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Architect:** Senior Software Architect & Integration Architect  
**Design Target:** Unified Vision AI Data & Annotation Platform

---

## 1. Architectural Strategy: The Modular Monolith with Specialized Workers

To unite Application A (`admin-web`) and Application B (`data_sourcing_automation`), we explicitly reject two extremes:
1. **Blindly Merging Code into a Single Monolithic Process:** Running GPU AI inference (SmolVLM, PyTorch), network scrapers, WebSockets, and database-locked annotator lease management in one Python process would create severe GIL contention, memory leaks, and instability.
2. **Complex Distributed Microservices:** Breaking the system into 6+ independent microservices with gRPC or Kafka would introduce immense operational complexity, distributed transaction failures, and deployment friction for a single-host workstation environment.

### The Recommended Architecture: Modular Monolith with Specialized Workers
We propose a **Modular Monolith Backend** paired with a **Single React 19 Frontend SPA**, backed by a **Consolidated PostgreSQL 16 Database with Schema Partitioning** and a **Specialized Celery + Redis Asynchronous Task Cluster**.

```mermaid
flowchart TD
    subgraph ClientLayer["Unified Presentation Tier (Single Entry Point)"]
        User["User / Engineer / Annotator"]
        Nginx["Nginx Reverse Proxy & Static Server\n(Port 80 / 443)\nSingle Origin Entry Point"]
        ReactApp["Unified React 19 SPA\n(Vite + Tailwind v4 + Radix UI)\nSingle Sidebar: Curation + Annotation"]
    end

    subgraph ApiGateway["Modular Monolith Backend (FastAPI - Port 8000)"]
        AuthMiddleware["Unified Auth & RBAC (Argon2id + JWT)"]
        
        subgraph Routers["API Namespaces"]
            AuthRoutes["/api/v1/auth/* & /api/v1/users/*"]
            CurationRoutes["/api/v1/curation/*\n(Jobs, Sources, Connectors, VLM)"]
            AnnotationRoutes["/api/v1/annotation/*\n(Datasets, Batches, Claims, Submissions)"]
            StorageRoutes["/api/v1/storage/*\n(NAS Config, Status, Browsing)"]
            WSRoutes["/api/ws/* (Real-Time Progress)"]
        end
        
        subgraph SharedServices["Shared Service Layer"]
            MediaService["Media & Thumbnail Streamer"]
            NasGateway["Unified NAS Storage Gateway"]
            AuditService["Structured Audit Logger"]
        end
    end

    subgraph DataTier["Consolidated Persistence Tier"]
        DB[("PostgreSQL 16 Engine\nunified_platform DB")]
        SchemaCuration["schema: curation\n(jobs, assets, batches, windows)"]
        SchemaAnnotation["schema: annotation\n(users, devices, datasets, claims, submissions)"]
        Redis[("Redis 7\nBroker, Pub/Sub, Distributed Locks")]
    end

    subgraph WorkerCluster["Specialized Celery Cluster"]
        WorkerIO["Celery IO Worker (Concurrency: 8)\nQueues: curation_io, annotation_io, export"]
        WorkerGPU["Celery GPU Worker (Concurrency: 1)\nQueue: curation_gpu\nNVIDIA RTX A4000 (SmolVLM, YOLO-World, SAM3)"]
        Beat["Celery Beat Scheduler\n(Watchdog, Recurring Jobs, Lease Sweeps)"]
    end

    subgraph StorageLayer["Storage Infrastructure"]
        LocalSSD[("Local NVMe SSD (/work)\nStaging & Cache")]
        NAS[("Enterprise NAS (/nas)\nDatasets, Workspaces, Gold Data")]
    end

    User <-->|HTTPS / WSS| Nginx
    Nginx -->|Serve SPA Assets| ReactApp
    Nginx -->|Proxy /api/*| AuthMiddleware
    Nginx -->|Proxy /api/ws/*| WSRoutes
    
    AuthMiddleware --> Routers
    Routers --> SharedServices
    
    SharedServices --> DB
    DB --- SchemaCuration
    DB --- SchemaAnnotation
    
    SharedServices --> Redis
    WSRoutes <--> Redis
    
    Redis --> WorkerIO
    Redis --> WorkerGPU
    Beat --> Redis
    
    WorkerIO <--> DB
    WorkerGPU <--> DB
    
    WorkerIO --> LocalSSD
    WorkerGPU --> LocalSSD
    WorkerIO --> NAS
    MediaService --> LocalSSD
    MediaService --> NAS
```

---

## 2. Core Architectural Pillars

### 2.1 Single Entry Point & Unified Frontend (React 19 SPA)
- **Single Origin:** Operators and annotators access the entire platform via `http://server-ip/` (Nginx reverse proxy on port 80/443). Zero cross-origin port shifting (no separate 3001, 8010, 8080).
- **Consolidated UI Application:**
  - Built by extending Application B's modern React 19 / Vite / Tailwind CSS v4 codebase.
  - The App A Jinja2 HTML templates are ported to native React 19 components:
    - `DatasetsPage.tsx` (Directory tree navigation, scan triggers, recursive metrics).
    - `AssignmentsPage.tsx` (Batch creation wizard, lease monitoring, status controls).
    - `ReviewQueuePage.tsx` (Manager sign-off for background/negative images).
    - `UsersAdminPage.tsx` (User role management, device enrollment, access revocation).
- **Integrated Sidebar Navigation:**
  - **Data Sourcing (Curation):** Active Jobs, Source Catalog, Credential Store, Live Ingestion Monitor.
  - **Dataset Annotation:** Dataset Catalog, Batches & Leases, Review Queue, Annotator Teams.
  - **System & Storage:** NAS Configuration, Worker Health, GPU Telemetry, System Audit Trail.

### 2.2 Unified Identity, Authentication & RBAC
- **Authentication Engine:** Standardize on Application A's **Argon2id** password hashing and **HS256 JWT** token issuance.
- **Role Hierarchy:**
  1. `SUPER_ADMIN`: System-level configuration, worker pools, storage credentials, database maintenance.
  2. `DATA_ENGINEER`: Management of data sourcing jobs, scraping connectors, AI filtering thresholds, and export packaging.
  3. `ANNOTATION_MANAGER`: Dataset registration, catalog scans, batch assignments, lease policies, review approvals.
  4. `ANNOTATOR`: Read-only access to assigned batches, image streaming, JSON submission, and background declaration.
- **Client Flexibility:** The API accepts authentication both via `Authorization: Bearer <token>` (for CLI tooling and background scripts) and HTTP-only cookie `nas_session` (for seamless browser UI).

### 2.3 Modular Monolith API Gateway (FastAPI)
All API endpoints are unified into a single FastAPI application with clean, non-conflicting namespaces:
- `/api/v1/auth/*`: Login, logout, profile, password reset (`controller/app/routers/auth.py`).
- `/api/v1/users/*`: User management, device enrollment, heartbeats (`controller/app/routers/users.py`).
- `/api/v1/curation/*`: Sourcing jobs, candidate assets, connectors, stats (`data_sourcing_automation/app/api/v1/*`).
- `/api/v1/annotation/*`: Datasets, assignments, submissions, reviews (`controller/app/routers/*`).
- `/api/v1/storage/*`: NAS connection diagnostics, folder browsing, transfer control.
- `/api/ws/*`: Real-time WebSocket streaming for pipeline progress.

### 2.4 Database Strategy: Multi-Schema PostgreSQL 16
Consolidate both applications onto a single PostgreSQL 16 container (`unified-postgres`) in database `unified_platform`:
- **`curation.*` Schema:** Hosts all App B tables (`jobs`, `assets`, `image_batches`, `candidate_windows`, `candidate_reservations`, `credentials`). Primary keys remain `UUIDv4`.
- **`annotation.*` Schema:** Hosts all App A tables (`users`, `devices`, `datasets`, `dataset_directories`, `dataset_files`, `assignments`, `assignment_items`, `active_image_claims`, `annotation_submissions`, `background_declarations`, `audit_events`). Primary keys remain `BigInteger`.
- **Cross-Schema Integration:**
  - `annotation.datasets` includes an optional foreign key `curation_job_id UUID REFERENCES curation.jobs(id)`.
  - A PostgreSQL view `curation.v_dataset_readiness` reports when a sourcing job has completed NAS offload and is ready for annotation cataloging.

### 2.5 Unified Worker Cluster (Celery + Redis)
Standardize all background processing on **Celery** with Redis 7 as the message broker, replacing Application A's custom SQL polling loop (`sync_worker/worker.py`):
1. **`celery-io` Worker (Concurrency 8):**
   - Consumes queues: `curation_io`, `annotation_io`, `cleanup`, `export`.
   - Handles network I/O, dataset scanning (Rclone), batch manifest generation, annotation schema verification, and NAS transfers.
2. **`celery-gpu` Worker (Concurrency 1):**
   - Consumes queue: `curation_gpu`.
   - Dedicated access to host NVIDIA RTX A4000 GPU.
   - Executes SmolVLM relevance filtering, YOLO-World zero-shot bounding box detection, CLIP embedding generation, and SAM3 instance segmentation.
3. **`celery-beat` Scheduler:**
   - Unified periodic tasks: Ingestion watchdog, recurring cron jobs, annotator lease expiration reclamation (every 60s), and SSD storage garbage collection.

### 2.6 Standardized NAS Storage Topology
```
/nas/
└── datasets/
    └── <dataset_name>/
        ├── raw/                     # Ingested & standardized images from Curation
        │   ├── asset_<id>.jpg
        │   └── ...
        ├── pre_annotations/         # AI-generated candidate JSONs (SAM3 / YOLO-World)
        │   ├── asset_<id>.json
        │   └── ...
        ├── workspaces/              # Active annotator batch workspaces
        │   └── workspace_<batch_id>/
        │       ├── manifest.json
        │       └── annotations/
        └── gold/                    # Verified, manager-approved final dataset
            ├── images/
            ├── labels/              # Verified XAnyLabeling polygon JSONs
            └── dataset_summary.json
```

---

## 3. Non-Functional Architecture Guarantees

### 3.1 Scalability
- **Horizontal API Scaling:** The FastAPI web backend is completely stateless; session state lives in JWTs and database rows. Multiple API replicas can run behind Nginx if user load increases.
- **Independent Worker Scaling:** IO workers can scale across multiple machines, while the GPU worker remains pinned to the local RTX A4000 GPU.

### 3.2 Security & Data Integrity
- **Zero Insecure Defaults:** Default passwords and fallback secret keys are removed; production boot enforces explicit environment configuration.
- **Strict Network Isolation:** PostgreSQL and Redis containers bind strictly to internal Docker networks; only Nginx (ports 80/443) and SSH are exposed to the LAN.
- **Idempotent File Transfers:** All NAS writes follow the atomic `.part` upload -> size check -> SHA-256 verification -> atomic rename pipeline.

### 3.3 Maintainability & Developer Ergonomics
- **Unified Package Management:** Standardized on `uv` (`pyproject.toml` + `uv.lock`). Virtual environment builds and dependency installations complete in seconds.
- **Single Orchestrator:** One clean `docker-compose.yml` starts all 6 essential services: `postgres`, `redis`, `api`, `worker-io`, `worker-gpu`, `beat`, and `frontend`.
