# 00: Main Directory Discovery & Overview

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Architect:** Senior Software Architect, System Analyst & Integration Architect  
**Project Workspace:** `/home/easemyai/Testing/unified_platform`

---

## 1. Executive Summary

This document establishes the baseline discovery and directory-level analysis of the workspace located at `/home/easemyai/Testing/unified_platform`. The workspace houses two enterprise-grade computer vision engineering systems that currently function as independent, standalone projects:

1. **Application A (`admin-web`)**: The **NAS Annotation Platform**, a multi-user coordination and lease-management system for dataset cataloging, annotator batch assignment, schema-validated annotation submissions (XAnyLabeling polygon format), and NAS synchronization via Rclone.
2. **Application B (`data_sourcing_automation`)**: The **Data Automation Platform V3**, an automated, multi-source data ingestion, hardware-accelerated relevance filtering (SmolVLM, YOLO-World, CLIP, SAM3), perceptual deduplication, transactional NAS offloading, and real-time dashboard analytics platform.

The strategic objective of this project is to integrate both platforms into **one unified, production-ready Vision AI Data Engine** that bridges automated data collection and curation directly into human-in-the-loop annotation and gold-standard dataset publishing.

---

## 2. Main Directory Discovery

### 2.1 Workspace Absolute Path
- **Absolute Path:** `/home/easemyai/Testing/unified_platform`
- **Host OS:** Linux (x86_64 Ubuntu / Debian environment)
- **Filesystem Permissions:** Read/Write access granted to user `easemyai` (UID: 1000, GID: 1000).

### 2.2 Top-Level Inventory

| Directory / File Name | Type | Size / Items | Purpose & Ownership |
|---|---|---|---|
| `admin-web/` | Directory | 9 items (top-level) | **Application A**: NAS Annotation Platform (FastAPI controller, sync worker, alembic, workstation scripts). |
| `data_sourcing_automation/` | Directory | 17 items (top-level) | **Application B**: Data Automation Platform V3 (FastAPI backend, React SPA frontend, Celery IO/GPU workers, SAM3 engine). |
| `PROJECT_ANALYSIS/` | Directory | Deliverables | Architectural analysis repository containing comprehensive documentation files (`00` through `11`). |

### 2.3 Shared Directories, Configurations, and Scripts Check
A comprehensive inspection of the workspace root reveals:
- **No root-level `docker-compose.yml`**: Neither application shares a top-level orchestrator; each has its own container configuration.
- **No root-level `.env`**: Environment configurations are siloed within `./admin-web/.env` and `./data_sourcing_automation/.env`.
- **No root-level database**: Each project runs its own isolated PostgreSQL 16 container instances on distinct host port mappings.
- **No shared Python virtual environment or package definitions**: Application A uses a standard `requirements.txt` with system/pip tooling; Application B utilizes modern `uv` packaging with `pyproject.toml` and `uv.lock`.
- **No root Git repository**: Both subdirectories (`admin-web` and `data_sourcing_automation`) maintain independent `.git` version control repositories.

---

## 3. Directory Hierarchy

### 3.1 Workspace High-Level Layout
```
/home/easemyai/Testing/unified_platform/
├── admin-web/                               # [Application A] NAS Annotation Platform
│   ├── alembic/                             # Database migration scripts (2 versions)
│   ├── controller/                          # FastAPI Controller & Jinja2 Web UI
│   │   └── app/                             # Core application, routers, models, schemas
│   ├── scripts/                             # Workstation management, CLI, automation scripts
│   ├── secrets/                             # Storage configuration (rclone.conf)
│   ├── sync_worker/                         # PostgreSQL queue-backed background worker
│   ├── docker-compose.yml                   # Container orchestrator (4 services)
│   ├── Dockerfile                           # Controller & worker container image
│   ├── requirements.txt                     # Python package dependencies
│   └── run_web.sh                           # Host startup helper
│
├── data_sourcing_automation/                # [Application B] Data Automation Platform V3
│   ├── alembic/                             # Database migration scripts (14 versions)
│   ├── app/                                 # FastAPI Backend, Services, Celery Tasks
│   │   ├── api/                             # REST API v1 & WebSocket endpoints
│   │   ├── connectors/                      # 12+ Data source connectors & NAS clients
│   │   ├── core/                            # Configuration, Redis client, Security, Logging
│   │   ├── db/                              # SQLAlchemy 2.0 Models & Repositories
│   │   ├── domain/                          # State machines & business logic
│   │   ├── filtering/                       # SmolVLM, YOLO-World, CLIP, Deduplication
│   │   ├── schemas/                         # Pydantic validation schemas
│   │   ├── services/                        # Service layer orchestration
│   │   ├── storage/                         # Local staging & NAS atomic writer
│   │   └── tasks/                           # Celery distributed tasks (IO & GPU)
│   ├── docker/                              # Nginx frontend & Dockerfile definitions
│   ├── frontend/                            # React 19 SPA (Vite + Tailwind CSS v4)
│   ├── sam3/                                # Segment Anything Model 3 submodule/engine
│   ├── tests/                               # Pytest test suites
│   ├── docker-compose.yml                   # Container orchestrator (8 services)
│   ├── pyproject.toml                       # Python project configuration (uv-managed)
│   ├── requirements.txt                     # Flat dependency freeze
│   └── uv.lock                              # Lockfile for reproducible builds
│
└── PROJECT_ANALYSIS/                        # Architectural documentation repository
```

### 3.2 Application A Detailed Tree (`admin-web`)
*(Excluding build caches, .git, and temporary files)*
```
admin-web/
├── Dockerfile
├── README.md
├── alembic.ini
├── docker-compose.yml
├── requirements.txt
├── run_web.sh
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       ├── 0001_initial_schema.py
│       └── 0002_approvals_notifications.py
├── controller/
│   ├── __init__.py
│   └── app/
│       ├── __init__.py
│       ├── assignment_service.py
│       ├── auth.py
│       ├── cli.py
│       ├── config.py
│       ├── database.py
│       ├── dependencies.py
│       ├── main.py
│       ├── models.py
│       ├── nas_service.py
│       ├── schemas.py
│       ├── routers/
│       │   ├── __init__.py
│       │   ├── assignments.py
│       │   ├── auth.py
│       │   ├── dashboard.py
│       │   ├── datasets.py
│       │   ├── health.py
│       │   ├── images.py
│       │   ├── nas.py
│       │   ├── submissions.py
│       │   ├── sync_jobs.py
│       │   └── users.py
│       ├── static/
│       └── templates/
│           ├── assignment_detail.html
│           ├── assignments.html
│           ├── audit.html
│           ├── base.html
│           ├── dashboard.html
│           ├── dataset_detail.html
│           ├── datasets.html
│           ├── jobs.html
│           ├── login.html
│           ├── operations.html
│           ├── project_create.html
│           ├── review.html
│           └── users.html
├── scripts/
│   ├── backup.sh
│   ├── benchmark.sh
│   ├── catalog.sh
│   ├── cleanup.sh
│   ├── close_batch.sh
│   ├── common.sh
│   ├── health.sh
│   ├── install.sh
│   ├── manager.py
│   ├── manager.sh
│   ├── prepare.sh
│   ├── remove_workspace.sh
│   ├── resolve.sh
│   ├── restore.sh
│   ├── setup.ps1
│   ├── setup.sh
│   ├── start_annotation.sh
│   ├── status.sh
│   ├── stop.sh
│   ├── sync_now.sh
│   ├── test.sh
│   ├── test_central.sh
│   └── uninstall.sh
├── secrets/
│   └── rclone.conf
└── sync_worker/
    ├── __init__.py
    ├── catalog_adapter.py
    ├── staging.py
    ├── transfer.py
    └── worker.py
```

### 3.3 Application B Detailed Tree (`data_sourcing_automation`)
*(Excluding node_modules, .venv, model weights cache, logs, backups, and .git)*
```
data_sourcing_automation/
├── README.md
├── alembic.ini
├── docker-compose.yml
├── pyproject.toml
├── requirements.txt
├── uv
├── uv.lock
├── alembic/
│   ├── env.py
│   ├── script.py.mako
│   └── versions/
│       ├── 1a7d2c0099cc_add_candidate_acquisition_windows.py
│       ├── 4349a4622d52_add_durable_candidate_reservations.py
│       ├── 94c06c598b37_fix_frozen_now_server_defaults.py
│       ├── 9fc0b99f0097_widen_asset_source_item_id.py
│       ├── a4d5d5554584_initial_schema.py
│       ├── b6a571f88c78_add_asset_embedding_column.py
│       ├── bfa1287ba6b1_add_candidate_window_to_nas_transfers.py
│       ├── c7d1a4e92f10_add_recurring_schedule_columns.py
│       ├── d3a8f1b6c2e4_add_nas_config_table.py
│       ├── e1f2a3b4c5d6_add_image_batches_and_nas_transfers.py
│       ├── f1a2b3c4d5e6_add_nas_transfer_tracking_columns.py
│       ├── f1fdaf30a5f5_add_asset_candidate_window_association.py
│       ├── g1a2b3c4d5e6_add_staging_cleanup_tracking.py
│       └── h1a2b3c4d5e6_add_assets_job_id_status_index.py
├── app/
│   ├── __init__.py
│   ├── main.py
│   ├── api/
│   │   ├── __init__.py
│   │   ├── deps.py
│   │   ├── v1/
│   │   │   ├── __init__.py
│   │   │   ├── assets.py
│   │   │   ├── credentials.py
│   │   │   ├── exports.py
│   │   │   ├── jobs.py
│   │   │   ├── nas.py
│   │   │   ├── sources.py
│   │   │   └── stats.py
│   │   └── ws/
│   │       ├── __init__.py
│   │       └── job_progress_ws.py
│   ├── connectors/
│   │   ├── __init__.py
│   │   ├── archive_handler.py
│   │   ├── base.py
│   │   ├── coco_connector.py
│   │   ├── davis_connector.py
│   │   ├── kaggle_connector.py
│   │   ├── kitti_connector.py
│   │   ├── nas_share_connector.py
│   │   ├── nuimages_connector.py
│   │   ├── open_images_connector.py
│   │   ├── open_vocab.py
│   │   ├── pascal_voc_connector.py
│   │   ├── query_terms.py
│   │   ├── remote_zip.py
│   │   ├── roboflow_connector.py
│   │   ├── sun_rgbd_connector.py
│   │   ├── visual_genome_connector.py
│   │   ├── web_connector.py
│   │   ├── youtube_connector.py
│   │   └── nas/
│   │       ├── __init__.py
│   │       ├── base.py
│   │       ├── diagnostics.py
│   │       ├── ftp_client.py
│   │       ├── local_client.py
│   │       ├── nfs_client.py
│   │       ├── sftp_client.py
│   │       ├── smb_client.py
│   │       └── webdav_client.py
│   ├── core/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── exceptions.py
│   │   ├── logging.py
│   │   ├── redis_client.py
│   │   ├── security.py
│   │   └── slugify.py
│   ├── db/
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── session.py
│   │   ├── models/
│   │   │   ├── __init__.py
│   │   │   ├── asset.py
│   │   │   ├── candidate_reservation.py
│   │   │   ├── candidate_window.py
│   │   │   ├── credential.py
│   │   │   ├── export_job.py
│   │   │   ├── image_batch.py
│   │   │   ├── job.py
│   │   │   ├── job_source_task.py
│   │   │   └── nas_config.py
│   │   └── repositories/
│   │       ├── __init__.py
│   │       ├── asset_repository.py
│   │       ├── credential_repository.py
│   │       ├── export_repository.py
│   │       ├── image_batch_repository.py
│   │       ├── job_repository.py
│   │       ├── job_source_task_repository.py
│   │       └── nas_config_repository.py
│   ├── domain/
│   │   ├── __init__.py
│   │   ├── asset_state_machine.py
│   │   ├── batch_state_machine.py
│   │   ├── completion.py
│   │   ├── enums.py
│   │   ├── nas_resolver.py
│   │   ├── recovery.py
│   │   ├── resource_orchestration.py
│   │   ├── source_priority.py
│   │   ├── state_machine.py
│   │   └── topup.py
│   ├── filtering/
│   │   ├── __init__.py
│   │   ├── canonical_selector.py
│   │   ├── cross_batch_dedup.py
│   │   ├── dedup.py
│   │   ├── query_expansion.py
│   │   ├── sam3_filter.py
│   │   ├── structural_verifier.py
│   │   └── vlm_filter.py
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── asset.py
│   │   ├── common.py
│   │   ├── credential.py
│   │   ├── export.py
│   │   ├── job.py
│   │   └── nas.py
│   ├── services/
│   │   ├── __init__.py
│   │   ├── cancellation_service.py
│   │   ├── candidate_reservation_service.py
│   │   ├── credential_service.py
│   │   ├── export_service.py
│   │   ├── fan_in.py
│   │   ├── format_conversion.py
│   │   ├── job_counters.py
│   │   ├── job_service.py
│   │   ├── nas_config_service.py
│   │   ├── progress_service.py
│   │   ├── relevance_gate_service.py
│   │   ├── schedule_service.py
│   │   ├── source_dispatch_service.py
│   │   ├── standardization_service.py
│   │   └── worker_boot.py
│   ├── storage/
│   │   ├── __init__.py
│   │   ├── asset_files.py
│   │   ├── base.py
│   │   ├── local_filesystem.py
│   │   ├── nas_writer.py
│   │   ├── ram_buffer.py
│   │   └── window_staging.py
│   └── tasks/
│       ├── __init__.py
│       ├── _helpers.py
│       ├── batch_orchestration.py
│       ├── celery_app.py
│       ├── cleanup_tasks.py
│       ├── discovery_tasks.py
│       ├── export_tasks.py
│       ├── filtering_tasks.py
│       ├── ingest_tasks.py
│       ├── nas_tasks.py
│       ├── orchestration_tasks.py
│       └── standardize_tasks.py
├── docker/
│   ├── Dockerfile.api
│   ├── Dockerfile.frontend
│   ├── Dockerfile.worker
│   └── nginx.frontend.conf
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts
│   └── src/
│       ├── main.tsx
│       ├── router.tsx
│       ├── api/                             # API clients (TanStack Query integrations)
│       ├── components/                      # UI components (Radix, Tailwind)
│       ├── hooks/                           # Custom React hooks (WebSockets, queries)
│       ├── lib/                             # Utilities & enum mapping
│       └── pages/                           # 8 Routed application pages
├── sam3/                                    # Segment Anything Model 3 (Engine & Models)
└── tests/                                   # Unit & Integration tests
```

---

## 4. Technology Stack Comparison

| Architectural Dimension | Application A (`admin-web`) | Application B (`data_sourcing_automation`) |
|---|---|---|
| **Primary Domain** | Dataset annotation lifecycle & lease coordination | Multi-source data discovery, ingestion & AI filtering |
| **Backend Framework** | FastAPI `0.115.0+` | FastAPI `0.1.0` (FastAPI + Pydantic v2) |
| **Server Runtime** | Uvicorn (ASGI) | Uvicorn (ASGI) |
| **Frontend Architecture** | Server-Side Rendered (SSR) Jinja2 Templates + Vanilla JS | Single Page Application (SPA) React 19 + TypeScript + Vite |
| **Frontend Styling** | Custom CSS + Embedded layout styles | Tailwind CSS `v4` + Radix UI + Lucide Icons + Sonner |
| **Frontend State/Networking** | Standard HTML Form POSTs & Fetch API | TanStack React Query `v5` + Native WebSocket Pub/Sub |
| **Database Engine** | PostgreSQL 16 Alpine (`annotation_db`) | PostgreSQL 16 Alpine (`data_automation`) |
| **ORM / Query Layer** | SQLAlchemy `2.0.30+` (DeclarativeBase) | SQLAlchemy `2.0.36+` (DeclarativeBase + Mapped Columns) |
| **Database Migrations** | Alembic (2 revisions) | Alembic (14 revisions) |
| **Primary Key Convention** | Auto-incrementing `BigInteger` (with SQLite variant) | Globally unique `UUIDv4` (`as_uuid=True`) |
| **Caching & Message Broker** | None (PostgreSQL table `sync_jobs` acts as queue) | Redis 7 Alpine (Celery broker, locks, state cache, pub/sub) |
| **Background Processing** | Custom Python polling loop (`sync_worker/worker.py`) with `FOR UPDATE SKIP LOCKED` | Distributed Celery cluster (8x IO concurrency, 1x GPU concurrency, Celery Beat scheduler) |
| **Hardware Acceleration** | None (CPU bound) | NVIDIA CUDA (RTX A4000, PyTorch, Torchvision, Triton, FlashAttention) |
| **AI / ML Models** | None (External manual annotators via XAnyLabeling) | SmolVLM (500M VLM), YOLO-World, CLIP (ViT-B/32), SAM3 |
| **NAS & Remote Storage Transfer** | `rclone` binary (invoked via Python `subprocess`) | Custom Python SFTP/NFS/SMB client (`nas_writer.py` + Paramiko) with atomic verify-and-rename |
| **Authentication & RBAC** | Argon2id + JWT + Roles (`ADMIN`, `MANAGER`, `ANNOTATOR`) + Device tokens | Static API Key (`X-API-Key` / query param) - No User Table |
| **Real-Time Client Updates** | Client-side polling (`setInterval`) | Full-duplex WebSocket (`/api/ws/jobs/{job_id}/progress`) |
| **Container Orchestration** | Docker Compose (`nas_dataannotation_workspace_fix`) - 4 containers | Docker Compose (`unified_platform`) - 8 containers |
| **Package / Env Management** | `pip` + `requirements.txt` | `uv` (`pyproject.toml` + `uv.lock`) |
