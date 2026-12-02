# DataNexus System Audit & Architecture Analysis

## 1. Existing Architecture Overview

DataNexus is an AI data collection, curation, and annotation platform operating as a unified full-stack system:
- **Frontend**: React 18, Vite 6, TypeScript, React Query (TanStack Query v5), Radix UI primitives, Lucide React icons, Tailwind CSS, React Router v6.
- **Backend API**: FastAPI / Python 3.13, SQLAlchemy 2.0 ORM, Pydantic v2 schemas, PostgreSQL 16 (schemas: `curation`, `annotation`).
- **Distributed Processing & Queues**: Celery 5.x on Redis 7:
  - `orchestration`: lifecycle watchdog, batch state machine, candidate window progression.
  - `discovery`: connector discovery and catalog queries.
  - `download`: bounded HTTP / API item retrieval and raw storage.
  - `filtering`: GPU worker running SAM 3.1 (Meta SAM3 multiplex checkpoint) and VLM (SmolVLM / Qwen2-VL).
  - `standardize`: candidate standardization, image checksums, perceptual hashing (pHash), CLIP embedding computation.
  - `cleanup`: local scratch workdir recycling.
- **Storage Tier**: Dual-mode storage:
  - Local SSD staging `/app/staging/`
  - Network Attached Storage (NAS) accessed via SFTP / rclone with config `/app/secrets/rclone.conf`.
- **Desktop Annotation Workstation**: Standalone Tkinter/Python app communicating with annotation APIs over HTTP and direct NAS mount.

---

## 2. Existing Project Workflow

- **Project Model (`curation.projects`)**:
  - Fields: `id`, `project_code`, `name`, `description`, `task_type`, `target_labels` (JSONB), `target_count`, `status`, `created_by`, `created_at`, `updated_at`.
- **Project Creation (`frontend/src/pages/projects/ProjectNewPage.tsx`)**:
  - Previously a basic single-page form collecting Project Name, Description, Target Label Taxonomy, Task Type (Object Detection, Segmentation, Classification, OCR), and Curated Goal.
  - Lacked integrated NAS path selection, class taxonomy customization (synonyms, prompts, class IDs), storage destination validation, and automatic project folder provisioning.
- **Project Workspace (`frontend/src/pages/projects/ProjectDetailPage.tsx`)**:
  - Tabbed interface (Overview, Data Sourcing, Datasets, Assignments, Settings).
  - Had disconnected dialogs for launching collection jobs where users had to re-specify search queries, destination paths, and connector selections.

---

## 3. Existing Collection Workflow

- **Collection Jobs (`curation.jobs`)**:
  - Independent entity with status (`draft`, `scheduled`, `discovering`, `running`, `cancelling`, `completed`, `completed_partial`, `failed`).
  - Supports 12 connectors: COCO, Open Images, Pascal VOC, Visual Genome, DAVIS, SUN RGB-D, nuScenes, KITTI, Kaggle, Roboflow, Web Image Search, YouTube Video Frames.
  - Executed via progressive candidate windows (`CandidateWindow`) and bounded image batches (`ImageBatch`).
  - **Identified Gap**: Collection jobs were previously treated as standalone jobs with their own NAS paths and queries, rather than children belonging to an umbrella project workspace inheriting its task contract and storage location.

---

## 4. Existing NAS Integration Workflow

- **Configuration**: `secrets/rclone.conf` or environment credentials (`SFTP_HOST`, `SFTP_PORT`, `SFTP_USER`, `SFTP_PASS`, `SFTP_KEY`).
- **Connector**: `app.curation.connectors.nas.sftp_client.SftpClient` and `LocalStagingManager`.
- **Directory Browsing**: `/api/v1/nas/browse` traverses directories on the remote NAS server.
- **Directory Creation**: `/api/v1/nas/mkdir` creates remote folders via SFTP `mkdir_p`.
- **Identified Gap**: Users had to browse and select NAS folders inside a modal when creating a collection run rather than configuring it once during Project Creation with automated folder provisioning (`<main_nas_dir>/<project_name>`).

---

## 5. Existing AI Inference Workflow

- **SAM 3.1 Multiplex Foundation Model**:
  - Hosted on `unified_worker_gpu` (CUDA-enabled).
  - Checkpoint: `/root/.cache/huggingface/hub/models--research21--sam3.1/snapshots/3bd4a45137d9db4cb21c0119e7eb67deb69e339f/sam3.1_multiplex.pt`.
  - Inference via `infer_concept()` producing `boxes`, `masks`, `scores`.
  - **Identified Gap**: Predictions were only used for binary accept/reject verdicts during candidate download. Raw bounding boxes and polygon masks were not persisted in a canonical prediction table for interactive review and task-specific dataset generation.

---

## 6. Existing Database Relationships

- `curation.projects`: Parent container.
- `curation.jobs`: Collection jobs linked via `project_id`.
- `curation.job_source_tasks`: Source workers per job (`web`, `kaggle`, `youtube`, etc.).
- `curation.image_batches`: Batches of assets.
- `curation.candidate_windows`: Window buffer holding candidate reservations.
- `curation.assets`: Kept image assets (`nas_path`, `phash`, `embedding`, `status`).
- `annotation.datasets`: Annotation datasets linked via `project_id`.
- `annotation.dataset_files`: Files in annotation datasets (images, JSON, TXT).
- `annotation.assignments`: Tasks allocated to human annotators.
- **Missing Entities**: Canonical AI Prediction records (`curation.ai_predictions`), Annotation Revisions / Approvals (`curation.annotation_reviews`).

---

## 7. Existing Frontend Components

- `src/pages/projects/ProjectNewPage.tsx`: Project creation form.
- `src/pages/projects/ProjectDetailPage.tsx`: Project dashboard and overview.
- `src/components/nas/NasDirectoryBrowser.tsx`: NAS file browser dialog.
- `src/components/jobs/JobCreateDialog.tsx` & `JobCreatePage.tsx`: Data collection launcher.
- `src/pages/annotation/ReviewPage.tsx` & `DatasetDetailPage.tsx`: Annotation inspection.

---

## 8. Functional Issues Identified

1. **Disconnected Workflows**: Projects, Collection Jobs, Datasets, and Assignments lived in disparate siloed tabs and routes.
2. **Task Contract Not Respected**: Projects defined a `task_type`, but collection runs did not automatically enforce the corresponding annotation output format.
3. **Transient AI Predictions**: SAM 3.1 inference outputs (masks, boxes, confidence scores) were discarded after filtering rather than saved for human annotation review.
4. **Manual NAS Folder Setup**: Users had to re-navigate and pick NAS storage directories for each collection run.
5. **Collection Run Stall Risk**: Non-terminal states (`completed_partial`, `window_waiting`) previously risked deadlocking orchestrator checkpoints.

---

## 9. Missing Functionality

1. Multi-step Project Creation Wizard with Annotation Task Selection, Taxonomy Customizer (Synonyms, Prompts, IDs), and Automated NAS Project Directory Provisioning.
2. Unified Project Workspace containing Overview, Data Sources, Collection Runs, AI Processing, Annotation Review, Dataset, Dataset Versions, Export, and Settings.
3. Central Task-Aware Annotation Pipeline enforcing single-task outputs (Bounding Boxes for Object Detection, Masks for Segmentation, Labels for Classification, Text for OCR).
4. Interactive Task-Adaptive Annotation Review & Visual Editor inside the Project Workspace.
5. Project-level and run-level AI configurations (distinct SAM 3 detection confidence threshold vs mask binarization threshold, VLM controls).

---

## 10. Refactoring Roadmap

- **Step 1**: Database schema enhancements: Create `ai_predictions` and `annotation_reviews` tables, update project configuration models.
- **Step 2**: Backend Project Service & NAS Auto-Provisioning: Enhance `ProjectService` to validate tasks, create project folders on NAS automatically, and manage project-level settings.
- **Step 3**: SAM3 Prediction Persistence & Task Contracts: Persist canonical predictions during inference; enforce task-specific annotation generation.
- **Step 4**: Project Creation Wizard: Implement a 5-step wizard in the frontend with NAS auto-provisioning.
- **Step 5**: Project-Centric Workspace: Transform `ProjectDetailPage` into a 9-tab integrated hub.
- **Step 6**: Task-Adaptive Visual Editor & Dataset Export: Support reviewing, editing, approving annotations, and exporting task-matching dataset formats.
- **Step 7**: Automated Verification & Final Engineering Report.
