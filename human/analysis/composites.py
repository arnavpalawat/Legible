"""Extract, z-score, and smooth composite brain signals from TRIBE predictions.

Takes raw (T, 20484) vertex predictions and composite masks, produces 4
smoothed z-scored timeseries: attention, engagement, reward, decision.
"""

from __future__ import annotations

import logging

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter1d

from human.config import (
    SMOOTHING_SIGMA,
    TRIBE_TR,
    CompositeName,
    CompositeTimeseries,
    TribePrediction,
)

logger = logging.getLogger(__name__)


def extract_composites(
    preds: TribePrediction,
    masks: dict[CompositeName, NDArray[np.bool_]],
    smoothing_sigma: float = SMOOTHING_SIGMA,
) -> CompositeTimeseries:
    """Extract 4 composite timeseries from TRIBE vertex predictions.

    For each composite, averages across its mask vertices at each timepoint,
    z-scores across time, then applies Gaussian smoothing.
    """
    vertices = np.asarray(preds.vertices, dtype=np.float32)  # (T, 20484)
    timestamps = np.asarray(preds.timestamps, dtype=np.float32)  # (T,)
    T = vertices.shape[0]

    signals: dict[CompositeName, NDArray[np.float32]] = {}

    for name in ("attention", "engagement", "reward", "decision"):
        mask = masks[name]

        if not mask.any():
            logger.warning("Composite '%s' has no vertices — returning zeros.", name)
            signals[name] = np.zeros(T, dtype=np.float32)
            continue

        # Mean across masked vertices at each timepoint.
        raw = vertices[:, mask].mean(axis=1)  # (T,)

        # Z-score across time.
        mu = raw.mean()
        std = raw.std()
        if std > 1e-8:
            z = (raw - mu) / std
        else:
            z = np.zeros_like(raw)

        # Gaussian smooth (σ in seconds → σ in samples).
        sigma_samples = smoothing_sigma / preds.tr
        if sigma_samples > 0.5:
            z = gaussian_filter1d(z, sigma=sigma_samples).astype(np.float32)

        signals[name] = z
        logger.info(
            "Composite '%s': mean=%.3f, std=%.3f, smoothed σ=%.1f samples",
            name, mu, std, sigma_samples,
        )

    return CompositeTimeseries(
        attention=signals["attention"],
        engagement=signals["engagement"],
        reward=signals["reward"],
        decision=signals["decision"],
        timestamps=timestamps,
    )


def compute_section_means(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32],
) -> dict[int, dict[CompositeName, float]]:
    """Compute per-section mean z-score for each composite.

    Parameters
    ----------
    timeseries:
        Output from extract_composites().
    section_assignments:
        (T,) array where each entry is the section index visible at that
        timepoint. From section_mapper.map_timesteps_to_sections().

    Returns
    -------
    Dict mapping section_idx → {composite_name: mean_z_score}.
    """
    unique_sections = np.unique(section_assignments)
    result: dict[int, dict[CompositeName, float]] = {}

    for sec_idx in unique_sections:
        mask = section_assignments == sec_idx
        if not mask.any():
            continue

        result[int(sec_idx)] = {
            "attention": float(np.asarray(timeseries.attention)[mask].mean()),
            "engagement": float(np.asarray(timeseries.engagement)[mask].mean()),
            "reward": float(np.asarray(timeseries.reward)[mask].mean()),
            "decision": float(np.asarray(timeseries.decision)[mask].mean()),
        }

    return result
