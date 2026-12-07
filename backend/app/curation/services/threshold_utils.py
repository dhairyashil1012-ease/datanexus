"""Shared threshold normalization and resolution helpers.

Keeps relevance-filtering, ingestion, and auto-annotation consistent across
project AI settings (ai_config.sam3) and run-level overrides
(config.general.relevance_threshold / config.relevance_threshold).
"""

from __future__ import annotations

import math
from typing import Any


def normalize_threshold(raw: Any, *, default: float | None = None) -> float | None:
    """Normalize a confidence/relevance threshold into [0.0, 1.0].

    Accepts fractional inputs in [0.0, 1.0] as well as percentage-style inputs
    in (1.0, 100.0] (e.g. 80 -> 0.80). Returns *default* if *raw* is missing or invalid.
    """
    if raw is None or isinstance(raw, bool):
        return default
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return default
    if math.isnan(val) or math.isinf(val):
        return default
    if 1.0 < val <= 100.0:
        val = val / 100.0
    if val < 0.0 or val > 1.0:
        return default
    return round(val, 4)


def resolve_job_relevance_threshold(
    job_config: dict[str, Any] | None,
    project_ai_config: dict[str, Any] | None = None,
    *,
    default: float = 0.40,
) -> float:
    """Resolve the active relevance threshold for ingestion and relevance filtering."""
    cfg = job_config if isinstance(job_config, dict) else {}
    general_cfg = cfg.get("general") if isinstance(cfg.get("general"), dict) else {}
    job_sam3 = (cfg.get("ai_config") or {}).get("sam3") if isinstance(cfg.get("ai_config"), dict) else {}
    proj_sam3 = (project_ai_config or {}).get("sam3") if isinstance(project_ai_config, dict) else {}

    candidates = (
        general_cfg.get("relevance_threshold"),
        cfg.get("relevance_threshold"),
        cfg.get("yolo_world_conf_threshold"),
        job_sam3.get("confidence_threshold") if isinstance(job_sam3, dict) else None,
        proj_sam3.get("confidence_threshold") if isinstance(proj_sam3, dict) else None,
    )
    for raw in candidates:
        val = normalize_threshold(raw)
        if val is not None:
            return val
    return default


def resolve_auto_annotate_thresholds(
    job_config: dict[str, Any] | None,
    project_ai_config: dict[str, Any] | None = None,
    *,
    default_conf: float = 0.30,
    default_mask: float = 0.50,
    default_fineness: float = 0.001,
) -> tuple[float, float, float]:
    """Resolve (confidence_threshold, mask_threshold, mask_fineness) for auto-annotation.

    Honors explicit run-level overrides (general.relevance_threshold / relevance_threshold)
    when project AI config has not diverged, and honors updated project ai_config.sam3
    settings when the user modifies Project AI Config after launching a run.
    """
    cfg = job_config if isinstance(job_config, dict) else {}
    general_cfg = cfg.get("general") if isinstance(cfg.get("general"), dict) else {}
    job_ai = cfg.get("ai_config") if isinstance(cfg.get("ai_config"), dict) else {}
    job_sam3 = job_ai.get("sam3") if isinstance(job_ai.get("sam3"), dict) else {}
    proj_sam3 = (project_ai_config or {}).get("sam3") if isinstance(project_ai_config, dict) else {}
    if not isinstance(proj_sam3, dict):
        proj_sam3 = {}

    proj_conf = normalize_threshold(proj_sam3.get("confidence_threshold"))
    job_sam3_conf = normalize_threshold(job_sam3.get("confidence_threshold"))
    general_rel = normalize_threshold(general_cfg.get("relevance_threshold"))
    job_rel = normalize_threshold(cfg.get("relevance_threshold") or cfg.get("yolo_world_conf_threshold"))

    conf_threshold = default_conf
    if general_rel is not None:
        if proj_conf is None or job_sam3_conf is None or abs(proj_conf - job_sam3_conf) < 1e-6:
            conf_threshold = general_rel
        else:
            conf_threshold = proj_conf
    elif proj_conf is not None:
        if (
            job_rel is not None
            and (job_sam3_conf is None or abs(job_rel - job_sam3_conf) > 1e-6)
            and abs(proj_conf - (job_sam3_conf if job_sam3_conf is not None else proj_conf)) < 1e-6
        ):
            conf_threshold = job_rel
        else:
            conf_threshold = proj_conf
    elif job_rel is not None:
        conf_threshold = job_rel
    elif job_sam3_conf is not None:
        conf_threshold = job_sam3_conf

    mask_threshold = normalize_threshold(proj_sam3.get("mask_threshold"))
    if mask_threshold is None:
        mask_threshold = normalize_threshold(job_sam3.get("mask_threshold"))
    if mask_threshold is None:
        mask_threshold = default_mask

    raw_fineness = (
        cfg.get("mask_fineness")
        if cfg.get("mask_fineness") is not None
        else (
            proj_sam3.get("mask_fineness")
            if proj_sam3.get("mask_fineness") is not None
            else job_sam3.get("mask_fineness")
        )
    )
    mask_fineness = default_fineness
    if raw_fineness is not None and not isinstance(raw_fineness, bool):
        try:
            f_val = float(raw_fineness)
            if not math.isnan(f_val) and not math.isinf(f_val):
                mask_fineness = max(0.0001, min(0.05, f_val))
        except (TypeError, ValueError):
            pass

    return conf_threshold, mask_threshold, mask_fineness
