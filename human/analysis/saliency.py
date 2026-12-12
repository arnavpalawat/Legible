"""Per-section saliency scoring from Foveacast heatmaps.

For each section crop, runs all 3 Foveacast windows and computes:
- CTA gaze detection: does the eye land on the call-to-action?
- Appeal score: composite of CTA visibility, focus, and peak saliency.
- Per-window summary statistics.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from human.capture.models import BoundingBox, InteractiveElement, SectionCrop
from human.inference.foveacast_runner import (
    FOVEACAST_H,
    FOVEACAST_W,
    FoveacastRunner,
    TimeWindow,
)

logger = logging.getLogger(__name__)

# CTA saliency must exceed section mean by this factor to count as "seen".
CTA_GAZE_THRESHOLD = 1.5


@dataclass
class WindowResult:
    """Saliency statistics for one time window on one section."""

    window: TimeWindow
    mean: float
    peak: float
    cta_mean: float  # mean saliency inside the CTA bbox (0 if no CTA)
    gaze_hits_cta: bool  # cta_mean > section_mean * CTA_GAZE_THRESHOLD


@dataclass
class SectionSaliency:
    """Full saliency analysis for one section crop."""

    section_idx: int
    windows: dict[TimeWindow, WindowResult] = field(default_factory=dict)
    appeal_score: float = 0.0  # 0-1 composite


def _cta_mask(
    cta_bbox: BoundingBox,
    section_crop: SectionCrop,
) -> NDArray[np.bool_]:
    """Create a boolean mask (H, W) marking the CTA region in heatmap space."""
    mask = np.zeros((FOVEACAST_H, FOVEACAST_W), dtype=np.bool_)

    # Map CTA page coords → crop coords via scale factors.
    orig = section_crop.original_bbox
    sx, sy = section_crop.scale_x, section_crop.scale_y

    x1 = int((cta_bbox.x - orig.x) * sx)
    y1 = int((cta_bbox.y - orig.y) * sy)
    x2 = int(x1 + cta_bbox.width * sx)
    y2 = int(y1 + cta_bbox.height * sy)

    # Clamp to heatmap bounds.
    x1 = max(0, min(x1, FOVEACAST_W))
    x2 = max(0, min(x2, FOVEACAST_W))
    y1 = max(0, min(y1, FOVEACAST_H))
    y2 = max(0, min(y2, FOVEACAST_H))

    if x2 > x1 and y2 > y1:
        mask[y1:y2, x1:x2] = True
    return mask


def _find_primary_cta(
    section_idx: int,
    elements: list[InteractiveElement],
) -> InteractiveElement | None:
    """Return the highest-importance interactive element in this section."""
    candidates = [
        e for e in elements
        if e.section_idx == section_idx and e.conversion_score > 0
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda e: (e.importance_prob, e.conversion_score))


def _compute_appeal(windows: dict[TimeWindow, WindowResult]) -> float:
    """Composite appeal score from window results.

    Formula: 0.5 * cta_visibility + 0.3 * saliency_focus + 0.2 * peak_saliency

    cta_visibility: fraction of windows where gaze hits the CTA (0 or 1 if no CTA → 0.5 neutral).
    saliency_focus: inverse of coefficient of variation across windows (stable = focused).
    peak_saliency: max peak across windows.
    """
    if not windows:
        return 0.0

    # CTA visibility: how many windows hit the CTA?
    has_cta = any(w.cta_mean > 0 for w in windows.values())
    if has_cta:
        cta_vis = sum(1 for w in windows.values() if w.gaze_hits_cta) / len(windows)
    else:
        cta_vis = 0.5  # neutral when no CTA present

    # Saliency focus: low variance of means across windows = focused attention.
    means = [w.mean for w in windows.values()]
    mean_of_means = np.mean(means)
    if mean_of_means > 1e-6:
        cv = float(np.std(means) / mean_of_means)
        focus = max(0.0, 1.0 - cv)  # cv=0 → perfect focus
    else:
        focus = 0.0

    # Peak saliency (already in [0, 1]).
    peak = max(w.peak for w in windows.values())

    score = 0.5 * cta_vis + 0.3 * focus + 0.2 * peak
    return round(float(np.clip(score, 0.0, 1.0)), 4)


def analyze_section(
    crop: SectionCrop,
    runner: FoveacastRunner,
    elements: list[InteractiveElement],
) -> SectionSaliency:
    """Run Foveacast on one section crop and return saliency results."""
    img = Image.open(crop.crop_path)
    heatmaps = runner.predict_all(img)

    cta = _find_primary_cta(crop.section_idx, elements)
    cta_m = _cta_mask(cta.bbox, crop) if cta else None

    windows: dict[TimeWindow, WindowResult] = {}
    for w, hmap in heatmaps.items():
        section_mean = float(hmap.mean())
        peak = float(hmap.max())

        if cta_m is not None and cta_m.any():
            cta_mean = float(hmap[cta_m].mean())
            hits = cta_mean > section_mean * CTA_GAZE_THRESHOLD
        else:
            cta_mean = 0.0
            hits = False

        windows[w] = WindowResult(
            window=w,
            mean=round(section_mean, 6),
            peak=round(peak, 6),
            cta_mean=round(cta_mean, 6),
            gaze_hits_cta=hits,
        )

    result = SectionSaliency(
        section_idx=crop.section_idx,
        windows=windows,
    )
    result.appeal_score = _compute_appeal(windows)

    logger.info(
        "Section %d: appeal=%.3f, CTA gaze=%s",
        crop.section_idx,
        result.appeal_score,
        {w: r.gaze_hits_cta for w, r in windows.items()},
    )
    return result


def analyze_all_sections(
    crops: list[SectionCrop],
    runner: FoveacastRunner,
    elements: list[InteractiveElement],
) -> list[SectionSaliency]:
    """Run saliency analysis on every section crop."""
    results = [analyze_section(crop, runner, elements) for crop in crops]
    logger.info("Saliency analysis complete for %d sections.", len(results))
    return results
