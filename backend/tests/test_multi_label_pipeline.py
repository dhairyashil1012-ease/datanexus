"""Comprehensive Automated Test Suite for Multi-Label Data Curation & Annotation Pipeline.

Covers all 12 acceptance scenarios for Fire & Smoke Detection plus backward compatibility:
  TEST 1:  Single Fire image annotation & export
  TEST 2:  Single Smoke image annotation & export
  TEST 3:  One image containing Fire and Smoke
  TEST 4:  Multiple Fire objects in one image
  TEST 5:  Multiple Smoke objects in one image
  TEST 6:  Multiple objects from both classes in one image
  TEST 7:  Duplicate image from Fire and Smoke searches (canonical asset + merged provenance)
  TEST 8:  Desktop annotation submission (X-AnyLabeling JSON validation & full shape preservation)
  TEST 9:  Auto-annotation (multi-label SAM 3.1 taxonomy loop, class IDs, classes.txt, no duplicate AiPrediction)
  TEST 10: Dataset export (YOLO detection, YOLO segmentation, COCO detection, multi-label classification)
  TEST 11: Existing single-label dataset compatibility
  TEST 12: Multiple images with different class combinations (no cross-image or cross-class leakage)
  TEST 13: Multi-label relevance filtering (comma-separated "Fire, Smoke" OR-semantics)
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.registry import ensure_mappers_configured

ensure_mappers_configured()

from app.annotation.models import AnnotationSubmission, Assignment, AssignmentItem, Dataset, DatasetFile
from app.auth.models import User
from app.core.security import hash_password
from app.curation.db.models.asset import Asset
from app.curation.db.models.job import Job
from app.curation.db.models.job_source_task import JobSourceTask
from app.curation.domain.enums import AssetStatus, JobStatus, SourceType
from app.curation.filtering.canonical_selector import CanonicalSelector
from app.curation.filtering.sam3_filter import OUTCOME_ACCEPT, OUTCOME_REJECT, Sam3Verifier
from app.handoff.auto_annotate import _resolve_taxonomy_labels, run_auto_annotate_pipeline
from app.project.export_engine import ExportEngine
from app.project.models import AiPrediction, AnnotationReview, Project
from app.workers.sync_worker.transfer import validate_xanylabeling_schema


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


def _make_test_image(path: Path, color: tuple[int, int, int] = (200, 60, 20), size: tuple[int, int] = (640, 480)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, color=color)
    im.save(path, format="JPEG")
    return path


def _make_fire_smoke_project(db_session, task_type: str = "OBJECT_DETECTION") -> Project:
    proj = Project(
        id=uuid.uuid4(),
        project_code=f"FS-{uuid.uuid4().hex[:6].upper()}",
        name="Fire and Smoke Detection",
        task_type=task_type,
        target_labels=["Fire", "Smoke"],
        label_taxonomy=[
            {"name": "Fire", "color": "#ef4444", "prompts": ["fire", "flames"]},
            {"name": "Smoke", "color": "#64748b", "prompts": ["smoke", "plume"]},
        ],
        target_count=100,
        status="ACTIVE",
    )
    db_session.add(proj)
    db_session.flush()
    return proj


def _shape(label: str, x0: float, y0: float, x1: float, y1: float, shape_type: str = "rectangle") -> dict:
    if shape_type == "polygon":
        pts = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    else:
        pts = [[x0, y0], [x1, y1]]
    return {"label": label, "shape_type": shape_type, "points": pts, "group_id": None, "flags": {}}


# ---------------------------------------------------------------------------
# TESTS 1 - 6 & 10 & 12: Multi-Label Detection, Segmentation, Export & Isolation
# ---------------------------------------------------------------------------

def test_export_scenarios_1_through_6_and_12(db_session, tmp_path):
    """Covers TESTS 1, 2, 3, 4, 5, 6, 10, 12 using ExportEngine with realistic X-AnyLabeling payloads."""
    proj = _make_fire_smoke_project(db_session, task_type="OBJECT_DETECTION")
    classes = ["Fire", "Smoke"]

    img_configs = [
        # TEST 1: Single Fire image
        ("img_01_single_fire.jpg", [_shape("Fire", 100, 100, 220, 260)]),
        # TEST 2: Single Smoke image
        ("img_02_single_smoke.jpg", [_shape("Smoke", 50, 40, 300, 200)]),
        # TEST 3: One image containing Fire and Smoke
        ("img_03_fire_and_smoke.jpg", [_shape("Fire", 100, 120, 300, 400), _shape("Smoke", 350, 100, 500, 300)]),
        # TEST 4: Multiple Fire objects
        ("img_04_multi_fire.jpg", [_shape("Fire", 10, 10, 100, 100), _shape("Fire", 200, 150, 320, 300)]),
        # TEST 5: Multiple Smoke objects
        ("img_05_multi_smoke.jpg", [_shape("Smoke", 20, 20, 140, 140), _shape("Smoke", 300, 50, 450, 200), _shape("Smoke", 460, 220, 600, 400)]),
        # TEST 6: Multiple objects from both classes
        (
            "img_06_multi_both.jpg",
            [
                _shape("Fire", 50, 200, 150, 350),
                _shape("Fire", 180, 220, 280, 380),
                _shape("Smoke", 40, 20, 200, 180),
                _shape("Smoke", 250, 30, 450, 210),
            ],
        ),
    ]

    items = []
    for idx, (fname, shapes) in enumerate(img_configs, start=1):
        img_path = _make_test_image(tmp_path / "imgs" / fname)
        items.append({
            "id": idx,
            "filename": fname,
            "stem": Path(fname).stem,
            "image_bytes": img_path.read_bytes(),
            "image_path": img_path,
            "annotation_json": {
                "version": "0.4.0",
                "shapes": shapes,
                "imagePath": fname,
                "imageWidth": 640,
                "imageHeight": 480,
            },
            "mask_bytes": None,
        })

    # YOLO Detection Export
    yolo_dir = tmp_path / "yolo_out"
    ExportEngine._export_yolo_detection(items, classes, yolo_dir)

    assert (yolo_dir / "classes.txt").read_text().splitlines() == ["Fire", "Smoke"]

    # Check exact class IDs and row counts per image (no cross-image leakage)
    expected_classes = [
        ("img_01_single_fire", [0]),
        ("img_02_single_smoke", [1]),
        ("img_03_fire_and_smoke", [0, 1]),
        ("img_04_multi_fire", [0, 0]),
        ("img_05_multi_smoke", [1, 1, 1]),
        ("img_06_multi_both", [0, 0, 1, 1]),
    ]
    for stem, exp_ids in expected_classes:
        lines = [l for l in (yolo_dir / "labels" / f"{stem}.txt").read_text().splitlines() if l.strip()]
        got_ids = [int(l.split()[0]) for l in lines]
        assert got_ids == exp_ids, f"Mismatch for {stem}: expected {exp_ids}, got {got_ids}"

    # COCO Detection Export
    coco_dir = tmp_path / "coco_out"
    ExportEngine._export_coco_detection(items, classes, coco_dir, proj.name)
    coco_data = json.loads((coco_dir / "annotations" / "instances.json").read_text())
    assert coco_data["categories"] == [
        {"id": 1, "name": "Fire", "supercategory": "none"},
        {"id": 2, "name": "Smoke", "supercategory": "none"},
    ]
    assert len(coco_data["images"]) == 6
    assert len(coco_data["annotations"]) == 13


def test_multi_label_segmentation_and_classification_export(tmp_path):
    """Covers TEST 10 for YOLO segmentation and multi-label classification export."""
    classes = ["Fire", "Smoke"]
    img_path = _make_test_image(tmp_path / "seg.jpg")

    # Segmentation
    seg_items = [{
        "id": 1,
        "filename": "seg.jpg",
        "stem": "seg",
        "image_bytes": img_path.read_bytes(),
        "image_path": img_path,
        "annotation_json": {
            "imageWidth": 640,
            "imageHeight": 480,
            "shapes": [
                _shape("Fire", 10, 10, 100, 100, shape_type="polygon"),
                _shape("Smoke", 200, 50, 400, 250, shape_type="polygon"),
            ],
        },
    }]
    seg_dir = tmp_path / "yolo_seg"
    ExportEngine._export_yolo_segmentation(seg_items, classes, seg_dir)
    seg_lines = (seg_dir / "labels" / "seg.txt").read_text().splitlines()
    assert len(seg_lines) == 2
    assert seg_lines[0].startswith("0 ")
    assert seg_lines[1].startswith("1 ")

    # Multi-label Classification
    cls_items = [{
        "id": 2,
        "filename": "both.jpg",
        "stem": "both",
        "image_bytes": img_path.read_bytes(),
        "image_path": img_path,
        "annotation_json": {
            "flags": {"Fire": True, "Smoke": True},
            "shapes": [],
        },
    }]
    cls_dir = tmp_path / "cls_out"
    ExportEngine._export_classification(cls_items, classes, cls_dir, "CLASSIFICATION")
    assert (cls_dir / "Fire" / "both.jpg").exists()
    assert (cls_dir / "Smoke" / "both.jpg").exists()
    jsonl = json.loads((cls_dir / "manifest.jsonl").read_text().strip())
    assert jsonl["labels"] == ["Fire", "Smoke"]
    assert jsonl["class_ids"] == [0, 1]


# ---------------------------------------------------------------------------
# TEST 7: Duplicate Image from Fire & Smoke Searches Preserves Provenance
# ---------------------------------------------------------------------------

def test_duplicate_image_across_searches_preserves_provenance(db_session):
    """TEST 7: Same image from Fire search and Smoke search -> 1 canonical asset with both source associations."""
    proj = _make_fire_smoke_project(db_session)

    job_fire = Job(
        id=uuid.uuid4(),
        project_id=proj.id,
        name="Fire Search",
        query="Fire",
        sources=["web"],
        status=JobStatus.RUNNING,
    )
    job_smoke = Job(
        id=uuid.uuid4(),
        project_id=proj.id,
        name="Smoke Search",
        query="Smoke",
        sources=["kaggle"],
        status=JobStatus.RUNNING,
    )
    db_session.add_all([job_fire, job_smoke])
    db_session.flush()

    jst_fire = JobSourceTask(id=uuid.uuid4(), job_id=job_fire.id, source_type="web")
    jst_smoke = JobSourceTask(id=uuid.uuid4(), job_id=job_smoke.id, source_type="kaggle")
    db_session.add_all([jst_fire, jst_smoke])
    db_session.flush()

    shared_sha = "a" * 64
    asset_fire = Asset(
        id=uuid.uuid4(),
        job_id=job_fire.id,
        job_source_task_id=jst_fire.id,
        source_type=SourceType.WEB,
        source_item_id="web_001",
        checksum_sha256=shared_sha,
        width=800,
        height=600,
        file_format="jpg",
        status=AssetStatus.RELEVANCE_PASSED,
        classes=["Fire"],
        asset_metadata={"source_query": "Fire", "source_labels": ["Fire"]},
    )
    asset_smoke = Asset(
        id=uuid.uuid4(),
        job_id=job_smoke.id,
        job_source_task_id=jst_smoke.id,
        source_type=SourceType.KAGGLE,
        source_item_id="kaggle_001",
        checksum_sha256=shared_sha,
        width=800,
        height=600,
        file_format="jpg",
        status=AssetStatus.PROMOTED,
        classes=["Smoke"],
        asset_metadata={"source_query": "Smoke", "source_labels": ["Smoke"]},
    )
    db_session.add_all([asset_fire, asset_smoke])
    db_session.flush()

    CanonicalSelector.apply_duplicate_relationship(asset_fire, asset_smoke)

    assert asset_smoke.status == AssetStatus.DUPLICATE
    assert asset_smoke.is_duplicate_of == asset_fire.id
    assert set(asset_fire.classes) == {"Fire", "Smoke"}
    assert set(asset_fire.asset_metadata["source_labels"]) == {"Fire", "Smoke"}
    assert set(asset_fire.asset_metadata["source_job_ids"]) == {str(job_fire.id), str(job_smoke.id)}
    assert len(asset_fire.asset_metadata["merged_provenance"]) == 1
    assert asset_fire.asset_metadata["merged_provenance"][0]["source_item_id"] == "kaggle_001"


# ---------------------------------------------------------------------------
# TEST 8: Desktop Annotation Submission Validation
# ---------------------------------------------------------------------------

def test_desktop_xanylabeling_submission_preserves_multi_label_shapes():
    """TEST 8: Multi-class, multi-instance X-AnyLabeling payload passes validation intact."""
    payload = {
        "version": "0.4.0",
        "flags": {"task_type": "OBJECT_DETECTION"},
        "imagePath": "fire_smoke_001.jpg",
        "imageWidth": 1280,
        "imageHeight": 720,
        "shapes": [
            _shape("Fire", 100, 120, 300, 400, "rectangle"),
            _shape("Smoke", 350, 100, 450, 250, "polygon"),
            _shape("Smoke", 500, 150, 650, 350, "rectangle"),
        ],
    }
    valid, err = validate_xanylabeling_schema(payload, task_type="OBJECT_DETECTION")
    assert valid is True, f"Expected valid schema, got error: {err}"
    assert len(payload["shapes"]) == 3
    assert [s["label"] for s in payload["shapes"]] == ["Fire", "Smoke", "Smoke"]


# ---------------------------------------------------------------------------
# TEST 9 & TEST 11: Auto-Annotation Multi-Label + Single-Label Compatibility
# ---------------------------------------------------------------------------

def test_auto_annotate_multi_label_and_single_label_compat(db_session, tmp_path, monkeypatch):
    """TEST 9 & TEST 11: Multi-label SAM3 auto-annotation writes Fire (0) and Smoke (1) without duplicate AiPrediction."""
    proj = _make_fire_smoke_project(db_session, task_type="OBJECT_DETECTION")

    img_file = _make_test_image(tmp_path / "source" / "fire_smoke_001.jpg")
    job = Job(
        id=uuid.uuid4(),
        project_id=proj.id,
        name="Fire & Smoke Job",
        query="Fire, Smoke",
        sources=["web"],
        status=JobStatus.COMPLETED,
    )
    jst = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="web")
    ds = Dataset(
        project_id=proj.id,
        name=f"ds_ml_{uuid.uuid4().hex[:6]}",
        remote_name="local",
        remote_path=str(tmp_path / "datasets"),
        catalog_state="SCANNING",
    )
    db_session.add_all([job, jst, ds])
    db_session.flush()

    asset = Asset(
        id=uuid.uuid4(),
        job_id=job.id,
        job_source_task_id=jst.id,
        source_type=SourceType.WEB,
        source_item_id="fs_001",
        nas_path=str(img_file),
        width=640,
        height=480,
        file_format="jpg",
        status=AssetStatus.COMPLETED,
        checksum_sha256="b" * 64,
    )
    db_session.add(asset)
    db_session.commit()

    # Mock Sam3Verifier to return Fire box for "Fire" and 2 Smoke boxes for "Smoke"
    class FakeSam3:
        _processor = None

        def infer_concept(self, image_or_state, concept: str, **_kwargs):
            if concept.lower() == "fire":
                return {
                    "scores": np.array([0.92]),
                    "boxes": np.array([[50.0, 100.0, 200.0, 300.0]]),
                    "masks": None,
                    "image_size": (640, 480),
                    "state": None,
                }
            if concept.lower() == "smoke":
                return {
                    "scores": np.array([0.85, 0.78]),
                    "boxes": np.array([[100.0, 20.0, 300.0, 120.0], [350.0, 40.0, 550.0, 200.0]]),
                    "masks": None,
                    "image_size": (640, 480),
                    "state": None,
                }
            return {"scores": np.array([]), "boxes": None, "masks": None, "image_size": (640, 480), "state": None}

    # Redirect auto_annotate SessionLocal and /data/datasets to tmp_path & test session
    import app.handoff.auto_annotate as aa_mod

    monkeypatch.setattr(aa_mod, "Sam3Verifier", FakeSam3)
    monkeypatch.setattr(aa_mod, "SessionLocal", lambda: db_session)
    # Prevent db.close() inside run_auto_annotate_pipeline from closing our fixture session prematurely
    orig_close = db_session.close
    monkeypatch.setattr(db_session, "close", lambda: None)

    ds_dir = Path("/tmp/nas_annotation_mock/data/datasets") / ds.name
    try:
        res = run_auto_annotate_pipeline(str(job.id), ds.id)
        assert res["status"] == "ok"
        assert res["sam3_inferred"] == 1

        # Verify classes.txt
        classes_txt = (ds_dir / "classes.txt").read_text().splitlines()
        assert classes_txt == ["Fire", "Smoke"]

        # Verify X-AnyLabeling JSON has 3 shapes (1 Fire, 2 Smoke)
        xany = json.loads((ds_dir / "images" / f"{asset.id}.json").read_text())
        assert [s["label"] for s in xany["shapes"]] == ["Fire", "Smoke", "Smoke"]

        # Verify YOLO .txt sidecars are NOT generated during auto-annotation
        assert not (ds_dir / "labels" / f"{asset.id}.txt").exists()

        # Verify NO duplicate AiPrediction rows (must be exactly 3, not 6!)
        preds = db_session.query(AiPrediction).filter(AiPrediction.asset_id == asset.id).all()
        assert len(preds) == 3
        assert [(p.class_id, p.class_name) for p in preds] == [(0, "Fire"), (1, "Smoke"), (1, "Smoke")]

        # Verify AnnotationReview created
        rev = db_session.query(AnnotationReview).filter(AnnotationReview.asset_id == asset.id).first()
        assert rev is not None
        assert len(rev.annotation_data["shapes"]) == 3

        # TEST 11: Single-label fallback resolution
        single_labels = _resolve_taxonomy_labels(None, Job(query="Helmet", sources=["web"]))
        assert single_labels == ["Helmet"]
    finally:
        monkeypatch.setattr(db_session, "close", orig_close)
        shutil.rmtree(ds_dir, ignore_errors=True)
        # Clean up committed rows in this test since run_auto_annotate_pipeline calls db.commit()
        db_session.query(AiPrediction).filter(AiPrediction.asset_id == asset.id).delete()
        db_session.query(AnnotationReview).filter(AnnotationReview.asset_id == asset.id).delete()
        db_session.query(DatasetFile).filter(DatasetFile.dataset_id == ds.id).delete()
        db_session.query(Dataset).filter(Dataset.id == ds.id).delete()
        db_session.query(Asset).filter(Asset.id == asset.id).delete()
        db_session.query(JobSourceTask).filter(JobSourceTask.id == jst.id).delete()
        db_session.query(Job).filter(Job.id == job.id).delete()
        db_session.query(Project).filter(Project.id == proj.id).delete()
        db_session.commit()


# ---------------------------------------------------------------------------
# TEST 13: Multi-Label Filtering ("Fire, Smoke" OR-semantics)
# ---------------------------------------------------------------------------

def test_sam3_comma_separated_multi_label_filtering(tmp_path):
    """Verify Sam3Verifier.evaluate_asset accepts an image matching ANY label in 'Fire, Smoke'."""
    img_path = _make_test_image(tmp_path / "smoke_only.jpg")

    verifier = Sam3Verifier.__new__(Sam3Verifier)
    verifier.default_threshold = 0.40
    verifier._device = "cpu"
    verifier.model_id = "Meta-SAM-3.1"
    verifier.model_revision = "sam3.1_multiplex"

    class DummyProcessor:
        def set_image(self, img):
            return {"backbone_out": True}

    verifier._processor = DummyProcessor()

    def fake_infer(state, concept):
        if concept.lower() == "fire":
            return {"scores": np.array([0.10]), "max_score": 0.10}
        if concept.lower() == "smoke":
            return {"scores": np.array([0.88]), "max_score": 0.88}
        return {"scores": np.array([]), "max_score": 0.0}

    verifier.infer_concept = fake_infer
    outcome, score = verifier.evaluate_asset(img_path, "Fire, Smoke", threshold=0.40)
    assert outcome == OUTCOME_ACCEPT
    assert pytest.approx(score, 0.01) == 0.88

    # Neither Fire nor Smoke present -> REJECT
    verifier.infer_concept = lambda state, concept: {"scores": np.array([0.05]), "max_score": 0.05}
    outcome2, score2 = verifier.evaluate_asset(img_path, "Fire, Smoke", threshold=0.40)
    assert outcome2 == OUTCOME_REJECT
