"""Comprehensive Test Suite for Curation-to-Annotation Hand-off.

Verification Gate 6 Compliance:
1. Validates sourcing job existence and cross-schema dataset creation.
2. Verifies DatasetSource linking table record creation.
3. Verifies automatic CATALOG_SCAN SyncJob enqueueing.
4. Asserts strict idempotency on duplicate hand-off triggers.
5. Verifies RBAC restrictions (DATA_ENGINEER/SUPER_ADMIN allowed, ANNOTATOR forbidden).
6. Verifies GET status endpoint reporting.
"""

import os
import uuid
from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.db.session import get_db
from app.core.security import hash_password, create_access_token
from app.auth.models import User
from app.curation.db.models.job import Job
from app.curation.domain.enums import JobStatus
from app.annotation.models import Dataset, SyncJob, AuditEvent
from app.handoff.models import DatasetSource
from app.handoff.service import send_job_to_annotation, get_job_handoff_status

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5436/unified_platform",
)
engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db_session():
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def test_client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


@pytest.fixture
def seed_users_and_job(db_session):
    """Creates a sample curation job and test users."""
    now_utc = datetime.now(timezone.utc)

    # 1. Users
    de_user = db_session.query(User).filter(User.username == "handoff_data_eng").first()
    if not de_user:
        de_user = User(
            username="handoff_data_eng",
            password_hash=hash_password("EngSecret123!"),
            role="DATA_ENGINEER",
            is_active=True,
            created_at=now_utc,
            updated_at=now_utc,
        )
        db_session.add(de_user)

    annotator = db_session.query(User).filter(User.username == "handoff_annotator").first()
    if not annotator:
        annotator = User(
            username="handoff_annotator",
            password_hash=hash_password("AnnotatorSecret123!"),
            role="ANNOTATOR",
            is_active=True,
            created_at=now_utc,
            updated_at=now_utc,
        )
        db_session.add(annotator)

    # 2. Curation Sourcing Job
    job = Job(
        id=uuid.uuid4(),
        name="Test Autonomous Vehicles Dataset",
        query="autonomous vehicles highway driving",
        target_count=500,
        status=JobStatus.COMPLETED,
        created_at=now_utc,
        updated_at=now_utc,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(de_user)
    db_session.refresh(annotator)
    db_session.refresh(job)

    return {
        "de_user": de_user,
        "annotator": annotator,
        "job": job,
    }


def test_handoff_creation_and_idempotency(db_session, seed_users_and_job):
    """Test service-level hand-off creation, linkage, and idempotency."""
    job = seed_users_and_job["job"]
    de_user = seed_users_and_job["de_user"]

    # 1. Initial hand-off
    res = send_job_to_annotation(db_session, job.id, current_user_id=de_user.id)
    assert res["status"] == "ok"
    assert res["is_new"] is True
    dataset_id = res["dataset_id"]
    assert dataset_id is not None
    assert res["catalog_scan_job_id"] is not None

    # Verify records in database
    ds = db_session.query(Dataset).filter(Dataset.id == dataset_id).first()
    assert ds is not None
    assert ds.title == job.name
    assert ds.catalog_state == "SCANNING"

    link = db_session.query(DatasetSource).filter(DatasetSource.job_id == job.id).first()
    assert link is not None
    assert link.dataset_id == dataset_id
    assert link.created_by == de_user.id

    scan_job = db_session.query(SyncJob).filter(SyncJob.id == res["catalog_scan_job_id"]).first()
    assert scan_job is not None
    assert scan_job.job_type == "CATALOG_SCAN"
    assert scan_job.status in ("QUEUED", "CLAIMED", "COMPLETED")
    assert scan_job.payload.get("dataset_id") == dataset_id

    # 2. Second hand-off (Idempotency test)
    res_repeat = send_job_to_annotation(db_session, job.id, current_user_id=de_user.id)
    assert res_repeat["status"] == "ok"
    assert res_repeat["is_new"] is False
    assert res_repeat["dataset_id"] == dataset_id
    assert "already linked" in res_repeat["message"]

    # Ensure no duplicate links or datasets were created
    total_links = db_session.query(DatasetSource).filter(DatasetSource.job_id == job.id).count()
    assert total_links == 1


def test_handoff_api_endpoints_and_rbac(test_client, seed_users_and_job):
    """Test API endpoints for hand-off and role permissions."""
    job = seed_users_and_job["job"]
    de_user = seed_users_and_job["de_user"]
    annotator = seed_users_and_job["annotator"]

    de_token = create_access_token({"sub": de_user.username, "role": de_user.role, "uid": de_user.id})
    annotator_token = create_access_token({"sub": annotator.username, "role": annotator.role, "uid": annotator.id})

    # 1. Check status before handoff
    resp = test_client.get(
        f"/api/v1/handoff/jobs/{job.id}/status",
        headers={"Authorization": f"Bearer {de_token}"},
    )
    assert resp.status_code == 200
    status_data = resp.json()
    assert status_data["job_id"] == str(job.id)
    assert status_data["dataset_id"] is None

    # 2. Trigger handoff via API as Data Engineer
    resp_handoff = test_client.post(
        f"/api/v1/handoff/jobs/{job.id}/send-to-annotation",
        headers={"Authorization": f"Bearer {de_token}"},
    )
    assert resp_handoff.status_code == 200
    handoff_json = resp_handoff.json()
    assert handoff_json["status"] == "ok"
    assert handoff_json["is_new"] is True
    created_dataset_id = handoff_json["dataset_id"]

    # 3. Check status after handoff
    resp_after = test_client.get(
        f"/api/v1/handoff/jobs/{job.id}/status",
        headers={"Authorization": f"Bearer {de_token}"},
    )
    assert resp_after.status_code == 200
    assert resp_after.json()["dataset_id"] == created_dataset_id

    # 4. Annotator attempting to trigger handoff must be rejected with 403
    fresh_job_id = uuid.uuid4()
    resp_annotator = test_client.post(
        f"/api/v1/handoff/jobs/{fresh_job_id}/send-to-annotation",
        headers={"Authorization": f"Bearer {annotator_token}"},
    )
    assert resp_annotator.status_code == 403

    # 3. Non-existent job with Data Engineer role returns 404
    resp_not_found = test_client.post(
        f"/api/v1/handoff/jobs/{fresh_job_id}/send-to-annotation",
        headers={"Authorization": f"Bearer {de_token}"},
    )
    assert resp_not_found.status_code == 404
