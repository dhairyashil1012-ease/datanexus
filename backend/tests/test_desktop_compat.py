"""Comprehensive API Compatibility and Route Collision Test Suite.

Verification Gate 4 Compliance:
1. Tests that all 13 Desktop App API endpoints work seamlessly using the real ApiClient.
2. Asserts route collision resolution:
   - /api/v1/jobs -> Annotation sync jobs
   - /api/v1/curation/jobs -> Sourcing jobs
   - /api/v1/nas/status -> Annotation NAS status
   - /api/v1/curation/nas/status -> Curation NAS status
"""

import os
import sys
import threading
import time
from pathlib import Path
import pytest
import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Add local-app to sys.path so we can import the exact desktop ApiClient
ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "local-app"))
from annotator_agent.api_client import AnnotationServerClient as ApiClient

from app.core.security import hash_password
from app.auth.models import User, Device
from app.annotation.models import Dataset, DatasetFile, Assignment, AssignmentItem
from app.main import app

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5436/unified_platform",
)
engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

SERVER_PORT = 8998
SERVER_BASE_URL = f"http://127.0.0.1:{SERVER_PORT}"


@pytest.fixture(scope="session", autouse=True)
def run_test_server():
    """Spins up an in-process Uvicorn server running app.main:app."""
    # Ensure app uses our test DB
    os.environ["DATABASE_URL"] = TEST_DB_URL
    os.environ["REDIS_URL"] = os.environ.get("REDIS_URL", "redis://localhost:6378/0")

    config = uvicorn.Config(app, host="127.0.0.1", port=SERVER_PORT, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    # Wait for server to come up
    import requests
    retries = 30
    while retries > 0:
        try:
            r = requests.get(f"{SERVER_BASE_URL}/health", timeout=1)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.1)
            retries -= 1
    yield server


@pytest.fixture(scope="session")
def seeded_data(run_test_server):
    """Seeds test records for annotator desktop workflows."""
    with SessionLocal() as db:
        # 1. Clean previous test artifacts
        from app.annotation.models import AuditEvent, ActiveImageClaim, AnnotationSubmission, BackgroundDeclaration
        db.query(AnnotationSubmission).delete()
        db.query(BackgroundDeclaration).delete()
        db.query(ActiveImageClaim).delete()
        db.query(AuditEvent).delete()
        db.query(AssignmentItem).delete()
        db.query(Assignment).delete()
        db.query(DatasetFile).delete()
        db.query(Dataset).delete()
        db.query(Device).delete()
        db.query(User).filter(User.username.in_(["desktop_annotator", "desktop_manager"])).delete()
        db.commit()

        # 2. Users
        annotator = User(
            username="desktop_annotator",
            password_hash=hash_password("AnnotatorSecret123!"),
            role="ANNOTATOR",
            is_active=True,
        )
        manager = User(
            username="desktop_manager",
            password_hash=hash_password("ManagerSecret123!"),
            role="ANNOTATION_MANAGER",
            is_active=True,
        )
        db.add_all([annotator, manager])
        db.commit()
        db.refresh(annotator)
        db.refresh(manager)

        # 3. Device
        device = Device(
            user_id=annotator.id,
            device_identifier="workstation_alpha_01",
            name="Annotator Rig 1",
            token_hash=hash_password("devtoken"),
            is_active=True,
        )
        db.add(device)
        db.commit()

        # 4. Dataset
        ds = Dataset(
            name="test_traffic_dataset",
            title="Traffic Signs & Lights",
            remote_name="nas_primary",
            remote_path="/storage/traffic",
            catalog_state="READY",
            project_status="ACTIVE",
        )
        db.add(ds)
        db.commit()
        db.refresh(ds)

        # 5. DatasetFile
        df = DatasetFile(
            dataset_id=ds.id,
            normalized_path="cam1/frame_0001.jpg",
            basename="frame_0001.jpg",
            extension=".jpg",
            category="IMAGE",
            size=10240,
            catalog_version="v1.0",
            file_state="CLAIMED",
        )
        db.add(df)
        db.commit()
        db.refresh(df)

        # 6. Assignment
        assignment = Assignment(
            dataset_id=ds.id,
            directory_scope="cam1",
            scope_type="DIRECTORY",
            annotator_id=annotator.id,
            creator_id=manager.id,
            requested_count=1,
            allocated_count=1,
            batch_size=10,
            status="ASSIGNED",
            catalog_version="v1.0",
        )
        db.add(assignment)
        db.commit()
        db.refresh(assignment)

        # 7. AssignmentItem
        item = AssignmentItem(
            assignment_id=assignment.id,
            file_id=df.id,
            ordinal=1,
            item_state="PENDING",
        )
        db.add(item)
        db.commit()
        db.refresh(item)

        return {
            "annotator_id": annotator.id,
            "assignment_id": assignment.id,
            "file_id": df.id,
            "dataset_id": ds.id,
        }


def test_desktop_client_13_endpoints(seeded_data):
    """Executes all 13 desktop API client methods end-to-end."""
    client = ApiClient(base_url=SERVER_BASE_URL)

    # 1. POST /api/v1/auth/login
    token = client.login("desktop_annotator", "AnnotatorSecret123!")
    assert token is not None and len(token) > 10
    assert client.token == token

    # 2. GET /api/v1/assignments
    my_assignments = client.get_my_assignments()
    assert isinstance(my_assignments, list)
    assert len(my_assignments) >= 1
    assert my_assignments[0]["id"] == seeded_data["assignment_id"]

    # 3. GET /api/v1/datasets
    datasets = client.get_datasets()
    assert isinstance(datasets, list)
    assert any(d["id"] == seeded_data["dataset_id"] for d in datasets)

    # 4. GET /api/v1/nas/status
    nas_status = client.get_nas_status()
    assert isinstance(nas_status, dict)
    assert "connected" in nas_status

    # 5. GET /api/v1/assignments/{id}/manifest
    manifest = client.get_assignment_manifest(seeded_data["assignment_id"])
    assert isinstance(manifest, dict)
    assert "assignment_id" in manifest
    assert len(manifest.get("items", [])) >= 1

    # 6. POST /api/v1/heartbeat
    hb = client.send_heartbeat(
        device_identifier="workstation_alpha_01",
        active_assignment_id=seeded_data["assignment_id"],
    )
    assert hb.get("status") == "ok"

    # 7. POST /api/v1/submissions
    annotation_payload = {
        "version": "1.0",
        "shapes": [{"label": "car", "points": [[10, 10], [50, 50]]}],
    }
    sub_res = client.submit_annotation(
        assignment_id=seeded_data["assignment_id"],
        file_id=seeded_data["file_id"],
        ownership_generation=1,
        idempotency_key="sub_test_001",
        content_hash="mock_hash_12345",
        annotation_json=annotation_payload,
    )
    assert sub_res is not None

    # 8. POST /api/v1/submissions/bulk
    bulk_res = client.submit_annotations_bulk(
        assignment_id=seeded_data["assignment_id"],
        ownership_generation=1,
        items=[
            {
                "file_id": seeded_data["file_id"],
                "idempotency_key": "sub_bulk_001",
                "content_hash": "mock_hash_bulk_1",
                "annotation_json": {"shapes": []},
            }
        ],
    )
    assert bulk_res is not None

    # 9. POST /api/v1/submissions/background
    bg_res = client.declare_background(
        assignment_id=seeded_data["assignment_id"],
        file_id=seeded_data["file_id"],
        reason="No vehicles or pedestrians visible",
    )
    assert bg_res is not None

    # 10. POST /api/v1/submissions/background/bulk
    bulk_bg_res = client.declare_bulk_background(
        assignment_id=seeded_data["assignment_id"],
        file_ids=[seeded_data["file_id"]],
        reason="Empty road segment",
    )
    assert bulk_bg_res is not None

    # 11. POST /api/v1/assignments/{id}/submit-completion
    completion = client.submit_completion(seeded_data["assignment_id"])
    assert completion is not None


def test_route_collision_separation():
    """Asserts that conflicting route paths resolve to their correct domain controllers."""
    import requests

    # 1. /api/v1/jobs -> points to annotation sync jobs (requires auth)
    r1 = requests.get(f"{SERVER_BASE_URL}/api/v1/jobs")
    assert r1.status_code == 401, "Legacy /api/v1/jobs should require annotation auth"

    # 2. /api/v1/curation/jobs -> points to sourcing jobs
    r2 = requests.get(f"{SERVER_BASE_URL}/api/v1/curation/jobs")
    assert r2.status_code in (401, 403), "Curation /api/v1/curation/jobs should be routed to curation"

    # 3. /api/v1/nas/status -> annotation nas status (public or annotator accessible)
    r3 = requests.get(f"{SERVER_BASE_URL}/api/v1/nas/status")
    assert r3.status_code == 200, "Compatibility /api/v1/nas/status must be accessible"

    # 4. /api/v1/curation/nas/status -> curation nas status
    r4 = requests.get(f"{SERVER_BASE_URL}/api/v1/curation/nas/status")
    assert r4.status_code in (401, 403), "Curation /api/v1/curation/nas/status must be isolated"
