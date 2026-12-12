"""Extract, z-score, and smooth composite brain signals from TRIBE predictions.

Takes raw (T, 20484) vertex predictions and composite parcel groups, produces 4
smoothed z-scored timeseries: attention, engagement, reward, decision.

Supports two-stage parcel-then-composite aggregation (preferred) and
single-stage flat vertex averaging (backward-compatible fallback when only
boolean masks are provided).
"""

from __future__ import annotations

import logging

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter1d
from scipy.signal import savgol_filter

from human.config import (
<<<<<<< HEAD
    COMPOSITE_SUB_PARCELS,
    DAN_CORRECTION_THRESHOLD,
    DAN_CORRECTION_WEIGHT,
    SMOOTHING_SIGMA,
=======
    SAVGOL_POLYORDER,
    SAVGOL_WINDOW,
    SMOOTHING_METHOD,
    SMOOTHING_SIGMA,
    SNR_MIN_F_RATIO,
    TRIBE_TR,
>>>>>>> feat/tribe-noise-reduction
    CompositeName,
    CompositeTimeseries,
    SubCompositeTimeseries,
    TribePrediction,
)

logger = logging.getLogger(__name__)

# Type alias for parcel groups used by two-stage extraction.
ParcelGroups = dict[CompositeName, list[tuple[str, NDArray[np.intp]]]]
SubParcelGroups = dict[CompositeName, dict[str, list[tuple[str, NDArray[np.intp]]]]]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _two_stage_mean(
    vertices: NDArray,  # (T, 20484)
    parcel_groups: list[tuple[str, NDArray]],  # [(name, vertex_indices), ...]
) -> NDArray[np.float32]:
    """Parcel-level mean, then composite mean across parcels.

    Each parcel gets equal weight regardless of vertex count.
    """
    parcel_means: list[NDArray] = []
    for _name, indices in parcel_groups:
        if len(indices) == 0:
            continue
        parcel_means.append(vertices[:, indices].mean(axis=1))
    if not parcel_means:
        return np.zeros(vertices.shape[0], dtype=np.float32)
    return np.stack(parcel_means).mean(axis=0).astype(np.float32)


def _zscore(raw: NDArray[np.float32]) -> NDArray[np.float32]:
    """Z-score a timeseries across time."""
    mu = raw.mean()
    std = raw.std()
    if std > 1e-8:
        return ((raw - mu) / std).astype(np.float32)
    return np.zeros_like(raw, dtype=np.float32)


def _smooth(
    z: NDArray[np.float32],
    sigma_seconds: float,
    tr: float,
) -> NDArray[np.float32]:
    """Gaussian smooth a z-scored timeseries."""
    sigma_samples = sigma_seconds / tr
    if sigma_samples > 0.5:
        return gaussian_filter1d(z, sigma=sigma_samples).astype(np.float32)
    return z


# ---------------------------------------------------------------------------
# Main extraction — two-stage (preferred) or single-stage (fallback)
# ---------------------------------------------------------------------------


def extract_composites(
    preds: TribePrediction,
    masks: dict[CompositeName, NDArray[np.bool_]] | None = None,
    parcel_groups: ParcelGroups | None = None,
    sub_parcel_groups: SubParcelGroups | None = None,
    smoothing_sigma: float = SMOOTHING_SIGMA,
) -> CompositeTimeseries:
    """Extract 4 composite timeseries from TRIBE vertex predictions.

<<<<<<< HEAD
    When *parcel_groups* is provided, uses two-stage aggregation (parcel mean
    then composite mean).  Falls back to single-stage flat vertex averaging
    when only *masks* is provided (backward compatibility).

    When *sub_parcel_groups* is also provided, the engagement composite uses
    DAN-corrected DMN scoring (mind-wandering discount).

    Parameters
    ----------
    preds : TribePrediction
        Raw TRIBE v2 output — ``(T, 20484)`` vertices and ``(T,)`` timestamps.
    masks : dict, optional
        Boolean vertex masks per composite (old interface).
    parcel_groups : dict, optional
        Per-parcel index groups from ``build_composite_parcel_groups()``.
    sub_parcel_groups : dict, optional
        Per-sub-composite parcel groups from ``build_sub_composite_parcel_groups()``.
    smoothing_sigma : float
        Gaussian smoothing sigma in seconds.
=======
    For each composite, averages across its mask vertices at each timepoint,
    z-scores across time, then applies smoothing (Savitzky-Golay by default,
    Gaussian if SMOOTHING_METHOD == "gaussian").
>>>>>>> feat/tribe-noise-reduction
    """
    if parcel_groups is None and masks is None:
        raise ValueError("Either parcel_groups or masks must be provided.")

    vertices = np.asarray(preds.vertices, dtype=np.float32)  # (T, 20484)
    timestamps = np.asarray(preds.timestamps, dtype=np.float32)  # (T,)
    T = vertices.shape[0]

    # Decide extraction strategy.
    use_two_stage = parcel_groups is not None

    signals: dict[CompositeName, NDArray[np.float32]] = {}

    if use_two_stage:
        assert parcel_groups is not None  # for type checker

        # --- Attention ---
        raw_attention = _two_stage_mean(vertices, parcel_groups["attention"])
        signals["attention"] = _smooth(_zscore(raw_attention), smoothing_sigma, preds.tr)

        # --- Engagement (with optional DAN correction) ---
        if sub_parcel_groups is not None:
            # Compute DAN sub-score (z-scored) for the correction check.
            dan_groups = sub_parcel_groups["attention"]["dan"]
            dan_raw = _two_stage_mean(vertices, dan_groups)
            dan_z = _zscore(dan_raw)

            # DMN and visual sub-scores (raw, not z-scored yet).
            dmn_groups = sub_parcel_groups["engagement"]["dmn"]
            visual_groups = sub_parcel_groups["engagement"]["visual"]
            dmn_raw = _two_stage_mean(vertices, dmn_groups)
            visual_raw = _two_stage_mean(vertices, visual_groups)

            # Pointwise DAN correction: discount DMN when DAN is low.
            correction = np.where(
                dan_z < DAN_CORRECTION_THRESHOLD,
                DAN_CORRECTION_WEIGHT,
                1.0,
            ).astype(np.float32)
            corrected_dmn = dmn_raw * correction

            engagement_raw = (corrected_dmn + visual_raw) / 2.0
        else:
            engagement_raw = _two_stage_mean(vertices, parcel_groups["engagement"])

<<<<<<< HEAD
        signals["engagement"] = _smooth(_zscore(engagement_raw), smoothing_sigma, preds.tr)

        # --- Reward ---
        raw_reward = _two_stage_mean(vertices, parcel_groups["reward"])
        signals["reward"] = _smooth(_zscore(raw_reward), smoothing_sigma, preds.tr)

        # --- Decision ---
        raw_decision = _two_stage_mean(vertices, parcel_groups["decision"])
        signals["decision"] = _smooth(_zscore(raw_decision), smoothing_sigma, preds.tr)

        for name in ("attention", "engagement", "reward", "decision"):
            logger.info("Composite '%s': two-stage extraction, smoothed σ=%.1f s",
                        name, smoothing_sigma)

    else:
        # --- Single-stage fallback (backward compatibility) ---
        assert masks is not None
        for name in ("attention", "engagement", "reward", "decision"):
            mask = masks[name]
            if not mask.any():
                logger.warning("Composite '%s' has no vertices — returning zeros.", name)
                signals[name] = np.zeros(T, dtype=np.float32)
                continue

            raw = vertices[:, mask].mean(axis=1)  # (T,)
            z = _zscore(raw)
            signals[name] = _smooth(z, smoothing_sigma, preds.tr)
            logger.info("Composite '%s': single-stage extraction, smoothed σ=%.1f s",
                        name, smoothing_sigma)
=======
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
>>>>>>> feat/tribe-noise-reduction

    return CompositeTimeseries(
        attention=signals["attention"],
        engagement=signals["engagement"],
        reward=signals["reward"],
        decision=signals["decision"],
        timestamps=timestamps,
    )


<<<<<<< HEAD
# ---------------------------------------------------------------------------
# Sub-composite extraction
# ---------------------------------------------------------------------------


def extract_sub_composites(
    preds: TribePrediction,
    sub_parcel_groups: SubParcelGroups,
    smoothing_sigma: float = SMOOTHING_SIGMA,
    compute_laterality: bool = False,
) -> SubCompositeTimeseries:
    """Extract 8 sub-composite timeseries with optional laterality indices.

    Parameters
    ----------
    preds : TribePrediction
        Raw TRIBE v2 output.
    sub_parcel_groups : dict
        From ``build_sub_composite_parcel_groups()``.
    smoothing_sigma : float
        Gaussian smoothing sigma in seconds.
    compute_laterality : bool
        If True, compute ``(L - R) / (L + R)`` laterality indices per composite.
    """
    from human.config import FSAVERAGE5_VERTICES_PER_HEMI

    vertices = np.asarray(preds.vertices, dtype=np.float32)
    timestamps = np.asarray(preds.timestamps, dtype=np.float32)

    sub_signals: dict[str, NDArray[np.float32]] = {}

    for composite_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
        for sub_name in sub_dict:
            groups = sub_parcel_groups[composite_name][sub_name]
            raw = _two_stage_mean(vertices, groups)
            sub_signals[sub_name] = _smooth(_zscore(raw), smoothing_sigma, preds.tr)

    # Apply DAN correction to DMN sub-score.
    dan_z = sub_signals["dan"]
    dmn_uncorrected = sub_signals["dmn"]
    correction = np.where(
        dan_z < DAN_CORRECTION_THRESHOLD,
        DAN_CORRECTION_WEIGHT,
        1.0,
    ).astype(np.float32)
    # Re-extract DMN raw for correction (we need the pre-zscore values).
    dmn_groups = sub_parcel_groups["engagement"]["dmn"]
    dmn_raw = _two_stage_mean(vertices, dmn_groups)
    corrected_dmn_raw = dmn_raw * correction
    sub_signals["dmn"] = _smooth(_zscore(corrected_dmn_raw), smoothing_sigma, preds.tr)

    # Laterality indices.
    laterality: dict[str, object] | None = None
    if compute_laterality:
        laterality = {}
        hemi_n = FSAVERAGE5_VERTICES_PER_HEMI
        for composite_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
            # Collect all parcel groups for this composite.
            all_groups = []
            for sub_name in sub_dict:
                all_groups.extend(sub_parcel_groups[composite_name][sub_name])

            # Separate left and right hemisphere indices.
            lh_groups = [(n, idx[idx < hemi_n]) for n, idx in all_groups]
            rh_groups = [(n, idx[idx >= hemi_n]) for n, idx in all_groups]

            lh_mean = _two_stage_mean(vertices, [(n, i) for n, i in lh_groups if len(i) > 0])
            rh_mean = _two_stage_mean(vertices, [(n, i) for n, i in rh_groups if len(i) > 0])

            denom = np.abs(lh_mean) + np.abs(rh_mean)
            with np.errstate(divide="ignore", invalid="ignore"):
                lat = np.where(denom > 1e-10, (lh_mean - rh_mean) / denom, 0.0)
            laterality[composite_name] = lat.astype(np.float32)

    return SubCompositeTimeseries(
        dan=sub_signals["dan"],
        van=sub_signals["van"],
        dmn=sub_signals["dmn"],
        visual=sub_signals["visual"],
        vmpfc_ofc=sub_signals["vmpfc_ofc"],
        subcortical_proxy=sub_signals["subcortical_proxy"],
        dlpfc=sub_signals["dlpfc"],
        cingulate_medial=sub_signals["cingulate_medial"],
        timestamps=timestamps,
        laterality=laterality,
    )


# ---------------------------------------------------------------------------
# Section-level aggregation
# ---------------------------------------------------------------------------
=======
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
>>>>>>> feat/tribe-noise-reduction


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
    Dict mapping section_idx -> {composite_name: mean_z_score}.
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
