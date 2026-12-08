"""Tests for centralized Redis-backed NAS health monitoring and status APIs."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.annotation.routers import nas as annotation_nas_router
from app.core.services import nas_health_service
from app.curation.api.v1 import nas as curation_nas_router


class _FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    def get(self, key: str):
        return self.store.get(key)

    def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        if nx and key in self.store:
            return False
        self.store[key] = value
        return True

    def delete(self, *keys: str):
        for k in keys:
            self.store.pop(k, None)


def _sample_config(host: str = "192.168.1.178", port: int = 2222):
    return SimpleNamespace(
        protocol="sftp",
        host=host,
        port=port,
        share="",
        base_path="",
        storage_path="",
        auth_mode="password",
        username="Annotation",
        updated_at="2026-12-07T10:00:00+00:00",
    )


def test_multiple_api_requests_return_cached_status_without_probing(monkeypatch):
    fake_redis = _FakeRedis()
    cfg = _sample_config()
    monkeypatch.setattr(
        "app.curation.services.nas_config_service.NasConfigService.get",
        lambda self: cfg,
    )
    tcp_mock = MagicMock(return_value=(True, 11.4, None))
    monkeypatch.setattr(nas_health_service, "_tcp_probe", tcp_mock)

    db = MagicMock()
    probe_res = nas_health_service.run_health_probe(db, redis_client=fake_redis)
    assert probe_res is not None
    assert probe_res["status"] == "CONNECTED"
    assert tcp_mock.call_count == 1

    # Multiple API calls must read Redis only without triggering new probes
    monkeypatch.setattr(nas_health_service, "get_redis", lambda: fake_redis)
    r1 = annotation_nas_router.get_nas_status()
    r2 = annotation_nas_router.get_nas_status()
    r3 = curation_nas_router.get_nas_status(db=db)
    assert r1["status"] == "CONNECTED"
    assert r2["checked_at"] == r1["checked_at"]
    assert r3.status == "CONNECTED"
    assert r3.connected is True
    assert tcp_mock.call_count == 1


def test_distributed_lock_prevents_concurrent_probes(monkeypatch):
    fake_redis = _FakeRedis()
    fake_redis.set(nas_health_service.NAS_HEALTH_LOCK_KEY, "other-worker", nx=True, ex=25)
    db = MagicMock()
    res = nas_health_service.run_health_probe(db, redis_client=fake_redis)
    assert res is None


def test_stale_and_expired_cache_returns_unknown(monkeypatch):
    fake_redis = _FakeRedis()
    monkeypatch.setattr(nas_health_service, "get_redis", lambda: fake_redis)
    # Missing cache -> UNKNOWN & is_stale=True
    empty_res = nas_health_service.get_cached_nas_status(redis_client=fake_redis)
    assert empty_res["status"] == "UNKNOWN"
    assert empty_res["is_stale"] is True

    # Expired checked_at -> UNKNOWN & is_stale=True
    old_ts = (datetime.now(timezone.utc) - timedelta(seconds=300)).isoformat()
    fake_redis.set(
        nas_health_service.NAS_HEALTH_CURRENT_KEY,
        json.dumps({"status": "CONNECTED", "is_connected": True, "connected": True, "checked_at": old_ts}),
    )
    stale_res = nas_health_service.get_cached_nas_status(redis_client=fake_redis, stale_ttl_seconds=60)
    assert stale_res["status"] == "UNKNOWN"
    assert stale_res["is_connected"] is False
    assert stale_res["is_stale"] is True


def test_disconnection_and_single_reconnection_recovery(monkeypatch):
    fake_redis = _FakeRedis()
    fake_redis.set("nas_offload:cooldown", "1")
    cfg = _sample_config()
    monkeypatch.setattr(
        "app.curation.services.nas_config_service.NasConfigService.get",
        lambda self: cfg,
    )
    reconcile_delay = MagicMock()
    monkeypatch.setattr("app.curation.tasks.nas_tasks.reconcile_nas_transfers.delay", reconcile_delay)

    db = MagicMock()

    # 1. Disconnected
    monkeypatch.setattr(nas_health_service, "_tcp_probe", lambda *_a, **_kw: (False, None, "Connection refused"))
    res_down = nas_health_service.run_health_probe(db, redis_client=fake_redis)
    assert res_down["status"] == "DISCONNECTED"
    assert res_down["is_connected"] is False
    assert reconcile_delay.call_count == 0

    # 2. Reconnected -> clears cooldown and dispatches reconcile_nas_transfers ONCE
    monkeypatch.setattr(nas_health_service, "_tcp_probe", lambda *_a, **_kw: (True, 8.2, None))
    res_up = nas_health_service.run_health_probe(db, redis_client=fake_redis)
    assert res_up["status"] == "CONNECTED"
    assert res_up["is_connected"] is True
    assert fake_redis.get("nas_offload:cooldown") is None
    assert reconcile_delay.call_count == 1

    # 3. Subsequent healthy probe does NOT re-trigger recovery
    res_up2 = nas_health_service.run_health_probe(db, redis_client=fake_redis)
    assert res_up2["status"] == "CONNECTED"
    assert reconcile_delay.call_count == 1
