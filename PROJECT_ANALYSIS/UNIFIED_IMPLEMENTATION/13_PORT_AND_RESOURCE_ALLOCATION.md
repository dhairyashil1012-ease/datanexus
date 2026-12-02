# 13 PORT AND RESOURCE ALLOCATION PLAN
**Simultaneous Deployment & Independent Isolation**
**Date:** 2026-11-23

---

## 1. Resource Allocation Matrix

To prevent port conflicts, data bleed, and container collision, all network ports, container identifiers, storage volumes, and Docker networks are strictly partitioned between the two platforms:

| Resource Dimension | `unified_platform` (Combined Platform) | `data_automation_v3` (Standalone Platform) | Conflict Risk |
|---|---|---|---|
| **Compose Project Name** | `unified_platform` | `data_automation_v3` | None (Isolated) |
| **Frontend Web Gateway** | Host `80`, `8080`, `8081` | Host `3001` (and `8082`) | None (Distinct ports) |
| **Backend API (Internal/Direct)** | `api:8000` (Nginx proxy) | Host `8010` -> `api:8000` | None |
| **PostgreSQL Host Port** | Host `5436` -> `5432` | Host `5437` -> `5432` | None |
| **PostgreSQL Database** | `unified_platform` | `data_automation` | None (Separate DB & container) |
| **Redis Broker Host Port** | Host `6378` -> `6378` | Host `6380` -> `6379` | None |
| **Celery Flower Dashboard**| Host `5555` -> `5555` | Host `5556` -> `5555` | None |
| **Docker Bridge Network** | `unified_net` | `data_v3_net` | None (Separate subnet) |
| **PostgreSQL Data Volume**| `unified_db_postgres_data` | `data_v3_postgres_data` | None (Separate volumes) |
| **Model Weights Volume** | `model_cache` | `data_v3_model_cache` | None |
| **Storage Mounts** | `unified_nas_data:/data` | `./nas_data:/nas`, `./work_data:/work` | None |

---

## 2. Container Name Partitioning

| Service Role | `unified_platform` Container Name | `data_automation_v3` Container Name |
|---|---|---|
| Database | `unified_db` | `data_v3_postgres` |
| Redis Cache / Broker | `unified_redis` | `data_v3_redis` |
| Backend API | `unified_api` | `data_v3_api` |
| IO Worker | `unified_worker_io` | `data_v3_worker_io` |
| GPU Worker | `unified_worker_gpu` | `data_v3_worker_gpu` |
| Beat Scheduler | `unified_beat` | `data_v3_beat` |
| Sync / Worker | `unified_sync_worker` | (n/a - managed inside IO worker) |
| Flower Monitoring | `unified_flower` | `data_v3_flower` |
| Web Gateway / Frontend | `unified_gateway` | `data_v3_frontend` |

---

## 3. Environment Variable Partitioning

### A. `unified_platform`
```env
DATABASE_URL=postgresql+psycopg://postgres:postgres@db:5432/unified_platform
REDIS_URL=redis://redis:6378/0
DATASET_ROOT=/data/datasets
APP_SECRET_KEY=unified-vision-platform-production-key-928471
```

### B. `data_automation_v3`
```env
# Inside Docker containers:
DATABASE_URL=postgresql+psycopg://postgres:postgres@postgres:5432/data_automation
REDIS_URL=redis://redis:6379/0
NAS_ROOT=/nas
WORK_ROOT=/work

# From host (CLI scripts & migrations):
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5437/data_automation
REDIS_URL=redis://localhost:6380/0
```

---

## 4. Verification Checkpoints

1. Both PostgreSQL instances respond to `pg_isready` independently on host ports 5436 and 5437.
2. Both Redis instances respond to `redis-cli ping` independently on host ports 6378 and 6380.
3. Both Flower dashboards are accessible concurrently on ports 5555 and 5556.
4. Both web frontends serve their respective SPAs on 80/8081 and 3001/8082 without route collisions.
5. Zero cross-talk occurs between task queues or database transactions.
