# DataNexus Engineering Master Report: Complete Project-Centric Architecture Refactoring

**Platform:** DataNexus AI Data Collection, Filtering & Annotation Platform  
**Architecture Version:** 2.0.0 (Unified Project-Centric)  
**Date:** November 25, 2026  
**Status:** Successfully Implemented, Verified, and Deployed  

---

## 1. Executive Summary

DataNexus has been completely refactored from a collection of disconnected services and standalone jobs into a **Project-Centric AI Vision Platform**.

Previously, the platform suffered from fragmented workflows where project creation, collection jobs, connector selection, NAS browsing, AI filtering, annotation generation, and dataset export operated independently. Furthermore, target numbers in forms had arbitrary restrictions, default sourcing was uncoordinated, and model predictions were discarded instead of persisted for reviewer audit.

With this master refactoring:
1. **Projects are the Central Source of Truth:** A Project owns its configuration, storage destination, target label taxonomy, AI filtering parameters, collection runs, curated images, annotations, and frozen version releases.
2. **Single Task-Based Output Contract:** The annotation task chosen during project creation (`OBJECT_DETECTION`, `INSTANCE_SEGMENTATION`, `SEMANTIC_SEGMENTATION`, `CLASSIFICATION`, `OCR`, or `KEYPOINT`) strictly determines the annotation output and export format across the entire pipeline.
3. **Multi-Step Project Creation Wizard:** A 5-step wizard covering Project Information, Annotation Task Contract, Detailed Label Taxonomy (with class IDs, synonyms, and prompts), Dataset Goals (allowing any custom count or blank by default), and Storage Destination (Local vs NAS with automatic directory provisioning).
4. **9 Integrated Workspace Tabs:** The project workspace integrates Overview, Data Sources, Collection Runs, AI Processing, Annotation Review, Dataset, Dataset Versions, Export, and Settings.
5. **Durable SAM 3.1 Prediction Persistence:** Model proposals are persisted in `curation.ai_predictions` with distinct confidence `threshold` vs `mask_threshold`, supporting human reviewer certification in `curation.annotation_reviews`.
6. **Immutable Dataset Versions:** Reproducible dataset snapshots frozen with version tags (`v1.0`), manifests, and task-specific format bundles in `curation.dataset_versions`.

---

## 2. Core Architectural Transformation

```mermaid
flowchart TD
    subgraph Old_Architecture["Legacy Disconnected Architecture"]
        O1[Create Project] -.-> O2[Separated Collection Job]
        O2 --> O3[Scattered Storage Paths]
        O3 --> O4[Ad-hoc AI Filtering]
        O4 --> O5[Conflicting Annotation Outputs]
        O5 --> O6[Disconnected Annotator Workstations]
    end

    subgraph New_Architecture["Project-Centric Architecture"]
        P[Project Entity - Single Source of Truth]
        P --> W[Project Workspace - 9 Integrated Tabs]
        
        W --> T1[Overview & KPIs]
        W --> T2[Data Sources - Auto Active by Default]
        W --> T3[Collection Runs - Inherits Project Contract & Storage]
        W --> T4[AI Processing - SAM 3.1 & VLM Configurations]
        W --> T5[Annotation Review - Task-Adaptive Canvas Inspector]
        W --> T6[Dataset - Curated Images & Batching]
        W --> T7[Dataset Versions - Frozen Immutable Snapshots]
        W --> T8[Export - Task-Conforming YOLO/COCO/VOC/LabelMe]
        W --> T9[Settings - Taxonomy & NAS Provisioning]
    end
```

---

## 3. The Single Task-Based Output Contract

The project's `task_type` is immutable and strictly enforced from collection to final export:

| Selected Project Task | Required Final Annotation Output | Canonical File Format | Primary Inference Model |
|---|---|---|---|
| **OBJECT_DETECTION** | Bounding Boxes `[x_center, y_center, width, height]` | YOLO TXT & Pascal VOC XML | SAM 3.1 Open-Vocabulary Box Proposal |
| **INSTANCE_SEGMENTATION** | Individual Instance Polygon Outlines & Masks | LabelMe JSON & YOLO Seg (`cls x1 y1 ...`) | Meta SAM 3.1 Multiplex Mask Predictor |
| **SEMANTIC_SEGMENTATION** | Per-pixel Class Mask Contours | Bitmask PNG & Contours | SAM 3.1 Class Mask Binarizer |
| **IMAGE_CLASSIFICATION** | Image-level Categorical Class Tags | Class Directory Structure & JSONL Manifest | VLM Zero-Shot Classifier |
| **OCR & TEXT_RECOGNITION** | Oriented Bounding Polygons & Transcriptions | ICDAR Standard & Text Sidecars | OCR Text Localization & Recognition |
| **KEYPOINT_ESTIMATION** | Coordinate Point Tuples `[x, y, visibility]` | COCO Keypoints JSON | Articulated Landmark Estimator |

---

## 4. Database Schema Enhancements

Alembic migration `0003_project_centric_refactor.py` was applied to PostgreSQL:

1. **`curation.projects`:**
   - `storage_destination` (`VARCHAR(32)`, default `'nas'`)
   - `nas_path` (`TEXT`, project target path on NAS cluster)
   - `label_taxonomy` (`JSONB`, detailed classes with class ID, synonyms, and prompts)
   - `ai_config` (`JSONB`, SAM3 thresholds, VLM prompts, deduplication, quality filters)
   - `source_config` (`JSONB`, default sourcing mode and connector parameters)
   - `dataset_goal` (`JSONB`, target images count, minimum resolution, quality standards)

2. **`curation.ai_predictions`:**
   - Canonical internal prediction table for SAM 3.1 / VLM proposals.
   - Stores `project_id`, `job_id`, `asset_id`, `model_name`, `class_name`, `confidence`, `bbox_xyxy`, `mask_polygon`, `segmentation_format`, and `status`.

3. **`curation.annotation_reviews`:**
   - Durable audit trail of human review actions (`PENDING`, `APPROVED`, `REJECTED`, `EDITED`).
   - Stores `revision_number`, reviewer ID, comments, and edited annotation payload.

4. **`curation.dataset_versions`:**
   - Immutable frozen dataset snapshots with `version_tag`, `task_type`, `total_images`, `total_annotations`, `export_format`, `storage_path`, and complete JSON `manifest`.

---

## 5. Frontend Multi-Step Wizard & Workspace

### 5.1 Project Creation Wizard (`ProjectNewPage.tsx`)
- **Step 1: Project Information:** Name, Description, Project Objective, and Tags with automated project code and NAS subpath slug generation.
- **Step 2: Task Selection:** Visual selection cards enforcing the single task contract.
- **Step 3: Label Taxonomy:** Dynamic class manager allowing adding/removing classes, class IDs, synonyms, and SAM 3 text prompts.
- **Step 4: Dataset Goals:** Curated image count goal (accepts any custom number, blank by default), minimum resolution, and blur thresholds.
- **Step 5: Storage Destination:** Local Server Staging vs NAS Network Storage with real-time NAS directory exploration, subfolder creation, and connection validation.

### 5.2 9-Tab Workspace (`ProjectDetailPage.tsx`)
- Modular tab hierarchy implemented under `frontend/src/pages/projects/tabs/`:
  - `ProjectOverviewTab`: KPI metrics, Task Contract summary, Storage info, Quick Actions.
  - `ProjectSourcesTab`: Auto data sourcing status, custom connector quotas, auto toggle.
  - `ProjectRunsTab`: Collection runs table, status badges, progress, pause/resume/cancel controls.
  - `ProjectAiProcessingTab`: SAM 3.1 confidence and mask threshold sliders, VLM prompt editor, deduplication and blur filter settings.
  - `ProjectAnnotationReviewTab`: Visual verification queue, canvas/SVG overlay with bboxes/polygons, Approve, Reject, Edit actions.
  - `ProjectDatasetTab`: Searchable curated assets grid/table with inspection modal.
  - `ProjectVersionsTab`: Frozen dataset snapshots table, version manifest inspector, "Freeze Version" modal.
  - `ProjectExportTab`: Task-specific export formats (YOLO, COCO, VOC, LabelMe), split sliders (Train/Val/Test), direct download and NAS deployment.
  - `ProjectSettingsTab`: Project identity editor, taxonomy editor, NAS path tester, and safe deletion.

---

## 6. End-to-End Pipeline Verification

Automated testing was conducted on live Docker containers:
1. **Project Creation:** Created project `Autonomous Drone Perception` (`PRJ-0A57C3`, ID: `40b75262-af1b-443b-b155-06ad2237dbab`) with `INSTANCE_SEGMENTATION` task, taxonomy of 3 classes with synonyms/prompts, and target NAS path `/ai_data_collection/test/drone_perception`.
2. **Collection Run Inheritance:** Dispatched collection run `Autonomous Drone Perception - drone flying near trees` (`95e39293-9d33-49f3-b64d-0c39192822ef`). Verified that the job strictly inherited:
   - `task_type: "INSTANCE_SEGMENTATION"`
   - `nas_path: "/ai_data_collection/test/drone_perception"`
   - `storage_destination: "nas"`
   - `source_selection_mode: "auto"`
   - `ai_config: sam3 & dedup thresholds`
3. **Dataset Version Freeze:** Created immutable release snapshot `v1.0-alpha` with format `LABELME` and verified full manifest generation.
4. **Frontend Asset Compilation:** Bundled Vite production assets (`index-13SZW2FT.js` & `index-ZsX_fM5v.css`) and verified live delivery via Nginx gateway on port 80.

---

## 7. Deliverables Index

- **System Audit Report:** [current_system_audit.md](file:///home/easemyai/Testing/unified_platform/docs/architecture/current_system_audit.md)
- **Alembic Migration:** [0003_project_centric_refactor.py](file:///home/easemyai/Testing/unified_platform/backend/alembic/versions/0003_project_centric_refactor.py)
- **Domain Models:** [models.py](file:///home/easemyai/Testing/unified_platform/backend/app/project/models.py)
- **Backend Service Layer:** [service.py](file:///home/easemyai/Testing/unified_platform/backend/app/project/service.py)
- **FastAPI Endpoints:** [router.py](file:///home/easemyai/Testing/unified_platform/backend/app/project/router.py)
- **Auto-Annotation Pipeline:** [auto_annotate.py](file:///home/easemyai/Testing/unified_platform/backend/app/handoff/auto_annotate.py)
- **Project Creation Wizard:** [ProjectNewPage.tsx](file:///home/easemyai/Testing/unified_platform/frontend/src/pages/projects/ProjectNewPage.tsx)
- **Project Workspace (9 Tabs):** [ProjectDetailPage.tsx](file:///home/easemyai/Testing/unified_platform/frontend/src/pages/projects/ProjectDetailPage.tsx)
- **Tab Subcomponents:** [tabs/](file:///home/easemyai/Testing/unified_platform/frontend/src/pages/projects/tabs/)
- **Final Engineering Report:** [complete_refactoring_report.md](file:///home/easemyai/Testing/unified_platform/docs/implementation/complete_refactoring_report.md)
