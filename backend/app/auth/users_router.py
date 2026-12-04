"""User administration and Device endpoints."""

from datetime import datetime, timezone, timedelta
import io
import os
from pathlib import Path
import secrets
from typing import List, Optional
import zipfile

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.auth.models import User, Device
from app.annotation.models import AuditEvent, Assignment, BackgroundDeclaration
from app.auth.schemas import (
    UserCreate,
    UserUpdate,
    UserOut,
    DeviceEnrollRequest,
    DeviceEnrollResponse,
    HeartbeatRequest,
    HeartbeatResponse,
)
from app.core.security import hash_password
from app.core.permissions import get_current_user, require_role, normalize_role
from app.core.config import get_settings

router = APIRouter(prefix="/api/v1/users", tags=["User Administration & Devices"])
settings = get_settings()


@router.get("", response_model=List[UserOut])
def list_users(
    role: Optional[str] = None,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "ANNOTATION_MANAGER"])),
    db: Session = Depends(get_db),
):
    query = db.query(User)
    if role:
        query = query.filter(User.role == role.upper())
    return query.order_by(User.id.asc()).all()


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    req: UserCreate,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    clean_username = (req.username or "").strip()
    if len(clean_username) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username must be at least 2 characters",
        )
    if not req.password or len(req.password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 6 characters",
        )

    target_role = normalize_role((req.role or "").strip().upper())
    valid_roles = {"SUPER_ADMIN", "DATA_ENGINEER", "ANNOTATION_MANAGER", "ANNOTATOR"}
    if target_role not in valid_roles:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid role '{req.role}'. Valid roles: SUPER_ADMIN, DATA_ENGINEER, ANNOTATION_MANAGER, ANNOTATOR",
        )
    if target_role == "SUPER_ADMIN" and normalize_role(current_user.role) != "SUPER_ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only SUPER_ADMIN can create another SUPER_ADMIN account",
        )

    existing = db.query(User).filter(User.username == clean_username).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Username '{clean_username}' already exists",
        )

    new_user = User(
        username=clean_username,
        password_hash=hash_password(req.password),
        role=target_role,
        is_active=req.is_active,
    )
    db.add(new_user)
    db.flush()

    audit = AuditEvent(
        user_id=current_user.id,
        action="USER_CREATED",
        resource_type="user",
        resource_id=str(new_user.id),
        details={"username": new_user.username, "role": new_user.role},
    )
    db.add(audit)
    db.commit()
    db.refresh(new_user)
    return new_user


def _count_other_active_super_admins(db: Session, exclude_user_id: int) -> int:
    rows = (
        db.query(User)
        .filter(
            User.id != exclude_user_id,
            User.is_active.is_(True),
            User.role.in_(["SUPER_ADMIN", "ADMIN"]),
        )
        .with_for_update()
        .all()
    )
    return len(rows)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    req: UserUpdate,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == user_id).with_for_update().first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    target_norm_role = normalize_role(target.role)
    caller_norm_role = normalize_role(current_user.role)

    if target_norm_role == "SUPER_ADMIN" and caller_norm_role != "SUPER_ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only SUPER_ADMIN can modify a SUPER_ADMIN account",
        )

    if target.id == current_user.id and req.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot deactivate your own account",
        )

    new_role_norm = target_norm_role
    if req.role is not None:
        new_role_norm = normalize_role(req.role.strip().upper())
        valid_roles = {"SUPER_ADMIN", "DATA_ENGINEER", "ANNOTATION_MANAGER", "ANNOTATOR"}
        if new_role_norm not in valid_roles:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid role '{req.role}'. Valid roles: SUPER_ADMIN, DATA_ENGINEER, ANNOTATION_MANAGER, ANNOTATOR",
            )
        if target.id == current_user.id and new_role_norm != target_norm_role:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot change your own role",
            )

    will_lose_super_admin = target_norm_role == "SUPER_ADMIN" and target.is_active and (
        req.is_active is False or (req.role is not None and new_role_norm != "SUPER_ADMIN")
    )
    if will_lose_super_admin and _count_other_active_super_admins(db, target.id) == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot deactivate or demote the last active SUPER_ADMIN account",
        )

    changes = {}
    if req.is_active is not None:
        target.is_active = req.is_active
        changes["is_active"] = req.is_active
    if req.role is not None:
        target.role = new_role_norm
        changes["role"] = new_role_norm
    if req.password:
        if len(req.password) < 6:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password must be at least 6 characters",
            )
        target.password_hash = hash_password(req.password)
        changes["password_reset"] = True

    audit = AuditEvent(
        user_id=current_user.id,
        action="USER_UPDATED",
        resource_type="user",
        resource_id=str(target.id),
        details=changes,
    )
    db.add(audit)
    db.commit()
    db.refresh(target)
    return target


@router.delete("/{user_id}")
def delete_user(
    user_id: int,
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN"])),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.id == user_id).with_for_update().first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == current_user.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete your own account")

    target_norm_role = normalize_role(target.role)
    caller_norm_role = normalize_role(current_user.role)
    if target_norm_role == "SUPER_ADMIN":
        if caller_norm_role != "SUPER_ADMIN":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only SUPER_ADMIN can delete a SUPER_ADMIN account",
            )
        if _count_other_active_super_admins(db, target.id) == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot delete the last active SUPER_ADMIN account",
            )

    username = target.username
    try:
        # Detach nullable audit/approval references and remove user-owned devices before deletion
        db.query(AuditEvent).filter(AuditEvent.user_id == user_id).update(
            {AuditEvent.user_id: None}, synchronize_session=False
        )
        db.query(BackgroundDeclaration).filter(BackgroundDeclaration.approved_by == user_id).update(
            {BackgroundDeclaration.approved_by: None}, synchronize_session=False
        )
        db.query(Device).filter(Device.user_id == user_id).delete(synchronize_session=False)

        db.delete(target)
        audit = AuditEvent(
            user_id=current_user.id,
            action="USER_DELETED",
            resource_type="user",
            resource_id=str(user_id),
            details={"username": username},
        )
        db.add(audit)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"User '{username}' has linked assignments or annotation submissions and cannot be deleted; deactivate the account instead.",
        )

    return {"status": "ok", "message": f"User '{username}' deleted successfully"}


@router.get("/devices/list")
def list_devices(
    current_user: User = Depends(require_role(["SUPER_ADMIN", "ADMIN", "ANNOTATION_MANAGER", "DATA_ENGINEER"])),
    db: Session = Depends(get_db),
):
    """List enrolled annotator workstations and devices."""
    devices = (
        db.query(Device, User.username)
        .outerjoin(User, User.id == Device.user_id)
        .order_by(Device.last_seen_at.desc())
        .all()
    )
    return [
        {
            "id": d.id,
            "user_id": d.user_id,
            "username": username,
            "device_identifier": d.device_identifier,
            "name": d.name,
            "is_active": d.is_active,
            "last_seen_at": d.last_seen_at.isoformat() if d.last_seen_at else None,
        }
        for d, username in devices
    ]


@router.post("/devices/enroll", response_model=DeviceEnrollResponse)
def enroll_device(
    req: DeviceEnrollRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Enrolls an annotator desktop workstation device."""
    existing = db.query(Device).filter(Device.device_identifier == req.device_identifier).first()
    now_utc = datetime.now(timezone.utc)
    token = secrets.token_hex(32)

    if existing:
        if existing.user_id != current_user.id and normalize_role(current_user.role) != "SUPER_ADMIN":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Workstation identifier is already paired with another user",
            )
        existing.last_seen_at = now_utc
        existing.name = req.name
        existing.is_active = True
        existing.token_hash = hash_password(token)
        db.commit()
        return DeviceEnrollResponse(
            device_identifier=existing.device_identifier,
            name=existing.name,
            token=token,
        )

    device = Device(
        user_id=current_user.id,
        device_identifier=req.device_identifier,
        name=req.name,
        token_hash=hash_password(token),
        is_active=True,
        last_seen_at=now_utc,
    )
    db.add(device)
    db.commit()
    return DeviceEnrollResponse(
        device_identifier=device.device_identifier,
        name=device.name,
        token=token,
    )


@router.post("/heartbeat", response_model=HeartbeatResponse)
def heartbeat(
    req: HeartbeatRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Renews active image leases for the annotator."""
    now_utc = datetime.now(timezone.utc)
    device = db.query(Device).filter(Device.device_identifier == req.device_identifier).first()
    if device:
        device.last_seen_at = now_utc

    lease_renewed = False
    expires_at_str = None

    if req.active_assignment_id:
        assignment = (
            db.query(Assignment)
            .filter(
                Assignment.id == req.active_assignment_id,
                Assignment.annotator_id == current_user.id,
            )
            .first()
        )
        if assignment and assignment.status in {"ASSIGNED", "IN_PROGRESS", "READY"}:
            assignment.status = "IN_PROGRESS"
            expires_at = now_utc + timedelta(seconds=settings.lease_duration_seconds)
            assignment.expires_at = expires_at
            lease_renewed = True
            expires_at_str = expires_at.isoformat()

    db.commit()
    return HeartbeatResponse(
        status="ok",
        lease_renewed=lease_renewed,
        lease_expires_at=expires_at_str,
    )


@router.delete("/devices/{device_id}")
def delete_device(
    device_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Unregister a desktop workstation device."""
    device = db.query(Device).filter(Device.id == device_id).first()
    if not device:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workstation device not found")
    if device.user_id != current_user.id and normalize_role(current_user.role) != "SUPER_ADMIN":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to remove this workstation")

    dev_identifier = device.device_identifier
    db.delete(device)
    db.add(
        AuditEvent(
            user_id=current_user.id,
            action="DEVICE_REMOVED",
            resource_type="device",
            resource_id=str(device_id),
            details={"device_identifier": dev_identifier},
        )
    )
    db.commit()
    return {"status": "ok", "message": f"Workstation '{dev_identifier}' unregistered"}


@router.get("/desktop-client/download")
def download_desktop_client(
    current_user: User = Depends(get_current_user),
):
    """Package and download the DataNexus Annotator Desktop Client bundle."""
    local_app_dir = Path(os.getenv("DESKTOP_CLIENT_DIR", "/app/local-app"))
    if not local_app_dir.is_dir():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Annotator desktop client package directory not found on server",
        )

    buf = io.BytesIO()
    excluded_parts = {"__pycache__", ".venv", "work_data", ".git", ".pytest_cache"}
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(local_app_dir.rglob("*")):
            if not file_path.is_file():
                continue
            rel = file_path.relative_to(local_app_dir)
            if any(part in excluded_parts for part in rel.parts) or file_path.suffix == ".pyc":
                continue
            zf.write(file_path, arcname=f"local-app/{rel.as_posix()}")
    buf.seek(0)

    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="DataNexus-Annotator-Client.zip"',
            "X-Desktop-Client-Version": "2.4.0",
        },
    )
