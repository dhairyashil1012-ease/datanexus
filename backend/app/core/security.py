"""Security module: Argon2id password hashing, JWT tokens, CredentialCipher, CSRF."""

from datetime import datetime, timedelta, timezone
import secrets
from typing import Optional, Dict, Any

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken
import jwt

from app.core.config import get_settings

settings = get_settings()

ph = PasswordHasher(
    time_cost=2,
    memory_cost=65536,  # 64 MiB
    parallelism=2,
    hash_len=32,
    salt_len=16,
)

ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return ph.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    try:
        return ph.verify(hashed_password, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """Generate a signed JWT access token."""
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_expire_minutes)
    to_encode.update({"exp": expire, "iat": datetime.now(timezone.utc)})
    return jwt.encode(to_encode, settings.app_secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    """Decode and validate a JWT access token."""
    try:
        payload = jwt.decode(token, settings.app_secret_key, algorithms=[ALGORITHM])
        return payload
    except Exception:
        return None


def generate_csrf_token() -> str:
    """Generate a cryptographically secure random token for CSRF protection."""
    return secrets.token_urlsafe(32)


from fastapi import Header, HTTPException, status, Request


def require_api_key(
    request: Request,
    x_api_key: str | None = Header(default=None),
) -> str:
    """FastAPI dependency: allows valid JWT session/bearer token OR valid X-API-Key."""
    auth_header = request.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        payload = decode_access_token(token)
        if payload and "sub" in payload:
            return payload["sub"]
    query_token = request.query_params.get("token")
    if query_token:
        payload = decode_access_token(query_token)
        if payload and "sub" in payload:
            return payload["sub"]
    cfg = get_settings()
    if cfg.session_cookie_name in request.cookies:
        token = request.cookies.get(cfg.session_cookie_name)
        if token:
            payload = decode_access_token(token)
            if payload and "sub" in payload:
                return payload["sub"]
    if not cfg.api_key_set:
        return x_api_key or "default"
    if not x_api_key or x_api_key not in cfg.api_key_set:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key or session token",
        )
    return x_api_key


def require_api_key_query(api_key: str | None = None) -> str:
    """Variant for WebSocket endpoint query param validation."""
    cfg = get_settings()
    if not cfg.api_key_set:
        return api_key or "default"
    if not api_key or api_key not in cfg.api_key_set:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key",
        )
    return api_key


class CredentialCipher:
    """Fernet encryption/decryption for third-party connector credentials."""

    def __init__(self, key: str | None = None):
        cfg = get_settings()
        raw_key = key or cfg.credential_encryption_key
        if not raw_key:
            raise RuntimeError("CREDENTIAL_ENCRYPTION_KEY is not set.")
        self._fernet = Fernet(raw_key.encode() if isinstance(raw_key, str) else raw_key)

    def encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt(plaintext.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._fernet.decrypt(ciphertext).decode("utf-8")
        except InvalidToken as e:
            raise RuntimeError("Failed to decrypt credential value — invalid encryption key?") from e
