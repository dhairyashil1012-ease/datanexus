# DataNexus Platform — User Guide & Operational Manual

**Platform:** Unified Vision AI Data & Annotation Platform (DataNexus)  
**Version:** 1.0 Production-Ready Unified Merge  
**Target Audience:** Administrators, Data Curators, Annotators, Machine Learning Engineers  

---

## 1. System Overview & Access Points

DataNexus provides an integrated environment for the end-to-end computer vision lifecycle: data collection across public benchmarks, ML hubs, and web/video sources; automated curation (filtering, deduplication, thumbnail generation); NAS storage management; annotation task distribution; and visual review.

| Service | Endpoint / Access | Description |
|---|---|---|
| **Web Management UI** | `http://<server-ip>:80` or `http://localhost:8081` | Central unified React dashboard & project workspace |
| **Unified REST API** | `http://<server-ip>:8080/api/` or `/api/v1/` | FastAPI unified backend |
| **Desktop Client Gateway** | `http://<server-ip>:8080` | High-performance desktop annotator API |
| **Celery Flower Dashboard** | `http://<server-ip>:5555/flower` | Distributed worker monitoring |

### Default Credentials
- **Administrator Username:** `admin`
- **Default Password:** `AdminSecret123!`

---

## 2. Navigation Architecture

The web interface is organized into a clean, focused **5-section main sidebar**:

1. **Dashboard:** Global operational metrics (active projects, curated assets, certified labels, storage health).
2. **Projects:** Complete project registry and creation portal.
3. **Team:** Annotator, reviewer, and administrator user and device directory.
4. **Activity:** Audit log of all sync events, logins, and background operations.
5. **Settings:** Storage configuration, NAS explorer, API keys, and system diagnostics.

---

## 3. Administrator Workflow

### Step 1: Logging In
1. Navigate to `http://localhost:8081` (or your server's IP).
2. Enter your credentials (`admin` / `AdminSecret123!`).
3. Upon authentication, JWT session tokens are stored securely in `localStorage` (`nas_token`).

### Step 2: Creating a Project
1. In the sidebar, click **Projects**, then click **+ New Project**.
2. Complete the streamlined project setup form:
   - **Project Name (Required):** e.g., `Autonomous Vehicle Perception`
   - **Description:** Clear operational objectives (e.g., `Multi-source collection for daytime crosswalk detection`).
   - **Task Type (Optional):** Object Detection, Image Classification, Instance Segmentation, Keypoint.
   - **Target Classes / Labels:** Add category chips (e.g., `pedestrian`, `car`, `traffic_light`).
   - **Target Image Goal:** Set target collection count (e.g., `2500`).
3. Click **Create Project**. The system instantly creates the project and navigates to the Project Workspace.

---

## 4. Project Workspace (6 Dedicated Tabs)

Each project provides a dedicated workspace divided into 6 lifecycle tabs:

### Tab 1: Overview
- Real-time pipeline progress meters: Collection Progress % and Annotation Completion %.
- Statistical breakdown: Total Discovered, Curated, Labeled, and Pending Review.
- Active sourcing jobs with real-time status badges.

### Tab 2: Collect Data (Multi-Connector Ingestion)
1. Click **+ Collect Data**.
2. **Search Concept / Query:** Enter search terms (e.g., `urban pedestrian crossing`).
3. **Target Image Count:** Set required count (e.g., `500`).
4. **Source Connectors:** All 13 connectors are unchecked by default for explicit control:
   - *Public Benchmarks:* COCO Dataset, Open Images V7, Pascal VOC, Visual Genome, DAVIS, SUN RGB-D, nuScenes, KITTI Vision.
   - *ML Platforms:* Kaggle Datasets, Roboflow Universe.
   - *Web & Video:* Web Image Search, YouTube Video Frames.
   - *Enterprise Storage:* NAS Network Share.
5. **Storage Destination & NAS Explorer:**
   - Choose between **Local Workspace** (`/data/datasets`) or **NAS Network Storage**.
   - When selecting NAS, use the interactive **NAS Directory Explorer** to browse folders, traverse subdirectories, verify read/write access permissions, or create new directories on the fly.
6. Click **Launch Sourcing Job**. Celery worker processes asynchronously handle discovery, downloading, and GPU-accelerated curation.

### Tab 3: Asset Library
- Displays all ingested and curated images with live thumbnails.
- **Handling of Duplicates & Filtered Assets:** Assets rejected by CLIP relevance or SimSearch deduplication display crisp SVG status badges (`Relevance Rejected`, `Duplicate`), eliminating broken image icons.
- **Filtering & Search:** Filter by source type (e.g., `YouTube`, `Roboflow`, `COCO`) or curation status (`ACCEPTED`, `REJECTED`, `DUPLICATE`).
- **Selection for Annotation:** Select individual assets or batch-select images and click **Prepare for Annotation**.

### Tab 4: Annotation Management
- Review active assignments, assigned annotator usernames, allocation counts, and progress ratios.
- Click an assignment to view individual item status or track workstation sync activity.

### Tab 5: Review Queue (Quality Assurance)
1. When desktop annotators submit completed work, items populate the **Review Queue**.
2. Each submission displays the image thumbnail with overlaid bounding annotations, the annotator's username, and submission timestamp.
3. Review decisions:
   - **Accept:** Moves the asset into the certified labeled dataset.
   - **Reject:** Prompts for a rework reason and returns the task to the annotator.

### Tab 6: Reports & Export
- **Export Formats:** One-click dataset exports in:
  - YOLO Format (`.zip` containing `images/` and `.txt` label files)
  - COCO JSON Format (`.zip` containing `annotations.json`)
  - Pascal VOC XML (`.zip` containing XML annotations)
- **Operational Sync Log:** Verifies end-of-day workstation synchronization records and un-synced warning policies.

---

## 5. Annotator Desktop Workflow

The standalone Python annotator application (`desktop-app/` / `local-app/`) operates seamlessly against port `8080`:

1. **Launch Desktop App:**
   ```bash
   python local-app/desktop_app.py --server http://localhost:8080
   ```
2. **Login:** Log in with assigned annotator credentials.
3. **Pull Assigned Batch:**
   - The desktop client contacts `/api/datasets` and downloads the assigned batch of images and current annotation schema.
4. **Annotate:**
   - Draw bounding boxes, assign classes, and save annotations locally.
5. **Sync Work to Server:**
   - Click **Submit / Synchronize**. Annotations are transmitted back to the server and automatically queued for review.

---

## 6. Storage & NAS Management

Navigate to **Settings -> Storage** to manage network storage:
- **Interactive NAS Explorer:**
  - Browse directory hierarchy using breadcrumb navigation.
  - Test read/write connectivity before running large collection jobs.
  - Create new storage directories without leaving the platform.
- **API Credentials:** Manage secure API keys for Kaggle, Roboflow, and YouTube ingestion.
