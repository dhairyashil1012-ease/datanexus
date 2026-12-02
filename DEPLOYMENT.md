# DEPLOYMENT GUIDE & OPERATIONAL RUNBOOK: DATANEXUS Platform

**Document Version:** 1.0  
**Project:** DATANEXUS Unified Platform  
**Target Engine:** Docker Compose 2.20+ / PostgreSQL 16 / Redis 7 / Nginx 1.27  
**Execution Date:** November 2026  
**Status:** Validated Production Deployment

---

## 1. System Requirements & Prerequisites

### Hardware Requirements
- **CPU:** 8+ Physical Cores (x86_64 architecture).
- **RAM:** 32 GB Minimum (64 GB Recommended for concurrent video extraction and SAM 3.1 inference).
- **GPU:** NVIDIA GPU with CUDA 12.4+ support (Tested on NVIDIA RTX A4000 16GB VRAM).
- **Storage:** NVMe SSD for fast local staging (`work_data/`, min 250 GB) + Network Attached Storage (NAS) mount.

### Software Prerequisites
- **Operating System:** Linux (Ubuntu 22.04 LTS / Debian 12 recommended).
- **Docker & Docker Compose:** Docker Engine 26.0+ with Docker Compose V2 plugin.
- **NVIDIA Container Toolkit:** `nvidia-container-toolkit` installed and configured for GPU worker container access.
- **Node.js & npm:** Node.js 20+ (for frontend client building).
- **Python:** Python 3.13+ with `uv` package manager.

---

## 2. Environment Configuration (`.env`)

Create your `.env` configuration file in the project root:
```bash
cp .env.example .env
```

### Essential Configuration Variables

```dotenv
# ==============================================================================
# DATANEXUS Unified Platform - Production Environment Configuration
# ==============================================================================

# Application & Security
APP_NAME=DataNexus — Unified AI Platform
ENVIRONMENT=production
DEBUG=false
APP_SECRET_KEY=change-this-to-a-secure-random-secret-key-in-production
ACCESS_TOKEN_EXPIRE_MINUTES=1440

# Database Configuration (PostgreSQL 16)
# Note: Host port 5436 maps to container port 5432 in docker-compose
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5436/unified_platform
DB_POOL_SIZE=20
DB_MAX_OVERFLOW=10

# Redis Cache & Message Broker (Redis 7)
# Note: Host port 6378 maps to container port 6378 in docker-compose
REDIS_URL=redis://localhost:6378/0
CELERY_BROKER_URL=redis://localhost:6378/0
CELERY_RESULT_BACKEND=redis://localhost:6378/0

# Storage & NAS Configuration
DEFAULT_REMOTE_NAME=nas_default
DATASET_ROOT=/data/datasets
STAGING_DIR=/data/staging
RCLONE_CONFIG_PATH=/app/secrets/rclone.conf
NAS_UPLOAD_CONCURRENCY=1

# Rate Limiting
LOGIN_RATE_LIMIT_ATTEMPTS=5
LOGIN_RATE_LIMIT_WINDOW_SECONDS=300

# CORS & Gateway Settings
CORS_ORIGINS=["http://localhost", "http://localhost:80", "http://localhost:8080", "http://localhost:8081", "http://localhost:5173"]

# Initial Bootstrap Credentials (Generated on first boot)
BOOTSTRAP_ADMIN_USER=admin
BOOTSTRAP_ADMIN_PASSWORD=AdminSecret123!
BOOTSTRAP_ANNOTATOR_USER=annotator
BOOTSTRAP_ANNOTATOR_PASSWORD=AnnotatorSecret123!
```

---

## 3. Deployment & Lifecycle Commands

### 3.1 Initial Setup & Build
1. **Build the Frontend SPA:**
   ```bash
   cd /home/easemyai/Testing/unified_platform/frontend
   npm install
   npm run build
   ```
2. **Build Docker Microservices:**
   ```bash
   cd /home/easemyai/Testing/unified_platform
   docker compose build
   ```

### 3.2 Starting the Platform
Launch the complete DataNexus platform using the single-command starter:
```bash
bash scripts/start.sh
```
Or directly using Docker Compose:
```bash
docker compose up -d
```

### 3.3 Verifying Health
Probe all service endpoints and background workers:
```bash
bash scripts/health.sh
```
Or query the HTTP endpoints directly:
- **Port 80 (Gateway Web & API):** `curl -f http://localhost/health`
- **Port 8080 (Desktop Compatibility):** `curl -f http://localhost:8080/health`
- **Port 8081 (Direct UI Gateway):** `curl -f http://localhost:8081/health`
- **Celery Flower Dashboard:** `http://localhost:5555/flower/`

### 3.4 Stopping & Restarting the Platform
- **Stop all services gracefully:**
  ```bash
  bash scripts/stop.sh
  ```
- **Restart all services:**
  ```bash
  docker compose restart
  ```

---

## 4. Multi-Stack Port & Resource Allocation

DataNexus is engineered for complete isolation, allowing concurrent operation alongside the standalone `data_automation_v3` platform without port collisions:

| Service | DataNexus (`unified_platform`) | Standalone (`data_automation_v3`) |
|---|---|---|
| **PostgreSQL Database** | `localhost:5436` | `localhost:5437` |
| **Redis Cache / Broker** | `localhost:6378` | `localhost:6380` |
| **HTTP Gateway / Web UI** | `localhost:80`, `8080`, `8081` | `localhost:3001`, `localhost:8082` |
| **FastAPI Backend (Direct)** | `unified_api:8000` (Internal) | `localhost:8010` |
| **Celery Flower Dashboard** | `localhost:5555` | `localhost:5556` |
| **Docker Bridge Network** | `unified_net` | `data_v3_net` |
| **Postgres Named Volume** | `unified_db_postgres_data` | `data_v3_postgres_data` |
| **Redis Named Volume** | `unified_db_redis_data` | `data_v3_redis_data` |

---

## 5. Annotator Desktop Application Setup

The desktop annotator client runs directly on annotator workstations:

### 5.1 Workstation Installation
```bash
cd /home/easemyai/Testing/unified_platform/local-app
pip install -r requirements_agent.txt
```

### 5.2 Workstation Launch
```bash
python3 desktop_app.py
```
- In the connection dialog, configure `SERVER_URL`: `http://<SERVER_IP>:8080` (or `http://localhost:8080` for local testing).
- Log in using your assigned annotator credentials (e.g. `annotator` / `AnnotatorSecret123!`).
- The application will automatically synchronize assigned batches, launch X-AnyLabeling, and upload completed label files.

---

## 6. Backup & Disaster Recovery Procedures

### 6.1 Database Backup
```bash
PGPASSWORD=postgres pg_dump -h localhost -p 5436 -U postgres -d unified_platform -Fc -f backups/db_backup_$(date +%Y%m%d_%H%M%S).dump
```

### 6.2 Database Restoration
```bash
PGPASSWORD=postgres pg_restore -h localhost -p 5436 -U postgres -d unified_platform backups/<backup_file>.dump
```

### 6.3 Cold Storage Volume Backups
To archive persistent NAS data and database volumes:
```bash
docker run --rm -v unified_db_postgres_data:/volume -v $(pwd)/backups:/backup alpine tar czf /backup/postgres_data_$(date +%Y%m%d).tar.gz -C /volume .
```

---

*Deployment Guide certified for DATANEXUS production operations.*
