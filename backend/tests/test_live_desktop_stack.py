"""Live End-to-End Desktop App Integration Test against the running Docker stack.

Verification Gate 9 Compliance:
1. Connects to http://localhost:8080 (the default desktop app SERVER_URL port).
2. Uses the real, unmodified AnnotationServerClient from local-app/annotator_agent/api_client.py.
3. Tests all desktop operations:
   - Login & Token acquisition
   - NAS status check
   - Heartbeat registration
   - Querying my assignments
   - Querying datasets
   - Manifest retrieval
   - Single annotation submission
   - Bulk annotation submission
   - Single background declaration
   - Bulk background declaration
   - Assignment completion
4. Also validates accessibility via http://localhost (port 80).
"""

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT_DIR / "local-app"))
from annotator_agent.api_client import AnnotationServerClient

from app.core.security import hash_password
from app.auth.models import User, Device
from app.annotation.models import Dataset, DatasetFile, Assignment, AssignmentItem

STACK_DB_URL = "postgresql+psycopg://postgres:postgres@localhost:5436/unified_platform"
engine = create_engine(STACK_DB_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(scope="module")
def seeded_desktop_data():
    """Seeds a dataset, files, and assignment for annotator on the live stack DB."""
    db = SessionLocal()
    now_utc = datetime.now(timezone.utc)

    # 1. Ensure annotator user exists
    annotator = db.query(User).filter(User.username == "annotator").first()
    if not annotator:
        annotator = User(
            username="annotator",
            password_hash=hash_password("AnnotatorSecret123!"),
            role="ANNOTATOR",
            is_active=True,
            created_at=now_utc,
            updated_at=now_utc,
        )
        db.add(annotator)
        db.commit()
        db.refresh(annotator)

    # 2. Dataset
    ds_name = f"e2e-desktop-ds-{uuid.uuid4().hex[:6]}"
    dataset = Dataset(
        name=ds_name,
        title="Live Desktop E2E Dataset",
        remote_name="nas_default",
        remote_path=f"/data/datasets/{ds_name}",
        catalog_state="READY",
        project_status="ACTIVE",
        created_at=now_utc,
        updated_at=now_utc,
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)

    # 3. Dataset Files
    files = []
    for i in range(1, 6):
        f = DatasetFile(
            dataset_id=dataset.id,
            normalized_path=f"batch_01/image_{i:03d}.jpg",
            basename=f"image_{i:03d}.jpg",
            extension=".jpg",
            category="IMAGE",
            size=1024 * i,
            catalog_version="v1.0",
            file_state="ASSIGNED",
            created_at=now_utc,
            updated_at=now_utc,
        )
        db.add(f)
        files.append(f)
    db.commit()
    for f in files:
        db.refresh(f)

    # 4. Assignment
    asgn = Assignment(
        dataset_id=dataset.id,
        directory_scope="/",
        scope_type="RECURSIVE",
        annotator_id=annotator.id,
        creator_id=annotator.id,
        requested_count=len(files),
        allocated_count=len(files),
        status="IN_PROGRESS",
        catalog_version="v1.0",
        lease_generation=1,
        created_at=now_utc,
        updated_at=now_utc,
    )
    db.add(asgn)
    db.commit()
    db.refresh(asgn)

    # 5. Assignment Items
    items = []
    for idx, f in enumerate(files):
        item = AssignmentItem(
            assignment_id=asgn.id,
            file_id=f.id,
            ordinal=idx + 1,
            item_state="ASSIGNED",
            updated_at=now_utc,
        )
        db.add(item)
        items.append(item)
    db.commit()

    annotator_id = annotator.id
    dataset_id = dataset.id
    asgn_id = asgn.id
    file_ids = [f.id for f in files]

    db.close()

    return {
        "annotator_id": annotator_id,
        "dataset_id": dataset_id,
        "assignment_id": asgn_id,
        "files": file_ids,
    }


@pytest.mark.parametrize("base_url", ["http://localhost:8080", "http://localhost"])
def test_live_desktop_app_workflow(base_url, seeded_desktop_data):
    """Verifies that AnnotationServerClient interacts with the gateway without modifications."""
    data = seeded_desktop_data
    assignment_id = data["assignment_id"]
    file_ids = data["files"]

    client = AnnotationServerClient(base_url=base_url)

    # 1. Login
    token = client.login("annotator", "AnnotatorSecret123!")
    assert token is not None
    assert len(token) > 20
    assert client.token == token

    # 2. NAS Status Check
    nas_status = client.get_nas_status()
    assert isinstance(nas_status, dict)
    assert "connected" in nas_status

    # 3. Heartbeat
    hb_resp = client.send_heartbeat(
        device_identifier=f"e2e-device-{uuid.uuid4().hex[:8]}",
        active_assignment_id=assignment_id,
    )
    assert isinstance(hb_resp, dict)

    # 4. Get My Assignments
    assignments = client.get_my_assignments()
    assert isinstance(assignments, list)
    asgn_match = next((a for a in assignments if a["id"] == assignment_id), None)
    assert asgn_match is not None

    # 5. Get Datasets
    datasets = client.get_datasets()
    assert isinstance(datasets, list)
    assert any(d["id"] == data["dataset_id"] for d in datasets)

    # 6. Manifest
    manifest = client.get_assignment_manifest(assignment_id)
    assert isinstance(manifest, dict)
    assert "files" in manifest or "items" in manifest or "assignment_id" in manifest

    # 7. Submit single annotation
    sub_res = client.submit_annotation(
        assignment_id=assignment_id,
        file_id=file_ids[0],
        ownership_generation=1,
        idempotency_key=str(uuid.uuid4()),
        content_hash="mock_hash_001",
        annotation_json={"shapes": [{"label": "car", "points": [[10, 10], [50, 50]]}]},
    )
    assert isinstance(sub_res, dict)

    # 8. Submit bulk annotations
    bulk_items = [
        {
            "file_id": file_ids[1],
            "idempotency_key": str(uuid.uuid4()),
            "content_hash": "mock_hash_002",
            "annotation_json": {"shapes": [{"label": "truck", "points": [[20, 20], [80, 80]]}]},
        }
    ]
    bulk_res = client.submit_annotations_bulk(
        assignment_id=assignment_id,
        ownership_generation=1,
        items=bulk_items,
    )
    assert isinstance(bulk_res, dict)

    # 9. Declare single background
    bg_res = client.declare_background(
        assignment_id=assignment_id,
        file_id=file_ids[2],
        reason="Blurred image background",
    )
    assert isinstance(bg_res, dict)

    # 10. Declare bulk background
    bulk_bg_res = client.declare_bulk_background(
        assignment_id=assignment_id,
        file_ids=[file_ids[3]],
        reason="No objects in frame",
    )
    assert isinstance(bulk_bg_res, dict)

    # 11. Submit completion
    comp_res = client.submit_completion(assignment_id=assignment_id)
    assert isinstance(comp_res, dict)
