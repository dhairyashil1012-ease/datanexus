"""Tests for the Deterministic Scenario-Aware & Yield-Driven Source Planning Agent."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from app.curation.domain.enums import JobSourceTaskStatus, JobStatus, SourceType
from app.curation.domain.source_priority import evaluate_sequential_execution_plan
from app.curation.services.agentic_planner import (
    classify_scenario,
    evaluate_source_policy,
    rank_sources_for_scenario,
)
from app.curation.services.source_dispatch_service import SourceDispatchService


ALL_SOURCES = list(SourceType)


def test_fire_smoke_small_shortfall_skips_driving_indoor_and_heavy_archives(tmp_path: Path):
    decisions = rank_sources_for_scenario(
        ALL_SOURCES,
        query="Fire, Smoke",
        task_type="OBJECT_DETECTION",
        target_count=200,
        accepted_count=199,
        work_root=tmp_path,
    )
    by_src = {d.source_type: d for d in decisions}

    # Driving & indoor datasets must be rejected for Fire, Smoke
    assert by_src[SourceType.NUSCENES].allowed is False
    assert "Domain mismatch" in by_src[SourceType.NUSCENES].reason
    assert by_src[SourceType.KITTI].allowed is False
    assert by_src[SourceType.SUN_RGBD].allowed is False

    # Heavy uncached archives (>5GB) must be cost-gated when remaining == 1
    assert by_src[SourceType.COCO].allowed is False
    assert by_src[SourceType.COCO].cost_gated is True
    assert by_src[SourceType.VISUAL_GENOME].allowed is False
    assert by_src[SourceType.VISUAL_GENOME].cost_gated is True

    # Fast streaming sources must be allowed and top-ranked
    top_allowed = [d.source_type for d in decisions if d.allowed]
    assert SourceType.WEB in top_allowed[:4]
    assert SourceType.ROBOFLOW in top_allowed[:4]
    assert SourceType.OPEN_IMAGES in top_allowed[:4]


def test_driving_query_matches_kitti_and_respects_cache_cost(tmp_path: Path):
    # Uncached KITTI (12GB) is cost-gated when remaining=5
    d_uncached = evaluate_source_policy(
        SourceType.KITTI,
        classify_scenario(query="car, pedestrian", target_count=100, accepted_count=95),
        work_root=tmp_path,
    )
    assert d_uncached.allowed is False
    assert d_uncached.cost_gated is True

    # Cached KITTI on disk is allowed and boosted for driving query
    (tmp_path / "_shared_cache" / "kitti" / "training").mkdir(parents=True)
    d_cached = evaluate_source_policy(
        SourceType.KITTI,
        classify_scenario(query="car, pedestrian", target_count=100, accepted_count=95),
        work_root=tmp_path,
    )
    assert d_cached.allowed is True
    assert d_cached.cached is True
    assert d_cached.domain_matched is True


def test_ocr_scenario_filters_non_ocr_datasets(tmp_path: Path):
    decisions = rank_sources_for_scenario(
        [SourceType.WEB, SourceType.ROBOFLOW, SourceType.COCO, SourceType.DAVIS, SourceType.KAGGLE],
        query="license plate",
        task_type="OCR",
        target_count=100,
        accepted_count=0,
        work_root=tmp_path,
    )
    by_src = {d.source_type: d for d in decisions}
    assert by_src[SourceType.WEB].allowed is True
    assert by_src[SourceType.ROBOFLOW].allowed is True
    assert by_src[SourceType.KAGGLE].allowed is True
    assert by_src[SourceType.COCO].allowed is False
    assert by_src[SourceType.DAVIS].allowed is False


def test_live_yield_and_circuit_breaker(tmp_path: Path):
    # YouTube hits bot check -> circuit-broken
    yt_task = SimpleNamespace(
        source_type="youtube",
        accepted_count=0,
        rejected_count=2,
        error_count=2,
        error_message="Sign in to confirm you're not a bot",
        status=JobSourceTaskStatus.PENDING,
        discovered_count=10,
        checkpoint={},
    )
    # Web has poor yield (1/20)
    web_task = SimpleNamespace(
        source_type="web",
        accepted_count=1,
        rejected_count=19,
        error_count=0,
        error_message=None,
        status=JobSourceTaskStatus.PENDING,
        discovered_count=50,
        checkpoint={},
    )
    # Roboflow has strong yield (18/20)
    rf_task = SimpleNamespace(
        source_type="roboflow",
        accepted_count=18,
        rejected_count=2,
        error_count=0,
        error_message=None,
        status=JobSourceTaskStatus.PENDING,
        discovered_count=50,
        checkpoint={},
    )
    # Open Images has 0% yield after 30 rejections -> circuit-broken
    oi_task = SimpleNamespace(
        source_type="open_images",
        accepted_count=0,
        rejected_count=30,
        error_count=0,
        error_message=None,
        status=JobSourceTaskStatus.PENDING,
        discovered_count=50,
        checkpoint={},
    )

    fake_job = SimpleNamespace(
        id="00000000-0000-0000-0000-000000000001",
        query="Fire, Smoke",
        target_count=200,
        accepted_count=19,
        status=JobStatus.RUNNING,
        sources=["youtube", "web", "roboflow", "open_images"],
        config={"task_type": "OBJECT_DETECTION"},
    )
    plan = evaluate_sequential_execution_plan(fake_job, [yt_task, web_task, rf_task, oi_task])

    assert plan.active_source == SourceType.ROBOFLOW
    assert plan.source_stats["youtube"].is_complete is True
    assert "Circuit breaker" in plan.source_stats["youtube"].waiting_reason
    assert plan.source_stats["open_images"].is_complete is True
    assert "Circuit breaker" in plan.source_stats["open_images"].waiting_reason


def test_source_dispatch_auto_mode_uses_scenario_planner():
    selected, mode = SourceDispatchService.resolve_sources(
        requested_sources=None,
        db=None,
        query="Fire, Smoke",
        task_type="OBJECT_DETECTION",
        target_count=25,
    )
    assert SourceType.WEB in selected
    assert SourceType.NUSCENES not in selected
    assert SourceType.KITTI not in selected
    assert SourceType.SUN_RGBD not in selected
    assert SourceType.COCO not in selected


def test_admit_candidate_skips_prior_project_source_item_id(monkeypatch):
    """Pre-download admission rejects source_item_id already collected in an earlier job of the same project."""
    import os
    import uuid
    from contextlib import contextmanager
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db.registry import ensure_mappers_configured

    ensure_mappers_configured()

    from app.curation.db.models.asset import Asset
    from app.curation.db.models.job import Job
    from app.curation.db.models.job_source_task import JobSourceTask
    from app.curation.domain.enums import AssetStatus
    from app.curation.services import candidate_reservation_service as crs
    from app.project.models import Project

    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@db:5432/unified_platform",
    )
    eng = create_engine(db_url, pool_pre_ping=True)
    SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    conn = eng.connect()
    tx = conn.begin()
    db = SessionMaker(bind=conn)
    try:
        proj = Project(
            id=uuid.uuid4(),
            project_code=f"DEDUP-{uuid.uuid4().hex[:6].upper()}",
            name="Cross Job Dedup Project",
            task_type="OBJECT_DETECTION",
            target_labels=["Fire"],
            target_count=500,
            status="ACTIVE",
        )
        db.add(proj)
        job1 = Job(
            id=uuid.uuid4(),
            project_id=proj.id,
            name="Prior 200 Job",
            query="Fire",
            sources=["web"],
            status=JobStatus.COMPLETED,
            target_count=200,
        )
        job2 = Job(
            id=uuid.uuid4(),
            project_id=proj.id,
            name="New 500 Job",
            query="Fire",
            sources=["web"],
            status=JobStatus.RUNNING,
            target_count=500,
        )
        db.add_all([job1, job2])
        db.flush()

        jst1 = JobSourceTask(id=uuid.uuid4(), job_id=job1.id, source_type="web")
        jst2 = JobSourceTask(id=uuid.uuid4(), job_id=job2.id, source_type="web")
        db.add_all([jst1, jst2])
        db.flush()

        prior_asset = Asset(
            id=uuid.uuid4(),
            job_id=job1.id,
            job_source_task_id=jst1.id,
            source_type=SourceType.WEB,
            source_item_id="web_img_001",
            status=AssetStatus.COMPLETED,
            checksum_sha256="a" * 64,
        )
        db.add(prior_asset)
        db.flush()

        @contextmanager
        def _fake_scope():
            yield db

        monkeypatch.setattr(crs, "session_scope", _fake_scope)
        res = crs.admit_candidate_for_task(jst2.id, "web", "web_img_001")
        assert res.status == crs.CandidateAdmissionStatus.DUPLICATE
    finally:
        db.close()
        tx.rollback()
        conn.close()


def test_cross_job_phash_deduplication_marks_resized_repeat_as_duplicate(monkeypatch):
    """run_deduplication catches resized/re-encoded repeats across jobs in the same project via phash."""
    import os
    import uuid
    from contextlib import contextmanager
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db.registry import ensure_mappers_configured

    ensure_mappers_configured()

    from app.curation.db.models.asset import Asset
    from app.curation.db.models.job import Job
    from app.curation.db.models.job_source_task import JobSourceTask
    from app.curation.domain.enums import AssetStatus
    from app.curation.tasks import filtering_tasks as ft
    from app.project.models import Project

    db_url = os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://postgres:postgres@db:5432/unified_platform",
    )
    eng = create_engine(db_url, pool_pre_ping=True)
    SessionMaker = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    conn = eng.connect()
    tx = conn.begin()
    db = SessionMaker(bind=conn)
    try:
        monkeypatch.setattr(db, "commit", db.flush)

        proj = Project(
            id=uuid.uuid4(),
            project_code=f"PHASH-{uuid.uuid4().hex[:6].upper()}",
            name="Cross Job Phash Project",
            task_type="OBJECT_DETECTION",
            target_labels=["Fire"],
            target_count=500,
            status="ACTIVE",
        )
        db.add(proj)
        job1 = Job(
            id=uuid.uuid4(),
            project_id=proj.id,
            name="Prior 200 Job",
            query="Fire",
            sources=["web"],
            status=JobStatus.COMPLETED,
            target_count=200,
        )
        job2 = Job(
            id=uuid.uuid4(),
            project_id=proj.id,
            name="New 500 Job",
            query="Fire",
            sources=["roboflow"],
            status=JobStatus.RUNNING,
            target_count=500,
        )
        db.add_all([job1, job2])
        db.flush()

        jst1 = JobSourceTask(id=uuid.uuid4(), job_id=job1.id, source_type="web")
        jst2 = JobSourceTask(id=uuid.uuid4(), job_id=job2.id, source_type="roboflow")
        db.add_all([jst1, jst2])
        db.flush()

        # Same phash, completely different SHA-256 (e.g. resized or re-encoded image)
        prior_asset = Asset(
            id=uuid.uuid4(),
            job_id=job1.id,
            job_source_task_id=jst1.id,
            source_type=SourceType.WEB,
            source_item_id="web_001",
            status=AssetStatus.COMPLETED,
            checksum_sha256="1" * 64,
            phash="ffffffff00000000",
        )
        new_repeat = Asset(
            id=uuid.uuid4(),
            job_id=job2.id,
            job_source_task_id=jst2.id,
            source_type=SourceType.ROBOFLOW,
            source_item_id="rf_999",
            status=AssetStatus.PROMOTED,
            checksum_sha256="2" * 64,
            phash="ffffffff00000000",
        )
        db.add_all([prior_asset, new_repeat])
        db.flush()

        @contextmanager
        def _fake_scope():
            yield db

        class _NoopRedis:
            def delete(self, *args, **kwargs):
                pass
            def publish(self, *args, **kwargs):
                pass

        monkeypatch.setattr(ft, "session_scope", _fake_scope)
        monkeypatch.setattr(ft, "get_redis", lambda: _NoopRedis())
        monkeypatch.setattr(ft, "ProgressPublisher", lambda *_a, **_kw: _NoopRedis())
        monkeypatch.setattr("app.curation.tasks.batch_orchestration.process_active_batch.delay", lambda *_a, **_kw: None)

        ft.run_deduplication.run(str(job2.id))
        db.refresh(prior_asset)
        db.refresh(new_repeat)
        assert prior_asset.status == AssetStatus.COMPLETED
        assert new_repeat.status == AssetStatus.DUPLICATE
    finally:
        db.close()
        tx.rollback()
        conn.close()
