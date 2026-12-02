# 02: Application A – End-to-End Workflows & Execution Tracing

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Application Directory:** `/home/easemyai/Testing/unified_platform/admin-web`  
**Application Name:** NAS Annotation Platform (`admin-web`)

---

## 1. System Architecture & Component Interaction

The diagram below illustrates how all runtime components in Application A communicate:

```mermaid
flowchart TD
    subgraph Clients["Clients & Users"]
        Browser["Admin / Manager Browser"]
        Workstation["Annotator Client Workstation\n(scripts/manager.py + XAnyLabeling)"]
    end

    subgraph ControllerApp["FastAPI Controller (Port 8000 / Host 8080)"]
        RouterAuth["routers/auth.py & users.py"]
        RouterDashboard["routers/dashboard.py (Jinja2 SSR)"]
        RouterDatasets["routers/datasets.py"]
        RouterAssignments["routers/assignments.py"]
        RouterSubmissions["routers/submissions.py"]
        RouterImages["routers/images.py"]
        NASService["nas_service.py"]
    end

    subgraph DataStore["Data & Queue Layer"]
        PG[(PostgreSQL 16\nPort 5432 / Host 54321)]
        SyncQueue["sync_jobs table\n(FOR UPDATE SKIP LOCKED)"]
        AuditTable["audit_events table"]
    end

    subgraph WorkerLayer["Async Worker Layer"]
        Worker["sync_worker/worker.py\n(Polling Loop)"]
        CatalogAdapter["sync_worker/catalog_adapter.py"]
        StagingEngine["sync_worker/staging.py"]
        TransferEngine["sync_worker/transfer.py"]
    end

    subgraph RemoteStorage["Remote Infrastructure"]
        Rclone["Rclone CLI\n(/secrets/rclone.conf)"]
        NAS[("Enterprise NAS / SFTP Storage\n(ai_data_collection & ai_annotation)")]
        LocalCache["/var/cache/annotation\n(SSD Image Cache)"]
    end

    Browser -->|HTTP Form / JWT Cookie| RouterDashboard
    Browser -->|REST API Calls| RouterDatasets
    Workstation -->|REST API / Bearer Token| RouterAssignments
    Workstation -->|REST API / Bearer Token| RouterSubmissions
    Workstation -->|Stream Images / ZIP| RouterImages

    RouterDatasets -->|Enqueue Job| SyncQueue
    RouterAssignments -->|Enqueue Job| SyncQueue
    RouterSubmissions -->|Enqueue Job| SyncQueue
    RouterSubmissions -->|Write Audit| AuditTable
    RouterAuth -->|Users & Devices| PG

    Worker -->|Claim Next Job| SyncQueue
    Worker --> CatalogAdapter
    Worker --> StagingEngine
    Worker --> TransferEngine

    CatalogAdapter -->|Execute rclone lsjson| Rclone
    StagingEngine -->|Rclone copy / mkdir| Rclone
    TransferEngine -->|Rclone copyto / check| Rclone
    RouterImages -->|Serve from| LocalCache
    LocalCache -.->|Sync on Demand| NAS
    Rclone <-->|SFTP / SMB| NAS
```

---

## 2. End-to-End Execution Workflows

### 2.1 Workflow 1: Dataset Registration & Remote Catalog Scanning

```mermaid
sequenceDiagram
    autonumber
    actor Admin as Admin / Manager
    participant UI as Browser (Jinja2)
    participant API as FastAPI (routers/datasets.py)
    participant DB as PostgreSQL
    participant Worker as sync_worker/worker.py
    participant Rclone as Rclone Binary
    participant NAS as Remote Storage (NAS)

    Admin->>UI: Submit Dataset Form (Name, Remote Path)
    UI->>API: POST /dashboard/datasets/new
    API->>DB: INSERT INTO datasets (name, remote_path, catalog_state='IDLE')
    API->>DB: INSERT INTO sync_jobs (job_type='CATALOG_SCAN', status='QUEUED')
    API-->>UI: 303 Redirect to /dashboard/datasets
    
    Note over Worker,DB: Worker Polling Loop (FOR UPDATE SKIP LOCKED)
    Worker->>DB: UPDATE sync_jobs SET status='CLAIMED', claimed_worker=...
    Worker->>DB: UPDATE datasets SET catalog_state='SCANNING'
    
    Worker->>Rclone: Execute: rclone lsjson --recursive remote:path
    Rclone->>NAS: Query remote directory tree & metadata
    NAS-->>Rclone: Return file listings (names, sizes, mtimes)
    Rclone-->>Worker: JSON directory stream
    
    Worker->>Worker: Parse paths, filter extensions (.jpg, .png)
    Worker->>Worker: Build directory hierarchy & recursive counts
    
    Worker->>DB: BEGIN TRANSACTION
    Worker->>DB: Upsert dataset_directories
    Worker->>DB: Bulk Insert dataset_files (is_eligible=True)
    Worker->>DB: UPDATE datasets SET catalog_state='READY', current_catalog_version=...
    Worker->>DB: UPDATE sync_jobs SET status='COMPLETED'
    Worker->>DB: COMMIT TRANSACTION
    
    Admin->>UI: Refresh /dashboard/datasets/{id}
    UI->>API: GET /dashboard/datasets/{id}
    API->>DB: SELECT directories, files, counts
    DB-->>API: Ready dataset stats
    API-->>UI: Render updated directory tree with file counts
```

#### Code Implementation Trace:
- **Initiator:** `controller/app/routers/dashboard.py:create_dataset_form()`
- **Backend Service:** `controller/app/routers/datasets.py:trigger_catalog_scan()` creates `SyncJob(job_type="CATALOG_SCAN", payload={"dataset_id": dataset.id})`.
- **Worker Execution:** `sync_worker/worker.py:process_catalog_scan()` invokes `RcloneCatalogAdapter.scan_dataset()`.
- **Directory Tree Construction:** `sync_worker/catalog_adapter.py:build_directory_tree_counts()` aggregates direct and recursive file metrics.
- **Database Tables Affected:** `datasets`, `dataset_directories`, `dataset_files`, `sync_jobs`, `audit_events`.
- **Failure Recovery:** If Rclone exits non-zero or times out, the worker increments `attempts`, sets `status='RETRYING'`, and records the error message. After 5 failed attempts, the job transitions to `FAILED` and `datasets.catalog_state` is marked `ERROR`.

---

### 2.2 Workflow 2: Assignment Creation & Workspace Manifest Preparation

```mermaid
sequenceDiagram
    autonumber
    actor Manager as Manager
    participant UI as Browser (Jinja2)
    participant API as FastAPI (routers/assignments.py)
    participant DB as PostgreSQL
    participant Worker as sync_worker/worker.py
    participant Rclone as Rclone Binary
    participant NAS as Remote Storage (NAS)

    Manager->>UI: Select Dataset, Annotator, Batch Size (e.g. 100)
    UI->>API: POST /dashboard/assignments/new
    
    API->>DB: BEGIN TRANSACTION
    API->>DB: SELECT id FROM dataset_files WHERE dataset_id=X AND is_eligible=True AND active_claim IS NULL LIMIT 100 FOR UPDATE
    API->>DB: INSERT INTO assignments (dataset_id, annotator_id, status='ASSIGNED', total_items=100)
    API->>DB: INSERT INTO assignment_items (assignment_id, file_id, annotator_id, status='LEASED')
    API->>DB: INSERT INTO active_image_claims (file_id, assignment_id, annotator_id, lease_expires_at)
    API->>DB: INSERT INTO sync_jobs (job_type='PREPARE_ASSIGNMENT', status='QUEUED')
    API->>DB: COMMIT TRANSACTION
    API-->>UI: 303 Redirect to /dashboard/assignments/{id}

    Note over Worker,DB: Worker claims job
    Worker->>DB: SELECT assignment, items, files
    Worker->>Worker: Generate manifest.json (files list, SHA256 hashes, ownership gen)
    
    Worker->>Rclone: Execute: rclone mkdir remote:ai_annotation/workspaces/workspace_X
    Worker->>Rclone: Execute: rclone copyto manifest.json remote:.../manifest.json
    Rclone->>NAS: Create workspace folder and commit manifest
    
    Worker->>DB: UPDATE assignments SET status='IN_PROGRESS', manifest_hash=...
    Worker->>DB: UPDATE sync_jobs SET status='COMPLETED'
```

#### Code Implementation Trace:
- **Initiator:** `controller/app/routers/dashboard.py:create_assignment_form()`
- **Backend Service:** `controller/app/assignment_service.py:create_assignment()`. Uses row-level lock `with_for_update()` to prevent race conditions during candidate file selection.
- **Worker Execution:** `sync_worker/staging.py:prepare_assignment_workspace()`. Builds `manifest.json` and pushes it to NAS via Rclone.
- **Database Tables Affected:** `assignments`, `assignment_items`, `active_image_claims`, `dataset_files`, `sync_jobs`.

---

### 2.3 Workflow 3: Annotator Workstation Checkout, Image Download & Heartbeat

```mermaid
sequenceDiagram
    autonumber
    actor Annotator as Human Annotator
    participant Script as scripts/manager.py
    participant API as FastAPI (routers/assignments.py & images.py)
    participant DB as PostgreSQL
    participant Cache as Local Storage (/var/cache/annotation)
    participant NAS as Remote Storage (NAS)

    Annotator->>Script: Run: ./manager.py start
    Script->>API: GET /api/v1/auth/me (Validate JWT)
    Script->>API: GET /api/v1/assignments/my-active
    API->>DB: SELECT assignment WHERE annotator_id=X AND status='IN_PROGRESS'
    DB-->>API: Return Assignment ID, Batch Number
    API-->>Script: Assignment metadata
    
    Script->>API: GET /api/v1/assignments/{id}/manifest
    API-->>Script: Download manifest.json
    Script->>Script: Initialize local SQLite cache (state.db)
    
    loop For each image in manifest
        Script->>API: GET /api/v1/images/{id}/images/{file_id}
        alt Image in server cache
            API->>Cache: Read cached file
            Cache-->>API: Stream bytes
        else Image not in server cache
            API->>NAS: Stream file via Rclone/SFTP
            NAS-->>API: Bytes
            API->>Cache: Save to /var/cache/annotation
        end
        API-->>Script: Image file binary
        Script->>Script: Save to local directory batches/batch_X/
    end

    Script->>Annotator: Launch XAnyLabeling on local directory
    
    par Heartbeat Thread (Every 30s)
        loop While annotating
            Script->>API: POST /api/v1/users/heartbeat {device_id, assignment_id}
            API->>DB: UPDATE devices SET last_seen_at=now()
            API->>DB: UPDATE active_image_claims SET lease_expires_at = now() + INTERVAL '120 seconds'
            DB-->>API: Updated lease timestamp
            API-->>Script: HTTP 200 OK
        end
    end
```

#### Code Implementation Trace:
- **CLI Implementation:** `scripts/manager.py:cmd_start()`, `cmd_sync()`.
- **Image Delivery:** `controller/app/routers/images.py:download_assigned_image()`. Verifies that the requesting user owns an active claim on `file_id`.
- **Heartbeat & Lease Renewal:** `controller/app/routers/users.py:heartbeat()`.
- **Database Tables Affected:** `devices`, `active_image_claims`.

---

### 2.4 Workflow 4: Annotation Submission, Schema Validation & Verified Publishing

```mermaid
sequenceDiagram
    autonumber
    actor Annotator as Human Annotator
    participant Tool as XAnyLabeling App
    participant Script as scripts/manager.py
    participant API as FastAPI (routers/submissions.py)
    participant DB as PostgreSQL
    participant Worker as sync_worker/worker.py
    participant Rclone as Rclone Binary
    participant NAS as Remote Storage (NAS)

    Annotator->>Tool: Label images (polygons, boxes, classes)
    Tool->>Script: Save JSON files (e.g. img_0001.json)
    
    Annotator->>Script: Run: ./manager.py submit
    Script->>Script: Validate local JSON structure
    Script->>API: POST /api/v1/submissions/bulk (Payload with raw JSON & content hash)
    
    API->>API: Validate XAnyLabeling JSON Schema (shapes, labels, points)
    alt Invalid Schema
        API-->>Script: HTTP 422 Unprocessable Entity (Detail: error)
    else Valid Schema
        API->>DB: BEGIN TRANSACTION
        API->>DB: Verify active_image_claims ownership generation
        API->>DB: INSERT INTO annotation_submissions (validation_state='VALID')
        API->>DB: UPDATE assignment_items SET status='VERIFIED_COMPLETE'
        API->>DB: DELETE FROM active_image_claims WHERE file_id=X
        API->>DB: UPDATE dataset_files SET is_annotated=True
        API->>DB: INSERT INTO sync_jobs (job_type='UPLOAD_ANNOTATION')
        API->>DB: COMMIT TRANSACTION
        API-->>Script: HTTP 200 OK (Accepted)
    end
    
    Note over Worker,DB: Worker claims UPLOAD_ANNOTATION job
    Worker->>DB: SELECT submission, assignment, file
    Worker->>Rclone: Execute: rclone copyto sub_content.json remote:.../workspace_X/annotations/img_0001.json
    Rclone->>NAS: Write annotation file
    Worker->>Rclone: Execute: rclone check (verify SHA256 integrity)
    Rclone-->>Worker: Verification OK
    Worker->>DB: UPDATE sync_jobs SET status='COMPLETED'
    
    opt All assignment items complete
        Worker->>DB: UPDATE assignments SET status='PENDING_APPROVAL'
    end
```

#### Code Implementation Trace:
- **CLI Submission:** `scripts/manager.py:cmd_submit()`.
- **API Validation:** `controller/app/routers/submissions.py:submit_annotations_bulk()` calls `sync_worker/transfer.py:validate_xanylabeling_schema()`.
- **Integrity Verification:** Content SHA-256 hash computed before and after Rclone upload.
- **Database Tables Affected:** `annotation_submissions`, `assignment_items`, `active_image_claims`, `dataset_files`, `assignments`, `sync_jobs`.

---

### 2.5 Workflow 5: Background / Negative Image Declaration & Review

```mermaid
sequenceDiagram
    autonumber
    actor Annotator as Human Annotator
    participant Script as scripts/manager.py
    participant API as FastAPI (routers/submissions.py)
    participant DB as PostgreSQL
    actor Manager as Manager
    participant UI as Browser (Jinja2 Review Page)

    Annotator->>Script: Mark image as "Background / Empty" (no targets)
    Script->>API: POST /api/v1/submissions/background {file_id, reason="No target objects found"}
    API->>DB: INSERT INTO background_declarations (approval_state='PENDING_APPROVAL')
    API->>DB: UPDATE assignment_items SET status='BACKGROUND_DECLARED'
    API-->>Script: HTTP 200 OK
    
    Manager->>UI: Navigate to /dashboard/reviews
    UI->>API: GET /api/v1/submissions/reviews
    API->>DB: SELECT background_declarations JOIN dataset_files WHERE approval_state='PENDING_APPROVAL'
    DB-->>API: Pending items list
    API-->>UI: Render review table with image previews
    
    alt Manager Approves
        Manager->>UI: Click "Approve Background"
        UI->>API: POST /api/v1/submissions/reviews/{id}/approve-background
        API->>DB: UPDATE background_declarations SET approval_state='APPROVED', approved_by=Manager
        API->>DB: UPDATE assignment_items SET status='VERIFIED_COMPLETE'
        API->>DB: DELETE FROM active_image_claims WHERE file_id=X
        API->>DB: UPDATE dataset_files SET is_annotated=True
    else Manager Rejects
        Manager->>UI: Click "Reject / Require Annotation"
        UI->>API: POST /api/v1/submissions/reviews/{id}/reject
        API->>DB: UPDATE background_declarations SET approval_state='REJECTED'
        API->>DB: UPDATE assignment_items SET status='LEASED' (returns to annotator queue)
    end
```

---

### 2.6 Workflow 6: Lease Expiration & Orphan Reclamation

```mermaid
sequenceDiagram
    autonumber
    participant Worker as sync_worker/worker.py
    participant DB as PostgreSQL
    
    Note over Worker: Periodic Sweep (Every 60s)
    Worker->>DB: BEGIN TRANSACTION
    Worker->>DB: SELECT file_id, assignment_id FROM active_image_claims WHERE lease_expires_at < now()
    alt Expired claims found
        Worker->>DB: DELETE FROM active_image_claims WHERE file_id IN (...)
        Worker->>DB: UPDATE assignment_items SET status='EXPIRED' WHERE file_id IN (...)
        Worker->>DB: UPDATE dataset_files SET is_annotated=False, active_ownership_generation=active_ownership_generation + 1
        Worker->>DB: INSERT INTO audit_events (action='LEASE_EXPIRED', resource_type='file')
    end
    Worker->>DB: COMMIT TRANSACTION
```

#### Failure Modes and Safeguards:
- **Network Partition during Heartbeat:** If the annotator workstation loses connectivity, the server keeps the claim active for `LEASE_DURATION_SECONDS` (120s) plus `LEASE_GRACE_SECONDS` (60s). After 180 seconds, the reclamation job revokes the lease.
- **Late Submissions after Expiry:** If the annotator attempts to submit annotations after the lease has expired and been incremented, `active_ownership_generation` mismatch is detected, preventing overwriting work reassigned to another annotator.
