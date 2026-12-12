"""Data quality tracking and confidence-weighted scoring.

Implements quality-aware score reweighting so the pipeline honestly reports
what it knows.  When a layer uses synthetic data, its contribution to the
overall score is downweighted (or zeroed) according to QUALITY_WEIGHTS.
"""

from __future__ import annotations

from human.config import DataQuality, DataQualityInfo, QUALITY_WEIGHTS

# Base layer weights (must sum to 1.0).
_BASE_GAZE = 0.35
_BASE_BRAIN = 0.40
_BASE_SCROLL = 0.25


def compute_weighted_overall(
    gaze_score: float,
    brain_score: float,
    scroll_score: float,
    quality_info: DataQualityInfo,
) -> float:
    """Reweight layer scores by data quality.

    Effective weight = base_weight * QUALITY_WEIGHTS[quality].
    Normalize so effective weights sum to 1.0.
    If all effective weights are zero, return 50.0 (neutral).
    """
    eff_gaze = _BASE_GAZE * QUALITY_WEIGHTS[quality_info.gaze]
    eff_brain = _BASE_BRAIN * QUALITY_WEIGHTS[quality_info.brain]
    eff_scroll = _BASE_SCROLL * QUALITY_WEIGHTS[quality_info.scroll]

    total = eff_gaze + eff_brain + eff_scroll
    if total < 1e-9:
        return 50.0

    return (
        (eff_gaze / total) * gaze_score
        + (eff_brain / total) * brain_score
        + (eff_scroll / total) * scroll_score
    )


def build_quality_meta(quality_info: DataQualityInfo) -> dict:
    """Build the data_quality and confidence sub-dicts for JSON output.

    Returns
    -------
    dict with keys "data_quality" and "confidence".
    """
    eff_gaze = _BASE_GAZE * QUALITY_WEIGHTS[quality_info.gaze]
    eff_brain = _BASE_BRAIN * QUALITY_WEIGHTS[quality_info.brain]
    eff_scroll = _BASE_SCROLL * QUALITY_WEIGHTS[quality_info.scroll]
    total = eff_gaze + eff_brain + eff_scroll

    if total < 1e-9:
        norm_gaze = norm_brain = norm_scroll = 0.0
    else:
        norm_gaze = eff_gaze / total
        norm_brain = eff_brain / total
        norm_scroll = eff_scroll / total

    return {
        "data_quality": {
            "gaze": quality_info.gaze.value,
            "brain": quality_info.brain.value,
            "scroll": quality_info.scroll.value,
        },
        "confidence": {
            "overall_score": round(total, 4),
            "gaze_score": round(QUALITY_WEIGHTS[quality_info.gaze], 4),
            "brain_score": round(QUALITY_WEIGHTS[quality_info.brain], 4),
            "scroll_score": round(QUALITY_WEIGHTS[quality_info.scroll], 4),
            "gaze_weight": round(norm_gaze, 4),
            "brain_weight": round(norm_brain, 4),
            "scroll_weight": round(norm_scroll, 4),
        },
    }
