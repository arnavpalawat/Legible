"""Weak moment detection from composite brain timeseries.

Scans the 4 composite z-scored signals for periods where any composite drops
below the threshold (-1.5 sigma) for at least 3 consecutive seconds. Classifies
each weak moment into one of 6 named patterns with canned diagnoses.

Includes severity scoring (depth/duration/onset), adjacent-moment merging,
synthetic-data flagging, and confidence labeling.
"""

from __future__ import annotations

import logging
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from human.config import (
    DataQuality,
    WEAK_MOMENT_DECISION_SPIKE_MIN_DURATION,
    WEAK_MOMENT_HIGH_THRESHOLD,
    WEAK_MOMENT_MAX_SEVERITY_DURATION,
    WEAK_MOMENT_MERGE_GAP,
    WEAK_MOMENT_MIN_DURATION,
    WEAK_MOMENT_MOD_THRESHOLD,
    WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET,
    WEAK_MOMENT_THRESHOLD,
    CompositeName,
    CompositeTimeseries,
    WeakMoment,
    WeakMomentPattern,
)

logger = logging.getLogger(__name__)

# Thresholds for pattern classification.
_LOW = WEAK_MOMENT_THRESHOLD  # -1.5
_HIGH = WEAK_MOMENT_HIGH_THRESHOLD  # 1.0

_DIAGNOSES: dict[WeakMomentPattern, str] = {
    "all_low": (
        "Dead zone — nothing registers. All four brain composites are suppressed. "
        "This section fails to capture attention, generate visual engagement, "
        "trigger reward signals, or provoke deliberation."
    ),
    "reward_low_decision_high": (
        "Deliberating but not feeling value. The viewer is actively processing "
        "options (high decision/DLPFC) but the reward system (vmPFC/OFC) isn't "
        "responding — the value proposition isn't landing."
    ),
    "reward_low_attention_low": (
        "Disengaged — skimming past. Neither the reward nor attention networks "
        "are activated. The viewer has mentally checked out of this section."
    ),
    "attention_low_others_normal": (
        "Focus drifted — processing passively. Visual engagement and other "
        "composites are normal, but the dorsal/ventral attention networks have "
        "disengaged. The eye may still be on the page but active attention is gone."
    ),
    "engagement_low_attention_normal": (
        "Not processing visual detail. Attention networks are active (the viewer "
        "is looking) but visual cortex engagement is low — the content isn't being "
        "deeply processed. Likely too simple or too familiar."
    ),
    "decision_high_all_others_low": (
        "Cognitive overload. The prefrontal decision network is highly active while "
        "everything else is suppressed. The viewer is struggling to process — too "
        "much complexity, unclear options, or confusing layout."
    ),
}


def detect_weak_moments(
    timeseries: CompositeTimeseries,
    section_assignments: NDArray[np.int32] | None = None,
    threshold: float = WEAK_MOMENT_THRESHOLD,
    min_duration: float = WEAK_MOMENT_MIN_DURATION,
    synthetic: bool = False,
    confidence: NDArray[np.float32] | None = None,
    min_confidence: float = 0.3,
    data_quality: DataQuality | None = None,
) -> list[WeakMoment]:
    """Detect and classify weak moments in the composite timeseries.

    A weak moment is any period where at least one composite drops below
    `threshold` for at least `min_duration` consecutive seconds.

    Parameters
    ----------
    synthetic : bool
        When True, thresholds are tightened by WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET
        and all returned moments are flagged with synthetic=True.
    confidence : NDArray, optional
        Per-timestep confidence weights in [0, 1]. When provided, a contiguous
        run of below-threshold activity only counts as a weak moment if at
        least *min_duration* seconds of that run have confidence >= min_confidence.
    min_confidence : float
        Minimum confidence for a timestep to count toward the duration requirement.
    data_quality : DataQuality, optional
        Brain data quality tier. When SYNTHETIC_RANDOM, return empty list
        immediately (suppress false-positive weak moments). When
        SYNTHETIC_CALIBRATED, double the minimum duration requirement.
    """
    # Early return for SYNTHETIC_RANDOM -- no reliable weak moments.
    if data_quality == DataQuality.SYNTHETIC_RANDOM:
        logger.info("Skipping weak moment detection: brain data is SYNTHETIC_RANDOM.")
        return []

    # Double min duration for SYNTHETIC_CALIBRATED to reduce false positives.
    if data_quality == DataQuality.SYNTHETIC_CALIBRATED:
        min_duration = min_duration * 2.0
    att = np.asarray(timeseries.attention, dtype=np.float32)
    eng = np.asarray(timeseries.engagement, dtype=np.float32)
    rew = np.asarray(timeseries.reward, dtype=np.float32)
    dec = np.asarray(timeseries.decision, dtype=np.float32)
    ts = np.asarray(timeseries.timestamps, dtype=np.float32)
    T = len(ts)

    if T < 2:
        return []

    # Apply synthetic threshold offset.
    effective_threshold = threshold
    if synthetic:
        effective_threshold = threshold - WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET

    # TR in seconds (from timestamp spacing).
    tr = float(ts[1] - ts[0]) if T > 1 else 1.0
    min_samples = max(1, int(min_duration / tr))

    # Find timepoints where ANY composite is below threshold.
    any_low = (
        (att < effective_threshold)
        | (eng < effective_threshold)
        | (rew < effective_threshold)
        | (dec < effective_threshold)
    )

    # Build confidence mask if confidence is provided.
    confidence_mask: NDArray[np.bool_] | None = None
    if confidence is not None:
        confidence_mask = np.asarray(confidence, dtype=np.float32) >= min_confidence

    # Find contiguous runs of low activity.
    runs = _find_runs(any_low, min_samples, confidence_mask=confidence_mask, tr=tr, min_duration=min_duration)

    moments: list[WeakMoment] = []
    for start_idx, end_idx in runs:
        # Mean z-scores during this window.
        means: dict[CompositeName, float] = {
            "attention": float(att[start_idx:end_idx].mean()),
            "engagement": float(eng[start_idx:end_idx].mean()),
            "reward": float(rew[start_idx:end_idx].mean()),
            "decision": float(dec[start_idx:end_idx].mean()),
        }

        pattern = _classify_pattern(means)

        # Determine section.
        sec_idx = None
        if section_assignments is not None:
            seg = section_assignments[start_idx:end_idx]
            valid = seg[seg >= 0]
            if len(valid) > 0:
                sec_idx = int(np.bincount(valid).argmax())

        # Compute severity.
        severity_score, severity_label = _compute_severity(
            att, eng, rew, dec,
            start_idx, end_idx,
            effective_threshold, tr, min_duration,
        )

        moments.append(WeakMoment(
            pattern=pattern,
            start_s=float(ts[start_idx]),
            end_s=float(ts[min(end_idx - 1, T - 1)]),
            section_idx=sec_idx,
            diagnosis=_DIAGNOSES[pattern],
            composites=means,
            severity_score=severity_score,
            severity_label=severity_label,
            synthetic=synthetic,
        ))

    # Merge adjacent same-pattern moments.
    moments = merge_adjacent(moments, timeseries)

    # Assign confidence labels.
    moments = _assign_confidence_labels(moments)

    logger.info("Detected %d weak moments in %.1fs of data.", len(moments), ts[-1] - ts[0])
    return moments


def _compute_severity(
    att: NDArray,
    eng: NDArray,
    rew: NDArray,
    dec: NDArray,
    start_idx: int,
    end_idx: int,
    threshold: float,
    tr: float,
    min_duration: float,
) -> tuple[float, Literal["mild", "moderate", "severe"]]:
    """Compute severity score (0-1) and label for a weak moment.

    Three-factor model:
    - Depth (50%): mean exceedance below threshold, normalized by abs(threshold).
    - Duration (30%): how long the moment lasts beyond the minimum.
    - Onset sharpness (20%): rate of change at start over a 2-TR lookback.
    """
    duration_s = (end_idx - start_idx) * tr

    # --- Depth (50%) ---
    composites = [att[start_idx:end_idx], eng[start_idx:end_idx],
                  rew[start_idx:end_idx], dec[start_idx:end_idx]]
    abs_threshold = abs(threshold) if threshold != 0 else 1.0
    depth_scores = []
    for comp in composites:
        exceedance = np.maximum(0.0, threshold - comp)
        mean_exceedance = float(exceedance.mean())
        depth_scores.append(mean_exceedance / abs_threshold)
    depth = min(1.0, float(np.mean(depth_scores)))

    # --- Duration (30%) ---
    duration_factor = min(
        1.0,
        max(0.0, (duration_s - min_duration) / WEAK_MOMENT_MAX_SEVERITY_DURATION),
    )

    # --- Onset sharpness (20%) ---
    lookback = min(2, start_idx)
    onset = 0.0
    if lookback > 0:
        slopes = []
        for comp_full in [att, eng, rew, dec]:
            before = float(comp_full[start_idx - lookback])
            at_start = float(comp_full[start_idx])
            slope = (before - at_start) / (lookback * tr)  # positive = drop
            slopes.append(max(0.0, slope))
        onset = min(1.0, float(np.mean(slopes)))

    severity_score = round(0.5 * depth + 0.3 * duration_factor + 0.2 * onset, 4)
    severity_score = max(0.0, min(1.0, severity_score))

    if severity_score >= 0.6:
        severity_label: Literal["mild", "moderate", "severe"] = "severe"
    elif severity_score >= 0.3:
        severity_label = "moderate"
    else:
        severity_label = "mild"

    return severity_score, severity_label


def merge_adjacent(
    moments: list[WeakMoment],
    timeseries: CompositeTimeseries,
    gap_tolerance_s: float = WEAK_MOMENT_MERGE_GAP,
) -> list[WeakMoment]:
    """Merge consecutive same-pattern moments separated by a small gap.

    Cross-pattern moments are never merged.
    """
    if len(moments) <= 1:
        return moments

    att = np.asarray(timeseries.attention, dtype=np.float32)
    eng = np.asarray(timeseries.engagement, dtype=np.float32)
    rew = np.asarray(timeseries.reward, dtype=np.float32)
    dec = np.asarray(timeseries.decision, dtype=np.float32)
    ts = np.asarray(timeseries.timestamps, dtype=np.float32)
    tr = float(ts[1] - ts[0]) if len(ts) > 1 else 1.0

    sorted_moments = sorted(moments, key=lambda m: m.start_s)
    merged: list[WeakMoment] = []
    current = sorted_moments[0]

    for nxt in sorted_moments[1:]:
        gap = nxt.start_s - current.end_s
        if nxt.pattern == current.pattern and gap <= gap_tolerance_s:
            # Merge: extend the time span.
            new_start_s = current.start_s
            new_end_s = nxt.end_s

            # Recompute composite means over the full merged range.
            start_idx = int(np.searchsorted(ts, new_start_s))
            end_idx = int(np.searchsorted(ts, new_end_s, side="right"))
            end_idx = min(end_idx, len(ts))

            if end_idx > start_idx:
                means: dict[CompositeName, float] = {
                    "attention": float(att[start_idx:end_idx].mean()),
                    "engagement": float(eng[start_idx:end_idx].mean()),
                    "reward": float(rew[start_idx:end_idx].mean()),
                    "decision": float(dec[start_idx:end_idx].mean()),
                }

                # Recompute severity over merged range.
                threshold = WEAK_MOMENT_THRESHOLD
                if current.synthetic:
                    threshold -= WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET
                severity_score, severity_label = _compute_severity(
                    att, eng, rew, dec,
                    start_idx, end_idx,
                    threshold, tr, WEAK_MOMENT_MIN_DURATION,
                )

                # Merge section: use current's section_idx if same, else keep current's.
                sec_idx = current.section_idx if current.section_idx == nxt.section_idx else current.section_idx

                current = WeakMoment(
                    pattern=current.pattern,
                    start_s=new_start_s,
                    end_s=new_end_s,
                    section_idx=sec_idx,
                    diagnosis=current.diagnosis,
                    composites=means,
                    severity_score=severity_score,
                    severity_label=severity_label,
                    synthetic=current.synthetic,
                )
            else:
                # Edge case: cannot recompute, keep nxt as separate.
                merged.append(current)
                current = nxt
        else:
            merged.append(current)
            current = nxt

    merged.append(current)
    return merged


def _assign_confidence_labels(moments: list[WeakMoment]) -> list[WeakMoment]:
    """Assign confidence labels based on moment duration.

    Duration 2.0-3.0s (decision_spike path only): "tentative"
    Duration >= 3.0s: "confirmed"
    """
    result: list[WeakMoment] = []
    for wm in moments:
        duration = wm.end_s - wm.start_s
        if duration < 3.0:
            label: Literal["tentative", "confirmed"] = "tentative"
        else:
            label = "confirmed"

        # WeakMoment is frozen, so reconstruct with updated confidence_label.
        result.append(WeakMoment(
            pattern=wm.pattern,
            start_s=wm.start_s,
            end_s=wm.end_s,
            section_idx=wm.section_idx,
            diagnosis=wm.diagnosis,
            composites=wm.composites,
            severity_score=wm.severity_score,
            severity_label=wm.severity_label,
            synthetic=wm.synthetic,
            confidence_label=label,
        ))
    return result


def _find_runs(
    mask: NDArray[np.bool_],
    min_length: int,
    confidence_mask: NDArray[np.bool_] | None = None,
    tr: float = 1.0,
    min_duration: float = 2.0,
) -> list[tuple[int, int]]:
    """Find contiguous True runs in a boolean array of at least min_length.

    When *confidence_mask* is provided, a run must also have at least
    *min_duration* seconds of high-confidence timesteps (where
    confidence_mask is True) to qualify. Low-confidence timesteps
    within a run do not break the run but do not count toward
    the minimum duration.
    """
    runs: list[tuple[int, int]] = []
    n = len(mask)
    i = 0
    while i < n:
        if mask[i]:
            j = i
            while j < n and mask[j]:
                j += 1
            if (j - i) >= min_length:
                if confidence_mask is not None:
                    # Count high-confidence timesteps within the run.
                    high_conf_count = int(confidence_mask[i:j].sum())
                    high_conf_seconds = high_conf_count * tr
                    if high_conf_seconds >= min_duration:
                        runs.append((i, j))
                else:
                    runs.append((i, j))
            i = j
        else:
            i += 1
    return runs


def _classify_pattern(means: dict[CompositeName, float]) -> WeakMomentPattern:
    """Classify a weak moment by its composite z-score pattern."""
    att = means["attention"]
    eng = means["engagement"]
    rew = means["reward"]
    dec = means["decision"]

    # Check patterns in priority order.

    # All low: everything suppressed.
    if att < _LOW and eng < _LOW and rew < _LOW and dec < _LOW:
        return "all_low"

    # Decision high, all others low: cognitive overload.
    if dec > _HIGH and att < _LOW and eng < _LOW and rew < _LOW:
        return "decision_high_all_others_low"

    # Reward low + decision high: deliberating without value.
    if rew < _LOW and dec > _HIGH:
        return "reward_low_decision_high"

    # Reward low + attention low: disengaged.
    if rew < _LOW and att < _LOW:
        return "reward_low_attention_low"

    # Engagement low but attention normal: not processing visuals.
    if eng < _LOW and att >= _LOW:
        return "engagement_low_attention_normal"

    # Attention low, others normal: focus drifted.
    if att < _LOW and eng >= _LOW and rew >= _LOW:
        return "attention_low_others_normal"

    # Default to the most general pattern.
    return "all_low"
