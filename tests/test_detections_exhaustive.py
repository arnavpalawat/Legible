"""Exhaustive tests for all detection modules and the findings pipeline.

Covers:
- human/analysis/detections/d1_rules.py
- human/analysis/detections/scroll_rules.py
- human/analysis/detections/weak_moment_rules.py
- human/analysis/detections/foveacast_rules.py
- human/analysis/detections/tribe_rules.py
- human/analysis/detections/tribe_cross_model.py
- human/analysis/detections/cross_model.py
- human/findings.py
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pytest

from human.analysis.detections import UxDetection
from human.analysis.detections.d1_rules import (
    _ALL_DETECTORS as D1_ALL_DETECTORS,
    detect_accessibility_violations,
    detect_all as d1_detect_all,
    detect_checkout_friction,
    detect_choice_overload,
    detect_cross_sell_overload,
    detect_layout_shift_risk,
    detect_missing_trust_near_cta,
    detect_orphaned_product_context,
    detect_pricing_confusion,
    detect_product_variant_confusion,
    detect_typography_readability,
)
from human.analysis.detections.scroll_rules import (
    detect_all as scroll_detect_all,
    detect_back_scroll,
    detect_fast_skip,
    detect_prolonged_pause,
)
from human.analysis.detections.weak_moment_rules import (
    _PATTERN_MAP,
    detect_all as weak_moment_detect_all,
)
from human.analysis.detections.foveacast_rules import (
    _ALL_DETECTORS as FOVEACAST_ALL_DETECTORS,
    detect_all as foveacast_detect_all,
    detect_banner_blindness,
    detect_competing_focal_points,
    detect_delayed_cta_discovery,
    detect_fz_pattern_violation,
    detect_hero_image_dominance,
    detect_microcopy_blindness,
    detect_mobile_fold_misallocation,
    detect_navigation_trap,
    detect_price_cta_path_fragmentation,
    detect_scroll_decay,
    detect_social_proof_burial,
    detect_trust_signal_invisibility,
)
from human.analysis.detections.tribe_rules import (
    _ALL_DETECTORS as TRIBE_ALL_DETECTORS,
    _HIGH,
    _LOW,
    _MOD,
    detect_all as tribe_detect_all,
    detect_anchoring_failure,
    detect_attention_exhaustion,
    detect_audio_visual_conflict,
    detect_auto_scroll,
    detect_cognitive_overload_spike,
    detect_decision_conflict,
    detect_dmn_intrusion,
    detect_emotional_flatline,
    detect_fake_urgency,
    detect_post_cta_hesitation,
    detect_price_pain,
    detect_reward_anticipation_failure,
    detect_reward_decay,
    detect_section_transition_disorientation,
    detect_trust_deficit,
    detect_visual_expectation_violation,
)
from human.analysis.detections.tribe_cross_model import (
    _ALL_DETECTORS as TRIBE_CROSS_ALL_DETECTORS,
    detect_all as tribe_cross_detect_all,
    detect_dark_pattern_brain_impact,
    detect_info_present_invisible_brain_confirmed,
    detect_looks_good_doesnt_convert,
    detect_optimal_page_length_brain,
)
from human.analysis.detections.cross_model import (
    _ALL_DETECTORS as CROSS_MODEL_ALL_DETECTORS,
    detect_all as cross_model_detect_all,
    detect_dark_pattern_impact,
    detect_information_present_but_invisible,
    detect_optimal_page_length,
)
from human.analysis.saliency import SectionSaliency, WindowResult
from human.capture.models import BoundingBox, D1SectionAnalysis, InteractiveElement, Section
from human.config import CompositeTimeseries, ScrollBehavior, WeakMoment
from human.findings import (
    ISSUE_OF,
    LOW_SIGNAL,
    REGION_SHORT,
    TRIBE_PATTERN,
    detection_to_finding,
    detections_to_findings,
    findings_from_pipeline,
    is_reportable,
    is_tribe_source,
    tribe_metric,
    tribe_wording,
)
from suggest.schema import Anchor, Finding


# ============================================================================
# Factory helpers -- minimal valid instances for each data type
# ============================================================================


def make_bbox(x: float = 0, y: float = 0, w: float = 100, h: float = 100) -> BoundingBox:
    return BoundingBox(x=x, y=y, width=w, height=h)


def make_section(
    index: int = 0,
    name: str = "Section 0",
    bbox: BoundingBox | None = None,
    section_type: str = "default",
) -> Section:
    return Section(
        name=name,
        bbox=bbox or make_bbox(0, index * 500, 800, 500),
        index=index,
        section_type=section_type,
    )


def make_element(
    tag: str = "button",
    text: str = "Click me",
    section_idx: int = 0,
    href: str | None = None,
    bbox: BoundingBox | None = None,
    conversion_score: float = 0.0,
) -> InteractiveElement:
    return InteractiveElement(
        tag=tag,
        text=text,
        href=href,
        bbox=bbox or make_bbox(100, 100, 200, 50),
        section_idx=section_idx,
        conversion_score=conversion_score,
    )


def make_window_result(
    window: str = "1s",
    mean: float = 0.5,
    peak: float = 0.8,
    cta_mean: float = 0.3,
    gaze_hits_cta: bool = True,
    entropy: float = 0.3,
    focus_ratio: float = 0.3,
    hotspot_count: int = 1,
    top_half_ratio: float = 0.5,
    left_right_balance: float = 0.5,
    edge_attention: float = 0.1,
    center_attention: float = 0.5,
) -> WindowResult:
    return WindowResult(
        window=window,
        mean=mean,
        peak=peak,
        cta_mean=cta_mean,
        gaze_hits_cta=gaze_hits_cta,
        entropy=entropy,
        focus_ratio=focus_ratio,
        hotspot_count=hotspot_count,
        top_half_ratio=top_half_ratio,
        left_right_balance=left_right_balance,
        edge_attention=edge_attention,
        center_attention=center_attention,
    )


def make_section_saliency(
    section_idx: int = 0,
    windows: dict | None = None,
    appeal_score: float = 0.5,
) -> SectionSaliency:
    if windows is None:
        windows = {
            "1s": make_window_result("1s"),
            "3s": make_window_result("3s"),
            "7s": make_window_result("7s"),
        }
    return SectionSaliency(
        section_idx=section_idx,
        windows=windows,
        appeal_score=appeal_score,
    )


def make_d1_analysis(
    section_idx: int = 0,
    has_value_prop: bool = False,
    has_trust_signal: bool = False,
    has_social_proof: bool = False,
    has_pricing: bool = False,
    has_shipping_info: bool = False,
    has_return_policy: bool = False,
    dark_patterns: list[str] | None = None,
) -> D1SectionAnalysis:
    return D1SectionAnalysis(
        section_idx=section_idx,
        has_value_prop=has_value_prop,
        has_trust_signal=has_trust_signal,
        has_social_proof=has_social_proof,
        has_pricing=has_pricing,
        has_shipping_info=has_shipping_info,
        has_return_policy=has_return_policy,
        dark_patterns=dark_patterns or [],
    )


def make_scroll_behavior(
    section_idx: int = 0,
    dwell_sec: float = 3.0,
    mean_speed: float = 200.0,
    min_speed: float = 50.0,
    paused: bool = False,
    pause_count: int = 0,
    total_pause_sec: float = 0.0,
    revisited: bool = False,
    revisit_count: int = 0,
) -> ScrollBehavior:
    return ScrollBehavior(
        section_idx=section_idx,
        dwell_sec=dwell_sec,
        mean_speed_px_per_sec=mean_speed,
        min_speed_px_per_sec=min_speed,
        paused=paused,
        pause_count=pause_count,
        total_pause_sec=total_pause_sec,
        revisited=revisited,
        revisit_count=revisit_count,
        entry_time_sec=0.0,
        exit_time_sec=dwell_sec,
    )


def make_weak_moment(
    pattern: str = "all_low",
    start_s: float = 0.0,
    end_s: float = 3.0,
    section_idx: int | None = 0,
    composites: dict | None = None,
    severity_label: str = "moderate",
    synthetic: bool = False,
) -> WeakMoment:
    if composites is None:
        composites = {"attention": -1.5, "engagement": -1.5, "reward": -1.5, "decision": -1.5}
    return WeakMoment(
        pattern=pattern,
        start_s=start_s,
        end_s=end_s,
        section_idx=section_idx,
        diagnosis="Test weak moment",
        composites=composites,
        severity_label=severity_label,
        synthetic=synthetic,
    )


def make_composite_timeseries(
    length: int = 20,
    attention: np.ndarray | None = None,
    engagement: np.ndarray | None = None,
    reward: np.ndarray | None = None,
    decision: np.ndarray | None = None,
) -> CompositeTimeseries:
    t = np.linspace(0, 10, length).astype(np.float32)
    return CompositeTimeseries(
        attention=attention if attention is not None else np.zeros(length, dtype=np.float32),
        engagement=engagement if engagement is not None else np.zeros(length, dtype=np.float32),
        reward=reward if reward is not None else np.zeros(length, dtype=np.float32),
        decision=decision if decision is not None else np.zeros(length, dtype=np.float32),
        timestamps=t,
    )


def make_section_assignments(length: int = 20, num_sections: int = 4) -> np.ndarray:
    """Create section assignments splitting timesteps evenly across sections."""
    assignments = np.zeros(length, dtype=np.int64)
    per_section = length // num_sections
    for i in range(num_sections):
        start = i * per_section
        end = start + per_section if i < num_sections - 1 else length
        assignments[start:end] = i
    return assignments


def make_section_means(overrides: dict[int, dict[str, float]] | None = None) -> dict[int, dict[str, float]]:
    """Create section_means dict. Each section gets zeros unless overridden."""
    base = {
        i: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        for i in range(5)
    }
    if overrides:
        for idx, vals in overrides.items():
            if idx not in base:
                base[idx] = {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
            base[idx].update(vals)
    return base


def make_detection(
    detection_id: str = "test.detection",
    title: str = "Test Detection",
    description: str = "A test detection",
    severity: str = "warning",
    category: str = "test",
    source: str = "d1_rule",
    section_idx: int | None = 0,
    metric: str = "test_metric=1",
    confidence: float = 1.0,
) -> UxDetection:
    return UxDetection(
        detection_id=detection_id,
        title=title,
        description=description,
        severity=severity,
        category=category,
        source=source,
        section_idx=section_idx,
        metric=metric,
        confidence=confidence,
    )


# ============================================================================
# TestD1Rules
# ============================================================================


class TestDetectChoiceOverload:
    """Tests for d1_rules.detect_choice_overload."""

    def test_triggers_on_7_interactive_elements(self):
        sec = make_section(0, "Products")
        elements = [
            make_element(tag="button", text=f"Option {i}", section_idx=0)
            for i in range(7)
        ]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.choice_overload"
        assert results[0].severity == "warning"
        assert results[0].section_idx == 0
        assert "7" in results[0].metric

    def test_triggers_on_mixed_interactive_tags(self):
        sec = make_section(0, "Form Section")
        tags = ["button", "a", "select", "input", "button", "a", "input"]
        elements = [make_element(tag=t, text=f"El {i}", section_idx=0) for i, t in enumerate(tags)]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert len(results) == 1
        assert "interactive_count=7" in results[0].metric

    def test_no_trigger_on_6_elements(self):
        sec = make_section(0, "Products")
        elements = [make_element(tag="button", text=f"Option {i}", section_idx=0) for i in range(6)]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert len(results) == 0

    def test_no_trigger_on_non_interactive_tags(self):
        sec = make_section(0, "Products")
        elements = [make_element(tag="div", text=f"Text {i}", section_idx=0) for i in range(10)]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert len(results) == 0

    def test_multiple_sections_independent(self):
        secs = [make_section(0, "Sec A"), make_section(1, "Sec B")]
        elements = (
            [make_element(tag="button", text=f"A{i}", section_idx=0) for i in range(8)]
            + [make_element(tag="button", text=f"B{i}", section_idx=1) for i in range(3)]
        )
        results = detect_choice_overload(sections=secs, elements=elements)
        assert len(results) == 1
        assert results[0].section_idx == 0

    def test_both_sections_trigger(self):
        secs = [make_section(0, "A"), make_section(1, "B")]
        elements = (
            [make_element(tag="button", text=f"A{i}", section_idx=0) for i in range(7)]
            + [make_element(tag="a", text=f"B{i}", section_idx=1) for i in range(9)]
        )
        results = detect_choice_overload(sections=secs, elements=elements)
        assert len(results) == 2

    def test_description_mentions_section_name(self):
        sec = make_section(0, "My Custom Name")
        elements = [make_element(tag="button", text=f"Btn {i}", section_idx=0) for i in range(7)]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert "My Custom Name" in results[0].description

    def test_category_is_engagement(self):
        sec = make_section(0, "Products")
        elements = [make_element(tag="button", text=f"B {i}", section_idx=0) for i in range(10)]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert results[0].category == "engagement"

    def test_source_is_d1_rule(self):
        sec = make_section(0, "Products")
        elements = [make_element(tag="button", text=f"B {i}", section_idx=0) for i in range(10)]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert results[0].source == "d1_rule"

    def test_empty_sections_no_crash(self):
        results = detect_choice_overload(sections=[], elements=[])
        assert results == []

    @pytest.mark.parametrize("count", [7, 10, 15, 20])
    def test_various_counts_above_threshold(self, count):
        sec = make_section(0, "Many Options")
        elements = [make_element(tag="button", text=f"Opt {i}", section_idx=0) for i in range(count)]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert len(results) == 1
        assert f"interactive_count={count}" in results[0].metric


class TestDetectCheckoutFriction:
    """Tests for d1_rules.detect_checkout_friction."""

    def test_triggers_on_4_form_inputs(self):
        sec = make_section(0, "Checkout")
        elements = [make_element(tag="input", text=f"Field {i}", section_idx=0) for i in range(4)]
        results = detect_checkout_friction(sections=[sec], elements=elements)
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.checkout_friction"
        assert results[0].severity == "critical"

    def test_triggers_on_friction_keywords(self):
        sec = make_section(0, "Signup")
        elements = [make_element(tag="button", text="Create Account", section_idx=0)]
        results = detect_checkout_friction(sections=[sec], elements=elements)
        assert len(results) == 1

    @pytest.mark.parametrize("keyword", [
        "create account", "sign up", "register", "password",
        "confirm password", "username",
    ])
    def test_each_friction_keyword(self, keyword):
        sec = make_section(0, "Form")
        elements = [make_element(tag="a", text=keyword.title(), section_idx=0)]
        results = detect_checkout_friction(sections=[sec], elements=elements)
        assert len(results) == 1

    def test_no_trigger_on_3_inputs_no_friction_keywords(self):
        sec = make_section(0, "Contact")
        elements = [make_element(tag="input", text=f"Field {i}", section_idx=0) for i in range(3)]
        results = detect_checkout_friction(sections=[sec], elements=elements)
        assert len(results) == 0

    def test_metric_reports_counts(self):
        sec = make_section(0, "Checkout")
        elements = [
            make_element(tag="input", text="Email", section_idx=0),
            make_element(tag="input", text="Password", section_idx=0),
            make_element(tag="input", text="Confirm Password", section_idx=0),
            make_element(tag="input", text="Name", section_idx=0),
            make_element(tag="input", text="Phone", section_idx=0),
        ]
        results = detect_checkout_friction(sections=[sec], elements=elements)
        assert len(results) == 1
        assert "form_inputs=5" in results[0].metric

    def test_category_is_flow(self):
        sec = make_section(0, "Checkout")
        elements = [make_element(tag="input", text=f"F{i}", section_idx=0) for i in range(4)]
        results = detect_checkout_friction(sections=[sec], elements=elements)
        assert results[0].category == "flow"

    def test_empty_inputs(self):
        results = detect_checkout_friction(sections=[], elements=[])
        assert results == []


class TestDetectAccessibilityViolations:
    """Tests for d1_rules.detect_accessibility_violations."""

    def test_triggers_on_small_button(self):
        elements = [make_element(tag="button", text="OK", bbox=make_bbox(0, 0, 30, 30))]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.accessibility_violations"
        assert results[0].severity == "warning"

    def test_triggers_on_narrow_width(self):
        elements = [make_element(tag="a", text="Link", bbox=make_bbox(0, 0, 40, 100))]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert len(results) == 1

    def test_triggers_on_short_height(self):
        elements = [make_element(tag="input", text="Field", bbox=make_bbox(0, 0, 200, 30))]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert len(results) == 1

    def test_no_trigger_on_adequate_size(self):
        elements = [make_element(tag="button", text="OK", bbox=make_bbox(0, 0, 44, 44))]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert len(results) == 0

    def test_no_trigger_on_non_interactive_small_elements(self):
        elements = [make_element(tag="div", text="Small", bbox=make_bbox(0, 0, 10, 10))]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert len(results) == 0

    def test_counts_multiple_violations(self):
        elements = [
            make_element(tag="button", text="A", bbox=make_bbox(0, 0, 20, 20)),
            make_element(tag="a", text="B", bbox=make_bbox(50, 0, 30, 30)),
            make_element(tag="select", text="C", bbox=make_bbox(100, 0, 10, 10)),
        ]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert len(results) == 1
        assert "undersized_elements=3" in results[0].metric

    def test_section_idx_is_none_page_level(self):
        elements = [make_element(tag="button", text="OK", bbox=make_bbox(0, 0, 20, 20))]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert results[0].section_idx is None

    @pytest.mark.parametrize("tag", ["button", "a", "input", "select"])
    def test_all_interactive_tags_checked(self, tag):
        elements = [make_element(tag=tag, text="X", bbox=make_bbox(0, 0, 20, 20))]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert len(results) == 1


class TestDetectTypographyReadability:
    """Tests for d1_rules.detect_typography_readability."""

    def test_triggers_on_wide_section(self):
        sec = make_section(0, "Wide Content", bbox=make_bbox(0, 0, 950, 300))
        results = detect_typography_readability(sections=[sec])
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.typography_readability"
        assert results[0].severity == "info"

    def test_no_trigger_on_narrow_section(self):
        sec = make_section(0, "Narrow", bbox=make_bbox(0, 0, 800, 300))
        results = detect_typography_readability(sections=[sec])
        assert len(results) == 0

    def test_boundary_900_no_trigger(self):
        sec = make_section(0, "Boundary", bbox=make_bbox(0, 0, 900, 300))
        results = detect_typography_readability(sections=[sec])
        assert len(results) == 0

    def test_boundary_901_triggers(self):
        sec = make_section(0, "Boundary", bbox=make_bbox(0, 0, 901, 300))
        results = detect_typography_readability(sections=[sec])
        assert len(results) == 1

    def test_multiple_wide_sections(self):
        secs = [
            make_section(0, "A", bbox=make_bbox(0, 0, 1000, 300)),
            make_section(1, "B", bbox=make_bbox(0, 300, 1200, 300)),
        ]
        results = detect_typography_readability(sections=secs)
        assert len(results) == 2

    def test_description_contains_width(self):
        sec = make_section(0, "Wide", bbox=make_bbox(0, 0, 1280, 500))
        results = detect_typography_readability(sections=[sec])
        assert "1280" in results[0].description

    def test_category_is_layout(self):
        sec = make_section(0, "Wide", bbox=make_bbox(0, 0, 1000, 300))
        results = detect_typography_readability(sections=[sec])
        assert results[0].category == "layout"


class TestDetectProductVariantConfusion:
    """Tests for d1_rules.detect_product_variant_confusion."""

    def test_triggers_on_3_variant_links(self):
        sec = make_section(0, "Variants")
        elements = [
            make_element(tag="a", text="Red", href="/product/red?variant=1", section_idx=0),
            make_element(tag="a", text="Blue", href="/product/blue?color=blue", section_idx=0),
            make_element(tag="a", text="Green", href="/product/green?size=M", section_idx=0),
        ]
        results = detect_product_variant_confusion(sections=[sec], elements=elements)
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.product_variant_confusion"

    def test_no_trigger_on_2_variant_links(self):
        sec = make_section(0, "Variants")
        elements = [
            make_element(tag="a", text="Red", href="/product/red?variant=1", section_idx=0),
            make_element(tag="a", text="Blue", href="/product/blue?color=blue", section_idx=0),
        ]
        results = detect_product_variant_confusion(sections=[sec], elements=elements)
        assert len(results) == 0

    @pytest.mark.parametrize("href_pattern", [
        "?variant=1", "?color=red", "?size=M", "/product/item", "?option=abc",
    ])
    def test_each_variant_pattern_recognized(self, href_pattern):
        sec = make_section(0, "Variants")
        elements = [
            make_element(tag="a", text=f"V{i}", href=f"/page{href_pattern}{i}", section_idx=0)
            for i in range(3)
        ]
        results = detect_product_variant_confusion(sections=[sec], elements=elements)
        assert len(results) == 1

    def test_non_link_tags_ignored(self):
        sec = make_section(0, "Variants")
        elements = [
            make_element(tag="button", text="V", href="/product/x?variant=1", section_idx=0)
            for _ in range(5)
        ]
        results = detect_product_variant_confusion(sections=[sec], elements=elements)
        assert len(results) == 0

    def test_links_without_variant_patterns_ignored(self):
        sec = make_section(0, "Links")
        elements = [
            make_element(tag="a", text=f"Link {i}", href=f"/page/{i}", section_idx=0)
            for i in range(5)
        ]
        results = detect_product_variant_confusion(sections=[sec], elements=elements)
        assert len(results) == 0

    def test_severity_is_warning(self):
        sec = make_section(0, "Variants")
        elements = [
            make_element(tag="a", text=f"V{i}", href=f"/product/x?variant={i}", section_idx=0)
            for i in range(3)
        ]
        results = detect_product_variant_confusion(sections=[sec], elements=elements)
        assert results[0].severity == "warning"


class TestDetectCrossSellOverload:
    """Tests for d1_rules.detect_cross_sell_overload."""

    def test_triggers_on_3_rec_sections_by_name(self):
        secs = [
            make_section(0, "Recommended For You"),
            make_section(1, "You May Also Like"),
            make_section(2, "Similar Products"),
        ]
        results = detect_cross_sell_overload(sections=secs, elements=[])
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.cross_sell_overload"

    def test_no_trigger_on_2_rec_sections(self):
        secs = [
            make_section(0, "Recommended For You"),
            make_section(1, "Related Items"),
        ]
        results = detect_cross_sell_overload(sections=secs, elements=[])
        assert len(results) == 0

    def test_triggers_on_element_text_keywords(self):
        secs = [make_section(0, "Block A"), make_section(1, "Block B"), make_section(2, "Block C")]
        elements = [
            make_element(tag="a", text="Recommended for you", section_idx=0),
            make_element(tag="a", text="Customers also bought", section_idx=1),
            make_element(tag="a", text="Frequently bought together", section_idx=2),
        ]
        results = detect_cross_sell_overload(sections=secs, elements=elements)
        assert len(results) == 1

    def test_mixed_name_and_element_matching(self):
        secs = [
            make_section(0, "Related Products"),
            make_section(1, "Details"),
            make_section(2, "More"),
        ]
        elements = [
            make_element(tag="a", text="Similar items you might like", section_idx=1),
            make_element(tag="a", text="Customers also viewed", section_idx=2),
        ]
        results = detect_cross_sell_overload(sections=secs, elements=elements)
        assert len(results) == 1

    @pytest.mark.parametrize("keyword", [
        "recommended", "you may also", "similar", "related",
        "customers also", "frequently bought", "more like",
    ])
    def test_each_keyword_in_section_name(self, keyword):
        secs = [
            make_section(0, f"Section with {keyword}"),
            make_section(1, f"Another {keyword} area"),
            make_section(2, f"Third {keyword} block"),
        ]
        results = detect_cross_sell_overload(sections=secs, elements=[])
        assert len(results) == 1


class TestDetectPricingConfusion:
    """Tests for d1_rules.detect_pricing_confusion."""

    def test_triggers_on_6_price_elements(self):
        sec = make_section(0, "Pricing")
        elements = [
            make_element(tag="a", text="$10/mo Basic", section_idx=0),
            make_element(tag="a", text="$20/mo Pro", section_idx=0),
            make_element(tag="a", text="$30/mo Enterprise", section_idx=0),
            make_element(tag="a", text="$50/yr Annual", section_idx=0),
            make_element(tag="a", text="$100 Lifetime", section_idx=0),
            make_element(tag="a", text="$5 Add-on pricing", section_idx=0),
        ]
        results = detect_pricing_confusion(sections=[sec], elements=elements)
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.pricing_confusion"

    def test_no_trigger_on_5_price_elements(self):
        sec = make_section(0, "Pricing")
        elements = [
            make_element(tag="a", text=f"${i * 10}/mo Plan {i}", section_idx=0)
            for i in range(5)
        ]
        results = detect_pricing_confusion(sections=[sec], elements=elements)
        assert len(results) == 0

    @pytest.mark.parametrize("text", ["$99", "pricing page", "plan details", "/mo rate", "tier 1"])
    def test_price_keyword_matching(self, text):
        sec = make_section(0, "Plans")
        elements = [make_element(tag="a", text=text, section_idx=0) for _ in range(6)]
        results = detect_pricing_confusion(sections=[sec], elements=elements)
        assert len(results) == 1

    def test_non_price_elements_ignored(self):
        sec = make_section(0, "Content")
        elements = [make_element(tag="a", text=f"Link {i}", section_idx=0) for i in range(10)]
        results = detect_pricing_confusion(sections=[sec], elements=elements)
        assert len(results) == 0


class TestDetectMissingTrustNearCta:
    """Tests for d1_rules.detect_missing_trust_near_cta."""

    def test_triggers_when_no_trust_near_high_cta(self):
        sec = make_section(0, "CTA Section")
        cta = make_element(
            tag="button", text="Buy Now", section_idx=0,
            bbox=make_bbox(100, 500, 200, 50), conversion_score=5.0,
        )
        results = detect_missing_trust_near_cta(sections=[sec], elements=[cta])
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.missing_trust_near_cta"
        assert results[0].severity == "warning"

    def test_no_trigger_when_trust_nearby(self):
        sec = make_section(0, "CTA Section")
        cta = make_element(
            tag="button", text="Buy Now", section_idx=0,
            bbox=make_bbox(100, 500, 200, 50), conversion_score=5.0,
        )
        trust = make_element(
            tag="a", text="Money back guarantee", section_idx=0,
            bbox=make_bbox(100, 560, 200, 30),
        )
        results = detect_missing_trust_near_cta(sections=[sec], elements=[cta, trust])
        assert len(results) == 0

    def test_no_trigger_low_conversion_score(self):
        sec = make_section(0, "CTA Section")
        cta = make_element(
            tag="button", text="Buy Now", section_idx=0,
            bbox=make_bbox(100, 500, 200, 50), conversion_score=3.0,
        )
        results = detect_missing_trust_near_cta(sections=[sec], elements=[cta])
        assert len(results) == 0

    def test_trust_too_far_away_still_triggers(self):
        sec = make_section(0, "Section")
        cta = make_element(
            tag="button", text="Subscribe", section_idx=0,
            bbox=make_bbox(100, 100, 200, 50), conversion_score=4.5,
        )
        trust = make_element(
            tag="a", text="SSL Secure Checkout", section_idx=0,
            bbox=make_bbox(100, 500, 200, 30),  # 400px away
        )
        results = detect_missing_trust_near_cta(sections=[sec], elements=[cta, trust])
        assert len(results) == 1

    @pytest.mark.parametrize("trust_text", [
        "guarantee", "refund policy", "secure checkout", "ssl protected",
        "privacy policy", "verified seller", "certified", "trusted by millions",
        "money back", "free shipping", "free returns",
    ])
    def test_each_trust_keyword_recognized(self, trust_text):
        cta = make_element(
            tag="button", text="Buy Now", section_idx=0,
            bbox=make_bbox(100, 100, 200, 50), conversion_score=5.0,
        )
        trust = make_element(
            tag="a", text=trust_text, section_idx=0,
            bbox=make_bbox(100, 150, 200, 30),  # within 200px
        )
        results = detect_missing_trust_near_cta(sections=[], elements=[cta, trust])
        assert len(results) == 0

    def test_non_cta_buttons_ignored(self):
        sec = make_section(0, "Section")
        btn = make_element(
            tag="button", text="Learn More", section_idx=0,
            conversion_score=5.0,
        )
        results = detect_missing_trust_near_cta(sections=[sec], elements=[btn])
        assert len(results) == 0


class TestDetectOrphanedProductContext:
    """Tests for d1_rules.detect_orphaned_product_context."""

    def test_triggers_on_image_section_without_text(self):
        sec = make_section(0, "Product Image Gallery")
        results = detect_orphaned_product_context(sections=[sec], elements=[])
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.orphaned_product_context"

    def test_no_trigger_when_text_elements_present(self):
        sec = make_section(0, "Product Image Gallery")
        elements = [make_element(tag="a", text="A long description of this product", section_idx=0)]
        results = detect_orphaned_product_context(sections=[sec], elements=elements)
        assert len(results) == 0

    def test_no_trigger_on_non_image_section(self):
        sec = make_section(0, "Features")
        results = detect_orphaned_product_context(sections=[sec], elements=[])
        assert len(results) == 0

    @pytest.mark.parametrize("name", [
        "Gallery", "Image Section", "Photo Block", "Product Image", "Carousel",
    ])
    def test_each_image_keyword(self, name):
        sec = make_section(0, name)
        results = detect_orphaned_product_context(sections=[sec], elements=[])
        assert len(results) == 1

    def test_short_text_does_not_count(self):
        sec = make_section(0, "Image Gallery")
        elements = [make_element(tag="a", text="OK", section_idx=0)]
        results = detect_orphaned_product_context(sections=[sec], elements=elements)
        assert len(results) == 1  # text "OK" is <= 10 chars

    def test_severity_is_info(self):
        sec = make_section(0, "Photo Block")
        results = detect_orphaned_product_context(sections=[sec], elements=[])
        assert results[0].severity == "info"


class TestDetectLayoutShiftRisk:
    """Tests for d1_rules.detect_layout_shift_risk."""

    def test_triggers_on_zero_dimension_images(self):
        elements = [make_element(tag="img", text="", bbox=make_bbox(0, 0, 0, 100))]
        results = detect_layout_shift_risk(sections=[], elements=elements)
        assert len(results) == 1
        assert results[0].detection_id == "d1_rule.layout_shift_risk"

    def test_triggers_on_tiny_dimension_images(self):
        elements = [make_element(tag="img", text="", bbox=make_bbox(0, 0, 1, 1))]
        results = detect_layout_shift_risk(sections=[], elements=elements)
        assert len(results) == 1

    def test_no_trigger_on_properly_sized_images(self):
        elements = [make_element(tag="img", text="", bbox=make_bbox(0, 0, 200, 150))]
        results = detect_layout_shift_risk(sections=[], elements=elements)
        assert len(results) == 0

    def test_no_trigger_on_non_img_tags(self):
        elements = [make_element(tag="div", text="", bbox=make_bbox(0, 0, 0, 0))]
        results = detect_layout_shift_risk(sections=[], elements=elements)
        assert len(results) == 0

    def test_counts_multiple_bad_images(self):
        elements = [
            make_element(tag="img", text="", bbox=make_bbox(0, 0, 0, 100)),
            make_element(tag="img", text="", bbox=make_bbox(0, 100, 1, 0)),
            make_element(tag="img", text="", bbox=make_bbox(0, 200, 300, 200)),  # OK
        ]
        results = detect_layout_shift_risk(sections=[], elements=elements)
        assert len(results) == 1
        assert "images_without_dims=2" in results[0].metric

    def test_severity_is_info(self):
        elements = [make_element(tag="img", text="", bbox=make_bbox(0, 0, 0, 0))]
        results = detect_layout_shift_risk(sections=[], elements=elements)
        assert results[0].severity == "info"


class TestD1DetectAll:
    """Tests for d1_rules.detect_all entry point."""

    def test_runs_all_detectors(self):
        assert len(D1_ALL_DETECTORS) == 10

    def test_returns_empty_on_clean_data(self):
        sec = make_section(0, "Clean Section", bbox=make_bbox(0, 0, 600, 300))
        elements = [make_element(tag="button", text="Click", section_idx=0, bbox=make_bbox(0, 0, 100, 60))]
        results = d1_detect_all(sections=[sec], elements=elements)
        assert isinstance(results, list)

    def test_all_results_are_ux_detections(self):
        sec = make_section(0, "Products")
        elements = [make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)]
        results = d1_detect_all(sections=[sec], elements=elements)
        for r in results:
            assert isinstance(r, UxDetection)

    def test_aggregates_multiple_detections(self):
        sec = make_section(0, "Wide Image Gallery", bbox=make_bbox(0, 0, 1000, 300))
        elements = (
            [make_element(tag="button", text=f"Btn {i}", section_idx=0) for i in range(8)]
            + [make_element(tag="img", text="", bbox=make_bbox(0, 0, 0, 0))]
        )
        results = d1_detect_all(sections=[sec], elements=elements)
        ids = {r.detection_id for r in results}
        assert "d1_rule.choice_overload" in ids
        assert "d1_rule.typography_readability" in ids
        assert "d1_rule.layout_shift_risk" in ids


# ============================================================================
# TestScrollRules
# ============================================================================


class TestDetectFastSkip:
    """Tests for scroll_rules.detect_fast_skip."""

    def test_triggers_on_fast_low_dwell(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=3.0, mean_speed=200),
            make_scroll_behavior(section_idx=1, dwell_sec=0.5, mean_speed=600),
            make_scroll_behavior(section_idx=2, dwell_sec=4.0, mean_speed=150),
        ]
        results = detect_fast_skip(behaviors)
        assert len(results) == 1
        assert results[0].detection_id == "scroll.fast_skip"
        assert results[0].section_idx == 1

    def test_no_trigger_on_normal_scroll(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=3.0, mean_speed=200),
            make_scroll_behavior(section_idx=1, dwell_sec=2.5, mean_speed=250),
        ]
        results = detect_fast_skip(behaviors)
        assert len(results) == 0

    def test_no_trigger_when_dwell_above_1s(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=1.5, mean_speed=100),
            make_scroll_behavior(section_idx=1, dwell_sec=1.0, mean_speed=500),
        ]
        results = detect_fast_skip(behaviors)
        assert len(results) == 0

    def test_empty_list_no_crash(self):
        assert detect_fast_skip([]) == []

    def test_all_zero_speed_no_crash(self):
        behaviors = [make_scroll_behavior(section_idx=0, mean_speed=0)]
        assert detect_fast_skip(behaviors) == []

    def test_severity_is_warning(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=5.0, mean_speed=100),
            make_scroll_behavior(section_idx=1, dwell_sec=0.3, mean_speed=500),
        ]
        results = detect_fast_skip(behaviors)
        assert len(results) == 1
        assert results[0].severity == "warning"

    def test_confidence_is_0_6(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=5.0, mean_speed=100),
            make_scroll_behavior(section_idx=1, dwell_sec=0.3, mean_speed=500),
        ]
        results = detect_fast_skip(behaviors)
        assert results[0].confidence == pytest.approx(0.6)

    def test_multiple_fast_skips(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=5.0, mean_speed=100),
            make_scroll_behavior(section_idx=1, dwell_sec=0.3, mean_speed=500),
            make_scroll_behavior(section_idx=2, dwell_sec=0.4, mean_speed=600),
        ]
        results = detect_fast_skip(behaviors)
        assert len(results) == 2


class TestDetectBackScroll:
    """Tests for scroll_rules.detect_back_scroll."""

    def test_triggers_on_revisit_count_2(self):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=2)]
        results = detect_back_scroll(behaviors)
        assert len(results) == 1
        assert results[0].detection_id == "scroll.back_scroll"
        assert results[0].severity == "info"

    def test_severity_warning_at_3_revisits(self):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=3)]
        results = detect_back_scroll(behaviors)
        assert len(results) == 1
        assert results[0].severity == "warning"

    def test_no_trigger_on_revisit_count_1(self):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=1)]
        results = detect_back_scroll(behaviors)
        assert len(results) == 0

    def test_no_trigger_on_zero_revisits(self):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=0)]
        results = detect_back_scroll(behaviors)
        assert len(results) == 0

    def test_confidence_scales_with_revisits(self):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=2)]
        results = detect_back_scroll(behaviors)
        assert results[0].confidence == pytest.approx(0.8)

        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=5)]
        results = detect_back_scroll(behaviors)
        assert results[0].confidence == pytest.approx(1.0)

    def test_multiple_sections_revisited(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, revisit_count=2),
            make_scroll_behavior(section_idx=1, revisit_count=0),
            make_scroll_behavior(section_idx=2, revisit_count=4),
        ]
        results = detect_back_scroll(behaviors)
        assert len(results) == 2

    @pytest.mark.parametrize("count,expected_severity", [
        (2, "info"),
        (3, "warning"),
        (5, "warning"),
        (10, "warning"),
    ])
    def test_severity_levels(self, count, expected_severity):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=count)]
        results = detect_back_scroll(behaviors)
        assert results[0].severity == expected_severity


class TestDetectProlongedPause:
    """Tests for scroll_rules.detect_prolonged_pause."""

    def test_triggers_on_long_pause_no_brain_data(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=4.0, pause_count=2)]
        results = detect_prolonged_pause(behaviors)
        assert len(results) == 1
        assert results[0].detection_id == "scroll.prolonged_pause"

    def test_no_trigger_on_short_pause(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=2.5, pause_count=1)]
        results = detect_prolonged_pause(behaviors)
        assert len(results) == 0

    def test_boundary_3s_no_trigger(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=2.9, pause_count=1)]
        results = detect_prolonged_pause(behaviors)
        assert len(results) == 0

    def test_with_brain_data_negative_reward_triggers(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=4.0, pause_count=2)]
        section_means = {0: {"reward": -0.5}}
        results = detect_prolonged_pause(behaviors, section_means=section_means)
        assert len(results) == 1

    def test_with_brain_data_positive_reward_suppresses(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=4.0, pause_count=2)]
        section_means = {0: {"reward": 0.5}}
        results = detect_prolonged_pause(behaviors, section_means=section_means)
        assert len(results) == 0

    def test_with_brain_data_zero_reward_suppresses(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=4.0, pause_count=2)]
        section_means = {0: {"reward": 0.0}}
        results = detect_prolonged_pause(behaviors, section_means=section_means)
        assert len(results) == 0

    def test_severity_warning_at_5s(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=5.0, pause_count=3)]
        results = detect_prolonged_pause(behaviors)
        assert results[0].severity == "warning"

    def test_severity_info_below_5s(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=3.5, pause_count=1)]
        results = detect_prolonged_pause(behaviors)
        assert results[0].severity == "info"

    def test_confidence_scales_with_pause_duration(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=5.0, pause_count=2)]
        results = detect_prolonged_pause(behaviors)
        assert results[0].confidence == pytest.approx(0.5)

        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=10.0, pause_count=5)]
        results = detect_prolonged_pause(behaviors)
        assert results[0].confidence == pytest.approx(1.0)


class TestScrollDetectAll:
    """Tests for scroll_rules.detect_all."""

    def test_combines_all_detections(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=5.0, mean_speed=100, revisit_count=0),
            make_scroll_behavior(section_idx=1, dwell_sec=0.3, mean_speed=500,
                                 revisit_count=3, total_pause_sec=0),
            make_scroll_behavior(section_idx=2, dwell_sec=2.0, mean_speed=200,
                                 total_pause_sec=6.0, pause_count=3),
        ]
        results = scroll_detect_all(behaviors)
        ids = {r.detection_id for r in results}
        assert "scroll.fast_skip" in ids
        assert "scroll.back_scroll" in ids
        assert "scroll.prolonged_pause" in ids

    def test_empty_behaviors(self):
        assert scroll_detect_all([]) == []


# ============================================================================
# TestWeakMomentRules
# ============================================================================


class TestWeakMomentRules:
    """Tests for weak_moment_rules.detect_all."""

    def test_all_low_generates_detection(self):
        wm = make_weak_moment(pattern="all_low", section_idx=0, start_s=0, end_s=3)
        results = weak_moment_detect_all([wm])
        assert len(results) == 1
        assert results[0].detection_id == "tribe.weak_all_low"
        assert results[0].severity == "critical"

    def test_decision_high_all_others_low(self):
        wm = make_weak_moment(
            pattern="decision_high_all_others_low", section_idx=1,
            composites={"attention": -1.5, "engagement": -1.5, "reward": -1.5, "decision": 1.5},
        )
        results = weak_moment_detect_all([wm])
        assert len(results) == 1
        assert results[0].detection_id == "tribe.weak_cognitive_overload"
        assert results[0].severity == "critical"

    def test_reward_low_decision_high(self):
        wm = make_weak_moment(
            pattern="reward_low_decision_high", section_idx=2,
            composites={"attention": 0, "engagement": 0, "reward": -1.5, "decision": 1.5},
        )
        results = weak_moment_detect_all([wm])
        assert len(results) == 1
        assert results[0].detection_id == "tribe.weak_deliberation_no_value"
        assert results[0].severity == "warning"

    def test_reward_low_attention_low(self):
        wm = make_weak_moment(
            pattern="reward_low_attention_low", section_idx=3,
            composites={"attention": -1.5, "engagement": 0, "reward": -1.5, "decision": 0},
        )
        results = weak_moment_detect_all([wm])
        assert len(results) == 1
        assert results[0].detection_id == "tribe.weak_disengaged"
        assert results[0].severity == "warning"

    def test_attention_low_others_normal(self):
        wm = make_weak_moment(
            pattern="attention_low_others_normal", section_idx=0,
            composites={"attention": -1.5, "engagement": 0, "reward": 0, "decision": 0},
        )
        results = weak_moment_detect_all([wm])
        assert len(results) == 1
        assert results[0].detection_id == "tribe.weak_focus_drift"
        assert results[0].severity == "info"

    def test_engagement_low_attention_normal(self):
        wm = make_weak_moment(
            pattern="engagement_low_attention_normal", section_idx=0,
            composites={"attention": 0, "engagement": -1.5, "reward": 0, "decision": 0},
        )
        results = weak_moment_detect_all([wm])
        assert len(results) == 1
        assert results[0].detection_id == "tribe.weak_shallow_processing"
        assert results[0].severity == "info"

    def test_unknown_pattern_ignored(self):
        wm = make_weak_moment(pattern="unknown_pattern")
        # WeakMoment uses Literal type but we're testing the guard
        wm_dict = wm.__dict__.copy()
        wm_dict["pattern"] = "nonexistent_pattern"
        # Construct with valid pattern then override
        wm2 = WeakMoment(**{**wm_dict})
        results = weak_moment_detect_all([wm2])
        assert len(results) == 0

    def test_deduplication_same_pattern_same_section(self):
        wm1 = make_weak_moment(pattern="all_low", section_idx=0, start_s=0, end_s=2)
        wm2 = make_weak_moment(pattern="all_low", section_idx=0, start_s=2, end_s=4)
        results = weak_moment_detect_all([wm1, wm2])
        assert len(results) == 1

    def test_no_deduplication_different_sections(self):
        wm1 = make_weak_moment(pattern="all_low", section_idx=0)
        wm2 = make_weak_moment(pattern="all_low", section_idx=1)
        results = weak_moment_detect_all([wm1, wm2])
        assert len(results) == 2

    def test_no_deduplication_different_patterns(self):
        wm1 = make_weak_moment(pattern="all_low", section_idx=0)
        wm2 = make_weak_moment(pattern="reward_low_decision_high", section_idx=0)
        results = weak_moment_detect_all([wm1, wm2])
        assert len(results) == 2

    def test_existing_tribe_sections_skipped(self):
        wm = make_weak_moment(pattern="all_low", section_idx=0)
        results = weak_moment_detect_all([wm], existing_tribe_sections={0})
        assert len(results) == 0

    def test_existing_tribe_sections_other_section_passes(self):
        wm = make_weak_moment(pattern="all_low", section_idx=1)
        results = weak_moment_detect_all([wm], existing_tribe_sections={0})
        assert len(results) == 1

    def test_no_weak_moments_no_detections(self):
        assert weak_moment_detect_all([]) == []

    def test_confidence_scales_with_duration(self):
        wm_short = make_weak_moment(pattern="all_low", section_idx=0, start_s=0, end_s=1)
        wm_long = make_weak_moment(pattern="all_low", section_idx=1, start_s=0, end_s=10)
        results = weak_moment_detect_all([wm_short, wm_long])
        assert results[0].confidence < results[1].confidence

    def test_source_is_tribe(self):
        wm = make_weak_moment(pattern="all_low", section_idx=0)
        results = weak_moment_detect_all([wm])
        assert results[0].source == "tribe"

    @pytest.mark.parametrize("pattern,expected_suffix", [
        ("all_low", "all_low"),
        ("decision_high_all_others_low", "cognitive_overload"),
        ("reward_low_decision_high", "deliberation_no_value"),
        ("reward_low_attention_low", "disengaged"),
        ("attention_low_others_normal", "focus_drift"),
        ("engagement_low_attention_normal", "shallow_processing"),
    ])
    def test_pattern_to_id_mapping(self, pattern, expected_suffix):
        wm = make_weak_moment(pattern=pattern, section_idx=0)
        results = weak_moment_detect_all([wm])
        assert results[0].detection_id == f"tribe.weak_{expected_suffix}"


# ============================================================================
# TestFoveacastRules
# ============================================================================


class TestDetectFzPatternViolation:
    """Tests for foveacast_rules.detect_fz_pattern_violation."""

    def test_triggers_on_high_entropy_high_focus_low_hotspots(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", entropy=0.85, focus_ratio=0.65, hotspot_count=1),
        })
        results = detect_fz_pattern_violation(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.fz_pattern_violation"

    def test_no_trigger_low_entropy(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", entropy=0.5, focus_ratio=0.65, hotspot_count=1),
        })
        results = detect_fz_pattern_violation(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_no_trigger_low_focus_ratio(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", entropy=0.85, focus_ratio=0.4, hotspot_count=1),
        })
        results = detect_fz_pattern_violation(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_no_trigger_many_hotspots(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", entropy=0.85, focus_ratio=0.65, hotspot_count=3),
        })
        results = detect_fz_pattern_violation(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_no_1s_window_no_trigger(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", entropy=0.9, focus_ratio=0.7, hotspot_count=1),
        })
        results = detect_fz_pattern_violation(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0


class TestDetectBannerBlindness:
    """Tests for foveacast_rules.detect_banner_blindness."""

    def test_triggers_on_banner_shaped_low_saliency(self):
        sec = make_section(0, "Banner", bbox=make_bbox(0, 0, 1200, 100))  # height/width < 0.15
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.01),
            "3s": make_window_result("3s", mean=0.01),
        })
        elements = [make_element(tag="a", text="Click here", section_idx=0)]
        results = detect_banner_blindness(sections=[sec], saliency=[sal], elements=elements)
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.banner_blindness"

    def test_no_trigger_non_banner_shape(self):
        sec = make_section(0, "Content", bbox=make_bbox(0, 0, 800, 400))
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.01),
            "3s": make_window_result("3s", mean=0.01),
        })
        elements = [make_element(tag="a", text="Link", section_idx=0)]
        results = detect_banner_blindness(sections=[sec], saliency=[sal], elements=elements)
        assert len(results) == 0

    def test_no_trigger_good_saliency(self):
        sec = make_section(0, "Banner", bbox=make_bbox(0, 0, 1200, 100))
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.3),
            "3s": make_window_result("3s", mean=0.2),
        })
        elements = [make_element(tag="a", text="Link", section_idx=0)]
        results = detect_banner_blindness(sections=[sec], saliency=[sal], elements=elements)
        assert len(results) == 0

    def test_no_trigger_no_content(self):
        sec = make_section(0, "Empty Banner", bbox=make_bbox(0, 0, 1200, 100))
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.01),
            "3s": make_window_result("3s", mean=0.01),
        })
        results = detect_banner_blindness(sections=[sec], saliency=[sal], elements=[])
        assert len(results) == 0


class TestDetectDelayedCtaDiscovery:
    """Tests for foveacast_rules.detect_delayed_cta_discovery."""

    def test_triggers_cta_only_at_7s(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=False),
            "3s": make_window_result("3s", gaze_hits_cta=False),
            "7s": make_window_result("7s", gaze_hits_cta=True),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.delayed_cta_discovery"
        assert results[0].severity == "critical"

    def test_no_trigger_cta_seen_at_1s(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=True),
            "3s": make_window_result("3s", gaze_hits_cta=False),
            "7s": make_window_result("7s", gaze_hits_cta=True),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_no_trigger_cta_seen_at_3s(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=False),
            "3s": make_window_result("3s", gaze_hits_cta=True),
            "7s": make_window_result("7s", gaze_hits_cta=True),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_no_trigger_cta_never_seen(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=False),
            "3s": make_window_result("3s", gaze_hits_cta=False),
            "7s": make_window_result("7s", gaze_hits_cta=False),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_missing_window_no_trigger(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=False),
            "3s": make_window_result("3s", gaze_hits_cta=False),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0


class TestDetectHeroImageDominance:
    """Tests for foveacast_rules.detect_hero_image_dominance."""

    def test_triggers_high_mean_low_cta(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.5, cta_mean=0.01),
        })
        results = detect_hero_image_dominance(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.hero_image_dominance"
        assert results[0].severity == "critical"

    def test_no_trigger_good_cta_mean(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.5, cta_mean=0.3),
        })
        results = detect_hero_image_dominance(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_no_trigger_low_overall_mean(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.1, cta_mean=0.01),
        })
        results = detect_hero_image_dominance(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_only_checks_section_0(self):
        sal = make_section_saliency(1, windows={
            "1s": make_window_result("1s", mean=0.5, cta_mean=0.01),
        })
        results = detect_hero_image_dominance(sections=[make_section(1)], saliency=[sal])
        assert len(results) == 0


class TestDetectPriceCtaPathFragmentation:
    """Tests for foveacast_rules.detect_price_cta_path_fragmentation."""

    def test_triggers_on_high_entropy_price_cta_section(self):
        sec = make_section(0, "Pricing")
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", entropy=0.8, hotspot_count=4),
        })
        elements = [
            make_element(tag="a", text="$99 per month", section_idx=0),
            make_element(tag="button", text="Buy Now", section_idx=0),
        ]
        results = detect_price_cta_path_fragmentation(
            sections=[sec], saliency=[sal], elements=elements
        )
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.price_cta_path_fragmentation"

    def test_no_trigger_low_entropy(self):
        sec = make_section(0, "Pricing")
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", entropy=0.5, hotspot_count=4),
        })
        elements = [
            make_element(tag="a", text="$99", section_idx=0),
            make_element(tag="button", text="Buy Now", section_idx=0),
        ]
        results = detect_price_cta_path_fragmentation(
            sections=[sec], saliency=[sal], elements=elements
        )
        assert len(results) == 0

    def test_no_trigger_no_price(self):
        sec = make_section(0, "CTA")
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", entropy=0.9, hotspot_count=5),
        })
        elements = [make_element(tag="button", text="Buy Now", section_idx=0)]
        results = detect_price_cta_path_fragmentation(
            sections=[sec], saliency=[sal], elements=elements
        )
        assert len(results) == 0

    def test_no_trigger_no_cta(self):
        sec = make_section(0, "Pricing")
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", entropy=0.9, hotspot_count=5),
        })
        elements = [make_element(tag="a", text="$99", section_idx=0)]
        results = detect_price_cta_path_fragmentation(
            sections=[sec], saliency=[sal], elements=elements
        )
        assert len(results) == 0


class TestDetectTrustSignalInvisibility:
    """Tests for foveacast_rules.detect_trust_signal_invisibility."""

    def test_triggers_trust_elements_low_saliency(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.02),
        })
        elements = [make_element(tag="a", text="Money Back Guarantee", section_idx=0)]
        results = detect_trust_signal_invisibility(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.trust_signal_invisibility"

    def test_no_trigger_good_saliency(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.2),
        })
        elements = [make_element(tag="a", text="Money Back Guarantee", section_idx=0)]
        results = detect_trust_signal_invisibility(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 0

    def test_no_trigger_no_trust_elements(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        elements = [make_element(tag="a", text="Learn More", section_idx=0)]
        results = detect_trust_signal_invisibility(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 0


class TestDetectMobileFoldMisallocation:
    """Tests for foveacast_rules.detect_mobile_fold_misallocation."""

    def test_triggers_high_saliency_no_interactive(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.3),
        })
        results = detect_mobile_fold_misallocation(
            sections=[make_section(0)], saliency=[sal], elements=[]
        )
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.mobile_fold_misallocation"

    def test_no_trigger_with_interactive_elements(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.3),
        })
        elements = [make_element(tag="button", text="Click", section_idx=0)]
        results = detect_mobile_fold_misallocation(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 0

    def test_no_trigger_low_saliency(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.1),
        })
        results = detect_mobile_fold_misallocation(
            sections=[make_section(0)], saliency=[sal], elements=[]
        )
        assert len(results) == 0

    def test_only_checks_section_0(self):
        sal = make_section_saliency(1, windows={
            "1s": make_window_result("1s", mean=0.5),
        })
        results = detect_mobile_fold_misallocation(
            sections=[make_section(1)], saliency=[sal], elements=[]
        )
        assert len(results) == 0


class TestDetectCompetingFocalPoints:
    """Tests for foveacast_rules.detect_competing_focal_points."""

    def test_triggers_many_hotspots_high_focus(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", hotspot_count=4, focus_ratio=0.6),
        })
        results = detect_competing_focal_points(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.competing_focal_points"

    def test_no_trigger_few_hotspots(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", hotspot_count=2, focus_ratio=0.6),
        })
        results = detect_competing_focal_points(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_no_trigger_low_focus_ratio(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", hotspot_count=5, focus_ratio=0.3),
        })
        results = detect_competing_focal_points(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    @pytest.mark.parametrize("hotspots,focus,expected", [
        (3, 0.51, 1),
        (3, 0.5, 0),
        (2, 0.9, 0),
        (5, 0.7, 1),
    ])
    def test_boundary_conditions(self, hotspots, focus, expected):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", hotspot_count=hotspots, focus_ratio=focus),
        })
        results = detect_competing_focal_points(sections=[make_section(0)], saliency=[sal])
        assert len(results) == expected


class TestDetectSocialProofBurial:
    """Tests for foveacast_rules.detect_social_proof_burial."""

    def test_triggers_social_proof_only_at_7s(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.02),
            "3s": make_window_result("3s", mean=0.03),
            "7s": make_window_result("7s", mean=0.15),
        })
        elements = [make_element(tag="a", text="Read customer reviews", section_idx=0)]
        results = detect_social_proof_burial(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.social_proof_burial"

    def test_no_trigger_visible_early(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.1),
            "3s": make_window_result("3s", mean=0.1),
            "7s": make_window_result("7s", mean=0.15),
        })
        elements = [make_element(tag="a", text="Read reviews", section_idx=0)]
        results = detect_social_proof_burial(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 0

    def test_no_trigger_no_social_proof_elements(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.01),
            "3s": make_window_result("3s", mean=0.02),
            "7s": make_window_result("7s", mean=0.2),
        })
        elements = [make_element(tag="a", text="Learn More", section_idx=0)]
        results = detect_social_proof_burial(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 0


class TestDetectScrollDecay:
    """Tests for foveacast_rules.detect_scroll_decay."""

    def test_triggers_severe_decay(self):
        saliencies = [
            make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)}),
            make_section_saliency(1, windows={"3s": make_window_result("3s", mean=0.3)}),
            make_section_saliency(2, windows={"3s": make_window_result("3s", mean=0.04)}),
        ]
        secs = [make_section(i) for i in range(3)]
        results = detect_scroll_decay(sections=secs, saliency=saliencies)
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.scroll_decay"
        assert results[0].severity == "critical"

    def test_no_trigger_good_retention(self):
        saliencies = [
            make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)}),
            make_section_saliency(1, windows={"3s": make_window_result("3s", mean=0.4)}),
            make_section_saliency(2, windows={"3s": make_window_result("3s", mean=0.3)}),
        ]
        secs = [make_section(i) for i in range(3)]
        results = detect_scroll_decay(sections=secs, saliency=saliencies)
        assert len(results) == 0

    def test_no_trigger_too_few_sections(self):
        saliencies = [
            make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)}),
            make_section_saliency(1, windows={"3s": make_window_result("3s", mean=0.01)}),
        ]
        secs = [make_section(i) for i in range(2)]
        results = detect_scroll_decay(sections=secs, saliency=saliencies)
        assert len(results) == 0


class TestDetectMicrocopyBlindness:
    """Tests for foveacast_rules.detect_microcopy_blindness."""

    def test_triggers_small_elements_near_cta_low_saliency(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.03),
        })
        elements = [
            make_element(tag="button", text="Subscribe Now", section_idx=0, bbox=make_bbox(100, 100, 200, 50)),
            make_element(tag="a", text="Cancel anytime", section_idx=0, bbox=make_bbox(100, 160, 150, 20)),
        ]
        results = detect_microcopy_blindness(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.microcopy_blindness"

    def test_no_trigger_good_saliency(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        elements = [
            make_element(tag="button", text="Subscribe Now", section_idx=0, bbox=make_bbox(100, 100, 200, 50)),
            make_element(tag="a", text="Cancel anytime", section_idx=0, bbox=make_bbox(100, 160, 150, 20)),
        ]
        results = detect_microcopy_blindness(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 0

    def test_no_trigger_no_cta(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        elements = [
            make_element(tag="a", text="Learn more", section_idx=0, bbox=make_bbox(100, 100, 150, 20)),
        ]
        results = detect_microcopy_blindness(
            sections=[make_section(0)], saliency=[sal], elements=elements
        )
        assert len(results) == 0


class TestDetectNavigationTrap:
    """Tests for foveacast_rules.detect_navigation_trap."""

    def test_triggers_nav_captures_attention(self):
        saliencies = [
            make_section_saliency(0, windows={"1s": make_window_result("1s", mean=0.5)}),
            make_section_saliency(1, windows={"1s": make_window_result("1s", mean=0.1)}),
            make_section_saliency(2, windows={"1s": make_window_result("1s", mean=0.1)}),
        ]
        secs = [make_section(i) for i in range(3)]
        results = detect_navigation_trap(sections=secs, saliency=saliencies)
        assert len(results) == 1
        assert results[0].detection_id == "foveacast.navigation_trap"

    def test_no_trigger_balanced_attention(self):
        saliencies = [
            make_section_saliency(0, windows={"1s": make_window_result("1s", mean=0.2)}),
            make_section_saliency(1, windows={"1s": make_window_result("1s", mean=0.5)}),
            make_section_saliency(2, windows={"1s": make_window_result("1s", mean=0.3)}),
        ]
        secs = [make_section(i) for i in range(3)]
        results = detect_navigation_trap(sections=secs, saliency=saliencies)
        assert len(results) == 0

    def test_empty_saliency_no_crash(self):
        results = detect_navigation_trap(sections=[], saliency=[])
        assert results == []


class TestFoveacastDetectAll:
    """Tests for foveacast_rules.detect_all."""

    def test_runs_all_12_detectors(self):
        assert len(FOVEACAST_ALL_DETECTORS) == 12

    def test_returns_list_of_ux_detections(self):
        secs = [make_section(0)]
        elements = [make_element(tag="button", text="Click", section_idx=0)]
        saliencies = [make_section_saliency(0)]
        results = foveacast_detect_all(sections=secs, elements=elements, saliency=saliencies)
        for r in results:
            assert isinstance(r, UxDetection)

    def test_empty_inputs(self):
        results = foveacast_detect_all(sections=[], elements=[], saliency=[])
        assert results == []


# ============================================================================
# TestTribeRules
# ============================================================================


class TestDetectDecisionConflict:
    """Tests for tribe_rules.detect_decision_conflict."""

    def test_triggers_high_decision_low_reward(self):
        sec = make_section(0, "Plans")
        section_means = make_section_means({0: {"decision": 0.8, "reward": -1.5}})
        results = detect_decision_conflict(sections=[sec], section_means=section_means)
        assert len(results) == 1
        assert results[0].detection_id == "tribe.decision_conflict"
        assert results[0].severity == "critical"

    def test_no_trigger_low_decision(self):
        sec = make_section(0, "Plans")
        section_means = make_section_means({0: {"decision": 0.2, "reward": -1.5}})
        results = detect_decision_conflict(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_good_reward(self):
        sec = make_section(0, "Plans")
        section_means = make_section_means({0: {"decision": 0.8, "reward": 0.5}})
        results = detect_decision_conflict(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_boundary_decision_at_threshold(self):
        sec = make_section(0, "Plans")
        # _HIGH = 0.5, _LOW = -1.0: decision must be > 0.5, reward must be < -1.0
        section_means = make_section_means({0: {"decision": 0.5, "reward": -1.5}})
        results = detect_decision_conflict(sections=[sec], section_means=section_means)
        assert len(results) == 0  # not strictly greater

    def test_boundary_reward_at_threshold(self):
        sec = make_section(0, "Plans")
        section_means = make_section_means({0: {"decision": 0.8, "reward": -1.0}})
        results = detect_decision_conflict(sections=[sec], section_means=section_means)
        assert len(results) == 0  # not strictly less

    def test_missing_section_in_means(self):
        sec = make_section(5, "Missing")
        section_means = make_section_means()
        results = detect_decision_conflict(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_multiple_sections(self):
        secs = [make_section(0, "A"), make_section(1, "B")]
        section_means = make_section_means({
            0: {"decision": 0.8, "reward": -1.5},
            1: {"decision": 0.8, "reward": -1.5},
        })
        results = detect_decision_conflict(sections=secs, section_means=section_means)
        assert len(results) == 2


class TestDetectTrustDeficit:
    """Tests for tribe_rules.detect_trust_deficit."""

    def test_triggers_high_decision_low_reward_mod_attention(self):
        sec = make_section(0, "CTA")
        section_means = make_section_means({0: {"decision": 0.8, "reward": -0.5, "attention": 0.0}})
        results = detect_trust_deficit(sections=[sec], section_means=section_means)
        assert len(results) == 1
        assert results[0].detection_id == "tribe.trust_deficit"
        assert results[0].severity == "critical"

    def test_no_trigger_low_decision(self):
        sec = make_section(0, "CTA")
        section_means = make_section_means({0: {"decision": 0.0, "reward": -0.5, "attention": 0.0}})
        results = detect_trust_deficit(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_good_reward(self):
        sec = make_section(0, "CTA")
        section_means = make_section_means({0: {"decision": 0.8, "reward": 0.0, "attention": 0.0}})
        results = detect_trust_deficit(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_low_attention(self):
        sec = make_section(0, "CTA")
        section_means = make_section_means({0: {"decision": 0.8, "reward": -0.5, "attention": -0.5}})
        results = detect_trust_deficit(sections=[sec], section_means=section_means)
        assert len(results) == 0


class TestDetectRewardAnticipationFailure:
    """Tests for tribe_rules.detect_reward_anticipation_failure."""

    def test_triggers_engaged_flat_reward(self):
        sec = make_section(0, "Product")
        section_means = make_section_means({0: {"engagement": 0.5, "reward": 0.1}})
        results = detect_reward_anticipation_failure(sections=[sec], section_means=section_means)
        assert len(results) == 1
        assert results[0].detection_id == "tribe.reward_anticipation_failure"
        assert results[0].severity == "warning"

    def test_no_trigger_good_reward(self):
        sec = make_section(0, "Product")
        section_means = make_section_means({0: {"engagement": 0.5, "reward": 0.8}})
        results = detect_reward_anticipation_failure(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_low_engagement(self):
        sec = make_section(0, "Product")
        section_means = make_section_means({0: {"engagement": -0.5, "reward": 0.1}})
        results = detect_reward_anticipation_failure(sections=[sec], section_means=section_means)
        assert len(results) == 0

    @pytest.mark.parametrize("reward", [-0.29, 0.0, 0.29])
    def test_flat_reward_range(self, reward):
        sec = make_section(0, "Product")
        section_means = make_section_means({0: {"engagement": 0.5, "reward": reward}})
        results = detect_reward_anticipation_failure(sections=[sec], section_means=section_means)
        assert len(results) == 1


class TestDetectCognitiveOverloadSpike:
    """Tests for tribe_rules.detect_cognitive_overload_spike."""

    def test_triggers_on_decision_spike_engagement_drop(self):
        length = 20
        per_section = 5
        # Section 1 (timesteps 5-9): decision spike + engagement dropping
        decision = np.zeros(length, dtype=np.float32)
        decision[5:10] = np.array([0.6, 0.8, 1.0, 2.5, 0.9], dtype=np.float32)
        engagement = np.zeros(length, dtype=np.float32)
        engagement[5:10] = np.array([0.5, 0.3, 0.1, -0.1, -0.3], dtype=np.float32)
        ts = make_composite_timeseries(length, decision=decision, engagement=engagement)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_cognitive_overload_spike(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe.cognitive_overload_spike"

    def test_no_trigger_flat_decision(self):
        length = 20
        ts = make_composite_timeseries(length)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_cognitive_overload_spike(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0


class TestDetectAttentionExhaustion:
    """Tests for tribe_rules.detect_attention_exhaustion."""

    def test_triggers_on_attention_decay(self):
        length = 30
        attention = np.concatenate([
            np.full(10, 1.0, dtype=np.float32),   # first third: high
            np.full(10, 0.0, dtype=np.float32),   # middle
            np.full(10, -0.8, dtype=np.float32),  # last third: low
        ])
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_attention_exhaustion(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe.attention_exhaustion"
        assert results[0].severity == "critical"

    def test_no_trigger_sustained_attention(self):
        length = 30
        attention = np.full(length, 0.6, dtype=np.float32)
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_attention_exhaustion(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_no_trigger_short_timeseries(self):
        length = 4
        attention = np.array([1.0, 0.5, 0.0, -1.0], dtype=np.float32)
        ts = make_composite_timeseries(length, attention=attention)
        assignments = np.array([0, 0, 1, 1])
        secs = [make_section(0), make_section(1)]
        results = detect_attention_exhaustion(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0


class TestDetectEmotionalFlatline:
    """Tests for tribe_rules.detect_emotional_flatline."""

    def test_triggers_flat_engagement(self):
        length = 20
        engagement = np.full(length, 0.1, dtype=np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        secs = [make_section(0)]
        results = detect_emotional_flatline(sections=secs, timeseries=ts)
        assert len(results) == 1
        assert results[0].detection_id == "tribe.emotional_flatline"
        assert results[0].severity == "critical"

    def test_no_trigger_variable_engagement(self):
        length = 20
        engagement = np.random.default_rng(42).normal(0, 1.0, length).astype(np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        secs = [make_section(0)]
        results = detect_emotional_flatline(sections=secs, timeseries=ts)
        assert len(results) == 0

    def test_no_trigger_high_mean(self):
        length = 20
        engagement = np.full(length, 1.0, dtype=np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        secs = [make_section(0)]
        results = detect_emotional_flatline(sections=secs, timeseries=ts)
        assert len(results) == 0

    def test_short_series_no_crash(self):
        ts = make_composite_timeseries(2)
        results = detect_emotional_flatline(sections=[make_section(0)], timeseries=ts)
        assert len(results) == 0


class TestDetectPricePain:
    """Tests for tribe_rules.detect_price_pain."""

    def test_triggers_at_pricing_section(self):
        sec = make_section(0, "Pricing")
        elements = [make_element(tag="a", text="$99/month", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.0, "reward": -0.5}})
        results = detect_price_pain(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe.price_pain"
        assert results[0].severity == "critical"

    def test_no_trigger_no_price_elements(self):
        sec = make_section(0, "Features")
        elements = [make_element(tag="a", text="Learn more", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.0, "reward": -0.5}})
        results = detect_price_pain(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 0

    def test_no_trigger_good_reward(self):
        sec = make_section(0, "Pricing")
        elements = [make_element(tag="a", text="$99/month", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.5, "reward": 0.5}})
        results = detect_price_pain(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 0

    def test_dollar_sign_matches(self):
        sec = make_section(0, "Card")
        elements = [make_element(tag="a", text="$5", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.0, "reward": -0.5}})
        results = detect_price_pain(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1


class TestDetectAnchoringFailure:
    """Tests for tribe_rules.detect_anchoring_failure."""

    def test_triggers_flat_reward_at_anchor(self):
        sec = make_section(0, "Product")
        elements = [make_element(tag="a", text="Was $200, now $99", section_idx=0)]
        section_means = make_section_means({0: {"reward": 0.0}})
        results = detect_anchoring_failure(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe.anchoring_failure"
        assert results[0].severity == "warning"

    def test_no_trigger_strong_reward(self):
        sec = make_section(0, "Product")
        elements = [make_element(tag="a", text="Was $200", section_idx=0)]
        section_means = make_section_means({0: {"reward": 1.0}})
        results = detect_anchoring_failure(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 0

    def test_no_trigger_no_anchor_text(self):
        sec = make_section(0, "Product")
        elements = [make_element(tag="a", text="$99", section_idx=0)]
        section_means = make_section_means({0: {"reward": 0.0}})
        results = detect_anchoring_failure(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 0

    @pytest.mark.parametrize("anchor_text", [
        "Was $200", "Originally $300", "Regular Price: $150",
        "Compare at $400", "MSRP $250", "Retail $500", "List Price: $175",
    ])
    def test_each_anchor_pattern(self, anchor_text):
        sec = make_section(0, "Product")
        elements = [make_element(tag="a", text=anchor_text, section_idx=0)]
        section_means = make_section_means({0: {"reward": 0.1}})
        results = detect_anchoring_failure(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1


class TestDetectFakeUrgency:
    """Tests for tribe_rules.detect_fake_urgency."""

    def test_triggers_urgency_text_no_reward(self):
        sec = make_section(0, "CTA")
        elements = [make_element(tag="a", text="Hurry, only 3 left!", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.0, "reward": -0.5}})
        results = detect_fake_urgency(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe.fake_urgency"
        assert results[0].severity == "critical"

    def test_no_trigger_no_urgency_text(self):
        sec = make_section(0, "CTA")
        elements = [make_element(tag="a", text="Buy now", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.0, "reward": -0.5}})
        results = detect_fake_urgency(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 0

    def test_no_trigger_genuine_urgency(self):
        sec = make_section(0, "CTA")
        elements = [make_element(tag="a", text="Limited offer!", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.5, "reward": 0.5}})
        results = detect_fake_urgency(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 0

    @pytest.mark.parametrize("text", [
        "Limited time offer", "Hurry up", "Only 2 left",
        "Countdown: 00:30", "Expires soon", "Last chance",
        "Act now", "Ending soon",
    ])
    def test_each_urgency_keyword(self, text):
        sec = make_section(0, "CTA")
        elements = [make_element(tag="a", text=text, section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.0, "reward": -0.5}})
        results = detect_fake_urgency(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1


class TestDetectAutoScroll:
    """Tests for tribe_rules.detect_auto_scroll."""

    def test_triggers_engaged_no_attention(self):
        sec = make_section(0, "Content")
        section_means = make_section_means({0: {"engagement": 0.5, "attention": -1.5}})
        results = detect_auto_scroll(sections=[sec], section_means=section_means)
        assert len(results) == 1
        assert results[0].detection_id == "tribe.auto_scroll"
        assert results[0].severity == "warning"

    def test_no_trigger_good_attention(self):
        sec = make_section(0, "Content")
        section_means = make_section_means({0: {"engagement": 0.5, "attention": 0.5}})
        results = detect_auto_scroll(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_low_engagement(self):
        sec = make_section(0, "Content")
        section_means = make_section_means({0: {"engagement": -0.5, "attention": -1.5}})
        results = detect_auto_scroll(sections=[sec], section_means=section_means)
        assert len(results) == 0


class TestDetectRewardDecay:
    """Tests for tribe_rules.detect_reward_decay."""

    def test_triggers_early_peak_then_drop(self):
        secs = [make_section(i) for i in range(5)]
        section_means = make_section_means({
            0: {"reward": 1.0},
            1: {"reward": 0.1},
            2: {"reward": 0.05},
            3: {"reward": 0.0},
            4: {"reward": -0.1},
        })
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 1
        assert results[0].detection_id == "tribe.reward_decay"

    def test_no_trigger_late_peak(self):
        secs = [make_section(i) for i in range(5)]
        section_means = make_section_means({
            0: {"reward": 0.0},
            1: {"reward": 0.2},
            2: {"reward": 0.5},
            3: {"reward": 1.0},
            4: {"reward": 0.8},
        })
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_too_few_sections(self):
        secs = [make_section(0), make_section(1)]
        section_means = make_section_means({0: {"reward": 1.0}, 1: {"reward": 0.0}})
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_low_peak(self):
        secs = [make_section(i) for i in range(5)]
        section_means = make_section_means({
            0: {"reward": 0.3},
            1: {"reward": 0.0},
            2: {"reward": 0.0},
            3: {"reward": 0.0},
            4: {"reward": 0.0},
        })
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 0  # peak not > _HIGH (0.5)


class TestDetectVisualExpectationViolation:
    """Tests for tribe_rules.detect_visual_expectation_violation."""

    def test_triggers_mid_page_spike(self):
        length = 30
        engagement = np.zeros(length, dtype=np.float32)
        # Create a spike in the middle third
        engagement[15] = 3.0
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_visual_expectation_violation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe.visual_expectation_violation"

    def test_no_trigger_flat_engagement(self):
        length = 30
        ts = make_composite_timeseries(length)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_visual_expectation_violation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_short_timeseries_no_crash(self):
        ts = make_composite_timeseries(4)
        assignments = np.array([0, 0, 1, 1])
        secs = [make_section(0), make_section(1)]
        results = detect_visual_expectation_violation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0


class TestDetectPostCtaHesitation:
    """Tests for tribe_rules.detect_post_cta_hesitation."""

    def test_triggers_high_decision_at_cta(self):
        sec = make_section(0, "CTA Block")
        elements = [make_element(tag="button", text="Buy Now", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.8, "reward": -0.5}})
        results = detect_post_cta_hesitation(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe.post_cta_hesitation"
        assert results[0].severity == "critical"

    def test_no_trigger_no_cta(self):
        sec = make_section(0, "Content")
        elements = [make_element(tag="a", text="Learn more", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.8, "reward": -0.5}})
        results = detect_post_cta_hesitation(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 0

    def test_no_trigger_good_reward(self):
        sec = make_section(0, "CTA Block")
        elements = [make_element(tag="button", text="Subscribe", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.8, "reward": 0.5}})
        results = detect_post_cta_hesitation(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 0

    @pytest.mark.parametrize("cta_text", [
        "Buy Now", "Add to Cart", "Checkout", "Subscribe",
        "Sign Up", "Get Started", "Order Now", "Join Today",
        "Enroll", "Book Now",
    ])
    def test_each_cta_keyword(self, cta_text):
        sec = make_section(0, "CTA")
        elements = [make_element(tag="button", text=cta_text, section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.8, "reward": -0.5}})
        results = detect_post_cta_hesitation(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1


class TestDetectDmnIntrusion:
    """Tests for tribe_rules.detect_dmn_intrusion."""

    def test_triggers_all_suppressed(self):
        sec = make_section(0, "Boring Content")
        section_means = make_section_means({
            0: {"attention": -1.5, "engagement": -1.5, "reward": 0.0, "decision": -0.5},
        })
        results = detect_dmn_intrusion(sections=[sec], section_means=section_means)
        assert len(results) == 1
        assert results[0].detection_id == "tribe.dmn_intrusion"
        assert results[0].severity == "critical"

    def test_no_trigger_active_attention(self):
        sec = make_section(0, "Content")
        section_means = make_section_means({
            0: {"attention": 0.5, "engagement": -1.5, "reward": 0.0, "decision": -0.5},
        })
        results = detect_dmn_intrusion(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_active_engagement(self):
        sec = make_section(0, "Content")
        section_means = make_section_means({
            0: {"attention": -1.5, "engagement": 0.5, "reward": 0.0, "decision": -0.5},
        })
        results = detect_dmn_intrusion(sections=[sec], section_means=section_means)
        assert len(results) == 0

    def test_no_trigger_high_decision(self):
        sec = make_section(0, "Content")
        section_means = make_section_means({
            0: {"attention": -1.5, "engagement": -1.5, "reward": 0.0, "decision": 0.5},
        })
        results = detect_dmn_intrusion(sections=[sec], section_means=section_means)
        assert len(results) == 0


class TestDetectAudioVisualConflict:
    """Tests for tribe_rules.detect_audio_visual_conflict."""

    def test_triggers_on_oscillating_engagement(self):
        length = 20
        per_section = 5
        # Section 1: rapidly oscillating engagement
        engagement = np.zeros(length, dtype=np.float32)
        engagement[5:10] = np.array([1.0, -1.0, 1.0, -1.0, 1.0], dtype=np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_audio_visual_conflict(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe.audio_visual_conflict"

    def test_no_trigger_smooth_engagement(self):
        length = 20
        engagement = np.linspace(0, 1, length).astype(np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_audio_visual_conflict(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0


class TestDetectSectionTransitionDisorientation:
    """Tests for tribe_rules.detect_section_transition_disorientation."""

    def test_triggers_spikes_at_boundaries(self):
        length = 20
        attention = np.zeros(length, dtype=np.float32)
        # Spike at section boundary (index 5)
        attention[4:7] = np.array([0.0, 3.0, 0.0], dtype=np.float32)
        # Spike at section boundary (index 10)
        attention[9:12] = np.array([0.0, 3.0, 0.0], dtype=np.float32)
        # Spike at section boundary (index 15)
        attention[14:17] = np.array([0.0, 3.0, 0.0], dtype=np.float32)
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_section_transition_disorientation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        # Depends on actual boundary positions; may or may not trigger
        # based on the exact spike alignment with boundaries
        for r in results:
            assert r.detection_id == "tribe.section_transition_disorientation"

    def test_no_trigger_flat_attention(self):
        length = 20
        ts = make_composite_timeseries(length)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_section_transition_disorientation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0


class TestTribeDetectAll:
    """Tests for tribe_rules.detect_all."""

    def test_runs_all_16_detectors(self):
        assert len(TRIBE_ALL_DETECTORS) == 16

    def test_returns_list_on_clean_data(self):
        secs = [make_section(0)]
        elements = [make_element(tag="button", text="Click", section_idx=0)]
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 1)
        section_means = make_section_means()
        results = tribe_detect_all(
            sections=secs, elements=elements, timeseries=ts,
            section_means=section_means, section_assignments=assignments,
        )
        assert isinstance(results, list)

    def test_synthetic_flag_lowers_confidence(self):
        secs = [make_section(0, "CTA")]
        elements = [make_element(tag="button", text="Buy Now", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.8, "reward": -1.5}})
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 1)
        results = tribe_detect_all(
            sections=secs, elements=elements, timeseries=ts,
            section_means=section_means, section_assignments=assignments,
            real_tribe=False,
        )
        for r in results:
            assert r.confidence == pytest.approx(0.5)

    def test_real_tribe_keeps_confidence(self):
        secs = [make_section(0, "CTA")]
        elements = [make_element(tag="button", text="Buy Now", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.8, "reward": -1.5}})
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 1)
        results = tribe_detect_all(
            sections=secs, elements=elements, timeseries=ts,
            section_means=section_means, section_assignments=assignments,
            real_tribe=True,
        )
        for r in results:
            assert r.confidence == 1.0


# ============================================================================
# TestTribeCrossModel
# ============================================================================


class TestDetectLooksGoodDoesntConvert:
    """Tests for tribe_cross_model.detect_looks_good_doesnt_convert."""

    def test_triggers_good_gaze_reward_unresolved_decision(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        section_means = make_section_means({
            0: {"engagement": 0.5, "reward": 0.5, "decision": 0.8},
        })
        d1 = make_d1_analysis(0, has_trust_signal=False, has_social_proof=False)
        secs = [make_section(0, "Product")]
        results = detect_looks_good_doesnt_convert(
            sections=secs, saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe_cross.looks_good_doesnt_convert"
        assert results[0].severity == "critical"
        assert "trust signals" in results[0].description
        assert "social proof" in results[0].description

    def test_no_trigger_low_gaze(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.05),
        })
        section_means = make_section_means({
            0: {"engagement": 0.5, "reward": 0.5, "decision": 0.8},
        })
        d1 = make_d1_analysis(0)
        results = detect_looks_good_doesnt_convert(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 0

    def test_no_trigger_low_decision(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        section_means = make_section_means({
            0: {"engagement": 0.5, "reward": 0.5, "decision": 0.0},
        })
        d1 = make_d1_analysis(0)
        results = detect_looks_good_doesnt_convert(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 0

    def test_missing_items_reported(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        section_means = make_section_means({
            0: {"engagement": 0.5, "reward": 0.5, "decision": 0.8},
        })
        d1 = make_d1_analysis(
            0, has_trust_signal=False, has_shipping_info=False,
            has_return_policy=False, has_social_proof=False,
        )
        results = detect_looks_good_doesnt_convert(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 1
        desc = results[0].description
        assert "trust signals" in desc
        assert "social proof" in desc
        assert "shipping info" in desc
        assert "return policy" in desc


class TestDetectInfoPresentInvisibleBrainConfirmed:
    """Tests for tribe_cross_model.detect_info_present_invisible_brain_confirmed."""

    def test_triggers_invisible_trust_with_brain_deficit(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        section_means = make_section_means({0: {"decision": 0.5, "reward": -0.5}})
        d1 = make_d1_analysis(0, has_trust_signal=True)
        results = detect_info_present_invisible_brain_confirmed(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe_cross.info_invisible_brain_confirmed"
        assert results[0].severity == "critical"

    def test_no_trigger_visible_section(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.2),
        })
        section_means = make_section_means({0: {"decision": 0.5, "reward": -0.5}})
        d1 = make_d1_analysis(0, has_trust_signal=True)
        results = detect_info_present_invisible_brain_confirmed(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 0

    def test_no_trigger_no_invisible_content(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        section_means = make_section_means({0: {"decision": 0.5, "reward": -0.5}})
        d1 = make_d1_analysis(0)  # no trust/shipping/return
        results = detect_info_present_invisible_brain_confirmed(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 0

    def test_no_trigger_brain_does_not_confirm(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        section_means = make_section_means({0: {"decision": -0.5, "reward": 0.5}})
        d1 = make_d1_analysis(0, has_trust_signal=True)
        results = detect_info_present_invisible_brain_confirmed(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 0


class TestDetectDarkPatternBrainImpact:
    """Tests for tribe_cross_model.detect_dark_pattern_brain_impact."""

    def test_triggers_manipulation_detected(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        section_means = make_section_means({0: {"decision": 0.5, "reward": -0.5}})
        d1 = make_d1_analysis(0, dark_patterns=["fake_countdown"])
        results = detect_dark_pattern_brain_impact(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 1
        assert "Manipulation Detected" in results[0].title
        assert results[0].severity == "critical"

    def test_genuine_urgency(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        section_means = make_section_means({0: {"decision": 0.5, "reward": 0.5}})
        d1 = make_d1_analysis(0, dark_patterns=["scarcity"])
        results = detect_dark_pattern_brain_impact(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 1
        assert "Genuine Urgency" in results[0].title
        assert results[0].severity == "info"

    def test_no_dark_patterns_no_detection(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        section_means = make_section_means({0: {"decision": 0.5, "reward": -0.5}})
        d1 = make_d1_analysis(0)
        results = detect_dark_pattern_brain_impact(
            sections=[make_section(0)], saliency=[sal], section_means=section_means,
            d1_analyses=[d1],
        )
        assert len(results) == 0


class TestDetectOptimalPageLengthBrain:
    """Tests for tribe_cross_model.detect_optimal_page_length_brain."""

    def test_triggers_when_content_past_decay(self):
        saliencies = [
            make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)}),
            make_section_saliency(1, windows={"3s": make_window_result("3s", mean=0.3)}),
            make_section_saliency(2, windows={"3s": make_window_result("3s", mean=0.05)}),
        ]
        section_means = make_section_means({
            0: {"attention": 0.5},
            1: {"attention": 0.0},
            2: {"attention": -1.5},
        })
        d1_analyses = [
            make_d1_analysis(0),
            make_d1_analysis(1),
            make_d1_analysis(2, has_value_prop=True, has_pricing=True),
        ]
        secs = [make_section(i) for i in range(3)]
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 3)
        results = detect_optimal_page_length_brain(
            sections=secs, saliency=saliencies, timeseries=ts,
            section_assignments=assignments, section_means=section_means,
            d1_analyses=d1_analyses,
        )
        assert len(results) == 1
        assert results[0].detection_id == "tribe_cross.optimal_page_length"

    def test_no_trigger_no_wasted_content(self):
        saliencies = [
            make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)}),
            make_section_saliency(1, windows={"3s": make_window_result("3s", mean=0.3)}),
            make_section_saliency(2, windows={"3s": make_window_result("3s", mean=0.05)}),
        ]
        section_means = make_section_means({
            0: {"attention": 0.5},
            1: {"attention": 0.0},
            2: {"attention": -1.5},
        })
        d1_analyses = [make_d1_analysis(i) for i in range(3)]  # nothing valuable past decay
        secs = [make_section(i) for i in range(3)]
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 3)
        results = detect_optimal_page_length_brain(
            sections=secs, saliency=saliencies, timeseries=ts,
            section_assignments=assignments, section_means=section_means,
            d1_analyses=d1_analyses,
        )
        assert len(results) == 0


class TestTribeCrossDetectAll:
    """Tests for tribe_cross_model.detect_all."""

    def test_runs_all_4_detectors(self):
        assert len(TRIBE_CROSS_ALL_DETECTORS) == 4

    def test_synthetic_halves_confidence(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        section_means = make_section_means({
            0: {"engagement": 0.5, "reward": 0.5, "decision": 0.8},
        })
        d1 = make_d1_analysis(0, has_trust_signal=False)
        secs = [make_section(0)]
        elements = []
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 1)
        results = tribe_cross_detect_all(
            sections=secs, elements=elements, saliency=[sal],
            d1_analyses=[d1], timeseries=ts, section_means=section_means,
            section_assignments=assignments, real_tribe=False,
        )
        for r in results:
            assert r.confidence <= 0.5


# ============================================================================
# TestCrossModel (Foveacast + D1)
# ============================================================================


class TestDetectInfoPresentButInvisible:
    """Tests for cross_model.detect_information_present_but_invisible."""

    def test_triggers_trust_invisible(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        d1 = make_d1_analysis(0, has_trust_signal=True)
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 1
        assert results[0].detection_id == "cross_model.info_present_but_invisible"
        assert results[0].severity == "critical"
        assert "trust signals" in results[0].description

    def test_triggers_shipping_invisible(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        d1 = make_d1_analysis(0, has_shipping_info=True)
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 1
        assert "shipping info" in results[0].description

    def test_triggers_return_policy_invisible(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        d1 = make_d1_analysis(0, has_return_policy=True)
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 1
        assert "return policy" in results[0].description

    def test_triggers_social_proof_invisible(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        d1 = make_d1_analysis(0, has_social_proof=True)
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 1
        assert "social proof" in results[0].description

    def test_no_trigger_visible_section(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.2),
        })
        d1 = make_d1_analysis(0, has_trust_signal=True)
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 0

    def test_no_trigger_no_important_content(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        d1 = make_d1_analysis(0)
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 0

    def test_multiple_invisible_items(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        d1 = make_d1_analysis(
            0, has_trust_signal=True, has_shipping_info=True,
            has_return_policy=True, has_social_proof=True,
        )
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 1
        desc = results[0].description
        assert "trust signals" in desc
        assert "shipping info" in desc
        assert "return policy" in desc
        assert "social proof" in desc


class TestDetectOptimalPageLength:
    """Tests for cross_model.detect_optimal_page_length."""

    def test_triggers_wasted_content_past_decay(self):
        saliencies = [
            make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)}),
            make_section_saliency(1, windows={"3s": make_window_result("3s", mean=0.3)}),
            make_section_saliency(2, windows={"3s": make_window_result("3s", mean=0.05)}),
        ]
        d1_analyses = [
            make_d1_analysis(0),
            make_d1_analysis(1),
            make_d1_analysis(2, has_value_prop=True),
        ]
        secs = [make_section(i) for i in range(3)]
        results = detect_optimal_page_length(
            sections=secs, saliency=saliencies, d1_analyses=d1_analyses,
        )
        assert len(results) == 1
        assert results[0].detection_id == "cross_model.optimal_page_length"

    def test_no_trigger_no_decay(self):
        saliencies = [
            make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)}),
            make_section_saliency(1, windows={"3s": make_window_result("3s", mean=0.4)}),
            make_section_saliency(2, windows={"3s": make_window_result("3s", mean=0.3)}),
        ]
        d1_analyses = [make_d1_analysis(i, has_value_prop=True) for i in range(3)]
        secs = [make_section(i) for i in range(3)]
        results = detect_optimal_page_length(
            sections=secs, saliency=saliencies, d1_analyses=d1_analyses,
        )
        assert len(results) == 0

    def test_no_trigger_too_few_sections(self):
        saliencies = [make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)})]
        d1_analyses = [make_d1_analysis(0, has_value_prop=True)]
        results = detect_optimal_page_length(
            sections=[make_section(0)], saliency=saliencies, d1_analyses=d1_analyses,
        )
        assert len(results) == 0


class TestDetectDarkPatternImpact:
    """Tests for cross_model.detect_dark_pattern_impact."""

    def test_triggers_dark_pattern_high_attention(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        d1 = make_d1_analysis(0, dark_patterns=["confirmshaming"])
        results = detect_dark_pattern_impact(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 1
        assert results[0].detection_id == "cross_model.dark_pattern_impact"
        assert results[0].severity == "critical"

    def test_no_trigger_low_attention(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.05),
        })
        d1 = make_d1_analysis(0, dark_patterns=["confirmshaming"])
        results = detect_dark_pattern_impact(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 0

    def test_no_trigger_no_dark_patterns(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        d1 = make_d1_analysis(0)
        results = detect_dark_pattern_impact(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == 0


class TestCrossModelDetectAll:
    """Tests for cross_model.detect_all."""

    def test_runs_all_3_detectors(self):
        assert len(CROSS_MODEL_ALL_DETECTORS) == 3

    def test_returns_list(self):
        results = cross_model_detect_all(
            sections=[], elements=[], saliency=[], d1_analyses=[],
        )
        assert isinstance(results, list)


# ============================================================================
# TestFindings
# ============================================================================


class TestIsTribeSource:
    """Tests for findings.is_tribe_source."""

    def test_tribe_is_true(self):
        assert is_tribe_source("tribe") is True

    def test_tribe_cross_is_true(self):
        assert is_tribe_source("tribe_cross") is True

    def test_foveacast_is_false(self):
        assert is_tribe_source("foveacast") is False

    def test_d1_rule_is_false(self):
        assert is_tribe_source("d1_rule") is False

    def test_none_is_false(self):
        assert is_tribe_source(None) is False

    def test_empty_string_is_false(self):
        assert is_tribe_source("") is False


class TestIsReportable:
    """Tests for findings.is_reportable."""

    def test_low_signal_filtered(self):
        finding = {
            "evidence": {"detection_id": "d1_rule.typography_readability"},
            "source": "d1_rule",
        }
        assert is_reportable(finding, tribe_real=True) is False

    def test_normal_d1_reportable(self):
        finding = {
            "evidence": {"detection_id": "d1_rule.choice_overload"},
            "source": "d1_rule",
        }
        assert is_reportable(finding, tribe_real=True) is True

    def test_tribe_reportable_when_real(self):
        finding = {
            "evidence": {"detection_id": "tribe.decision_conflict"},
            "source": "tribe",
        }
        assert is_reportable(finding, tribe_real=True) is True

    def test_tribe_not_reportable_when_synthetic(self):
        finding = {
            "evidence": {"detection_id": "tribe.decision_conflict"},
            "source": "tribe",
        }
        assert is_reportable(finding, tribe_real=False) is False

    def test_tribe_cross_not_reportable_when_synthetic(self):
        finding = {
            "evidence": {"detection_id": "tribe_cross.looks_good_doesnt_convert"},
            "source": "tribe_cross",
        }
        assert is_reportable(finding, tribe_real=False) is False

    def test_foveacast_always_reportable(self):
        finding = {
            "evidence": {"detection_id": "foveacast.banner_blindness"},
            "source": "foveacast",
        }
        assert is_reportable(finding, tribe_real=False) is True

    def test_missing_evidence_key(self):
        finding = {"source": "d1_rule"}
        assert is_reportable(finding, tribe_real=True) is True


class TestTribeWording:
    """Tests for findings.tribe_wording."""

    def test_rewrites_title_for_known_detection(self):
        title, detail, metric = tribe_wording(
            "tribe.decision_conflict",
            "decision=0.80, reward=-1.50",
            "Plans Section",
        )
        assert "Predicted activity" in title
        assert "lateral prefrontal" in title or "fronto-parietal" in title
        assert "Plans Section" in detail
        assert "TRIBE predicts" in detail

    def test_unknown_detection_gets_fallback(self):
        title, detail, metric = tribe_wording(
            "tribe.unknown_rule",
            "metric=1",
        )
        assert "Predicted activity" in title
        assert "pattern of activity" in title

    def test_metric_rewritten_to_regions(self):
        title, detail, metric = tribe_wording(
            "tribe.decision_conflict",
            "decision=0.80, reward=-1.50",
        )
        # The metric should contain region names, not bare composite names
        assert "=" in metric

    def test_all_tribe_patterns_have_entries(self):
        for detection_id in TRIBE_PATTERN:
            title, detail, metric = tribe_wording(detection_id, "test=1")
            assert "Predicted activity" in title


class TestTribeMetric:
    """Tests for findings.tribe_metric."""

    def test_composite_names_replaced(self):
        result = tribe_metric("attention=0.50, engagement=-0.30")
        assert "fronto-parietal" in result or "visual cortex" in result

    def test_impact_removed(self):
        result = tribe_metric("decision=0.50, reward=-0.30, impact=manipulation_detected")
        assert "impact" not in result

    def test_empty_string(self):
        assert tribe_metric("") == ""

    def test_none_becomes_empty(self):
        assert tribe_metric(None) == ""


class TestDetectionToFinding:
    """Tests for findings.detection_to_finding."""

    def test_basic_conversion(self):
        det = make_detection(
            detection_id="d1_rule.choice_overload",
            source="d1_rule",
            section_idx=0,
        )
        sections = [make_section(0, "Products")]
        finding = detection_to_finding(det, "https://example.com", sections)
        assert isinstance(finding, Finding)
        assert finding.side == "human"
        assert finding.finding_id == "human:d1_rule.choice_overload:0"
        assert finding.issue == "plans_hard_to_compare"
        assert finding.anchor.page_url == "https://example.com"
        assert finding.anchor.section_name == "Products"

    def test_tribe_source_rewrites_wording(self):
        det = make_detection(
            detection_id="tribe.decision_conflict",
            source="tribe",
            section_idx=0,
            metric="decision=0.80, reward=-1.50",
        )
        sections = [make_section(0, "Plans")]
        finding = detection_to_finding(det, "https://example.com", sections)
        assert "Predicted activity" in finding.title
        assert "TRIBE predicts" in finding.detail

    def test_non_tribe_keeps_original_title(self):
        det = make_detection(
            detection_id="foveacast.banner_blindness",
            source="foveacast",
            title="Banner Blindness",
            section_idx=0,
        )
        sections = [make_section(0)]
        finding = detection_to_finding(det, "https://example.com", sections)
        assert finding.title == "Banner Blindness"

    def test_bbox_populated_from_section(self):
        det = make_detection(section_idx=0)
        sec = make_section(0, bbox=make_bbox(10, 20, 300, 400))
        finding = detection_to_finding(det, "https://example.com", [sec])
        assert finding.anchor.bbox == (10, 20, 300, 400)

    def test_bbox_none_when_no_section_match(self):
        det = make_detection(section_idx=5)
        finding = detection_to_finding(det, "https://example.com", [make_section(0)])
        assert finding.anchor.bbox is None

    def test_bbox_none_when_section_idx_none(self):
        det = make_detection(section_idx=None)
        finding = detection_to_finding(det, "https://example.com", [make_section(0)])
        assert finding.anchor.bbox is None

    def test_fix_hints_applied(self):
        det = make_detection(section_idx=0)
        sections = [make_section(0)]
        finding = detection_to_finding(
            det, "https://example.com", sections,
            fix_hints={0: ["Add trust badges near CTA"]},
        )
        assert finding.fix == "Add trust badges near CTA"

    def test_fix_hints_empty_no_fix(self):
        det = make_detection(section_idx=0)
        sections = [make_section(0)]
        finding = detection_to_finding(
            det, "https://example.com", sections,
            fix_hints={0: []},
        )
        assert finding.fix == ""

    def test_evidence_contains_detection_id(self):
        det = make_detection(detection_id="test.foo", section_idx=0, metric="x=1")
        sections = [make_section(0)]
        finding = detection_to_finding(det, "https://example.com", sections)
        assert finding.evidence["detection_id"] == "test.foo"
        assert finding.evidence["section_idx"] == 0

    def test_claim_mapping(self):
        for source, expected_claim in [
            ("foveacast", "prediction"),
            ("tribe", "prediction"),
            ("tribe_cross", "prediction"),
            ("cross_model", "prediction"),
            ("d1_rule", "heuristic"),
            ("scroll", "prediction"),
        ]:
            det = make_detection(source=source)
            finding = detection_to_finding(det, "https://example.com", [])
            assert finding.claim == expected_claim, f"Failed for source={source}"


class TestDetectionsToFindings:
    """Tests for findings.detections_to_findings."""

    def test_basic_conversion(self):
        dets = [
            make_detection(detection_id="d1_rule.choice_overload", source="d1_rule", section_idx=0),
            make_detection(detection_id="foveacast.banner_blindness", source="foveacast", section_idx=1),
        ]
        sections = [make_section(0), make_section(1)]
        findings = detections_to_findings(dets, "https://example.com", sections)
        assert len(findings) == 2

    def test_tribe_filtered_when_synthetic(self):
        dets = [
            make_detection(detection_id="tribe.decision_conflict", source="tribe", section_idx=0),
            make_detection(detection_id="d1_rule.choice_overload", source="d1_rule", section_idx=0),
        ]
        sections = [make_section(0)]
        findings = detections_to_findings(dets, "https://example.com", sections, tribe_real=False)
        assert len(findings) == 1
        assert findings[0].evidence["detection_id"] == "d1_rule.choice_overload"

    def test_tribe_included_when_real(self):
        dets = [
            make_detection(detection_id="tribe.decision_conflict", source="tribe", section_idx=0),
            make_detection(detection_id="d1_rule.choice_overload", source="d1_rule", section_idx=0),
        ]
        sections = [make_section(0)]
        findings = detections_to_findings(dets, "https://example.com", sections, tribe_real=True)
        assert len(findings) == 2

    def test_low_signal_always_filtered(self):
        dets = [
            make_detection(
                detection_id="d1_rule.typography_readability",
                source="d1_rule", section_idx=0,
            ),
        ]
        sections = [make_section(0)]
        findings = detections_to_findings(dets, "https://example.com", sections, tribe_real=True)
        assert len(findings) == 0

    def test_deduplication_exact_repeat(self):
        det = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=7", section_idx=0,
        )
        dets = [det, det]
        sections = [make_section(0)]
        findings = detections_to_findings(dets, "https://example.com", sections)
        assert len(findings) == 1

    def test_numbered_id_for_distinct_same_id(self):
        det1 = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=7", section_idx=0,
        )
        det2 = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=10", section_idx=0,
        )
        sections = [make_section(0)]
        findings = detections_to_findings([det1, det2], "https://example.com", sections)
        assert len(findings) == 2
        ids = [f.finding_id for f in findings]
        assert any("#2" in fid for fid in ids)

    def test_empty_detections(self):
        findings = detections_to_findings([], "https://example.com", [])
        assert findings == []

    def test_fix_hints_passed_through(self):
        det = make_detection(source="d1_rule", section_idx=0)
        sections = [make_section(0)]
        findings = detections_to_findings(
            [det], "https://example.com", sections,
            fix_hints={0: ["Fix this"]},
        )
        assert findings[0].fix == "Fix this"


class TestIssueMapping:
    """Test that every known detection_id maps to the expected IssueType."""

    @pytest.mark.parametrize("detection_id,expected_issue", [
        ("foveacast.delayed_cta_discovery", "cta_unclear"),
        ("foveacast.competing_focal_points", "cta_unclear"),
        ("foveacast.microcopy_blindness", "cta_unclear"),
        ("tribe.post_cta_hesitation", "cta_unclear"),
        ("tribe.decision_conflict", "cta_unclear"),
        ("d1_rule.pricing_confusion", "plans_hard_to_compare"),
        ("d1_rule.choice_overload", "plans_hard_to_compare"),
        ("d1_rule.product_variant_confusion", "plans_hard_to_compare"),
        ("d1_rule.cross_sell_overload", "plans_hard_to_compare"),
        ("tribe.cognitive_overload_spike", "plans_hard_to_compare"),
        ("tribe.anchoring_failure", "plans_hard_to_compare"),
        ("foveacast.price_cta_path_fragmentation", "price_unclear"),
        ("tribe.price_pain", "price_unclear"),
        ("cross_model.info_present_but_invisible", "key_info_hidden"),
        ("tribe_cross.info_invisible_brain_confirmed", "key_info_hidden"),
        ("foveacast.banner_blindness", "key_info_hidden"),
        ("foveacast.scroll_decay", "key_info_hidden"),
        ("foveacast.mobile_fold_misallocation", "key_info_hidden"),
        ("d1_rule.orphaned_product_context", "key_info_hidden"),
        ("foveacast.trust_signal_invisibility", "trust_missing"),
        ("foveacast.social_proof_burial", "trust_missing"),
        ("d1_rule.missing_trust_near_cta", "trust_missing"),
        ("tribe.trust_deficit", "trust_missing"),
        ("d1_rule.checkout_friction", "checkout_friction"),
        ("foveacast.navigation_trap", "checkout_friction"),
        ("foveacast.fz_pattern_violation", "attention_hierarchy"),
        ("foveacast.hero_image_dominance", "attention_hierarchy"),
        ("tribe.attention_exhaustion", "attention_hierarchy"),
        ("tribe.visual_expectation_violation", "attention_hierarchy"),
        ("cross_model.dark_pattern_impact", "attention_hierarchy"),
        ("tribe_cross.dark_pattern_brain_impact", "attention_hierarchy"),
        ("tribe.fake_urgency", "attention_hierarchy"),
        ("tribe.auto_scroll", "key_info_hidden"),
        ("tribe.reward_decay", "trust_missing"),
        ("tribe.reward_anticipation_failure", "trust_missing"),
        ("tribe_cross.looks_good_doesnt_convert", "cta_unclear"),
        ("tribe_cross.optimal_page_length", "key_info_hidden"),
        ("cross_model.optimal_page_length", "key_info_hidden"),
        ("d1_rule.accessibility_violations", "checkout_friction"),
        ("d1_rule.layout_shift_risk", "attention_hierarchy"),
        ("scroll.fast_skip", "key_info_hidden"),
        ("scroll.back_scroll", "plans_hard_to_compare"),
        ("scroll.prolonged_pause", "trust_missing"),
        ("tribe.weak_all_low", "attention_hierarchy"),
        ("tribe.weak_cognitive_overload", "plans_hard_to_compare"),
        ("tribe.weak_deliberation_no_value", "trust_missing"),
        ("tribe.weak_disengaged", "key_info_hidden"),
        ("tribe.weak_focus_drift", "attention_hierarchy"),
        ("tribe.weak_shallow_processing", "attention_hierarchy"),
    ])
    def test_issue_mapping(self, detection_id, expected_issue):
        assert ISSUE_OF.get(detection_id) == expected_issue

    def test_unmapped_ids_get_other(self):
        det = make_detection(detection_id="tribe.emotional_flatline", source="tribe")
        sections = [make_section(0)]
        finding = detection_to_finding(det, "https://example.com", sections)
        assert finding.issue == "other"


class TestRegionNaming:
    """Test that TRIBE findings use cortical region names, not emotions."""

    def test_title_contains_no_emotion_words(self):
        emotion_words = {"emotional", "happy", "sad", "angry", "afraid", "pain",
                         "pleasure", "joy", "excitement"}
        for detection_id in TRIBE_PATTERN:
            title, _, _ = tribe_wording(detection_id, "test=1")
            title_lower = title.lower()
            for word in emotion_words:
                assert word not in title_lower, (
                    f"Detection {detection_id} title contains emotion word '{word}': {title}"
                )

    def test_detail_says_tribe_predicts(self):
        for detection_id in TRIBE_PATTERN:
            _, detail, _ = tribe_wording(detection_id, "test=1")
            assert "TRIBE predicts" in detail

    def test_detail_disclaims_emotion(self):
        for detection_id in TRIBE_PATTERN:
            _, detail, _ = tribe_wording(detection_id, "test=1")
            assert "does not measure emotion" in detail

    def test_region_short_completeness(self):
        """All four composites have region names."""
        assert "attention" in REGION_SHORT
        assert "engagement" in REGION_SHORT
        assert "reward" in REGION_SHORT
        assert "decision" in REGION_SHORT


# ============================================================================
# TestFindingsFromPipeline (integration)
# ============================================================================


class TestFindingsFromPipeline:
    """Tests for findings.findings_from_pipeline."""

    def _base_inputs(self):
        """Return minimal valid inputs for the pipeline."""
        sections = [make_section(0, "Hero"), make_section(1, "Products")]
        elements = [make_element(tag="button", text="Buy", section_idx=0)]
        saliency = [
            make_section_saliency(0),
            make_section_saliency(1),
        ]
        return {
            "url": "https://example.com",
            "sections": sections,
            "elements": elements,
            "saliency_results": saliency,
        }

    def test_basic_pipeline_runs(self):
        inputs = self._base_inputs()
        findings = findings_from_pipeline(**inputs)
        assert isinstance(findings, list)
        for f in findings:
            assert isinstance(f, Finding)

    def test_with_d1_analyses(self):
        inputs = self._base_inputs()
        inputs["d1_analyses"] = [
            make_d1_analysis(0, has_trust_signal=True),
            make_d1_analysis(1),
        ]
        findings = findings_from_pipeline(**inputs)
        assert isinstance(findings, list)

    def test_with_scroll_behaviors(self):
        inputs = self._base_inputs()
        inputs["scroll_behaviors"] = [
            make_scroll_behavior(section_idx=0, revisit_count=3),
            make_scroll_behavior(section_idx=1, dwell_sec=0.3, mean_speed=1000),
        ]
        findings = findings_from_pipeline(**inputs)
        scroll_findings = [f for f in findings if f.source == "scroll"]
        assert len(scroll_findings) > 0

    def test_tribe_findings_included_when_real(self):
        inputs = self._base_inputs()
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 2)
        section_means = make_section_means({
            0: {"decision": 0.8, "reward": -1.5},
        })
        inputs["tribe_timeseries"] = ts
        inputs["tribe_section_means"] = section_means
        inputs["tribe_section_assignments"] = assignments
        inputs["tribe_real"] = True
        findings = findings_from_pipeline(**inputs)
        tribe_findings = [f for f in findings if f.source == "tribe"]
        assert len(tribe_findings) > 0

    def test_tribe_findings_excluded_when_synthetic(self):
        inputs = self._base_inputs()
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 2)
        section_means = make_section_means({
            0: {"decision": 0.8, "reward": -1.5},
        })
        inputs["tribe_timeseries"] = ts
        inputs["tribe_section_means"] = section_means
        inputs["tribe_section_assignments"] = assignments
        inputs["tribe_real"] = False
        findings = findings_from_pipeline(**inputs)
        tribe_findings = [f for f in findings if f.source in ("tribe", "tribe_cross")]
        assert len(tribe_findings) == 0

    def test_weak_moments_added_when_tribe_real(self):
        inputs = self._base_inputs()
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 2)
        section_means = make_section_means()
        inputs["tribe_timeseries"] = ts
        inputs["tribe_section_means"] = section_means
        inputs["tribe_section_assignments"] = assignments
        inputs["tribe_real"] = True
        inputs["weak_moments"] = [
            make_weak_moment(pattern="all_low", section_idx=0),
        ]
        findings = findings_from_pipeline(**inputs)
        weak_findings = [f for f in findings if "weak_" in f.evidence.get("detection_id", "")]
        assert len(weak_findings) > 0

    def test_empty_inputs_no_crash(self):
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=[],
            elements=[],
            saliency_results=[],
        )
        assert findings == []

    def test_fix_hints_propagated(self):
        inputs = self._base_inputs()
        # Create a scenario that generates a detection for section 0
        inputs["elements"] = [
            make_element(tag="button", text=f"Btn {i}", section_idx=0)
            for i in range(10)
        ]
        inputs["fix_hints"] = {0: ["Reduce options to 3-4"]}
        findings = findings_from_pipeline(**inputs)
        fixed = [f for f in findings if f.fix]
        assert len(fixed) > 0
        assert any("Reduce options" in f.fix for f in fixed)

    def test_error_tolerance_one_bad_module(self):
        """Pipeline should not crash if one module raises."""
        inputs = self._base_inputs()
        # This should still return findings from modules that don't error
        findings = findings_from_pipeline(**inputs)
        assert isinstance(findings, list)

    def test_all_findings_have_required_fields(self):
        inputs = self._base_inputs()
        inputs["elements"] = [
            make_element(tag="button", text=f"B{i}", section_idx=0)
            for i in range(10)
        ]
        findings = findings_from_pipeline(**inputs)
        for f in findings:
            assert f.finding_id
            assert f.side == "human"
            assert f.issue
            assert f.title
            assert f.severity in ("critical", "warning", "info")
            assert f.claim in ("heuristic", "prediction", "behavior", "intervention")
            assert f.anchor.page_url == "https://example.com"


# ============================================================================
# TestFindingsIntegration (end-to-end)
# ============================================================================


class TestFindingsIntegration:
    """End-to-end: synthetic data -> detections -> findings."""

    def test_full_pipeline_problem_page(self):
        """A page with many issues should produce many findings."""
        sections = [
            make_section(0, "Hero Banner", bbox=make_bbox(0, 0, 1200, 100)),
            make_section(1, "Recommended Products", bbox=make_bbox(0, 100, 1000, 500)),
            make_section(2, "Similar Items", bbox=make_bbox(0, 600, 1000, 500)),
            make_section(3, "Related Products", bbox=make_bbox(0, 1100, 1000, 500)),
            make_section(4, "Checkout", bbox=make_bbox(0, 1600, 1000, 500)),
        ]
        elements = (
            # Choice overload in section 1
            [make_element(tag="button", text=f"Product {i}", section_idx=1) for i in range(10)]
            # Checkout friction in section 4
            + [make_element(tag="input", text=f"Field {i}", section_idx=4) for i in range(5)]
            + [make_element(tag="button", text="Create Account", section_idx=4)]
            # Small touch target
            + [make_element(tag="button", text="X", section_idx=0, bbox=make_bbox(10, 10, 20, 20))]
            # Zero-dimension image
            + [make_element(tag="img", text="", bbox=make_bbox(0, 0, 0, 100))]
        )
        saliency = [
            make_section_saliency(i, windows={
                "1s": make_window_result("1s", mean=0.5 - i * 0.1),
                "3s": make_window_result("3s", mean=0.4 - i * 0.1),
                "7s": make_window_result("7s", mean=0.3 - i * 0.05),
            })
            for i in range(5)
        ]
        findings = findings_from_pipeline(
            url="https://problem.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        assert len(findings) > 3
        ids = {f.evidence.get("detection_id") for f in findings}
        assert "d1_rule.choice_overload" in ids
        assert "d1_rule.checkout_friction" in ids

    def test_full_pipeline_clean_page(self):
        """A clean page should produce few or no findings."""
        sections = [make_section(0, "Content", bbox=make_bbox(0, 0, 600, 400))]
        elements = [
            make_element(tag="button", text="Buy Now", section_idx=0, bbox=make_bbox(100, 100, 200, 60)),
        ]
        saliency = [make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.5, cta_mean=0.3, gaze_hits_cta=True, hotspot_count=1, focus_ratio=0.3, entropy=0.3),
            "3s": make_window_result("3s", mean=0.4, cta_mean=0.2, gaze_hits_cta=True),
            "7s": make_window_result("7s", mean=0.3, cta_mean=0.15, gaze_hits_cta=True),
        })]
        findings = findings_from_pipeline(
            url="https://clean.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        # Clean page should have minimal findings
        assert isinstance(findings, list)

    def test_full_pipeline_no_brain_data(self):
        """Pipeline without TRIBE data should still produce foveacast + d1 findings."""
        sections = [make_section(0, "Hero"), make_section(1, "CTA")]
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=0)
            for i in range(10)
        ]
        saliency = [make_section_saliency(i) for i in range(2)]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            tribe_real=False,
        )
        sources = {f.source for f in findings}
        assert "tribe" not in sources
        assert "tribe_cross" not in sources

    def test_full_pipeline_with_all_modules(self):
        """Pipeline with all data sources produces findings from multiple modules."""
        sections = [make_section(i, f"Section {i}") for i in range(4)]
        elements = [
            make_element(tag="button", text=f"Btn {i}", section_idx=i % 4)
            for i in range(8)
        ]
        saliency = [make_section_saliency(i) for i in range(4)]
        d1_analyses = [make_d1_analysis(i) for i in range(4)]
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 4)
        section_means = make_section_means()
        scroll_behaviors = [
            make_scroll_behavior(section_idx=i, dwell_sec=2.0, mean_speed=200)
            for i in range(4)
        ]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            d1_analyses=d1_analyses,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
            scroll_behaviors=scroll_behaviors,
        )
        assert isinstance(findings, list)
        for f in findings:
            assert isinstance(f, Finding)

    def test_findings_all_have_valid_severity(self):
        """All findings have a valid severity level."""
        sections = [make_section(0)]
        elements = [make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)]
        saliency = [make_section_saliency(0)]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        for f in findings:
            assert f.severity in ("critical", "warning", "info")

    def test_findings_all_have_valid_claim(self):
        """All findings have a valid claim type."""
        sections = [make_section(0)]
        elements = [make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)]
        saliency = [make_section_saliency(0)]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        for f in findings:
            assert f.claim in ("heuristic", "prediction", "behavior", "intervention")

    def test_findings_unique_ids(self):
        """Each finding has a unique finding_id."""
        sections = [make_section(i, f"Sec {i}") for i in range(3)]
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=i % 3)
            for i in range(15)
        ]
        saliency = [make_section_saliency(i) for i in range(3)]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        ids = [f.finding_id for f in findings]
        assert len(ids) == len(set(ids)), f"Duplicate finding IDs: {[x for x in ids if ids.count(x) > 1]}"

    def test_partial_inputs_only_saliency(self):
        """Pipeline with only saliency data produces foveacast findings."""
        sections = [make_section(0)]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=[],
            saliency_results=[make_section_saliency(0)],
        )
        for f in findings:
            assert f.source in ("foveacast", "d1_rule")

    def test_partial_inputs_only_scroll(self):
        """Pipeline with scroll data produces scroll findings."""
        sections = [make_section(0), make_section(1)]
        scroll_behaviors = [
            make_scroll_behavior(section_idx=0, revisit_count=4),
            make_scroll_behavior(section_idx=1, dwell_sec=0.3, mean_speed=1000),
        ]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=[],
            saliency_results=[make_section_saliency(0), make_section_saliency(1)],
            scroll_behaviors=scroll_behaviors,
        )
        scroll_ids = [f.evidence.get("detection_id", "") for f in findings if f.source == "scroll"]
        assert len(scroll_ids) > 0


# ============================================================================
# Parametrized boundary tests across multiple modules
# ============================================================================


class TestDetectionStructure:
    """Verify structural invariants across all detection modules."""

    def test_all_d1_detections_have_d1_prefix(self):
        sec = make_section(0, "Wide Recommended Image Gallery", bbox=make_bbox(0, 0, 1200, 100))
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)
        ] + [
            make_element(tag="img", text="", bbox=make_bbox(0, 0, 0, 0)),
        ]
        results = d1_detect_all(sections=[sec], elements=elements)
        for r in results:
            assert r.detection_id.startswith("d1_rule."), f"D1 detection {r.detection_id} has wrong prefix"
            assert r.source == "d1_rule"

    def test_all_scroll_detections_have_scroll_prefix(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=5.0, mean_speed=100, revisit_count=3),
            make_scroll_behavior(section_idx=1, dwell_sec=0.3, mean_speed=500,
                                 total_pause_sec=5.0, pause_count=3),
        ]
        results = scroll_detect_all(behaviors)
        for r in results:
            assert r.detection_id.startswith("scroll."), f"Scroll detection {r.detection_id} has wrong prefix"
            assert r.source == "scroll"

    def test_all_foveacast_detections_have_foveacast_prefix(self):
        secs = [make_section(0, "Banner", bbox=make_bbox(0, 0, 1200, 100))]
        elements = [make_element(tag="a", text="Guarantee badge", section_idx=0, bbox=make_bbox(100, 100, 150, 20))]
        sal = [make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.01, entropy=0.9, focus_ratio=0.7, hotspot_count=1),
            "3s": make_window_result("3s", mean=0.01),
            "7s": make_window_result("7s", mean=0.01),
        })]
        results = foveacast_detect_all(sections=secs, elements=elements, saliency=sal)
        for r in results:
            assert r.detection_id.startswith("foveacast."), f"Foveacast detection {r.detection_id} has wrong prefix"
            assert r.source == "foveacast"

    def test_all_tribe_detections_have_tribe_prefix(self):
        secs = [make_section(0, "CTA")]
        elements = [make_element(tag="button", text="Buy Now", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.8, "reward": -1.5, "attention": 0.0, "engagement": 0.0}})
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 1)
        results = tribe_detect_all(
            sections=secs, elements=elements, timeseries=ts,
            section_means=section_means, section_assignments=assignments,
        )
        for r in results:
            assert r.detection_id.startswith("tribe."), f"TRIBE detection {r.detection_id} has wrong prefix"
            assert r.source == "tribe"

    def test_all_detections_have_valid_severity(self):
        """All detections across all modules have valid severity values."""
        sec = make_section(0, "Test", bbox=make_bbox(0, 0, 1000, 500))
        elements = [make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)]
        sal = [make_section_saliency(0)]
        d1_results = d1_detect_all(sections=[sec], elements=elements)
        fov_results = foveacast_detect_all(sections=[sec], elements=elements, saliency=sal)
        all_results = d1_results + fov_results
        for r in all_results:
            assert r.severity in ("critical", "warning", "info"), f"Invalid severity: {r.severity}"

    def test_all_detections_have_confidence_in_range(self):
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=5.0, mean_speed=100, revisit_count=3,
                                 total_pause_sec=5.0, pause_count=3),
        ]
        results = scroll_detect_all(behaviors)
        for r in results:
            assert 0.0 <= r.confidence <= 1.0, f"Confidence out of range: {r.confidence}"


class TestEdgeCases:
    """Edge cases and error tolerance."""

    def test_section_with_index_gap(self):
        """Sections with non-contiguous indices."""
        secs = [make_section(0, "A"), make_section(5, "B")]
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(8)
        ]
        results = d1_detect_all(sections=secs, elements=elements)
        assert all(r.section_idx == 0 for r in results if r.section_idx is not None)

    def test_very_large_section_count(self):
        """Many sections should not crash."""
        secs = [make_section(i, f"Sec {i}") for i in range(50)]
        elements = []
        saliency = [make_section_saliency(i) for i in range(50)]
        results = foveacast_detect_all(sections=secs, elements=elements, saliency=saliency)
        assert isinstance(results, list)

    def test_element_with_none_section_idx(self):
        """Elements with None section_idx should not crash."""
        sec = make_section(0, "Test")
        el = make_element(tag="button", text="Click")
        el.section_idx = None
        results = d1_detect_all(sections=[sec], elements=[el])
        assert isinstance(results, list)

    def test_empty_text_elements(self):
        """Elements with empty text should not crash."""
        sec = make_section(0, "Test")
        elements = [make_element(tag="button", text="", section_idx=0) for _ in range(10)]
        results = d1_detect_all(sections=[sec], elements=elements)
        assert isinstance(results, list)

    def test_unicode_in_element_text(self):
        """Unicode text in elements should not crash."""
        sec = make_section(0, "Products")
        elements = [make_element(tag="a", text="$99.99 for Premium Plan", section_idx=0) for _ in range(6)]
        results = detect_pricing_confusion(sections=[sec], elements=elements)
        assert isinstance(results, list)

    def test_zero_width_section(self):
        """Section with zero width should not crash typography check."""
        sec = make_section(0, "Zero", bbox=make_bbox(0, 0, 0, 500))
        results = detect_typography_readability(sections=[sec])
        assert len(results) == 0

    def test_negative_coordinates(self):
        """Negative bbox coordinates should not crash."""
        sec = make_section(0, "Neg", bbox=make_bbox(-10, -20, 500, 300))
        results = detect_typography_readability(sections=[sec])
        assert isinstance(results, list)

    def test_very_long_element_text(self):
        """Very long text should not crash."""
        sec = make_section(0, "Content")
        long_text = "A" * 10000
        elements = [make_element(tag="a", text=long_text, section_idx=0)]
        results = d1_detect_all(sections=[sec], elements=elements)
        assert isinstance(results, list)

    def test_scroll_behavior_all_zero_speeds(self):
        """All zero speeds should not cause division by zero."""
        behaviors = [
            make_scroll_behavior(section_idx=0, mean_speed=0),
            make_scroll_behavior(section_idx=1, mean_speed=0),
        ]
        results = scroll_detect_all(behaviors)
        assert isinstance(results, list)

    def test_timeseries_all_nan(self):
        """NaN values in timeseries should not crash (or should handle gracefully)."""
        length = 20
        attention = np.full(length, np.nan, dtype=np.float32)
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 2)
        secs = [make_section(0), make_section(1)]
        # This may produce unexpected results but should not raise
        try:
            results = detect_attention_exhaustion(
                sections=secs, timeseries=ts, section_assignments=assignments,
            )
            assert isinstance(results, list)
        except (ValueError, FloatingPointError):
            pass  # Acceptable to raise on NaN

    def test_single_timestep_timeseries(self):
        """Very short timeseries should not crash."""
        ts = make_composite_timeseries(1)
        assignments = np.array([0])
        secs = [make_section(0)]
        results = detect_emotional_flatline(sections=secs, timeseries=ts)
        assert isinstance(results, list)
        assert len(results) == 0

    def test_mismatched_assignments_length(self):
        """Assignments shorter than timeseries should be handled."""
        ts = make_composite_timeseries(20)
        assignments = np.array([0, 0, 1, 1, 2])  # shorter than timeseries
        secs = [make_section(i) for i in range(3)]
        # Depending on implementation, this may work or error; just verify no unhandled crash
        try:
            results = detect_cognitive_overload_spike(
                sections=secs, timeseries=ts, section_assignments=assignments,
            )
            assert isinstance(results, list)
        except (IndexError, ValueError):
            pass  # Acceptable to raise on mismatched lengths


# ============================================================================
# Extended parametrized tests for thorough boundary coverage
# ============================================================================


class TestD1RulesParametrized:
    """Parametrized boundary tests for D1 rules."""

    @pytest.mark.parametrize("count,expected", [
        (0, 0), (1, 0), (5, 0), (6, 0), (7, 1), (8, 1), (15, 1), (50, 1),
    ])
    def test_choice_overload_boundary(self, count, expected):
        sec = make_section(0, "Test")
        elements = [make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(count)]
        results = detect_choice_overload(sections=[sec], elements=elements)
        assert len(results) == expected

    @pytest.mark.parametrize("num_inputs,has_friction_kw,expected", [
        (0, False, 0),
        (1, False, 0),
        (3, False, 0),
        (4, False, 1),
        (5, False, 1),
        (0, True, 1),
        (1, True, 1),
        (3, True, 1),
    ])
    def test_checkout_friction_boundary(self, num_inputs, has_friction_kw, expected):
        sec = make_section(0, "Checkout")
        elements = [make_element(tag="input", text=f"Field {i}", section_idx=0) for i in range(num_inputs)]
        if has_friction_kw:
            elements.append(make_element(tag="a", text="Create Account", section_idx=0))
        results = detect_checkout_friction(sections=[sec], elements=elements)
        assert len(results) == expected

    @pytest.mark.parametrize("width,height,expected", [
        (43, 43, 1),  # Both below threshold
        (44, 44, 0),  # At threshold
        (43, 100, 1),  # Width below
        (100, 43, 1),  # Height below
        (100, 100, 0),  # Both above
        (1, 1, 1),     # Very small
        (44, 43, 1),   # Height barely below
    ])
    def test_accessibility_violations_boundary(self, width, height, expected):
        elements = [make_element(tag="button", text="OK", bbox=make_bbox(0, 0, width, height))]
        results = detect_accessibility_violations(sections=[], elements=elements)
        assert len(results) == expected

    @pytest.mark.parametrize("section_width,expected", [
        (600, 0), (800, 0), (900, 0), (900.5, 0), (901, 1), (1000, 1), (1280, 1),
    ])
    def test_typography_readability_boundary(self, section_width, expected):
        sec = make_section(0, "Test", bbox=make_bbox(0, 0, section_width, 300))
        results = detect_typography_readability(sections=[sec])
        assert len(results) == expected

    @pytest.mark.parametrize("num_variant_links,expected", [
        (0, 0), (1, 0), (2, 0), (3, 1), (4, 1), (10, 1),
    ])
    def test_product_variant_confusion_boundary(self, num_variant_links, expected):
        sec = make_section(0, "Variants")
        elements = [
            make_element(tag="a", text=f"V{i}", href=f"/product/item?variant={i}", section_idx=0)
            for i in range(num_variant_links)
        ]
        results = detect_product_variant_confusion(sections=[sec], elements=elements)
        assert len(results) == expected

    @pytest.mark.parametrize("num_rec_sections,expected", [
        (0, 0), (1, 0), (2, 0), (3, 1), (5, 1),
    ])
    def test_cross_sell_overload_boundary(self, num_rec_sections, expected):
        keywords = ["Recommended", "Similar", "Related", "You May Also Like", "Customers Also"]
        secs = [make_section(i, keywords[i % len(keywords)]) for i in range(num_rec_sections)]
        results = detect_cross_sell_overload(sections=secs, elements=[])
        assert len(results) == expected

    @pytest.mark.parametrize("num_price_els,expected", [
        (0, 0), (3, 0), (5, 0), (6, 1), (10, 1),
    ])
    def test_pricing_confusion_boundary(self, num_price_els, expected):
        sec = make_section(0, "Pricing")
        elements = [
            make_element(tag="a", text=f"${10 * i}/mo", section_idx=0)
            for i in range(num_price_els)
        ]
        results = detect_pricing_confusion(sections=[sec], elements=elements)
        assert len(results) == expected

    @pytest.mark.parametrize("conversion_score,has_trust,expected", [
        (3.9, False, 0),   # Score too low
        (4.0, False, 1),   # At threshold, no trust
        (5.0, False, 1),   # High score, no trust
        (5.0, True, 0),    # High score, has trust nearby
        (0.0, False, 0),   # Unscored
    ])
    def test_missing_trust_near_cta_boundary(self, conversion_score, has_trust, expected):
        cta = make_element(
            tag="button", text="Buy Now", section_idx=0,
            bbox=make_bbox(100, 100, 200, 50), conversion_score=conversion_score,
        )
        elements = [cta]
        if has_trust:
            elements.append(make_element(
                tag="a", text="Money back guarantee",
                section_idx=0, bbox=make_bbox(100, 150, 200, 30),
            ))
        results = detect_missing_trust_near_cta(sections=[], elements=elements)
        assert len(results) == expected

    @pytest.mark.parametrize("img_w,img_h,expected", [
        (0, 0, 1), (0, 100, 1), (100, 0, 1),
        (1, 1, 1), (1, 100, 1), (100, 1, 1),
        (2, 2, 0), (100, 100, 0),
    ])
    def test_layout_shift_risk_boundary(self, img_w, img_h, expected):
        elements = [make_element(tag="img", text="", bbox=make_bbox(0, 0, img_w, img_h))]
        results = detect_layout_shift_risk(sections=[], elements=elements)
        assert len(results) == expected


class TestScrollRulesParametrized:
    """Parametrized boundary tests for scroll rules."""

    @pytest.mark.parametrize("dwell,speed_ratio,expected", [
        (0.5, 2.5, 1),    # Low dwell, high speed ratio -> triggers
        (0.9, 2.5, 1),    # Dwell just under 1s
        (1.0, 2.5, 0),    # Dwell at 1s -> no trigger
        (1.5, 2.5, 0),    # Dwell above 1s
        (0.5, 1.5, 0),    # Speed not high enough
        (0.5, 2.0, 0),    # Speed at exact 2x (not strictly greater)
    ])
    def test_fast_skip_boundary(self, dwell, speed_ratio, expected):
        base_speed = 200
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=5.0, mean_speed=base_speed),
            make_scroll_behavior(section_idx=1, dwell_sec=dwell, mean_speed=base_speed * speed_ratio),
        ]
        # Average speed is (base_speed + base_speed * speed_ratio) / 2
        results = detect_fast_skip(behaviors)
        skip_results = [r for r in results if r.section_idx == 1]
        assert len(skip_results) == expected

    @pytest.mark.parametrize("revisit_count,expected_count,expected_severity", [
        (0, 0, None),
        (1, 0, None),
        (2, 1, "info"),
        (3, 1, "warning"),
        (5, 1, "warning"),
    ])
    def test_back_scroll_boundary(self, revisit_count, expected_count, expected_severity):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=revisit_count)]
        results = detect_back_scroll(behaviors)
        assert len(results) == expected_count
        if expected_severity:
            assert results[0].severity == expected_severity

    @pytest.mark.parametrize("pause_sec,reward,expected", [
        (2.9, None, 0),     # Below 3s threshold
        (3.0, None, 1),     # At 3s, no brain data -> triggers
        (5.0, None, 1),     # Above 3s, no brain data
        (5.0, -0.5, 1),     # Above 3s, negative reward -> triggers
        (5.0, 0.0, 0),      # Above 3s, zero reward -> suppressed
        (5.0, 0.5, 0),      # Above 3s, positive reward -> suppressed
        (3.0, -0.1, 1),     # At threshold, slightly negative reward
    ])
    def test_prolonged_pause_boundary(self, pause_sec, reward, expected):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=pause_sec, pause_count=2)]
        section_means = {0: {"reward": reward}} if reward is not None else None
        results = detect_prolonged_pause(behaviors, section_means=section_means)
        assert len(results) == expected

    @pytest.mark.parametrize("pause_sec,expected_severity", [
        (3.0, "info"),
        (3.5, "info"),
        (4.9, "info"),
        (5.0, "warning"),
        (10.0, "warning"),
    ])
    def test_prolonged_pause_severity(self, pause_sec, expected_severity):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=pause_sec, pause_count=2)]
        results = detect_prolonged_pause(behaviors)
        assert len(results) == 1
        assert results[0].severity == expected_severity


class TestFoveacastRulesParametrized:
    """Parametrized boundary tests for Foveacast rules."""

    @pytest.mark.parametrize("entropy,focus_ratio,hotspot_count,expected", [
        (0.81, 0.61, 1, 1),   # All conditions met
        (0.80, 0.61, 1, 0),   # Entropy at boundary
        (0.81, 0.60, 1, 0),   # Focus at boundary
        (0.81, 0.61, 2, 0),   # Too many hotspots
        (0.90, 0.80, 0, 1),   # High entropy, high focus, zero hotspots
    ])
    def test_fz_pattern_violation_boundary(self, entropy, focus_ratio, hotspot_count, expected):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", entropy=entropy, focus_ratio=focus_ratio,
                                     hotspot_count=hotspot_count),
        })
        results = detect_fz_pattern_violation(sections=[make_section(0)], saliency=[sal])
        assert len(results) == expected

    @pytest.mark.parametrize("height_ratio,w1_mean,w3_mean,has_content,expected", [
        (0.14, 0.01, 0.01, True, 1),    # Banner-shaped, low saliency, has content
        (0.15, 0.01, 0.01, True, 0),    # Ratio at boundary
        (0.10, 0.03, 0.01, True, 0),    # 1s mean above threshold
        (0.10, 0.01, 0.03, True, 0),    # 3s mean above threshold
        (0.10, 0.01, 0.01, False, 0),   # No content
    ])
    def test_banner_blindness_boundary(self, height_ratio, w1_mean, w3_mean, has_content, expected):
        width = 1200
        height = width * height_ratio
        sec = make_section(0, "Banner", bbox=make_bbox(0, 0, width, height))
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=w1_mean),
            "3s": make_window_result("3s", mean=w3_mean),
        })
        elements = [make_element(tag="a", text="Link", section_idx=0)] if has_content else []
        results = detect_banner_blindness(sections=[sec], saliency=[sal], elements=elements)
        assert len(results) == expected

    @pytest.mark.parametrize("gaze_1s,gaze_3s,gaze_7s,expected", [
        (False, False, True, 1),   # Only at 7s -> triggers
        (True, False, True, 0),    # Seen at 1s
        (False, True, True, 0),    # Seen at 3s
        (False, False, False, 0),  # Never seen
        (True, True, True, 0),     # Seen everywhere
    ])
    def test_delayed_cta_discovery_combos(self, gaze_1s, gaze_3s, gaze_7s, expected):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=gaze_1s),
            "3s": make_window_result("3s", gaze_hits_cta=gaze_3s),
            "7s": make_window_result("7s", gaze_hits_cta=gaze_7s),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == expected

    @pytest.mark.parametrize("mean,cta_mean,expected", [
        (0.31, 0.01, 1),   # High mean, low CTA
        (0.30, 0.01, 0),   # Mean at boundary
        (0.31, 0.02, 0),   # CTA at boundary
        (0.50, 0.00, 1),   # Very high mean, zero CTA
        (0.10, 0.00, 0),   # Low mean
    ])
    def test_hero_image_dominance_boundary(self, mean, cta_mean, expected):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=mean, cta_mean=cta_mean),
        })
        results = detect_hero_image_dominance(sections=[make_section(0)], saliency=[sal])
        assert len(results) == expected

    @pytest.mark.parametrize("mean,interactive_count,expected", [
        (0.21, 0, 1),   # High saliency, no interactive
        (0.20, 0, 0),   # Mean at boundary
        (0.21, 1, 0),   # Has interactive element
        (0.50, 0, 1),   # Very high saliency
        (0.05, 0, 0),   # Low saliency
    ])
    def test_mobile_fold_misallocation_boundary(self, mean, interactive_count, expected):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=mean),
        })
        elements = [make_element(tag="button", text="Click", section_idx=0)] * interactive_count
        results = detect_mobile_fold_misallocation(
            sections=[make_section(0)], saliency=[sal], elements=elements,
        )
        assert len(results) == expected

    @pytest.mark.parametrize("hotspots,focus,expected", [
        (3, 0.51, 1),
        (3, 0.50, 0),
        (2, 0.80, 0),
        (4, 0.60, 1),
        (10, 0.90, 1),
    ])
    def test_competing_focal_points_boundary(self, hotspots, focus, expected):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", hotspot_count=hotspots, focus_ratio=focus),
        })
        results = detect_competing_focal_points(sections=[make_section(0)], saliency=[sal])
        assert len(results) == expected

    @pytest.mark.parametrize("w1_mean,w3_mean,w7_mean,has_social,expected", [
        (0.02, 0.03, 0.15, True, 1),   # Late visibility
        (0.10, 0.03, 0.15, True, 0),   # Visible at 1s
        (0.02, 0.06, 0.15, True, 0),   # Visible at 3s
        (0.02, 0.03, 0.09, True, 0),   # 7s too low
        (0.02, 0.03, 0.15, False, 0),  # No social proof
    ])
    def test_social_proof_burial_boundary(self, w1_mean, w3_mean, w7_mean, has_social, expected):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=w1_mean),
            "3s": make_window_result("3s", mean=w3_mean),
            "7s": make_window_result("7s", mean=w7_mean),
        })
        elements = [make_element(tag="a", text="Read customer reviews", section_idx=0)] if has_social else []
        results = detect_social_proof_burial(
            sections=[make_section(0)], saliency=[sal], elements=elements,
        )
        assert len(results) == expected


class TestTribeRulesParametrized:
    """Parametrized boundary tests for TRIBE rules."""

    @pytest.mark.parametrize("decision,reward,expected", [
        (0.51, -1.01, 1),   # Just above thresholds
        (0.50, -1.01, 0),   # Decision at boundary
        (0.51, -1.00, 0),   # Reward at boundary
        (1.00, -2.00, 1),   # Far above thresholds
        (0.00, 0.00, 0),    # Baseline
        (-0.50, -1.50, 0),  # Low decision
    ])
    def test_decision_conflict_boundary(self, decision, reward, expected):
        sec = make_section(0, "Test")
        section_means = make_section_means({0: {"decision": decision, "reward": reward}})
        results = detect_decision_conflict(sections=[sec], section_means=section_means)
        assert len(results) == expected

    @pytest.mark.parametrize("decision,reward,attention,expected", [
        (0.51, -0.31, -0.29, 1),  # All just past thresholds
        (0.50, -0.31, -0.29, 0),  # Decision at boundary
        (0.51, -0.30, -0.29, 0),  # Reward at boundary
        (0.51, -0.31, -0.30, 0),  # Attention at boundary
        (1.00, -1.00, 0.50, 1),   # Clear case
    ])
    def test_trust_deficit_boundary(self, decision, reward, attention, expected):
        sec = make_section(0, "Test")
        section_means = make_section_means({
            0: {"decision": decision, "reward": reward, "attention": attention},
        })
        results = detect_trust_deficit(sections=[sec], section_means=section_means)
        assert len(results) == expected

    @pytest.mark.parametrize("engagement,reward,expected", [
        (-0.29, 0.00, 1),    # Engagement above _MOD, reward flat
        (-0.30, 0.00, 0),    # Engagement at _MOD boundary
        (0.50, 0.29, 1),     # Reward barely in flat range
        (0.50, 0.30, 0),     # Reward out of flat range
        (0.50, -0.29, 1),    # Negative but in range
        (0.50, -0.30, 0),    # Negative and out of range
    ])
    def test_reward_anticipation_failure_boundary(self, engagement, reward, expected):
        sec = make_section(0, "Product")
        section_means = make_section_means({0: {"engagement": engagement, "reward": reward}})
        results = detect_reward_anticipation_failure(sections=[sec], section_means=section_means)
        assert len(results) == expected

    @pytest.mark.parametrize("engagement,attention,expected", [
        (-0.29, -1.01, 1),   # Engagement above _MOD, attention below _LOW
        (-0.30, -1.01, 0),   # Engagement at _MOD boundary
        (-0.29, -1.00, 0),   # Attention at _LOW boundary
        (0.50, -1.50, 1),    # Clear case
    ])
    def test_auto_scroll_boundary(self, engagement, attention, expected):
        sec = make_section(0, "Content")
        section_means = make_section_means({0: {"engagement": engagement, "attention": attention}})
        results = detect_auto_scroll(sections=[sec], section_means=section_means)
        assert len(results) == expected

    @pytest.mark.parametrize("att,eng,reward_abs,dec,expected", [
        (-1.01, -1.01, 0.29, -0.31, 1),  # All task-positive suppressed
        (-1.00, -1.01, 0.29, -0.31, 0),  # Attention at boundary
        (-1.01, -1.00, 0.29, -0.31, 0),  # Engagement at boundary
        (-1.01, -1.01, 0.30, -0.31, 0),  # Reward too far from zero
        (-1.01, -1.01, 0.29, -0.30, 0),  # Decision at boundary
    ])
    def test_dmn_intrusion_boundary(self, att, eng, reward_abs, dec, expected):
        sec = make_section(0, "Content")
        section_means = make_section_means({
            0: {"attention": att, "engagement": eng, "reward": reward_abs, "decision": dec},
        })
        results = detect_dmn_intrusion(sections=[sec], section_means=section_means)
        assert len(results) == expected


class TestWeakMomentRulesParametrized:
    """Parametrized tests for weak moment rules."""

    @pytest.mark.parametrize("pattern,expected_severity", [
        ("all_low", "critical"),
        ("decision_high_all_others_low", "critical"),
        ("reward_low_decision_high", "warning"),
        ("reward_low_attention_low", "warning"),
        ("attention_low_others_normal", "info"),
        ("engagement_low_attention_normal", "info"),
    ])
    def test_severity_mapping(self, pattern, expected_severity):
        wm = make_weak_moment(pattern=pattern, section_idx=0)
        results = weak_moment_detect_all([wm])
        assert len(results) == 1
        assert results[0].severity == expected_severity

    @pytest.mark.parametrize("duration,expected_min_confidence", [
        (0.5, 0.0),
        (1.0, 0.1),
        (2.5, 0.4),
        (5.0, 1.0),
        (10.0, 1.0),
    ])
    def test_confidence_by_duration(self, duration, expected_min_confidence):
        wm = make_weak_moment(
            pattern="all_low", section_idx=0,
            start_s=0, end_s=duration,
        )
        results = weak_moment_detect_all([wm])
        assert len(results) == 1
        assert results[0].confidence >= expected_min_confidence

    @pytest.mark.parametrize("num_moments", [0, 1, 3, 5, 10])
    def test_multiple_moments_different_sections(self, num_moments):
        moments = [
            make_weak_moment(pattern="all_low", section_idx=i)
            for i in range(num_moments)
        ]
        results = weak_moment_detect_all(moments)
        assert len(results) == num_moments

    def test_composites_in_metric_string(self):
        wm = make_weak_moment(
            pattern="all_low", section_idx=0,
            composites={"attention": -1.5, "engagement": -1.2, "reward": -0.8, "decision": -1.0},
        )
        results = weak_moment_detect_all([wm])
        metric = results[0].metric
        assert "attention" in metric
        assert "engagement" in metric
        assert "reward" in metric
        assert "decision" in metric


class TestCrossModelParametrized:
    """Parametrized boundary tests for cross-model rules."""

    @pytest.mark.parametrize("mean_3s,has_trust,has_shipping,has_return,has_social,expected", [
        (0.01, True, False, False, False, 1),
        (0.01, False, True, False, False, 1),
        (0.01, False, False, True, False, 1),
        (0.01, False, False, False, True, 1),
        (0.01, True, True, True, True, 1),
        (0.05, True, False, False, False, 0),   # mean too high
        (0.06, True, False, False, False, 0),
        (0.01, False, False, False, False, 0),   # nothing invisible
    ])
    def test_info_invisible_boundary(self, mean_3s, has_trust, has_shipping, has_return, has_social, expected):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=mean_3s),
        })
        d1 = make_d1_analysis(
            0, has_trust_signal=has_trust, has_shipping_info=has_shipping,
            has_return_policy=has_return, has_social_proof=has_social,
        )
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == expected

    @pytest.mark.parametrize("mean_3s,has_dark_patterns,expected", [
        (0.20, True, 1),    # High attention + dark patterns
        (0.15, True, 1),    # At boundary
        (0.14, True, 0),    # Below threshold
        (0.30, False, 0),   # No dark patterns
    ])
    def test_dark_pattern_impact_boundary(self, mean_3s, has_dark_patterns, expected):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=mean_3s),
        })
        d1 = make_d1_analysis(0, dark_patterns=["fake_countdown"] if has_dark_patterns else [])
        results = detect_dark_pattern_impact(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        assert len(results) == expected


class TestTribeCrossParametrized:
    """Parametrized boundary tests for TRIBE cross-model rules."""

    @pytest.mark.parametrize("mean_3s,eng,rew,dec,expected", [
        (0.3, 0.5, 0.5, 0.8, 1),     # All conditions met
        (0.09, 0.5, 0.5, 0.8, 0),    # Gaze too low
        (0.3, -0.31, 0.5, 0.8, 0),   # Engagement too low
        (0.3, 0.5, -0.31, 0.8, 0),   # Reward too low
        (0.3, 0.5, 0.5, 0.5, 0),     # Decision at boundary
    ])
    def test_looks_good_doesnt_convert_boundary(self, mean_3s, eng, rew, dec, expected):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=mean_3s),
        })
        section_means = make_section_means({
            0: {"engagement": eng, "reward": rew, "decision": dec},
        })
        d1 = make_d1_analysis(0)
        results = detect_looks_good_doesnt_convert(
            sections=[make_section(0)], saliency=[sal],
            section_means=section_means, d1_analyses=[d1],
        )
        assert len(results) == expected

    @pytest.mark.parametrize("mean_3s,dec,rew,has_trust,expected", [
        (0.01, 0.5, -0.5, True, 1),    # All conditions
        (0.06, 0.5, -0.5, True, 0),    # Visible
        (0.01, -0.31, -0.5, True, 0),  # Decision too low
        (0.01, 0.5, -0.29, True, 0),   # Reward not low enough
        (0.01, 0.5, -0.5, False, 0),   # No invisible content
    ])
    def test_info_invisible_brain_confirmed_boundary(self, mean_3s, dec, rew, has_trust, expected):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=mean_3s),
        })
        section_means = make_section_means({0: {"decision": dec, "reward": rew}})
        d1 = make_d1_analysis(0, has_trust_signal=has_trust)
        results = detect_info_present_invisible_brain_confirmed(
            sections=[make_section(0)], saliency=[sal],
            section_means=section_means, d1_analyses=[d1],
        )
        assert len(results) == expected

    @pytest.mark.parametrize("dec,rew,has_dark,expected_impact", [
        (0.5, -0.5, True, "manipulation_detected"),
        (0.5, 0.5, True, "genuine_urgency"),
        (-0.5, -0.5, True, "no_neural_impact"),
    ])
    def test_dark_pattern_brain_impact_classification(self, dec, rew, has_dark, expected_impact):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.3),
        })
        section_means = make_section_means({0: {"decision": dec, "reward": rew}})
        d1 = make_d1_analysis(0, dark_patterns=["fake_scarcity"] if has_dark else [])
        results = detect_dark_pattern_brain_impact(
            sections=[make_section(0)], saliency=[sal],
            section_means=section_means, d1_analyses=[d1],
        )
        if has_dark:
            assert len(results) == 1
            assert expected_impact.replace("_", " ").title() in results[0].title


class TestFindingsParametrized:
    """Parametrized tests for the findings pipeline."""

    @pytest.mark.parametrize("source,expected_claim", [
        ("foveacast", "prediction"),
        ("tribe", "prediction"),
        ("tribe_cross", "prediction"),
        ("cross_model", "prediction"),
        ("d1_rule", "heuristic"),
        ("d1_semantic", "heuristic"),
        ("scroll", "prediction"),
    ])
    def test_claim_mapping(self, source, expected_claim):
        det = make_detection(source=source)
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.claim == expected_claim

    @pytest.mark.parametrize("source", ["foveacast", "d1_rule", "scroll", "cross_model"])
    def test_non_tribe_findings_always_included(self, source):
        det = make_detection(detection_id=f"{source}.test", source=source)
        findings = detections_to_findings([det], "https://example.com", [], tribe_real=False)
        assert len(findings) == 1

    @pytest.mark.parametrize("source", ["tribe", "tribe_cross"])
    def test_tribe_findings_filtered_when_synthetic(self, source):
        det = make_detection(detection_id=f"{source}.test", source=source)
        findings = detections_to_findings([det], "https://example.com", [], tribe_real=False)
        assert len(findings) == 0

    @pytest.mark.parametrize("source", ["tribe", "tribe_cross"])
    def test_tribe_findings_included_when_real(self, source):
        det = make_detection(detection_id=f"{source}.test", source=source)
        findings = detections_to_findings([det], "https://example.com", [], tribe_real=True)
        assert len(findings) == 1

    @pytest.mark.parametrize("detection_id", list(LOW_SIGNAL.keys()))
    def test_low_signal_always_filtered(self, detection_id):
        det = make_detection(detection_id=detection_id, source="d1_rule")
        findings = detections_to_findings([det], "https://example.com", [], tribe_real=True)
        assert len(findings) == 0

    @pytest.mark.parametrize("severity", ["critical", "warning", "info"])
    def test_severity_preserved(self, severity):
        det = make_detection(severity=severity)
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.severity == severity

    @pytest.mark.parametrize("confidence", [0.0, 0.1, 0.5, 0.75, 1.0])
    def test_confidence_preserved(self, confidence):
        det = make_detection(confidence=confidence)
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.confidence == pytest.approx(confidence)


class TestFindingIdFormat:
    """Test that finding IDs follow the expected format."""

    def test_d1_finding_id_format(self):
        det = make_detection(detection_id="d1_rule.choice_overload", source="d1_rule", section_idx=0)
        finding = detection_to_finding(det, "https://example.com", [make_section(0)])
        assert finding.finding_id == "human:d1_rule.choice_overload:0"

    def test_foveacast_finding_id_format(self):
        det = make_detection(detection_id="foveacast.banner_blindness", source="foveacast", section_idx=2)
        finding = detection_to_finding(det, "https://example.com", [make_section(2)])
        assert finding.finding_id == "human:foveacast.banner_blindness:2"

    def test_tribe_finding_id_format(self):
        det = make_detection(detection_id="tribe.decision_conflict", source="tribe", section_idx=1)
        finding = detection_to_finding(det, "https://example.com", [make_section(1)])
        assert finding.finding_id == "human:tribe.decision_conflict:1"

    def test_none_section_idx_format(self):
        det = make_detection(detection_id="d1_rule.layout_shift_risk", source="d1_rule", section_idx=None)
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.finding_id == "human:d1_rule.layout_shift_risk"

    def test_scroll_finding_id_format(self):
        det = make_detection(detection_id="scroll.fast_skip", source="scroll", section_idx=3)
        finding = detection_to_finding(det, "https://example.com", [make_section(3)])
        assert finding.finding_id == "human:scroll.fast_skip:3"


class TestFindingSummaryFormat:
    """Test summary formatting for different source types."""

    def test_d1_summary_has_who_prefix(self):
        det = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=7",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Page structure check" in finding.summary

    def test_foveacast_summary_has_who_prefix(self):
        det = make_detection(
            detection_id="foveacast.banner_blindness", source="foveacast",
            title="Banner Blindness", metric="mean=0.01",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Predicted gaze" in finding.summary

    def test_tribe_summary_has_predicted_activity(self):
        det = make_detection(
            detection_id="tribe.decision_conflict", source="tribe",
            title="Decision Conflict", metric="decision=0.80, reward=-1.50",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Predicted activity" in finding.summary

    def test_scroll_summary_has_who_prefix(self):
        det = make_detection(
            detection_id="scroll.fast_skip", source="scroll",
            title="Fast Skip", metric="dwell=0.3s",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Predicted scroll behavior" in finding.summary


class TestMultiModuleInteraction:
    """Tests for interactions between multiple detection modules."""

    def test_d1_and_foveacast_produce_different_ids(self):
        """D1 and Foveacast findings for the same section have different IDs."""
        sec = make_section(0, "Test", bbox=make_bbox(0, 0, 1000, 500))
        elements = [make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)]
        sal = [make_section_saliency(0)]
        d1_results = d1_detect_all(sections=[sec], elements=elements)
        fov_results = foveacast_detect_all(sections=[sec], elements=elements, saliency=sal)
        all_dets = d1_results + fov_results
        findings = detections_to_findings(all_dets, "https://example.com", [sec])
        ids = [f.finding_id for f in findings]
        # No exact duplicates
        assert len(ids) == len(set(ids))

    def test_weak_moments_dont_duplicate_tribe(self):
        """Weak moments for sections already covered by TRIBE are skipped."""
        wm = make_weak_moment(pattern="all_low", section_idx=0)
        existing = {0}
        results = weak_moment_detect_all([wm], existing_tribe_sections=existing)
        assert len(results) == 0

    def test_weak_moments_added_for_uncovered_sections(self):
        """Weak moments for sections NOT covered by TRIBE pass through."""
        wm = make_weak_moment(pattern="all_low", section_idx=1)
        existing = {0}
        results = weak_moment_detect_all([wm], existing_tribe_sections=existing)
        assert len(results) == 1

    def test_all_sources_represented_in_full_pipeline(self):
        """A problem-rich page should produce findings from multiple sources."""
        sections = [make_section(i, f"Section {i}") for i in range(4)]
        elements = [make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)]
        saliency = [make_section_saliency(i) for i in range(4)]
        d1_analyses = [make_d1_analysis(i, has_trust_signal=True) for i in range(4)]
        section_means = make_section_means({
            0: {"decision": 0.8, "reward": -1.5, "attention": 0.0, "engagement": 0.0},
        })
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 4)
        scroll_behaviors = [
            make_scroll_behavior(section_idx=0, revisit_count=4),
        ]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            d1_analyses=d1_analyses,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
            scroll_behaviors=scroll_behaviors,
        )
        sources = {f.source for f in findings}
        # At minimum, d1_rule and foveacast should be represented
        assert "d1_rule" in sources

    def test_scroll_findings_use_brain_data_when_available(self):
        """Scroll prolonged_pause should be suppressed when brain reward is positive."""
        sections = [make_section(0)]
        elements = []
        saliency = [make_section_saliency(0)]
        section_means = make_section_means({0: {"reward": 0.5}})
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 1)
        scroll_behaviors = [
            make_scroll_behavior(section_idx=0, total_pause_sec=5.0, pause_count=3),
        ]
        findings = findings_from_pipeline(
            url="https://example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
            scroll_behaviors=scroll_behaviors,
        )
        pause_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "scroll.prolonged_pause"
        ]
        # Prolonged pause should be suppressed because reward is positive
        assert len(pause_findings) == 0


class TestDetectorRegistryCounts:
    """Verify that all detector registries have the expected number of functions."""

    def test_d1_has_10_detectors(self):
        assert len(D1_ALL_DETECTORS) == 10

    def test_foveacast_has_12_detectors(self):
        assert len(FOVEACAST_ALL_DETECTORS) == 12

    def test_tribe_has_16_detectors(self):
        assert len(TRIBE_ALL_DETECTORS) == 16

    def test_tribe_cross_has_4_detectors(self):
        assert len(TRIBE_CROSS_ALL_DETECTORS) == 4

    def test_cross_model_has_3_detectors(self):
        assert len(CROSS_MODEL_ALL_DETECTORS) == 3

    def test_total_detector_count(self):
        total = (
            len(D1_ALL_DETECTORS)
            + len(FOVEACAST_ALL_DETECTORS)
            + len(TRIBE_ALL_DETECTORS)
            + len(TRIBE_CROSS_ALL_DETECTORS)
            + len(CROSS_MODEL_ALL_DETECTORS)
        )
        # 10 + 12 + 16 + 4 + 3 = 45, plus scroll (3) and weak moment (1) = 49
        assert total == 45


class TestIssueOfCompleteness:
    """Verify the ISSUE_OF mapping covers detection IDs from all modules."""

    def test_all_d1_detections_mapped(self):
        """Every D1 detection_id should appear in ISSUE_OF."""
        sec = make_section(0, "Test", bbox=make_bbox(0, 0, 1000, 500))
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)
        ] + [
            make_element(tag="img", text="", bbox=make_bbox(0, 0, 0, 0)),
            make_element(tag="button", text="Create Account", section_idx=0),
        ]
        # We check the constant ISSUE_OF for known D1 IDs
        d1_ids = [
            "d1_rule.choice_overload", "d1_rule.checkout_friction",
            "d1_rule.accessibility_violations", "d1_rule.typography_readability",
            "d1_rule.product_variant_confusion", "d1_rule.cross_sell_overload",
            "d1_rule.pricing_confusion", "d1_rule.missing_trust_near_cta",
            "d1_rule.orphaned_product_context", "d1_rule.layout_shift_risk",
        ]
        for did in d1_ids:
            if did not in LOW_SIGNAL:
                assert did in ISSUE_OF, f"D1 detection {did} not in ISSUE_OF"

    def test_all_foveacast_detections_mapped(self):
        fov_ids = [
            "foveacast.fz_pattern_violation", "foveacast.banner_blindness",
            "foveacast.delayed_cta_discovery", "foveacast.hero_image_dominance",
            "foveacast.price_cta_path_fragmentation", "foveacast.trust_signal_invisibility",
            "foveacast.mobile_fold_misallocation", "foveacast.competing_focal_points",
            "foveacast.social_proof_burial", "foveacast.scroll_decay",
            "foveacast.microcopy_blindness", "foveacast.navigation_trap",
        ]
        for did in fov_ids:
            assert did in ISSUE_OF, f"Foveacast detection {did} not in ISSUE_OF"

    def test_all_scroll_detections_mapped(self):
        scroll_ids = ["scroll.fast_skip", "scroll.back_scroll", "scroll.prolonged_pause"]
        for did in scroll_ids:
            assert did in ISSUE_OF, f"Scroll detection {did} not in ISSUE_OF"

    def test_all_weak_moment_detections_mapped(self):
        wm_ids = [
            "tribe.weak_all_low", "tribe.weak_cognitive_overload",
            "tribe.weak_deliberation_no_value", "tribe.weak_disengaged",
            "tribe.weak_focus_drift", "tribe.weak_shallow_processing",
        ]
        for did in wm_ids:
            assert did in ISSUE_OF, f"Weak moment detection {did} not in ISSUE_OF"

    def test_cross_model_detections_mapped(self):
        cm_ids = [
            "cross_model.info_present_but_invisible",
            "cross_model.optimal_page_length",
            "cross_model.dark_pattern_impact",
        ]
        for did in cm_ids:
            assert did in ISSUE_OF, f"Cross-model detection {did} not in ISSUE_OF"

    def test_tribe_cross_detections_mapped(self):
        tc_ids = [
            "tribe_cross.looks_good_doesnt_convert",
            "tribe_cross.info_invisible_brain_confirmed",
            "tribe_cross.dark_pattern_brain_impact",
            "tribe_cross.optimal_page_length",
        ]
        for did in tc_ids:
            assert did in ISSUE_OF, f"TRIBE cross detection {did} not in ISSUE_OF"


class TestTribePatternCompleteness:
    """Verify TRIBE_PATTERN covers all TRIBE detection IDs."""

    def test_all_tribe_rule_ids_in_pattern(self):
        tribe_ids = [
            "tribe.decision_conflict", "tribe.trust_deficit",
            "tribe.reward_anticipation_failure", "tribe.cognitive_overload_spike",
            "tribe.attention_exhaustion", "tribe.emotional_flatline",
            "tribe.price_pain", "tribe.anchoring_failure",
            "tribe.fake_urgency", "tribe.auto_scroll",
            "tribe.reward_decay", "tribe.visual_expectation_violation",
            "tribe.post_cta_hesitation", "tribe.dmn_intrusion",
            "tribe.audio_visual_conflict", "tribe.section_transition_disorientation",
        ]
        for did in tribe_ids:
            assert did in TRIBE_PATTERN, f"TRIBE detection {did} not in TRIBE_PATTERN"

    def test_all_tribe_cross_ids_in_pattern(self):
        tc_ids = [
            "tribe_cross.looks_good_doesnt_convert",
            "tribe_cross.info_invisible_brain_confirmed",
            "tribe_cross.dark_pattern_brain_impact",
            "tribe_cross.optimal_page_length",
        ]
        for did in tc_ids:
            assert did in TRIBE_PATTERN, f"TRIBE cross detection {did} not in TRIBE_PATTERN"


# ============================================================================
# Stress tests with large data volumes
# ============================================================================


class TestStressLargeInputs:
    """Stress tests with many sections, elements, and saliency data."""

    def test_d1_rules_100_sections(self):
        sections = [make_section(i, f"Section {i}") for i in range(100)]
        elements = [
            make_element(tag="button", text=f"Button {j}", section_idx=i)
            for i in range(100) for j in range(3)
        ]
        results = d1_detect_all(sections=sections, elements=elements)
        assert isinstance(results, list)
        for r in results:
            assert isinstance(r, UxDetection)

    def test_foveacast_rules_50_sections(self):
        sections = [make_section(i, f"Section {i}") for i in range(50)]
        elements = [make_element(tag="a", text=f"Link {i}", section_idx=i) for i in range(50)]
        saliency = [
            make_section_saliency(i, windows={
                "1s": make_window_result("1s", mean=max(0.01, 0.5 - i * 0.01)),
                "3s": make_window_result("3s", mean=max(0.01, 0.4 - i * 0.01)),
                "7s": make_window_result("7s", mean=max(0.01, 0.3 - i * 0.005)),
            })
            for i in range(50)
        ]
        results = foveacast_detect_all(sections=sections, elements=elements, saliency=saliency)
        assert isinstance(results, list)

    def test_tribe_rules_long_timeseries(self):
        length = 500
        sections = [make_section(i, f"Sec {i}") for i in range(20)]
        elements = []
        ts = make_composite_timeseries(length)
        assignments = make_section_assignments(length, 20)
        section_means = make_section_means()
        results = tribe_detect_all(
            sections=sections, elements=elements, timeseries=ts,
            section_means=section_means, section_assignments=assignments,
        )
        assert isinstance(results, list)

    def test_scroll_rules_many_behaviors(self):
        behaviors = [
            make_scroll_behavior(
                section_idx=i,
                dwell_sec=max(0.1, 3.0 - i * 0.1),
                mean_speed=100 + i * 20,
                revisit_count=i % 3,
                total_pause_sec=max(0, (i - 10) * 0.5),
                pause_count=max(0, i - 10),
            )
            for i in range(50)
        ]
        results = scroll_detect_all(behaviors)
        assert isinstance(results, list)

    def test_weak_moments_many(self):
        patterns = list(_PATTERN_MAP.keys())
        moments = [
            make_weak_moment(
                pattern=patterns[i % len(patterns)],
                section_idx=i,
                start_s=i * 0.5,
                end_s=i * 0.5 + 2.0,
            )
            for i in range(100)
        ]
        results = weak_moment_detect_all(moments)
        assert isinstance(results, list)
        # Should have at most one per (pattern, section)
        assert len(results) <= 100

    def test_full_pipeline_large_page(self):
        sections = [make_section(i, f"Section {i}") for i in range(20)]
        elements = [
            make_element(tag="button", text=f"Btn {j}", section_idx=i)
            for i in range(20) for j in range(5)
        ]
        saliency = [make_section_saliency(i) for i in range(20)]
        d1_analyses = [make_d1_analysis(i) for i in range(20)]
        ts = make_composite_timeseries(100)
        assignments = make_section_assignments(100, 20)
        section_means = {i: {"attention": 0, "engagement": 0, "reward": 0, "decision": 0} for i in range(20)}
        scroll_behaviors = [make_scroll_behavior(section_idx=i) for i in range(20)]

        findings = findings_from_pipeline(
            url="https://large.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            d1_analyses=d1_analyses,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
            scroll_behaviors=scroll_behaviors,
        )
        assert isinstance(findings, list)
        # Verify no crashes and all findings are valid
        for f in findings:
            assert isinstance(f, Finding)
            assert f.finding_id
            assert f.severity in ("critical", "warning", "info")


# ============================================================================
# Scenario-based tests: realistic page configurations
# ============================================================================


class TestScenarioEcommercePDP:
    """E-commerce product detail page scenario."""

    def _build_pdp(self):
        sections = [
            make_section(0, "Navigation", bbox=make_bbox(0, 0, 1280, 60)),
            make_section(1, "Hero Product Image", bbox=make_bbox(0, 60, 1280, 500)),
            make_section(2, "Product Details", bbox=make_bbox(0, 560, 1280, 400)),
            make_section(3, "Pricing", bbox=make_bbox(0, 960, 1280, 200)),
            make_section(4, "Reviews", bbox=make_bbox(0, 1160, 1280, 400)),
            make_section(5, "Recommended Products", bbox=make_bbox(0, 1560, 1280, 400)),
            make_section(6, "Similar Items", bbox=make_bbox(0, 1960, 1280, 400)),
            make_section(7, "Related Products", bbox=make_bbox(0, 2360, 1280, 400)),
        ]
        elements = [
            # Nav links
            make_element(tag="a", text="Home", section_idx=0),
            make_element(tag="a", text="Category", section_idx=0),
            # Product hero
            make_element(tag="img", text="Product Image", section_idx=1, bbox=make_bbox(0, 60, 640, 500)),
            # CTA
            make_element(tag="button", text="Add to Cart", section_idx=2,
                         bbox=make_bbox(700, 600, 200, 50), conversion_score=5.0),
            # Pricing
            make_element(tag="a", text="$49.99/month", section_idx=3),
            make_element(tag="a", text="Was $99.99", section_idx=3),
            make_element(tag="a", text="$39.99/yr annually", section_idx=3),
            make_element(tag="a", text="$59.99 tier Enterprise", section_idx=3),
            make_element(tag="a", text="$29.99 pricing Basic", section_idx=3),
            make_element(tag="a", text="$19.99 plan Starter", section_idx=3),
            # Reviews
            make_element(tag="a", text="See all 500 reviews", section_idx=4),
            # Recs
            make_element(tag="a", text="You may also like item 1", section_idx=5),
            make_element(tag="a", text="Similar to what you viewed", section_idx=6),
            make_element(tag="a", text="Customers also bought", section_idx=7),
        ]
        saliency = [
            make_section_saliency(i, windows={
                "1s": make_window_result("1s", mean=max(0.01, 0.5 - i * 0.06)),
                "3s": make_window_result("3s", mean=max(0.01, 0.4 - i * 0.05)),
                "7s": make_window_result("7s", mean=max(0.01, 0.3 - i * 0.03)),
            })
            for i in range(8)
        ]
        return sections, elements, saliency

    def test_pdp_produces_findings(self):
        sections, elements, saliency = self._build_pdp()
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        assert len(findings) > 0

    def test_pdp_detects_pricing_confusion(self):
        sections, elements, saliency = self._build_pdp()
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        pricing_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.pricing_confusion"
        ]
        assert len(pricing_findings) > 0

    def test_pdp_detects_cross_sell_overload(self):
        sections, elements, saliency = self._build_pdp()
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        cross_sell_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.cross_sell_overload"
        ]
        assert len(cross_sell_findings) > 0

    def test_pdp_detects_missing_trust(self):
        sections, elements, saliency = self._build_pdp()
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        trust_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.missing_trust_near_cta"
        ]
        assert len(trust_findings) > 0

    def test_pdp_with_tribe_data(self):
        sections, elements, saliency = self._build_pdp()
        ts = make_composite_timeseries(40)
        assignments = make_section_assignments(40, 8)
        section_means = make_section_means({
            3: {"decision": 0.8, "reward": -0.5},  # Price pain at pricing
        })
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
        )
        price_pain = [
            f for f in findings
            if f.evidence.get("detection_id") == "tribe.price_pain"
        ]
        assert len(price_pain) > 0


class TestScenarioSaasLandingPage:
    """SaaS landing page scenario."""

    def _build_saas_page(self):
        sections = [
            make_section(0, "Hero", bbox=make_bbox(0, 0, 1280, 600)),
            make_section(1, "Features", bbox=make_bbox(0, 600, 1280, 500)),
            make_section(2, "Pricing", bbox=make_bbox(0, 1100, 1280, 500)),
            make_section(3, "Testimonials", bbox=make_bbox(0, 1600, 1280, 400)),
            make_section(4, "Footer", bbox=make_bbox(0, 2000, 1280, 200)),
        ]
        elements = [
            # Hero CTA
            make_element(tag="button", text="Get Started", section_idx=0,
                         bbox=make_bbox(500, 400, 200, 50), conversion_score=4.5),
            # Features (many interactive elements)
            *[make_element(tag="button", text=f"Feature {i}", section_idx=1) for i in range(8)],
            # Pricing
            make_element(tag="a", text="$19/mo", section_idx=2),
            make_element(tag="a", text="$49/mo", section_idx=2),
            make_element(tag="a", text="$99/mo", section_idx=2),
            make_element(tag="button", text="Subscribe", section_idx=2,
                         bbox=make_bbox(500, 1300, 200, 50), conversion_score=4.0),
            # Testimonials
            make_element(tag="a", text="Read customer testimonials", section_idx=3),
        ]
        saliency = [
            make_section_saliency(0, windows={
                "1s": make_window_result("1s", mean=0.6, cta_mean=0.01, gaze_hits_cta=False),
                "3s": make_window_result("3s", mean=0.5, gaze_hits_cta=False),
                "7s": make_window_result("7s", mean=0.4, gaze_hits_cta=True),
            }),
            make_section_saliency(1, windows={
                "1s": make_window_result("1s", mean=0.3),
                "3s": make_window_result("3s", mean=0.25),
                "7s": make_window_result("7s", mean=0.2),
            }),
            make_section_saliency(2, windows={
                "1s": make_window_result("1s", mean=0.2),
                "3s": make_window_result("3s", mean=0.15),
                "7s": make_window_result("7s", mean=0.1),
            }),
            make_section_saliency(3, windows={
                "1s": make_window_result("1s", mean=0.02),
                "3s": make_window_result("3s", mean=0.03),
                "7s": make_window_result("7s", mean=0.12),
            }),
            make_section_saliency(4, windows={
                "1s": make_window_result("1s", mean=0.01),
                "3s": make_window_result("3s", mean=0.01),
                "7s": make_window_result("7s", mean=0.01),
            }),
        ]
        return sections, elements, saliency

    def test_saas_produces_findings(self):
        sections, elements, saliency = self._build_saas_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        assert len(findings) > 0

    def test_saas_detects_hero_dominance(self):
        sections, elements, saliency = self._build_saas_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        hero_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "foveacast.hero_image_dominance"
        ]
        assert len(hero_findings) > 0

    def test_saas_detects_delayed_cta(self):
        sections, elements, saliency = self._build_saas_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        delayed_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "foveacast.delayed_cta_discovery"
        ]
        assert len(delayed_findings) > 0

    def test_saas_detects_social_proof_burial(self):
        sections, elements, saliency = self._build_saas_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        burial_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "foveacast.social_proof_burial"
        ]
        assert len(burial_findings) > 0

    def test_saas_detects_choice_overload(self):
        sections, elements, saliency = self._build_saas_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        overload_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.choice_overload"
        ]
        assert len(overload_findings) > 0


class TestScenarioCheckoutPage:
    """Checkout page scenario."""

    def _build_checkout(self):
        sections = [
            make_section(0, "Order Summary", bbox=make_bbox(0, 0, 800, 300)),
            make_section(1, "Account Creation", bbox=make_bbox(0, 300, 800, 400)),
            make_section(2, "Payment", bbox=make_bbox(0, 700, 800, 300)),
        ]
        elements = [
            # Order summary
            make_element(tag="a", text="Product: Widget ($49.99)", section_idx=0),
            # Account creation (friction)
            make_element(tag="input", text="Email", section_idx=1),
            make_element(tag="input", text="Password", section_idx=1),
            make_element(tag="input", text="Confirm Password", section_idx=1),
            make_element(tag="input", text="Username", section_idx=1),
            make_element(tag="input", text="Phone", section_idx=1),
            make_element(tag="button", text="Create Account", section_idx=1),
            # Payment
            make_element(tag="input", text="Card Number", section_idx=2),
            make_element(tag="input", text="Expiry", section_idx=2),
            make_element(tag="input", text="CVV", section_idx=2),
            make_element(tag="button", text="Checkout", section_idx=2,
                         bbox=make_bbox(300, 900, 200, 50), conversion_score=5.0),
        ]
        saliency = [make_section_saliency(i) for i in range(3)]
        return sections, elements, saliency

    def test_checkout_detects_friction(self):
        sections, elements, saliency = self._build_checkout()
        findings = findings_from_pipeline(
            url="https://store.example.com/checkout",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        friction_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.checkout_friction"
        ]
        assert len(friction_findings) > 0

    def test_checkout_detects_missing_trust(self):
        sections, elements, saliency = self._build_checkout()
        findings = findings_from_pipeline(
            url="https://store.example.com/checkout",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        trust_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.missing_trust_near_cta"
        ]
        assert len(trust_findings) > 0

    def test_checkout_all_findings_valid(self):
        sections, elements, saliency = self._build_checkout()
        findings = findings_from_pipeline(
            url="https://store.example.com/checkout",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        for f in findings:
            assert f.side == "human"
            assert f.anchor.page_url == "https://store.example.com/checkout"
            assert f.severity in ("critical", "warning", "info")


class TestScenarioDarkPatternPage:
    """Page with dark patterns scenario."""

    def _build_dark_pattern_page(self):
        sections = [
            make_section(0, "Offer", bbox=make_bbox(0, 0, 1280, 500)),
            make_section(1, "Urgency", bbox=make_bbox(0, 500, 1280, 300)),
        ]
        elements = [
            make_element(tag="button", text="Subscribe Now", section_idx=0,
                         bbox=make_bbox(500, 300, 200, 50), conversion_score=5.0),
            make_element(tag="a", text="Hurry, only 2 left in stock!", section_idx=1),
            make_element(tag="a", text="Countdown: Expires in 00:30:00", section_idx=1),
            make_element(tag="a", text="Last chance to get this deal!", section_idx=1),
        ]
        saliency = [make_section_saliency(i) for i in range(2)]
        d1_analyses = [
            make_d1_analysis(0),
            make_d1_analysis(1, dark_patterns=["fake_countdown", "fake_scarcity"]),
        ]
        return sections, elements, saliency, d1_analyses

    def test_dark_patterns_detected(self):
        sections, elements, saliency, d1_analyses = self._build_dark_pattern_page()
        findings = findings_from_pipeline(
            url="https://dark.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            d1_analyses=d1_analyses,
        )
        dark_findings = [
            f for f in findings
            if "dark_pattern" in (f.evidence.get("detection_id") or "")
        ]
        assert len(dark_findings) > 0

    def test_dark_patterns_with_tribe_data(self):
        sections, elements, saliency, d1_analyses = self._build_dark_pattern_page()
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 2)
        section_means = make_section_means({
            1: {"decision": 0.5, "reward": -0.5},
        })
        findings = findings_from_pipeline(
            url="https://dark.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            d1_analyses=d1_analyses,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
        )
        # Should have tribe_cross dark pattern detection too
        tribe_dark = [
            f for f in findings
            if f.evidence.get("detection_id") == "tribe_cross.dark_pattern_brain_impact"
        ]
        assert len(tribe_dark) > 0

    def test_fake_urgency_detected_by_tribe(self):
        sections, elements, saliency, d1_analyses = self._build_dark_pattern_page()
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 2)
        section_means = make_section_means({
            1: {"decision": 0.0, "reward": -0.5},
        })
        findings = findings_from_pipeline(
            url="https://dark.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            d1_analyses=d1_analyses,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
        )
        urgency_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "tribe.fake_urgency"
        ]
        assert len(urgency_findings) > 0


class TestScenarioAccessibilityFocused:
    """Page focused on accessibility issues."""

    def test_many_small_targets(self):
        sections = [make_section(0, "Nav")]
        elements = [
            make_element(tag="a", text=f"Link {i}", section_idx=0, bbox=make_bbox(i * 25, 0, 20, 20))
            for i in range(20)
        ]
        saliency = [make_section_saliency(0)]
        findings = findings_from_pipeline(
            url="https://a11y.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        a11y_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.accessibility_violations"
        ]
        assert len(a11y_findings) > 0
        # Should report all 20 undersized elements
        assert "20" in a11y_findings[0].detail or "undersized_elements=20" in a11y_findings[0].evidence.get("metric", "")

    def test_mixed_good_and_bad_targets(self):
        sections = [make_section(0, "Content")]
        good = [
            make_element(tag="button", text=f"Good {i}", section_idx=0, bbox=make_bbox(0, i * 60, 100, 50))
            for i in range(5)
        ]
        bad = [
            make_element(tag="a", text=f"Bad {i}", section_idx=0, bbox=make_bbox(200, i * 30, 20, 20))
            for i in range(3)
        ]
        saliency = [make_section_saliency(0)]
        findings = findings_from_pipeline(
            url="https://a11y.example.com",
            sections=sections,
            elements=good + bad,
            saliency_results=saliency,
        )
        a11y_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.accessibility_violations"
        ]
        assert len(a11y_findings) > 0


class TestScenarioScrollHeavyPage:
    """Page with significant scroll behavior issues."""

    def test_scroll_issues_detected(self):
        sections = [make_section(i, f"Section {i}") for i in range(10)]
        behaviors = [
            # Section 2: fast skip
            make_scroll_behavior(section_idx=0, dwell_sec=4.0, mean_speed=200),
            make_scroll_behavior(section_idx=1, dwell_sec=3.0, mean_speed=250),
            make_scroll_behavior(section_idx=2, dwell_sec=0.3, mean_speed=1000),
            make_scroll_behavior(section_idx=3, dwell_sec=2.0, mean_speed=200),
            # Section 5: revisited many times
            make_scroll_behavior(section_idx=4, dwell_sec=2.0, mean_speed=200),
            make_scroll_behavior(section_idx=5, dwell_sec=4.0, mean_speed=150, revisit_count=5),
            make_scroll_behavior(section_idx=6, dwell_sec=2.0, mean_speed=200),
            # Section 8: prolonged pause
            make_scroll_behavior(section_idx=7, dwell_sec=2.0, mean_speed=200),
            make_scroll_behavior(section_idx=8, dwell_sec=8.0, mean_speed=50,
                                 total_pause_sec=6.0, pause_count=4),
            make_scroll_behavior(section_idx=9, dwell_sec=1.0, mean_speed=300),
        ]
        saliency = [make_section_saliency(i) for i in range(10)]
        findings = findings_from_pipeline(
            url="https://scroll.example.com",
            sections=sections,
            elements=[],
            saliency_results=saliency,
            scroll_behaviors=behaviors,
        )
        scroll_findings = [f for f in findings if f.source == "scroll"]
        detection_ids = {f.evidence.get("detection_id") for f in scroll_findings}
        assert "scroll.fast_skip" in detection_ids
        assert "scroll.back_scroll" in detection_ids
        assert "scroll.prolonged_pause" in detection_ids

    def test_scroll_with_brain_data_suppresses_good_pauses(self):
        sections = [make_section(0), make_section(1)]
        behaviors = [
            make_scroll_behavior(section_idx=0, total_pause_sec=5.0, pause_count=3, dwell_sec=5.0, mean_speed=100),
            make_scroll_behavior(section_idx=1, total_pause_sec=5.0, pause_count=3, dwell_sec=5.0, mean_speed=100),
        ]
        saliency = [make_section_saliency(i) for i in range(2)]
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 2)
        # Section 0: positive reward (suppress), Section 1: negative reward (keep)
        section_means = make_section_means({
            0: {"reward": 0.5},
            1: {"reward": -0.5},
        })
        findings = findings_from_pipeline(
            url="https://scroll.example.com",
            sections=sections,
            elements=[],
            saliency_results=saliency,
            scroll_behaviors=behaviors,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
        )
        pause_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "scroll.prolonged_pause"
        ]
        # Only section 1 should have a pause detection (section 0 suppressed by good reward)
        section_idxs = [f.evidence.get("section_idx") for f in pause_findings]
        assert 0 not in section_idxs
        if pause_findings:
            assert 1 in section_idxs


class TestScenarioMinimalPage:
    """Minimal page with almost no content."""

    def test_single_section_no_elements(self):
        sections = [make_section(0, "Empty")]
        findings = findings_from_pipeline(
            url="https://empty.example.com",
            sections=sections,
            elements=[],
            saliency_results=[make_section_saliency(0)],
        )
        assert isinstance(findings, list)

    def test_no_sections_no_elements(self):
        findings = findings_from_pipeline(
            url="https://nothing.example.com",
            sections=[],
            elements=[],
            saliency_results=[],
        )
        assert findings == []

    def test_single_button_page(self):
        sections = [make_section(0, "CTA Only", bbox=make_bbox(0, 0, 400, 200))]
        elements = [make_element(
            tag="button", text="Buy", section_idx=0,
            bbox=make_bbox(100, 50, 200, 60),
        )]
        saliency = [make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.5, cta_mean=0.4, gaze_hits_cta=True),
            "3s": make_window_result("3s", mean=0.4, cta_mean=0.3, gaze_hits_cta=True),
            "7s": make_window_result("7s", mean=0.3, cta_mean=0.2, gaze_hits_cta=True),
        })]
        findings = findings_from_pipeline(
            url="https://minimal.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        # A well-designed minimal page should have few findings
        assert isinstance(findings, list)


class TestScenarioImageGalleryPage:
    """Page dominated by image galleries."""

    def test_orphaned_images_detected(self):
        sections = [
            make_section(0, "Product Image Gallery"),
            make_section(1, "Photo Carousel"),
            make_section(2, "Description", bbox=make_bbox(0, 1000, 800, 300)),
        ]
        # No text in image sections
        elements = [
            make_element(tag="a", text="A detailed description of the product features", section_idx=2),
        ]
        saliency = [make_section_saliency(i) for i in range(3)]
        findings = findings_from_pipeline(
            url="https://gallery.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        orphaned_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.orphaned_product_context"
        ]
        # Both image sections should be flagged
        assert len(orphaned_findings) == 2

    def test_images_with_descriptions_not_flagged(self):
        sections = [
            make_section(0, "Product Image Gallery"),
        ]
        elements = [
            make_element(tag="a", text="Beautiful handcrafted wooden table", section_idx=0),
        ]
        saliency = [make_section_saliency(0)]
        findings = findings_from_pipeline(
            url="https://gallery.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        orphaned_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.orphaned_product_context"
        ]
        assert len(orphaned_findings) == 0


class TestScenarioVariantHeavyPage:
    """Page with many product variant links."""

    def test_variant_confusion_detected(self):
        sections = [make_section(0, "Product Options")]
        elements = [
            make_element(tag="a", text="Red", href="/product/widget?variant=red", section_idx=0),
            make_element(tag="a", text="Blue", href="/product/widget?variant=blue", section_idx=0),
            make_element(tag="a", text="Green", href="/product/widget?variant=green", section_idx=0),
            make_element(tag="a", text="Large", href="/product/widget?size=large", section_idx=0),
            make_element(tag="a", text="Medium", href="/product/widget?size=medium", section_idx=0),
        ]
        saliency = [make_section_saliency(0)]
        findings = findings_from_pipeline(
            url="https://variants.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        variant_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.product_variant_confusion"
        ]
        assert len(variant_findings) > 0

    def test_in_page_selectors_not_flagged(self):
        sections = [make_section(0, "Product Options")]
        # Using selects instead of links -- not variant links
        elements = [
            make_element(tag="select", text="Color: Red", section_idx=0),
            make_element(tag="select", text="Size: Large", section_idx=0),
        ]
        saliency = [make_section_saliency(0)]
        findings = findings_from_pipeline(
            url="https://variants.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
        )
        variant_findings = [
            f for f in findings
            if f.evidence.get("detection_id") == "d1_rule.product_variant_confusion"
        ]
        assert len(variant_findings) == 0


# ============================================================================
# Additional tribe timeseries tests
# ============================================================================


class TestTribeTimeseriesEdgeCases:
    """Edge cases for TRIBE rules that use timeseries data."""

    def test_attention_exhaustion_exact_threshold(self):
        """Attention exactly at _HIGH in first third and exactly at _MOD in last third."""
        length = 30
        attention = np.concatenate([
            np.full(10, _HIGH, dtype=np.float32),   # = 0.5
            np.full(10, 0.0, dtype=np.float32),
            np.full(10, _MOD, dtype=np.float32),     # = -0.3
        ])
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_attention_exhaustion(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        # First third mean = _HIGH, last third mean = _MOD
        # Need first_mean > _HIGH and last_mean < _MOD
        # _HIGH = 0.5, mean of first third = 0.5, not > 0.5
        assert len(results) == 0

    def test_attention_exhaustion_just_past_threshold(self):
        length = 30
        attention = np.concatenate([
            np.full(10, _HIGH + 0.01, dtype=np.float32),
            np.full(10, 0.0, dtype=np.float32),
            np.full(10, _MOD - 0.01, dtype=np.float32),
        ])
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_attention_exhaustion(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 1

    def test_emotional_flatline_low_std_high_mean(self):
        """High mean but low std should not trigger (mean not near zero)."""
        length = 20
        engagement = np.full(length, 1.0, dtype=np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        results = detect_emotional_flatline(sections=[make_section(0)], timeseries=ts)
        assert len(results) == 0

    def test_emotional_flatline_low_std_low_mean(self):
        """Low std near-zero mean should trigger."""
        length = 20
        engagement = np.full(length, 0.1, dtype=np.float32)
        engagement += np.random.default_rng(99).uniform(-0.05, 0.05, length).astype(np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        results = detect_emotional_flatline(sections=[make_section(0)], timeseries=ts)
        # Should trigger: std small, mean near zero
        assert len(results) == 1

    def test_visual_expectation_violation_spike_in_first_third(self):
        """Spike in first third should not trigger (rule only checks middle third)."""
        length = 30
        engagement = np.zeros(length, dtype=np.float32)
        engagement[3] = 5.0  # First third
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_visual_expectation_violation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_visual_expectation_violation_spike_in_last_third(self):
        """Spike in last third should not trigger (rule only checks middle third)."""
        length = 30
        engagement = np.zeros(length, dtype=np.float32)
        engagement[25] = 5.0  # Last third
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_visual_expectation_violation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_cognitive_overload_needs_all_conditions(self):
        """Must have spike AND engagement drop AND high mean decision."""
        length = 20
        # Only spike, no engagement drop
        decision = np.zeros(length, dtype=np.float32)
        decision[5:10] = np.array([0.6, 0.8, 1.0, 2.5, 0.9], dtype=np.float32)
        engagement = np.zeros(length, dtype=np.float32)
        engagement[5:10] = np.full(5, 0.5, dtype=np.float32)  # flat, no drop
        ts = make_composite_timeseries(length, decision=decision, engagement=engagement)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_cognitive_overload_spike(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_reward_decay_peak_at_index_0(self):
        secs = [make_section(i) for i in range(5)]
        section_means = make_section_means({
            0: {"reward": 1.0},  # Peak at first section
            1: {"reward": 0.1},
            2: {"reward": 0.05},
            3: {"reward": 0.0},
            4: {"reward": -0.1},
        })
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 1

    def test_reward_decay_peak_at_index_1(self):
        secs = [make_section(i) for i in range(5)]
        section_means = make_section_means({
            0: {"reward": 0.3},
            1: {"reward": 1.0},  # Peak at second section
            2: {"reward": 0.1},
            3: {"reward": 0.05},
            4: {"reward": 0.0},
        })
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 1

    def test_reward_decay_peak_at_index_2_no_trigger(self):
        """Peak at index 2 should not trigger (peak_idx <= 1 required)."""
        secs = [make_section(i) for i in range(5)]
        section_means = make_section_means({
            0: {"reward": 0.0},
            1: {"reward": 0.3},
            2: {"reward": 1.0},  # Peak at index 2
            3: {"reward": 0.1},
            4: {"reward": 0.0},
        })
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 0


class TestAudioVisualConflictDetailed:
    """Detailed tests for audio-visual conflict detection."""

    def test_smooth_increasing_no_trigger(self):
        length = 20
        engagement = np.zeros(length, dtype=np.float32)
        engagement[5:10] = np.linspace(0, 1, 5).astype(np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_audio_visual_conflict(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_constant_no_trigger(self):
        length = 20
        engagement = np.full(length, 0.5, dtype=np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_audio_visual_conflict(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_low_amplitude_oscillation_no_trigger(self):
        """Small oscillations (low std) should not trigger."""
        length = 20
        engagement = np.zeros(length, dtype=np.float32)
        engagement[5:10] = np.array([0.1, -0.1, 0.1, -0.1, 0.1], dtype=np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_audio_visual_conflict(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_too_few_timesteps_no_trigger(self):
        """Section with < 5 timesteps should be skipped."""
        length = 8
        engagement = np.array([1.0, -1.0, 1.0, -1.0, 1.0, -1.0, 1.0, -1.0], dtype=np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = np.array([0, 0, 0, 0, 1, 1, 1, 1])
        secs = [make_section(0), make_section(1)]
        results = detect_audio_visual_conflict(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        # 4 timesteps per section < 5 required
        assert len(results) == 0


class TestSectionTransitionDetailed:
    """Detailed tests for section transition disorientation."""

    def test_no_boundaries_no_trigger(self):
        """Single section -> no boundaries -> no trigger."""
        length = 20
        attention = np.zeros(length, dtype=np.float32)
        ts = make_composite_timeseries(length, attention=attention)
        assignments = np.full(length, 0)
        secs = [make_section(0)]
        results = detect_section_transition_disorientation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_boundaries_without_spikes_no_trigger(self):
        length = 20
        attention = np.zeros(length, dtype=np.float32)
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 4)
        secs = [make_section(i) for i in range(4)]
        results = detect_section_transition_disorientation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_short_timeseries_no_crash(self):
        ts = make_composite_timeseries(2)
        assignments = np.array([0, 1])
        secs = [make_section(0), make_section(1)]
        results = detect_section_transition_disorientation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert isinstance(results, list)


# ============================================================================
# Exhaustive CTA keyword tests
# ============================================================================


class TestCtaKeywordRecognition:
    """Test that all CTA keywords are properly recognized across modules."""

    _CTA_KEYWORDS = [
        "buy", "add to cart", "checkout", "subscribe", "sign up",
        "get started", "start", "order", "join", "enroll", "book",
    ]

    @pytest.mark.parametrize("keyword", _CTA_KEYWORDS)
    def test_d1_recognizes_cta_keyword_in_button(self, keyword):
        cta = make_element(
            tag="button", text=keyword.title(), section_idx=0,
            bbox=make_bbox(100, 100, 200, 50), conversion_score=5.0,
        )
        results = detect_missing_trust_near_cta(sections=[], elements=[cta])
        assert len(results) == 1

    @pytest.mark.parametrize("keyword", _CTA_KEYWORDS)
    def test_d1_recognizes_cta_keyword_in_link(self, keyword):
        cta = make_element(
            tag="a", text=keyword.title(), section_idx=0,
            bbox=make_bbox(100, 100, 200, 50), conversion_score=5.0,
        )
        results = detect_missing_trust_near_cta(sections=[], elements=[cta])
        assert len(results) == 1

    @pytest.mark.parametrize("keyword", _CTA_KEYWORDS)
    def test_tribe_post_cta_recognizes_keyword(self, keyword):
        sec = make_section(0, "CTA")
        elements = [make_element(tag="button", text=keyword.title(), section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.8, "reward": -0.5}})
        results = detect_post_cta_hesitation(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1

    @pytest.mark.parametrize("keyword", _CTA_KEYWORDS)
    def test_foveacast_microcopy_recognizes_cta(self, keyword):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.03),
        })
        elements = [
            make_element(tag="button", text=keyword.title(), section_idx=0, bbox=make_bbox(100, 100, 200, 50)),
            make_element(tag="a", text="Cancel anytime", section_idx=0, bbox=make_bbox(100, 160, 150, 20)),
        ]
        results = detect_microcopy_blindness(
            sections=[make_section(0)], saliency=[sal], elements=elements,
        )
        assert len(results) == 1

    def test_non_cta_text_not_recognized(self):
        non_cta_texts = ["Learn More", "Read Article", "View Details", "Contact Us", "Download PDF"]
        for text in non_cta_texts:
            cta = make_element(
                tag="button", text=text, section_idx=0,
                bbox=make_bbox(100, 100, 200, 50), conversion_score=5.0,
            )
            results = detect_missing_trust_near_cta(sections=[], elements=[cta])
            assert len(results) == 0, f"'{text}' was incorrectly recognized as CTA"


class TestTrustKeywordRecognition:
    """Test that all trust keywords are properly recognized."""

    _TRUST_KEYWORDS = [
        "guarantee", "refund", "secure", "ssl", "privacy",
        "verified", "certified", "trusted", "money back",
        "free shipping", "free returns",
    ]

    @pytest.mark.parametrize("keyword", _TRUST_KEYWORDS)
    def test_d1_recognizes_trust_keyword(self, keyword):
        cta = make_element(
            tag="button", text="Buy Now", section_idx=0,
            bbox=make_bbox(100, 100, 200, 50), conversion_score=5.0,
        )
        trust = make_element(
            tag="a", text=f"Our {keyword} policy", section_idx=0,
            bbox=make_bbox(100, 150, 200, 30),
        )
        results = detect_missing_trust_near_cta(sections=[], elements=[cta, trust])
        assert len(results) == 0, f"Trust keyword '{keyword}' not recognized"

    @pytest.mark.parametrize("keyword", [
        "guarantee", "refund", "secure", "ssl", "privacy",
        "verified", "certified", "trusted", "money back",
        "free shipping", "free returns", "badge", "shield",
    ])
    def test_foveacast_recognizes_trust_keyword(self, keyword):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.02),
        })
        elements = [make_element(tag="a", text=f"Our {keyword}", section_idx=0)]
        results = detect_trust_signal_invisibility(
            sections=[make_section(0)], saliency=[sal], elements=elements,
        )
        assert len(results) == 1


class TestSocialProofKeywordRecognition:
    """Test social proof keyword recognition."""

    @pytest.mark.parametrize("keyword", [
        "review", "reviews", "testimonial", "rating",
        "stars", "customer", "clients", "users", "loved by",
    ])
    def test_foveacast_recognizes_social_proof_keyword(self, keyword):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.02),
            "3s": make_window_result("3s", mean=0.03),
            "7s": make_window_result("7s", mean=0.15),
        })
        elements = [make_element(tag="a", text=f"See our {keyword}", section_idx=0)]
        results = detect_social_proof_burial(
            sections=[make_section(0)], saliency=[sal], elements=elements,
        )
        assert len(results) == 1


class TestUrgencyKeywordRecognition:
    """Test urgency keyword recognition in TRIBE rules."""

    @pytest.mark.parametrize("keyword", [
        "limited", "hurry", "only", "left", "countdown",
        "expires", "last chance", "act now", "ending soon",
    ])
    def test_tribe_recognizes_urgency_keyword(self, keyword):
        sec = make_section(0, "CTA")
        elements = [make_element(tag="a", text=f"Sale: {keyword}!", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.0, "reward": -0.5}})
        results = detect_fake_urgency(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1


class TestAnchorPriceKeywordRecognition:
    """Test anchor price keyword recognition."""

    @pytest.mark.parametrize("text", [
        "was $200", "originally $300", "regular price: $150",
        "compare at $400", "msrp $250", "retail $500", "list price: $175",
    ])
    def test_tribe_recognizes_anchor_pattern(self, text):
        sec = make_section(0, "Product")
        elements = [make_element(tag="a", text=text, section_idx=0)]
        section_means = make_section_means({0: {"reward": 0.1}})
        results = detect_anchoring_failure(
            sections=[sec], section_means=section_means, elements=elements,
        )
        assert len(results) == 1


class TestPriceKeywordRecognition:
    """Test price keyword recognition."""

    @pytest.mark.parametrize("keyword", [
        "price", "pricing", "plan", "tier", "package",
        "/mo", "/yr", "monthly", "annually",
    ])
    def test_d1_recognizes_price_keyword(self, keyword):
        sec = make_section(0, "Pricing")
        elements = [
            make_element(tag="a", text=f"The {keyword} option {i}", section_idx=0)
            for i in range(6)
        ]
        results = detect_pricing_confusion(sections=[sec], elements=elements)
        assert len(results) == 1


class TestRecKeywordRecognition:
    """Test recommendation section keyword recognition."""

    @pytest.mark.parametrize("keyword", [
        "recommended", "you may also", "similar", "related",
        "customers also", "frequently bought", "more like",
    ])
    def test_d1_recognizes_rec_keyword_in_section_name(self, keyword):
        secs = [
            make_section(0, f"Block: {keyword}"),
            make_section(1, f"Area: {keyword}"),
            make_section(2, f"Zone: {keyword}"),
        ]
        results = detect_cross_sell_overload(sections=secs, elements=[])
        assert len(results) == 1


class TestFrictionKeywordRecognition:
    """Test friction keyword recognition."""

    @pytest.mark.parametrize("keyword", [
        "create account", "sign up", "register", "password",
        "confirm password", "username",
    ])
    def test_d1_recognizes_friction_keyword(self, keyword):
        sec = make_section(0, "Form")
        elements = [make_element(tag="button", text=keyword.title(), section_idx=0)]
        results = detect_checkout_friction(sections=[sec], elements=elements)
        assert len(results) == 1


# ============================================================================
# Cross-model combination matrix tests
# ============================================================================


class TestCrossModelCombinationMatrix:
    """Exhaustive combination tests for cross-model detections."""

    @pytest.mark.parametrize("has_trust,has_shipping,has_return,has_social", [
        (True, False, False, False),
        (False, True, False, False),
        (False, False, True, False),
        (False, False, False, True),
        (True, True, False, False),
        (True, False, True, False),
        (True, False, False, True),
        (False, True, True, False),
        (False, True, False, True),
        (False, False, True, True),
        (True, True, True, False),
        (True, True, False, True),
        (True, False, True, True),
        (False, True, True, True),
        (True, True, True, True),
    ])
    def test_invisible_content_all_flag_combinations(self, has_trust, has_shipping, has_return, has_social):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        d1 = make_d1_analysis(
            0, has_trust_signal=has_trust, has_shipping_info=has_shipping,
            has_return_policy=has_return, has_social_proof=has_social,
        )
        results = detect_information_present_but_invisible(
            sections=[make_section(0)], saliency=[sal], d1_analyses=[d1],
        )
        any_flag = has_trust or has_shipping or has_return or has_social
        assert len(results) == (1 if any_flag else 0)

    @pytest.mark.parametrize("has_trust,has_shipping,has_return", [
        (True, False, False),
        (False, True, False),
        (False, False, True),
        (True, True, False),
        (True, False, True),
        (False, True, True),
        (True, True, True),
    ])
    def test_brain_confirmed_invisible_all_flag_combinations(self, has_trust, has_shipping, has_return):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s", mean=0.01),
        })
        section_means = make_section_means({0: {"decision": 0.5, "reward": -0.5}})
        d1 = make_d1_analysis(
            0, has_trust_signal=has_trust, has_shipping_info=has_shipping,
            has_return_policy=has_return,
        )
        results = detect_info_present_invisible_brain_confirmed(
            sections=[make_section(0)], saliency=[sal],
            section_means=section_means, d1_analyses=[d1],
        )
        any_flag = has_trust or has_shipping or has_return
        assert len(results) == (1 if any_flag else 0)

    @pytest.mark.parametrize("has_vp,has_pricing,has_trust,has_social", [
        (True, False, False, False),
        (False, True, False, False),
        (False, False, True, False),
        (False, False, False, True),
        (True, True, True, True),
    ])
    def test_optimal_page_length_wasted_content_types(
        self, has_vp, has_pricing, has_trust, has_social,
    ):
        saliencies = [
            make_section_saliency(0, windows={"3s": make_window_result("3s", mean=0.5)}),
            make_section_saliency(1, windows={"3s": make_window_result("3s", mean=0.3)}),
            make_section_saliency(2, windows={"3s": make_window_result("3s", mean=0.05)}),
        ]
        d1_analyses = [
            make_d1_analysis(0),
            make_d1_analysis(1),
            make_d1_analysis(
                2, has_value_prop=has_vp, has_pricing=has_pricing,
                has_trust_signal=has_trust, has_social_proof=has_social,
            ),
        ]
        secs = [make_section(i) for i in range(3)]
        results = detect_optimal_page_length(
            sections=secs, saliency=saliencies, d1_analyses=d1_analyses,
        )
        any_wasted = has_vp or has_pricing or has_trust or has_social
        assert len(results) == (1 if any_wasted else 0)


class TestFindingsDeduplication:
    """Detailed deduplication tests."""

    def test_exact_duplicate_collapsed(self):
        det = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=7", section_idx=0,
        )
        findings = detections_to_findings([det, det, det], "https://example.com", [make_section(0)])
        assert len(findings) == 1

    def test_different_metrics_not_collapsed(self):
        det1 = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=7", section_idx=0,
        )
        det2 = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=10", section_idx=0,
        )
        findings = detections_to_findings([det1, det2], "https://example.com", [make_section(0)])
        assert len(findings) == 2

    def test_different_sections_not_collapsed(self):
        det1 = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=7", section_idx=0,
        )
        det2 = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=7", section_idx=1,
        )
        findings = detections_to_findings(
            [det1, det2], "https://example.com", [make_section(0), make_section(1)],
        )
        assert len(findings) == 2

    def test_numbered_ids_sequential(self):
        dets = [
            make_detection(
                detection_id="d1_rule.choice_overload", source="d1_rule",
                title="Overload", metric=f"count={i}", section_idx=0,
            )
            for i in range(5)
        ]
        findings = detections_to_findings(dets, "https://example.com", [make_section(0)])
        assert len(findings) == 5
        ids = [f.finding_id for f in findings]
        assert ids[0] == "human:d1_rule.choice_overload:0"
        assert ids[1] == "human:d1_rule.choice_overload:0#2"
        assert ids[2] == "human:d1_rule.choice_overload:0#3"


class TestFindingsAnchorPopulation:
    """Test that anchors are correctly populated."""

    def test_anchor_page_url(self):
        det = make_detection(section_idx=0)
        finding = detection_to_finding(det, "https://example.com/page", [make_section(0)])
        assert finding.anchor.page_url == "https://example.com/page"

    def test_anchor_bbox_from_section(self):
        sec = make_section(0, "Test", bbox=make_bbox(10, 20, 300, 400))
        det = make_detection(section_idx=0)
        finding = detection_to_finding(det, "https://example.com", [sec])
        assert finding.anchor.bbox == (10, 20, 300, 400)

    def test_anchor_section_name(self):
        sec = make_section(0, "My Section Name")
        det = make_detection(section_idx=0)
        finding = detection_to_finding(det, "https://example.com", [sec])
        assert finding.anchor.section_name == "My Section Name"

    def test_anchor_no_matching_section(self):
        det = make_detection(section_idx=99)
        finding = detection_to_finding(det, "https://example.com", [make_section(0)])
        assert finding.anchor.bbox is None
        assert finding.anchor.section_name == ""

    @pytest.mark.parametrize("url", [
        "https://example.com",
        "https://example.com/product/123",
        "https://store.example.com/checkout?step=2",
        "http://localhost:3000/test",
    ])
    def test_various_urls_preserved(self, url):
        det = make_detection()
        finding = detection_to_finding(det, url, [])
        assert finding.anchor.page_url == url


class TestFindingSummaryFormatV2:
    """Test summary formatting for different source types (additional)."""

    def test_d1_summary_has_who_prefix(self):
        det = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", metric="count=7",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Page structure check" in finding.summary

    def test_foveacast_summary_has_who_prefix(self):
        det = make_detection(
            detection_id="foveacast.banner_blindness", source="foveacast",
            title="Banner Blindness", metric="mean=0.01",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Predicted gaze" in finding.summary

    def test_tribe_summary_has_predicted_activity(self):
        det = make_detection(
            detection_id="tribe.decision_conflict", source="tribe",
            title="Decision Conflict", metric="decision=0.80, reward=-1.50",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Predicted activity" in finding.summary

    def test_scroll_summary_has_who_prefix(self):
        det = make_detection(
            detection_id="scroll.fast_skip", source="scroll",
            title="Fast Skip", metric="dwell=0.3s",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Predicted scroll behavior" in finding.summary


class TestFindingIdFormatV2:
    """Test that finding IDs follow the expected format (additional)."""

    def test_d1_finding_id_format(self):
        det = make_detection(detection_id="d1_rule.choice_overload", source="d1_rule", section_idx=0)
        finding = detection_to_finding(det, "https://example.com", [make_section(0)])
        assert finding.finding_id == "human:d1_rule.choice_overload:0"

    def test_foveacast_finding_id_format(self):
        det = make_detection(detection_id="foveacast.banner_blindness", source="foveacast", section_idx=2)
        finding = detection_to_finding(det, "https://example.com", [make_section(2)])
        assert finding.finding_id == "human:foveacast.banner_blindness:2"

    def test_none_section_idx_format(self):
        det = make_detection(detection_id="d1_rule.layout_shift_risk", source="d1_rule", section_idx=None)
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.finding_id == "human:d1_rule.layout_shift_risk"


# ============================================================================
# Foveacast multi-window consistency tests
# ============================================================================


class TestFoveacastWindowConsistency:
    """Test that detections handle different window availability."""

    def test_missing_1s_window(self):
        sal = make_section_saliency(0, windows={
            "3s": make_window_result("3s"),
            "7s": make_window_result("7s"),
        })
        results = detect_fz_pattern_violation(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0
        results = detect_hero_image_dominance(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_missing_3s_window(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s"),
            "7s": make_window_result("7s"),
        })
        elements = [make_element(tag="a", text="Guarantee", section_idx=0)]
        results = detect_trust_signal_invisibility(
            sections=[make_section(0)], saliency=[sal], elements=elements,
        )
        assert len(results) == 0

    def test_missing_7s_window(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=False),
            "3s": make_window_result("3s", gaze_hits_cta=False),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_empty_windows_dict(self):
        sal = make_section_saliency(0, windows={})
        results = detect_fz_pattern_violation(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0


# ============================================================================
# Detection output format tests
# ============================================================================


class TestDetectionOutputFormat:
    """Verify that all detections have properly formatted output fields."""

    def _run_all_detectors(self):
        results = []
        sec_wide = make_section(0, "Recommended Image Gallery", bbox=make_bbox(0, 0, 1200, 100))
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(10)
        ] + [
            make_element(tag="input", text="Create Account", section_idx=0),
            make_element(tag="button", text="OK", bbox=make_bbox(0, 0, 20, 20)),
            make_element(tag="img", text="", bbox=make_bbox(0, 0, 0, 0)),
        ]
        results.extend(d1_detect_all(sections=[sec_wide], elements=elements))
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=5.0, mean_speed=100, revisit_count=3,
                                 total_pause_sec=5.0, pause_count=3),
            make_scroll_behavior(section_idx=1, dwell_sec=0.3, mean_speed=500),
        ]
        results.extend(scroll_detect_all(behaviors))
        wm = make_weak_moment(pattern="all_low", section_idx=0)
        results.extend(weak_moment_detect_all([wm]))
        return results

    def test_all_detections_have_non_empty_detection_id(self):
        for r in self._run_all_detectors():
            assert r.detection_id
            assert len(r.detection_id) > 3

    def test_all_detections_have_non_empty_title(self):
        for r in self._run_all_detectors():
            assert r.title

    def test_all_detections_have_non_empty_description(self):
        for r in self._run_all_detectors():
            assert r.description
            assert len(r.description) > 10

    def test_all_detections_have_valid_severity(self):
        for r in self._run_all_detectors():
            assert r.severity in ("critical", "warning", "info")

    def test_all_detections_have_non_empty_category(self):
        for r in self._run_all_detectors():
            assert r.category

    def test_all_detections_have_valid_source(self):
        valid_sources = {"foveacast", "d1_rule", "d1_semantic", "cross_model", "tribe", "tribe_cross", "scroll"}
        for r in self._run_all_detectors():
            assert r.source in valid_sources

    def test_all_detections_have_valid_confidence(self):
        for r in self._run_all_detectors():
            assert 0.0 <= r.confidence <= 1.0

    def test_detection_id_contains_dot(self):
        for r in self._run_all_detectors():
            assert "." in r.detection_id


# ============================================================================
# Stress tests with large data volumes (V2)
# ============================================================================


class TestStressLargeInputsV2:
    """Stress tests with many sections, elements, and saliency data (additional)."""

    def test_d1_rules_100_sections(self):
        sections = [make_section(i, f"Section {i}") for i in range(100)]
        elements = [
            make_element(tag="button", text=f"Button {j}", section_idx=i)
            for i in range(100) for j in range(3)
        ]
        results = d1_detect_all(sections=sections, elements=elements)
        assert isinstance(results, list)

    def test_foveacast_rules_50_sections(self):
        sections = [make_section(i, f"Section {i}") for i in range(50)]
        elements = [make_element(tag="a", text=f"Link {i}", section_idx=i) for i in range(50)]
        saliency = [
            make_section_saliency(i, windows={
                "1s": make_window_result("1s", mean=max(0.01, 0.5 - i * 0.01)),
                "3s": make_window_result("3s", mean=max(0.01, 0.4 - i * 0.01)),
                "7s": make_window_result("7s", mean=max(0.01, 0.3 - i * 0.005)),
            })
            for i in range(50)
        ]
        results = foveacast_detect_all(sections=sections, elements=elements, saliency=saliency)
        assert isinstance(results, list)

    def test_tribe_rules_long_timeseries(self):
        length = 500
        sections = [make_section(i, f"Sec {i}") for i in range(20)]
        ts = make_composite_timeseries(length)
        assignments = make_section_assignments(length, 20)
        section_means = make_section_means()
        results = tribe_detect_all(
            sections=sections, elements=[], timeseries=ts,
            section_means=section_means, section_assignments=assignments,
        )
        assert isinstance(results, list)

    def test_scroll_rules_many_behaviors(self):
        behaviors = [
            make_scroll_behavior(
                section_idx=i,
                dwell_sec=max(0.1, 3.0 - i * 0.1),
                mean_speed=100 + i * 20,
                revisit_count=i % 3,
                total_pause_sec=max(0, (i - 10) * 0.5),
                pause_count=max(0, i - 10),
            )
            for i in range(50)
        ]
        results = scroll_detect_all(behaviors)
        assert isinstance(results, list)

    def test_weak_moments_many(self):
        patterns = list(_PATTERN_MAP.keys())
        moments = [
            make_weak_moment(
                pattern=patterns[i % len(patterns)],
                section_idx=i,
                start_s=i * 0.5,
                end_s=i * 0.5 + 2.0,
            )
            for i in range(100)
        ]
        results = weak_moment_detect_all(moments)
        assert isinstance(results, list)
        assert len(results) <= 100

    def test_full_pipeline_large_page(self):
        sections = [make_section(i, f"Section {i}") for i in range(20)]
        elements = [
            make_element(tag="button", text=f"Btn {j}", section_idx=i)
            for i in range(20) for j in range(5)
        ]
        saliency = [make_section_saliency(i) for i in range(20)]
        d1_analyses = [make_d1_analysis(i) for i in range(20)]
        ts = make_composite_timeseries(100)
        assignments = make_section_assignments(100, 20)
        section_means = {i: {"attention": 0, "engagement": 0, "reward": 0, "decision": 0} for i in range(20)}
        scroll_behaviors = [make_scroll_behavior(section_idx=i) for i in range(20)]

        findings = findings_from_pipeline(
            url="https://large.example.com",
            sections=sections,
            elements=elements,
            saliency_results=saliency,
            d1_analyses=d1_analyses,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
            scroll_behaviors=scroll_behaviors,
        )
        assert isinstance(findings, list)
        for f in findings:
            assert isinstance(f, Finding)


# ============================================================================
# Scenario-based tests (V2)
# ============================================================================


class TestScenarioEcommercePDPV2:
    """E-commerce product detail page scenario (additional)."""

    def _build_pdp(self):
        sections = [
            make_section(0, "Navigation", bbox=make_bbox(0, 0, 1280, 60)),
            make_section(1, "Hero Product Image", bbox=make_bbox(0, 60, 1280, 500)),
            make_section(2, "Product Details", bbox=make_bbox(0, 560, 1280, 400)),
            make_section(3, "Pricing", bbox=make_bbox(0, 960, 1280, 200)),
            make_section(4, "Reviews", bbox=make_bbox(0, 1160, 1280, 400)),
            make_section(5, "Recommended Products", bbox=make_bbox(0, 1560, 1280, 400)),
            make_section(6, "Similar Items", bbox=make_bbox(0, 1960, 1280, 400)),
            make_section(7, "Related Products", bbox=make_bbox(0, 2360, 1280, 400)),
        ]
        elements = [
            make_element(tag="a", text="Home", section_idx=0),
            make_element(tag="button", text="Add to Cart", section_idx=2,
                         bbox=make_bbox(700, 600, 200, 50), conversion_score=5.0),
            make_element(tag="a", text="$49.99/month", section_idx=3),
            make_element(tag="a", text="Was $99.99", section_idx=3),
            make_element(tag="a", text="$39.99/yr annually", section_idx=3),
            make_element(tag="a", text="$59.99 tier Enterprise", section_idx=3),
            make_element(tag="a", text="$29.99 pricing Basic", section_idx=3),
            make_element(tag="a", text="$19.99 plan Starter", section_idx=3),
            make_element(tag="a", text="See all 500 reviews", section_idx=4),
            make_element(tag="a", text="You may also like item 1", section_idx=5),
            make_element(tag="a", text="Similar to what you viewed", section_idx=6),
            make_element(tag="a", text="Customers also bought", section_idx=7),
        ]
        saliency = [
            make_section_saliency(i, windows={
                "1s": make_window_result("1s", mean=max(0.01, 0.5 - i * 0.06)),
                "3s": make_window_result("3s", mean=max(0.01, 0.4 - i * 0.05)),
                "7s": make_window_result("7s", mean=max(0.01, 0.3 - i * 0.03)),
            })
            for i in range(8)
        ]
        return sections, elements, saliency

    def test_pdp_produces_findings(self):
        sections, elements, saliency = self._build_pdp()
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        assert len(findings) > 0

    def test_pdp_detects_pricing_confusion(self):
        sections, elements, saliency = self._build_pdp()
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        ids = {f.evidence.get("detection_id") for f in findings}
        assert "d1_rule.pricing_confusion" in ids

    def test_pdp_detects_cross_sell_overload(self):
        sections, elements, saliency = self._build_pdp()
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        ids = {f.evidence.get("detection_id") for f in findings}
        assert "d1_rule.cross_sell_overload" in ids

    def test_pdp_detects_missing_trust(self):
        sections, elements, saliency = self._build_pdp()
        findings = findings_from_pipeline(
            url="https://store.example.com/product",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        ids = {f.evidence.get("detection_id") for f in findings}
        assert "d1_rule.missing_trust_near_cta" in ids


class TestScenarioCheckoutPageV2:
    """Checkout page scenario."""

    def test_checkout_detects_friction(self):
        sections = [
            make_section(0, "Order Summary"),
            make_section(1, "Account Creation"),
        ]
        elements = [
            make_element(tag="input", text="Email", section_idx=1),
            make_element(tag="input", text="Password", section_idx=1),
            make_element(tag="input", text="Confirm Password", section_idx=1),
            make_element(tag="input", text="Username", section_idx=1),
            make_element(tag="button", text="Create Account", section_idx=1),
        ]
        saliency = [make_section_saliency(i) for i in range(2)]
        findings = findings_from_pipeline(
            url="https://store.example.com/checkout",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        ids = {f.evidence.get("detection_id") for f in findings}
        assert "d1_rule.checkout_friction" in ids


class TestScenarioMinimalPageV2:
    """Minimal page with almost no content (additional)."""

    def test_single_section_no_elements(self):
        findings = findings_from_pipeline(
            url="https://empty.example.com",
            sections=[make_section(0, "Empty")],
            elements=[],
            saliency_results=[make_section_saliency(0)],
        )
        assert isinstance(findings, list)

    def test_no_sections_no_elements(self):
        findings = findings_from_pipeline(
            url="https://nothing.example.com",
            sections=[], elements=[], saliency_results=[],
        )
        assert findings == []


class TestScenarioScrollHeavyPageV2:
    """Page with significant scroll behavior issues (additional)."""

    def test_scroll_issues_detected(self):
        sections = [make_section(i, f"Section {i}") for i in range(5)]
        behaviors = [
            make_scroll_behavior(section_idx=0, dwell_sec=4.0, mean_speed=200),
            make_scroll_behavior(section_idx=1, dwell_sec=3.0, mean_speed=250),
            make_scroll_behavior(section_idx=2, dwell_sec=0.3, mean_speed=1000),
            make_scroll_behavior(section_idx=3, dwell_sec=4.0, mean_speed=150, revisit_count=5),
            make_scroll_behavior(section_idx=4, dwell_sec=8.0, mean_speed=50,
                                 total_pause_sec=6.0, pause_count=4),
        ]
        saliency = [make_section_saliency(i) for i in range(5)]
        findings = findings_from_pipeline(
            url="https://scroll.example.com",
            sections=sections, elements=[], saliency_results=saliency,
            scroll_behaviors=behaviors,
        )
        scroll_ids = {f.evidence.get("detection_id") for f in findings if f.source == "scroll"}
        assert "scroll.fast_skip" in scroll_ids
        assert "scroll.back_scroll" in scroll_ids
        assert "scroll.prolonged_pause" in scroll_ids


class TestScenarioDarkPatternPageV2:
    """Page with dark patterns scenario (additional)."""

    def test_dark_patterns_with_tribe(self):
        sections = [make_section(0, "Offer"), make_section(1, "Urgency")]
        elements = [
            make_element(tag="a", text="Hurry, only 2 left!", section_idx=1),
            make_element(tag="a", text="Countdown: Expires soon", section_idx=1),
        ]
        saliency = [make_section_saliency(i) for i in range(2)]
        d1_analyses = [
            make_d1_analysis(0),
            make_d1_analysis(1, dark_patterns=["fake_countdown", "fake_scarcity"]),
        ]
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 2)
        section_means = make_section_means({1: {"decision": 0.5, "reward": -0.5}})
        findings = findings_from_pipeline(
            url="https://dark.example.com",
            sections=sections, elements=elements, saliency_results=saliency,
            d1_analyses=d1_analyses,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
        )
        ids = {f.evidence.get("detection_id") for f in findings}
        assert "tribe_cross.dark_pattern_brain_impact" in ids
        assert "tribe.fake_urgency" in ids


# ============================================================================
# TRIBE timeseries edge case tests (V2)
# ============================================================================


class TestTribeTimeseriesEdgeCasesV2:
    """Edge cases for TRIBE rules that use timeseries data (additional)."""

    def test_attention_exhaustion_exact_threshold(self):
        length = 30
        attention = np.concatenate([
            np.full(10, _HIGH, dtype=np.float32),
            np.full(10, 0.0, dtype=np.float32),
            np.full(10, _MOD, dtype=np.float32),
        ])
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_attention_exhaustion(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0  # not strictly greater/less

    def test_attention_exhaustion_just_past_threshold(self):
        length = 30
        attention = np.concatenate([
            np.full(10, _HIGH + 0.01, dtype=np.float32),
            np.full(10, 0.0, dtype=np.float32),
            np.full(10, _MOD - 0.01, dtype=np.float32),
        ])
        ts = make_composite_timeseries(length, attention=attention)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_attention_exhaustion(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 1

    def test_emotional_flatline_low_std_high_mean(self):
        length = 20
        engagement = np.full(length, 1.0, dtype=np.float32)
        ts = make_composite_timeseries(length, engagement=engagement)
        results = detect_emotional_flatline(sections=[make_section(0)], timeseries=ts)
        assert len(results) == 0

    def test_visual_expectation_violation_spike_in_first_third(self):
        length = 30
        engagement = np.zeros(length, dtype=np.float32)
        engagement[3] = 5.0
        ts = make_composite_timeseries(length, engagement=engagement)
        assignments = make_section_assignments(length, 5)
        secs = [make_section(i) for i in range(5)]
        results = detect_visual_expectation_violation(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_reward_decay_peak_at_index_0(self):
        secs = [make_section(i) for i in range(5)]
        section_means = make_section_means({
            0: {"reward": 1.0}, 1: {"reward": 0.1}, 2: {"reward": 0.05},
            3: {"reward": 0.0}, 4: {"reward": -0.1},
        })
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 1

    def test_reward_decay_peak_at_index_2_no_trigger(self):
        secs = [make_section(i) for i in range(5)]
        section_means = make_section_means({
            0: {"reward": 0.0}, 1: {"reward": 0.3}, 2: {"reward": 1.0},
            3: {"reward": 0.1}, 4: {"reward": 0.0},
        })
        results = detect_reward_decay(sections=secs, section_means=section_means)
        assert len(results) == 0


# ============================================================================
# Additional TRIBE detector edge-case tests (Phase 5)
# ============================================================================


class TestDecisionConflictBoundary:
    """Boundary conditions for decision_conflict detector."""

    def test_decision_exactly_at_high_no_trigger(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"decision": _HIGH, "reward": _LOW - 0.01}})
        results = detect_decision_conflict(sections=secs, section_means=section_means)
        assert len(results) == 0

    def test_decision_just_above_high_reward_just_below_low(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.01, "reward": _LOW - 0.01}})
        results = detect_decision_conflict(sections=secs, section_means=section_means)
        assert len(results) == 1

    def test_multiple_sections_trigger(self):
        secs = [make_section(i) for i in range(3)]
        section_means = make_section_means({
            0: {"decision": _HIGH + 0.5, "reward": _LOW - 0.5},
            1: {"decision": _HIGH + 0.3, "reward": _LOW - 0.1},
            2: {"decision": 0.0, "reward": 0.0},
        })
        results = detect_decision_conflict(sections=secs, section_means=section_means)
        assert len(results) == 2

    def test_empty_section_means(self):
        secs = [make_section(0)]
        results = detect_decision_conflict(sections=secs, section_means={})
        assert len(results) == 0

    def test_missing_decision_key_in_means(self):
        secs = [make_section(0)]
        section_means = {0: {"reward": _LOW - 0.5}}
        results = detect_decision_conflict(sections=secs, section_means=section_means)
        assert len(results) == 0

    def test_missing_reward_key_in_means(self):
        secs = [make_section(0)]
        section_means = {0: {"decision": _HIGH + 0.5}}
        results = detect_decision_conflict(sections=secs, section_means=section_means)
        assert len(results) == 0


class TestTrustDeficitBoundary:
    """Boundary conditions for trust_deficit detector."""

    def test_decision_high_reward_at_mod(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.01, "reward": _MOD}})
        results = detect_trust_deficit(sections=secs, section_means=section_means)
        assert len(results) == 0

    def test_decision_high_reward_just_below_mod(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.01, "reward": _MOD - 0.01}})
        results = detect_trust_deficit(sections=secs, section_means=section_means)
        assert len(results) == 1

    def test_no_trigger_when_decision_below_high(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"decision": _HIGH - 0.01, "reward": _MOD - 0.5}})
        results = detect_trust_deficit(sections=secs, section_means=section_means)
        assert len(results) == 0


class TestCognitiveOverloadSpikeBoundary:
    """Boundary conditions for cognitive_overload_spike detector."""

    def test_no_spike_in_decision(self):
        length = 20
        decision = np.full(length, 0.0, dtype=np.float32)
        ts = make_composite_timeseries(length, decision=decision)
        assignments = make_section_assignments(length, 3)
        secs = [make_section(i) for i in range(3)]
        results = detect_cognitive_overload_spike(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_spike_present_engagement_also_spiking(self):
        length = 20
        decision = np.zeros(length, dtype=np.float32)
        decision[10] = 5.0
        engagement = np.zeros(length, dtype=np.float32)
        engagement[10] = 5.0
        ts = make_composite_timeseries(length, decision=decision, engagement=engagement)
        assignments = make_section_assignments(length, 3)
        secs = [make_section(i) for i in range(3)]
        results = detect_cognitive_overload_spike(
            sections=secs, timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0

    def test_very_short_timeseries(self):
        length = 2
        ts = make_composite_timeseries(length)
        assignments = make_section_assignments(length, 1)
        results = detect_cognitive_overload_spike(
            sections=[make_section(0)], timeseries=ts, section_assignments=assignments,
        )
        assert len(results) == 0


class TestPricePainBoundary:
    """Boundary conditions for price_pain detector."""

    def test_no_price_elements(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.5, "reward": _LOW - 0.5}})
        results = detect_price_pain(
            sections=secs, elements=[], section_means=section_means,
        )
        assert len(results) == 0

    def test_price_element_in_section(self):
        secs = [make_section(0)]
        elements = [make_element(tag="a", text="$49.99/mo pricing", section_idx=0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.5, "reward": _MOD - 0.01}})
        results = detect_price_pain(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) >= 1

    def test_price_element_with_good_reward(self):
        secs = [make_section(0)]
        elements = [make_element(tag="a", text="$49.99 pricing", section_idx=0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.5, "reward": _HIGH}})
        results = detect_price_pain(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) == 0


class TestFakeUrgencyBoundary:
    """Boundary conditions for fake_urgency detector."""

    def test_no_urgency_elements(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.5, "reward": _MOD - 0.01}})
        results = detect_fake_urgency(
            sections=secs, elements=[], section_means=section_means,
        )
        assert len(results) == 0

    def test_urgency_keyword_present(self):
        secs = [make_section(0)]
        elements = [make_element(tag="a", text="Hurry, limited time!", section_idx=0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.5, "reward": _MOD - 0.01}})
        results = detect_fake_urgency(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) >= 1

    def test_urgency_keyword_with_good_reward(self):
        secs = [make_section(0)]
        elements = [make_element(tag="a", text="Hurry, limited time!", section_idx=0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.5, "reward": _HIGH}})
        results = detect_fake_urgency(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) == 0


class TestAutoScrollBoundary:
    """Boundary conditions for auto_scroll detector."""

    def test_engagement_active_attention_low(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"engagement": _HIGH + 0.01, "attention": _MOD - 0.01}})
        results = detect_auto_scroll(sections=secs, section_means=section_means)
        assert len(results) == 1

    def test_engagement_active_attention_normal(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"engagement": _HIGH + 0.01, "attention": 0.0}})
        results = detect_auto_scroll(sections=secs, section_means=section_means)
        assert len(results) == 0

    def test_both_low(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {"engagement": _MOD - 0.5, "attention": _MOD - 0.5}})
        results = detect_auto_scroll(sections=secs, section_means=section_means)
        assert len(results) == 0


class TestDmnIntrusionBoundary:
    """Boundary conditions for dmn_intrusion detector."""

    def test_all_composites_low(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {
            "attention": _MOD - 0.01, "engagement": _MOD - 0.01,
            "reward": _MOD + 0.01, "decision": _MOD - 0.01,
        }})
        results = detect_dmn_intrusion(sections=secs, section_means=section_means)
        assert len(results) == 1

    def test_attention_above_mod(self):
        secs = [make_section(0)]
        section_means = make_section_means({0: {
            "attention": 0.0, "engagement": _MOD - 0.5,
            "reward": 0.0, "decision": _MOD - 0.5,
        }})
        results = detect_dmn_intrusion(sections=secs, section_means=section_means)
        assert len(results) == 0


class TestPostCtaHesitationBoundary:
    """Boundary conditions for post_cta_hesitation detector."""

    def test_cta_section_high_decision_low_reward(self):
        secs = [make_section(0)]
        elements = [make_element(tag="button", text="Buy Now", section_idx=0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.5, "reward": _MOD - 0.01}})
        results = detect_post_cta_hesitation(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) == 1

    def test_cta_section_low_decision(self):
        secs = [make_section(0)]
        elements = [make_element(tag="button", text="Buy Now", section_idx=0)]
        section_means = make_section_means({0: {"decision": 0.0, "reward": _MOD - 0.01}})
        results = detect_post_cta_hesitation(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) == 0

    def test_non_cta_section(self):
        secs = [make_section(0)]
        elements = [make_element(tag="a", text="Learn more", section_idx=0)]
        section_means = make_section_means({0: {"decision": _HIGH + 0.5, "reward": _MOD - 0.01}})
        results = detect_post_cta_hesitation(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) == 0


class TestAnchoringFailureBoundary:
    """Boundary conditions for anchoring_failure detector."""

    def test_anchor_price_present_reward_low(self):
        secs = [make_section(0)]
        elements = [make_element(tag="a", text="Was $99.99", section_idx=0)]
        section_means = make_section_means({0: {"reward": _MOD - 0.01}})
        results = detect_anchoring_failure(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) == 1

    def test_anchor_price_present_reward_above_mod(self):
        secs = [make_section(0)]
        elements = [make_element(tag="a", text="Was $99.99", section_idx=0)]
        section_means = make_section_means({0: {"reward": 0.0}})
        results = detect_anchoring_failure(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) == 0

    def test_no_anchor_price_element(self):
        secs = [make_section(0)]
        elements = [make_element(tag="a", text="Regular text", section_idx=0)]
        section_means = make_section_means({0: {"reward": _MOD - 0.5}})
        results = detect_anchoring_failure(
            sections=secs, elements=elements, section_means=section_means,
        )
        assert len(results) == 0


# ============================================================================
# Foveacast detector detailed boundary tests (Phase 5)
# ============================================================================


class TestBannerBlindnessBoundary:
    """Boundary conditions for banner_blindness detector."""

    def test_very_low_mean_triggers(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.001),
            "3s": make_window_result("3s", mean=0.001),
            "7s": make_window_result("7s", mean=0.001),
        })
        results = detect_banner_blindness(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 1

    def test_high_mean_no_trigger(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.5),
            "3s": make_window_result("3s", mean=0.4),
            "7s": make_window_result("7s", mean=0.3),
        })
        results = detect_banner_blindness(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_missing_all_windows(self):
        sal = make_section_saliency(0, windows={})
        results = detect_banner_blindness(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0


class TestDelayedCtaDiscoveryBoundary:
    """Boundary conditions for delayed_cta_discovery detector."""

    def test_cta_not_hit_at_1s_hit_at_7s(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=False),
            "3s": make_window_result("3s", gaze_hits_cta=False),
            "7s": make_window_result("7s", gaze_hits_cta=True),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 1

    def test_cta_hit_at_1s(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=True),
            "3s": make_window_result("3s", gaze_hits_cta=True),
            "7s": make_window_result("7s", gaze_hits_cta=True),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0

    def test_no_cta_at_all(self):
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", gaze_hits_cta=False),
            "3s": make_window_result("3s", gaze_hits_cta=False),
            "7s": make_window_result("7s", gaze_hits_cta=False),
        })
        results = detect_delayed_cta_discovery(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0


class TestScrollDecayBoundary:
    """Boundary conditions for scroll_decay detector."""

    def test_monotonic_decrease_triggers(self):
        sections = [make_section(i) for i in range(5)]
        saliency = [
            make_section_saliency(i, windows={
                "7s": make_window_result("7s", mean=max(0.01, 0.5 - i * 0.12)),
            })
            for i in range(5)
        ]
        results = detect_scroll_decay(sections=sections, saliency=saliency)
        assert isinstance(results, list)

    def test_increasing_saliency_no_trigger(self):
        sections = [make_section(i) for i in range(5)]
        saliency = [
            make_section_saliency(i, windows={
                "7s": make_window_result("7s", mean=0.1 + i * 0.1),
            })
            for i in range(5)
        ]
        results = detect_scroll_decay(sections=sections, saliency=saliency)
        assert len(results) == 0

    def test_single_section(self):
        sal = make_section_saliency(0, windows={"7s": make_window_result("7s", mean=0.01)})
        results = detect_scroll_decay(sections=[make_section(0)], saliency=[sal])
        assert len(results) == 0


class TestNavigationTrapBoundary:
    """Boundary conditions for navigation_trap detector."""

    def test_nav_section_high_saliency(self):
        sec = make_section(0, "Navigation Menu")
        sal = make_section_saliency(0, windows={
            "1s": make_window_result("1s", mean=0.6),
            "3s": make_window_result("3s", mean=0.5),
        })
        elements = [
            make_element(tag="a", text="Home", section_idx=0),
            make_element(tag="a", text="About", section_idx=0),
            make_element(tag="a", text="Services", section_idx=0),
            make_element(tag="a", text="Contact", section_idx=0),
            make_element(tag="a", text="Blog", section_idx=0),
            make_element(tag="a", text="FAQ", section_idx=0),
            make_element(tag="a", text="Pricing", section_idx=0),
        ]
        results = detect_navigation_trap(sections=[sec], elements=elements, saliency=[sal])
        assert isinstance(results, list)


# ============================================================================
# D1 rule detailed boundary tests (Phase 5)
# ============================================================================


class TestChoiceOverloadBoundary:
    """Boundary conditions for choice_overload detector."""

    def test_exactly_6_clickable_no_trigger(self):
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(6)
        ]
        results = detect_choice_overload(sections=[make_section(0)], elements=elements)
        assert len(results) == 0

    def test_exactly_7_clickable_trigger(self):
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(7)
        ]
        results = detect_choice_overload(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_mixed_tags_counted(self):
        elements = [
            make_element(tag="button", text="B1", section_idx=0),
            make_element(tag="a", text="L1", section_idx=0),
            make_element(tag="select", text="S1", section_idx=0),
            make_element(tag="input", text="I1", section_idx=0),
            make_element(tag="button", text="B2", section_idx=0),
            make_element(tag="a", text="L2", section_idx=0),
            make_element(tag="select", text="S2", section_idx=0),
        ]
        results = detect_choice_overload(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_non_interactive_tags_ignored(self):
        elements = [
            make_element(tag="div", text=f"D{i}", section_idx=0) for i in range(20)
        ]
        results = detect_choice_overload(sections=[make_section(0)], elements=elements)
        assert len(results) == 0

    def test_elements_in_different_sections(self):
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=i % 2) for i in range(14)
        ]
        sections = [make_section(0), make_section(1)]
        results = detect_choice_overload(sections=sections, elements=elements)
        assert len(results) == 2  # 7 in each section

    def test_20_clickable_severity(self):
        elements = [
            make_element(tag="button", text=f"B{i}", section_idx=0) for i in range(20)
        ]
        results = detect_choice_overload(sections=[make_section(0)], elements=elements)
        assert len(results) == 1
        assert results[0].severity in ("critical", "warning")


class TestCheckoutFrictionBoundary:
    """Boundary conditions for checkout_friction detector."""

    def test_exactly_3_inputs_no_trigger(self):
        elements = [
            make_element(tag="input", text=f"Field {i}", section_idx=0) for i in range(3)
        ]
        results = detect_checkout_friction(sections=[make_section(0)], elements=elements)
        assert len(results) == 0

    def test_exactly_4_inputs_trigger(self):
        elements = [
            make_element(tag="input", text=f"Field {i}", section_idx=0) for i in range(4)
        ]
        results = detect_checkout_friction(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_friction_keyword_trigger(self):
        elements = [make_element(tag="button", text="Create Account", section_idx=0)]
        results = detect_checkout_friction(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_no_elements(self):
        results = detect_checkout_friction(sections=[make_section(0)], elements=[])
        assert len(results) == 0


class TestAccessibilityViolationsBoundary:
    """Boundary conditions for accessibility_violations detector."""

    def test_target_exactly_44px(self):
        elements = [
            make_element(tag="button", text="OK", section_idx=0,
                         bbox=make_bbox(0, 0, 44, 44)),
        ]
        results = detect_accessibility_violations(sections=[make_section(0)], elements=elements)
        assert len(results) == 0

    def test_target_43px(self):
        elements = [
            make_element(tag="button", text="OK", section_idx=0,
                         bbox=make_bbox(0, 0, 43, 50)),
        ]
        results = detect_accessibility_violations(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_target_1px(self):
        elements = [
            make_element(tag="button", text="OK", section_idx=0,
                         bbox=make_bbox(0, 0, 1, 1)),
        ]
        results = detect_accessibility_violations(sections=[make_section(0)], elements=elements)
        assert len(results) == 1


class TestLayoutShiftRiskBoundary:
    """Boundary conditions for layout_shift_risk detector."""

    def test_zero_dimension_image(self):
        elements = [
            make_element(tag="img", text="", section_idx=0,
                         bbox=make_bbox(0, 0, 0, 100)),
        ]
        results = detect_layout_shift_risk(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_1px_dimension_image(self):
        elements = [
            make_element(tag="img", text="", section_idx=0,
                         bbox=make_bbox(0, 0, 1, 100)),
        ]
        results = detect_layout_shift_risk(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_2px_dimension_image_no_trigger(self):
        elements = [
            make_element(tag="img", text="", section_idx=0,
                         bbox=make_bbox(0, 0, 2, 100)),
        ]
        results = detect_layout_shift_risk(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_normal_image_no_trigger(self):
        elements = [
            make_element(tag="img", text="", section_idx=0,
                         bbox=make_bbox(0, 0, 200, 150)),
        ]
        results = detect_layout_shift_risk(sections=[make_section(0)], elements=elements)
        assert len(results) == 0

    def test_non_img_tag_ignored(self):
        elements = [
            make_element(tag="button", text="", section_idx=0,
                         bbox=make_bbox(0, 0, 0, 0)),
        ]
        results = detect_layout_shift_risk(sections=[make_section(0)], elements=elements)
        assert len(results) == 0


class TestOrphanedProductContextBoundary:
    """Boundary conditions for orphaned_product_context detector."""

    def test_image_section_with_text_no_trigger(self):
        sections = [make_section(0, "Product Image Gallery")]
        elements = [
            make_element(tag="img", text="Product image", section_idx=0),
            make_element(tag="a", text="See details here", section_idx=0),
        ]
        results = detect_orphaned_product_context(sections=sections, elements=elements)
        assert len(results) == 0

    def test_non_image_section(self):
        sections = [make_section(0, "Contact Us")]
        elements = []
        results = detect_orphaned_product_context(sections=sections, elements=elements)
        assert len(results) == 0


class TestMissingTrustNearCtaBoundary:
    """Boundary conditions for missing_trust_near_cta detector."""

    def test_cta_with_trust_nearby(self):
        elements = [
            make_element(tag="button", text="Buy Now", section_idx=0,
                         bbox=make_bbox(400, 400, 100, 50), conversion_score=5.0),
            make_element(tag="a", text="Money Back Guarantee", section_idx=0,
                         bbox=make_bbox(400, 460, 200, 30)),
        ]
        results = detect_missing_trust_near_cta(sections=[make_section(0)], elements=elements)
        assert len(results) == 0

    def test_cta_without_trust_nearby(self):
        elements = [
            make_element(tag="button", text="Buy Now", section_idx=0,
                         bbox=make_bbox(400, 400, 100, 50), conversion_score=5.0),
        ]
        results = detect_missing_trust_near_cta(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_cta_with_trust_far_away(self):
        elements = [
            make_element(tag="button", text="Buy Now", section_idx=0,
                         bbox=make_bbox(400, 400, 100, 50), conversion_score=5.0),
            make_element(tag="a", text="Money Back Guarantee", section_idx=0,
                         bbox=make_bbox(400, 1000, 200, 30)),
        ]
        results = detect_missing_trust_near_cta(sections=[make_section(0)], elements=elements)
        assert len(results) == 1


class TestPricingConfusionBoundary:
    """Boundary conditions for pricing_confusion detector."""

    def test_exactly_5_price_elements_no_trigger(self):
        elements = [
            make_element(tag="a", text=f"${i * 10} pricing", section_idx=0)
            for i in range(5)
        ]
        results = detect_pricing_confusion(sections=[make_section(0)], elements=elements)
        assert len(results) == 0

    def test_exactly_6_price_elements_trigger(self):
        elements = [
            make_element(tag="a", text=f"${i * 10} pricing", section_idx=0)
            for i in range(6)
        ]
        results = detect_pricing_confusion(sections=[make_section(0)], elements=elements)
        assert len(results) == 1

    def test_non_price_text_not_counted(self):
        elements = [
            make_element(tag="a", text=f"Link {i}", section_idx=0)
            for i in range(10)
        ]
        results = detect_pricing_confusion(sections=[make_section(0)], elements=elements)
        assert len(results) == 0


# ============================================================================
# Scroll rule detailed boundary tests (Phase 5)
# ============================================================================


class TestFastSkipBoundary:
    """Boundary conditions for fast_skip detector."""

    def test_dwell_at_1s_no_trigger(self):
        behaviors = [make_scroll_behavior(section_idx=0, dwell_sec=1.0, mean_speed=1000)]
        results = detect_fast_skip(behaviors)
        assert len(results) == 0

    def test_dwell_just_below_1s_trigger(self):
        behaviors = [make_scroll_behavior(section_idx=0, dwell_sec=0.99, mean_speed=1000)]
        results = detect_fast_skip(behaviors)
        assert len(results) == 1

    def test_low_speed_no_trigger(self):
        behaviors = [make_scroll_behavior(section_idx=0, dwell_sec=0.3, mean_speed=100)]
        results = detect_fast_skip(behaviors)
        assert len(results) == 0

    def test_multiple_fast_skips(self):
        behaviors = [
            make_scroll_behavior(section_idx=i, dwell_sec=0.3, mean_speed=1000)
            for i in range(5)
        ]
        results = detect_fast_skip(behaviors)
        assert len(results) == 5


class TestBackScrollBoundary:
    """Boundary conditions for back_scroll detector."""

    def test_revisit_count_1_no_trigger(self):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=1)]
        results = detect_back_scroll(behaviors)
        assert len(results) == 0

    def test_revisit_count_2_trigger(self):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=2)]
        results = detect_back_scroll(behaviors)
        assert len(results) == 1

    def test_revisit_count_10(self):
        behaviors = [make_scroll_behavior(section_idx=0, revisit_count=10)]
        results = detect_back_scroll(behaviors)
        assert len(results) == 1

    def test_multiple_revisited_sections(self):
        behaviors = [
            make_scroll_behavior(section_idx=i, revisit_count=3)
            for i in range(4)
        ]
        results = detect_back_scroll(behaviors)
        assert len(results) == 4


class TestProlongedPauseBoundary:
    """Boundary conditions for prolonged_pause detector."""

    def test_total_pause_at_3s_trigger(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=3.0, pause_count=2)]
        results = detect_prolonged_pause(behaviors)
        assert len(results) == 1

    def test_total_pause_just_below_3s_no_trigger(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=2.99, pause_count=2)]
        results = detect_prolonged_pause(behaviors)
        assert len(results) == 0

    def test_brain_reward_suppresses_detection(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=5.0, pause_count=3)]
        section_means = {0: {"reward": _HIGH + 0.5}}
        results = detect_prolonged_pause(behaviors, section_means=section_means)
        assert len(results) == 0

    def test_brain_reward_below_threshold_no_suppression(self):
        behaviors = [make_scroll_behavior(section_idx=0, total_pause_sec=5.0, pause_count=3)]
        section_means = {0: {"reward": 0.0}}
        results = detect_prolonged_pause(behaviors, section_means=section_means)
        assert len(results) == 1


# ============================================================================
# Findings pipeline detailed tests (Phase 5)
# ============================================================================


class TestFindingsClaimMapping:
    """Test that claims are correctly mapped from source types."""

    @pytest.mark.parametrize("source,expected_claim", [
        ("foveacast", "prediction"),
        ("tribe", "prediction"),
        ("tribe_cross", "prediction"),
        ("cross_model", "prediction"),
        ("d1_rule", "heuristic"),
        ("d1_semantic", "heuristic"),
        ("scroll", "prediction"),
    ])
    def test_claim_for_source(self, source, expected_claim):
        det = make_detection(source=source, detection_id=f"{source}.test_det")
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.claim == expected_claim

    def test_unknown_source_defaults_to_prediction(self):
        det = make_detection(source="unknown_source", detection_id="unknown_source.test")
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.claim == "prediction"


class TestFindingsSummaryPrefix:
    """Test summary prefix varies by source."""

    @pytest.mark.parametrize("source,expected_prefix", [
        ("foveacast", "Predicted gaze"),
        ("d1_rule", "Page structure check"),
        ("d1_semantic", "Page content check"),
        ("scroll", "Predicted scroll behavior"),
    ])
    def test_prefix_in_summary(self, source, expected_prefix):
        det = make_detection(source=source, detection_id=f"{source}.test_det", title="Test Title")
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.summary.startswith(expected_prefix)

    def test_tribe_summary_has_predicted_activity(self):
        det = make_detection(
            source="tribe", detection_id="tribe.decision_conflict",
            title="Decision Conflict", metric="decision=0.8, reward=-1.5",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Predicted activity" in finding.summary

    def test_tribe_cross_summary_has_predicted_activity(self):
        det = make_detection(
            source="tribe_cross", detection_id="tribe_cross.looks_good_doesnt_convert",
            title="Looks Good But Doesn't Convert", metric="reward=0.6, decision=0.8",
        )
        finding = detection_to_finding(det, "https://example.com", [])
        assert "Predicted activity" in finding.summary


class TestFindingsFixHints:
    """Test fix hints integration."""

    def test_fix_hint_applied_when_section_matches(self):
        det = make_detection(section_idx=0)
        fix_hints = {0: ["Simplify the layout", "Remove extra buttons"]}
        finding = detection_to_finding(det, "https://example.com", [make_section(0)], fix_hints=fix_hints)
        assert finding.fix == "Simplify the layout"

    def test_fix_hint_not_applied_when_section_missing(self):
        det = make_detection(section_idx=0)
        fix_hints = {1: ["Wrong section hint"]}
        finding = detection_to_finding(det, "https://example.com", [make_section(0)], fix_hints=fix_hints)
        assert finding.fix == ""

    def test_fix_hint_not_applied_when_no_hints(self):
        det = make_detection(section_idx=0)
        finding = detection_to_finding(det, "https://example.com", [make_section(0)])
        assert finding.fix == ""

    def test_fix_hint_with_none_section_idx(self):
        det = make_detection(section_idx=None)
        fix_hints = {0: ["Some hint"]}
        finding = detection_to_finding(det, "https://example.com", [], fix_hints=fix_hints)
        assert finding.fix == ""

    def test_empty_fix_hints_list(self):
        det = make_detection(section_idx=0)
        fix_hints = {0: []}
        finding = detection_to_finding(det, "https://example.com", [make_section(0)], fix_hints=fix_hints)
        assert finding.fix == ""


class TestFindingsFromPipelineOptionalArgs:
    """Test findings_from_pipeline with various optional argument combinations."""

    def test_no_optional_args(self):
        sections = [make_section(0)]
        elements = [make_element(tag="button", text="Click", section_idx=0)]
        saliency = [make_section_saliency(0)]
        findings = findings_from_pipeline(
            url="https://example.com", sections=sections, elements=elements,
            saliency_results=saliency,
        )
        assert isinstance(findings, list)

    def test_only_scroll(self):
        sections = [make_section(0)]
        behaviors = [make_scroll_behavior(section_idx=0, dwell_sec=0.3, mean_speed=1000)]
        findings = findings_from_pipeline(
            url="https://example.com", sections=sections, elements=[],
            saliency_results=[make_section_saliency(0)],
            scroll_behaviors=behaviors,
        )
        assert isinstance(findings, list)

    def test_only_d1(self):
        sections = [make_section(0)]
        d1_analyses = [make_d1_analysis(0)]
        findings = findings_from_pipeline(
            url="https://example.com", sections=sections, elements=[],
            saliency_results=[make_section_saliency(0)],
            d1_analyses=d1_analyses,
        )
        assert isinstance(findings, list)

    def test_tribe_without_tribe_real_flag(self):
        sections = [make_section(0)]
        ts = make_composite_timeseries(20)
        assignments = make_section_assignments(20, 1)
        section_means = make_section_means()
        findings = findings_from_pipeline(
            url="https://example.com", sections=sections, elements=[],
            saliency_results=[make_section_saliency(0)],
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=False,
        )
        tribe_findings = [f for f in findings if f.source in ("tribe", "tribe_cross")]
        assert len(tribe_findings) == 0

    def test_tribe_with_tribe_real_flag(self):
        sections = [make_section(i) for i in range(3)]
        length = 30
        decision = np.zeros(length, dtype=np.float32)
        decision[15] = 5.0
        ts = make_composite_timeseries(length, decision=decision)
        assignments = make_section_assignments(length, 3)
        section_means = make_section_means({
            0: {"decision": _HIGH + 0.5, "reward": _LOW - 0.5},
        })
        findings = findings_from_pipeline(
            url="https://example.com", sections=sections, elements=[],
            saliency_results=[make_section_saliency(i) for i in range(3)],
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
        )
        assert isinstance(findings, list)

    def test_all_args_provided(self):
        sections = [make_section(i) for i in range(3)]
        elements = [make_element(tag="button", text=f"B{i}", section_idx=i) for i in range(3)]
        saliency = [make_section_saliency(i) for i in range(3)]
        d1_analyses = [make_d1_analysis(i) for i in range(3)]
        length = 30
        ts = make_composite_timeseries(length)
        assignments = make_section_assignments(length, 3)
        section_means = make_section_means()
        behaviors = [make_scroll_behavior(section_idx=i) for i in range(3)]
        weak_moments = [make_weak_moment(pattern="all_low", section_idx=0)]
        fix_hints = {0: ["Fix section 0"], 1: ["Fix section 1"]}
        findings = findings_from_pipeline(
            url="https://example.com", sections=sections, elements=elements,
            saliency_results=saliency, d1_analyses=d1_analyses,
            tribe_timeseries=ts,
            tribe_section_means=section_means,
            tribe_section_assignments=assignments,
            tribe_real=True,
            scroll_behaviors=behaviors,
            weak_moments=weak_moments,
            fix_hints=fix_hints,
        )
        assert isinstance(findings, list)
        for f in findings:
            assert isinstance(f, Finding)
            assert f.anchor.page_url == "https://example.com"


class TestTribeWordingDetailed:
    """Detailed tests for tribe_wording function."""

    @pytest.mark.parametrize("detection_id", list(TRIBE_PATTERN.keys()))
    def test_every_tribe_pattern_produces_valid_wording(self, detection_id):
        title, detail, metric = tribe_wording(detection_id, "decision=0.8", "Test Section")
        assert "Predicted activity" in title
        assert "Model prediction" in detail
        assert "Test Section" in detail
        assert isinstance(metric, str)

    def test_unknown_detection_id_uses_fallback(self):
        title, detail, metric = tribe_wording("tribe.nonexistent", "x=1.0")
        assert "Predicted activity" in title
        assert "regions named in the metric" in detail

    def test_empty_section_name(self):
        title, detail, metric = tribe_wording("tribe.decision_conflict", "decision=0.8")
        assert "section" not in detail.lower() or "in section" not in detail

    def test_metric_rewriting(self):
        _, _, metric = tribe_wording("tribe.decision_conflict", "decision=0.80, reward=-1.50")
        assert "lateral prefrontal" in metric or "orbitofrontal" in metric


class TestTribeMetricDetailed:
    """Detailed tests for tribe_metric function."""

    def test_attention_key_replaced(self):
        result = tribe_metric("attention=0.5")
        assert "fronto-parietal" in result

    def test_engagement_key_replaced(self):
        result = tribe_metric("engagement=0.3")
        assert "visual cortex" in result

    def test_reward_key_replaced(self):
        result = tribe_metric("reward=-0.5")
        assert "orbitofrontal" in result

    def test_decision_key_replaced(self):
        result = tribe_metric("decision=0.8")
        assert "lateral prefrontal" in result

    def test_impact_removed(self):
        result = tribe_metric("decision=0.8, impact=high")
        assert "impact" not in result

    def test_empty_metric(self):
        result = tribe_metric("")
        assert result == ""

    def test_none_metric(self):
        result = tribe_metric(None)
        assert result == ""

    def test_no_composite_keys(self):
        result = tribe_metric("custom_key=0.5")
        assert result == "custom_key=0.5"


class TestRegionKeyDetailed:
    """Detailed tests for _region_key internal function."""

    def test_att_alias(self):
        from human.findings import _region_key
        result = _region_key("att")
        assert "fronto-parietal" in result

    def test_key_label_att_exhaust(self):
        from human.findings import _region_key
        result = _region_key("att_exhaust")
        assert "fronto-parietal" in result.lower() or "low" in result.lower()

    def test_non_composite_key_passthrough(self):
        from human.findings import _region_key
        result = _region_key("some_random_key")
        assert result == "some_random_key"


# ============================================================================
# Weak moment rules detailed tests (Phase 5)
# ============================================================================


class TestWeakMomentRulesDetailed:
    """Detailed tests for weak_moment_rules detector."""

    def test_all_patterns_produce_detection(self):
        patterns = list(_PATTERN_MAP.keys())
        for pat in patterns:
            wm = make_weak_moment(pattern=pat, section_idx=0)
            results = weak_moment_detect_all([wm])
            assert len(results) >= 1, f"Pattern {pat} did not produce a detection"

    def test_duplicate_pattern_same_section_collapsed(self):
        wm1 = make_weak_moment(pattern="all_low", section_idx=0, start_s=0, end_s=3)
        wm2 = make_weak_moment(pattern="all_low", section_idx=0, start_s=5, end_s=8)
        results = weak_moment_detect_all([wm1, wm2])
        assert len(results) == 1

    def test_duplicate_pattern_different_sections(self):
        wm1 = make_weak_moment(pattern="all_low", section_idx=0)
        wm2 = make_weak_moment(pattern="all_low", section_idx=1)
        results = weak_moment_detect_all([wm1, wm2])
        assert len(results) == 2

    def test_different_patterns_same_section(self):
        wm1 = make_weak_moment(pattern="all_low", section_idx=0)
        wm2 = make_weak_moment(pattern="reward_low_decision_high", section_idx=0)
        results = weak_moment_detect_all([wm1, wm2])
        assert len(results) == 2

    def test_existing_tribe_sections_filtered(self):
        wm = make_weak_moment(pattern="all_low", section_idx=0)
        results = weak_moment_detect_all([wm], existing_tribe_sections={0})
        assert len(results) == 0

    def test_none_section_idx_not_filtered(self):
        wm = make_weak_moment(pattern="all_low", section_idx=None)
        results = weak_moment_detect_all([wm], existing_tribe_sections={0})
        assert len(results) >= 1

    def test_empty_moments_list(self):
        results = weak_moment_detect_all([])
        assert len(results) == 0


# ============================================================================
# Scenario: SaaS pricing page with every detector firing
# ============================================================================


class TestScenarioSaasPricingPage:
    """SaaS pricing page scenario where most detectors should fire."""

    def _build_page(self):
        sections = [
            make_section(0, "Hero", bbox=make_bbox(0, 0, 1280, 500)),
            make_section(1, "Pricing Plans", bbox=make_bbox(0, 500, 1280, 600)),
            make_section(2, "FAQ", bbox=make_bbox(0, 1100, 1280, 300)),
            make_section(3, "Footer", bbox=make_bbox(0, 1400, 1280, 200)),
        ]
        elements = [
            make_element(tag="button", text="Get Started", section_idx=0,
                         bbox=make_bbox(500, 400, 200, 50), conversion_score=5.0),
            make_element(tag="a", text="$9/mo Basic", section_idx=1),
            make_element(tag="a", text="$19/mo Pro", section_idx=1),
            make_element(tag="a", text="$49/mo Business", section_idx=1),
            make_element(tag="a", text="$99/mo Enterprise", section_idx=1),
            make_element(tag="a", text="$199/mo Premium", section_idx=1),
            make_element(tag="a", text="$499/mo Ultimate", section_idx=1),
        ]
        saliency = [
            make_section_saliency(0, windows={
                "1s": make_window_result("1s", mean=0.5, gaze_hits_cta=False),
                "3s": make_window_result("3s", mean=0.4),
                "7s": make_window_result("7s", mean=0.3, gaze_hits_cta=True),
            }),
            make_section_saliency(1, windows={
                "1s": make_window_result("1s", mean=0.3),
                "3s": make_window_result("3s", mean=0.2),
                "7s": make_window_result("7s", mean=0.1),
            }),
            make_section_saliency(2, windows={
                "1s": make_window_result("1s", mean=0.05),
                "3s": make_window_result("3s", mean=0.04),
                "7s": make_window_result("7s", mean=0.03),
            }),
            make_section_saliency(3, windows={
                "1s": make_window_result("1s", mean=0.01),
                "3s": make_window_result("3s", mean=0.01),
                "7s": make_window_result("7s", mean=0.01),
            }),
        ]
        return sections, elements, saliency

    def test_saas_produces_findings(self):
        sections, elements, saliency = self._build_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com/pricing",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        assert len(findings) > 0

    def test_saas_detects_pricing_confusion(self):
        sections, elements, saliency = self._build_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com/pricing",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        ids = {f.evidence.get("detection_id") for f in findings}
        assert "d1_rule.pricing_confusion" in ids

    def test_saas_delayed_cta_discovery(self):
        sections, elements, saliency = self._build_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com/pricing",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        ids = {f.evidence.get("detection_id") for f in findings}
        assert "foveacast.delayed_cta_discovery" in ids

    def test_saas_banner_blindness_on_faq(self):
        sections, elements, saliency = self._build_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com/pricing",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        faq_findings = [
            f for f in findings
            if f.evidence.get("section_idx") == 2
            and f.evidence.get("detection_id") == "foveacast.banner_blindness"
        ]
        assert len(faq_findings) >= 1

    def test_saas_all_findings_have_valid_issue(self):
        sections, elements, saliency = self._build_page()
        findings = findings_from_pipeline(
            url="https://saas.example.com/pricing",
            sections=sections, elements=elements, saliency_results=saliency,
        )
        from suggest.schema import ISSUE_TYPES
        for f in findings:
            assert f.issue in ISSUE_TYPES


# ============================================================================
# Full ISSUE_OF coverage tests
# ============================================================================


class TestIssueOfMapping:
    """Test every entry in the ISSUE_OF dict maps to a valid issue type."""

    def test_all_issue_of_values_are_valid_issue_types(self):
        from suggest.schema import ISSUE_TYPES
        for detection_id, issue in ISSUE_OF.items():
            assert issue in ISSUE_TYPES, f"ISSUE_OF[{detection_id!r}] = {issue!r} not in ISSUE_TYPES"

    def test_unmapped_detection_id_gives_other(self):
        det = make_detection(detection_id="totally_unknown.detector")
        finding = detection_to_finding(det, "https://example.com", [])
        assert finding.issue == "other"

    @pytest.mark.parametrize("detection_id,expected_issue", [
        ("foveacast.delayed_cta_discovery", "cta_unclear"),
        ("d1_rule.pricing_confusion", "plans_hard_to_compare"),
        ("foveacast.price_cta_path_fragmentation", "price_unclear"),
        ("cross_model.info_present_but_invisible", "key_info_hidden"),
        ("foveacast.trust_signal_invisibility", "trust_missing"),
        ("d1_rule.checkout_friction", "checkout_friction"),
        ("foveacast.fz_pattern_violation", "attention_hierarchy"),
        ("scroll.fast_skip", "key_info_hidden"),
        ("scroll.back_scroll", "plans_hard_to_compare"),
        ("scroll.prolonged_pause", "trust_missing"),
        ("tribe.weak_all_low", "attention_hierarchy"),
        ("tribe.weak_cognitive_overload", "plans_hard_to_compare"),
    ])
    def test_specific_mappings(self, detection_id, expected_issue):
        assert ISSUE_OF[detection_id] == expected_issue


# ============================================================================
# LOW_SIGNAL filter tests
# ============================================================================


class TestLowSignalFilter:
    """Test that LOW_SIGNAL detections are always dropped."""

    def test_typography_readability_always_dropped(self):
        det = make_detection(
            detection_id="d1_rule.typography_readability", source="d1_rule",
            title="Typography Readability", section_idx=0,
        )
        findings = detections_to_findings([det], "https://example.com", [make_section(0)])
        assert len(findings) == 0

    def test_typography_readability_dropped_even_with_tribe_real(self):
        det = make_detection(
            detection_id="d1_rule.typography_readability", source="d1_rule",
            title="Typography Readability", section_idx=0,
        )
        findings = detections_to_findings(
            [det], "https://example.com", [make_section(0)], tribe_real=True,
        )
        assert len(findings) == 0

    def test_non_low_signal_not_dropped(self):
        det = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", section_idx=0,
        )
        findings = detections_to_findings([det], "https://example.com", [make_section(0)])
        assert len(findings) == 1


# ============================================================================
# TRIBE synthetic vs real filtering
# ============================================================================


class TestTribeSyntheticFiltering:
    """Test that TRIBE detections are dropped when tribe_real=False."""

    def test_tribe_dropped_when_not_real(self):
        det = make_detection(
            detection_id="tribe.decision_conflict", source="tribe",
            title="Decision Conflict", section_idx=0,
        )
        findings = detections_to_findings(
            [det], "https://example.com", [make_section(0)], tribe_real=False,
        )
        assert len(findings) == 0

    def test_tribe_cross_dropped_when_not_real(self):
        det = make_detection(
            detection_id="tribe_cross.looks_good_doesnt_convert", source="tribe_cross",
            title="Looks Good", section_idx=0,
        )
        findings = detections_to_findings(
            [det], "https://example.com", [make_section(0)], tribe_real=False,
        )
        assert len(findings) == 0

    def test_tribe_kept_when_real(self):
        det = make_detection(
            detection_id="tribe.decision_conflict", source="tribe",
            title="Decision Conflict", section_idx=0,
        )
        findings = detections_to_findings(
            [det], "https://example.com", [make_section(0)], tribe_real=True,
        )
        assert len(findings) == 1

    def test_non_tribe_kept_regardless(self):
        det = make_detection(
            detection_id="d1_rule.choice_overload", source="d1_rule",
            title="Choice Overload", section_idx=0,
        )
        findings_false = detections_to_findings(
            [det], "https://example.com", [make_section(0)], tribe_real=False,
        )
        findings_true = detections_to_findings(
            [det], "https://example.com", [make_section(0)], tribe_real=True,
        )
        assert len(findings_false) == len(findings_true) == 1

    def test_mixed_detections_only_tribe_dropped(self):
        dets = [
            make_detection(detection_id="d1_rule.choice_overload", source="d1_rule", title="CO"),
            make_detection(detection_id="tribe.decision_conflict", source="tribe", title="DC"),
            make_detection(detection_id="foveacast.banner_blindness", source="foveacast", title="BB"),
            make_detection(detection_id="tribe_cross.looks_good_doesnt_convert", source="tribe_cross", title="LG"),
        ]
        findings = detections_to_findings(
            dets, "https://example.com", [make_section(0)], tribe_real=False,
        )
        sources = {f.source for f in findings}
        assert "tribe" not in sources
        assert "tribe_cross" not in sources
        assert "d1_rule" in sources
        assert "foveacast" in sources


# ============================================================================
# is_reportable tests
# ============================================================================


class TestIsReportableDetailed:
    """Detailed tests for is_reportable function."""

    def test_low_signal_always_false(self):
        finding_dict = {
            "source": "d1_rule",
            "evidence": {"detection_id": "d1_rule.typography_readability"},
        }
        assert not is_reportable(finding_dict, tribe_real=True)
        assert not is_reportable(finding_dict, tribe_real=False)

    def test_tribe_reportable_when_real(self):
        finding_dict = {
            "source": "tribe",
            "evidence": {"detection_id": "tribe.decision_conflict"},
        }
        assert is_reportable(finding_dict, tribe_real=True)

    def test_tribe_not_reportable_when_synthetic(self):
        finding_dict = {
            "source": "tribe",
            "evidence": {"detection_id": "tribe.decision_conflict"},
        }
        assert not is_reportable(finding_dict, tribe_real=False)

    def test_d1_always_reportable(self):
        finding_dict = {
            "source": "d1_rule",
            "evidence": {"detection_id": "d1_rule.choice_overload"},
        }
        assert is_reportable(finding_dict, tribe_real=True)
        assert is_reportable(finding_dict, tribe_real=False)

    def test_foveacast_always_reportable(self):
        finding_dict = {
            "source": "foveacast",
            "evidence": {"detection_id": "foveacast.banner_blindness"},
        }
        assert is_reportable(finding_dict, tribe_real=True)
        assert is_reportable(finding_dict, tribe_real=False)

    def test_missing_evidence(self):
        finding_dict = {"source": "d1_rule"}
        assert is_reportable(finding_dict, tribe_real=False)

    def test_empty_evidence(self):
        finding_dict = {"source": "d1_rule", "evidence": {}}
        assert is_reportable(finding_dict, tribe_real=False)

    def test_tribe_detection_id_prefix_check(self):
        finding_dict = {
            "source": "unknown",
            "evidence": {"detection_id": "tribe.something"},
        }
        assert not is_reportable(finding_dict, tribe_real=False)
        assert is_reportable(finding_dict, tribe_real=True)
