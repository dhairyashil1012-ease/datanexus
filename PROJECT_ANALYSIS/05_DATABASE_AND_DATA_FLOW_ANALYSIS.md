# 05: Database & Data Flow Analysis

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Architect:** Senior Software Architect & Integration Architect  
**Scope:** Comparative Analysis of Application A (`admin-web`) and Application B (`data_sourcing_automation`) Data Architectures

---

## 1. Database Architecture Overview

Both applications rely on PostgreSQL 16 as their persistent relational storage engine, but their data models, primary key strategies, query abstractions, and domain entities reflect their distinct historical operational focuses:

- **Application A (`admin-web` - `annotation_db`):** Designed around human annotator coordination, lease tracking, directory tree hierarchies, file ownership generation counters, and immutable audit logs. It uses 64-bit auto-incrementing integers (`BigInteger`) for primary keys and flat relational tables.
- **Application B (`data_sourcing_automation` - `data_automation`):** Designed around distributed asynchronous pipelines, high-volume ingestion streams, candidate windowing, multimodal embeddings, and transactional batch offloading. It uses globally unique 128-bit UUIDs (`UUIDv4`) for primary keys and extensive PostgreSQL `JSONB` structures.

---

## 2. Comprehensive Entity Mapping & Cross-Reference

| Entity Domain | Application A Model (`admin-web`) | Application B Model (`data_sourcing_automation`) | Semantic Relationship & Overlap Degree |
|---|---|---|---|
| **Top-Level Dataset / Pipeline** | `Dataset` (`datasets`) | `Job` (`jobs`) | **High Conceptual Overlap:** Both represent an organized collection of images targeted for a specific computer vision task. App B gathers and curates; App A indexes and annotates. |
| **Media Item Record** | `DatasetFile` (`dataset_files`) | `Asset` (`assets`) | **Direct 1:1 Overlap:** Both store the file name, dimensions, SHA-256 checksum, storage path, format, and processing state of individual images. |
| **Batch / Partitioning** | `Assignment` (`assignments`) | `ImageBatch` (`image_batches`) | **High Structural Overlap:** Both group images into discrete batches (e.g. 100-600 images) for lifecycle tracking and progress reporting. |
| **Work Reservation / Lock** | `ActiveImageClaim` (`active_image_claims`) | `CandidateReservation` (`candidate_reservations`) | **Functional Analogy:** Both implement temporary leases with expiration timestamps (`lease_expires_at`) to ensure only one worker/user operates on an item at any moment. |
| **Sub-Item Membership** | `AssignmentItem` (`assignment_items`) | `Asset` (`image_batch_id` FK) | **Relational Overlap:** Links individual images to their parent batch/assignment. |
| **Remote Storage Config** | `.env` + `/secrets/rclone.conf` | `NasConfig` (`nas_config` table) | **High Functional Overlap:** App A stores credentials in files/environment; App B stores protocol, host, port, credentials in a relational table. |
| **External Source Credential**| None | `Credential` (`credentials` table) | **App B Exclusive:** Stores encrypted third-party API tokens for Kaggle, Roboflow, YouTube, etc. |
| **Directory Hierarchy** | `DatasetDirectory` (`dataset_directories`) | None (flat or derived paths) | **App A Exclusive:** Explicitly models folder paths with recursive file counts. |
| **Annotation Output** | `AnnotationSubmission` | None (Export archives only) | **App A Exclusive:** Stores raw XAnyLabeling JSON payloads, validation states, and polygon counts. |
| **Background / Negatives** | `BackgroundDeclaration` | `Asset` (`status='REJECTED'`) | **Different Paradigm:** App A treats negatives as valid dataset items approved by human managers; App B filters them out via AI gates. |
| **Background Queue** | `SyncJob` (`sync_jobs` table) | Redis 7 + Celery Broker | **Different Mechanism:** App A uses a database table queue; App B uses an in-memory Redis broker. |
| **User & Device Security** | `User` & `Device` (`users`, `devices`) | None (Static API Key only) | **App A Exclusive:** Full multi-user RBAC and device enrollment system. |
| **Audit Trail** | `AuditEvent` (`audit_events`) | Application logs (`logs/nas.log`) | **App A Exclusive:** Structured relational audit history. |

---

## 3. Deep Entity Comparison

### 3.1 Dataset (`datasets`) vs Job (`jobs`)
```sql
-- Application A: Dataset
CREATE TABLE datasets (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(128) UNIQUE NOT NULL,
    title VARCHAR(255),
    description TEXT,
    assigned_under VARCHAR(128),
    project_status VARCHAR(32) DEFAULT 'ACTIVE' NOT NULL,
    remote_name VARCHAR(64) NOT NULL,
    remote_path TEXT NOT NULL,
    catalog_state VARCHAR(32) DEFAULT 'IDLE' NOT NULL,
    current_catalog_version VARCHAR(64),
    created_at TIMESTAMPTZ DEFAULT now() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT now() NOT NULL
);

-- Application B: Job
CREATE TABLE jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(255),
    query TEXT NOT NULL,
    sources JSONB DEFAULT '[]'::jsonb NOT NULL,
    target_count INTEGER,
    deadline_at TIMESTAMPTZ,
    scheduled_start_at TIMESTAMPTZ,
    schedule_cron VARCHAR(128),
    schedule_timezone VARCHAR(64) DEFAULT 'UTC' NOT NULL,
    next_run_at TIMESTAMPTZ,
    last_run_at TIMESTAMPTZ,
    parent_job_id UUID REFERENCES jobs(id),
    status VARCHAR(32) NOT NULL,
    completion_reason VARCHAR(32),
    config JSONB DEFAULT '{}'::jsonb NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT now() NOT NULL
);
```
**Architectural Analysis:**
- App B's `jobs` entity represents the *inception and curation phase* (intent, query prompt, sources to harvest, target count, AI filter rules).
- App A's `datasets` entity represents the *curated storage catalog phase* (remote NAS folder location, indexed directory versions, readiness for human annotation).
- **Integration Opportunity:** A completed App B `Job` can automatically instantiate or register an App A `Dataset` pointing directly to its remote NAS destination (`/nas/<job_name>/`).

### 3.2 DatasetFile (`dataset_files`) vs Asset (`assets`)
```sql
-- Application A: DatasetFile
CREATE TABLE dataset_files (
    id BIGSERIAL PRIMARY KEY,
    dataset_id BIGINT REFERENCES datasets(id) ON DELETE CASCADE,
    directory_id BIGINT REFERENCES dataset_directories(id) ON DELETE CASCADE,
    relative_path TEXT NOT NULL,
    file_name VARCHAR(255) NOT NULL,
    extension VARCHAR(32) NOT NULL,
    file_type VARCHAR(32) NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    mtime_epoch BIGINT NOT NULL,
    content_hash_sha256 VARCHAR(64),
    is_eligible_for_annotation BOOLEAN DEFAULT TRUE NOT NULL,
    is_annotated BOOLEAN DEFAULT FALSE NOT NULL,
    active_ownership_generation BIGINT DEFAULT 0 NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT now() NOT NULL
);

-- Application B: Asset
CREATE TABLE assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID REFERENCES jobs(id) ON DELETE CASCADE,
    job_source_task_id UUID REFERENCES job_source_tasks(id),
    image_batch_id UUID REFERENCES image_batches(id),
    candidate_window_id UUID REFERENCES candidate_windows(id),
    source_type VARCHAR(32) NOT NULL,
    source_item_id VARCHAR(512) NOT NULL,
    source_url TEXT,
    dataset_identifier VARCHAR(255),
    license VARCHAR(255),
    original_name VARCHAR(500),
    width INTEGER,
    height INTEGER,
    file_format VARCHAR(16),
    checksum_sha256 VARCHAR(64),
    phash VARCHAR(16),
    embedding JSONB,
    status VARCHAR(32) NOT NULL,
    rejection_reason TEXT,
    confidence_score DOUBLE PRECISION,
    deduplication_cluster_id VARCHAR(64),
    local_staging_path TEXT,
    nas_path TEXT,
    nas_offloaded_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT now() NOT NULL,
    updated_at TIMESTAMPTZ DEFAULT now() NOT NULL
);
```
**Architectural Analysis:**
- Both models compute and verify `checksum_sha256`.
- App B enriches the record with AI metadata: `phash`, 512-dim CLIP `embedding`, `confidence_score`, and source origin (`source_type`, `source_url`, `license`).
- App A tracks annotation state: `is_eligible_for_annotation`, `is_annotated`, and concurrency generation counter `active_ownership_generation`.
- **Bridge Potential:** App B's `nas_path` directly maps to App A's `relative_path` when the dataset is mounted.

---

## 4. Evaluation of Database Integration Approaches

When merging both applications into a unified system, three primary database architectures must be evaluated:

```mermaid
flowchart TD
    subgraph Option1["Strategy 1: Single Unified Database (Consolidated Tables)"]
        DB1[("PostgreSQL: unified_db\n(public schema)\nSingle table for Datasets/Jobs\nSingle table for Files/Assets")]
    end

    subgraph Option2["Strategy 2: Separate Databases"]
        DB2A[("PostgreSQL: annotation_db\n(App A Service)")]
        DB2B[("PostgreSQL: data_automation\n(App B Service)")]
        Bridge["API / Event Bridge (HTTP / Celery)"]
        DB2A <--> Bridge <--> DB2B
    end

    subgraph Option3["Strategy 3: Shared Cluster with Multi-Schema Partitioning"]
        DB3[("PostgreSQL: unified_db")]
        SchemaA["schema: annotation\n(users, datasets, assignments, submissions)"]
        SchemaB["schema: curation\n(jobs, assets, batches, filtering, credentials)"]
        Views["Shared Views & Foreign Keys\n(annotation.datasets -> curation.jobs)"]
        DB3 --- SchemaA
        DB3 --- SchemaB
        SchemaA <--> Views <--> SchemaB
    end
```

### Approach 1: Single Unified Database with Consolidated Tables
Merge `jobs` and `datasets` into a single table, and merge `assets` and `dataset_files` into a single table under the `public` schema.

- **Advantages:**
  - Zero data duplication; assets gathered by curation immediately become annotation candidates without copying records.
  - Simplified relational joins across sourcing query parameters and annotation results.
  - Single database connection pool for the entire application stack.
- **Disadvantages & Risks:**
  - **High Breaking Risk:** Requires extensive rewriting of both codebases' SQLAlchemy models, Pydantic schemas, and Alembic migrations.
  - **Primary Key Incompatibility:** App A uses auto-incrementing `BigInteger` IDs; App B uses `UUIDv4`. Reconciling this requires migrating one entire application's primary/foreign key scheme.
  - High risk of regression during early development phases.

### Approach 2: Completely Separate Databases
Retain `annotation_db` on port 54321 and `data_automation` on port 5437 as separate databases running in independent containers.

- **Advantages:**
  - Zero code modifications required for existing database models or Alembic migrations.
  - Maximum isolation: a failure, migration lock, or heavy transaction in curation does not impact annotators.
  - Independent backup and restore lifecycles.
- **Disadvantages & Risks:**
  - High infrastructure overhead (two PostgreSQL server containers consuming memory).
  - No transactional integrity between curation and annotation; cross-service synchronization must occur via REST APIs or Celery tasks.
  - Data drift: if an asset is deleted on NAS by App B, App A's catalog becomes stale unless an active sync mechanism is maintained.

### Approach 3: Shared PostgreSQL Cluster with Multi-Schema Partitioning (`RECOMMENDED`)
Consolidate both applications onto a single PostgreSQL 16 engine inside a single database (`unified_platform_db`), partitioned into two dedicated PostgreSQL schemas:
1. `curation.*` (All App B tables: `jobs`, `assets`, `image_batches`, `candidate_windows`, `credentials`, etc.)
2. `annotation.*` (All App A tables: `users`, `devices`, `datasets`, `dataset_directories`, `dataset_files`, `assignments`, `sync_jobs`, etc.)

- **Advantages:**
  - **Zero Primary Key Conflicts:** App A retains its `BigInteger` keys in `annotation.*`; App B retains its `UUIDv4` keys in `curation.*`.
  - **Zero Model Code Rewrite:** In SQLAlchemy, each model simply defines `__table_args__ = {"schema": "curation"}` or `{"schema": "annotation"}`.
  - **Atomic Cross-Schema Queries & Foreign Keys:** PostgreSQL natively allows cross-schema foreign keys and views (e.g. `annotation.datasets.curation_job_id REFERENCES curation.jobs(id)`).
  - **Single Database Container & Shared Resources:** Cuts container overhead in half and allows unified connection pooling and backups.
  - **Gradual Migration Path:** Enables the team to write zero-downtime bridge views while keeping existing code operational.
- **Disadvantages & Risks:**
  - Database migrations require configuring Alembic to recognize and operate on specific schemas (`include_schemas=True` in `alembic/env.py`).
  - Shared connection pool requires proper sizing so high-throughput Celery batch offloading does not starve interactive annotator HTTP requests.

---

## 5. File References, Storage Paths & Data Ownership

### 5.1 Storage Path Mapping
Both platforms manage files on the same underlying physical or network storage (NAS), but refer to them through different path semantics:

| Storage Location | App B Path Reference (`curation`) | App A Path Reference (`annotation`) | Unified Storage Standard Path |
|---|---|---|---|
| **Local Staging (NVMe SSD)** | `/work/staging/job_<id>/batch_<n>/` | `/var/cache/annotation/` | `/srv/storage/staging/job_<id>/` |
| **Master Curated NAS Images** | `/nas/<job_name>/batch_<n>/asset_<id>.jpg` | `ai_data_collection/<dataset_name>/raw/` | `/nas/datasets/<dataset_name>/images/` |
| **Annotator Workspaces** | N/A | `ai_annotation/workspaces/workspace_<id>/` | `/nas/datasets/<dataset_name>/workspaces/` |
| **Published Annotations** | N/A | `ai_annotation/workspaces/.../annotations/` | `/nas/datasets/<dataset_name>/labels/` |

### 5.2 Data Ownership Rules
In the unified architecture:
1. **Curation Phase (App B):** App B owns the asset lifecycle while in `DRAFT`, `CANDIDATE`, and `ACCEPTED` states.
2. **Handoff Event:** Once an `ImageBatch` completes transactional NAS upload and remote checksum verification, ownership transitions to the **Dataset Catalog**.
3. **Annotation Phase (App A):** App A becomes the authoritative owner of the image lease, annotator assignment, validation state, and polygon annotation JSONs.
4. **Gold Standard Publishing:** When an assignment is approved, the final labeled dataset is published to `/nas/datasets/<dataset_name>/gold/` containing paired images and verified annotations.
