"""Deterministic Scenario-Aware & Yield-Driven Source Planning Agent.

Makes dynamic, zero-LLM orchestration decisions based on:
1. Query & task scenario (driving vs indoor vs hazard/custom vs OCR).
2. Remaining shortfall & archive download cost (blocks multi-GB uncached archives
   when only a small number of images remain, while boosting already-cached data).
3. Live source health & yield (promotes high-yield streaming sources and
   circuit-breaks sources with repeated failures or zero yield).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

from app.core.config import get_settings
from app.curation.connectors.query_terms import singularize
from app.curation.domain.enums import SourceType

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SourceProfile:
    source_type: SourceType
    domain_kind: str  # "general", "driving", "indoor", "video"
    domain_keywords: frozenset[str]
    estimated_archive_gb: float
    cache_sentinels: tuple[str, ...] = ()
    base_reliability: float = 0.7
    ocr_capable: bool = False


SOURCE_PROFILES: dict[SourceType, SourceProfile] = {
    SourceType.WEB: SourceProfile(
        source_type=SourceType.WEB,
        domain_kind="general",
        domain_keywords=frozenset(),
        estimated_archive_gb=0.0,
        base_reliability=0.97,
        ocr_capable=True,
    ),
    SourceType.KAGGLE: SourceProfile(
        source_type=SourceType.KAGGLE,
        domain_kind="general",
        domain_keywords=frozenset(),
        estimated_archive_gb=0.0,  # lazy batch extraction
        base_reliability=1.45,     # top weightage so Kaggle completes ahead of Web/other sources
        ocr_capable=True,
    ),
    SourceType.ROBOFLOW: SourceProfile(
        source_type=SourceType.ROBOFLOW,
        domain_kind="general",
        domain_keywords=frozenset(),
        estimated_archive_gb=0.0,
        base_reliability=1.10,     # high weightage for labeled Roboflow datasets
        ocr_capable=True,
    ),
    SourceType.OPEN_IMAGES: SourceProfile(
        source_type=SourceType.OPEN_IMAGES,
        domain_kind="general",
        domain_keywords=frozenset(),
        estimated_archive_gb=0.0,
        base_reliability=0.91,
        ocr_capable=True,
    ),
    SourceType.NAS_SHARE: SourceProfile(
        source_type=SourceType.NAS_SHARE,
        domain_kind="general",
        domain_keywords=frozenset(),
        estimated_archive_gb=0.0,
        base_reliability=0.88,
        ocr_capable=True,
    ),
    SourceType.YOUTUBE: SourceProfile(
        source_type=SourceType.YOUTUBE,
        domain_kind="general",
        domain_keywords=frozenset({"video", "clip", "footage", "cctv", "dashcam", "action"}),
        estimated_archive_gb=0.0,
        base_reliability=0.55,
        ocr_capable=False,
    ),
    SourceType.DAVIS: SourceProfile(
        source_type=SourceType.DAVIS,
        domain_kind="video",
        domain_keywords=frozenset({"video", "tracking", "segmentation", "person", "car", "dog", "horse", "bicycle"}),
        estimated_archive_gb=1.1,
        cache_sentinels=("davis/DAVIS",),
        base_reliability=0.60,
        ocr_capable=False,
    ),
    SourceType.PASCAL_VOC: SourceProfile(
        source_type=SourceType.PASCAL_VOC,
        domain_kind="general",
        domain_keywords=frozenset({
            "aeroplane", "airplane", "bicycle", "bird", "boat", "bottle", "bus", "car",
            "cat", "chair", "cow", "diningtable", "dog", "horse", "motorbike", "motorcycle",
            "person", "pottedplant", "sheep", "sofa", "train", "tvmonitor",
        }),
        estimated_archive_gb=2.0,
        cache_sentinels=("pascal_voc/VOCdevkit",),
        base_reliability=0.68,
        ocr_capable=False,
    ),
    SourceType.SUN_RGBD: SourceProfile(
        source_type=SourceType.SUN_RGBD,
        domain_kind="indoor",
        domain_keywords=frozenset({
            "indoor", "room", "furniture", "chair", "table", "desk", "sofa", "couch",
            "bed", "lamp", "cabinet", "shelf", "kitchen", "office", "bedroom", "living",
            "monitor", "toilet", "sink", "pillow", "door", "window",
        }),
        estimated_archive_gb=6.8,
        cache_sentinels=("sun_rgbd/SUNRGBD",),
        base_reliability=0.52,
        ocr_capable=False,
    ),
    SourceType.KITTI: SourceProfile(
        source_type=SourceType.KITTI,
        domain_kind="driving",
        domain_keywords=frozenset({
            "car", "van", "truck", "pedestrian", "person", "cyclist", "bicycle",
            "tram", "vehicle", "traffic", "street", "road", "driving", "autonomous",
        }),
        estimated_archive_gb=12.0,
        cache_sentinels=("kitti/training",),
        base_reliability=0.50,
        ocr_capable=False,
    ),
    SourceType.VISUAL_GENOME: SourceProfile(
        source_type=SourceType.VISUAL_GENOME,
        domain_kind="general",
        domain_keywords=frozenset(),
        estimated_archive_gb=15.0,
        cache_sentinels=("visual_genome/VG_100K",),
        base_reliability=0.48,
        ocr_capable=False,
    ),
    SourceType.NUSCENES: SourceProfile(
        source_type=SourceType.NUSCENES,
        domain_kind="driving",
        domain_keywords=frozenset({
            "car", "truck", "bus", "trailer", "construction", "pedestrian", "person",
            "motorcycle", "bicycle", "cone", "barrier", "vehicle", "traffic", "street",
            "road", "driving", "autonomous",
        }),
        estimated_archive_gb=0.12,  # mini default; full is gated
        cache_sentinels=("nuimages/v1.0-mini", "nuimages_full/samples"),
        base_reliability=0.52,
        ocr_capable=False,
    ),
    SourceType.COCO: SourceProfile(
        source_type=SourceType.COCO,
        domain_kind="general",
        domain_keywords=frozenset({
            "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck",
            "boat", "traffic", "bird", "cat", "dog", "horse", "sheep", "cow", "elephant",
            "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "bottle",
            "cup", "fork", "knife", "spoon", "bowl", "banana", "apple", "sandwich",
            "chair", "couch", "bed", "table", "toilet", "tv", "laptop", "mouse",
            "keyboard", "cell", "phone", "book", "clock", "vase",
        }),
        estimated_archive_gb=19.0,
        cache_sentinels=("coco/train2017", "coco/val2017"),
        base_reliability=0.55,
        ocr_capable=False,
    ),
}

_DRIVING_HINTS = SOURCE_PROFILES[SourceType.KITTI].domain_keywords | SOURCE_PROFILES[SourceType.NUSCENES].domain_keywords
_INDOOR_HINTS = SOURCE_PROFILES[SourceType.SUN_RGBD].domain_keywords
_PERMANENT_ERROR_MARKERS = (
    "sign in to confirm",
    "not a bot",
    "403 forbidden",
    "invalid api key",
    "unauthorized",
    "oversized nuimages archive",
)


@dataclass
class ScenarioContext:
    query: str
    tokens: frozenset[str]
    task_type: str
    target_count: int
    accepted_count: int
    remaining: int
    small_shortfall: bool
    is_driving_query: bool
    is_indoor_query: bool
    is_ocr_query: bool


@dataclass
class SourceDecision:
    source_type: SourceType
    allowed: bool
    score: float
    reason: str
    circuit_broken: bool = False
    cost_gated: bool = False
    domain_matched: bool = False
    cached: bool = False


def _tokenize_query(query: str) -> frozenset[str]:
    raw_tokens = [t for t in re.split(r"[\s,;/|&+._-]+", (query or "").lower()) if t]
    expanded = set(raw_tokens)
    for t in raw_tokens:
        expanded.add(singularize(t))
    return frozenset(expanded)


def classify_scenario(
    query: str = "",
    task_type: str = "OBJECT_DETECTION",
    target_count: Optional[int] = None,
    accepted_count: Optional[int] = None,
) -> ScenarioContext:
    """Extract deterministic scenario features from a job's query, task type, and progress."""
    tokens = _tokenize_query(query)
    t_count = int(target_count) if target_count is not None else 200
    a_count = int(accepted_count) if accepted_count is not None else 0
    remaining = max(0, t_count - a_count)
    norm_task = (task_type or "OBJECT_DETECTION").upper().strip()

    return ScenarioContext(
        query=query or "",
        tokens=tokens,
        task_type=norm_task,
        target_count=t_count,
        accepted_count=a_count,
        remaining=remaining,
        small_shortfall=(remaining <= 50),
        is_driving_query=bool(tokens & _DRIVING_HINTS),
        is_indoor_query=bool(tokens & _INDOOR_HINTS),
        is_ocr_query=("OCR" in norm_task or "TEXT" in norm_task),
    )


def is_source_cached(source_type: SourceType, work_root: Optional[Path] = None) -> bool:
    """Return True if this source's shared archive cache is already extracted on disk."""
    profile = SOURCE_PROFILES.get(source_type)
    if not profile or not profile.cache_sentinels:
        return False
    root = work_root
    if root is None:
        try:
            root = get_settings().work_root
        except Exception:
            return False
    shared_cache = root / "_shared_cache"
    return any((shared_cache / rel).exists() for rel in profile.cache_sentinels)


def evaluate_source_policy(
    source_type: SourceType,
    scenario: ScenarioContext,
    task: Any = None,
    work_root: Optional[Path] = None,
) -> SourceDecision:
    """Evaluate whether *source_type* should run for *scenario* and compute its priority score."""
    profile = SOURCE_PROFILES.get(
        source_type,
        SourceProfile(source_type, "general", frozenset(), 0.0, (), 0.65, False),
    )
    cached = is_source_cached(source_type, work_root=work_root)

    accepted = int(getattr(task, "accepted_count", 0) or 0) if task else 0
    rejected = int(getattr(task, "rejected_count", 0) or 0) if task else 0
    errors = int(getattr(task, "error_count", 0) or 0) if task else 0
    err_msg = str(getattr(task, "error_message", "") or "").lower() if task else ""

    # 1. Live Circuit Breaker
    if errors >= 5 and accepted == 0:
        return SourceDecision(
            source_type=source_type,
            allowed=False,
            score=-100.0,
            reason=f"Circuit breaker: {errors} errors with 0 accepted",
            circuit_broken=True,
            cached=cached,
        )
    if accepted == 0 and rejected >= 25:
        return SourceDecision(
            source_type=source_type,
            allowed=False,
            score=-90.0,
            reason=f"Circuit breaker: 0% yield after {rejected} rejections",
            circuit_broken=True,
            cached=cached,
        )
    if errors >= 2 and any(marker in err_msg for marker in _PERMANENT_ERROR_MARKERS):
        return SourceDecision(
            source_type=source_type,
            allowed=False,
            score=-95.0,
            reason="Circuit breaker: permanent connector/auth error",
            circuit_broken=True,
            cached=cached,
        )

    # 2. Scenario / Domain Gate
    if profile.domain_kind == "driving" and scenario.tokens and not scenario.is_driving_query:
        return SourceDecision(
            source_type=source_type,
            allowed=False,
            score=-60.0,
            reason=f"Domain mismatch: driving dataset skipped for '{scenario.query}'",
            cached=cached,
        )
    if profile.domain_kind == "indoor" and scenario.tokens and not scenario.is_indoor_query:
        return SourceDecision(
            source_type=source_type,
            allowed=False,
            score=-60.0,
            reason=f"Domain mismatch: indoor RGB-D dataset skipped for '{scenario.query}'",
            cached=cached,
        )
    if scenario.is_ocr_query and not profile.ocr_capable:
        return SourceDecision(
            source_type=source_type,
            allowed=False,
            score=-50.0,
            reason=f"Task mismatch: {source_type.value} skipped for OCR task",
            cached=cached,
        )

    # 3. Cost & Shortfall Gate (never pull >=5GB uncached archives when shortfall <= 50)
    if profile.estimated_archive_gb >= 5.0 and not cached and scenario.small_shortfall:
        return SourceDecision(
            source_type=source_type,
            allowed=False,
            score=-40.0,
            reason=(
                f"Cost gate: uncached {profile.estimated_archive_gb:.1f}GB archive skipped "
                f"for remaining={scenario.remaining} images"
            ),
            cost_gated=True,
            cached=cached,
        )

    # 4. Dynamic Priority Score
    score = profile.base_reliability * 40.0
    domain_matched = bool(profile.domain_keywords and (scenario.tokens & profile.domain_keywords))
    if domain_matched:
        score += 22.0
    if cached:
        score += 15.0
    elif profile.estimated_archive_gb > 0.0:
        score -= min(25.0, profile.estimated_archive_gb * 1.2)

    attempted = accepted + rejected
    if attempted >= 5:
        yield_rate = accepted / attempted
        score += (yield_rate - 0.35) * 40.0

    score -= min(20.0, errors * 4.0)

    reason_parts = [f"score={score:.1f}"]
    if domain_matched:
        reason_parts.append("domain_match")
    if cached:
        reason_parts.append("cached")
    if attempted >= 5:
        reason_parts.append(f"yield={accepted}/{attempted}")

    return SourceDecision(
        source_type=source_type,
        allowed=True,
        score=round(score, 2),
        reason=", ".join(reason_parts),
        domain_matched=domain_matched,
        cached=cached,
    )


def rank_sources_for_scenario(
    candidate_sources: Iterable[SourceType],
    query: str = "",
    task_type: str = "OBJECT_DETECTION",
    target_count: Optional[int] = None,
    accepted_count: Optional[int] = None,
    tasks_by_source: Optional[dict[str, Any]] = None,
    work_root: Optional[Path] = None,
) -> list[SourceDecision]:
    """Evaluate and rank candidate sources from highest to lowest agentic score.

    Allowed sources always sort ahead of disallowed sources; if all sources would
    be disallowed by strict domain/cost gates (excluding circuit-broken ones),
    streaming general sources remain available as a safe fallback.
    """
    scenario = classify_scenario(
        query=query,
        task_type=task_type,
        target_count=target_count,
        accepted_count=accepted_count,
    )
    task_map = tasks_by_source or {}

    decisions: list[SourceDecision] = []
    for src in candidate_sources:
        task = task_map.get(src.value)
        decisions.append(evaluate_source_policy(src, scenario, task=task, work_root=work_root))

    decisions.sort(key=lambda d: (d.allowed, d.score), reverse=True)
    return decisions
