"""Redis-backed rate limiting for authentication attempts."""

import logging
from fastapi import HTTPException, status
from app.core.config import get_settings
from app.core.redis_client import get_redis

logger = logging.getLogger(__name__)


def get_rate_limit_key(identifier: str) -> str:
    return f"rate_limit:login:{identifier}"


def check_login_rate_limit(identifier: str) -> None:
    """Check if identifier (IP or username) has exceeded failed login attempts."""
    settings = get_settings()
    try:
        r = get_redis()
        key = get_rate_limit_key(identifier)
        attempts = r.get(key)
        if attempts and int(attempts) >= settings.login_rate_limit_attempts:
            ttl = r.ttl(key)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed login attempts. Please try again in {max(ttl, 1)} seconds.",
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(f"Redis rate limiter check failed ({exc}), bypassing rate limit check")


def record_failed_login(identifier: str) -> int:
    """Record a failed login attempt; returns current count."""
    settings = get_settings()
    try:
        r = get_redis()
        key = get_rate_limit_key(identifier)
        pipe = r.pipeline()
        pipe.incr(key)
        pipe.expire(key, settings.login_rate_limit_window_s)
        results = pipe.execute()
        return int(results[0])
    except Exception as exc:
        logger.warning(f"Redis rate limiter record failed ({exc})")
        return 0


def clear_login_rate_limit(identifier: str) -> None:
    """Reset failed attempts on successful authentication."""
    try:
        r = get_redis()
        key = get_rate_limit_key(identifier)
        r.delete(key)
    except Exception as exc:
        logger.warning(f"Redis rate limiter reset failed ({exc})")
