# Technical Risks & Mitigation Log

**Project:** Unified Vision AI Data & Annotation Platform  
**Branch:** `phase1-unified-merge`  
**Workspace:** `/home/easemyai/Testing/unified_platform`  
**Last Updated:** 2026-11-20

---

## 1. High-Priority Operational Risks

### RISK-01: Legacy Database Overwrite or Data Loss
- **Probability:** Medium | **Impact:** Critical
- **Description:** Attempting a database migration or Docker compose startup with clashing volume names (`postgres_data`) could overwrite existing PostgreSQL tables or corrupt running services on host port 5436.
- **Handling & Mitigation:**
  1. Never run `docker compose down -v` on existing services.
  2. Create full binary and SQL dumps (`pg_dump -Fc` and `pg_dumpall`) of the running database (`data_automation`) before executing any migration.
  3. The unified platform uses a **brand new Docker volume name**: `unified_platform_postgres_data`.
  4. The unified database uses a new database name: `unified_platform`.
  5. The legacy database remains running and untouched as a fallback.

### RISK-02: GPU Out-Of-Memory (OOM) Collisions
- **Probability:** High | **Impact:** High
- **Description:** The host machine features a single NVIDIA RTX A4000 GPU (16 GB GDDR6 VRAM). App B's models (SmolVLM, YOLO-World, CLIP, SAM3) consume ~9.0 GB VRAM. If any secondary worker process initializes PyTorch on the GPU, CUDA will throw an unrecoverable Out-Of-Memory exception and crash.
- **Handling & Mitigation:**
  1. Strictly isolate GPU usage to the `worker-gpu` container only.
  2. The unified FastAPI backend (`api`) and Celery IO worker (`worker-io`) images do NOT include PyTorch or CUDA dependencies.
  3. Enforce `TORCH_CUDA_MEMORY_FRACTION=0.55` and `TORCH_NUM_THREADS=2` in `worker-gpu` environment.
  4. All GPU-bound tasks route exclusively through the `curation_gpu` queue with concurrency = 1.

### RISK-03: Breaking Annotator Desktop App Compatibility
- **Probability:** High | **Impact:** Critical
- **Description:** If the central API routes change their path, parameters, or response payloads (e.g. altering `/api/v1/assignments` to `/api/v1/annotation/assignments`), distributed annotators running `local-app/desktop_app.py` and `scripts/manager.py` will fail to log in, download images, or submit work.
- **Handling & Mitigation:**
  1. Implement a dedicated `app/compat/router.py` compatibility layer that mounts all 13 legacy endpoints at their exact original paths.
  2. Configure Nginx to listen on port `8080` in addition to port `80`, routing legacy `8080` calls transparently to the backend without requiring annotators to modify their config files immediately.
  3. Create automated regression tests (`tests/test_desktop_compat.py`) validating every endpoint in the compatibility contract.

### RISK-04: Primary Key Type Incompatibility during Database Merge
- **Probability:** High | **Impact:** High
- **Description:** Application A uses auto-incrementing `BigInteger` IDs; Application B uses `UUIDv4`. Forcing either application to change its ID type would break thousands of lines of foreign key lookups and repositories.
- **Handling & Mitigation:**
  1. Enforce **PostgreSQL Multi-Schema Partitioning**:
     - Schema `curation`: retains UUIDv4 primary keys.
     - Schema `annotation`: retains BigInteger primary keys.
  2. Link the schemas via `annotation.dataset_sources` bridge table, storing `dataset_id BIGINT` and `job_id UUID`.
  3. Zero primary key migrations or type conversions required.

### RISK-05: Insecure CORS and Secret Leakage
- **Probability:** Medium | **Impact:** High
- **Description:** `admin-web` currently uses `allow_origin_regex=r".*"` and hardcoded default passwords in config.
- **Handling & Mitigation:**
  1. Replace wildcard regex with an explicit origin whitelist configured in `.env`.
  2. Require non-empty `APP_SECRET_KEY` and database passwords in production mode.
  3. Add `.gitignore` rules ensuring `.env`, `secrets/rclone.conf`, and `.app_credentials.json` are excluded from Git commits.
  4. Provide clean `.env.example` templates with placeholders.
