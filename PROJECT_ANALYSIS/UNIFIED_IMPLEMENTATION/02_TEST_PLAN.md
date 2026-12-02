# 02: Comprehensive Verification & Test Plan

**Execution Phase:** Phase 1 – Unified Vision AI Data & Annotation Platform  
**Document Version:** 1.0.0  
**Date:** 2026-11-20  
**Architect:** Senior QA Engineer, System Test Architect & Integration Specialist  
**Workspace:** `/home/easemyai/Testing/unified_platform`

---

## 1. Test Strategy & Scope

The test plan provides comprehensive verification across four distinct testing levels:
1. **Unit & Domain Tests:** Validating state machines, schemas, password hashing, and token parsing in isolation.
2. **API & Integration Tests:** Validating FastAPI endpoints, database persistence, role-based access control, and Celery task execution.
3. **Compatibility Contract Tests:** Rigorous verification that every endpoint called by `local-app/annotator_agent/api_client.py` maintains exact behavioral parity.
4. **End-to-End System Tests:** Executing live multi-user workflows on the running Docker Compose stack (ingestion -> filtering -> NAS upload -> hand-off -> desktop annotation -> validation -> approval).

---

## 2. Test Suites & Verification Matrix

### 2.1 Unified Authentication & RBAC Test Suite (`tests/test_auth.py`)

| Test ID | Test Scenario | Execution & Assertion | Expected Result |
|---|---|---|---|
| **AUTH-01** | Valid credentials login | `POST /api/v1/auth/login` with correct username and password. | HTTP 200, JWT token returned, HTTP-only `nas_session` cookie set, `audit_events` row created. |
| **AUTH-02** | Invalid password rejection | `POST /api/v1/auth/login` with bad password. | HTTP 401 Unauthorized, no token issued, failed attempt recorded in audit log. |
| **AUTH-03** | Login brute-force rate limit | Send 6 rapid login requests from same IP. | First 5 requests processed; 6th returns HTTP 429 Too Many Requests via Redis rate limiter. |
| **AUTH-04** | Role-Based Access: Super Admin | Authenticate as `SUPER_ADMIN`. Query `/api/v1/users`, `/api/v1/curation/jobs`, `/api/v1/annotation/datasets`. | All requests return HTTP 200. |
| **AUTH-05** | Role-Based Access: Data Engineer | Authenticate as `DATA_ENGINEER`. Access `/api/v1/curation/jobs` (allowed) and `/api/v1/users` (forbidden). | Curation route returns HTTP 200; Admin users route returns HTTP 403 Forbidden. |
| **AUTH-06** | Role-Based Access: Annotation Manager | Authenticate as `ANNOTATION_MANAGER`. Access `/api/v1/annotation/datasets` (allowed) and `/api/v1/curation/credentials` (forbidden). | Annotation route returns HTTP 200; Credentials route returns HTTP 403 Forbidden. |
| **AUTH-07** | Role-Based Access: Annotator | Authenticate as `ANNOTATOR`. Access `/api/v1/assignments` (allowed) and `/api/v1/annotation/datasets` POST (forbidden). | Assignment query returns HTTP 200; Dataset creation returns HTTP 403 Forbidden. |
| **AUTH-08** | WebSocket Authentication | Connect to `/ws/jobs/{id}/progress` without token and with valid token. | Unauthenticated connection rejected with policy violation (1008); valid token connects (101). |

---

### 2.2 Desktop App Compatibility Test Suite (`tests/test_desktop_compat.py`)

| Test ID | Exact Legacy Path Called | Payload & Headers | Verification Gate |
|---|---|---|---|
| **COMPAT-01** | `POST /api/v1/auth/login` | `{"username": "annotator1", "password": "..."}` | Returns HTTP 200 with `access_token` and `token_type`. |
| **COMPAT-02** | `GET /api/v1/assignments` | Header `Authorization: Bearer <token>` | Returns HTTP 200 with list of active user assignments. |
| **COMPAT-03** | `GET /api/v1/datasets` | Header `Authorization: Bearer <token>` | Returns HTTP 200 with list of available datasets. |
| **COMPAT-04** | `GET /api/v1/nas/status` | Header `Authorization: Bearer <token>` | Returns HTTP 200 with `{"connected": true, ...}`. |
| **COMPAT-05** | `GET /api/v1/assignments/{id}/manifest` | Header `Authorization: Bearer <token>` | Returns HTTP 200 with valid batch manifest JSON. |
| **COMPAT-06** | `GET /api/v1/assignments/{id}/images/{file_id}` | Header `Authorization: Bearer <token>` | Streams binary image; header `X-File-Hash` matches computed SHA-256. |
| **COMPAT-07** | `GET /api/v1/assignments/{id}/bundle` | Header `Authorization: Bearer <token>` | Streams valid ZIP file containing images and manifest. |
| **COMPAT-08** | `POST /api/v1/submissions` | Single annotation payload with XAnyLabeling format | Validates schema, returns HTTP 200 `VALID`. |
| **COMPAT-09** | `POST /api/v1/submissions/bulk` | Bulk annotation items array | Validates all items atomically, returns HTTP 200. |
| **COMPAT-10** | `POST /api/v1/submissions/background` | Single background declaration payload | Inserts `background_declarations`, returns HTTP 200. |
| **COMPAT-11** | `POST /api/v1/submissions/background/bulk`| Bulk file IDs array | Declares multiple backgrounds, returns HTTP 200. |
| **COMPAT-12** | `POST /api/v1/heartbeat` | `{"device_identifier": "...", "active_assignment_id": 1}` | Renews lease expiration, returns HTTP 200. |
| **COMPAT-13** | `POST /api/v1/assignments/{id}/submit-completion`| Header `Authorization: Bearer <token>` | Transitions assignment to `PENDING_APPROVAL`, returns HTTP 200. |

---

### 2.3 Minimal Handoff Test Suite (`tests/test_handoff.py`)

| Test ID | Test Scenario | Execution & Assertion | Expected Result |
|---|---|---|---|
| **HANDOFF-01**| Trigger hand-off on completed job | `POST /api/v1/handoff/jobs/{job_id}/send-to-annotation` | Creates `annotation.datasets` record pointing to job NAS path, enqueues `CATALOG_SCAN` sync job, returns HTTP 201 with dataset details. |
| **HANDOFF-02**| Traceability link established | Query `annotation.dataset_sources` table. | Record exists linking `dataset_id` to `job_id`. |
| **HANDOFF-03**| Hand-off idempotency check | Execute hand-off endpoint twice on the same job. | Second call returns HTTP 200 with existing dataset record; does NOT create duplicate datasets. |
| **HANDOFF-04**| Incomplete job guard | Trigger hand-off on a job with status `RUNNING`. | Returns HTTP 400 Bad Request ("Job must be in COMPLETED status to send to annotation"). |
| **HANDOFF-05**| Bidirectional link display | Query `GET /api/v1/curation/jobs/{id}` and `GET /api/v1/annotation/datasets/{id}`. | Job detail includes `annotation_dataset_id`; Dataset detail includes `source_job_id`. |

---

### 2.4 Data Migration Verification Test Suite (`scripts/verify_migration.py`)

| Test ID | Migration Check | Verification Method | Pass Criteria |
|---|---|---|---|
| **MIG-01** | Table existence in `curation` | Query `information_schema.tables WHERE table_schema='curation'` | Exactly 10 tables exist. |
| **MIG-02** | Table existence in `annotation` | Query `information_schema.tables WHERE table_schema='annotation'` | Exactly 13 tables exist (including `dataset_sources`). |
| **MIG-03** | Row count parity | Compare row counts of legacy databases against new schemas. | 100% exact match across all tables. |
| **MIG-04** | Primary key checksum parity | Compute MD5/SHA checksum of ordered primary keys. | Checksums match between source and target tables. |
| **MIG-05** | Identity sequence alignment | Query `last_value` on PostgreSQL sequences in `annotation`. | `last_value >= MAX(id)` for all BigInteger PK tables. |
| **MIG-06** | Foreign key integrity | Execute query checking for orphan records in all FK relationships. | Zero orphan rows. |

---

## 3. End-to-End Operational Verification (8 Required Flows)

Before declaring Phase 1 complete, the running Docker Compose stack must execute the 8 end-to-end flows:

1. **User Provisioning:** `SUPER_ADMIN` logs in via React SPA, creates accounts for a `DATA_ENGINEER`, an `ANNOTATION_MANAGER`, and an `ANNOTATOR`.
2. **Data Sourcing Pipeline:** `DATA_ENGINEER` logs in, creates a job (e.g. query: "forklifts", target: 20 images, source: Roboflow or Web). Pipeline executes discovery, download, GPU relevance filtering on RTX A4000, deduplication, and transactional NAS upload with live WebSocket progress.
3. **Automated Hand-off:** On job completion, click "Send to Annotation". Dataset is created, catalog scan runs, and images appear in dataset view.
4. **Batch Assignment:** `ANNOTATION_MANAGER` logs in, views new dataset, and creates an assignment batch for `ANNOTATOR`.
5. **Workstation Annotation:** `ANNOTATOR` launches desktop app, logs in, claims batch, opens X-AnyLabeling, labels images, declares 1 background image, submits batch, and submits completion.
6. **Manager Approval & Audit:** `ANNOTATION_MANAGER` approves completion; `SUPER_ADMIN` views audit log verifying timestamps and user IDs for every step.
7. **Dataset Export Parity:** Curation export endpoint creates a valid ZIP archive of the harvested assets.
8. **Security Boundary Enforcement:** Verify that each role is rejected (HTTP 403 / UI hidden) from unauthorized views and APIs.
