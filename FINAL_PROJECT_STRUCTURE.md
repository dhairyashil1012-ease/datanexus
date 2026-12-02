# FINAL PROJECT STRUCTURE: DATANEXUS Unified Platform

**Document Version:** 1.0  
**Project:** DATANEXUS Unified Platform  
**Architecture:** Monorepo Consolidating Data Sourcing & Annotation Automation  
**Date:** November 2026  
**Status:** Approved & Implemented

---

## 1. Repository Root Overview

The consolidated **DATANEXUS** codebase is structured as a maintainable, high-cohesion monorepo located at `/home/easemyai/Testing/unified_platform`:

```text
unified_platform/
├── backend/                        # Unified FastAPI Backend & Celery Worker Services
├── frontend/                       # Unified React 19 Management Single Page Application
├── local-app/                      # Annotator Workstation Desktop Client (Tkinter)
├── nginx/                          # Unified Reverse Proxy Gateway Configuration
├── scripts/                        # Operational Runbook, Lifecycle & Migration Scripts
├── sam3/                           # Meta Segment Anything Model 3.1 Inference Engine
├── backups/                        # Database Backups & Cold Archive Storage
├── work_data/                      # High-Speed NVMe Local Staging Cache
├── nas_data/                       # Local File Mount to Shared Network Attached Storage
├── docker-compose.yml              # Single 9-Service Production Orchestration Stack
├── .env.example                    # Template Configuration File
├── .env                            # Active Production Configuration
├── README.md                       # High-Level Project Readme
├── MERGE_AUDIT.md                  # Comprehensive Audit of Both Original Codebases
├── MERGE_PLAN.md                   # Architecture & Implementation Strategy Plan
├── DATABASE_MIGRATION.md           # Schema Partitioning & Data Migration Runbook
├── MERGE_VALIDATION.md             # Feature-by-Feature Quality & Test Validation Report
├── DEPLOYMENT.md                   # Production Deployment & Operations Runbook
└── FINAL_PROJECT_STRUCTURE.md      # This Document
```

---

## 2. Backend Module Architecture (`backend/`)

The backend is built with **FastAPI** on **Python 3.13**, organizing business domains into isolated, namespaced packages under `backend/app/`:

```text
backend/
├── app/
│   ├── main.py                     # Primary FastAPI application entrypoint & middleware
│   ├── cli.py                      # CLI utilities (create-admin, seed-data, verify-db)
│   │
│   ├── project/                    # Top-Level DataNexus Project Domain
│   │   ├── models.py               # Project SQLAlchemy model (curation.projects)
│   │   ├── router.py               # REST endpoints for project CRUD & statistics
│   │   ├── schemas.py              # Pydantic request/response schemas
│   │   └── service.py              # Project lifecycle & cross-pipeline aggregations
│   │
│   ├── auth/                       # Unified Authentication & Identity Management
│   │   ├── models.py               # User and Device models (annotation.users)
│   │   ├── router.py               # Login, logout, profile, and change-password routes
│   │   ├── users_router.py         # User administration, role changes, and device enrollment
│   │   └── schemas.py              # Auth request/response validation schemas
│   │
│   ├── curation/                   # Data Sourcing & Acquisition Pipeline
│   │   ├── api/                    # Curation routers (jobs, credentials, crawl_sessions)
│   │   ├── connectors/             # Source connectors (COCO, Kaggle, Roboflow, YouTube, etc.)
│   │   ├── db/models/              # Job, Asset, JobSourceTask, APICredential models
│   │   ├── domain/                 # State machine, deduplication (pHash), filtering logic
│   │   └── tasks/                  # Celery tasks (discovery, download, standardize, export)
│   │
│   ├── annotation/                 # Annotation Workflow & Dataset Catalog
│   │   ├── api/                    # Annotation routers (datasets, assignments, submissions)
│   │   ├── models.py               # Dataset, File, Assignment, Item, Lease, Review models
│   │   └── schemas.py              # Annotation schemas and payload models
│   │
│   ├── handoff/                    # Sourcing-to-Annotation Dispatch Service
│   │   ├── api.py                  # POST /api/v1/handoff/jobs/{id}/send-to-annotation
│   │   ├── models.py               # DatasetSource bridging table
│   │   └── service.py              # Manual selection batch creation & catalog scanner
│   │
│   ├── compat/                     # Desktop Application Compatibility Layer
│   │   └── router.py               # Exact backward-compatible aliases for 13 desktop routes
│   │
│   ├── core/                       # Shared Framework Infrastructure
│   │   ├── config.py               # Unified Settings management with pydantic-settings
│   │   ├── security.py             # Argon2id hashing, JWT encoding/decoding, CSRF checks
│   │   ├── permissions.py          # Unified require_role RBAC dependency
│   │   ├── rate_limit.py           # Redis sliding-window login rate limiting
│   │   ├── redis_client.py         # Thread-safe Redis connection pool
│   │   └── logging.py              # Structured logging configuration
│   │
│   ├── db/                         # Database Engine & Session Management
│   │   ├── base.py                 # DeclarativeBase definition for unified metadata
│   │   └── session.py              # SessionLocal factory and get_db dependency
│   │
│   └── workers/                    # Background Workers & Task Queues
│       ├── celery_app.py           # Celery application routing 7 specialized queues
│       └── sync_worker/            # Queue consumer executing Rclone NAS transfers
│
├── alembic/                        # Unified Linear Migration History
│   ├── env.py                      # Multi-schema migration environment
│   └── versions/                   # Migration revisions (0001_initial, 0002_project_mgmt)
├── tests/                          # 27 Integration test suites
├── Dockerfile                      # Debian-based container with OpenCV/Deno/Rclone
└── pyproject.toml                  # Unified dependencies managed via uv
```

---

## 3. Frontend Architecture (`frontend/`)

Built as a high-performance **React 19 Single Page Application** using **Vite 8**, **Tailwind CSS**, and **Radix UI**:

```text
frontend/
├── src/
│   ├── main.tsx                    # Application entrypoint & QueryClient provider
│   ├── router.tsx                  # Client-side router with role-aware route guards
│   ├── index.css                   # Tailwind CSS styling and theme definitions
│   │
│   ├── api/                        # Typed HTTP API Client Services
│   │   ├── client.ts               # Axios instance with JWT interceptors & CSRF headers
│   │   ├── auth.ts                 # Login, logout, current user queries
│   │   ├── projects.ts             # DataNexus project lifecycle & image library calls
│   │   ├── curation.ts             # Sourcing jobs, connector credentials, live logs
│   │   └── annotation.ts           # Datasets, batches, assignments, review queue
│   │
│   ├── components/                 # Component Library
│   │   ├── layout/                 # Sidebar, Topbar, AppShell, ErrorBoundary
│   │   ├── ui/                     # Accessible primitives (Button, Dialog, Badge, Input, Tabs)
│   │   ├── jobs/                   # Sourcing job cards, creation wizard, connector fields
│   │   ├── nas/                    # NAS storage status pill, directory browser dialog
│   │   └── credentials/            # API credential encryption form dialog
│   │
│   └── pages/                      # Application Views
│       ├── DashboardPage.tsx       # Unified system dashboard with live operational metrics
│       ├── projects/
│       │   ├── ProjectsPage.tsx    # DataNexus project catalog & status indicators
│       │   ├── ProjectNewPage.tsx  # Project creation wizard (task type, taxonomy)
│       │   └── ProjectDetailPage.tsx # Unified tabs (Overview, Jobs, Image Library, Datasets)
│       ├── JobsPage.tsx            # Data sourcing jobs listing & controls
│       ├── JobCreatePage.tsx       # Multi-source acquisition setup
│       ├── annotation/
│       │   ├── DatasetsPage.tsx    # Annotation dataset catalog & NAS directory link
│       │   ├── AssignmentsPage.tsx # Annotator batch assignments & progress tracking
│       │   ├── ReviewPage.tsx      # Admin verification interface for submitted labels
│       │   └── UsersPage.tsx       # User management, role assignment, device heartbeats
│       ├── NasPage.tsx             # Remote storage browser & connection testing
│       └── LoginPage.tsx           # Unified administrative authentication screen
│
├── package.json                    # Frontend dependencies (React 19, Lucide, Tailwind)
└── vite.config.ts                  # Vite build bundler configuration
```

---

## 4. Desktop Annotator Client (`local-app/`)

Cross-platform annotator workstation application:

```text
local-app/
├── desktop_app.py                  # Primary Tkinter GUI application
├── run_gui.sh / run_gui.bat        # One-click launch scripts for Linux/macOS/Windows
├── requirements_agent.txt          # Client dependencies (httpx, xanylabeling)
└── annotator_agent/
    ├── api_client.py               # Client implementing the 13 compatibility routes
    ├── token_manager.py            # Local JWT token storage and refresh handling
    └── local_cache.py              # Offline-resilient SQLite local batch cache
```

---

## 5. Gateway & Operations Scripts (`nginx/` & `scripts/`)

```text
nginx/
├── nginx.conf                      # Reverse proxy routing rules across ports 80, 8080, 8081
└── Dockerfile                      # Nginx 1.27 image packaging compiled frontend

scripts/
├── start.sh                        # One-command platform builder and launcher
├── stop.sh                         # Graceful container shutdown utility
├── health.sh                       # Multi-port health probe and reporting
├── migrate_legacy_data.sh          # Database migration runner
└── verify_migrations.py            # Relational schema and record count validator
```

---

*Final Project Structure approved and documented for DATANEXUS.*
