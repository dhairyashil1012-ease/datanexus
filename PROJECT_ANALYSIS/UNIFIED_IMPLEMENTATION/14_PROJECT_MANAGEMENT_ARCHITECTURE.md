# 14 PROJECT MANAGEMENT ARCHITECTURE
**Unified Vision AI Platform: End-to-End Project Workflow Architecture**
**Date:** 2026-11-23

---

## 1. Architectural Vision & Objective

The **Project Management Layer** serves as the central orchestrating umbrella across the entire Vision AI lifecycle in the Unified Platform. Rather than treating Data Sourcing (Curation) and Annotation (NAS Annotation Platform) as detached, fragmented stages, a **Project** binds all downstream entities together:

```text
[ Project Definition ]
  - Task Type (Object Detection, Classification, Segmentation, etc.)
  - Target Classes / Labels (e.g. ["car", "truck", "pedestrian"])
  - Target Dataset Size (e.g. 5,000 images)
  - Lifecycle Status State Machine
          │
          ├──► [ Collection Jobs ] ── (YouTube, Kaggle, Roboflow, Crawlers)
          │         │
          │         ▼
          │    [ AI Curation Pipeline ] ── (YOLO-World, SAM 3.1, CLIP, Deduplication)
          │         │
          │         ▼
          ├──► [ Project Image Library ] ── (Aggregated Accepted Assets across jobs)
          │         │
          │         ▼
          ├──► [ Annotation Datasets & Slices ] ── (NAS-backed catalog directory structure)
          │         │
          │         ▼
          ├──► [ Annotator Assignments & Leases ] ── (Desktop App & X-AnyLabeling)
          │         │
          │         ▼
          ├──► [ QA Review & Acceptance Queue ] ── (Lead / Reviewer Accept/Reject)
          │         │
          │         ▼
          └──► [ Final Project Export / Publishing ] ── (YOLO, COCO, Pascal VOC export)
```

---

## 2. Core Entities & Lifecycle State Machine

### A. Project Status State Machine
```text
  [ DRAFT ] ────────► [ ACTIVE ] ────────► [ COLLECTION ]
                          ▲                      │
                          │                      ▼
                          │                 [ CURATION ]
                          │                      │
                          │                      ▼
                          └────────── [ READY_FOR_ANNOTATION ]
                                                 │
                                                 ▼
                                           [ ANNOTATION ]
                                                 │
                                                 ▼
                                             [ REVIEW ]
                                                 │
                                                 ▼
                                           [ COMPLETED ]
                                                 │
                                                 ▼
                                           [ ARCHIVED ]
```

1. **`DRAFT`**: Initial configuration of task type, label taxonomy, and target counts.
2. **`ACTIVE`**: Open for collection job creation and data sourcing.
3. **`COLLECTION`**: Active data ingestion occurring across connected external sources.
4. **`CURATION`**: Deduplication, relevance filtering, and quality thresholding in progress.
5. **`READY_FOR_ANNOTATION`**: Curated assets reach quota or milestone; ready to slice into annotation batches.
6. **`ANNOTATION`**: Datasets created, items leased to desktop annotators using X-AnyLabeling.
7. **`REVIEW`**: Completed annotations queued for supervisor review and quality assurance.
8. **`COMPLETED`**: Project targets achieved, verified, and exported.
9. **`ARCHIVED`**: Read-only historical record.

---

## 3. High-Level Subsystem Integration

### 1. Data Collection Integration
- Collection jobs (`curation.jobs`) explicitly accept a `project_id`.
- Multiple collection jobs can contribute to a single project (e.g., Job 1 from YouTube, Job 2 from Kaggle, Job 3 from internal camera streams).
- Assets inherit `project_id` through their parent collection job.

### 2. Project Image Library
- Aggregates all accepted assets (`curation.assets` where `status = 'accepted'`) across all jobs attached to the project.
- Exposes high-performance paginated queries, thumbnail streaming, source filtering, and quality scores.

### 3. Annotation Dataset & Assignment Linking
- Annotation datasets (`annotation.datasets`) are tagged with `project_id`.
- Datasets can be auto-spawned directly from selected subsets of the Project Image Library via the unified Handoff Service.
- Tasks dispatched to annotators retain full project traceability through X-AnyLabeling session manifests.

### 4. RBAC & Access Control
- `SUPER_ADMIN` & `DATA_ENGINEER`: Full project creation, schema editing, job orchestration, and publishing.
- `REVIEWER`: Access to Project Image Library, dataset slicing, and the Review Queue.
- `ANNOTATOR`: Assigned item access only via desktop client / local app.
