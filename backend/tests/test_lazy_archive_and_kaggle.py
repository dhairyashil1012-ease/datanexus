"""Unit tests for Phase 1: LazyZipExtractor (Producer-Consumer batch unzip) & KaggleConnector size/lazy-stream."""

from __future__ import annotations

import io
import sys
import types
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from app.core.exceptions import JobStopped
from app.curation.connectors.archive_handler import LazyZipExtractor
from app.curation.connectors.base import SourceItem
from app.curation.connectors.kaggle_connector import KaggleConnector
from app.curation.domain.enums import SourceType


def _jpeg_bytes(color: tuple[int, int, int] = (255, 0, 0), size: tuple[int, int] = (128, 128)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, format="JPEG")
    return buf.getvalue()


def _build_multi_folder_zip(zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    img_data = _jpeg_bytes()
    with zipfile.ZipFile(zip_path, "w") as zf:
        for folder in ("fire", "smoke"):
            for i in range(5):
                zf.writestr(f"{folder}/images/img_{i}.jpg", img_data)
                zf.writestr(f"{folder}/labels/img_{i}.txt", "0 0.5 0.5 0.2 0.2\n")
        # Junk & path-traversal entries that must be ignored
        zf.writestr("__MACOSX/._img_0.jpg", b"junk")
        zf.writestr("../../evil.jpg", img_data)


def test_lazy_zip_extractor_interleaves_and_extracts_only_one_batch(tmp_path):
    zip_path = tmp_path / "dataset.zip"
    scratch = tmp_path / "scratch"
    _build_multi_folder_zip(zip_path)

    ext = LazyZipExtractor(zip_path, scratch, interleave_folders=True)
    assert ext.total_images == 10  # evil.jpg and __MACOSX excluded

    gen = ext.iter_images(start_index=0, batch_size=3)
    seen = []
    for idx, img_p, ann_p, rel in gen:
        assert img_p.exists()
        assert ann_p is not None and ann_p.exists()
        # Only batch_0_3 should exist on disk right now (never all 10 images!)
        extracted_imgs = list(scratch.rglob("*.jpg"))
        assert len(extracted_imgs) <= 3
        seen.append((idx, rel))
        if len(seen) == 4:
            gen.close()
            break

    # Interleaving means fire and smoke alternate in the first batch
    folders = [rel.split("/")[0] for _, rel in seen]
    assert folders[:4] == ["fire", "smoke", "fire", "smoke"]
    # Scratch batch dir is cleaned up on close()
    assert list(scratch.rglob("*.jpg")) == []


def test_lazy_zip_extractor_resume_from_start_index(tmp_path):
    zip_path = tmp_path / "dataset.zip"
    scratch = tmp_path / "scratch"
    _build_multi_folder_zip(zip_path)

    ext = LazyZipExtractor(zip_path, scratch, interleave_folders=True)
    resumed = list(ext.iter_images(start_index=6, batch_size=2))
    assert [idx for idx, _, _, _ in resumed] == [6, 7, 8, 9]
    assert list(scratch.rglob("*.jpg")) == []


def test_kaggle_discover_filters_oversized_datasets(monkeypatch):
    class FakeTag:
        def __init__(self, ref):
            self.ref = ref

    class FakeDS:
        def __init__(self, ref, total_bytes, tags=None):
            self.ref = ref
            self.totalBytes = total_bytes
            self.tags = tags or []
            self.licenseName = "MIT"

    fake_api = types.SimpleNamespace(
        authenticate=lambda: None,
        dataset_list=lambda search, file_type="all": [
            FakeDS("owner/huge-38gb", 38 * 1024**3, [FakeTag("image")]),
            FakeDS("owner/small-200mb", 200 * 1024**2, [FakeTag("image")]),
            FakeDS("owner/medium-1gb", 1 * 1024**3, []),
        ],
    )
    fake_kaggle_mod = types.SimpleNamespace(api=fake_api)
    monkeypatch.setitem(sys.modules, "kaggle", fake_kaggle_mod)

    conn = KaggleConnector()
    page = conn.discover(query="fire", cursor=None, limit=10)
    slugs = [it.dataset_identifier for it in page.items]
    assert "owner/huge-38gb" not in slugs
    assert slugs == ["owner/small-200mb", "owner/medium-1gb"]


def test_kaggle_fetch_streams_zip_lazily_and_stops_early(tmp_path, monkeypatch):
    # Prepare fake kaggle.api.dataset_download_files(unzip=False) that writes dataset.zip
    def fake_download_files(slug, path, unzip=False, quiet=True):
        assert unzip is False
        _build_multi_folder_zip(Path(path) / "dataset.zip")

    fake_api = types.SimpleNamespace(
        authenticate=lambda: None,
        dataset_download_files=fake_download_files,
    )
    monkeypatch.setitem(sys.modules, "kaggle", types.SimpleNamespace(api=fake_api))

    # Point work_root to tmp_path
    import app.curation.connectors.kaggle_connector as kc_mod
    orig_get_settings = kc_mod.get_settings

    class FakeSettings:
        work_root = tmp_path / "work"
        kaggle_lazy_batch_size = 2
        kaggle_max_dataset_bytes = 5 * 1024**3

    monkeypatch.setattr(kc_mod, "get_settings", lambda: FakeSettings())

    conn = KaggleConnector()
    item = SourceItem(source_type=SourceType.KAGGLE, external_ref={"slug": "owner/fire-smoke"}, dataset_identifier="owner/fire-smoke")

    yielded = []
    progress_updates = []

    def should_stop():
        return len(yielded) >= 3

    with pytest.raises(JobStopped):
        for draft in conn.fetch(
            item=item,
            workdir=tmp_path / "job_work",
            checkpoint={},
            should_stop=should_stop,
            on_progress=progress_updates.append,
        ):
            assert draft.local_tmp_path.exists()
            assert draft.annotation_tmp_path is not None and draft.annotation_tmp_path.exists()
            assert draft.annotation_format == "yolo_txt"
            yielded.append(draft.source_item_id)

    assert len(yielded) == 3
    # Checkpoint saved at walk_index=3 so resume continues cleanly
    assert progress_updates[-1]["checkpoint"]["walk_index"] == 3
    # Lazy scratch was cleaned up (no full-unzipped directory left behind)
    assert list((tmp_path / "job_work").rglob("*.jpg")) == []
