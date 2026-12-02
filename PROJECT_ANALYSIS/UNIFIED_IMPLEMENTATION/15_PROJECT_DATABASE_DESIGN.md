# 15 PROJECT MANAGEMENT DATABASE DESIGN
**Unified Vision AI Platform: Schema Specifications & Entity Relationships**
**Date:** 2026-11-23

---

## 1. Relational Schema Architecture

The Project Management domain integrates directly with the existing dual-schema (`curation` and `annotation`) PostgreSQL 16 database.

```text
                   ┌──────────────────────────────────────────────┐
                   │           annotation.users                   │
                   │  id: BIGINT (PK)                             │
                   │  username: VARCHAR(64)                       │
                   │  role: VARCHAR(32)                           │
                   └──────────────────────┬───────────────────────┘
                                          │ 1:N (created_by)
                                          ▼
                   ┌──────────────────────────────────────────────┐
                   │           curation.projects                  │
                   ├──────────────────────────────────────────────┤
                   │  id: UUID (PK, default=gen_random_uuid)      │
                   │  project_code: VARCHAR(32) UNIQUE            │
                   │  name: VARCHAR(255) NOT NULL                 │
                   │  description: TEXT                           │
                   │  task_type: VARCHAR(64) NOT NULL             │
                   │  target_labels: JSONB NOT NULL DEFAULT '[]'  │
                   │  target_count: INTEGER NOT NULL DEFAULT 1000 │
                   │  status: VARCHAR(32) NOT NULL                │
                   │  created_by: BIGINT (FK -> annotation.users) │
                   │  created_at: TIMESTAMPTZ NOT NULL            │
                   │  updated_at: TIMESTAMPTZ NOT NULL            │
                   └──────────────┬───────────────────────────────┘
                                  │
         ┌────────────────────────┴────────────────────────┐
         │ 1:N                                             │ 1:N
         ▼                                                 ▼
┌──────────────────────────────┐          ┌──────────────────────────────┐
│       curation.jobs          │          │     annotation.datasets      │
├──────────────────────────────┤          ├──────────────────────────────┤
│ id: UUID (PK)                │          │ id: BIGINT (PK)              │
│ project_id: UUID (FK)        │          │ project_id: UUID (FK)        │
│ name: VARCHAR(255)           │          │ name: VARCHAR(128) UNIQUE    │
│ status: VARCHAR(32)          │          │ project_status: VARCHAR(32)  │
│ total_discovered: INT        │          │ catalog_state: VARCHAR(32)   │
│ ...                          │          │ ...                          │
└──────────────┬───────────────┘          └──────────────┬───────────────┘
               │ 1:N                                     │ 1:N
               ▼                                         ▼
┌──────────────────────────────┐          ┌──────────────────────────────┐
│      curation.assets         │          │  annotation.assignment_items │
├──────────────────────────────┤          ├──────────────────────────────┤
│ id: UUID (PK)                │          │ id: BIGINT (PK)              │
│ job_id: UUID (FK)            │          │ assignment_id: BIGINT (FK)   │
│ status: VARCHAR(32)          │          │ relative_path: TEXT          │
│ file_path: TEXT              │          │ state: VARCHAR(32)           │
│ ...                          │          │ ...                          │
└──────────────────────────────┘          └──────────────────────────────┘
```

---

## 2. Table Definition: `curation.projects`

```sql
CREATE TABLE IF NOT EXISTS curation.projects (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_code VARCHAR(32) NOT NULL UNIQUE,
    name VARCHAR(255) NOT NULL,
    description TEXT,
    task_type VARCHAR(64) NOT NULL DEFAULT 'OBJECT_DETECTION',
    target_labels JSONB NOT NULL DEFAULT '[]'::jsonb,
    target_count INTEGER NOT NULL DEFAULT 1000,
    status VARCHAR(32) NOT NULL DEFAULT 'DRAFT',
    created_by BIGINT REFERENCES annotation.users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_projects_status ON curation.projects(status);
CREATE INDEX IF NOT EXISTS idx_projects_code ON curation.projects(project_code);
CREATE INDEX IF NOT EXISTS idx_projects_created_at ON curation.projects(created_at DESC);
```

---

## 3. Schema Alterations for Foreign Key Relationships

### A. Collection Jobs Foreign Key
```sql
ALTER TABLE curation.jobs 
ADD COLUMN IF NOT EXISTS project_id UUID REFERENCES curation.projects(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_jobs_project_id ON curation.jobs(project_id);
```

### B. Annotation Datasets Foreign Key
```sql
ALTER TABLE annotation.datasets 
ADD COLUMN IF NOT EXISTS project_id UUID REFERENCES curation.projects(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_datasets_project_id ON annotation.datasets(project_id);
```

---

## 4. Query Performance & Aggregation Strategy

To power the Project Overview and Image Library efficiently across millions of assets:
1. **Project Aggregation View / Query:**
   ```sql
   SELECT 
       p.*,
       COUNT(DISTINCT j.id) AS total_jobs,
       COUNT(DISTINCT a.id) FILTER (WHERE a.status = 'accepted') AS curated_images_count,
       COUNT(DISTINCT ai.id) FILTER (WHERE ai.state = 'COMPLETED') AS annotated_images_count
   FROM curation.projects p
   LEFT JOIN curation.jobs j ON j.project_id = p.id
   LEFT JOIN curation.assets a ON a.job_id = j.id
   LEFT JOIN annotation.datasets d ON d.project_id = p.id
   LEFT JOIN annotation.assignments asn ON asn.dataset_id = d.id
   LEFT JOIN annotation.assignment_items ai ON ai.assignment_id = asn.id
   WHERE p.id = :project_id
   GROUP BY p.id;
   ```
2. **Project Image Library Pagination:**
   Indexed on `curation.assets(job_id, status)` joined to `curation.jobs(project_id)` allowing deterministic keyset pagination and filtering by source type, quality score, and date.
