"""Ensemble classification: combine d1 model output with heuristic features.

Implements a weighted combination of the d1 calibrated probability and
heuristic signals, plus three-tier confidence thresholding:

- d1_prob >= 0.8  ->  trust the model (high confidence positive)
- d1_prob <  0.3  ->  trust the model (high confidence negative)
- 0.3 <= d1_prob < 0.8  ->  use weighted ensemble (uncertain zone)

Elements processed through the ensemble get ``source = "d1_ensemble"``.
Elements tagged ``"whop_funnel"`` or ``"detected"`` are skipped.
"""

from __future__ import annotations

import logging
from copy import deepcopy

from human.capture.heuristics import compute_heuristic_features
from human.capture.models import D1SectionAnalysis, InteractiveElement

logger = logging.getLogger(__name__)

# Hand-tuned initial weights.  These will be replaced by logistic
# regression weights once a labeled dataset of 500+ elements exists.
_WEIGHTS: dict[str, float] = {
    "d1_importance_prob": 0.50,
    "has_cta_keyword": 0.15,
    "is_button_tag": 0.05,
    "bbox_area_percentile": 0.05,
    "is_above_fold": 0.05,
    "section_has_pricing": 0.10,
    "href_matches_purchase_url": 0.10,
}

# Confidence thresholds for the three-tier logic.
_HIGH_CONFIDENCE_THRESHOLD = 0.8
_LOW_CONFIDENCE_THRESHOLD = 0.3


def ensemble_score(d1_prob: float, heuristic_features: dict[str, float]) -> float:
    """Compute the weighted combination of d1 probability and heuristics.

    Returns a float clamped to [0.0, 1.0].
    """
    total = _WEIGHTS["d1_importance_prob"] * d1_prob
    for feature_name, weight in _WEIGHTS.items():
        if feature_name == "d1_importance_prob":
            continue
        value = heuristic_features.get(feature_name, 0.0)
        total += weight * value
    return max(0.0, min(1.0, total))


def apply_confidence_thresholding(
    d1_prob: float,
    ensemble_prob: float,
) -> float:
    """Apply three-tier confidence thresholding.

    - d1_prob >= 0.8: trust the model (return d1_prob).
    - d1_prob <  0.3: trust the model in the negative (return d1_prob).
    - 0.3 <= d1_prob < 0.8: return ensemble_prob.
    """
    if d1_prob >= _HIGH_CONFIDENCE_THRESHOLD:
        return d1_prob
    if d1_prob < _LOW_CONFIDENCE_THRESHOLD:
        return d1_prob
    return ensemble_prob


def classify_with_ensemble(
    elements: list[InteractiveElement],
    d1_analyses: list[D1SectionAnalysis],
) -> list[InteractiveElement]:
    """Apply heuristic ensemble to d1-classified elements.

    Elements tagged ``"whop_funnel"`` or ``"detected"`` pass through
    unchanged.  Elements with ``source`` in ``("d1_classified",
    "d1_decision")`` are processed through the ensemble and get
    ``source = "d1_ensemble"``.

    This is a synchronous function (no API calls).
    """
    result: list[InteractiveElement] = []

    for el in elements:
        el = deepcopy(el)

        if el.source not in ("d1_classified", "d1_decision"):
            result.append(el)
            continue

        d1_prob = el.importance_prob
        features = compute_heuristic_features(el, elements, d1_analyses)
        ens_prob = ensemble_score(d1_prob, features)
        final_prob = apply_confidence_thresholding(d1_prob, ens_prob)

        el.importance_prob = final_prob
        el.source = "d1_ensemble"
        result.append(el)

    ensembled = sum(1 for e in result if e.source == "d1_ensemble")
    logger.info("Ensemble processed %d elements.", ensembled)
    return result
