"""Weak moment detection from composite brain timeseries.

Scans the 4 composite z-scored signals for periods where any composite drops
below the threshold (-1.0σ) for at least 2 consecutive seconds. Classifies
each weak moment into one of 6 named patterns with canned diagnoses.
"""

from __future__ import annotations

import logging

import numpy as np
from numpy.typing import NDArray

from human.config import (
    WEAK_MOMENT_MIN_DURATION,
    WEAK_MOMENT_THRESHOLD,
    CompositeName,
    CompositeTimeseries,
    WeakMoment,
    WeakMomentPattern,
)

logger = logging.getLogger(__name__)

# Thresholds for pattern classification.
_LOW = WEAK_MOMENT_THRESHOLD  # -1.0
_HIGH = 0.5  # positive z-score = above average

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
    confidence: NDArray[np.float32] | None = None,
    min_confidence: float = 0.3,
) -> list[WeakMoment]:
    """Detect and classify weak moments in the composite timeseries.

    A weak moment is any period where at least one composite drops below
    `threshold` for at least `min_duration` consecutive seconds.

    When *confidence* is provided, a contiguous run of below-threshold
    activity only counts as a weak moment if at least *min_duration*
    seconds of that run have ``confidence >= min_confidence``.
    Low-confidence timesteps within a run do not break the run, but they
    do not count toward the minimum duration.
    """
    att = np.asarray(timeseries.attention, dtype=np.float32)
    eng = np.asarray(timeseries.engagement, dtype=np.float32)
    rew = np.asarray(timeseries.reward, dtype=np.float32)
    dec = np.asarray(timeseries.decision, dtype=np.float32)
    ts = np.asarray(timeseries.timestamps, dtype=np.float32)
    T = len(ts)

    if T < 2:
        return []

    # TR in seconds (from timestamp spacing).
    tr = float(ts[1] - ts[0]) if T > 1 else 1.0
    min_samples = max(1, int(min_duration / tr))

    # Find timepoints where ANY composite is below threshold.
    any_low = (att < threshold) | (eng < threshold) | (rew < threshold) | (dec < threshold)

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

        moments.append(WeakMoment(
            pattern=pattern,
            start_s=float(ts[start_idx]),
            end_s=float(ts[min(end_idx - 1, T - 1)]),
            section_idx=sec_idx,
            diagnosis=_DIAGNOSES[pattern],
            composites=means,
        ))

    logger.info("Detected %d weak moments in %.1fs of data.", len(moments), ts[-1] - ts[0])
    return moments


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
