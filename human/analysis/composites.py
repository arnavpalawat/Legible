"""Extract, z-score, and smooth composite brain signals from TRIBE predictions.

Takes raw (T, 20484) vertex predictions and composite masks, produces 4
smoothed z-scored timeseries: attention, engagement, reward, decision.
"""

from __future__ import annotations

import logging

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter1d
from scipy.signal import savgol_filter

from human.config import (
    SAVGOL_POLYORDER,
    SAVGOL_WINDOW,
    SMOOTHING_METHOD,
    SMOOTHING_SIGMA,
    SNR_MIN_F_RATIO,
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
    z-scores across time, then applies smoothing (Savitzky-Golay by default,
    Gaussian if SMOOTHING_METHOD == "gaussian").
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

        # Smooth the z-scored signal.
        if SMOOTHING_METHOD == "savgol":
            window = max(SAVGOL_WINDOW, 5)
            if T >= window:
                z = savgol_filter(z, window_length=window, polyorder=SAVGOL_POLYORDER).astype(np.float32)
            logger.info(
                "Composite '%s': mean=%.3f, std=%.3f, savgol window=%d polyorder=%d",
                name, mu, std, window, SAVGOL_POLYORDER,
            )
        else:
            # Gaussian smooth (σ in seconds → σ in samples).
            sigma_samples = smoothing_sigma / preds.tr
            if sigma_samples > 0.5:
                z = gaussian_filter1d(z, sigma=sigma_samples).astype(np.float32)
            logger.info(
                "Composite '%s': mean=%.3f, std=%.3f, smoothed σ=%.1f samples",
                name, mu, std, sigma_samples,
            )

        signals[name] = z

    return CompositeTimeseries(
        attention=signals["attention"],
        engagement=signals["engagement"],
        reward=signals["reward"],
        decision=signals["decision"],
        timestamps=timestamps,
    )


def log_composite_snr(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32],
    min_f_ratio: float = SNR_MIN_F_RATIO,
) -> dict[CompositeName, float]:
    """Compute and log per-composite F-ratio (between/within section variance).

    Returns dict of {composite_name: f_ratio}. Logs a warning for any
    composite with f_ratio below min_f_ratio.
    """
    valid = section_assignments >= 0
    if valid.sum() < 3:
        logger.warning("SNR: fewer than 3 valid section assignments, skipping.")
        return {}

    unique_sections = np.unique(section_assignments[valid])
    n_groups = len(unique_sections)
    if n_groups < 2:
        logger.warning("SNR: fewer than 2 sections, cannot compute F-ratio.")
        return {}

    ratios: dict[CompositeName, float] = {}
    for name in ("attention", "engagement", "reward", "decision"):
        signal = np.asarray(getattr(timeseries, name), dtype=np.float32)
        signal_valid = signal[valid]
        assignments_valid = section_assignments[valid]

        grand_mean = signal_valid.mean()
        n_total = len(signal_valid)

        # Between-group sum of squares.
        ss_between = 0.0
        ss_within = 0.0
        for sec_idx in unique_sections:
            group_mask = assignments_valid == sec_idx
            group = signal_valid[group_mask]
            n_g = len(group)
            group_mean = group.mean()
            ss_between += n_g * (group_mean - grand_mean) ** 2
            ss_within += ((group - group_mean) ** 2).sum()

        df_between = n_groups - 1
        df_within = n_total - n_groups

        if df_within <= 0:
            f_ratio = float("inf") if ss_between > 0 else 0.0
        elif ss_within < 1e-12:
            f_ratio = float("inf") if ss_between > 0 else 0.0
        else:
            ms_between = ss_between / df_between
            ms_within = ss_within / df_within
            f_ratio = ms_between / ms_within

        ratios[name] = f_ratio

        if f_ratio < min_f_ratio:
            logger.warning(
                "SNR: composite '%s' F-ratio=%.2f (below %.1f) — may be unreliable.",
                name, f_ratio, min_f_ratio,
            )
        else:
            logger.info("SNR: composite '%s' F-ratio=%.2f", name, f_ratio)

    return ratios


def compute_section_means(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32],
    confidence: NDArray[np.float32] | None = None,
) -> dict[int, dict[CompositeName, float]]:
    """Compute per-section mean z-score for each composite.

    Parameters
    ----------
    timeseries:
        Output from extract_composites().
    section_assignments:
        (T,) array where each entry is the section index visible at that
        timepoint. From section_mapper.map_timesteps_to_sections().
    confidence:
        Optional (T,) float32 array of per-timestep confidence weights in [0, 1].
        When provided, computes weighted means: sum(signal * conf) / sum(conf).
        When None, computes unweighted means (backward-compatible).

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

        sec_means: dict[CompositeName, float] = {}
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(timeseries, name), dtype=np.float32)[mask]
            if confidence is not None:
                w = confidence[mask]
                w_sum = w.sum()
                if w_sum > 1e-12:
                    sec_means[name] = float((sig * w).sum() / w_sum)
                else:
                    sec_means[name] = float(sig.mean())
            else:
                sec_means[name] = float(sig.mean())
        result[int(sec_idx)] = sec_means

    return result
