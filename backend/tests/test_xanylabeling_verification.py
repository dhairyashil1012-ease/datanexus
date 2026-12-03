"""End-to-End Verification & Regression Suite for X-AnyLabeling Compatibility.

Covers:
  1. Direct validation checks (missing image, corrupt/0-byte image, absolute path,
     extension mismatch e.g. .png vs .jpg, JSON syntax errors, dimension mismatch,
     out-of-bounds/NaN coords, spaces in filenames, invalid shape_type).
  2. Non-destructive batch repair (local flat + split images/annotations + NAS batch
     matching car-car-horse-f42e mixed .png/.jpg/.jpeg failures).
  3. Server auto_annotate.py end-to-end (preserving .png/.jpg/.jpeg extensions, co-located
     relative imagePath, NAS ../images/<name> relative imagePath, DatasetFile records,
     validation_report.json) across Object Detection (10 images), Instance/Semantic
     Segmentation (10 images), and Classification/OCR/Keypoint (10 images).
  4. Portable X-AnyLabeling verification export (ExportEngine XANYLABELING &
     ExportService xanylabeling + labelme relative paths), duplicate stem handling
     across batches, ZIP portability into an unrelated directory.
"""

from __future__ import annotations

import json
import os
import posixpath
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.registry import ensure_mappers_configured

ensure_mappers_configured()

from app.annotation.models import Dataset, DatasetFile
from app.curation.db.models.asset import Asset
from app.curation.db.models.job import Job
from app.curation.db.models.job_source_task import JobSourceTask
from app.curation.domain.enums import AssetStatus, JobStatus, SourceType
from app.curation.services.export_service import ExportAssetView, ExportService
from app.handoff.auto_annotate import run_auto_annotate_pipeline
from app.project.export_engine import ExportEngine
from app.project.models import Project
from app.utils.xanylabeling_validator import (
    DEFAULT_XANYLABELING_VERSION,
    normalize_xanylabeling_payload,
    repair_batch_directory,
    repair_nas_batch,
    validate_batch,
    validate_pair,
)


TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@db:5432/unified_platform",
)
engine = create_engine(TEST_DB_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture
def db_session():
    connection = engine.connect()
    transaction = connection.begin()
    session = TestingSessionLocal(bind=connection)
    yield session
    session.close()
    transaction.rollback()
    connection.close()


def _create_image(path: Path, size=(640, 480), fmt="JPEG", color=(120, 80, 40)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, color=color)
    im.save(path, format=fmt)
    return path


def _make_sample_json(
    image_path_ref: str,
    width: int = 640,
    height: int = 480,
    shape_type: str = "rectangle",
    label: str = "car",
) -> dict:
    if shape_type == "rectangle":
        pts = [[40.0, 50.0], [220.0, 180.0]]
    elif shape_type == "polygon":
        pts = [[40.0, 50.0], [220.0, 50.0], [220.0, 180.0], [40.0, 180.0]]
    elif shape_type == "point":
        pts = [[120.0, 140.0]]
    elif shape_type == "linestrip":
        pts = [[20.0, 20.0], [100.0, 40.0], [180.0, 90.0]]
    else:
        pts = [[40.0, 50.0], [220.0, 180.0]]

    return {
        "version": DEFAULT_XANYLABELING_VERSION,
        "flags": {},
        "shapes": [
            {
                "label": label,
                "score": 0.94,
                "points": pts,
                "group_id": None,
                "description": "text_sample" if shape_type == "polygon" else None,
                "difficult": False,
                "shape_type": shape_type,
                "flags": {},
                "attributes": {},
            }
        ],
        "imagePath": image_path_ref,
        "imageData": None,
        "imageHeight": height,
        "imageWidth": width,
        "description": None,
    }


class _FakeNasStorage:
    """In-memory directory-backed NAS fake mirroring NASClient / _SharedNasSession."""

    def __init__(self, root: Path):
        self.root = root
        self.uploads: list[tuple[Path, str]] = []

    def _resolve(self, remote_path: str) -> Path:
        clean = remote_path[6:] if remote_path.startswith("nas://") else remote_path
        return self.root / clean.lstrip("/")

    def exists(self, remote_path: str) -> bool:
        return self._resolve(remote_path).exists()

    def makedirs(self, remote_dir: str) -> None:
        self._resolve(remote_dir).mkdir(parents=True, exist_ok=True)

    def list_dir(self, remote_dir: str) -> list[dict]:
        target = self._resolve(remote_dir)
        if not target.is_dir():
            return []
        return [
            {"name": p.name, "is_dir": p.is_dir()}
            for p in sorted(target.iterdir(), key=lambda x: x.name)
        ]

    def download_file(self, remote_path: str, local_path: Path | str) -> Path:
        src = self._resolve(remote_path)
        if not src.exists():
            raise FileNotFoundError(remote_path)
        dst = Path(local_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return dst

    def upload_file(self, local_path: Path | str, remote_path: str) -> None:
        dst = self._resolve(remote_path)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local_path, dst)
        self.uploads.append((Path(local_path), remote_path))

    def download_to_cache(self, nas_path: str) -> Path:
        src = self._resolve(nas_path)
        if not src.exists():
            raise FileNotFoundError(nas_path)
        return src

    def reset(self) -> None:
        pass


# ---------------------------------------------------------------------------
# 1. Validator Scenarios (Failure Modes + Valid Formats)
# ---------------------------------------------------------------------------

def test_validator_catches_all_failure_modes(tmp_path: Path):
    # Scenario A: Valid co-located pair with space in filename and .png extension
    img_ok = _create_image(tmp_path / "car image 01.png", size=(800, 600), fmt="PNG")
    json_ok = tmp_path / "car image 01.json"
    json_ok.write_text(
        json.dumps(_make_sample_json("car image 01.png", width=800, height=600)),
        encoding="utf-8",
    )
    assert validate_pair(img_ok, json_ok) == []

    # Scenario B: Absolute server/Docker path
    json_abs = tmp_path / "abs.json"
    json_abs.write_text(
        json.dumps(_make_sample_json("/app/data/output/car image 01.png", width=800, height=600)),
        encoding="utf-8",
    )
    errs = validate_pair(img_ok, json_abs)
    assert any("relative" in e.lower() for e in errs)

    # Scenario C: Windows path
    json_win = tmp_path / "win.json"
    json_win.write_text(
        json.dumps(_make_sample_json(r"C:\exports\car image 01.png", width=800, height=600)),
        encoding="utf-8",
    )
    errs = validate_pair(img_ok, json_win)
    assert any("relative" in e.lower() for e in errs)

    # Scenario D: Extension mismatch (real .png on disk, JSON references .jpg)
    real_png = _create_image(tmp_path / "0cc239d3-6e22-4e75-b6e4-03554cc0495a.png", size=(640, 480), fmt="PNG")
    bad_ext_json = tmp_path / "0cc239d3-6e22-4e75-b6e4-03554cc0495a.json"
    bad_ext_json.write_text(
        json.dumps(_make_sample_json("0cc239d3-6e22-4e75-b6e4-03554cc0495a.jpg", width=640, height=480)),
        encoding="utf-8",
    )
    errs = validate_pair(real_png, bad_ext_json)
    assert any("does not exist" in e.lower() or "mismatch" in e.lower() for e in errs)

    # Scenario E: Zero-byte image
    zero_img = tmp_path / "zero.jpg"
    zero_img.write_bytes(b"")
    zero_json = tmp_path / "zero.json"
    zero_json.write_text(json.dumps(_make_sample_json("zero.jpg")), encoding="utf-8")
    errs = validate_pair(zero_img, zero_json)
    assert any("zero bytes" in e.lower() for e in errs)

    # Scenario F: Corrupt image bytes
    corrupt_img = tmp_path / "corrupt.jpg"
    corrupt_img.write_bytes(b"NOT_A_REAL_JPEG_STREAM_123456")
    corrupt_json = tmp_path / "corrupt.json"
    corrupt_json.write_text(json.dumps(_make_sample_json("corrupt.jpg")), encoding="utf-8")
    errs = validate_pair(corrupt_img, corrupt_json)
    assert any("corrupt" in e.lower() for e in errs)

    # Scenario G: Dimension mismatch & out-of-bounds coordinates
    dim_json = tmp_path / "dim_mismatch.json"
    bad_payload = _make_sample_json("car image 01.png", width=1920, height=1080)
    bad_payload["shapes"][0]["points"] = [[10.0, 20.0], [5000.0, 400.0]]
    dim_json.write_text(json.dumps(bad_payload), encoding="utf-8")
    errs = validate_pair(img_ok, dim_json)
    assert any("dimension mismatch" in e.lower() for e in errs)
    assert any("outside image bounds" in e.lower() for e in errs)

    # Scenario H: Invalid JSON syntax
    syntax_json = tmp_path / "syntax.json"
    syntax_json.write_text("{broken json", encoding="utf-8")
    errs = validate_pair(img_ok, syntax_json)
    assert any("invalid json syntax" in e.lower() for e in errs)


def test_validate_batch_reports_partial_and_missing(tmp_path: Path):
    batch = tmp_path / "batch_test"
    batch.mkdir()
    _create_image(batch / "img_001.jpg", size=(640, 480), fmt="JPEG")
    (batch / "img_001.json").write_text(json.dumps(_make_sample_json("img_001.jpg")), encoding="utf-8")

    # Missing image for img_002.json
    (batch / "img_002.json").write_text(json.dumps(_make_sample_json("img_002.jpg")), encoding="utf-8")

    report = validate_batch(batch, batch_id="batch_test")
    assert report["batch_id"] == "batch_test"
    assert report["valid_pairs"] == 1
    assert report["invalid_pairs"] == 1
    assert report["status"] == "PARTIALLY_VALID"
    assert any(err["error"] == "Referenced image does not exist" for err in report["errors"])


# ---------------------------------------------------------------------------
# 2. Repair Utility (Split NAS/Local + Non-Destructive Preservation)
# ---------------------------------------------------------------------------

def test_repair_nas_batch_fixes_extension_and_split_dirs_non_destructively(tmp_path: Path):
    nas_root = tmp_path / "nas_server"
    dataset_rel = "ai_data_collection/test/car_horse/car-car-horse-f42e"
    imgs_dir = nas_root / dataset_rel / "images"
    anns_dir = nas_root / dataset_rel / "annotations"
    imgs_dir.mkdir(parents=True)
    anns_dir.mkdir(parents=True)

    # Mixed .png, .jpg, .jpeg where legacy auto_annotate wrote imagePath = "<id>.jpg" for ALL of them
    samples = [
        ("0cc239d3-6e22-4e75-b6e4-03554cc0495a", ".png", "PNG", (720, 540), "horse"),
        ("11111111-2222-3333-4444-555555555555", ".jpg", "JPEG", (640, 480), "car"),
        ("aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", ".jpeg", "JPEG", (1024, 768), "car"),
    ]
    for stem, ext, pil_fmt, dims, lbl in samples:
        _create_image(imgs_dir / f"{stem}{ext}", size=dims, fmt=pil_fmt)
        legacy_json = _make_sample_json(f"{stem}.jpg", width=dims[0], height=dims[1], label=lbl)
        legacy_json["imagePath"] = f"/app/legacy_container/images/{stem}.jpg"
        (anns_dir / f"{stem}.json").write_text(json.dumps(legacy_json, indent=2), encoding="utf-8")

    fake_nas = _FakeNasStorage(nas_root)
    repaired_out = tmp_path / "repaired_export"
    report = repair_nas_batch(
        nas_client=fake_nas,
        remote_dataset_dir=dataset_rel,
        output_dir=repaired_out,
        batch_id="car-car-horse-f42e",
        update_remote_annotations=True,
    )

    assert report["status"] == "READY_FOR_VERIFICATION"
    assert report["total_images"] == 3
    assert report["valid_pairs"] == 3
    assert report["invalid_pairs"] == 0
    assert report["remote_annotations_updated"] == 3

    portable_dir = repaired_out / "car-car-horse-f42e"
    assert (portable_dir / "validation_report.json").is_file()
    assert (portable_dir / "classes.txt").is_file()

    # Check repaired co-located JSONs and updated remote NAS JSONs
    for stem, ext, _, dims, lbl in samples:
        local_json = json.loads((portable_dir / f"{stem}.json").read_text(encoding="utf-8"))
        assert local_json["imagePath"] == f"{stem}{ext}"
        assert local_json["imageWidth"] == dims[0]
        assert local_json["imageHeight"] == dims[1]
        assert local_json["shapes"][0]["label"] == lbl
        assert local_json["shapes"][0]["score"] == pytest.approx(0.94)
        assert (portable_dir / f"{stem}{ext}").exists()

        # Verify remote NAS annotations now resolve to ../images/<stem><ext>
        remote_json = json.loads((anns_dir / f"{stem}.json").read_text(encoding="utf-8"))
        assert remote_json["imagePath"] == f"../images/{stem}{ext}"
        assert (imgs_dir / f"{stem}{ext}").exists()  # original images untouched


# ---------------------------------------------------------------------------
# 3. End-to-End Auto-Annotate + Portable Export Across Tasks (10+ each)
# ---------------------------------------------------------------------------

def _run_e2e_task_check(
    db_session,
    tmp_path: Path,
    task_type: str,
    count: int,
    shape_mode: str,
    monkeypatch,
):
    # Ensure run_auto_annotate_pipeline's internal db.commit() stays inside the rollback transaction
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    monkeypatch.setattr(db_session, "close", lambda: None)

    project = Project(
        id=uuid.uuid4(),
        project_code=f"XANY-{uuid.uuid4().hex[:6].upper()}",
        name=f"xany_{task_type.lower()}",
        task_type=task_type,
        target_labels=["Car", "Horse"],
        label_taxonomy=[
            {"name": "Car", "prompts": ["car"]},
            {"name": "Horse", "prompts": ["horse"]},
        ],
        target_count=count,
        status="ACTIVE",
    )
    db_session.add(project)
    job = Job(
        id=uuid.uuid4(),
        name=f"job_{task_type.lower()}_{uuid.uuid4().hex[:4]}",
        query="Car, Horse",
        sources=["kaggle"],
        status=JobStatus.COMPLETED,
        project_id=project.id,
    )
    db_session.add(job)
    jst = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="kaggle")
    ds = Dataset(
        project_id=project.id,
        name=f"ds_xany_{task_type.lower()}_{uuid.uuid4().hex[:6]}",
        remote_name="local",
        remote_path=str(tmp_path / "datasets"),
        catalog_state="SCANNING",
    )
    db_session.add_all([jst, ds])
    db_session.flush()

    nas_root = tmp_path / f"nas_{task_type.lower()}"
    fake_nas = _FakeNasStorage(nas_root)
    ext_cycle = [(".png", "PNG"), (".jpg", "JPEG"), (".jpeg", "JPEG")]

    for idx in range(count):
        asset_id = uuid.uuid4()
        ext, pil_fmt = ext_cycle[idx % len(ext_cycle)]
        w, h = (800, 600) if idx % 2 == 0 else (640, 480)
        rel_img = f"ai_data_collection/{job.name}/images/{asset_id}{ext}"
        _create_image(nas_root / rel_img, size=(w, h), fmt=pil_fmt, color=(30 + idx, 100, 180))
        asset = Asset(
            id=asset_id,
            job_id=job.id,
            job_source_task_id=jst.id,
            source_type=SourceType.KAGGLE,
            source_item_id=f"item_{idx}",
            status=AssetStatus.COMPLETED,
            nas_path=f"nas://{rel_img}",
            width=w,
            height=h,
            file_format=ext.lstrip("."),
            checksum_sha256=f"{idx:064x}",
        )
        db_session.add(asset)
    db_session.flush()

    class _FakeSam3:
        _processor = None

        def infer_concept(self, image_or_state, concept: str, **_kwargs):
            w_img, h_img = (640, 480)
            if hasattr(image_or_state, "size"):
                w_img, h_img = image_or_state.size
            is_car = "car" in concept.lower()
            score = 0.91 if is_car else 0.87
            box = [40.0, 30.0, min(260.0, w_img - 10.0), min(210.0, h_img - 10.0)]
            if shape_mode == "polygon":
                mask = np.zeros((h_img, w_img), dtype=np.uint8)
                mask[40:200, 60:260] = 255
                return {
                    "scores": np.array([score]),
                    "boxes": np.array([box]),
                    "masks": [mask],
                    "image_size": (w_img, h_img),
                    "state": None,
                }
            return {
                "scores": np.array([score]),
                "boxes": np.array([box]),
                "masks": None,
                "image_size": (w_img, h_img),
                "state": None,
            }

    local_datasets_dir = tmp_path / "datasets"
    with (
        patch("app.handoff.auto_annotate.SessionLocal", return_value=db_session),
        patch("app.handoff.auto_annotate._SharedNasSession", return_value=fake_nas),
        patch("app.handoff.auto_annotate.Sam3Verifier", _FakeSam3),
        patch("app.handoff.auto_annotate.Path") as mock_path_cls,
        patch("app.project.export_engine.get_active_storage_params", return_value=None),
    ):
        # Redirect /data/datasets cleanly while passing other Path calls through
        orig_path = Path

        def _path_proxy(*args, **kwargs):
            p = orig_path(*args, **kwargs)
            p_str = str(p)
            if p_str.startswith("/data/datasets"):
                rel = p_str[len("/data/datasets"):].lstrip("/")
                return local_datasets_dir / rel if rel else local_datasets_dir
            if p_str.startswith("/tmp/nas_annotation_mock/data/datasets"):
                rel = p_str[len("/tmp/nas_annotation_mock/data/datasets"):].lstrip("/")
                return (tmp_path / "mock_datasets" / rel) if rel else (tmp_path / "mock_datasets")
            return p

        mock_path_cls.side_effect = _path_proxy
        result = run_auto_annotate_pipeline(str(job.id), ds.id)

    assert result["status"] == "ok"
    assert result["total_assets"] == count
    assert result["validation_status"] == "READY_FOR_VERIFICATION"

    # Point remote_path at our test directory so ExportEngine can gather without Docker /data mount
    ds.remote_path = str(local_datasets_dir / ds.name)
    db_session.flush()

    ds_images = list((local_datasets_dir / ds.name / "images").iterdir())
    png_imgs = [p for p in ds_images if p.suffix.lower() == ".png"]
    assert len(png_imgs) > 0, "Expected .png extensions to be preserved"

    # Check NAS JSON relative paths (../images/<id><ext>) and ensure NO .txt files were uploaded
    ann_nas_dir = nas_root / f"ai_data_collection/{job.name}/annotations"
    nas_jsons = list(ann_nas_dir.glob("*.json"))
    assert len(nas_jsons) == count
    assert list(ann_nas_dir.glob("*.txt")) == []
    assert not (local_datasets_dir / ds.name / "labels").exists()
    for nj in nas_jsons:
        jdata = json.loads(nj.read_text(encoding="utf-8"))
        assert jdata["imagePath"].startswith("../images/")
        resolved_target = posixpath.normpath(
            posixpath.join(f"ai_data_collection/{job.name}/annotations", jdata["imagePath"])
        )
        assert (nas_root / resolved_target).exists()

    # Run Dedicated Portable Verification Export via ExportEngine
    zip_out = tmp_path / f"export_{task_type.lower()}.zip"
    exp_res = ExportEngine.build_export(
        db=db_session,
        project_id=project.id,
        export_format="XANYLABELING",
        output_zip_path=zip_out,
    )
    assert exp_res["validation_status"] == "READY_FOR_VERIFICATION"
    assert exp_res["total_images"] == count

    # Unpack ZIP into a completely unrelated directory to prove standalone portability
    portable_unpack = tmp_path / f"workstation_{task_type.lower()}"
    with zipfile.ZipFile(zip_out, "r") as zf:
        zf.extractall(portable_unpack)

    batch_dir = portable_unpack / "xanylabeling_export" / "batch_001"
    assert batch_dir.is_dir()
    assert (batch_dir / "classes.txt").is_file()
    assert (batch_dir / "validation_report.json").is_file()

    post_report = validate_batch(batch_dir, batch_id="batch_001")
    assert post_report["status"] == "READY_FOR_VERIFICATION"
    assert post_report["total_images"] == count
    assert post_report["valid_pairs"] == count
    assert post_report["invalid_pairs"] == 0


def test_e2e_10_object_detection_images(db_session, tmp_path: Path, monkeypatch):
    _run_e2e_task_check(db_session, tmp_path, "OBJECT_DETECTION", count=10, shape_mode="rectangle", monkeypatch=monkeypatch)


def test_e2e_10_segmentation_images(db_session, tmp_path: Path, monkeypatch):
    _run_e2e_task_check(db_session, tmp_path, "INSTANCE_SEGMENTATION", count=10, shape_mode="polygon", monkeypatch=monkeypatch)


def test_e2e_10_other_supported_tasks_images(db_session, tmp_path: Path):
    """Test 10 images covering OCR, Classification, Keypoint/Linestrip + Duplicate Basenames."""
    project = Project(
        id=uuid.uuid4(),
        project_code=f"OTH-{uuid.uuid4().hex[:6].upper()}",
        name="MultiTask Other Types",
        task_type="OCR",
        target_labels=["plate", "joint", "highway"],
        status="ACTIVE",
    )
    db_session.add(project)
    ds_a = Dataset(
        name=f"ds_a_{uuid.uuid4().hex[:6]}",
        remote_name="local",
        remote_path=str(tmp_path / "ds_a"),
        project_id=project.id,
        catalog_state="READY",
    )
    ds_b = Dataset(
        name=f"ds_b_{uuid.uuid4().hex[:6]}",
        remote_name="local",
        remote_path=str(tmp_path / "ds_b"),
        project_id=project.id,
        catalog_state="READY",
    )
    db_session.add_all([ds_a, ds_b])
    db_session.flush()

    shape_configs = [
        ("polygon", "plate"),
        ("rectangle", "plate"),
        ("point", "joint"),
        ("linestrip", "highway"),
        ("polygon", "plate"),
    ]
    # 5 in ds_a + 5 in ds_b (including duplicate filename 'sample_0.png' across batches!)
    for batch_idx, ds in enumerate((ds_a, ds_b)):
        ds_imgs = Path(ds.remote_path) / "images"
        ds_imgs.mkdir(parents=True, exist_ok=True)
        for i in range(5):
            fname = f"sample_{i}.png"
            _create_image(ds_imgs / fname, size=(512, 384), fmt="PNG")
            st, lbl = shape_configs[i]
            payload = _make_sample_json(fname, width=512, height=384, shape_type=st, label=lbl)
            payload["flags"]["classification"] = "outdoor"
            payload["description"] = f"batch_{batch_idx}_ocr_{i}"
            (ds_imgs / f"sample_{i}.json").write_text(json.dumps(payload), encoding="utf-8")

            df = DatasetFile(
                dataset_id=ds.id,
                normalized_path=f"images/{fname}",
                basename=fname,
                extension=".png",
                category="IMAGE",
                size=(ds_imgs / fname).stat().st_size,
                file_state="ELIGIBLE",
                catalog_version="v1",
            )
            db_session.add(df)
    db_session.flush()

    zip_out = tmp_path / "other_types_export.zip"
    with patch("app.project.export_engine.get_active_storage_params", return_value=None):
        exp_res = ExportEngine.build_export(
            db=db_session,
            project_id=project.id,
            export_format="XANYLABELING",
            output_zip_path=zip_out,
        )

    assert exp_res["total_images"] == 10
    assert exp_res["validation_status"] == "READY_FOR_VERIFICATION"

    unpack = tmp_path / "other_unpack"
    with zipfile.ZipFile(zip_out, "r") as zf:
        zf.extractall(unpack)
    batch_dir = unpack / "xanylabeling_export" / "batch_001"
    report = validate_batch(batch_dir, batch_id="batch_001")
    assert report["valid_pairs"] == 10
    assert report["invalid_pairs"] == 0
    # Ensure deduplication kept both duplicate stems ('sample_0.png' and 'sample_0_1.png')
    assert (batch_dir / "sample_0.png").exists()
    assert (batch_dir / "sample_0_1.png").exists()


def test_curation_export_service_labelme_and_xanylabeling(tmp_path: Path):
    src_dir = tmp_path / "curation_src"
    src_img = _create_image(src_dir / "item 01.png", size=(640, 480), fmt="PNG")
    src_json = src_dir / "item 01.json"
    src_json.write_text(
        json.dumps(_make_sample_json("/wrong/docker/item 01.jpg", width=640, height=480)),
        encoding="utf-8",
    )

    view = ExportAssetView(
        id=str(uuid.uuid4()),
        source_type="local",
        source_url=None,
        dataset_identifier=None,
        license=None,
        nas_path=str(src_img),
        annotation_format="labelme",
        annotation_nas_path=str(src_json),
        width=640,
        height=480,
    )

    # 1. LabelMe split export sets exact relative ../images/<name>
    lm_zip = tmp_path / "labelme.zip"
    svc = ExportService()
    count = svc.build([view], "labelme", tmp_path / "stage_lm", lm_zip)
    assert count == 1
    with zipfile.ZipFile(lm_zip, "r") as zf:
        lm_data = json.loads(zf.read("annotations/item 01.json").decode("utf-8"))
        assert lm_data["imagePath"] == "../images/item 01.png"

    # 2. Portable X-AnyLabeling export creates xanylabeling_export/batch_001/
    xany_zip = tmp_path / "xany.zip"
    count2 = svc.build([view], "xanylabeling", tmp_path / "stage_xany", xany_zip)
    assert count2 == 1
    unpack = tmp_path / "unpack_svc"
    with zipfile.ZipFile(xany_zip, "r") as zf:
        zf.extractall(unpack)
    batch_dir = unpack / "xanylabeling_export" / "batch_001"
    report = validate_batch(batch_dir, batch_id="batch_001")
    assert report["status"] == "READY_FOR_VERIFICATION"
    assert report["valid_pairs"] == 1


def test_sam3_mask_fineness_controls_polygon_detail(db_session, tmp_path: Path, monkeypatch):
    """Lower mask_fineness (e.g. 0.0005) yields finer polygons with more points than higher (0.02)."""
    import cv2
    from app.curation.db.models.job_source_task import JobSourceTask

    monkeypatch.setattr(db_session, "commit", db_session.flush)
    monkeypatch.setattr(db_session, "close", lambda: None)

    def _run_with_fineness(fineness_val):
        ai_cfg = {"sam3": {"enabled": True, "confidence_threshold": 0.35, "mask_threshold": 0.5}}
        if fineness_val is not None:
            ai_cfg["sam3"]["mask_fineness"] = fineness_val

        proj = Project(
            id=uuid.uuid4(),
            project_code=f"FINE-{uuid.uuid4().hex[:6].upper()}",
            name=f"fineness_{fineness_val}",
            task_type="INSTANCE_SEGMENTATION",
            target_labels=["Car"],
            ai_config=ai_cfg,
            target_count=1,
            status="ACTIVE",
        )
        db_session.add(proj)
        job = Job(
            id=uuid.uuid4(),
            name=f"job_fine_{uuid.uuid4().hex[:6]}",
            query="Car",
            sources=["web"],
            status=JobStatus.COMPLETED,
            project_id=proj.id,
        )
        db_session.add(job)
        jst = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="web")
        ds = Dataset(
            project_id=proj.id,
            name=f"ds_fine_{uuid.uuid4().hex[:6]}",
            remote_name="local",
            remote_path=str(tmp_path / "datasets"),
            catalog_state="SCANNING",
        )
        db_session.add_all([jst, ds])
        db_session.flush()

        asset_id = uuid.uuid4()
        img_path = _create_image(tmp_path / f"src_{fineness_val}.png", size=(640, 480), fmt="PNG")
        asset = Asset(
            id=asset_id,
            job_id=job.id,
            job_source_task_id=jst.id,
            source_type=SourceType.WEB,
            source_item_id=f"item_{fineness_val}",
            status=AssetStatus.COMPLETED,
            nas_path=str(img_path),
            width=640,
            height=480,
            file_format="png",
            checksum_sha256=uuid.uuid4().hex + uuid.uuid4().hex,
        )
        db_session.add(asset)
        db_session.flush()

        class _CircleSam3:
            _processor = None

            def infer_concept(self, image_or_state, concept: str, **_kwargs):
                mask = np.zeros((480, 640), dtype=np.uint8)
                cv2.circle(mask, (320, 240), 150, 255, -1)
                return {
                    "scores": np.array([0.93]),
                    "boxes": np.array([[170.0, 90.0, 470.0, 390.0]]),
                    "masks": [mask],
                    "image_size": (640, 480),
                    "state": None,
                }

        local_ds_dir = tmp_path / "datasets"
        orig_path = Path

        def _path_proxy(*args, **kwargs):
            p = orig_path(*args, **kwargs)
            p_str = str(p)
            if p_str.startswith("/data/datasets"):
                rel = p_str[len("/data/datasets"):].lstrip("/")
                return local_ds_dir / rel if rel else local_ds_dir
            if p_str.startswith("/tmp/nas_annotation_mock/data/datasets"):
                rel = p_str[len("/tmp/nas_annotation_mock/data/datasets"):].lstrip("/")
                return (tmp_path / "mock_datasets" / rel) if rel else (tmp_path / "mock_datasets")
            return p

        with (
            patch("app.handoff.auto_annotate.SessionLocal", return_value=db_session),
            patch("app.handoff.auto_annotate.Sam3Verifier", _CircleSam3),
            patch("app.handoff.auto_annotate.Path") as mock_path_cls,
        ):
            mock_path_cls.side_effect = _path_proxy
            res = run_auto_annotate_pipeline(str(job.id), ds.id)

        assert res["validation_status"] == "READY_FOR_VERIFICATION"
        written = json.loads((local_ds_dir / ds.name / "images" / f"{asset_id}.json").read_text(encoding="utf-8"))
        return len(written["shapes"][0]["points"])

    pts_default = _run_with_fineness(None)
    pts_finer = _run_with_fineness(0.0005)
    pts_coarser = _run_with_fineness(0.02)

    assert pts_finer >= pts_default > pts_coarser
    assert pts_coarser >= 3
