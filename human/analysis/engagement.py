"""Reduce cortical predictions to per-timestep engagement signals."""

from __future__ import annotations

import logging

import numpy as np

from .roi import roi_timecourse

logger = logging.getLogger(__name__)


def compute_engagement(
    preds: np.ndarray,
    method: str = "norm",
) -> np.ndarray:
    """Compute a scalar engagement signal from cortical predictions.

    Args:
        preds: TRIBE output of shape (n_timesteps, 20484).
        method: Aggregation method:
            - "norm": L2 norm of the full prediction vector (overall cortical drive).
            - "visual": Mean activation in visual cortex ROI.
            - "mean": Simple mean across all vertices.

    Returns:
        Array of shape (n_timesteps,) — engagement per timestep.
    """
    if method == "norm":
        engagement = np.linalg.norm(preds, axis=1)
    elif method == "visual":
        engagement = roi_timecourse(preds, "visual")
    elif method == "mean":
        engagement = preds.mean(axis=1)
    else:
        raise ValueError(f"Unknown method: {method}. Use 'norm', 'visual', or 'mean'.")

    logger.info(
        "Engagement (%s): min=%.3f, max=%.3f, mean=%.3f",
        method,
        engagement.min(),
        engagement.max(),
        engagement.mean(),
    )
    return engagement


def compute_roi_breakdown(preds: np.ndarray) -> dict[str, np.ndarray]:
    """Compute engagement timecourses for each ROI.

    Returns:
        Dict mapping ROI name → engagement array of shape (n_timesteps,).
    """
    roi_names = ["visual", "language", "attention"]
    breakdown = {}
    for name in roi_names:
        breakdown[name] = roi_timecourse(preds, name)
    breakdown["overall"] = compute_engagement(preds, method="norm")
    return breakdown
