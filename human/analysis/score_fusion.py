"""Cross-layer score fusion module.

Provides sigmoid normalization, per-layer confidence estimation, adaptive
weight computation, multi-component flow scoring, GMM-based weak-section
classification, section-type weighting, and rank-consistency checks.

Extracted from behavior_profile.py inline scoring to allow principled,
confidence-aware fusion of gaze, brain, and scroll layers.
"""

from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy.stats import spearmanr
from sklearn.mixture import GaussianMixture

from human.analysis.saliency import SectionSaliency
from human.config import ScrollBehavior

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 5a. Sigmoid normalization
# ---------------------------------------------------------------------------

CALIBRATION_DEFAULTS: dict[str, dict[str, float]] = {
    "gaze": {"mu": 50.0, "sigma": 20.0, "clip_min": 0.0, "clip_max": 100.0},
    "brain": {"mu": 50.0, "sigma": 20.0, "clip_min": 0.0, "clip_max": 100.0},
    "scroll": {"mu": 55.0, "sigma": 15.0, "clip_min": 15.0, "clip_max": 95.0},
}

_CALIBRATION_FILE = Path("calibration_params.json")
_calibration_cache: dict[str, dict[str, float]] | None = None


def _load_calibration() -> dict[str, dict[str, float]]:
    """Load calibration parameters, falling back to defaults."""
    global _calibration_cache
    if _calibration_cache is not None:
        return _calibration_cache

    params = dict(CALIBRATION_DEFAULTS)
    if _CALIBRATION_FILE.exists():
        try:
            with open(_CALIBRATION_FILE) as f:
                overrides = json.load(f)
            for layer in ("gaze", "brain", "scroll"):
                if layer in overrides:
                    params[layer].update(overrides[layer])
            logger.info("Loaded calibration overrides from %s", _CALIBRATION_FILE)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to load calibration file: %s", exc)

    _calibration_cache = params
    return params


def normalize_score(raw: float, layer: str, k: float = 1.0) -> float:
    """Sigmoid normalization: 1 / (1 + exp(-k*(s-mu)/sigma)), scaled to 0-100.

    Parameters
    ----------
    raw:
        Raw score in [0, 100].
    layer:
        One of ``"gaze"``, ``"brain"``, ``"scroll"``.
    k:
        Steepness parameter.  ``k=1.0`` gives a standard sigmoid curve.
    """
    params = _load_calibration()[layer]
    clipped = max(params["clip_min"], min(params["clip_max"], raw))
    sigma = params["sigma"]
    if sigma == 0:
        return 50.0
    z = (clipped - params["mu"]) / sigma
    normalized = 1.0 / (1.0 + math.exp(-k * z))
    return normalized * 100.0


# ---------------------------------------------------------------------------
# 5b. Per-layer confidence estimation
# ---------------------------------------------------------------------------


def estimate_gaze_confidence(sal: SectionSaliency | None) -> float:
    """Confidence [0, 1] based on peak saliency magnitude."""
    if sal is None:
        return 0.0
    w3s = sal.windows.get("3s")
    if w3s is None:
        return 0.3
    if w3s.peak > 0.5:
        return 1.0
    if w3s.peak > 0.2:
        return 0.7
    return 0.4


def estimate_brain_confidence(
    composites: dict[str, float],
    tribe_available: bool,
) -> float:
    """Confidence [0, 1] based on TRIBE availability and composite variance."""
    if not tribe_available or not composites:
        return 0.0
    values = list(composites.values())
    if len(values) < 2:
        return 0.3
    variance = float(np.var(values))
    if variance < 0.01:  # flat composites = unreliable
        return 0.3
    return min(1.0, 0.5 + variance)


def estimate_scroll_confidence(scroll: ScrollBehavior | None) -> float:
    """Confidence [0, 1] based on dwell time and data points."""
    if scroll is None:
        return 0.0
    if scroll.dwell_sec > 2.0:
        return 1.0
    if scroll.dwell_sec > 0.5:
        return 0.6
    return 0.3


# ---------------------------------------------------------------------------
# 5c. Adaptive weight computation
# ---------------------------------------------------------------------------

BASE_WEIGHTS: dict[str, float] = {"gaze": 0.35, "brain": 0.40, "scroll": 0.25}
MIN_WEIGHT: float = 0.05


def compute_adaptive_weights(
    confidences: dict[str, float],
    base: dict[str, float] | None = None,
) -> tuple[dict[str, float], bool]:
    """Return ``(weights, is_partial)``.

    ``is_partial=True`` when any layer has ``confidence == 0``.
    """
    if base is None:
        base = BASE_WEIGHTS
    adjusted = {k: max(base[k] * confidences[k], MIN_WEIGHT) for k in base}
    total = sum(adjusted.values())
    weights = {k: v / total for k, v in adjusted.items()}
    is_partial = any(c == 0.0 for c in confidences.values())
    return weights, is_partial


# ---------------------------------------------------------------------------
# 5d. Section-type weighting
# ---------------------------------------------------------------------------

SECTION_TYPE_WEIGHTS: dict[str, float] = {
    "hero": 1.5,
    "social_proof": 1.2,
    "pricing": 1.5,
    "cta": 1.3,
    "features": 1.0,
    "faq": 0.8,
    "footer": 0.5,
    "default": 1.0,
}


# ---------------------------------------------------------------------------
# 5e. Multi-component flow score
# ---------------------------------------------------------------------------


def compute_flow_score(
    section_scores: list[float],
    section_types: list[str],
    section_dwells: list[float],
) -> dict[str, float]:
    """Compute multi-component flow score.

    Returns a dict with keys: ``flow_score``, ``smoothness``, ``momentum``,
    ``recovery``, ``cta_proximity``, ``section_quality_avg``.
    """
    n = len(section_scores)

    if n == 0:
        return {
            "flow_score": 50.0,
            "smoothness": 1.0,
            "momentum": 0.0,
            "recovery": 1.0,
            "cta_proximity": 0.5,
            "section_quality_avg": 50.0,
        }

    if n == 1:
        return {
            "flow_score": section_scores[0],
            "smoothness": 1.0,
            "momentum": 0.0,
            "recovery": 1.0,
            "cta_proximity": 1.0,
            "section_quality_avg": section_scores[0],
        }

    # --- Smoothness: penalize drops between adjacent sections ---
    drops = []
    for i in range(1, n):
        diff = section_scores[i] - section_scores[i - 1]
        if diff < 0:
            drops.append(abs(diff))
    if drops:
        max_possible_drop = 100.0
        avg_drop = sum(drops) / len(drops)
        smoothness = max(0.0, 1.0 - avg_drop / max_possible_drop)
    else:
        smoothness = 1.0

    # --- Momentum: Spearman rank correlation between position and score ---
    positions = list(range(n))
    corr, _ = spearmanr(positions, section_scores)
    if np.isnan(corr):
        corr = 0.0
    # Map correlation from [-1, 1] to [0, 1] where 1 = scores increase
    momentum = float(corr)

    # --- Recovery: average recovery after dips ---
    recoveries = []
    for i in range(1, n - 1):
        if section_scores[i] < section_scores[i - 1]:
            # There was a dip; check if the next section recovers
            recovery_amount = section_scores[i + 1] - section_scores[i]
            dip_amount = section_scores[i - 1] - section_scores[i]
            if dip_amount > 0:
                recoveries.append(min(1.0, max(0.0, recovery_amount / dip_amount)))
    recovery = sum(recoveries) / len(recoveries) if recoveries else 1.0

    # --- CTA proximity: distance from best section to last CTA section ---
    best_idx = int(np.argmax(section_scores))
    cta_indices = [i for i, t in enumerate(section_types) if t == "cta"]
    if cta_indices:
        last_cta = cta_indices[-1]
        distance = abs(best_idx - last_cta) / max(1, n - 1)
        cta_proximity = max(0.0, 1.0 - distance)
    else:
        cta_proximity = 0.5  # neutral when no CTA sections

    # --- Section quality average (dwell-weighted, section-type-weighted) ---
    type_weights = [SECTION_TYPE_WEIGHTS.get(t, 1.0) for t in section_types]
    dwell_weights = [max(d, 0.1) for d in section_dwells]
    combined_weights = [tw * dw for tw, dw in zip(type_weights, dwell_weights)]
    total_weight = sum(combined_weights)
    if total_weight > 0:
        section_quality_avg = sum(
            s * w for s, w in zip(section_scores, combined_weights)
        ) / total_weight
    else:
        section_quality_avg = sum(section_scores) / n

    # --- Composite flow score ---
    # Weights: 0.35 smoothness + 0.25 momentum + 0.20 recovery + 0.20 CTA proximity
    # Momentum is mapped from [-1, 1] to [0, 1] for weighting
    momentum_01 = (momentum + 1.0) / 2.0
    flow_score = (
        0.35 * smoothness
        + 0.25 * momentum_01
        + 0.20 * recovery
        + 0.20 * cta_proximity
    ) * 100.0

    return {
        "flow_score": round(flow_score, 2),
        "smoothness": round(smoothness, 4),
        "momentum": round(momentum, 4),
        "recovery": round(recovery, 4),
        "cta_proximity": round(cta_proximity, 4),
        "section_quality_avg": round(section_quality_avg, 2),
    }


# ---------------------------------------------------------------------------
# 5f. Adaptive weak-section classification (GMM)
# ---------------------------------------------------------------------------


def classify_weak_sections(
    scores: list[float],
    min_sections_for_clustering: int = 5,
    absolute_threshold: float = 40.0,
    weak_cluster_ceiling: float = 50.0,
) -> list[bool]:
    """Return a list of ``is_weak`` booleans, one per section.

    For N >= *min_sections_for_clustering*: fits ``GaussianMixture(n_components=2)``
    and marks the lower-mean cluster as weak (only if that cluster's mean is
    below *weak_cluster_ceiling*).

    For small N: falls back to ``score < absolute_threshold``.
    """
    n = len(scores)
    if n == 0:
        return []

    if n < min_sections_for_clustering:
        return [s < absolute_threshold for s in scores]

    # Fit 2-component GMM.
    X = np.array(scores).reshape(-1, 1)
    try:
        gmm = GaussianMixture(n_components=2, random_state=42)
        gmm.fit(X)
        labels = gmm.predict(X)
        means = gmm.means_.flatten()

        # Identify the weak cluster (lower mean).
        weak_cluster = int(np.argmin(means))
        weak_mean = means[weak_cluster]

        # Only mark as weak if the cluster mean is below the ceiling.
        if weak_mean >= weak_cluster_ceiling:
            return [False] * n

        return [bool(label == weak_cluster) for label in labels]
    except Exception as exc:
        logger.warning("GMM classification failed, using absolute threshold: %s", exc)
        return [s < absolute_threshold for s in scores]


# ---------------------------------------------------------------------------
# 5g. Rank-consistency check
# ---------------------------------------------------------------------------


def rank_consistency_check(
    gaze_scores: list[float],
    brain_scores: list[float],
    scroll_scores: list[float],
    fused_scores: list[float],
) -> dict[str, Any]:
    """Compare score-based vs rank-based (RRF) fusion to flag disagreements.

    Returns a dict with:
    - ``rrf_scores``: Reciprocal Rank Fusion scores per section.
    - ``spearman_correlation``: Spearman correlation between score-based and
      RRF orderings.
    - ``disagreements``: section indices where score-based and RRF disagree
      on weak classification (using the absolute threshold of 40).
    """
    n = len(fused_scores)
    if n < 2:
        return {
            "rrf_scores": list(fused_scores),
            "spearman_correlation": 1.0,
            "disagreements": [],
        }

    k = 60  # standard RRF constant

    # Compute RRF scores.
    def _ranks(scores: list[float]) -> list[int]:
        """Return 1-based ranks (highest score = rank 1)."""
        indexed = sorted(enumerate(scores), key=lambda x: -x[1])
        ranks = [0] * len(scores)
        for rank, (idx, _) in enumerate(indexed, start=1):
            ranks[idx] = rank
        return ranks

    gaze_ranks = _ranks(gaze_scores)
    brain_ranks = _ranks(brain_scores)
    scroll_ranks = _ranks(scroll_scores)

    rrf_scores = []
    for i in range(n):
        rrf = (
            1.0 / (k + gaze_ranks[i])
            + 1.0 / (k + brain_ranks[i])
            + 1.0 / (k + scroll_ranks[i])
        )
        rrf_scores.append(rrf)

    # Normalize RRF to 0-100.
    rrf_min = min(rrf_scores)
    rrf_max = max(rrf_scores)
    if rrf_max > rrf_min:
        rrf_normalized = [
            (s - rrf_min) / (rrf_max - rrf_min) * 100.0 for s in rrf_scores
        ]
    else:
        rrf_normalized = [50.0] * n

    # Spearman correlation between score-based and RRF orderings.
    corr, _ = spearmanr(fused_scores, rrf_normalized)
    if np.isnan(corr):
        corr = 1.0

    # Disagreements: sections where the two methods disagree on weakness.
    threshold = 40.0
    disagreements = []
    for i in range(n):
        score_weak = fused_scores[i] < threshold
        rrf_weak = rrf_normalized[i] < threshold
        if score_weak != rrf_weak:
            disagreements.append(i)

    return {
        "rrf_scores": [round(s, 4) for s in rrf_normalized],
        "spearman_correlation": round(float(corr), 4),
        "disagreements": disagreements,
    }
