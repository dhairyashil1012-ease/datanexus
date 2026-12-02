# DataNexus Dynamic Annotation Batching Specification & Guide

## 1. Overview & Architecture
The DataNexus Annotation subsystem has been fully decoupled from arbitrary fixed-page selection and 1-to-1 batch generation limits. Administrators and Super Admins have complete control over:
1. **Selection Scope:** Select individual images across multiple pages, select the entire visible page, or select all matching eligible assets across the entire database pool (e.g. 100, 127, 500+ images) with persistent selection state.
2. **Batch Sizing & Distribution:** Specify the exact number of images per batch (e.g. 50 images per batch). The system automatically slices the selected pool into non-overlapping batches (e.g. 127 assets with size 50 yields 50 + 50 + 27 = 3 batches), preventing duplicate image allocations.
3. **Assignment Decoupling:** Batches can be immediately assigned to a specific annotator or created in `DRAFT`/`UNASSIGNED` status for future assignment.

---

## 2. API Endpoints

### A. Asset Eligibility Summary
`GET /api/v1/projects/{project_id}/assets/eligibility`
- **Query Parameters:** `status` (optional), `source_type` (optional), `search` (optional).
- **Response:**
```json
{
  "project_id": "a6cc63d3-504f-4c3b-aeb0-2e63788c4fae",
  "total_assets": 127,
  "eligible_assets": 76,
  "assigned_assets": 39,
  "completed_assets": 0,
  "excluded_assets": 51,
  "eligible_asset_ids": ["uuid-1", "uuid-2", "..."]
}
```

### B. Dynamic Batch Creation
`POST /api/v1/projects/{project_id}/batches`
- **Request Body:**
```json
{
  "images_per_batch": 50,
  "batch_title_prefix": "Batch",
  "annotator_user_id": 1,
  "select_all_matching": true,
  "asset_ids": null
}
```
- **Response:**
```json
{
  "project_id": "a6cc63d3-504f-4c3b-aeb0-2e63788c4fae",
  "dataset_id": 82,
  "dataset_name": "ball-ball-380f",
  "total_images_batched": 76,
  "images_per_batch_requested": 50,
  "total_batches_created": 2,
  "batches": [
    {
      "batch_index": 1,
      "title": "Batch 1",
      "assignment_id": 5,
      "dataset_id": 82,
      "item_count": 50,
      "annotator_id": 1,
      "status": "READY"
    },
    {
      "batch_index": 2,
      "title": "Batch 2",
      "assignment_id": 6,
      "dataset_id": 82,
      "item_count": 26,
      "annotator_id": 1,
      "status": "READY"
    }
  ]
}
```

---

## 3. UI Workflow
1. Navigate to **Projects -> [Project Name] -> Asset Library**.
2. Filter or search assets as desired. Use the selection ribbon:
   - **Select Current Page:** Adds visible images on the active page to the selection.
   - **Select All Matching:** Selects all eligible assets in the project (across all pages).
   - **Clear Selection:** Resets selection.
3. Click **Prepare Dynamic Batches (N)**.
4. In the dialog:
   - Enter **Images Per Batch** (e.g. 50).
   - Preview the live batch breakdown (e.g. Batch 1: 50, Batch 2: 26).
   - Choose an annotator or leave unassigned.
   - Click **Create Batches**.
5. The view switches to the **Annotation** tab displaying the newly partitioned batches.
