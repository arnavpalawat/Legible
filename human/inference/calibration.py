"""Post-inference calibration for Foveacast saliency heatmaps.

Transforms raw saliency values into better-calibrated fixation probability
estimates using temperature scaling or Platt scaling.  Ships with identity
defaults (T=1.0) so calibration is a no-op until real parameters are fitted
from ground-truth fixation data (e.g. BubbleView study).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np
from numpy.typing import NDArray

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Numerical helpers
# ---------------------------------------------------------------------------

_EPS = 1e-7  # clamp to avoid log(0) / division by zero


def _logit(p: NDArray[np.float32]) -> NDArray[np.float32]:
    """Inverse sigmoid (logit), clamped to avoid infinities."""
    p = np.clip(p, _EPS, 1.0 - _EPS)
    return np.log(p / (1.0 - p)).astype(np.float32)


def _sigmoid(x: NDArray[np.float32]) -> NDArray[np.float32]:
    """Numerically stable sigmoid."""
    return (1.0 / (1.0 + np.exp(-x))).astype(np.float32)


# ---------------------------------------------------------------------------
# CalibrationParams
# ---------------------------------------------------------------------------

@dataclass
class CalibrationParams:
    """Parameters for one calibration method."""

    method: Literal["temperature", "platt"] = "temperature"
    temperature: float = 1.0
    platt_a: float = 1.0
    platt_b: float = 0.0


# ---------------------------------------------------------------------------
# Core transforms
# ---------------------------------------------------------------------------

def apply_temperature(
    hmap: NDArray[np.float32],
    T: float,
) -> NDArray[np.float32]:
    """Apply temperature scaling: sigmoid(logit(hmap) / T).

    When T=1.0 this is the identity transform (up to floating-point noise).
    T<1 sharpens the distribution; T>1 softens it.
    """
    if T <= 0:
        raise ValueError(f"Temperature must be positive, got {T}")
    return _sigmoid(_logit(hmap) / T)


def apply_platt(
    hmap: NDArray[np.float32],
    a: float,
    b: float,
) -> NDArray[np.float32]:
    """Apply Platt scaling: sigmoid(a * logit(hmap) + b).

    When a=1/T and b=0 this reduces to temperature scaling with T.
    """
    return _sigmoid(a * _logit(hmap) + b)


def calibrate_heatmap(
    hmap: NDArray[np.float32],
    params: CalibrationParams,
) -> NDArray[np.float32]:
    """Dispatch calibration based on params.method."""
    if params.method == "temperature":
        return apply_temperature(hmap, params.temperature)
    elif params.method == "platt":
        return apply_platt(hmap, params.platt_a, params.platt_b)
    else:
        raise ValueError(f"Unknown calibration method: {params.method!r}")


# ---------------------------------------------------------------------------
# Parameter loading
# ---------------------------------------------------------------------------

_PARAMS_PATH = Path(__file__).parent / "calibration_params.json"


def load_params() -> dict[str, CalibrationParams]:
    """Load per-window calibration params from JSON.

    Returns a dict mapping time-window keys (``"1s"``, ``"3s"``, ``"7s"``)
    to :class:`CalibrationParams`.  Falls back to identity defaults
    (T=1.0) if the JSON file is missing or malformed.
    """
    defaults = {
        w: CalibrationParams() for w in ("1s", "3s", "7s")
    }
    if not _PARAMS_PATH.exists():
        logger.warning("Calibration params file not found at %s; using defaults.", _PARAMS_PATH)
        return defaults

    try:
        raw = json.loads(_PARAMS_PATH.read_text())
        result: dict[str, CalibrationParams] = {}
        for window, entry in raw.items():
            result[window] = CalibrationParams(
                method=entry.get("method", "temperature"),
                temperature=float(entry.get("temperature", 1.0)),
                platt_a=float(entry.get("platt_a", 1.0)),
                platt_b=float(entry.get("platt_b", 0.0)),
            )
        # Backfill any missing windows with defaults.
        for w in ("1s", "3s", "7s"):
            if w not in result:
                result[w] = CalibrationParams()
        return result
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        logger.warning("Failed to parse calibration params (%s); using defaults.", exc)
        return defaults


# ---------------------------------------------------------------------------
# Reliability diagram (diagnostics)
# ---------------------------------------------------------------------------

def reliability_diagram(
    predicted: NDArray[np.float32],
    observed: NDArray[np.float32],
    n_bins: int = 15,
) -> dict:
    """Compute a reliability diagram and Expected Calibration Error (ECE).

    Parameters
    ----------
    predicted:
        Predicted probabilities, shape (N,) in [0, 1].
    observed:
        Binary ground-truth labels, shape (N,) in {0, 1}.
    n_bins:
        Number of equal-width bins.

    Returns
    -------
    dict with keys:
        bin_edges: (n_bins+1,) array of bin boundaries
        bin_means: (n_bins,) mean predicted prob per bin
        bin_true_freqs: (n_bins,) observed frequency per bin
        bin_counts: (n_bins,) number of samples per bin
        ece: float, expected calibration error
    """
    predicted = np.asarray(predicted, dtype=np.float64).ravel()
    observed = np.asarray(observed, dtype=np.float64).ravel()

    bin_edges = np.linspace(0.0, 1.0, n_bins + 1)
    bin_means = np.zeros(n_bins, dtype=np.float64)
    bin_true_freqs = np.zeros(n_bins, dtype=np.float64)
    bin_counts = np.zeros(n_bins, dtype=np.int64)

    indices = np.digitize(predicted, bin_edges[1:-1])  # 0..n_bins-1

    for i in range(n_bins):
        mask = indices == i
        count = int(mask.sum())
        bin_counts[i] = count
        if count > 0:
            bin_means[i] = predicted[mask].mean()
            bin_true_freqs[i] = observed[mask].mean()

    # ECE: weighted average of |bin_mean - bin_true_freq|
    total = predicted.shape[0]
    if total > 0:
        ece = float(np.sum(bin_counts * np.abs(bin_means - bin_true_freqs)) / total)
    else:
        ece = 0.0

    return {
        "bin_edges": bin_edges,
        "bin_means": bin_means,
        "bin_true_freqs": bin_true_freqs,
        "bin_counts": bin_counts,
        "ece": ece,
    }


# ---------------------------------------------------------------------------
# Temperature fitting
# ---------------------------------------------------------------------------

def fit_temperature(
    predicted: NDArray[np.float32],
    observed: NDArray[np.float32],
    t_min: float = 0.1,
    t_max: float = 10.0,
    n_steps: int = 200,
) -> float:
    """Grid search for optimal temperature T minimizing ECE.

    Parameters
    ----------
    predicted:
        Raw model probabilities, shape (N,).
    observed:
        Binary ground-truth labels, shape (N,).
    t_min, t_max:
        Search range for temperature.
    n_steps:
        Number of grid points.

    Returns
    -------
    Optimal temperature value.
    """
    best_t = 1.0
    best_ece = float("inf")

    for T in np.linspace(t_min, t_max, n_steps):
        calibrated = apply_temperature(
            np.asarray(predicted, dtype=np.float32), float(T)
        )
        diag = reliability_diagram(calibrated, observed)
        if diag["ece"] < best_ece:
            best_ece = diag["ece"]
            best_t = float(T)

    logger.info("fit_temperature: best T=%.4f, ECE=%.6f", best_t, best_ece)
    return best_t
