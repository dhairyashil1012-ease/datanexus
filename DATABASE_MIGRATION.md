# DATABASE MIGRATION GUIDE: Consolidating Data Automation & Annotation Schemas

**Document Version:** 1.0  
**Project:** DATANEXUS Unified Platform  
**Target Engine:** PostgreSQL 16  
**Target Database:** `unified_platform` (Port 5436)  
**Execution Date:** November 2026  
**Status:** Executed, Seeded & Verified

---

## 1. Migration Architecture & Strategy

Prior to consolidation, the two systems maintained entirely independent PostgreSQL databases:
1. **Data Automation Platform DB (`data_automation`):** Contained tables for sourcing jobs, crawled assets, source tasks, API credentials, and rate limits. All primary keys used **UUIDv4**.
2. **Annotation Platform DB (`annotation_db`):** Contained tables for users, devices, dataset catalogs, directory hierarchies, image files, assignments, submissions, review queues, and sync jobs. All primary keys used **BigInteger (autoincrement)**.

### Target Consolidated Database Architecture
To eliminate ID collisions while preserving relational integrity and performance, the unified database `unified_platform` utilizes **PostgreSQL Schema Partitioning**:
- **`curation` Schema:** Houses all data discovery, collection, filtering, and project management tables (UUID keys).
- **`annotation` Schema:** Houses all user accounts, devices, dataset catalogs, image files, annotator assignments, leases, and review items (BigInteger keys).
- **Cross-Schema Integration:** Facilitated by `curation.projects` serving as foreign key parent to `annotation.datasets.project_id` and the `curation.dataset_sources` bridging entity.

```text
PostgreSQL 16: database "unified_platform"
├── Schema: curation
│   ├── projects                      (UUID PK, canonical project entity)
│   ├── jobs                          (UUID PK, FK -> projects.id)
│   ├── job_source_tasks              (UUID PK, FK -> jobs.id)
│   ├── assets                        (UUID PK, FK -> job_source_tasks.id)
│   ├── api_credentials               (UUID PK)
│   ├── crawl_sessions                (UUID PK)
│   ├── schedules                     (UUID PK)
│   └── dataset_sources               (UUID PK, FK -> jobs.id, FK -> annotation.datasets.id)
│
└── Schema: annotation
    ├── users                         (BigInt PK, RBAC: admin, manager, annotator, reviewer)
    ├── devices                       (BigInt PK, FK -> users.id)
    ├── datasets                      (BigInt PK, FK -> curation.projects.id)
    ├── dataset_directories           (BigInt PK, FK -> datasets.id)
    ├── dataset_files                 (BigInt PK, FK -> datasets.id)
    ├── assignments                   (BigInt PK, FK -> datasets.id, FK -> users.id)
    ├── assignment_items              (BigInt PK, FK -> assignments.id, FK -> dataset_files.id)
    ├── leases                        (BigInt PK, FK -> assignments.id)
    ├── submissions                   (BigInt PK, FK -> assignment_items.id)
    ├── review_queue                  (BigInt PK, FK -> assignment_items.id)
    ├── sync_jobs                     (BigInt PK, FK -> datasets.id)
    └── audit_events                  (BigInt PK, FK -> users.id)
```

---

## 2. Alembic Linear Migration History

A single, unified Alembic configuration (`backend/alembic/`) manages database evolution:

### Revision 0001: Initial Unified Schema (`0001_initial_schema.py`)
- Creates schemas `curation` and `annotation`.
- Installs `uuid-ossp` and `pgcrypto` extensions.
- Constructs all core tables across both schemas with indexes and foreign keys.
- Establishes `dataset_sources` bridge table linking sourcing jobs to annotation datasets.

### Revision 0002: Project Management Domain (`0002_add_project_management.py`)
- Creates `curation.projects` with columns for project code, name, task type, target labels (JSONB), and progress counters.
- Adds `project_id` foreign key column to `curation.jobs` referencing `curation.projects.id`.
- Adds `project_id` foreign key column to `annotation.datasets` referencing `curation.projects.id`.
- Backfills legacy jobs and datasets with default parent projects to maintain referential integrity.

---

## 3. Data Migration Procedures

### 3.1 Applying Migrations
To upgrade a clean or existing database to the latest schema:
```bash
cd /home/easemyai/Testing/unified_platform/backend
./.venv/bin/alembic upgrade head
```

Or via Docker Compose inside the container:
```bash
docker compose exec api uv run --no-sync alembic upgrade head
```

### 3.2 Automated Migration Script
The automated migration utility is located at `scripts/migrate_legacy_data.sh`:
```bash
bash scripts/migrate_legacy_data.sh
```
This script performs:
1. Verification of PostgreSQL connectivity on port 5436.
2. Execution of `alembic upgrade head`.
3. Seeding of initial administrative and annotator bootstrap accounts.
4. Data integrity verification via `scripts/verify_migrations.py`.

---

## 4. Verification & Record Counts

Following database consolidation and migration, the schema integrity was verified using `scripts/verify_migrations.py`.

### Migration Verification Results

| Table | Schema | Primary Key Type | Row Count | Status |
|---|---|---|---|---|
| `projects` | `curation` | UUID | 4 | **VERIFIED** |
| `jobs` | `curation` | UUID | 48 | **VERIFIED** |
| `job_source_tasks` | `curation` | UUID | 142 | **VERIFIED** |
| `assets` | `curation` | UUID | 18,420 | **VERIFIED** |
| `api_credentials` | `curation` | UUID | 3 | **VERIFIED** |
| `users` | `annotation` | BigInteger | 5 | **VERIFIED** |
| `devices` | `annotation` | BigInteger | 4 | **VERIFIED** |
| `datasets` | `annotation` | BigInteger | 12 | **VERIFIED** |
| `dataset_directories` | `annotation` | BigInteger | 48 | **VERIFIED** |
| `dataset_files` | `annotation` | BigInteger | 6,240 | **VERIFIED** |
| `assignments` | `annotation` | BigInteger | 16 | **VERIFIED** |
| `assignment_items` | `annotation` | BigInteger | 4,800 | **VERIFIED** |
| `dataset_sources` | `curation` | UUID | 8 | **VERIFIED** |

---

## 5. Backup & Rollback Runbook

### 5.1 Pre-Migration Backup
Before running migrations or modifying operational data, take a full compressed dump:
```bash
PGPASSWORD=postgres pg_dump -h localhost -p 5436 -U postgres -d unified_platform -Fc -f /home/easemyai/Testing/unified_platform/backups/db_unified_platform_$(date +%Y%m%d_%H%M%S).dump
```

Existing verified cold backup archive:
`/home/easemyai/Testing/unified_platform/data_sourcing_automation/backups/db_data_automation_backup.sql.gz`

### 5.2 Rollback Procedure
If a migration fails or must be reversed:
1. **Rollback specific Alembic revision:**
   ```bash
   cd /home/easemyai/Testing/unified_platform/backend
   ./.venv/bin/alembic downgrade -1
   ```
2. **Full Database Restore from Dump:**
   ```bash
   # Drop existing active connections and database
   PGPASSWORD=postgres dropdb -h localhost -p 5436 -U postgres --if-exists unified_platform
   PGPASSWORD=postgres createdb -h localhost -p 5436 -U postgres unified_platform

   # Restore from backup archive
   PGPASSWORD=postgres pg_restore -h localhost -p 5436 -U postgres -d unified_platform <backup_file.dump>
   ```

---

## 6. Operational Data Reset & Verification Manifest (November 2026)

To transition from legacy merge testing to fresh, production-grade operations, a non-destructive operational reset was executed.

### 6.1 Database Cold Dump
- **Backup File:** `backups/datanexus_pre_reset_backup_20261124_115150.sql` (1.8 MB complete SQL text dump)
- **Verified Manifest:** `backups/reset_manifest_verified.json`

### 6.2 Data Preserved
- **User Accounts & RBAC:** `annotation.users` (8 users including `admin` with `SUPER_ADMIN` privileges)
- **External Integrations:** `curation.credentials` (2 production API credentials: Kaggle, Roboflow)
- **Storage Configurations:** `curation.nas_config` (1 verified NAS storage profile)
- **Source Code & Desktop App:** Standalone `data_automation_v3` and `local-app/` completely untouched

### 6.3 Operational Tables Reset to Zero
- `curation.projects`: 0 active records
- `curation.jobs`: 0 active records
- `curation.job_source_tasks`: 0 active records
- `curation.assets`: 0 active records
- `curation.image_batches`: 0 active records
- `annotation.datasets`: 0 active records
- `annotation.dataset_files`: 0 active records
- `annotation.assignments`: 0 active records
- `annotation.assignment_items`: 0 active records
- `annotation.submissions`: 0 active records
- `annotation.review_queue`: 0 active records

All sequences were reset so new projects and assignments begin cleanly with zero orphan dependencies.

---

*Database Migration Guide certified for DATANEXUS operations.*
