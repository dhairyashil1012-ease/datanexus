# 09: Technical Debt, Bugs & Risk Assessment

**Document Version:** 1.0.0  
**Analysis Date:** 2026-11-20  
**Architect:** Senior Software Architect, Security Analyst & Technical Debt Auditor  
**Scope:** Rigorous Codebase Audit of Application A and Application B

---

## 1. Risk Categorization Overview

Every finding in this document is strictly categorized into one of three evidential tiers:
1. **Confirmed Problems Found in Code:** Backed by direct line numbers, source files, and syntactic proof.
2. **Potential Problems Requiring Runtime Verification:** High-likelihood operational risks that depend on load, network jitter, or hardware state.
3. **Unknowns Requiring Clarification:** Architectural gaps where stakeholder requirements or deployment environment specifics are undefined.

---

## 2. Confirmed Problems Found in Code

### 2.1 Security & Access Control Vulnerabilities

#### 1. Insecure Wildcard CORS Configuration in Application A
- **File:** `admin-web/controller/app/main.py#L32-L37`
- **Code:**
  ```python
  app.add_middleware(
      CORSMiddleware,
      allow_origin_regex=r".*",
      allow_credentials=True,
      allow_methods=["*"],
      allow_headers=["*"],
  )
  ```
- **Severity:** **HIGH**
- **Impact:** Allowing `allow_credentials=True` combined with an unanchored regex matching any origin (`r".*"`) enables Cross-Origin Resource Sharing (CORS) exploits. Any malicious website visited by an authenticated manager or annotator can issue authenticated requests with credentials and steal assignment tokens, dataset paths, or user credentials.
- **Fix:** Restrict origins to explicitly configured hostnames or trusted internal subnets.

#### 2. Insecure Fallback Secrets in Application A Configuration
- **File:** `admin-web/controller/app/config.py#L10,L18`
- **Code:**
  ```python
  APP_SECRET_KEY: str = Field(default_factory=lambda: os.getenv("APP_SECRET_KEY", "insecure-dev-secret-key-change-in-production"))
  POSTGRES_PASSWORD: str = Field(default_factory=lambda: os.getenv("POSTGRES_PASSWORD", "annotation_pass"))
  ```
- **Severity:** **MEDIUM**
- **Impact:** If `APP_SECRET_KEY` is not explicitly set in `.env`, the system defaults to a publicly known static key. An attacker can forge JWT tokens with role `ADMIN` and gain full administrative control of the annotation server.
- **Fix:** Enforce that in `production` mode, the application crashes immediately on boot if `APP_SECRET_KEY` is empty or matches the default development string.

#### 3. Static, Single-Tenant API Key in Application B
- **File:** `data_sourcing_automation/app/core/config.py#L104-L108`
- **Code:**
  ```python
  api_keys: str = "dev-local-key"
  ```
- **Severity:** **MEDIUM**
- **Impact:** Application B has no user management, no roles, and no audit trail of who started, modified, or cancelled a job. Anyone with the key `dev-local-key` can execute arbitrary scraping, delete assets, or overwrite NAS storage settings.
- **Fix:** Migrate to Application A's Argon2id user authentication and JWT RBAC.

---

### 2.2 Configuration Inconsistencies & Deployment Discrepancies

#### 4. Host Port Mismatch in Application B Documentation vs Docker Compose
- **Evidence:**
  - `README.md` documents: PostgreSQL on `5436`, Redis on `6378`, API on `8010`, Frontend on `3001`.
  - `docker-compose.yml` actually binds:
    ```yaml
    postgres: ports: ["5437:5432"]
    redis:    ports: ["6380:6379"]
    api:      ports: ["8011:8000"]
    frontend: ports: ["3002:80"]
    flower:   ports: ["5556:5555"]
    ```
- **Severity:** **LOW / OPERATIONAL CONFUSION**
- **Impact:** Developers or automated CI/CD scripts following the README will fail to connect to services or accidentally connect to unrelated database instances running on other ports.
- **Fix:** Standardize and synchronize all `.env`, `docker-compose.yml`, and documentation files.

#### 5. Lingering Backup Files and Dead Code in Production Repositories
- **Evidence:**
  - `admin-web/sync_worker/transfer.py.bak_staging_20261120_170555`
  - `admin-web/sync_worker/transfer.py.bak_newline_20261120_162621`
  - `admin-web/sync_worker/transfer.py.bak_nas_optimization_20261120_162331`
  - `data_sourcing_automation/docker-compose.yml.bak.20261103_064012`
  - `data_sourcing_automation/docker-compose.yml.bak.20261103_064041`
  - `data_sourcing_automation/generate_pm_report_pdf.py` (25 KB loose script)
  - `data_sourcing_automation/generate_proper_pm_pdf.py` (25 KB loose script)
- **Severity:** **LOW / CODE DEBT**
- **Impact:** Accumulation of ad-hoc backup files inside active source trees clutters git tracking, confuses developers, and risks being imported accidentally.
- **Fix:** Safely archive or remove unreferenced backup files during repository consolidation.

---

### 2.3 Concurrency & Resource Risks

#### 6. Database Connection Starvation during Heavy Rclone Scans
- **File:** `admin-web/controller/app/database.py#L20-L24`
- **Code:**
  ```python
  engine = create_engine(
      settings.DATABASE_URL,
      pool_pre_ping=True,
      pool_size=10 if not settings.DATABASE_URL.startswith("sqlite") else 5,
      max_overflow=20 if not settings.DATABASE_URL.startswith("sqlite") else 0,
  )
  ```
- **Severity:** **MEDIUM**
- **Impact:** `pool_size=10` with `max_overflow=20` is adequate for light web requests. However, during catalog scans (`CATALOG_SCAN`), thousands of directories and files are upserted. If multiple annotators simultaneously poll for heartbeat and download images while a scan is running, the connection pool can become saturated, resulting in HTTP 500 `TimeoutError: QueuePool limit of size 10 overflow 20 reached`.
- **Fix:** Increase `pool_size=20`, `max_overflow=40`, and separate worker database sessions from web controller traffic.

---

## 3. Potential Problems Requiring Runtime Verification

### 3.1 Distributed Redis Lock Expiration during Slow Large-Batch NAS Transfers
- **File:** `data_sourcing_automation/app/storage/nas_writer.py`
- **Mechanism:** `NasWriterLock` protects NAS writes using a Redis key with a 300-second TTL and background heartbeat renewal.
- **Risk:** If an offload batch contains large high-resolution images or the NAS experiences network saturation/congestion, a single file transfer might stall. If the heartbeat thread blocks (due to GIL contention or thread starvation), the Redis lock will expire prematurely. Another worker could then acquire the lock, resulting in concurrent SFTP sessions that crash the remote NAS storage controller.
- **Verification Needed:** Stress test NAS offloads under simulated packet loss and bandwidth throttling to verify heartbeat reliability.

### 3.2 PyTorch CUDA Allocator Memory Fragmentation
- **File:** `data_sourcing_automation/docker-compose.yml#L182`
- **Configuration:** `PYTORCH_CUDA_ALLOC_CONF: "expandable_segments:True"` and `TORCH_CUDA_MEMORY_FRACTION: "0.55"`.
- **Risk:** While `expandable_segments:True` significantly reduces memory fragmentation, running four distinct models (SmolVLM, YOLO-World, CLIP, and SAM3) sequentially inside the same worker process can gradually fragment VRAM over thousands of iterations.
- **Verification Needed:** Run a continuous 24-hour ingestion soak test measuring GPU VRAM high-water marks and verifying that garbage collection (`torch.cuda.empty_cache()`) is executed between batch boundaries.

### 3.3 Annotator SQLite Database Concurrency on Workstations
- **File:** `admin-web/scripts/manager.py`
- **Mechanism:** Workstation CLI stores local state in an SQLite file (`state/state.db`).
- **Risk:** If an annotator runs multiple instances of `manager.py` (or launches background sync while XAnyLabeling is writing), SQLite file locks can trigger `sqlite3.OperationalError: database is locked`.
- **Verification Needed:** Validate workstation CLI behavior when concurrent sync and status operations are invoked.

---

## 4. Unknowns Requiring Clarification

1. **Production NAS Protocol & Network Topology:**
   - Both applications currently support SFTP, but App B's code also includes NFS, SMB, and Local client stubs.
   - *Clarification Needed:* Is the production NAS mounted directly as a native NFS/SMB kernel mount on the host server (`/mnt/nas`), or must all transfers occur strictly over SFTP/SSH networking?
2. **Annotator Workstation Deployment Model:**
   - App A provides both browser-based image inspection and a local Python workstation CLI (`scripts/manager.py`) with desktop XAnyLabeling.
   - *Clarification Needed:* Will human annotators continue using local desktop installations of XAnyLabeling, or is there an intent to migrate toward a web-based annotation tool embedded directly in the React frontend?
3. **Data Retention & Staging Disk Quota:**
   - What is the physical storage capacity of the host NVMe SSD dedicated to `/work_data` and `/srv/annotation-cache`? This dictates the maximum safe concurrent batch reservation ceiling.
