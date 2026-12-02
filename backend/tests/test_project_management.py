"""Tests for Project Management Domain."""

import os
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.auth.models import User
from app.core.security import hash_password
from app.db.session import get_db
from app.main import app
from app.project.models import Project
from app.project.schemas import ProjectCreateRequest, ProjectUpdateRequest, ProjectJobCreateRequest, ProjectAssignmentCreateRequest
from app.project.service import ProjectService
from app.curation.db.models.job import Job
from app.curation.db.models.job_source_task import JobSourceTask
from app.curation.db.models.asset import Asset
from app.curation.domain.enums import AssetStatus, JobSourceTaskStatus, JobStatus
from app.annotation.models import Dataset, Assignment, AssignmentItem

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5436/unified_platform",
)
engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db_session():
    connection = engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(bind=connection)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture
def client(db_session):
    def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def test_admin_user(db_session: Session) -> User:
    username = f"admin_proj_{uuid.uuid4().hex[:6]}"
    u = User(username=username, password_hash=hash_password("adminpw"), role="SUPER_ADMIN", is_active=True)
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


@pytest.fixture
def test_annotator_user(db_session: Session) -> User:
    username = f"anno_proj_{uuid.uuid4().hex[:6]}"
    u = User(username=username, password_hash=hash_password("annopw"), role="ANNOTATOR", is_active=True)
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


def test_project_lifecycle_crud(db_session: Session, test_admin_user: User):
    # 1. Create
    req = ProjectCreateRequest(
        name="Autonomous Vehicle Detection",
        description="Dataset for self-driving perception",
        task_type="OBJECT_DETECTION",
        target_labels=["car", "truck", "bus", "pedestrian"],
        target_count=2500,
    )
    proj = ProjectService.create_project(db_session, req, user_id=test_admin_user.id)
    assert proj.id is not None
    assert proj.project_code.startswith("PRJ-")
    assert proj.name == "Autonomous Vehicle Detection"
    assert proj.target_count == 2500
    assert proj.status == "DRAFT"
    assert proj.created_by == test_admin_user.id

    # 2. Get
    resp = ProjectService.get_project(db_session, proj.id)
    assert resp is not None
    assert resp.id == proj.id
    assert resp.total_jobs == 0
    assert resp.curated_images_count == 0

    # 3. Update
    up_req = ProjectUpdateRequest(
        name="Autonomous Vehicle Detection v2",
        status="ACTIVE",
        target_count=3000,
    )
    updated = ProjectService.update_project(db_session, proj.id, up_req)
    assert updated is not None
    assert updated.name == "Autonomous Vehicle Detection v2"
    assert updated.status == "ACTIVE"
    assert updated.target_count == 3000

    # 4. List
    projects = ProjectService.list_projects(db_session)
    assert any(p.id == proj.id for p in projects)

    # 5. Delete
    deleted = ProjectService.delete_project(db_session, proj.id)
    assert deleted is True
    assert ProjectService.get_project(db_session, proj.id) is None


def test_project_spawn_job_and_statistics(db_session: Session, test_admin_user: User):
    req = ProjectCreateRequest(
        name="Retail Shelf Monitoring",
        task_type="OBJECT_DETECTION",
        target_labels=["bottle", "can", "box"],
        target_count=500,
    )
    proj = ProjectService.create_project(db_session, req, user_id=test_admin_user.id)

    # Spawn a collection job
    job_req = ProjectJobCreateRequest(
        name="Supermarket Aisles",
        query="supermarket shelves groceries",
        sources=["youtube", "kaggle"],
        target_count=500,
    )
    job = ProjectService.create_project_job(db_session, proj.id, job_req, current_user_id=test_admin_user.id)
    assert job.id is not None
    assert job.project_id == proj.id
    assert job.status in (JobStatus.DRAFT, JobStatus.RUNNING)

    # Simulate assets collection
    job.discovered_count = 100
    job.downloaded_count = 80
    job.rejected_count = 20
    job.accepted_count = 60
    job.status = JobStatus.RUNNING

    task = db_session.query(JobSourceTask).filter(
        JobSourceTask.job_id == job.id,
        JobSourceTask.source_type == "youtube"
    ).first()
    if not task:
        task = JobSourceTask(
            job_id=job.id,
            source_type="youtube",
            status=JobSourceTaskStatus.COMPLETED,
        )
        db_session.add(task)
    else:
        task.status = JobSourceTaskStatus.COMPLETED
    db_session.flush()

    for i in range(10):
        asset = Asset(
            job_id=job.id,
            job_source_task_id=task.id,
            source_type="youtube",
            source_item_id=f"yt_{i}",
            nas_path=f"work/shelf_{i}.jpg",
            status=AssetStatus.COMPLETED,
            relevance_score=0.95,
        )
        db_session.add(asset)
    db_session.commit()

    # Verify statistics
    stats = ProjectService.get_project_statistics(db_session, proj.id)
    assert stats is not None
    assert stats.total_jobs == 1
    assert stats.active_jobs == 1
    assert stats.total_discovered == 100
    assert stats.total_downloaded == 80
    assert stats.total_curated == 60
    assert stats.collection_progress_pct == 12.0  # 60 / 500 = 12%

    # Verify image library
    images = ProjectService.list_project_images(db_session, proj.id, page=1, page_size=20)
    assert images.total == 10
    assert len(images.items) == 10
    assert images.items[0].job_id == job.id
    assert images.items[0].source_type == "youtube"


def test_project_assignment_creation(db_session: Session, test_admin_user: User, test_annotator_user: User):
    req = ProjectCreateRequest(
        name="Drone Inspection",
        task_type="SEGMENTATION",
        target_labels=["crack", "corrosion"],
        target_count=200,
    )
    proj = ProjectService.create_project(db_session, req, user_id=test_admin_user.id)

    # Spawn job and 5 assets
    job = Job(
        project_id=proj.id,
        name="Infrastructure Drone Scans",
        query="bridge cracks",
        sources=["kaggle"],
        target_count=200,
        status=JobStatus.COMPLETED,
    )
    db_session.add(job)
    db_session.flush()

    task = JobSourceTask(
        job_id=job.id,
        source_type="kaggle",
        status=JobSourceTaskStatus.COMPLETED,
    )
    db_session.add(task)
    db_session.flush()

    asset_ids = []
    for i in range(5):
        a = Asset(
            job_id=job.id,
            job_source_task_id=task.id,
            source_type="kaggle",
            source_item_id=f"kg_{i}",
            nas_path=f"work/drone_{i}.jpg",
            status=AssetStatus.COMPLETED,
        )
        db_session.add(a)
        db_session.flush()
        asset_ids.append(a.id)
    db_session.commit()

    # Create assignment from project images
    asgn_req = ProjectAssignmentCreateRequest(
        title="Batch 1 - Bridge Crack Annotation",
        annotator_user_id=test_annotator_user.id,
        asset_ids=asset_ids,
    )
    res = ProjectService.create_project_assignment(db_session, proj.id, asgn_req, current_user_id=test_admin_user.id)
    assert res["assignment_id"] is not None
    assert res["items_assigned"] == 5
    assert res["annotator_user_id"] == test_annotator_user.id

    # Verify project status transitioned to ANNOTATION
    refreshed_proj = ProjectService.get_project(db_session, proj.id)
    assert refreshed_proj.status == "ANNOTATION"
    assert refreshed_proj.total_datasets == 1


def test_project_api_endpoints_via_client(client, db_session: Session, test_admin_user: User):
    # Authenticate as admin
    login_resp = client.post("/api/v1/auth/login", json={"username": test_admin_user.username, "password": "adminpw"})
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Create Project via API
    resp = client.post(
        "/api/v1/projects",
        json={
            "name": "Traffic Flow Analytics",
            "task_type": "OBJECT_DETECTION",
            "target_labels": ["car", "motorcycle"],
            "target_count": 1200,
        },
        headers=headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    project_id = data["id"]
    assert data["name"] == "Traffic Flow Analytics"
    assert data["project_code"].startswith("PRJ-")

    # List Projects
    list_resp = client.get("/api/v1/projects", headers=headers)
    assert list_resp.status_code == 200
    assert any(p["id"] == project_id for p in list_resp.json())

    # Get Single Project
    get_resp = client.get(f"/api/v1/projects/{project_id}", headers=headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["target_count"] == 1200

    # Get Statistics
    stats_resp = client.get(f"/api/v1/projects/{project_id}/statistics", headers=headers)
    assert stats_resp.status_code == 200
    assert stats_resp.json()["total_jobs"] == 0

    # Update Project
    patch_resp = client.patch(
        f"/api/v1/projects/{project_id}",
        json={"name": "Traffic Flow Analytics Premium", "status": "ACTIVE"},
        headers=headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["name"] == "Traffic Flow Analytics Premium"
    assert patch_resp.json()["status"] == "ACTIVE"

    # Delete Project
    del_resp = client.delete(f"/api/v1/projects/{project_id}", headers=headers)
    assert del_resp.status_code == 204


def test_project_subresources_and_dashboard_metrics(client, db_session: Session, test_admin_user: User, test_annotator_user: User):
    login_resp = client.post("/api/v1/auth/login", json={"username": test_admin_user.username, "password": "adminpw"})
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Test Dashboard Metrics
    dash_resp = client.get("/api/v1/projects/dashboard/metrics", headers=headers)
    assert dash_resp.status_code == 200
    dash_data = dash_resp.json()
    assert "total_projects" in dash_data
    assert "active_projects" in dash_data
    assert "nas_storage_status" in dash_data

    # 2. Create project
    proj_resp = client.post(
        "/api/v1/projects",
        json={"name": "Subresource Verification Project", "target_labels": ["test"], "target_count": 50},
        headers=headers,
    )
    assert proj_resp.status_code == 201
    project_id = proj_resp.json()["id"]

    # 3. Create job attached to project
    job_resp = client.post(
        f"/api/v1/projects/{project_id}/jobs",
        json={"query": "safety cones", "sources": ["coco"], "target_count": 50},
        headers=headers,
    )
    assert job_resp.status_code == 200
    assert job_resp.json()["project_id"] == project_id

    # 4. List jobs for project
    list_jobs_resp = client.get(f"/api/v1/projects/{project_id}/jobs", headers=headers)
    assert list_jobs_resp.status_code == 200
    jobs_list = list_jobs_resp.json()
    assert len(jobs_list) >= 1
    assert jobs_list[0]["query"] == "safety cones"

    # 5. List datasets for project (initially 0)
    datasets_resp = client.get(f"/api/v1/projects/{project_id}/datasets", headers=headers)
    assert datasets_resp.status_code == 200
    assert isinstance(datasets_resp.json(), list)

    # 6. List assignments for project (initially 0)
    assignments_resp = client.get(f"/api/v1/projects/{project_id}/assignments", headers=headers)
    assert assignments_resp.status_code == 200
    assert isinstance(assignments_resp.json(), list)

    # 7. List reviews for project
    reviews_resp = client.get(f"/api/v1/projects/{project_id}/reviews", headers=headers)
    assert reviews_resp.status_code == 200
    assert isinstance(reviews_resp.json(), list)

