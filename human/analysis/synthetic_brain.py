"""Synthetic brain composite generators.

Replaces scattered ``rng.standard_normal`` fallbacks with structured
alternatives that produce physiologically plausible composite timeseries.

Two generators:
- ``generate_saliency_conditioned_composites``: uses Foveacast section
  saliency to bias attention/engagement composites (SYNTHETIC_CALIBRATED).
- ``generate_random_fallback``: temporally smoothed random composites
  (SYNTHETIC_RANDOM) when even saliency data is unavailable.

Both bypass the vertex-level representation entirely and return
``CompositeTimeseries`` directly.
"""

from __future__ import annotations

import logging

import numpy as np
from scipy.ndimage import gaussian_filter1d

from human.analysis.saliency import SectionSaliency
from human.capture.models import Section
from human.config import CompositeTimeseries

logger = logging.getLogger(__name__)

_SMOOTHING_SIGMA = 3.0  # temporal smoothing in TRs


def generate_saliency_conditioned_composites(
    saliency_results: list[SectionSaliency],
    sections: list[Section],
    T: int,
    tr: float = 1.0,
    seed: int | None = None,
) -> CompositeTimeseries:
    """Generate brain composites biased by Foveacast saliency.

    For each section's timepoints, the attention and engagement composites
    are biased toward the section's mean saliency.  Reward and decision
    composites have no saliency prior (bias = 0).

    Parameters
    ----------
    saliency_results:
        Per-section saliency from Foveacast (Phase 2 output).
    sections:
        Page sections with bounding boxes.
    T:
        Number of timepoints to generate.
    tr:
        Repetition time in seconds.
    seed:
        RNG seed for reproducibility.

    Returns
    -------
    CompositeTimeseries with z-scored composites.
    """
    rng = np.random.default_rng(seed)
    sal_by_idx = {s.section_idx: s for s in saliency_results}

    # Build per-timepoint bias from section saliency.
    attention_bias = np.zeros(T, dtype=np.float32)
    engagement_bias = np.zeros(T, dtype=np.float32)

    if sections and T > 0:
        # Distribute timepoints evenly across sections.
        n_sections = len(sections)
        pts_per_sec = max(1, T // max(1, n_sections))

        for i, sec in enumerate(sections):
            start = i * pts_per_sec
            end = min((i + 1) * pts_per_sec, T) if i < n_sections - 1 else T
            if start >= T:
                break

            sal = sal_by_idx.get(sec.index)
            if sal is not None:
                # Use the 3s window mean saliency as the section's attention proxy.
                w3s = sal.windows.get("3s")
                mean_sal = w3s.mean if w3s else 0.5
            else:
                mean_sal = 0.5

            attention_bias[start:end] = (mean_sal - 0.5) * 2.0
            engagement_bias[start:end] = (mean_sal - 0.3) * 1.5

    # Generate temporally correlated noise per composite.
    def _smooth_noise() -> np.ndarray:
        raw = rng.standard_normal(T).astype(np.float32)
        return gaussian_filter1d(raw, sigma=_SMOOTHING_SIGMA)

    att = _smooth_noise() + attention_bias
    eng = _smooth_noise() + engagement_bias
    rew = _smooth_noise()  # no saliency prior for reward
    dec = _smooth_noise()  # no saliency prior for decision

    # Z-score each composite across time.
    def _zscore(arr: np.ndarray) -> np.ndarray:
        std = arr.std()
        if std < 1e-6:
            return np.zeros_like(arr)
        return ((arr - arr.mean()) / std).astype(np.float32)

    timestamps = np.arange(T, dtype=np.float32) * tr + 5.0  # +5s hemodynamic delay

    return CompositeTimeseries(
        attention=_zscore(att),
        engagement=_zscore(eng),
        reward=_zscore(rew),
        decision=_zscore(dec),
        timestamps=timestamps,
    )


def generate_random_fallback(
    T: int,
    tr: float = 1.0,
    seed: int | None = None,
) -> CompositeTimeseries:
    """Generate temporally smoothed random composites.

    Unlike the raw ``rng.standard_normal`` fallback, this applies
    Gaussian smoothing (sigma=3 TRs) so the noise has physiologically
    plausible autocorrelation.

    Parameters
    ----------
    T:
        Number of timepoints.
    seed:
        RNG seed for reproducibility.

    Returns
    -------
    CompositeTimeseries with z-scored composites.
    """
    rng = np.random.default_rng(seed)

    def _smooth_zscore() -> np.ndarray:
        raw = rng.standard_normal(T).astype(np.float32)
        smoothed = gaussian_filter1d(raw, sigma=_SMOOTHING_SIGMA)
        std = smoothed.std()
        if std < 1e-6:
            return np.zeros(T, dtype=np.float32)
        return ((smoothed - smoothed.mean()) / std).astype(np.float32)

    timestamps = np.arange(T, dtype=np.float32) * tr + 5.0

    return CompositeTimeseries(
        attention=_smooth_zscore(),
        engagement=_smooth_zscore(),
        reward=_smooth_zscore(),
        decision=_smooth_zscore(),
        timestamps=timestamps,
    )
