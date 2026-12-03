# 7. Multi-Label Curation & Annotation Implementation Report

## 1. Original Problem
In a multi-label project such as **Fire and Smoke Detection** (labels: `Fire`, `Smoke`), images sourced from separate searches (`Fire` search, `Smoke` search) or multi-label queries (`"Fire, Smoke"`) frequently contain both classes and multiple instances of each class.

## 2. Existing Implementation Limitations & 3. Root Cause
1. **SAM 3.1 Auto-Annotation (`backend/app/handoff/auto_annotate.py`):**
   - Only ran `Sam3Verifier.infer_concept()` once using `job.query` instead of iterating over the project's taxonomy (`["Fire", "Smoke"]`).
   - Hardcoded class ID `0` in YOLO `.txt` and `AiPrediction.class_id`.
   - Overwrote existing source YOLO shape labels with `job.query` regardless of `cls_id`.
   - Inserted duplicate `AiPrediction` rows (once in the SAM loop and again in the post-loop).
   - Did not write `classes.txt` for X-AnyLabeling.
2. **Multi-Label Filtering (`backend/app/curation/filtering/sam3_filter.py`):**
   - `Sam3Verifier.evaluate_asset()` split on `" AND "` and `" OR "`, but not on `","` (e.g., `"Fire, Smoke"` from `ProjectService.create_project_job()`).
3. **Cross-Job Deduplication & Provenance (`filtering_tasks.py`, `canonical_selector.py`):**
   - `run_deduplication()` only deduplicated within a single `job_id`, so identical images downloaded by separate `Fire` and `Smoke` jobs in the same project became duplicate canonical assets.
   - `CanonicalSelector.apply_duplicate_relationship()` did not track unverified `source_labels` and `source_job_ids` separately from verified annotations.
4. **Dataset Export (`backend/app/project/export_engine.py`):**
   - `_gather_project_data()` only read `AnnotationSubmission` and ignored `AnnotationReview.annotation_data` or `.json` sidecars when no human submission existed yet.
   - `_export_yolo_detection()` and `_export_yolo_segmentation()` silently mapped unknown labels to class `0`.
   - `_export_classification()` broke on the first matching class, dropping multi-label tags.

## 4. New Multi-Label Workflow Architecture

```mermaid
flowchart LR
    P["Project (Fire, Smoke)"] --> J1["Job 1: Fire Search"] & J2["Job 2: Smoke Search"]
    J1 & J2 --> F["SAM 3.1 Filter (OR across labels)"]
    F --> D["Project-Scoped Dedup (SHA256 + pHash/CLIP)\nCanonical Asset + Merged source_labels"]
    D --> H["Handoff -> Auto-Annotate\nLoop taxonomy [0: Fire, 1: Smoke]\nWrite classes.txt, JSON, YOLO TXT, AiPrediction"]
    H --> A["X-AnyLabeling (local-app)\nMulti-class & multi-instance shapes[]"]
    A --> R["AnnotationReview / Submissions"]
    R --> E["ExportEngine\nYOLO Det/Seg, COCO, Multi-Label Cls"]
```

## 5. Database & Migration Summary
- **Migrations:** `0003_project_centric_refactor` (unchanged, `head`). No destructive schema changes were needed because `curation.assets.classes` (JSONB), `curation.assets.asset_metadata` (JSONB), `curation.ai_predictions`, `curation.annotation_reviews`, and `annotation.annotation_submissions` already support multi-label arrays and per-instance records.
- **Provenance Representation:** `asset_metadata["source_labels"]` and `asset_metadata["source_job_ids"]` store unverified search provenance separately from verified `AiPrediction` / `AnnotationReview` / `AnnotationSubmission` instances.

## 6–14. Component Changes Implemented
- **Data Sourcing & Deduplication (`filtering_tasks.py`, `canonical_selector.py`):** `run_deduplication()` now checks exact SHA256 matches against prior accepted/promoted assets in the same `project_id`, merging `classes`, `source_labels`, `source_job_ids`, and `merged_provenance` onto the canonical asset.
- **Curation Filtering (`sam3_filter.py`):** `evaluate_asset()` now treats comma-separated multi-label queries (`"Fire, Smoke"`) with OR-semantics, preserving images that contain Fire, Smoke, or both.
- **Auto-Annotation (`auto_annotate.py`):** Added `_resolve_taxonomy_labels()`, loops over every class `(cls_id, label_name)` reusing the SAM 3.1 image state, maps source YOLO `cls_id` to taxonomy names, writes `classes.txt`, and persists one `AiPrediction` per shape.
- **Desktop / Sync / Review:** Verified `local-app`, `validate_xanylabeling_schema()`, `sync_worker/transfer.py`, and `ProjectService.review_action()` already preserve full `shapes[]` arrays with multiple classes and instances; `classes.txt` is now generated on handoff.
- **Export (`export_engine.py`):** `_gather_project_data()` falls back to `AnnotationReview.annotation_data` and `.json` sidecars; YOLO detection/segmentation skip unknown labels instead of mapping to `0`; `_export_classification()` exports all matched labels in `manifest.csv` and `manifest.jsonl`.

## 15. Files Modified / Added
1. `backend/app/curation/filtering/sam3_filter.py`
2. `backend/app/curation/filtering/canonical_selector.py`
3. `backend/app/curation/tasks/filtering_tasks.py`
4. `backend/app/handoff/auto_annotate.py`
5. `backend/app/project/export_engine.py`
6. `backend/tests/test_multi_label_pipeline.py` (new)
7. `project_documentation/06_MULTI_LABEL_GAP_ANALYSIS.md` (new)
8. `project_documentation/07_MULTI_LABEL_IMPLEMENTATION.md` (new)

## 16. Database Migrations
- Current Alembic head verified inside `unified_api`: `0003_project_centric_refactor (head)`. No new migration required.

## 17–18. Testing Performed & Results
Executed inside `unified_api` container against PostgreSQL `unified_platform`:
```bash
docker exec unified_api uv run --no-sync --with pytest python -m pytest /tmp/test_multi_label_pipeline.py -v
```
- **Result:** **6 passed in 1.95s** (covering all 12 scenarios + multi-label filtering):
  - `test_export_scenarios_1_through_6_and_12` — **PASSED** (TESTS 1–6, 10, 12)
  - `test_multi_label_segmentation_and_classification_export` — **PASSED** (TEST 10)
  - `test_duplicate_image_across_searches_preserves_provenance` — **PASSED** (TEST 7)
  - `test_desktop_xanylabeling_submission_preserves_multi_label_shapes` — **PASSED** (TEST 8)
  - `test_auto_annotate_multi_label_and_single_label_compat` — **PASSED** (TESTS 9, 11)
  - `test_sam3_comma_separated_multi_label_filtering` — **PASSED** (TEST 13)
- Regression check on `backend/tests/test_handoff.py`: `test_handoff_api_endpoints_and_rbac` **PASSED**; `test_handoff_creation_and_idempotency` **FAILED** (pre-existing assertion expecting `catalog_scan_job_id is not None`, whereas `handoff/service.py` intentionally sets it to `None`).

## 19. Remaining Limitations & 20. Deployment Notes
- **Mocked SAM 3.1 in Unit Tests:** `test_auto_annotate_multi_label_and_single_label_compat` and `test_sam3_comma_separated_multi_label_filtering` mock `Sam3Verifier` inference; live GPU inference requires `worker-gpu` (`docker compose --profile gpu up -d`).
- **Deployment:** Because `./backend/app` is bind-mounted into `unified_api`, `unified_worker_io`, `unified_worker_gpu`, and `unified_sync_worker`, restart the workers to load the updated Python modules:
  ```bash
  docker compose restart api worker-io worker-gpu sync-worker
  ```
