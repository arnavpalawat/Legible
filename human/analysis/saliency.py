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
from scipy import ndimage as _ndimage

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

    # --- Extended metrics ---
    entropy: float = 0.0        # attention scatter (0=focused, high=scattered)
    focus_ratio: float = 0.0    # fraction of area holding 80% of attention
    hotspot_count: int = 0      # distinct attention peaks
    top_half_ratio: float = 0.0 # attention in top half vs bottom half
    left_right_balance: float = 0.5  # 0=all left, 1=all right, 0.5=balanced
    edge_attention: float = 0.0 # attention at edges (content may be cut off)
    center_attention: float = 0.0  # attention in center 50% of area


@dataclass
class SectionSaliency:
    """Full saliency analysis for one section crop."""

    section_idx: int
    windows: dict[TimeWindow, WindowResult] = field(default_factory=dict)
    appeal_score: float = 0.0  # 0-1 composite

    # --- Cross-window metrics ---
    attention_retention: float = 0.0  # 7s_mean / 1s_mean (>1 = engaging)
    engagement_trend: str = ""  # "growing", "stable", "declining"
    visual_complexity: float = 0.0  # avg entropy across windows
    clarity_score: float = 0.0  # 0-1, how clear the visual hierarchy is

    # --- Cached raw heatmaps (avoid redundant ONNX re-inference) ---
    heatmaps: dict[str, object] | None = None  # {window: ndarray (H, W) float32}

    # --- Validation (populated when ground truth is available) ---
    validation: "MetricSet | None" = None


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


def _compute_extended_metrics(hmap: NDArray[np.float32]) -> dict:
    """Compute spatial attention metrics from a heatmap.

    All region sums are computed in a single pass via pre-sliced views.
    """
    h, w = hmap.shape
    total = float(hmap.sum()) + 1e-10
    n_pixels = h * w

    # Pre-compute region boundaries once.
    h2, w2 = h // 2, w // 2
    h4, w4 = h // 4, w // 4
    border = max(1, int(min(h, w) * 0.1))

    # --- Spatial sums in one pass (views, no copies) ---
    top_sum = float(hmap[:h2, :].sum())
    right_sum = float(hmap[:, w2:].sum())
    center_attention = float(hmap[h4:h - h4, w4:w - w4].mean())

    # Edge: sum the 4 borders, subtract double-counted corners.
    edge_sum = (float(hmap[:border, :].sum()) + float(hmap[-border:, :].sum())
                + float(hmap[:, :border].sum()) + float(hmap[:, -border:].sum())
                - float(hmap[:border, :border].sum()) - float(hmap[:border, -border:].sum())
                - float(hmap[-border:, :border].sum()) - float(hmap[-border:, -border:].sum()))
    edge_count = 2 * border * (h + w) - 4 * border * border
    edge_attention = edge_sum / max(edge_count, 1)

    # --- Entropy (probability-space, only over nonzero pixels) ---
    flat = hmap.ravel()
    prob = flat / total
    nz = prob[prob > 1e-10]
    entropy = float(-np.dot(nz, np.log2(nz))) if len(nz) > 0 else 0.0
    max_entropy = np.log2(n_pixels)
    entropy_norm = entropy / max_entropy if max_entropy > 0 else 0.0

    # --- Focus ratio: fraction of pixels holding 80% of attention ---
    # Use np.partition for O(n) instead of full O(n log n) sort.
    threshold_80 = total * 0.8
    sorted_desc = np.sort(flat)[::-1]
    cumsum = np.cumsum(sorted_desc)
    threshold_idx = np.searchsorted(cumsum, threshold_80)
    focus_ratio = (threshold_idx + 1) / n_pixels

    # --- Hotspot count ---
    peak_val = float(hmap.max())
    if peak_val > 0.01:
        _, hotspot_count = _ndimage.label(hmap > (peak_val * 0.5))
    else:
        hotspot_count = 0

    return {
        "entropy": round(entropy_norm, 4),
        "focus_ratio": round(focus_ratio, 4),
        "hotspot_count": int(hotspot_count),
        "top_half_ratio": round(top_sum / total, 4),
        "left_right_balance": round(right_sum / total, 4),
        "edge_attention": round(edge_attention, 6),
        "center_attention": round(center_attention, 6),
    }


def analyze_section(
    crop: SectionCrop,
    runner: FoveacastRunner,
    elements: list[InteractiveElement],
    ground_truth_dir: Path | None = None,
    *,
    calibrate: bool = False,
) -> SectionSaliency:
    """Run Foveacast on one section crop and return saliency results.

    Parameters
    ----------
    crop:
        The section crop to analyze.
    runner:
        FoveacastRunner instance.
    elements:
        Interactive elements for CTA detection.
    ground_truth_dir:
        Optional directory of ground-truth CSVs. When provided and a
        matching file exists, validation metrics are computed and
        attached to the result.
    """
    img = Image.open(crop.crop_path)
    heatmaps = runner.predict_all(img, calibrate=calibrate)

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

        ext = _compute_extended_metrics(hmap)

        windows[w] = WindowResult(
            window=w,
            mean=round(section_mean, 6),
            peak=round(peak, 6),
            cta_mean=round(cta_mean, 6),
            gaze_hits_cta=hits,
            entropy=ext["entropy"],
            focus_ratio=ext["focus_ratio"],
            hotspot_count=ext["hotspot_count"],
            top_half_ratio=ext["top_half_ratio"],
            left_right_balance=ext["left_right_balance"],
            edge_attention=ext["edge_attention"],
            center_attention=ext["center_attention"],
        )

    result = SectionSaliency(
        section_idx=crop.section_idx,
        windows=windows,
        heatmaps=heatmaps,
    )
    result.appeal_score = _compute_appeal(windows)

    # Cross-window metrics
    w1 = windows.get("1s")
    w7 = windows.get("7s")
    if w1 and w7 and w1.mean > 0.001:
        result.attention_retention = round(w7.mean / w1.mean, 3)
        if result.attention_retention > 1.3:
            result.engagement_trend = "growing"
        elif result.attention_retention < 0.5:
            result.engagement_trend = "declining"
        else:
            result.engagement_trend = "stable"
    else:
        result.attention_retention = 0.0
        result.engagement_trend = "flat"

    # Visual complexity = avg entropy across windows
    entropies = [wr.entropy for wr in windows.values()]
    result.visual_complexity = round(sum(entropies) / len(entropies), 4) if entropies else 0.0

    # Clarity = inverse of focus_ratio (smaller focus area = clearer hierarchy)
    focus_ratios = [wr.focus_ratio for wr in windows.values()]
    avg_focus = sum(focus_ratios) / len(focus_ratios) if focus_ratios else 1.0
    result.clarity_score = round(max(0.0, 1.0 - avg_focus), 4)

    # --- Validation against ground truth (optional) ---
    if ground_truth_dir is not None:
        gt_path = ground_truth_dir / f"{crop.crop_path.stem}.csv"
        if gt_path.exists():
            try:
                from human.validation.ground_truth import build_bubbleview_density
                from human.validation.metrics import compute_all_metrics
                from human.validation.comparator import _density_to_fixation_points

                gt = build_bubbleview_density(gt_path, img.size, min_clicks=1)
                if gt is not None:
                    # Use the 3s window heatmap as the representative prediction.
                    pred = heatmaps.get("3s")
                    if pred is not None:
                        fix_pts = _density_to_fixation_points(gt.density)
                        result.validation = compute_all_metrics(
                            saliency_map=pred,
                            fixation_points=fix_pts,
                            gt_density_map=gt.density,
                        )
            except Exception:
                logger.warning(
                    "Failed to compute validation metrics for section %d.",
                    crop.section_idx,
                    exc_info=True,
                )

    logger.info(
        "Section %d: appeal=%.3f, clarity=%.3f, trend=%s, CTA gaze=%s",
        crop.section_idx,
        result.appeal_score,
        result.clarity_score,
        result.engagement_trend,
        {w: r.gaze_hits_cta for w, r in windows.items()},
    )
    return result


def analyze_all_sections(
    crops: list[SectionCrop],
    runner: FoveacastRunner,
    elements: list[InteractiveElement],
    ground_truth_dir: Path | None = None,
    *,
    calibrate: bool = False,
    max_workers: int = 4,
) -> list[SectionSaliency]:
    """Run saliency analysis on every section crop.

    Uses thread-based parallelism (ONNX Runtime releases the GIL during
    inference, so threads provide real concurrency for the CPU-bound path).
    """
    from concurrent.futures import ThreadPoolExecutor

    def _analyze(crop: SectionCrop) -> SectionSaliency:
        return analyze_section(crop, runner, elements, ground_truth_dir=ground_truth_dir, calibrate=calibrate)

    if len(crops) <= 1:
        results = [_analyze(c) for c in crops]
    else:
        with ThreadPoolExecutor(max_workers=min(max_workers, len(crops))) as pool:
            results = list(pool.map(_analyze, crops))

    logger.info("Saliency analysis complete for %d sections.", len(results))
    return results
