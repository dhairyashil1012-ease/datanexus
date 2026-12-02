"""Authentication endpoints: login, logout, profile, password change."""

from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.auth.models import User
from app.annotation.models import AuditEvent
from app.auth.schemas import LoginRequest, TokenResponse, ChangePasswordRequest, UserOut
from app.core.security import verify_password, hash_password, create_access_token, generate_csrf_token
from app.core.permissions import get_current_user
from app.core.rate_limit import check_login_rate_limit, record_failed_login, clear_login_rate_limit
from app.core.config import get_settings

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])
settings = get_settings()


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest, response: Response, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else "unknown"

    # Enforce Redis rate limiting per client IP
    check_login_rate_limit(client_ip)

    user = db.query(User).filter(User.username == req.username).first()
    if not user or not verify_password(req.password, user.password_hash):
        record_failed_login(client_ip)
        # Record failed audit event
        try:
            audit = AuditEvent(
                user_id=user.id if user else None,
                action="LOGIN_FAILED",
                resource_type="auth",
                resource_id=req.username,
                details={"ip": client_ip, "reason": "invalid_credentials"},
                ip_address=client_ip,
            )
            db.add(audit)
            db.commit()
        except Exception:
            pass

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled",
        )

    # Success: reset rate limiter
    clear_login_rate_limit(client_ip)

    token = create_access_token(data={"sub": user.username, "role": user.role, "uid": user.id})
    csrf_token = generate_csrf_token()

    is_https = request.url.scheme == "https"

    # Set HTTP-only session cookie
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )

    # Set CSRF cookie (readable by frontend JS to attach in X-CSRF-Token header)
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=csrf_token,
        httponly=False,
        samesite="lax",
        secure=is_https,
        max_age=settings.access_token_expire_minutes * 60,
        path="/",
    )

    # Log successful audit event
    try:
        audit = AuditEvent(
            user_id=user.id,
            action="LOGIN_SUCCESS",
            resource_type="auth",
            resource_id=str(user.id),
            details={"username": user.username, "role": user.role},
            ip_address=client_ip,
        )
        db.add(audit)
        db.commit()
    except Exception:
        pass

    return TokenResponse(
        access_token=token,
        role=user.role,
        username=user.username,
        expires_in_seconds=settings.access_token_expire_minutes * 60,
    )


@router.post("/logout")
def logout(response: Response, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    response.delete_cookie(key=settings.csrf_cookie_name, path="/")

    try:
        audit = AuditEvent(
            user_id=current_user.id,
            action="LOGOUT",
            resource_type="auth",
            resource_id=str(current_user.id),
            details={"username": current_user.username},
            ip_address=request.client.host if request.client else None,
        )
        db.add(audit)
        db.commit()
    except Exception:
        pass

    return {"status": "ok", "message": "Logged out successfully"}


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.post("/change-password")
def change_password(
    req: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(req.old_password, current_user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password incorrect")

    if len(req.new_password) < 6:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New password must be at least 6 characters")

    current_user.password_hash = hash_password(req.new_password)
    try:
        audit = AuditEvent(
            user_id=current_user.id,
            action="PASSWORD_CHANGED",
            resource_type="auth",
            resource_id=str(current_user.id),
            details={"username": current_user.username},
        )
        db.add(audit)
        db.commit()
    except Exception:
        db.commit()

    return {"status": "ok", "message": "Password changed successfully"}
