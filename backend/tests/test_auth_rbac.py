"""Unit and Integration Tests for Authentication, RBAC, Rate Limiting, and CLI.

Verification Gate 3 Compliance.
"""

from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    decode_access_token,
    generate_csrf_token,
)
from app.core.permissions import normalize_role, require_role
from app.core.rate_limit import check_login_rate_limit, record_failed_login, clear_login_rate_limit
from app.db.session import get_db
from app.auth.models import User
from app.annotation.models import AuditEvent
from app import cli as cli_module
from app.main import app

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


# --------------------------------------------------------------------------
# 1. Password Hashing & Verification Tests
# --------------------------------------------------------------------------

def test_argon2id_password_hashing():
    pw = "SuperSecurePassword123!"
    hashed = hash_password(pw)
    assert hashed.startswith("$argon2id$"), "Hash must be an Argon2id format string"
    assert verify_password(pw, hashed) is True
    assert verify_password("WrongPassword!", hashed) is False


# --------------------------------------------------------------------------
# 2. JWT Access Token Tests
# --------------------------------------------------------------------------

def test_jwt_access_token():
    payload = {"sub": "annotator_1", "role": "ANNOTATOR", "uid": 42}
    token = create_access_token(payload, expires_delta=timedelta(minutes=15))
    decoded = decode_access_token(token)
    assert decoded is not None
    assert decoded["sub"] == "annotator_1"
    assert decoded["role"] == "ANNOTATOR"
    assert decoded["uid"] == 42


def test_jwt_expired_token():
    payload = {"sub": "annotator_1", "role": "ANNOTATOR", "uid": 42}
    # Expired 5 minutes ago
    expired_token = create_access_token(payload, expires_delta=timedelta(minutes=-5))
    decoded = decode_access_token(expired_token)
    assert decoded is None, "Expired JWT token must fail decode validation"


# --------------------------------------------------------------------------
# 3. CSRF Token Tests
# --------------------------------------------------------------------------

def test_csrf_token_generation():
    token1 = generate_csrf_token()
    token2 = generate_csrf_token()
    assert len(token1) >= 32
    assert token1 != token2


# --------------------------------------------------------------------------
# 4. Role Normalization & RBAC Matrix Tests
# --------------------------------------------------------------------------

def test_role_normalization():
    assert normalize_role("ADMIN") == "SUPER_ADMIN"
    assert normalize_role("SUPER_ADMIN") == "SUPER_ADMIN"
    assert normalize_role("MANAGER") == "ANNOTATION_MANAGER"
    assert normalize_role("ANNOTATION_MANAGER") == "ANNOTATION_MANAGER"
    assert normalize_role("DATA_ENGINEER") == "DATA_ENGINEER"
    assert normalize_role("ANNOTATOR") == "ANNOTATOR"


def test_require_role_hierarchy(db_session):
    super_admin = User(username="admin_user", role="SUPER_ADMIN", password_hash="x", is_active=True)
    engineer = User(username="data_eng", role="DATA_ENGINEER", password_hash="x", is_active=True)
    manager = User(username="ann_mgr", role="ANNOTATION_MANAGER", password_hash="x", is_active=True)
    annotator = User(username="ann_worker", role="ANNOTATOR", password_hash="x", is_active=True)

    # Curation checker requires DATA_ENGINEER or SUPER_ADMIN
    curation_checker = require_role(["SUPER_ADMIN", "DATA_ENGINEER"])
    assert curation_checker(super_admin) == super_admin
    assert curation_checker(engineer) == engineer

    with pytest.raises(Exception) as excinfo:
        curation_checker(manager)
    assert "403" in str(excinfo.value)

    with pytest.raises(Exception) as excinfo2:
        curation_checker(annotator)
    assert "403" in str(excinfo2.value)

    # Annotation dataset management checker requires ANNOTATION_MANAGER or SUPER_ADMIN
    annotation_checker = require_role(["ANNOTATION_MANAGER"])
    assert annotation_checker(super_admin) == super_admin
    assert annotation_checker(manager) == manager

    with pytest.raises(Exception):
        annotation_checker(engineer)

    with pytest.raises(Exception):
        annotation_checker(annotator)


# --------------------------------------------------------------------------
# 5. Rate Limiting Tests (Memory/Redis Fallback)
# --------------------------------------------------------------------------

def test_login_rate_limiting():
    ip = "192.168.100.99"
    clear_login_rate_limit(ip)

    # 4 failed attempts should not trigger block
    for _ in range(4):
        record_failed_login(ip)
        check_login_rate_limit(ip)

    # 5th failed attempt should trigger 429
    record_failed_login(ip)
    with pytest.raises(Exception) as exc:
        check_login_rate_limit(ip)
    assert "429" in str(exc.value)

    clear_login_rate_limit(ip)
    check_login_rate_limit(ip)


# --------------------------------------------------------------------------
# 6. Admin CLI Command Tests
# --------------------------------------------------------------------------

def test_cli_create_admin(db_session, monkeypatch):
    monkeypatch.setattr(cli_module, "SessionLocal", TestingSessionLocal)
    cli_module.create_admin(username="cli_admin", password="AdminPassword123!", role="SUPER_ADMIN")

    user = db_session.query(User).filter(User.username == "cli_admin").first()
    assert user is not None
    assert user.role == "SUPER_ADMIN"
    assert verify_password("AdminPassword123!", user.password_hash) is True


# --------------------------------------------------------------------------
# 7. Integration: Login, Cookies & Audit Events
# --------------------------------------------------------------------------

def test_login_success_and_cookies(client, db_session):
    u = User(username="test_login_user", password_hash=hash_password("MySecretPass!"), role="ANNOTATOR", is_active=True)
    db_session.add(u)
    db_session.commit()

    resp = client.post("/api/v1/auth/login", json={"username": "test_login_user", "password": "MySecretPass!"})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["token_type"] == "bearer"
    assert "access_token" in data
    assert data["role"] == "ANNOTATOR"

    # Verify cookies
    assert "nas_session" in resp.cookies
    assert "nas_csrf" in resp.cookies

    # Verify AuditEvent
    audit = db_session.query(AuditEvent).filter(AuditEvent.action == "LOGIN_SUCCESS", AuditEvent.user_id == u.id).first()
    assert audit is not None


def test_login_failure_audit_event(client, db_session):
    resp = client.post("/api/v1/auth/login", json={"username": "non_existent", "password": "BadPassword"})
    assert resp.status_code == 401

    audit = db_session.query(AuditEvent).filter(AuditEvent.action == "LOGIN_FAILED", AuditEvent.resource_id == "non_existent").order_by(AuditEvent.id.desc()).first()
    assert audit is not None
    assert audit.resource_id == "non_existent"


# --------------------------------------------------------------------------
# 8. Route-Level Role Authorization Tests
# --------------------------------------------------------------------------

def test_route_role_restrictions(client, db_session):
    # Create test users with distinct roles
    super_admin = User(username="sa_user", password_hash=hash_password("pw"), role="SUPER_ADMIN", is_active=True)
    engineer = User(username="de_user", password_hash=hash_password("pw"), role="DATA_ENGINEER", is_active=True)
    manager = User(username="am_user", password_hash=hash_password("pw"), role="ANNOTATION_MANAGER", is_active=True)
    annotator = User(username="ann_user", password_hash=hash_password("pw"), role="ANNOTATOR", is_active=True)
    db_session.add_all([super_admin, engineer, manager, annotator])
    db_session.commit()

    sa_token = create_access_token({"sub": super_admin.username, "role": super_admin.role, "uid": super_admin.id})
    de_token = create_access_token({"sub": engineer.username, "role": engineer.role, "uid": engineer.id})
    am_token = create_access_token({"sub": manager.username, "role": manager.role, "uid": manager.id})
    ann_token = create_access_token({"sub": annotator.username, "role": annotator.role, "uid": annotator.id})

    # Test Curation route: GET /api/v1/curation/jobs
    # 1. ANNOTATOR forbidden
    res = client.get("/api/v1/curation/jobs", headers={"Authorization": f"Bearer {ann_token}"})
    assert res.status_code == 403

    # 2. ANNOTATION_MANAGER forbidden
    res = client.get("/api/v1/curation/jobs", headers={"Authorization": f"Bearer {am_token}"})
    assert res.status_code == 403

    # 3. DATA_ENGINEER allowed
    res = client.get("/api/v1/curation/jobs", headers={"Authorization": f"Bearer {de_token}"})
    assert res.status_code == 200

    # 4. SUPER_ADMIN allowed
    res = client.get("/api/v1/curation/jobs", headers={"Authorization": f"Bearer {sa_token}"})
    assert res.status_code == 200

    # Test Annotation route: GET /api/v1/annotation/datasets
    # 1. ANNOTATION_MANAGER allowed
    res = client.get("/api/v1/annotation/datasets", headers={"Authorization": f"Bearer {am_token}"})
    assert res.status_code == 200

    # 2. SUPER_ADMIN allowed
    res = client.get("/api/v1/annotation/datasets", headers={"Authorization": f"Bearer {sa_token}"})
    assert res.status_code == 200

    # 3. DATA_ENGINEER forbidden from creating datasets (POST /api/v1/annotation/datasets)
    res = client.post("/api/v1/annotation/datasets", json={"name": "test"}, headers={"Authorization": f"Bearer {de_token}"})
    assert res.status_code == 403

