"""Tests for the ensemble classification module."""

from __future__ import annotations

import pytest

from human.capture.ensemble import (
    _WEIGHTS,
    apply_confidence_thresholding,
    classify_with_ensemble,
    ensemble_score,
)
from human.capture.models import (
    BoundingBox,
    D1SectionAnalysis,
    InteractiveElement,
)


def _el(
    source: str = "d1_classified",
    importance_prob: float = 0.5,
    conversion_score: float = 3.0,
    tag: str = "a",
    text: str = "Click",
    href: str | None = None,
    x: float = 100,
    y: float = 100,
    section_idx: int | None = 0,
) -> InteractiveElement:
    return InteractiveElement(
        tag=tag,
        text=text,
        href=href,
        bbox=BoundingBox(x=x, y=y, width=100, height=40),
        section_idx=section_idx,
        source=source,
        importance_prob=importance_prob,
        conversion_score=conversion_score,
    )


# ---------------------------------------------------------------------------
# Weight validation
# ---------------------------------------------------------------------------

def test_weights_sum_to_one():
    assert sum(_WEIGHTS.values()) == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# ensemble_score
# ---------------------------------------------------------------------------

def test_ensemble_score_all_zeros():
    features = {k: 0.0 for k in _WEIGHTS if k != "d1_importance_prob"}
    result = ensemble_score(0.0, features)
    assert result == pytest.approx(0.0)


def test_ensemble_score_all_ones():
    features = {k: 1.0 for k in _WEIGHTS if k != "d1_importance_prob"}
    result = ensemble_score(1.0, features)
    assert result == pytest.approx(1.0)


def test_ensemble_score_clamped_low():
    """Even with negative-ish inputs, result stays >= 0.0."""
    features = {k: 0.0 for k in _WEIGHTS if k != "d1_importance_prob"}
    result = ensemble_score(-0.5, features)
    assert result == 0.0


def test_ensemble_score_clamped_high():
    """Even with extreme inputs, result stays <= 1.0."""
    features = {k: 10.0 for k in _WEIGHTS if k != "d1_importance_prob"}
    result = ensemble_score(5.0, features)
    assert result == 1.0


def test_ensemble_score_mixed():
    features = {
        "has_cta_keyword": 1.0,
        "is_button_tag": 1.0,
        "bbox_area_percentile": 0.5,
        "is_above_fold": 1.0,
        "section_has_pricing": 0.0,
        "href_matches_purchase_url": 0.0,
    }
    expected = (
        0.50 * 0.6  # d1_importance_prob
        + 0.15 * 1.0  # has_cta_keyword
        + 0.05 * 1.0  # is_button_tag
        + 0.05 * 0.5  # bbox_area_percentile
        + 0.05 * 1.0  # is_above_fold
        + 0.10 * 0.0  # section_has_pricing
        + 0.10 * 0.0  # href_matches_purchase_url
    )
    result = ensemble_score(0.6, features)
    assert result == pytest.approx(expected)


# ---------------------------------------------------------------------------
# apply_confidence_thresholding
# ---------------------------------------------------------------------------

def test_high_confidence_trusts_model():
    """d1_prob >= 0.8 -> return d1_prob regardless of ensemble."""
    assert apply_confidence_thresholding(0.95, 0.5) == 0.95


def test_high_confidence_at_boundary():
    assert apply_confidence_thresholding(0.8, 0.5) == 0.8


def test_low_confidence_trusts_model():
    """d1_prob < 0.3 -> return d1_prob regardless of ensemble."""
    assert apply_confidence_thresholding(0.1, 0.5) == 0.1


def test_low_confidence_at_boundary():
    """d1_prob = 0.3 -> uncertain zone, use ensemble."""
    assert apply_confidence_thresholding(0.3, 0.7) == 0.7


def test_uncertain_uses_ensemble():
    """0.3 <= d1_prob < 0.8 -> return ensemble_prob."""
    assert apply_confidence_thresholding(0.55, 0.72) == 0.72


# ---------------------------------------------------------------------------
# classify_with_ensemble (integration)
# ---------------------------------------------------------------------------

def test_whop_funnel_skipped():
    el = _el(source="whop_funnel", importance_prob=1.0, conversion_score=5.0)
    result = classify_with_ensemble([el], [])
    assert result[0].source == "whop_funnel"
    assert result[0].importance_prob == 1.0


def test_detected_skipped():
    el = _el(source="detected", importance_prob=0.0)
    result = classify_with_ensemble([el], [])
    assert result[0].source == "detected"
    assert result[0].importance_prob == 0.0


def test_d1_classified_gets_ensembled():
    el = _el(
        source="d1_classified",
        importance_prob=0.5,
        tag="button",
        text="Buy Now",
        href="/checkout",
    )
    result = classify_with_ensemble([el], [])
    assert result[0].source == "d1_ensemble"
    # importance_prob should be ensemble output since d1_prob=0.5 is in uncertain zone.
    assert 0.0 <= result[0].importance_prob <= 1.0


def test_d1_decision_gets_ensembled():
    el = _el(
        source="d1_decision",
        importance_prob=0.6,
        tag="a",
        text="Subscribe",
        href="/subscribe",
    )
    result = classify_with_ensemble([el], [])
    assert result[0].source == "d1_ensemble"


def test_high_confidence_preserved_through_ensemble():
    """An element with d1_prob=0.95 should keep that value after ensemble."""
    el = _el(source="d1_decision", importance_prob=0.95)
    result = classify_with_ensemble([el], [])
    assert result[0].importance_prob == 0.95
    assert result[0].source == "d1_ensemble"


def test_low_confidence_preserved_through_ensemble():
    """An element with d1_prob=0.1 should keep that value after ensemble."""
    el = _el(source="d1_classified", importance_prob=0.1)
    result = classify_with_ensemble([el], [])
    assert result[0].importance_prob == 0.1
    assert result[0].source == "d1_ensemble"


def test_multiple_elements_mixed_sources():
    """Mix of sources: only d1-classified/decision elements get ensembled."""
    elements = [
        _el(source="whop_funnel", importance_prob=1.0),
        _el(source="d1_classified", importance_prob=0.5),
        _el(source="detected", importance_prob=0.0),
        _el(source="d1_decision", importance_prob=0.6),
    ]
    result = classify_with_ensemble(elements, [])
    assert result[0].source == "whop_funnel"
    assert result[1].source == "d1_ensemble"
    assert result[2].source == "detected"
    assert result[3].source == "d1_ensemble"
