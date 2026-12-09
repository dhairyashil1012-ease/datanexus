"""Adaptive frame selection for video-to-image curation before SAM 3.1 inference."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Tuple

import cv2
import numpy as np


@dataclass(frozen=True)
class AdaptiveFrameConfig:
    """Configuration for lightweight downscaled-grayscale adaptive frame selection."""

    enabled: bool = False
    compare_width: int = 160
    compare_height: int = 90
    pixel_diff_threshold: int = 20
    scene_change_threshold: float = 0.015
    max_interval_s: Optional[float] = None

    @classmethod
    def from_nas_config(cls, nas_cfg: Optional[dict[str, Any]]) -> "AdaptiveFrameConfig":
        cfg = nas_cfg if isinstance(nas_cfg, dict) else {}
        enabled = bool(cfg.get("adaptive_selection", False))
        raw_size = cfg.get("compare_size")
        cw = int(cfg.get("compare_width", 160) or 160)
        ch = int(cfg.get("compare_height", 90) or 90)
        if isinstance(raw_size, (list, tuple)) and len(raw_size) == 2:
            cw = int(raw_size[0] or cw)
            ch = int(raw_size[1] or ch)
        elif isinstance(raw_size, str) and "x" in raw_size.lower():
            parts = raw_size.lower().split("x", 1)
            try:
                cw, ch = int(parts[0].strip()), int(parts[1].strip())
            except ValueError:
                pass
        cw = max(16, cw)
        ch = max(16, ch)

        pix_thresh = max(1, min(255, int(cfg.get("pixel_diff_threshold", 20) or 20)))
        scene_thresh = max(0.0, min(1.0, float(cfg.get("scene_change_threshold", 0.015) if cfg.get("scene_change_threshold") is not None else 0.015)))
        raw_max_int = cfg.get("max_interval_s")
        max_int = float(raw_max_int) if (raw_max_int is not None and str(raw_max_int).strip() != "" and float(raw_max_int) > 0) else None
        return cls(
            enabled=enabled,
            compare_width=cw,
            compare_height=ch,
            pixel_diff_threshold=pix_thresh,
            scene_change_threshold=scene_thresh,
            max_interval_s=max_int,
        )


@dataclass
class AdaptiveVideoStats:
    """Per-video extraction and adaptive selection telemetry."""

    video_path: str
    decoded_frames: int = 0
    candidate_frames: int = 0
    selected_frames: int = 0
    skipped_frames: int = 0
    sam3_submissions: int = 0
    selected_reasons: dict[str, int] = field(default_factory=dict)

    def record_select(self, reason: str) -> None:
        self.selected_frames += 1
        self.selected_reasons[reason] = self.selected_reasons.get(reason, 0) + 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "video_path": self.video_path,
            "decoded_frames": self.decoded_frames,
            "candidate_frames": self.candidate_frames,
            "selected_frames": self.selected_frames,
            "skipped_frames": self.skipped_frames,
            "sam3_submissions": self.sam3_submissions,
            "selected_reasons": dict(self.selected_reasons),
        }


class AdaptiveFrameSelector:
    """Stateful per-video selector comparing downscaled grayscale frames to the last selected reference."""

    def __init__(self, config: AdaptiveFrameConfig, video_path: str = ""):
        self.config = config
        self.stats = AdaptiveVideoStats(video_path=video_path)
        self._ref_gray: Optional[np.ndarray] = None
        self._last_selected_ts: Optional[float] = None

    def _to_compare_gray(self, frame_bgr: np.ndarray) -> np.ndarray:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        return cv2.resize(
            gray,
            (self.config.compare_width, self.config.compare_height),
            interpolation=cv2.INTER_AREA,
        )

    def evaluate_candidate(self, frame_bgr: np.ndarray, timestamp_s: float) -> Tuple[bool, float, str]:
        """Decide whether to select a candidate frame.

        Returns (selected, changed_fraction, reason).
        When skipped, the reference frame is kept unchanged so gradual changes accumulate.
        """
        self.stats.candidate_frames += 1

        if not self.config.enabled:
            self.stats.record_select("disabled")
            self._last_selected_ts = timestamp_s
            return True, 1.0, "disabled"

        curr_gray = self._to_compare_gray(frame_bgr)

        # 1. Always select the first valid candidate frame.
        if self._ref_gray is None:
            self._ref_gray = curr_gray
            self._last_selected_ts = timestamp_s
            self.stats.record_select("first_frame")
            return True, 1.0, "first_frame"

        diff = cv2.absdiff(curr_gray, self._ref_gray)
        changed_fraction = float(np.mean(diff > self.config.pixel_diff_threshold))

        if changed_fraction >= self.config.scene_change_threshold:
            self._ref_gray = curr_gray
            self._last_selected_ts = timestamp_s
            self.stats.record_select("scene_change")
            return True, changed_fraction, "scene_change"

        if (
            self.config.max_interval_s is not None
            and self._last_selected_ts is not None
            and (timestamp_s - self._last_selected_ts) >= self.config.max_interval_s
        ):
            self._ref_gray = curr_gray
            self._last_selected_ts = timestamp_s
            self.stats.record_select("max_interval")
            return True, changed_fraction, "max_interval"

        self.stats.skipped_frames += 1
        return False, changed_fraction, "skipped"
