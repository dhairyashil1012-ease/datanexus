# 12 STANDALONE APPLICATION AUDIT (data_automation_v3)
**Data Sourcing & Automation Platform V3**
**Date:** 2026-11-23  
**Directory:** `/home/easemyai/Testing/data_automation_v3`  
**Git Branch:** `finalise` (HEAD: `e0e85fa`)

---

## 1. System Overview & Technology Stack

`data_automation_v3` (also referenced as `data_sourcing_automation_v3`) is the standalone automated data sourcing, filtering, and curation engine. It acquires raw media from external sources, filters them using AI/vision models, and packages them onto NAS storage.

- **Backend:** FastAPI 0.115+, Python 3.13, Pydantic 2.9, SQLAlchemy 2.0 (async & sync engines via Psycopg 3).
- **Frontend:** React 19, Vite, Tailwind CSS, shadcn/ui, TanStack Query, served via Nginx 1.27 on port 80 (proxies `/api` and `/ws` to FastAPI).
- **Task Queue & Workers:** Celery 5.4 with Redis 7 broker:
  - `worker-io`: 5 concurrency, consumes `celery`, `discovery`, `download`, `standardize`, `cleanup`, `orchestration`, `export`.
  - `worker-gpu`: 1 concurrency, consumes `filtering` (YOLO-World, CLIP, SAM 3.1, SmolVLM).
  - `beat`: Periodic orchestration and scheduler.
  - `flower`: Celery monitoring dashboard on port 5555.
- **Database:** PostgreSQL 16 (`data_automation` database), 14 Alembic revisions (`a4d5d5554584` to `h1a2b3c4d5e6`).
- **External Connectors:** YouTube (yt-dlp + Deno for n-challenge), Kaggle (kagglehub), Roboflow, HuggingFace, Direct URL/SFTP.

---

## 2. Root Cause of Standalone Failure & Multi-App Incompatibility

Prior to this intervention, running `data_automation_v3` concurrently with `unified_platform` failed due to direct host-level resource collisions:

1. **PostgreSQL Port Conflict (5436):**
   - `data_automation_v3/docker-compose.yml` mapped `5436:5432`.
   - `unified_platform` also mapped `5436:5432`.
   - Result: `bind: address already in use` error on PostgreSQL container startup.

2. **Redis Port Conflict (6378):**
   - `data_automation_v3/docker-compose.yml` mapped `6378:6379`.
   - `unified_platform` mapped `6378:6378`.
   - Result: `bind: address already in use` error on Redis container startup.

3. **Celery Flower Port Conflict (5555):**
   - Both compose files bound `5555:5555` on `0.0.0.0`.
   - Result: Port conflict for Flower web UI.

4. **Missing Project Isolation (`name:` declaration):**
   - Without a top-level `name:` declaration, Docker Compose inferred project names or defaulted container names, risking container and network name overlap.

5. **Local `.env` Database Connection String:**
   - Standalone `.env` specified `DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5433/data_automation`, while docker-compose mapped host port 5436, causing host-side CLI and migration scripts to fail when testing against the running container.

---

## 3. Database Schema & Migration Lineage

The standalone application uses 14 sequential Alembic migrations in `alembic/versions`:
1. `a4d5d5554584`: Initial core schema (jobs, sources, credentials, assets, exports)
2. `9fc0b99f0097`: Widen asset source item ID
3. `94c06c598b37`: Fix frozen now server defaults
4. `b6a571f88c78`: Add asset embedding column
5. `c7d1a4e92f10`: Add recurring schedule columns
6. `d3a8f1b6c2e4`: Add NAS configuration table
7. `1a7d2c0099cc`: Add candidate acquisition windows
8. `4349a4622d52`: Add durable candidate reservations
9. `e1f2a3b4c5d6`: Add image batches and NAS transfers
10. `f1a2b3c4d5e6`: Add NAS transfer tracking columns
11. `bfa1287ba6b1`: Add candidate window to NAS transfers
12. `f1fdaf30a5f5`: Add asset candidate window association
13. `g1a2b3c4d5e6`: Add staging cleanup tracking
14. `h1a2b3c4d5e6`: Add assets job ID + status index

---

## 4. Remediation Plan

To guarantee that `data_automation_v3` operates completely independently without interfering with `unified_platform`:
1. Allocate non-colliding host ports:
   - PostgreSQL host port: `5437`
   - Redis host port: `6380`
   - Celery Flower host port: `5556`
   - FastAPI direct port: `8010`
   - Frontend Nginx port: `3001` (or `8082`)
2. Explicitly namespace all container names (`data_v3_postgres`, `data_v3_redis`, `data_v3_api`, `data_v3_worker_io`, `data_v3_worker_gpu`, `data_v3_beat`, `data_v3_flower`, `data_v3_frontend`).
3. Set top-level compose project name `name: data_automation_v3`.
4. Configure an isolated bridge network `data_v3_net`.
5. Update `.env` to reflect host port `5437` for local CLI scripts without modifying the container's internal network (`postgres:5432`).
