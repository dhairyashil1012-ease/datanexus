"""Tests for local /data dataset routing vs remote Rclone NAS in sync_worker."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.annotation import nas_service
from app.annotation.assignment_service import restore_assignment_workspace
from app.annotation.models import (
    AnnotationSubmission,
    Assignment,
    AssignmentItem,
    Dataset,
    DatasetFile,
    User,
)
from app.annotation.nas_service import is_local_dataset_path, resolve_local_storage_path
from app.workers.sync_worker import staging, transfer


def test_is_local_dataset_path_distinguishes_local_from_remote(tmp_path):
    assert is_local_dataset_path("/data/datasets/tv-tv-f33c") is True
    assert is_local_dataset_path("data/datasets/tv-tv-f33c") is True
    assert is_local_dataset_path("/ai_data_collection/tv_100") is False
    assert is_local_dataset_path("") is False
    assert is_local_dataset_path(None) is False

    existing_dir = tmp_path / "custom_ds"
    existing_dir.mkdir()
    assert is_local_dataset_path(str(existing_dir)) is True


def test_resolve_local_storage_path_avoids_double_data_prefix(tmp_path):
    assert resolve_local_storage_path(
        "/data/datasets/tv-tv-f33c",
        local_dataset=True,
    ) == Path("/data/datasets/tv-tv-f33c")

    assert resolve_local_storage_path(
        "data/datasets/tv-tv-f33c/Dhairyashil/assignment_8",
        local_dataset=True,
    ) == Path("/data/datasets/tv-tv-f33c/Dhairyashil/assignment_8")

    assert resolve_local_storage_path(
        "assignments/assignment_8",
        local_dataset=True,
    ) == Path("/data/assignments/assignment_8")

    assert resolve_local_storage_path(
        "/data/datasets/tv-tv-f33c",
        mock_base_dir=tmp_path,
        local_dataset=True,
    ) == (tmp_path / "data/datasets/tv-tv-f33c").resolve()


class _FakeQuery:
    def __init__(self, first_val=None, all_val=None, count_val=0):
        self._first = first_val
        self._all = all_val if all_val is not None else ([] if first_val is None else [first_val])
        self._count = count_val

    def join(self, *args, **kwargs):
        return self

    def filter(self, *args, **kwargs):
        return self

    def order_by(self, *args, **kwargs):
        return self

    def first(self):
        return self._first

    def all(self):
        return self._all

    def count(self):
        return self._count


def test_local_dataset_staging_upload_and_restore_skip_rclone(tmp_path, monkeypatch):
    # Create an active non-empty rclone.conf to reproduce the production condition.
    rclone_cfg = tmp_path / "rclone.conf"
    rclone_cfg.write_text("[nas_default]\ntype = sftp\n", encoding="utf-8")
    monkeypatch.setattr(staging.settings, "RCLONE_CONFIG_PATH", str(rclone_cfg))
    monkeypatch.setattr(transfer.settings, "RCLONE_CONFIG_PATH", str(rclone_cfg))
    monkeypatch.setattr(nas_service, "resolve_rclone_config_path", lambda: str(rclone_cfg))

    cache_dir = tmp_path / "controller_cache"
    monkeypatch.setenv("CONTROLLER_CACHE_DIR", str(cache_dir))

    # Local dataset directory (exists locally on disk, simulating /data/datasets/tv-tv-f33c)
    ds_root = tmp_path / "data" / "datasets" / "tv-tv-f33c"
    img_dir = ds_root / "images"
    img_dir.mkdir(parents=True)
    img_bytes = b"\xff\xd8\xff\xe0fake-jpeg-data"
    img_path = img_dir / "sample1.jpg"
    img_path.write_bytes(img_bytes)
    img_path.with_suffix(".json").write_text('{"shapes": []}', encoding="utf-8")

    ws_rel = f"{str(ds_root).lstrip('/')}/alice/assignment_1"
    orig_resolve = nas_service.resolve_local_storage_path

    def fake_resolve(path_str, mock_base_dir=None, local_dataset=False):
        rel = (path_str or "").lstrip("/")
        if rel.startswith(str(tmp_path).lstrip("/")):
            return (Path("/") / rel).resolve()
        return orig_resolve(
            path_str,
            mock_base_dir=mock_base_dir if mock_base_dir is not None else tmp_path,
            local_dataset=local_dataset,
        )

    monkeypatch.setattr(nas_service, "resolve_local_storage_path", fake_resolve)
    monkeypatch.setattr(
        subprocess,
        "run",
        MagicMock(side_effect=AssertionError("rclone subprocess must not be invoked for local datasets")),
    )

    user = SimpleNamespace(id=57, username="alice")
    dataset = SimpleNamespace(
        id=133,
        name="tv-tv-f33c",
        remote_name="nas_default",
        remote_path=str(ds_root),
        project=SimpleNamespace(task_type="OBJECT_DETECTION"),
    )
    df = SimpleNamespace(
        id=21910,
        dataset_id=133,
        normalized_path="images/sample1.jpg",
        basename="sample1.jpg",
        size=len(img_bytes),
        fingerprint="fp1",
    )
    assignment = SimpleNamespace(
        id=8,
        dataset_id=133,
        dataset=dataset,
        annotator_id=57,
        status="PREPARING",
        catalog_version="v1",
        lease_generation=1,
        workspace_path=ws_rel,
    )
    item = SimpleNamespace(id=6, assignment_id=8, file_id=21910, ordinal=1, item_state="PENDING", error=None)
    sub = SimpleNamespace(
        id=2,
        assignment_id=8,
        file_id=21910,
        ownership_generation=1,
        raw_content=json.dumps({"shapes": [{"label": "tv", "points": [[1, 1], [10, 10]]}]}),
        validation_state="APPROVED",
        error=None,
    )

    def query_side_effect(model, *extra):
        if model is Assignment:
            return _FakeQuery(first_val=assignment)
        if model is Dataset:
            return _FakeQuery(first_val=dataset)
        if model is User:
            return _FakeQuery(first_val=user)
        if model is AssignmentItem and extra:
            return _FakeQuery(all_val=[(item, df)])
        if model is AssignmentItem:
            return _FakeQuery(first_val=item, all_val=[item], count_val=0)
        if model is DatasetFile:
            return _FakeQuery(first_val=df, all_val=[df])
        if model is AnnotationSubmission:
            return _FakeQuery(first_val=sub, all_val=[sub])
        return _FakeQuery()

    db = MagicMock()
    db.query.side_effect = query_side_effect

    # 1. Stage assignment locally despite non-empty rclone.conf
    ok = staging.prepare_assignment_workspace(db, assignment.id)
    assert ok is True
    assert assignment.status == "READY"
    assert (cache_dir / f"assignment_{assignment.id}" / ".ready").is_file()
    assert (cache_dir / f"assignment_{assignment.id}" / "images" / "images" / "sample1.jpg").is_file()

    # 2. Batch-upload locally without invoking rclone and without overwriting APPROVED validation_state
    assert transfer.upload_and_verify_annotations_batch(db, [sub.id]) is True
    assert item.item_state == "VERIFIED_COMPLETE"
    assert sub.validation_state == "APPROVED"
    assert assignment.status == "SUBMITTED_FOR_REVIEW"
    assert (ds_root / "alice" / "assignment_1" / "images" / "sample1.json").is_file()

    # 3. Cancelled assignment skips staging without resurrecting status to READY
    assignment.status = "CANCELLED"
    assert staging.prepare_assignment_workspace(db, assignment.id) is False
    assert assignment.status == "CANCELLED"

    # 4. Restoring workspace runs locally without calling rclone and avoids images/images/ nesting
    monkeypatch.setattr("app.annotation.assignment_service.release_assignment_claims", lambda *_a, **_kw: None)
    assert restore_assignment_workspace(db, assignment) is True
    assert not (ds_root / "alice" / "assignment_1").exists()
    assert (ds_root / "images" / "sample1.json").is_file()
    assert not (ds_root / "images" / "images").exists()
