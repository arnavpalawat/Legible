"""Tests for heuristic feature computation."""

from __future__ import annotations

import pytest

from human.capture.heuristics import (
    bbox_area_percentile,
    compute_heuristic_features,
    has_cta_keyword,
    href_matches_purchase_url,
    is_above_fold,
    is_button_tag,
    section_has_pricing,
)
from human.capture.models import (
    BoundingBox,
    D1SectionAnalysis,
    InteractiveElement,
)


def _el(
    tag: str = "a",
    text: str = "",
    href: str | None = None,
    x: float = 100,
    y: float = 100,
    width: float = 100,
    height: float = 40,
    section_idx: int | None = 0,
) -> InteractiveElement:
    return InteractiveElement(
        tag=tag,
        text=text,
        href=href,
        bbox=BoundingBox(x=x, y=y, width=width, height=height),
        section_idx=section_idx,
    )


# ---------------------------------------------------------------------------
# has_cta_keyword
# ---------------------------------------------------------------------------

def test_cta_keyword_match_positive():
    assert has_cta_keyword(_el(text="Buy Now")) == 1.0


def test_cta_keyword_match_case_insensitive():
    assert has_cta_keyword(_el(text="ADD TO CART")) == 1.0


def test_cta_keyword_match_negative():
    assert has_cta_keyword(_el(text="Learn More")) == 0.0


# ---------------------------------------------------------------------------
# is_button_tag
# ---------------------------------------------------------------------------

def test_button_tag_positive():
    assert is_button_tag(_el(tag="button")) == 1.0


def test_input_tag_positive():
    assert is_button_tag(_el(tag="input")) == 1.0


def test_anchor_tag_negative():
    assert is_button_tag(_el(tag="a")) == 0.0


# ---------------------------------------------------------------------------
# bbox_area_percentile
# ---------------------------------------------------------------------------

def test_bbox_area_percentile_largest():
    small = _el(width=50, height=20)
    medium = _el(width=100, height=40)
    large = _el(width=200, height=80)
    all_els = [small, medium, large]
    result = bbox_area_percentile(large, all_els)
    assert result == pytest.approx(1.0)


def test_bbox_area_percentile_smallest():
    small = _el(width=50, height=20)
    medium = _el(width=100, height=40)
    large = _el(width=200, height=80)
    all_els = [small, medium, large]
    result = bbox_area_percentile(small, all_els)
    assert result == pytest.approx(0.0)


def test_bbox_area_percentile_single_element():
    el = _el(width=100, height=40)
    assert bbox_area_percentile(el, [el]) == 0.5


# ---------------------------------------------------------------------------
# is_above_fold
# ---------------------------------------------------------------------------

def test_above_fold_boundary_above():
    el = _el(y=799)
    assert is_above_fold(el, viewport_height=800) == 1.0


def test_above_fold_boundary_below():
    el = _el(y=801)
    assert is_above_fold(el, viewport_height=800) == 0.0


def test_above_fold_at_boundary():
    el = _el(y=800)
    assert is_above_fold(el, viewport_height=800) == 0.0


# ---------------------------------------------------------------------------
# href_matches_purchase_url
# ---------------------------------------------------------------------------

def test_href_checkout_matches():
    el = _el(href="/checkout/abc")
    assert href_matches_purchase_url(el) == 1.0


def test_href_plans_matches():
    el = _el(href="/plans/pro")
    assert href_matches_purchase_url(el) == 1.0


def test_href_subscribe_matches():
    el = _el(href="/subscribe?plan=annual")
    assert href_matches_purchase_url(el) == 1.0


def test_href_cart_matches():
    el = _el(href="/cart/")
    assert href_matches_purchase_url(el) == 1.0


def test_href_buy_matches():
    el = _el(href="/buy")
    assert href_matches_purchase_url(el) == 1.0


def test_href_blog_no_match():
    el = _el(href="/blog/abc")
    assert href_matches_purchase_url(el) == 0.0


def test_href_none_no_match():
    el = _el(href=None)
    assert href_matches_purchase_url(el) == 0.0


# ---------------------------------------------------------------------------
# section_has_pricing
# ---------------------------------------------------------------------------

def test_section_has_pricing_true():
    el = _el(section_idx=1)
    analyses = [
        D1SectionAnalysis(section_idx=0, has_pricing=False),
        D1SectionAnalysis(section_idx=1, has_pricing=True),
    ]
    assert section_has_pricing(el, analyses) == 1.0


def test_section_has_pricing_false():
    el = _el(section_idx=0)
    analyses = [D1SectionAnalysis(section_idx=0, has_pricing=False)]
    assert section_has_pricing(el, analyses) == 0.0


def test_section_has_pricing_no_section():
    el = _el(section_idx=None)
    assert section_has_pricing(el, []) == 0.0


def test_section_has_pricing_missing_analysis():
    el = _el(section_idx=5)
    analyses = [D1SectionAnalysis(section_idx=0, has_pricing=True)]
    assert section_has_pricing(el, analyses) == 0.0


# ---------------------------------------------------------------------------
# compute_heuristic_features
# ---------------------------------------------------------------------------

def test_compute_heuristic_features_returns_all_keys():
    el = _el(tag="button", text="Buy Now", href="/checkout")
    features = compute_heuristic_features(el, [el], [])
    expected_keys = {
        "has_cta_keyword",
        "is_button_tag",
        "bbox_area_percentile",
        "is_above_fold",
        "section_has_pricing",
        "href_matches_purchase_url",
    }
    assert set(features.keys()) == expected_keys


def test_compute_heuristic_features_values_in_range():
    el = _el(tag="button", text="Buy Now", href="/checkout")
    features = compute_heuristic_features(el, [el], [])
    for value in features.values():
        assert 0.0 <= value <= 1.0
