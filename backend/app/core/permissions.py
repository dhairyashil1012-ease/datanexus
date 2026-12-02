"""Role-Based Access Control and authentication dependencies."""

from typing import Optional, List, Set
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.auth.models import User
from app.core.security import decode_access_token
from app.core.config import get_settings

settings = get_settings()
security = HTTPBearer(auto_error=False)

ROLE_ALIASES = {
    "ADMIN": "SUPER_ADMIN",
    "SUPER_ADMIN": "SUPER_ADMIN",
    "MANAGER": "ANNOTATION_MANAGER",
    "ANNOTATION_MANAGER": "ANNOTATION_MANAGER",
    "DATA_ENGINEER": "DATA_ENGINEER",
    "ANNOTATOR": "ANNOTATOR",
}


def normalize_role(role: str) -> str:
    return ROLE_ALIASES.get(role, role)


def get_current_user_optional(
    request: Request,
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Extract authenticated User from Bearer header, Session Cookie, or query param (for WebSocket handshake)."""
    token = None
    is_cookie_auth = False

    if auth and auth.credentials:
        token = auth.credentials
    elif settings.session_cookie_name in request.cookies:
        token = request.cookies.get(settings.session_cookie_name)
        is_cookie_auth = True
    elif "token" in request.query_params:
        token = request.query_params.get("token")
    elif "api_key" in request.query_params or "X-API-Key" in request.headers:
        # Legacy API key fallback: map to a virtual or system super_admin representation if valid
        key = request.query_params.get("api_key") or request.headers.get("X-API-Key")
        if key in settings.api_key_set:
            # Query or build system super_admin
            admin = db.query(User).filter(User.role.in_(["SUPER_ADMIN", "ADMIN"])).first()
            if admin and admin.is_active:
                return admin

    if not token:
        return None

    # CSRF protection for cookie-based state-changing requests
    if is_cookie_auth and request.method not in ("GET", "HEAD", "OPTIONS"):
        csrf_cookie = request.cookies.get(settings.csrf_cookie_name)
        csrf_header = request.headers.get("X-CSRF-Token")
        if not csrf_cookie or not csrf_header or csrf_cookie != csrf_header:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF token validation failed",
            )

    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        return None

    username = payload["sub"]
    user = db.query(User).filter(User.username == username).first()
    if not user or not user.is_active:
        return None

    return user


def get_current_user(
    user: Optional[User] = Depends(get_current_user_optional),
) -> User:
    """FastAPI dependency requiring an authenticated active User."""
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required or account is disabled",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_role(allowed_roles: List[str]):
    """Enforce that current_user has one of the allowed roles.
    SUPER_ADMIN always possesses unrestricted access across all routes.
    """
    normalized_allowed: Set[str] = {normalize_role(r) for r in allowed_roles}
    normalized_allowed.add("SUPER_ADMIN")  # Super admin is universal

    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        user_role = normalize_role(current_user.role)
        if user_role not in normalized_allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operation requires one of roles: {', '.join(allowed_roles)} (current: {current_user.role})",
            )
        return current_user

    return role_checker
