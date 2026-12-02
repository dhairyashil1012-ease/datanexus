"""Pydantic schemas for authentication and user management."""

from datetime import datetime
from typing import Optional, Dict, Any, List
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    username: str
    expires_in_seconds: Optional[int] = None


class UserCreate(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=6)
    role: str = Field(default="ANNOTATOR")
    is_active: bool = True


class UserUpdate(BaseModel):
    role: Optional[str] = None
    is_active: Optional[bool] = None
    password: Optional[str] = None


class UserOut(BaseModel):
    id: int
    username: str
    role: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str = Field(..., min_length=6)


class DeviceEnrollRequest(BaseModel):
    name: str
    device_identifier: str


class DeviceEnrollResponse(BaseModel):
    device_identifier: str
    name: str
    token: str


class HeartbeatRequest(BaseModel):
    device_identifier: str
    active_assignment_id: Optional[int] = None
    active_batch_progress: Optional[Dict[str, Any]] = None


class HeartbeatResponse(BaseModel):
    status: str = "ok"
    lease_renewed: bool = False
    lease_expires_at: Optional[str] = None
