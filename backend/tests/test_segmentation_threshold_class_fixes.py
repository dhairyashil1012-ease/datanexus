"""Regression tests for segmentation mask enforcement, >=80% threshold adherence, and strict class mapping."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from app.db.registry import ensure_mappers_configured

ensure_mappers_configured()

from app.annotation.models import Dataset
from app.curation.db.models.asset import Asset
from app.curation.db.models.job import Job
from app.curation.db.models.job_source_task import JobSourceTask
from app.curation.domain.enums import AssetStatus, JobStatus, SourceType
from app.curation.schemas.job import JobCreateRequest
from app.curation.services.job_service import JobService
from app.curation.services.threshold_utils import (
    normalize_threshold,
    resolve_auto_annotate_thresholds,
    resolve_job_relevance_threshold,
)
from app.handoff.auto_annotate import run_auto_annotate_pipeline
from app.project.models import AiPrediction, AnnotationReview, Project


def _make_img(path: Path, size=(640, 480)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color=(60, 120, 180)).save(path, format="JPEG")
    return path


def _redirect_dataset_paths(tmp_path: Path):
    orig_path = Path
    local_ds = tmp_path / "datasets"
    mock_ds = tmp_path / "mock_datasets"

    def _path_proxy(*args, **kwargs):
        p = orig_path(*args, **kwargs)
        s = str(p)
        if s.startswith("/data/datasets"):
            rel = s[len("/data/datasets"):].lstrip("/")
            return local_ds / rel if rel else local_ds
        if s.startswith("/tmp/nas_annotation_mock/data/datasets"):
            rel = s[len("/tmp/nas_annotation_mock/data/datasets"):].lstrip("/")
            return mock_ds / rel if rel else mock_ds
        return p

    return _path_proxy, local_ds


def test_threshold_resolution_honors_general_override_and_percentage():
    assert normalize_threshold(80) == 0.80
    assert normalize_threshold("0.85") == 0.85
    assert normalize_threshold(-0.1, default=0.4) == 0.4

    # General run override must beat stale job/project 0.35 defaults
    job_cfg = {
        "general": {"relevance_threshold": 0.8},
        "relevance_threshold": 0.35,
        "ai_config": {"sam3": {"confidence_threshold": 0.35}},
    }
    proj_ai = {"sam3": {"confidence_threshold": 0.35, "mask_threshold": 0.65, "mask_fineness": 0.002}}

    assert resolve_job_relevance_threshold(job_cfg, proj_ai) == 0.80
    conf, mask_t, fineness = resolve_auto_annotate_thresholds(job_cfg, proj_ai)
    assert conf == 0.80
    assert mask_t == 0.65
    assert fineness == 0.002

    # When project AI config was updated explicitly after job creation (0.35 -> 0.90), use 0.90
    proj_ai_updated = {"sam3": {"confidence_threshold": 0.90, "mask_threshold": 0.50}}
    conf2, _, _ = resolve_auto_annotate_thresholds(job_cfg, proj_ai_updated)
    assert conf2 == 0.90


def test_auto_annotate_enforces_high_threshold_and_filters_sub_80_detections(db_session, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    monkeypatch.setattr(db_session, "close", lambda: None)

    proj = Project(
        id=uuid.uuid4(),
        project_code=f"THR-{uuid.uuid4().hex[:6].upper()}",
        name="ball_thr_test",
        task_type="INSTANCE_SEGMENTATION",
        target_labels=["ball"],
        label_taxonomy=[{"id": 0, "name": "ball", "prompts": ["ball"], "synonyms": []}],
        ai_config={"sam3": {"enabled": True, "confidence_threshold": 0.35, "mask_threshold": 0.5, "mask_fineness": 0.001}},
        target_count=1,
        status="ACTIVE",
    )
    db_session.add(proj)
    job = Job(
        id=uuid.uuid4(),
        name="ball_thr_job",
        query="ball",
        sources=["web"],
        status=JobStatus.COMPLETED,
        project_id=proj.id,
        config={"general": {"relevance_threshold": 0.80}, "relevance_threshold": 0.35, "ai_config": proj.ai_config},
    )
    db_session.add(job)
    jst = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="web")
    ds = Dataset(
        project_id=proj.id,
        name=f"ds_thr_{uuid.uuid4().hex[:6]}",
        remote_name="local",
        remote_path=str(tmp_path / "datasets"),
        catalog_state="SCANNING",
    )
    db_session.add_all([jst, ds])
    db_session.flush()

    asset_id = uuid.uuid4()
    img_path = _make_img(tmp_path / "imgs" / f"{asset_id}.jpg")
    asset = Asset(
        id=asset_id,
        job_id=job.id,
        job_source_task_id=jst.id,
        source_type=SourceType.WEB,
        source_item_id="web_1",
        status=AssetStatus.COMPLETED,
        nas_path=str(img_path),
        width=640,
        height=480,
        file_format="jpg",
        checksum_sha256="a" * 64,
    )
    db_session.add(asset)
    db_session.flush()

    class _MixedScoreSam3:
        _processor = None

        def infer_concept(self, image_or_state, concept: str, **_kwargs):
            mask = np.zeros((480, 640), dtype=np.uint8)
            cv2.circle(mask, (320, 240), 70, 255, -1)
            return {
                "scores": np.array([0.45, 0.71, 0.86, 0.93]),
                "boxes": np.array([
                    [10.0, 10.0, 80.0, 80.0],
                    [90.0, 90.0, 170.0, 170.0],
                    [250.0, 170.0, 390.0, 310.0],
                    [255.0, 175.0, 385.0, 305.0],
                ]),
                "masks": [mask, mask, mask, mask],
                "image_size": (640, 480),
                "state": None,
            }

    proxy, local_ds = _redirect_dataset_paths(tmp_path)
    with (
        patch("app.handoff.auto_annotate.SessionLocal", return_value=db_session),
        patch("app.handoff.auto_annotate.Sam3Verifier", _MixedScoreSam3),
        patch("app.handoff.auto_annotate.Path", side_effect=proxy),
    ):
        res = run_auto_annotate_pipeline(str(job.id), ds.id)

    assert res["status"] == "ok"
    data = json.loads((local_ds / ds.name / "images" / f"{asset_id}.json").read_text(encoding="utf-8"))
    scores = [s["score"] for s in data["shapes"]]
    assert len(scores) == 2
    assert all(sc >= 0.80 for sc in scores)
    assert all(len(s["points"]) > 4 for s in data["shapes"])

    preds = db_session.query(AiPrediction).filter(AiPrediction.asset_id == asset_id).all()
    assert len(preds) == 2
    assert all(p.confidence >= 0.80 for p in preds)


def test_segmentation_never_emits_source_bbox_and_ignores_davis_mislabels(db_session, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    monkeypatch.setattr(db_session, "close", lambda: None)

    proj = Project(
        id=uuid.uuid4(),
        project_code=f"SEG-{uuid.uuid4().hex[:6].upper()}",
        name="ball_seg_test",
        task_type="INSTANCE_SEGMENTATION",
        target_labels=["ball"],
        label_taxonomy=[{"id": 0, "name": "ball", "prompts": ["ball"], "synonyms": []}],
        ai_config={"sam3": {"enabled": True, "confidence_threshold": 0.80, "mask_threshold": 0.5}},
        target_count=3,
        status="ACTIVE",
    )
    db_session.add(proj)
    job = Job(
        id=uuid.uuid4(),
        name="ball_seg_job",
        query="ball",
        sources=["davis", "open_images", "roboflow"],
        status=JobStatus.COMPLETED,
        project_id=proj.id,
    )
    db_session.add(job)
    jst_davis = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="davis")
    jst_oi = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="open_images")
    jst_rf = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="roboflow")
    ds = Dataset(
        project_id=proj.id,
        name=f"ds_seg_{uuid.uuid4().hex[:6]}",
        remote_name="local",
        remote_path=str(tmp_path / "datasets"),
        catalog_state="SCANNING",
    )
    db_session.add_all([jst_davis, jst_oi, jst_rf, ds])
    db_session.flush()

    # 1. DAVIS asset with bbox txt labeled as sequence name 'kid-football' (kid + ball)
    davis_id = uuid.uuid4()
    davis_img = _make_img(tmp_path / "src" / f"{davis_id}.jpg")
    davis_txt = tmp_path / "src" / f"{davis_id}.txt"
    davis_txt.write_text("0 0.50 0.50 0.40 0.80\n0 0.20 0.45 0.12 0.12\n")
    a_davis = Asset(
        id=davis_id, job_id=job.id, job_source_task_id=jst_davis.id,
        source_type=SourceType.DAVIS, source_item_id="davis_1",
        status=AssetStatus.COMPLETED, nas_path=str(davis_img),
        annotation_format="yolo_txt", annotation_nas_path=str(davis_txt),
        classes=["kid-football"], width=640, height=480, file_format="jpg", checksum_sha256="b" * 64,
    )

    # 2. OpenImages asset with box-only YOLO txt -> must NOT turn boxes into 4-point polygons in segmentation
    oi_id = uuid.uuid4()
    oi_img = _make_img(tmp_path / "src" / f"{oi_id}.jpg")
    oi_txt = tmp_path / "src" / f"{oi_id}.txt"
    oi_txt.write_text("0 0.50 0.50 0.30 0.60\n1 0.25 0.35 0.15 0.15\n")
    a_oi = Asset(
        id=oi_id, job_id=job.id, job_source_task_id=jst_oi.id,
        source_type=SourceType.OPEN_IMAGES, source_item_id="oi_1",
        status=AssetStatus.COMPLETED, nas_path=str(oi_img),
        annotation_format="yolo_txt", annotation_nas_path=str(oi_txt),
        classes=["person", "sports ball"], width=640, height=480, file_format="jpg", checksum_sha256="c" * 64,
    )

    # 3. Roboflow asset with REAL YOLO-seg polygon (>= 6 points) and class 'person' + 'sports ball'
    rf_id = uuid.uuid4()
    rf_img = _make_img(tmp_path / "src" / f"{rf_id}.jpg")
    rf_txt = tmp_path / "src" / f"{rf_id}.txt"
    rf_txt.write_text(
        "0 0.1 0.1 0.4 0.1 0.4 0.9 0.3 0.9 0.1 0.5\n"
        "1 0.50 0.30 0.60 0.35 0.62 0.45 0.55 0.52 0.45 0.48 0.43 0.36\n"
    )
    a_rf = Asset(
        id=rf_id, job_id=job.id, job_source_task_id=jst_rf.id,
        source_type=SourceType.ROBOFLOW, source_item_id="rf_1",
        status=AssetStatus.COMPLETED, nas_path=str(rf_img),
        annotation_format="yolo_txt", annotation_nas_path=str(rf_txt),
        classes=["person", "sports ball"], width=640, height=480, file_format="jpg", checksum_sha256="d" * 64,
    )
    db_session.add_all([a_davis, a_oi, a_rf])
    db_session.flush()

    class _CircleSam3:
        _processor = None

        def infer_concept(self, image_or_state, concept: str, **_kwargs):
            mask = np.zeros((480, 640), dtype=np.uint8)
            cv2.circle(mask, (200, 220), 60, 255, -1)
            return {
                "scores": np.array([0.92]),
                "boxes": np.array([[140.0, 160.0, 260.0, 280.0]]),
                "masks": [mask],
                "image_size": (640, 480),
                "state": None,
            }

    proxy, local_ds = _redirect_dataset_paths(tmp_path)
    with (
        patch("app.handoff.auto_annotate.SessionLocal", return_value=db_session),
        patch("app.handoff.auto_annotate.Sam3Verifier", _CircleSam3),
        patch("app.handoff.auto_annotate.Path", side_effect=proxy),
    ):
        res = run_auto_annotate_pipeline(str(job.id), ds.id)

    assert res["source_labels"] == 1  # Only rf (true polygon) reused source annotations
    assert res["sam3_inferred"] == 2  # DAVIS + box-only OpenImages segmented by SAM 3

    for aid in (davis_id, oi_id):
        jdata = json.loads((local_ds / ds.name / "images" / f"{aid}.json").read_text(encoding="utf-8"))
        assert len(jdata["shapes"]) == 1
        assert "description" not in jdata["shapes"][0]
        assert "description" not in jdata
        assert jdata["shapes"][0]["flags"].get("auto_annotated") is True
        assert len(jdata["shapes"][0]["points"]) > 4

    rf_data = json.loads((local_ds / ds.name / "images" / f"{rf_id}.json").read_text(encoding="utf-8"))
    # 'person' polygon dropped, only 'sports ball' mapped -> 'ball' with 6 points
    assert len(rf_data["shapes"]) == 1
    assert rf_data["shapes"][0]["label"] == "ball"
    assert len(rf_data["shapes"][0]["points"]) == 6


def test_detection_strict_class_mapping_drops_unmapped_classes(db_session, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)
    monkeypatch.setattr(db_session, "close", lambda: None)

    proj = Project(
        id=uuid.uuid4(),
        project_code=f"CLS-{uuid.uuid4().hex[:6].upper()}",
        name="fire_smoke_cls_test",
        task_type="OBJECT_DETECTION",
        target_labels=["Fire", "Smoke"],
        label_taxonomy=[
            {"id": 0, "name": "Fire", "prompts": ["Fire"], "synonyms": []},
            {"id": 1, "name": "Smoke", "prompts": ["Smoke"], "synonyms": []},
        ],
        target_count=1,
        status="ACTIVE",
    )
    db_session.add(proj)
    job = Job(
        id=uuid.uuid4(), name="fs_job", query="Fire, Smoke", sources=["open_images"],
        status=JobStatus.COMPLETED, project_id=proj.id,
    )
    db_session.add(job)
    jst = JobSourceTask(id=uuid.uuid4(), job_id=job.id, source_type="open_images")
    ds = Dataset(
        project_id=proj.id, name=f"ds_cls_{uuid.uuid4().hex[:6]}",
        remote_name="local", remote_path=str(tmp_path / "datasets"), catalog_state="SCANNING",
    )
    db_session.add_all([jst, ds])
    db_session.flush()

    aid = uuid.uuid4()
    img = _make_img(tmp_path / "src" / f"{aid}.jpg")
    txt = tmp_path / "src" / f"{aid}.txt"
    # class 0='car' (unmapped -> must NOT become 'Fire'), class 1='fire' (must become 'Fire', NOT 'Smoke')
    txt.write_text("0 0.5 0.5 0.4 0.4\n1 0.25 0.25 0.2 0.2\n")
    asset = Asset(
        id=aid, job_id=job.id, job_source_task_id=jst.id,
        source_type=SourceType.OPEN_IMAGES, source_item_id="oi_cls_1",
        status=AssetStatus.COMPLETED, nas_path=str(img),
        annotation_format="yolo_txt", annotation_nas_path=str(txt),
        classes=["car", "fire"], width=640, height=480, file_format="jpg", checksum_sha256="e" * 64,
    )
    db_session.add(asset)
    db_session.flush()

    proxy, local_ds = _redirect_dataset_paths(tmp_path)
    with (
        patch("app.handoff.auto_annotate.SessionLocal", return_value=db_session),
        patch("app.handoff.auto_annotate.Path", side_effect=proxy),
    ):
        res = run_auto_annotate_pipeline(str(job.id), ds.id)

    assert res["source_labels"] == 1
    assert res["sam3_inferred"] == 0
    jdata = json.loads((local_ds / ds.name / "images" / f"{aid}.json").read_text(encoding="utf-8"))
    assert [s["label"] for s in jdata["shapes"]] == ["Fire"]
    preds = db_session.query(AiPrediction).filter(AiPrediction.asset_id == aid).all()
    assert [(p.class_id, p.class_name) for p in preds] == [(0, "Fire")]


def test_job_create_preserves_general_relevance_threshold(db_session, monkeypatch):
    monkeypatch.setattr(db_session, "commit", db_session.flush)

    proj = Project(
        id=uuid.uuid4(),
        project_code=f"JOB-{uuid.uuid4().hex[:6].upper()}",
        name="ball_job_svc_test",
        task_type="INSTANCE_SEGMENTATION",
        target_labels=["ball"],
        ai_config={"sam3": {"enabled": True, "confidence_threshold": 0.35, "mask_threshold": 0.5}},
        target_count=10,
        status="ACTIVE",
    )
    db_session.add(proj)
    db_session.flush()

    req = JobCreateRequest(
        query="ball",
        target_count=10,
        config={"general": {"relevance_threshold": 0.85}},
    )
    assert req.config["relevance_threshold"] == 0.85

    job = JobService(db_session).create(
        query="ball",
        sources=[SourceType.WEB],
        target_count=10,
        config={"general": {"relevance_threshold": 0.85}, "ai_config": dict(proj.ai_config)},
        project_id=proj.id,
    )
    assert job.config["relevance_threshold"] == 0.85
    assert job.config["general"]["relevance_threshold"] == 0.85
    assert job.config["ai_config"]["sam3"]["confidence_threshold"] == 0.85

