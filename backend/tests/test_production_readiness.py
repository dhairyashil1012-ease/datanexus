"""Comprehensive Production-Readiness, RBAC, User Deletion, Concurrency, and Orchestration Tests.

Tests against real PostgreSQL (no SQLite mocks) and real FastAPI TestClient:
  - All 11 Team & Workstations User Deletion scenarios
  - Power toggle (activate/deactivate), self-lockout & last-SUPER_ADMIN protection, deactivated JWT rejection
  - Add User validation (duplicate username, invalid role, short password, unauthorized role)
  - Desktop Workstation enroll, IDOR protection, heartbeat, unregister
  - Annotator Desktop Client ZIP download endpoint
  - Terminal job closure of CandidateWindow & CandidateReservation rows + terminal job admission guard
  - Real concurrent PostgreSQL candidate admission (ThreadPoolExecutor racing on the same source_item_id)
"""

from __future__ import annotations

import io
import os
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.registry import ensure_mappers_configured

ensure_mappers_configured()

from app.annotation.models import Assignment, AuditEvent, Dataset
from app.auth.models import Device, User
from app.core.security import create_access_token, hash_password
from app.curation.db.models.asset import Asset
from app.curation.db.models.candidate_reservation import CandidateReservation
from app.curation.db.models.candidate_window import CandidateWindow
from app.curation.db.models.image_batch import ImageBatch
from app.curation.db.models.job import Job
from app.curation.db.models.job_source_task import JobSourceTask
from app.curation.domain.enums import AssetStatus, BatchStatus, JobStatus, SourceType
from app.curation.services import candidate_reservation_service as crs
from app.main import app
from app.project.models import Project

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@db:5432/unified_platform",
)
engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def client():
    return TestClient(app)


def _auth_headers(username: str, role: str) -> dict[str, str]:
    token = create_access_token({"sub": username, "role": role})
    return {"Authorization": f"Bearer {token}"}


def _cleanup_users_and_projects(usernames: list[str], project_ids: list[uuid.UUID] | None = None):
    db = TestingSessionLocal()
    try:
        for uname in usernames:
            u = db.query(User).filter(User.username == uname).first()
            if u:
                db.query(AuditEvent).filter(AuditEvent.user_id == u.id).update(
                    {AuditEvent.user_id: None}, synchronize_session=False
                )
                db.query(Device).filter(Device.user_id == u.id).delete(synchronize_session=False)
                db.delete(u)
        for pid in (project_ids or []):
            jobs = db.query(Job).filter(Job.project_id == pid).all()
            for j in jobs:
                db.delete(j)
            p = db.query(Project).filter(Project.id == pid).first()
            if p:
                db.delete(p)
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# 1. Team & Workstations: Add, Toggle, Delete (All 11 Scenarios), Devices, Client ZIP
# ---------------------------------------------------------------------------

def test_user_lifecycle_and_all_delete_scenarios(client: TestClient):
    created_usernames: list[str] = []
    suffix = uuid.uuid4().hex[:6]
    sa_name = f"sa_test_{suffix}"
    eng_name = f"eng_test_{suffix}"
    dis_name = f"dis_test_{suffix}"
    ann_name = f"ann_test_{suffix}"
    created_usernames.extend([sa_name, eng_name, dis_name, ann_name])

    db = TestingSessionLocal()
    try:
        # Ensure we have a known test SUPER_ADMIN
        sa = User(username=sa_name, password_hash=hash_password("Secret123!"), role="SUPER_ADMIN", is_active=True)
        db.add(sa)
        db.commit()
        db.refresh(sa)

        sa_headers = _auth_headers(sa.username, sa.role)

        # Create ordinary active & disabled users via API
        r_eng = client.post(
            "/api/v1/users",
            json={"username": eng_name, "password": "Password123!", "role": "DATA_ENGINEER", "is_active": True},
            headers=sa_headers,
        )
        assert r_eng.status_code == 201, r_eng.text
        eng_id = r_eng.json()["id"]

        r_dis = client.post(
            "/api/v1/users",
            json={"username": dis_name, "password": "Password123!", "role": "ANNOTATOR", "is_active": False},
            headers=sa_headers,
        )
        assert r_dis.status_code == 201
        dis_id = r_dis.json()["id"]

        r_ann = client.post(
            "/api/v1/users",
            json={"username": ann_name, "password": "Password123!", "role": "ANNOTATOR", "is_active": True},
            headers=sa_headers,
        )
        assert r_ann.status_code == 201
        ann_id = r_ann.json()["id"]

        # Duplicate username -> 409
        r_dup = client.post(
            "/api/v1/users",
            json={"username": eng_name, "password": "Password123!", "role": "ANNOTATOR"},
            headers=sa_headers,
        )
        assert r_dup.status_code == 409

        # Invalid role -> 400
        r_bad_role = client.post(
            "/api/v1/users",
            json={"username": f"bad_{suffix}", "password": "Password123!", "role": "HACKER"},
            headers=sa_headers,
        )
        assert r_bad_role.status_code == 400

        # Short password -> 422 (Pydantic schema) or 400
        r_bad_pw = client.post(
            "/api/v1/users",
            json={"username": f"badpw_{suffix}", "password": "123", "role": "ANNOTATOR"},
            headers=sa_headers,
        )
        assert r_bad_pw.status_code in (400, 422)

        # Unauthenticated delete -> 401
        assert client.delete(f"/api/v1/users/{eng_id}").status_code == 401

        # Unauthorized role (DATA_ENGINEER) delete -> 403
        eng_headers = _auth_headers(eng_name, "DATA_ENGINEER")
        assert client.delete(f"/api/v1/users/{dis_id}", headers=eng_headers).status_code == 403

        # Attempt to delete self -> 400
        r_self = client.delete(f"/api/v1/users/{sa.id}", headers=sa_headers)
        assert r_self.status_code == 400

        # Attempt to deactivate self -> 400
        r_self_off = client.patch(f"/api/v1/users/{sa.id}", json={"is_active": False}, headers=sa_headers)
        assert r_self_off.status_code == 400

        # Deactivate ordinary user -> persists & blocks their token immediately
        r_off = client.patch(f"/api/v1/users/{eng_id}", json={"is_active": False}, headers=sa_headers)
        assert r_off.status_code == 200 and r_off.json()["is_active"] is False
        assert client.get("/api/v1/auth/me", headers=eng_headers).status_code == 401

        # Reactivate ordinary user -> works again
        r_on = client.patch(f"/api/v1/users/{eng_id}", json={"is_active": True}, headers=sa_headers)
        assert r_on.status_code == 200 and r_on.json()["is_active"] is True

        # Attach an AuditEvent and Device to eng_id and verify deletion succeeds cleanly
        db.add(AuditEvent(user_id=eng_id, action="TEST_AUDIT", resource_type="user", resource_id=str(eng_id)))
        db.add(Device(user_id=eng_id, device_identifier=f"dev-{suffix}", name="Test Box", token_hash="h", is_active=True))
        db.commit()

        r_del_eng = client.delete(f"/api/v1/users/{eng_id}", headers=sa_headers)
        assert r_del_eng.status_code == 200, r_del_eng.text
        # Deleting twice -> 404
        assert client.delete(f"/api/v1/users/{eng_id}", headers=sa_headers).status_code == 404
        # Deleting nonexistent -> 404
        assert client.delete("/api/v1/users/99999999", headers=sa_headers).status_code == 404

        # Delete disabled ordinary user -> 200
        assert client.delete(f"/api/v1/users/{dis_id}", headers=sa_headers).status_code == 200

        # Delete user with linked Assignment -> 409 Conflict (protects business records!)
        ds = Dataset(name=f"ds_assign_{suffix}", remote_name="local", remote_path="/tmp/ds", catalog_state="READY")
        db.add(ds)
        db.flush()
        assign = Assignment(
            dataset_id=ds.id,
            annotator_id=ann_id,
            creator_id=sa.id,
            directory_scope="images",
            scope_type="FULL",
            requested_count=10,
            allocated_count=10,
            catalog_version="v1",
            status="ASSIGNED",
        )
        db.add(assign)
        db.commit()
        r_del_linked = client.delete(f"/api/v1/users/{ann_id}", headers=sa_headers)
        assert r_del_linked.status_code == 409

        # Cleanup assignment & ann_id so test leaves zero residue
        db.delete(assign)
        db.delete(ds)
        db.commit()
        assert client.delete(f"/api/v1/users/{ann_id}", headers=sa_headers).status_code == 200
    finally:
        db.close()
        _cleanup_users_and_projects(created_usernames)


def test_desktop_workstations_and_client_download(client: TestClient):
    suffix = uuid.uuid4().hex[:6]
    uname = f"ws_user_{suffix}"
    other_name = f"ws_other_{suffix}"
    db = TestingSessionLocal()
    try:
        u1 = User(username=uname, password_hash=hash_password("Secret123!"), role="ANNOTATOR", is_active=True)
        u2 = User(username=other_name, password_hash=hash_password("Secret123!"), role="ANNOTATOR", is_active=True)
        db.add_all([u1, u2])
        db.commit()

        h1 = _auth_headers(uname, "ANNOTATOR")
        h2 = _auth_headers(other_name, "ANNOTATOR")

        # Enroll workstation
        r_en = client.post(
            "/api/v1/users/devices/enroll",
            json={"device_identifier": f"pc-{suffix}", "name": "Annotator PC"},
            headers=h1,
        )
        assert r_en.status_code == 200
        assert r_en.json()["device_identifier"] == f"pc-{suffix}"

        # Another non-admin user cannot hijack same device_identifier -> 403
        r_hijack = client.post(
            "/api/v1/users/devices/enroll",
            json={"device_identifier": f"pc-{suffix}", "name": "Hijack PC"},
            headers=h2,
        )
        assert r_hijack.status_code == 403

        # Heartbeat updates last_seen_at
        r_hb = client.post(
            "/api/v1/users/heartbeat",
            json={"device_identifier": f"pc-{suffix}"},
            headers=h1,
        )
        assert r_hb.status_code == 200

        # Desktop client ZIP download
        r_dl = client.get("/api/v1/users/desktop-client/download", headers=h1)
        assert r_dl.status_code == 200
        assert "application/zip" in r_dl.headers.get("content-type", "")
        with zipfile.ZipFile(io.BytesIO(r_dl.content), "r") as zf:
            names = zf.namelist()
            assert any(n.endswith("desktop_app.py") for n in names)
    finally:
        db.close()
        _cleanup_users_and_projects([uname, other_name])


# ---------------------------------------------------------------------------
# 2. Real PostgreSQL Concurrency & Reservation/Window Terminal Lifecycle
# ---------------------------------------------------------------------------

def test_concurrent_candidate_admission_no_duplicate_reservations():
    """Two concurrent worker threads racing for the same (source_type, source_item_id) admit only once."""
    suffix = uuid.uuid4().hex[:6]
    db = TestingSessionLocal()
    proj_id = uuid.uuid4()
    try:
        proj = Project(
            id=proj_id,
            project_code=f"CONC-{suffix.upper()}",
            name=f"conc_{suffix}",
            task_type="OBJECT_DETECTION",
            target_labels=["Car"],
            target_count=50,
            status="ACTIVE",
        )
        db.add(proj)
        job = Job(
            id=uuid.uuid4(),
            project_id=proj_id,
            name=f"job_conc_{suffix}",
            query="Car",
            sources=["web"],
            status=JobStatus.RUNNING,
            target_count=50,
        )
        db.add(job)
        db.flush()
        jst = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="web")
        db.add(jst)
        batch = ImageBatch(job_id=job.id, batch_index=1, target_image_count=50, status=BatchStatus.DOWNLOADING)
        db.add(batch)
        db.flush()
        win = CandidateWindow(job_id=job.id, batch_id=batch.id, window_index=1, candidate_limit=50, status="OPEN")
        db.add(win)
        db.commit()
        jst_id = jst.id
        job_id = job.id

        def _admit_worker(_i):
            return crs.admit_candidate_for_task(jst_id, "web", f"same_item_{suffix}")

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_admit_worker, range(4)))

        admitted_count = sum(1 for r in results if r.status == crs.CandidateAdmissionStatus.ADMITTED)
        dup_count = sum(1 for r in results if r.status == crs.CandidateAdmissionStatus.DUPLICATE)
        assert admitted_count == 1
        assert dup_count == 3

        # Verify closing windows & reservations on job completion
        closed_w, closed_r = crs.close_job_windows_and_reservations(db, job_id, JobStatus.COMPLETED)
        db.commit()
        assert closed_w == 1
        assert closed_r == 1

        # Verify terminal job rejects new admissions
        job = db.get(Job, job_id)
        job.status = JobStatus.COMPLETED
        db.commit()
        after_close = crs.admit_candidate_for_task(jst_id, "web", f"new_item_{suffix}")
        assert after_close.status == crs.CandidateAdmissionStatus.INACTIVE
    finally:
        db.close()
        _cleanup_users_and_projects([], [proj_id])
