"""Saliency evaluation metrics for validating Foveacast predictions.

Implements the six standard metrics from the MIT Saliency Benchmark:
  - Location-based: AUC-Judd, sAUC (shuffled AUC), NSS
  - Distribution-based: CC (Pearson correlation), SIM, KLD

Each function takes a predicted saliency map and ground-truth fixation
data (either binary fixation points or a density map).
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from human.validation.schemas import MetricSet

# Small constant to guard against log(0) and division by zero.
_EPS = 1e-10


# ---------------------------------------------------------------------------
# Location-based metrics (use binary fixation points)
# ---------------------------------------------------------------------------


def auc_judd(
    saliency_map: NDArray[np.float32],
    fixation_points: NDArray[np.bool_],
) -> float:
    """Area Under the ROC Curve (Judd variant).

    Positives are fixation locations; negatives are sampled uniformly
    from non-fixation locations (10x the number of fixations).

    Parameters
    ----------
    saliency_map:
        (H, W) predicted saliency values (any range).
    fixation_points:
        (H, W) boolean array where True marks fixation locations.

    Returns
    -------
    float
        AUC score in [0, 1].  Returns NaN if no fixations.
    """
    if not fixation_points.any():
        return float("nan")

    # Saliency values at fixation locations.
    pos_values = saliency_map[fixation_points]

    # Sample negatives from non-fixation locations.
    neg_mask = ~fixation_points
    neg_indices = np.where(neg_mask.ravel())[0]
    n_neg = min(len(neg_indices), len(pos_values) * 10)
    if n_neg == 0:
        return 1.0  # all pixels are fixations

    rng = np.random.default_rng(42)
    sampled = rng.choice(neg_indices, size=n_neg, replace=False)
    neg_values = saliency_map.ravel()[sampled]

    # Compute AUC by thresholding at each unique positive value.
    all_values = np.concatenate([pos_values, neg_values])
    thresholds = np.sort(np.unique(all_values))[::-1]

    tp_rates = []
    fp_rates = []
    n_pos = len(pos_values)
    n_neg_total = len(neg_values)

    for thresh in thresholds:
        tp = np.sum(pos_values >= thresh)
        fp = np.sum(neg_values >= thresh)
        tp_rates.append(tp / n_pos)
        fp_rates.append(fp / n_neg_total)

    # Add endpoints.
    tp_rates = [0.0] + tp_rates + [1.0]
    fp_rates = [0.0] + fp_rates + [1.0]

    # Trapezoidal integration.
    auc = float(np.trapezoid(tp_rates, fp_rates))
    return auc


def sauc(
    saliency_map: NDArray[np.float32],
    fixation_points: NDArray[np.bool_],
    other_fixation_points: NDArray[np.bool_],
) -> float:
    """Shuffled AUC -- corrects for center bias.

    Same as AUC-Judd but negatives are drawn from fixation locations
    of OTHER pages instead of uniform sampling.

    Parameters
    ----------
    saliency_map:
        (H, W) predicted saliency values.
    fixation_points:
        (H, W) boolean fixation map for this page.
    other_fixation_points:
        (H, W) boolean fixation map aggregated from other pages.

    Returns
    -------
    float
        sAUC score in [0, 1].  Returns NaN if no fixations.
    """
    if not fixation_points.any():
        return float("nan")

    pos_values = saliency_map[fixation_points]

    # Negatives: saliency values at other-page fixation locations.
    if not other_fixation_points.any():
        # Fall back to uniform if no other fixations are available.
        return auc_judd(saliency_map, fixation_points)

    neg_values = saliency_map[other_fixation_points]

    # Compute AUC.
    all_values = np.concatenate([pos_values, neg_values])
    thresholds = np.sort(np.unique(all_values))[::-1]

    tp_rates = []
    fp_rates = []
    n_pos = len(pos_values)
    n_neg = len(neg_values)

    for thresh in thresholds:
        tp = np.sum(pos_values >= thresh)
        fp = np.sum(neg_values >= thresh)
        tp_rates.append(tp / n_pos)
        fp_rates.append(fp / n_neg)

    tp_rates = [0.0] + tp_rates + [1.0]
    fp_rates = [0.0] + fp_rates + [1.0]

    return float(np.trapezoid(tp_rates, fp_rates))


def nss(
    saliency_map: NDArray[np.float32],
    fixation_points: NDArray[np.bool_],
) -> float:
    """Normalized Scanpath Saliency.

    Z-score the saliency map, then return the mean z-score
    at fixation locations.

    Returns NaN if no fixations or if the map has zero variance.
    """
    if not fixation_points.any():
        return float("nan")

    std = saliency_map.std()
    if std < _EPS:
        return 0.0

    z_map = (saliency_map - saliency_map.mean()) / std
    return float(z_map[fixation_points].mean())


# ---------------------------------------------------------------------------
# Distribution-based metrics (use density maps)
# ---------------------------------------------------------------------------


def cc(
    predicted_map: NDArray[np.float32],
    gt_density_map: NDArray[np.float32],
) -> float:
    """Pearson Correlation Coefficient between predicted and ground truth.

    Both maps are flattened before computing correlation.
    Returns NaN if either map has zero variance.
    """
    p = predicted_map.flatten().astype(np.float64)
    g = gt_density_map.flatten().astype(np.float64)

    p_std = p.std()
    g_std = g.std()

    if p_std < _EPS or g_std < _EPS:
        return float("nan")

    return float(np.corrcoef(p, g)[0, 1])


def sim(
    predicted_map: NDArray[np.float32],
    gt_density_map: NDArray[np.float32],
) -> float:
    """Similarity (histogram intersection).

    Normalize both maps to sum to 1, then compute
    sum(min(P, Q)) -- the overlap.
    """
    p = predicted_map.astype(np.float64)
    g = gt_density_map.astype(np.float64)

    p_sum = p.sum()
    g_sum = g.sum()

    if p_sum < _EPS or g_sum < _EPS:
        return 0.0

    p = p / p_sum
    g = g / g_sum

    return float(np.minimum(p, g).sum())


def kld(
    predicted_map: NDArray[np.float32],
    gt_density_map: NDArray[np.float32],
) -> float:
    """Kullback-Leibler Divergence: KL(Q || P).

    Q is the ground-truth density, P is the predicted density.
    Both are normalized to sum to 1 and epsilon-guarded.
    Lower is better; 0.0 means perfect match.
    """
    p = predicted_map.astype(np.float64)
    g = gt_density_map.astype(np.float64)

    p_sum = p.sum()
    g_sum = g.sum()

    if p_sum < _EPS or g_sum < _EPS:
        return float("inf")

    p = p / p_sum + _EPS
    g = g / g_sum + _EPS

    # Re-normalize after epsilon addition.
    p = p / p.sum()
    g = g / g.sum()

    return float(np.sum(g * np.log(g / p)))


# ---------------------------------------------------------------------------
# Convenience: compute all six metrics at once
# ---------------------------------------------------------------------------


def compute_all_metrics(
    saliency_map: NDArray[np.float32],
    fixation_points: NDArray[np.bool_],
    gt_density_map: NDArray[np.float32],
    other_fixation_points: NDArray[np.bool_] | None = None,
) -> MetricSet:
    """Compute all six saliency evaluation metrics.

    Parameters
    ----------
    saliency_map:
        (H, W) predicted saliency from Foveacast.
    fixation_points:
        (H, W) boolean map of fixation locations.
    gt_density_map:
        (H, W) smoothed ground-truth density (sums to 1).
    other_fixation_points:
        (H, W) fixation map from other pages for sAUC.
        If None, sAUC falls back to AUC-Judd behavior.
    """
    if other_fixation_points is None:
        other_fixation_points = np.zeros_like(fixation_points)

    return MetricSet(
        auc_judd=auc_judd(saliency_map, fixation_points),
        sauc=sauc(saliency_map, fixation_points, other_fixation_points),
        nss=nss(saliency_map, fixation_points),
        cc=cc(saliency_map, gt_density_map),
        sim=sim(saliency_map, gt_density_map),
        kld=kld(saliency_map, gt_density_map),
    )
