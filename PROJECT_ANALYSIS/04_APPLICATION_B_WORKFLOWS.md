# 04: Application B – End-to-End Workflows & Execution Tracing

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Application Directory:** `/home/easemyai/Testing/unified_platform/data_sourcing_automation`  
**Application Name:** Data Automation Platform V3 (`data_sourcing_automation`)

---

## 1. System Architecture & Communication Topology

```mermaid
flowchart TD
    subgraph ClientTier["Client Tier"]
        Browser["React 19 Frontend SPA\n(Port 3002 / Nginx:80)"]
    end

    subgraph ApiGateway["API Gateway & Real-Time Layer"]
        FastAPI["FastAPI Backend (Port 8011 / 8000)\napp/main.py"]
        WSHandler["WebSocket Progress Stream\napp/api/ws/job_progress_ws.py"]
    end

    subgraph StateBroker["State & Broker Infrastructure"]
        Redis[("Redis 7 (Port 6380 / 6379)\nBroker, Cache, Locks, Pub/Sub")]
        Postgres[("PostgreSQL 16 (Port 5437 / 5432)\ndata_automation DB")]
    end

    subgraph CeleryCluster["Distributed Celery Cluster"]
        Beat["Celery Beat Scheduler\n(app/tasks/orchestration_tasks.py)"]
        WorkerIO["Celery IO Worker (Concurrency 8)\nQueues: discovery, download, standardize, cleanup, export"]
        WorkerGPU["Celery GPU Worker (Concurrency 1)\nQueue: filtering (RTX A4000 CUDA)"]
        Flower["Flower Monitoring (Port 5556)"]
    end

    subgraph LocalStorage["Local Host Storage"]
        SSD[("SSD Staging (/work/staging)\njob_<id>/batch_<n>/window_<m>/")]
        ModelCache["Model Cache (/root/.cache)\nSmolVLM, YOLO-World, CLIP, SAM3"]
    end

    subgraph RemoteStorage["Remote Storage Target"]
        NAS[("Enterprise NAS (SFTP / SMB / NFS)\n/nas/<job_name>/batch_<n>/")]
    end

    Browser <-->|REST API (X-API-Key)| FastAPI
    Browser <-->|WebSocket Stream| WSHandler
    WSHandler <-->|Pub/Sub Subscribe| Redis
    
    FastAPI -->|Write Job & Intent| Postgres
    FastAPI -->|Enqueue Tasks| Redis
    
    Beat -->|Periodic Tasks| Redis
    Redis --> WorkerIO
    Redis --> WorkerGPU
    
    WorkerIO <-->|Read / Write Status| Postgres
    WorkerGPU <-->|Read / Write Status| Postgres
    
    WorkerIO -->|Stage Downloaded Media| SSD
    WorkerGPU -->|Read Image Files & Infer| SSD
    WorkerGPU -->|Load Weights| ModelCache
    
    WorkerIO -->|Acquire NasWriterLock| Redis
    WorkerIO -->|Transactional .part Upload| NAS
    WorkerIO -->|Verify Remote Checksum| NAS
    WorkerIO -->|Purge Staging Files| SSD
    
    WorkerIO -->|Publish Metrics| Redis
    WorkerGPU -->|Publish Metrics| Redis
```

---

## 2. Detailed End-to-End Execution Workflows

### 2.1 Workflow 1: Job Creation & Multi-Source Dispatch

```mermaid
sequenceDiagram
    autonumber
    actor User as Machine Learning Engineer
    participant UI as React 19 SPA (JobCreatePage)
    participant API as FastAPI (app/api/v1/jobs.py)
    participant Svc as app/services/job_service.py
    participant DB as PostgreSQL
    participant Redis as Redis 7 Broker
    participant Worker as Celery IO Worker

    User->>UI: Fill Job Wizard (Query, Target: 1000, Sources: Roboflow, Kaggle, COCO)
    UI->>API: POST /api/v1/jobs (JobCreateRequest payload)
    API->>Svc: JobService.create_job()
    
    Svc->>Svc: QueryExpansion & SourcePriority calculation
    Svc->>DB: BEGIN TRANSACTION
    Svc->>DB: INSERT INTO jobs (status='DRAFT', target_count=1000, query=...)
    loop For each selected source
        Svc->>DB: INSERT INTO job_source_tasks (job_id, source_type, status='PENDING')
    end
    Svc->>DB: COMMIT TRANSACTION
    Svc-->>API: JobModel
    API-->>UI: HTTP 201 Created {job_id}
    
    User->>UI: Click "Start Job"
    UI->>API: POST /api/v1/jobs/{job_id}/start
    API->>Svc: JobService.start_job()
    Svc->>Svc: JobStateMachine.transition("start") -> DISCOVERING
    Svc->>DB: UPDATE jobs SET status='DISCOVERING'
    
    loop For each source task
        Svc->>Redis: Enqueue discover_source.apply_async(queue='discovery')
    end
    Svc-->>API: HTTP 200 OK
    API-->>UI: Status updated to DISCOVERING
```

#### Code Implementation Trace:
- **API Endpoint:** `app/api/v1/jobs.py:create_job()`, `start_job()`.
- **Domain State Machine:** `app/domain/state_machine.py:JobStateMachine`. Enforces valid transition from `DRAFT` to `DISCOVERING`.
- **Source Registration:** `app/tasks/discovery_tasks.py` registers discovery task signatures for all connectors.
- **Database Tables Affected:** `jobs`, `job_source_tasks`.

---

### 2.2 Workflow 2: Source Discovery, Candidate Admission & Window Reservation

```mermaid
sequenceDiagram
    autonumber
    participant Worker as Celery IO Worker (discovery_tasks.py)
    participant Connector as Source Connector (e.g. RoboflowConnector)
    participant ExtAPI as External Source (Roboflow / Kaggle API)
    participant ResSvc as CandidateReservationService
    participant DB as PostgreSQL
    participant Redis as Redis 7

    Worker->>Connector: execute_discovery(job_source_task_id)
    Connector->>ExtAPI: HTTP GET /search?q={query}&limit=100
    ExtAPI-->>Connector: Return candidate list (item_ids, download_urls, licenses)
    
    Connector->>ResSvc: reserve_candidates(window_id, items)
    ResSvc->>Redis: Check global active candidate reservation ceiling (limit=2400)
    alt Reservation ceiling reached
        ResSvc-->>Worker: Yield / throttle until previous batch is offloaded
    else Ceiling OK
        ResSvc->>DB: BEGIN TRANSACTION
        loop For each item
            ResSvc->>DB: INSERT INTO candidate_reservations (source_item_id, status='RESERVED', lease_expires_at=now()+3600s)
        end
        ResSvc->>DB: UPDATE job_source_tasks SET discovered_count = discovered_count + N
        ResSvc->>DB: COMMIT TRANSACTION
        
        loop For each reserved item
            Worker->>Redis: Enqueue download_candidate.apply_async(queue='download')
        end
    end
```

#### Code Implementation Trace:
- **Task Implementation:** `app/tasks/discovery_tasks.py:discover_roboflow()`, `discover_kaggle()`, etc.
- **Reservation Logic:** `app/services/candidate_reservation_service.py:reserve_candidates()`.
- **Concurrency Protection:** Uses Redis counter to enforce global bounded active downloads, preventing local NVMe SSD exhaustion.
- **Database Tables Affected:** `candidate_windows`, `candidate_reservations`, `job_source_tasks`.

---

### 2.3 Workflow 3: Download & Local SSD Staging

```mermaid
sequenceDiagram
    autonumber
    participant Worker as Celery IO Worker (ingest_tasks.py)
    participant Storage as LocalFilesystemStorage
    participant Remote as External Content Server
    participant DB as PostgreSQL
    participant SSD as /work/staging NVMe SSD

    Worker->>DB: SELECT candidate_reservation WHERE id=X
    Worker->>Remote: Stream GET download_url
    Remote-->>Worker: Binary image bytes
    
    Worker->>Storage: save_staging_file(bytes, job_id, batch_id, window_id)
    Storage->>SSD: Write to /work/staging/job_<id>/batch_<n>/window_<m>/item_<id>.part
    Storage->>Storage: Compute SHA-256 digest & file size
    Storage->>SSD: Atomic rename to item_<id>.raw
    
    Worker->>DB: UPDATE candidate_reservations SET status='DOWNLOADED'
    Worker->>Redis: Enqueue standardize_and_promote_task(queue='standardize')
```

#### Code Implementation Trace:
- **Storage Driver:** `app/storage/local_filesystem.py`, `app/storage/window_staging.py`.
- **Integrity Check:** File is streamed into a `.part` temporary file, checksummed on the fly, and renamed atomically only after complete disk flush.
- **Database Tables Affected:** `candidate_reservations`.

---

### 2.4 Workflow 4: Standardization, Format Normalization & Draft Promotion

```mermaid
sequenceDiagram
    autonumber
    participant Worker as Celery IO Worker (standardize_tasks.py)
    participant SSD as /work/staging
    participant PIL as Pillow / OpenCV Library
    participant DB as PostgreSQL
    participant Redis as Redis 7

    Worker->>SSD: Read raw image bytes
    Worker->>PIL: Open image, verify header integrity, inspect color profile
    alt Image Corrupt or Truncated
        Worker->>DB: UPDATE candidate_reservations SET status='FAILED'
        Worker->>SSD: Delete corrupt raw file
    else Image Valid
        Worker->>PIL: Auto-orient EXIF, convert CMYK/RGBA to RGB JPEG/PNG
        Worker->>PIL: Compute perceptual hash (pHash 64-bit DCT)
        Worker->>SSD: Save standardized file: item_<id>.std.jpg
        
        Worker->>DB: BEGIN TRANSACTION
        Worker->>DB: INSERT INTO assets (job_id, source_item_id, width, height, file_format, checksum_sha256, phash, status='CANDIDATE')
        Worker->>DB: UPDATE candidate_reservations SET status='PROMOTED', asset_id=asset.id
        Worker->>DB: COMMIT TRANSACTION
        
        Worker->>Redis: Enqueue evaluate_transient_candidate_task(queue='filtering')
    end
```

#### Code Implementation Trace:
- **Task Implementation:** `app/tasks/standardize_tasks.py:standardize_and_promote_task()`.
- **Standardization Service:** `app/services/standardization_service.py`.
- **Database Tables Affected:** `assets`, `candidate_reservations`.

---

### 2.5 Workflow 5: GPU Hardware-Accelerated Relevance Filtering & Deduplication

```mermaid
sequenceDiagram
    autonumber
    participant WorkerGPU as Celery GPU Worker (filtering_tasks.py)
    participant SSD as /work/staging
    participant VLM as SmolVLM Engine
    participant YOLO as YOLO-World Model
    participant CLIP as CLIP ViT-B/32
    participant SAM3 as SAM3 Saliency Engine
    participant DB as PostgreSQL
    participant Redis as Redis 7

    Note over WorkerGPU: Executes exclusively on RTX A4000 GPU (Queue: filtering)
    WorkerGPU->>SSD: Load standardized image into torch.Tensor
    
    par Multi-Modal Filtering Pipeline
        WorkerGPU->>VLM: Infer Prompt Relevance ("Is this image relevant to query?")
        VLM-->>WorkerGPU: Relevance Score (e.g. 0.88)
    and
        WorkerGPU->>YOLO: Detect Object Classes (Zero-shot boxes)
        YOLO-->>WorkerGPU: Detected Bounding Boxes & Confidence
    and
        WorkerGPU->>CLIP: Compute 512-dim Normalized Visual Embedding
        CLIP-->>WorkerGPU: Vector float[512]
    and
        WorkerGPU->>SAM3: Compute Foreground Mask & Edge Sharpness
        SAM3-->>WorkerGPU: Saliency Score
    end
    
    WorkerGPU->>DB: Query existing embeddings in batch cluster
    WorkerGPU->>WorkerGPU: Compute Cosine Similarity against cluster
    alt Cosine Similarity > 0.92
        WorkerGPU->>DB: UPDATE assets SET status='DUPLICATE', rejection_reason='Cosine similarity threshold exceeded'
        WorkerGPU->>SSD: Delete local file
    else Low Confidence / Irrelevant
        WorkerGPU->>DB: UPDATE assets SET status='REJECTED', rejection_reason='VLM relevance below threshold'
        WorkerGPU->>SSD: Delete local file
    else Passed All Gates
        WorkerGPU->>DB: UPDATE assets SET status='ACCEPTED', embedding=vector, confidence_score=0.88
        WorkerGPU->>DB: UPDATE image_batches SET accepted_image_count = accepted_image_count + 1
        
        opt Batch accepted count >= target_image_count (600)
            WorkerGPU->>Redis: Enqueue process_active_batch.apply_async(queue='orchestration')
        end
    end
    
    WorkerGPU->>Redis: Publish progress metrics to channel: job_progress:{job_id}
```

#### Code Implementation Trace:
- **Task Implementation:** `app/tasks/filtering_tasks.py:run_relevance_filter()`, `evaluate_transient_candidate_task()`.
- **Engines:** `app/filtering/vlm_filter.py`, `app/filtering/sam3_filter.py`, `app/filtering/dedup.py`.
- **Database Tables Affected:** `assets`, `image_batches`.

---

### 2.6 Workflow 6: Transactional NAS Offload, Checksum Verification & Staging Cleanup

```mermaid
sequenceDiagram
    autonumber
    participant Worker as Celery IO Worker (nas_tasks.py)
    participant Redis as Redis 7 (Distributed Lock)
    participant Writer as app/storage/nas_writer.py
    participant SFTP as SFTP / NAS Client
    participant NAS as Remote Storage Server
    participant SSD as /work/staging NVMe SSD
    participant DB as PostgreSQL

    Worker->>Writer: offload_batch_to_nas(batch_id)
    Writer->>Redis: Acquire NasWriterLock(ttl=300s, heartbeat_interval=30s)
    Note over Writer,Redis: Guarantees cluster-wide NAS upload concurrency = 1
    
    Writer->>SFTP: Open single persistent SFTP session
    
    loop For each accepted asset in batch
        Writer->>SSD: Read local file & verify local SHA-256
        Writer->>SFTP: Upload file as remote: /nas/<job_name>/batch_<n>/asset_<id>.part
        Writer->>SFTP: Stat remote file: verify remote file size == local file size
        Writer->>SFTP: Execute remote checksum command (or compute via SFTP block read)
        Writer->>Writer: Verify remote SHA-256 == local SHA-256
        Writer->>SFTP: Atomic POSIX rename: asset_<id>.part -> asset_<id>.jpg
        
        Writer->>DB: UPDATE assets SET status='OFFLOADED', nas_path=remote_path, nas_offloaded_at=now()
        Writer->>SSD: Unlink / delete local staging file from SSD
    end
    
    SFTP->>Writer: Close session
    Writer->>Redis: Release NasWriterLock
    Writer->>DB: UPDATE image_batches SET status='COMPLETED'
    Writer->>Redis: Publish progress event (Batch completed)
```

#### Code Implementation Trace:
- **Storage Engine:** `app/storage/nas_writer.py:NasWriter`.
- **NAS Protocol Client:** `app/connectors/nas/sftp_client.py:SFTPClient`.
- **Verification Guarantee:** Local size -> `.part` upload -> Remote size check -> Remote SHA-256 check -> Atomic server-side rename -> PostgreSQL commit -> SSD unlink.
- **Database Tables Affected:** `assets`, `image_batches`, `nas_transfer_batches`.

---

### 2.7 Workflow 7: Real-Time WebSocket Progress Streaming

```mermaid
sequenceDiagram
    autonumber
    participant Task as Celery Worker
    participant Redis as Redis 7 Pub/Sub
    participant WS as FastAPI WebSocket Gateway (app/api/ws/job_progress_ws.py)
    participant UI as React 19 Frontend (useJobProgressSocket.ts)
    participant Dom as Browser DOM / Progress Bar

    UI->>WS: Connect: ws://localhost:8011/api/ws/jobs/{job_id}/progress
    WS->>WS: Validate API Key / Origin
    WS->>Redis: Subscribe to channel: job_progress:{job_id}
    WS-->>UI: WebSocket Connected (Handshake 101 Switching Protocols)
    
    loop During execution
        Task->>Redis: PUBLISH job_progress:{job_id} {job_id, accepted, rejected, offloaded, total, percent}
        Redis-->>WS: Message received on subscription
        WS-->>UI: Send JSON message payload
        UI->>UI: TanStack queryClient.setQueryData(["job_progress", job_id], data)
        UI->>Dom: Re-render smooth progress bar, batch counter, and active logs
    end
    
    UI->>WS: Disconnect / Navigate away
    WS->>Redis: Unsubscribe from channel
```

---

### 2.8 Workflow 8: Export Packaging & Download

```mermaid
sequenceDiagram
    autonumber
    actor User as Machine Learning Engineer
    participant UI as React 19 Frontend (ExportTriggerDialog)
    participant API as FastAPI (app/api/v1/exports.py)
    participant DB as PostgreSQL
    participant Worker as Celery IO Worker (export_tasks.py)
    participant NAS as Remote Storage (NAS)
    participant Disk as Local Export Directory

    User->>UI: Click "Export Dataset" (Select Format: YOLO, COCO, or Raw ZIP)
    UI->>API: POST /api/v1/exports/jobs/{job_id}/export {format: "ZIP"}
    API->>DB: INSERT INTO export_jobs (job_id, format='ZIP', status='PENDING')
    API->>Redis: Enqueue build_export.apply_async(queue='export')
    API-->>UI: HTTP 202 Accepted {export_id}
    
    Worker->>DB: UPDATE export_jobs SET status='IN_PROGRESS'
    Worker->>DB: SELECT assets WHERE job_id=X AND status='OFFLOADED'
    
    Worker->>Disk: Create streaming ZIP archive
    loop For each asset
        Worker->>NAS: Read asset file bytes
        Worker->>Disk: Write asset image and formatted metadata/annotation into ZIP
        Worker->>DB: UPDATE export_jobs SET progress_percent=...
    end
    Worker->>Disk: Finalize archive file
    Worker->>DB: UPDATE export_jobs SET status='COMPLETED', archive_path=...
    
    UI->>API: GET /api/v1/exports/{export_id} (Polling)
    API-->>UI: {status: 'COMPLETED', download_url: '/api/v1/exports/{id}/download'}
    
    User->>UI: Click "Download Archive"
    UI->>API: GET /api/v1/exports/{export_id}/download
    API->>Disk: Stream archive file to browser
    Disk-->>User: Dataset archive downloaded to local machine
```
