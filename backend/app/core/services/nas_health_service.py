"""Centralized NAS health monitoring service backed by Redis.

All API status endpoints read cached health from Redis only.
Background Celery Beat tasks acquire a distributed lock (`nas:health:lock`)
and perform lightweight TCP reachability checks every 15 seconds.
Authenticated NAS checks only run on manual test/save or actual file transfers.
"""

from __future__ import annotations

import hashlib
import json
import logging
import socket
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.redis_client import get_redis

logger = logging.getLogger(__name__)

NAS_HEALTH_CURRENT_KEY = "nas:health:current"
NAS_HEALTH_LOCK_KEY = "nas:health:lock"
NAS_HEALTH_RECOVERY_LOCK_KEY = "nas:health:recovery_lock"

STATUS_CONNECTED = "CONNECTED"
STATUS_DISCONNECTED = "DISCONNECTED"
STATUS_UNKNOWN = "UNKNOWN"

_DEFAULT_PORTS = {
    "sftp": 22,
    "smb": 445,
    "ftp": 21,
    "webdav": 80,
    "nfs": 2049,
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso_age_seconds(iso_ts: Optional[str]) -> Optional[float]:
    if not iso_ts:
        return None
    try:
        dt = datetime.fromisoformat(iso_ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except Exception:
        return None


def compute_config_revision(config: Any | None) -> str:
    """Compute a non-secret fingerprint for the active NAS configuration."""
    if config is None:
        return "none"
    parts = [
        str(getattr(config, "protocol", "") or ""),
        str(getattr(config, "host", "") or ""),
        str(getattr(config, "port", "") or ""),
        str(getattr(config, "share", "") or ""),
        str(getattr(config, "base_path", "") or ""),
        str(getattr(config, "storage_path", "") or ""),
        str(getattr(config, "auth_mode", "") or ""),
        str(getattr(config, "username", "") or ""),
        str(getattr(config, "updated_at", "") or ""),
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:16]


def _tcp_probe(host: str, port: int, timeout: float = 2.5) -> tuple[bool, float | None, str | None]:
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            lat = round((time.monotonic() - t0) * 1000.0, 1)
            return True, lat, None
    except Exception as exc:
        lat = round((time.monotonic() - t0) * 1000.0, 1)
        return False, lat, str(exc)


def _trigger_reconnection_recovery(redis_client: Any) -> bool:
    """Clear offload cooldown and dispatch reconcile_nas_transfers exactly once."""
    token = str(uuid.uuid4())
    acquired = redis_client.set(NAS_HEALTH_RECOVERY_LOCK_KEY, token, nx=True, ex=30)
    if not acquired:
        return False
    try:
        redis_client.delete("nas_offload:cooldown")
        from app.curation.tasks.nas_tasks import reconcile_nas_transfers

        reconcile_nas_transfers.delay()
        logger.info(
            "[NAS HEALTH] Transitioned DISCONNECTED -> CONNECTED. "
            "Cleared nas_offload:cooldown and dispatched reconcile_nas_transfers."
        )
        return True
    except Exception as exc:
        logger.warning(f"[NAS HEALTH] Reconnection recovery dispatch failed: {exc}")
        return False


def invalidate_nas_health_cache(redis_client: Any | None = None) -> None:
    """Delete cached NAS health when configuration changes."""
    try:
        r = redis_client or get_redis()
        r.delete(NAS_HEALTH_CURRENT_KEY)
    except Exception as exc:
        logger.debug(f"Could not invalidate NAS health cache: {exc}")


def _unknown_status(
    *,
    configured: bool = False,
    protocol: str | None = None,
    host: str | None = None,
    port: int | None = None,
    is_stale: bool = True,
    message: str = "NAS health status unavailable",
    config_revision: str = "none",
) -> dict[str, Any]:
    return {
        "status": STATUS_UNKNOWN,
        "is_connected": False,
        "configured": configured,
        "connected": False,
        "protocol": protocol,
        "host": host,
        "port": port,
        "latency_ms": None,
        "config_revision": config_revision,
        "reachability": {
            "connected": False,
            "latency_ms": None,
        },
        "checked_at": None,
        "is_stale": is_stale,
        "message": message,
    }


def get_cached_nas_status(
    db: Session | None = None,
    *,
    redis_client: Any | None = None,
    stale_ttl_seconds: float | None = None,
) -> dict[str, Any]:
    """Read-only NAS status from Redis. Never performs TCP or Rclone probes."""
    settings = get_settings()
    stale_ttl = stale_ttl_seconds if stale_ttl_seconds is not None else settings.nas_health_stale_ttl_seconds
    r = redis_client or get_redis()

    current_rev: str | None = None
    if db is not None:
        try:
            from app.curation.services.nas_config_service import NasConfigService

            cfg = NasConfigService(db).get()
            current_rev = compute_config_revision(cfg)
        except Exception:
            current_rev = None

    raw = None
    try:
        raw = r.get(NAS_HEALTH_CURRENT_KEY)
    except Exception as exc:
        logger.warning(f"[NAS HEALTH] Redis read failed: {exc}")
        return _unknown_status(message="NAS health cache unavailable")

    if not raw:
        return _unknown_status(
            configured=current_rev not in (None, "none"),
            message="Waiting for NAS health check",
            config_revision=current_rev or "none",
        )

    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        data = json.loads(raw)
    except Exception:
        return _unknown_status(message="Invalid NAS health cache payload")

    if current_rev is not None and data.get("config_revision") != current_rev:
        return _unknown_status(
            configured=current_rev != "none",
            message="NAS configuration changed; awaiting fresh health check",
            config_revision=current_rev,
        )

    age = _parse_iso_age_seconds(data.get("checked_at"))
    is_stale = age is None or age > stale_ttl
    data["is_stale"] = is_stale
    if is_stale:
        data["status"] = STATUS_UNKNOWN
        data["is_connected"] = False
        data["connected"] = False
        if not data.get("message"):
            data["message"] = "NAS health status is stale"

    return data


def run_health_probe(
    db: Session,
    *,
    redis_client: Any | None = None,
    lock_ttl_seconds: int = 25,
) -> dict[str, Any] | None:
    """Execute a single distributed-locked TCP NAS reachability probe and store in Redis."""
    settings = get_settings()
    r = redis_client or get_redis()
    lock_token = str(uuid.uuid4())

    acquired = r.set(NAS_HEALTH_LOCK_KEY, lock_token, nx=True, ex=lock_ttl_seconds)
    if not acquired:
        logger.debug("[NAS HEALTH] Probe lock already held by another worker; skipping.")
        return None

    try:
        from app.curation.services.nas_config_service import NasConfigService

        config = NasConfigService(db).get()
        config_rev = compute_config_revision(config)
        cache_ttl = max(int(settings.nas_health_stale_ttl_seconds * 2), 120)

        prev_data: dict[str, Any] | None = None
        try:
            prev_raw = r.get(NAS_HEALTH_CURRENT_KEY)
            if prev_raw:
                prev_data = json.loads(prev_raw.decode("utf-8") if isinstance(prev_raw, bytes) else prev_raw)
        except Exception:
            prev_data = None

        if config is None or (not config.host and config.protocol != "local"):
            payload = _unknown_status(
                configured=False,
                is_stale=False,
                message="NAS not configured",
                config_revision=config_rev,
            )
            payload["checked_at"] = _now_iso()
            r.set(NAS_HEALTH_CURRENT_KEY, json.dumps(payload), ex=cache_ttl)
            return payload

        host = (config.host or "").strip()
        port = config.port or _DEFAULT_PORTS.get(config.protocol, 22)

        if config.protocol == "local":
            tcp_ok, latency_ms, tcp_err = True, 0.1, None
        else:
            tcp_ok, latency_ms, tcp_err = _tcp_probe(host, int(port), timeout=2.5)

        if tcp_ok:
            status = STATUS_CONNECTED
            is_connected = True
            message = "NAS TCP endpoint is reachable"
        else:
            status = STATUS_DISCONNECTED
            is_connected = False
            message = tcp_err or f"NAS unreachable at {host}:{port}"

        prev_status = (prev_data or {}).get("status")
        if prev_status == STATUS_DISCONNECTED and status == STATUS_CONNECTED:
            _trigger_reconnection_recovery(r)

        payload: dict[str, Any] = {
            "status": status,
            "is_connected": is_connected,
            "configured": True,
            "connected": is_connected,
            "protocol": config.protocol,
            "host": host,
            "port": int(port),
            "latency_ms": latency_ms,
            "config_revision": config_rev,
            "reachability": {
                "connected": tcp_ok,
                "latency_ms": latency_ms,
            },
            "checked_at": _now_iso(),
            "is_stale": False,
            "message": message,
        }
        r.set(NAS_HEALTH_CURRENT_KEY, json.dumps(payload), ex=cache_ttl)
        return payload
    finally:
        try:
            if r.get(NAS_HEALTH_LOCK_KEY) == lock_token.encode("utf-8") or r.get(NAS_HEALTH_LOCK_KEY) == lock_token:
                r.delete(NAS_HEALTH_LOCK_KEY)
        except Exception:
            pass
