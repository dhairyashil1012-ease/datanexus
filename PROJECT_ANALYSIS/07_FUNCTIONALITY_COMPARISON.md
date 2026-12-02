# 07: Functionality Comparison & Feature Matrix

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Architect:** Senior Software Architect & System Analyst  
**Scope:** Functional Matrix, Redundancy Analysis, and Feature Categorization

---

## 1. Executive Functionality Comparison Matrix

The table below directly benchmarks the functional capabilities of Application A (`admin-web`) and Application B (`data_sourcing_automation`):

| Functionality Domain | Application A (`admin-web`) | Application B (`data_sourcing_automation`) | Duplicate / Overlap | Integration Possibility & Recommendation |
|---|---|---|---|---|
| **Authentication** | Multi-user Argon2id + HS256 JWT access tokens; session cookie (`nas_session`) & Bearer header; password reset. | Static API Key (`X-API-Key` or `?api_key=`) checked against `.env` string. No users. | **Partial** (Auth exists in both, but totally different maturity). | **High:** Replace App B's static API key with App A's Argon2/JWT identity system. Secure both pipelines under unified tokens. |
| **User Management** | Role-Based Access Control (`ADMIN`, `MANAGER`, `ANNOTATOR`); device enrollment; active/inactive toggles. | None. Single tenant, all callers have full unauthenticated/API-key root privileges. | **None** (Exclusive to App A). | **High:** Adopt App A's user management as the global security backbone for the entire unified platform. |
| **Dashboard & UI** | Server-Side Rendered (Jinja2) web dashboard (12 HTML views); dataset trees; lease cards; review queue. | Modern Single Page Application (React 19 + Vite + Tailwind v4 + Radix UI); real-time WebSocket progress bars. | **High** (Both provide web dashboards for operators). | **High:** Consolidate onto App B's modern React 19 SPA. Port App A's Jinja2 views into React components with unified navigation. |
| **API Management** | FastAPI modular routers; Pydantic v2 schemas; session & bearer dependency injection; custom exception handler. | FastAPI modular routers; Pydantic v2 schemas; API key dependency injection; WebSocket streaming endpoint. | **High** (Both use FastAPI with matching patterns). | **High:** Mount both router sets under a single FastAPI gateway (e.g. `/api/v1/curation/*` and `/api/v1/annotation/*`). |
| **Database** | PostgreSQL 16 (`annotation_db`); SQLAlchemy 2.0; Alembic (2 migrations); BigInteger PKs; 12 tables. | PostgreSQL 16 (`data_automation`); SQLAlchemy 2.0; Alembic (14 migrations); UUIDv4 PKs; 10 tables. | **High** (Both use PostgreSQL 16 & SQLAlchemy). | **High:** Consolidate onto one PostgreSQL 16 server using multi-schema partitioning (`curation` and `annotation` schemas). |
| **File Management** | Remote catalog indexing via Rclone CLI; directory tree counts; image streaming from cache; workspace prep. | Multi-protocol NAS client (SFTP/SMB/NFS/WebDAV); local SSD staging; atomic `.part` upload; SHA-256 verification. | **High** (Both transfer and verify files on remote NAS). | **High:** Unify NAS connection configuration. Use App B's atomic `NasWriter` for verified uploads and App A's Rclone catalog adapter for tree scans. |
| **Background Jobs** | Custom durable PostgreSQL queue (`sync_jobs` table) with `SELECT ... FOR UPDATE SKIP LOCKED`; polling worker. | Distributed Celery cluster with Redis 7 broker; 8x IO worker pool, 1x GPU worker pool; Celery Beat scheduler. | **High** (Both run asynchronous background tasks). | **High:** Unify background task execution under the Celery cluster. Map App A's sync jobs to a dedicated Celery queue (`annotation_io`). |
| **Reporting & Metrics** | Real-time SQL aggregation of dataset progress, annotator lease rates, and completion percentages. | PostgreSQL counter tables, Redis pub/sub live counters, Flower Celery monitor, system hardware stats. | **High** (Both calculate and display pipeline metrics). | **High:** Combine into a unified operational analytics dashboard in the React frontend. |
| **Notifications** | Relational notification table and polling endpoint (`/api/v1/notifications`) for annotator alerts. | Sonner toast notifications in React UI; WebSocket real-time progress events. | **Partial** | **High:** Drive UI toasts directly from Redis WebSocket events for both curation and annotation events. |
| **AI / ML Filtering** | None (Relies entirely on human visual inspection via external XAnyLabeling). | Multimodal AI: SmolVLM (500M VLM), YOLO-World, CLIP embeddings, SAM3 segmentation, pHash deduplication. | **None** (Exclusive to App B). | **High:** Leverage App B's AI models to provide AI-assisted pre-annotations for App A annotators! |
| **Workstation Tooling**| Workstation CLI (`scripts/manager.py`) with local SQLite cache and XAnyLabeling integration. | None (Web browser interface only). | **None** (Exclusive to App A). | **Preserve:** Keep workstation CLI intact for human annotators; update API endpoints to talk to unified gateway. |

---

## 2. Categorization of System Features

```mermaid
quadrantChart
    title Unified Platform Feature Distribution
    x-axis Low Backend Overlap --> High Backend Overlap
    y-axis Low UI Integration --> High UI Integration
    quadrant-1 Unify in React & Share
    quadrant-2 Port to React UI
    quadrant-3 Keep Independent & Modular
    quadrant-4 Consolidate in Backend
    
    "Dashboard Overview": [0.8, 0.9]
    "NAS Connection Management": [0.9, 0.85]
    "REST API Structure": [0.85, 0.6]
    "PostgreSQL Database": [0.9, 0.3]
    "Background Worker Queues": [0.75, 0.2]
    "Authentication & Users": [0.3, 0.8]
    "Annotation Leases & Claims": [0.2, 0.75]
    "XAnyLabeling Validation": [0.1, 0.4]
    "Workstation CLI manager.py": [0.05, 0.1]
    "Multi-Source Ingestion Connectors": [0.15, 0.6]
    "GPU Multimodal VLM Filtering": [0.1, 0.5]
    "SAM3 Pre-Annotation Engine": [0.4, 0.7]
```

### 2.1 Features Exclusive to Application A (`admin-web`)
*(Must be preserved during integration)*
1. **Annotator Lease & Claim System:** Dynamic lease duration (`LEASE_DURATION_SECONDS = 120s`), grace period, heartbeat renewal, and automatic reclamation of orphaned images.
2. **XAnyLabeling Schema Validation:** Strict parsing of polygon coordinates, shape labels, and flags to prevent corrupted JSON submissions from contaminating the dataset.
3. **Multi-User RBAC & Device Enrollment:** Granular permissions (`ADMIN`, `MANAGER`, `ANNOTATOR`) and workstation token binding (`devices` table).
4. **Background / Negative Image Management:** Formal declaration workflow and manager approval queue (`background_declarations` table) for scenes lacking target objects.
5. **Workstation Automation CLI (`manager.py`):** Standalone script enabling annotators to work locally with zero browser latency.

### 2.2 Features Exclusive to Application B (`data_sourcing_automation`)
*(Must be preserved during integration)*
1. **12+ Heterogeneous Data Connectors:** Automated harvesting from Roboflow, Kaggle, COCO, OpenImages, YouTube, Web, Visual Genome, Pascal VOC, DAVIS, SUN RGB-D, NuScenes, and KITTI.
2. **GPU Hardware-Accelerated Multimodal Filtering:** Prompt-based verification with SmolVLM and open-vocabulary detection with YOLO-World on NVIDIA RTX A4000.
3. **Perceptual & Semantic Deduplication:** Near-instant pHash Hamming distance filtering combined with 512-dimensional CLIP cosine similarity deduplication.
4. **SAM3 Foundation Model Engine:** High-precision zero-shot instance segmentation and mask saliency evaluation.
5. **Celery Beat Recurring Schedules:** Automated cron-based recurring ingestion pipelines.
6. **Real-Time WebSocket Progress Streaming:** Push-based progress streaming directly to frontend components.
7. **Dataset Export Packaging:** Asynchronous packaging of curated assets into standard vision formats (YOLO, COCO, VOC, ZIP, TAR).

### 2.3 Features Implemented in Both (Redundant Implementations)
*(Candidates for consolidation)*
1. **NAS Connection Configuration & Browsing:**
   - App A uses `.env` + `rclone.conf` with Rclone CLI browsing.
   - App B uses `nas_config` database table + React UI form + Python SFTP client.
   - *Consolidation:* Use App B's dynamic database-driven NAS configuration and UI tab to configure the remote storage, while making those credentials available to App A's Rclone catalog scanner.
2. **Batch Lifecycle Partitioning:**
   - App A partitions files into `assignments` (e.g. 100 images).
   - App B partitions files into `image_batches` (e.g. 600 images).
   - *Consolidation:* Establish a hierarchical relationship where an App B `image_batch` (curated subset) can be divided into several App A `assignments` for human annotator distribution.
3. **Image Delivery & Thumbnail Generation:**
   - Both applications expose endpoints to stream image binaries and serve cached files.
   - *Consolidation:* Centralize static image streaming and thumbnail generation in a shared media service.
4. **Health Check Probes:**
   - Both expose `/health`, `/liveness`, and `/readiness` endpoints.
   - *Consolidation:* Expose unified Kubernetes probes verifying database, Redis, and GPU health in a single response.

### 2.4 Features Requiring Redesign
1. **App A Frontend UI:** Jinja2 server-rendered templates cannot easily integrate with App B's dynamic WebSocket streaming. Porting App A's management screens (Datasets, Assignments, Review Queue, Users) into React 19 components inside App B's existing frontend provides a seamless single-pane-of-glass operator experience.
2. **App A Background Sync Worker:** Polling PostgreSQL via `sync_worker/worker.py` is redundant when Celery and Redis are already active. Moving App A's background tasks (`CATALOG_SCAN`, `PREPARE_ASSIGNMENT`, `UPLOAD_ANNOTATION`, `CLEANUP_EXPIRED`) into Celery tasks creates a single unified worker infrastructure.
3. **App B Authentication:** App B's static `X-API-Key` must be upgraded to support JWT bearer tokens and RBAC, ensuring that data engineers, annotation managers, and annotators only access authorized routes.
