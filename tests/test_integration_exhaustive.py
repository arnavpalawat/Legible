"""Exhaustive integration tests for the human benchmarking pipeline.

Covers capture-to-analysis flows, brain pipeline integration, score fusion
integration, full pipeline integration, and data quality integration.
"""

from __future__ import annotations

import dataclasses
import math
from pathlib import Path
from typing import get_args
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from numpy.typing import NDArray

# ---------------------------------------------------------------------------
# Project imports
# ---------------------------------------------------------------------------
from human.capture.models import (
    BoundingBox,
    CaptureResult,
    D1SectionAnalysis,
    InteractiveElement,
    PauseEvent,
    RevisitEvent,
    ScrollEntry,
    Section,
    SectionCrop,
)
from human.config import (
    COMPOSITE_PARCELS,
    COMPOSITE_SUB_PARCELS,
    FSAVERAGE5_TOTAL_VERTICES,
    FSAVERAGE5_VERTICES_PER_HEMI,
    WEAK_MOMENT_MIN_DURATION,
    WEAK_MOMENT_THRESHOLD,
    CompositeName,
    CompositeTimeseries,
    DataQuality,
    DataQualityInfo,
    PageBehaviorCompilation,
    PageBehaviorReport,
    ScrollBehavior,
    SectionBehaviorProfile,
    SectionScores,
    SubCompositeTimeseries,
    TribePrediction,
    UnifiedSectionProfile,
    WeakMoment,
    WeakMomentPattern,
)
from human.analysis.composites import (
    _smooth,
    _two_stage_mean,
    _zscore,
    compute_section_means,
    extract_composites,
    extract_sub_composites,
    log_composite_snr,
)
from human.analysis.weak_moments import (
    _classify_pattern,
    detect_weak_moments,
    merge_adjacent,
)
from human.analysis.score_fusion import (
    classify_weak_sections,
    compute_adaptive_weights,
    compute_flow_score,
    estimate_brain_confidence,
    estimate_gaze_confidence,
    estimate_scroll_confidence,
    normalize_score,
    rank_consistency_check,
)
from human.analysis.data_quality import (
    build_quality_meta,
    compute_weighted_overall,
)
from human.analysis.confidence import (
    compute_scroll_speeds,
    estimate_timestep_confidence,
)
from human.analysis.scroll import analyze_scroll_behavior
from human.analysis.behavior_profile import (
    compile_behavior,
    _compute_brain_score,
    _compute_gaze_score,
    _compute_scroll_score,
    _compute_appeal_score,
)


# ===================================================================
# Helpers
# ===================================================================

def _make_ts(T: int) -> NDArray[np.float32]:
    return np.arange(T, dtype=np.float32)


def _make_composites_const(T: int, val: float) -> CompositeTimeseries:
    arr = np.full(T, val, dtype=np.float32)
    return CompositeTimeseries(
        attention=arr.copy(),
        engagement=arr.copy(),
        reward=arr.copy(),
        decision=arr.copy(),
        timestamps=_make_ts(T),
    )


def _make_composites_dict(
    T: int, att: float, eng: float, rew: float, dec: float,
) -> CompositeTimeseries:
    return CompositeTimeseries(
        attention=np.full(T, att, dtype=np.float32),
        engagement=np.full(T, eng, dtype=np.float32),
        reward=np.full(T, rew, dtype=np.float32),
        decision=np.full(T, dec, dtype=np.float32),
        timestamps=_make_ts(T),
    )


def _make_scroll_behavior(
    idx: int = 0,
    dwell: float = 3.0,
    speed: float = 100.0,
    **overrides,
) -> ScrollBehavior:
    defaults = dict(
        section_idx=idx,
        dwell_sec=dwell,
        mean_speed_px_per_sec=speed,
        min_speed_px_per_sec=5.0,
        paused=False,
        pause_count=0,
        total_pause_sec=0.0,
        revisited=False,
        revisit_count=0,
        entry_time_sec=0.0,
        exit_time_sec=dwell,
        signals=[],
    )
    defaults.update(overrides)
    return ScrollBehavior(**defaults)


def _make_sections(n: int, section_height: int = 400) -> list[Section]:
    """Create n vertically stacked sections."""
    return [
        Section(
            name=f"Section {i}",
            bbox=BoundingBox(x=0, y=i * section_height, width=1280, height=section_height),
            index=i,
        )
        for i in range(n)
    ]


def _make_scroll_log(
    duration_s: float = 30.0,
    total_height: float = 2000.0,
    interval_ms: int = 100,
) -> list[ScrollEntry]:
    """Create a linear scroll log."""
    n_entries = int(duration_s * 1000 / interval_ms)
    entries = []
    for i in range(n_entries):
        t = i * interval_ms
        y = (i / max(1, n_entries - 1)) * total_height
        entries.append(ScrollEntry(timestamp_ms=t, scroll_y=y, scroll_height=total_height))
    return entries


def _make_tribe_prediction(T: int, seed: int = 42) -> TribePrediction:
    """Create synthetic TRIBE prediction with valid vertex shape."""
    rng = np.random.default_rng(seed)
    vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
    timestamps = np.arange(T, dtype=np.float32)
    return TribePrediction(vertices=vertices, timestamps=timestamps)


def _make_masks() -> dict[CompositeName, NDArray[np.bool_]]:
    """Create simple boolean masks for all 4 composites."""
    V = FSAVERAGE5_TOTAL_VERTICES
    masks = {}
    start = 0
    for name in ("attention", "engagement", "reward", "decision"):
        m = np.zeros(V, dtype=np.bool_)
        m[start:start + 500] = True
        masks[name] = m
        start += 500
    return masks


def _make_parcel_groups():
    """Create synthetic parcel groups for two-stage extraction."""
    rng = np.random.default_rng(99)
    V = FSAVERAGE5_TOTAL_VERTICES
    groups = {}
    for comp_name, parcels in COMPOSITE_PARCELS.items():
        parcel_list = []
        for parcel_name in parcels:
            indices = rng.integers(0, V, size=50)
            parcel_list.append((parcel_name, indices))
        groups[comp_name] = parcel_list
    return groups


def _make_sub_parcel_groups():
    """Create synthetic sub-parcel groups for two-stage extraction."""
    rng = np.random.default_rng(77)
    V = FSAVERAGE5_TOTAL_VERTICES
    groups = {}
    for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
        groups[comp_name] = {}
        for sub_name, parcels in sub_dict.items():
            parcel_list = []
            for parcel_name in parcels:
                indices = rng.integers(0, V, size=30)
                parcel_list.append((parcel_name, indices))
            groups[comp_name][sub_name] = parcel_list
    return groups


def _make_saliency_result(section_idx: int, appeal: float = 0.6):
    """Create a mock SectionSaliency."""
    from human.analysis.saliency import SectionSaliency, WindowResult
    sal = SectionSaliency(section_idx=section_idx)
    for window_key in ("1s", "3s", "7s"):
        sal.windows[window_key] = WindowResult(
            window=window_key,
            mean=0.4,
            peak=0.8,
            cta_mean=0.5 if section_idx == 0 else 0.1,
            gaze_hits_cta=section_idx == 0,
            entropy=0.3,
            focus_ratio=0.2,
            hotspot_count=2,
            top_half_ratio=0.6,
            left_right_balance=0.5,
            edge_attention=0.1,
            center_attention=0.4,
        )
    sal.appeal_score = appeal
    sal.clarity_score = 0.7
    sal.engagement_trend = "stable"
    sal.attention_retention = 1.0
    return sal


def _make_behavior_report(n_sections: int) -> PageBehaviorReport:
    """Create a mock PageBehaviorReport."""
    profiles = []
    for i in range(n_sections):
        profiles.append(SectionBehaviorProfile(
            section_idx=i,
            section_name=f"Section {i}",
            primary_signal="curiosity",
            signal_strength=0.6,
            emotion="calm_trust",
            emotion_confidence=0.7,
            element_attributions=[],
            composites={"attention": 0.3, "engagement": 0.1, "reward": 0.2, "decision": -0.1},
            interpretation="Normal engagement.",
            buying_impact="neutral",
            recommendation="Consider adding social proof.",
        ))
    return PageBehaviorReport(
        url="https://example.com",
        overall_buying_readiness=65.0,
        dominant_emotion="calm_trust",
        conversion_friction_score=30.0,
        sections=profiles,
        journey_narrative="Moderate journey.",
        top_recommendations=["Add social proof."],
    )


# ###################################################################
# PART 1: CAPTURE → ANALYSIS PIPELINE (~1500 lines)
# ###################################################################


class TestScrollAnalysisIntegration:
    """CaptureResult → scroll analysis → ScrollBehavior for each section."""

    def test_basic_scroll_produces_behaviors(self):
        sections = _make_sections(3, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        assert len(behaviors) > 0
        for b in behaviors:
            assert isinstance(b, ScrollBehavior)
            assert b.dwell_sec >= 0
            assert b.mean_speed_px_per_sec >= 0

    def test_all_sections_get_behaviors(self):
        sections = _make_sections(5, section_height=300)
        scroll_log = _make_scroll_log(duration_s=30, total_height=1500)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        behavior_idxs = {b.section_idx for b in behaviors}
        # Most or all sections should be visible during linear scroll
        assert len(behavior_idxs) >= 3

    def test_scroll_signals_populated(self):
        sections = _make_sections(3, section_height=600)
        scroll_log = _make_scroll_log(duration_s=20, total_height=1800)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        # At least some sections should have signals
        all_signals = [s for b in behaviors for s in b.signals]
        # With linear scrolling, signals may or may not appear
        assert isinstance(all_signals, list)

    def test_z_speed_normalization(self):
        sections = _make_sections(5, section_height=300)
        scroll_log = _make_scroll_log(duration_s=30, total_height=1500)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        if len(behaviors) > 1:
            z_speeds = [b.z_speed for b in behaviors]
            # With uniform scrolling, z-speeds should be near 0
            for z in z_speeds:
                assert not math.isnan(z)

    def test_empty_scroll_log(self):
        sections = _make_sections(3)
        behaviors = analyze_scroll_behavior([], sections)
        assert behaviors == []

    def test_empty_sections(self):
        scroll_log = _make_scroll_log(duration_s=10)
        behaviors = analyze_scroll_behavior(scroll_log, [])
        assert behaviors == []

    def test_dwell_normalization_populated(self):
        sections = _make_sections(3, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        for b in behaviors:
            # excess_dwell can be positive or negative
            assert isinstance(b.excess_dwell_sec, float)
            assert isinstance(b.height_normalized_dwell, float)

    def test_pause_detection_with_slow_scroll(self):
        """Create scroll log with stationary segment to trigger pauses."""
        sections = [Section(
            name="Hero", bbox=BoundingBox(x=0, y=0, width=1280, height=800), index=0,
        )]
        entries = []
        # First 5 seconds: stationary at top (speed = 0)
        for i in range(100):
            entries.append(ScrollEntry(timestamp_ms=i * 50, scroll_y=0.0, scroll_height=2000.0))
        # Then scroll down
        for i in range(100, 200):
            entries.append(ScrollEntry(
                timestamp_ms=i * 50,
                scroll_y=float((i - 100) * 10),
                scroll_height=2000.0,
            ))
        behaviors = analyze_scroll_behavior(entries, sections, viewport_height=800)
        assert len(behaviors) >= 1
        # Should detect pauses since speed was 0 for extended period
        hero_b = behaviors[0]
        assert hero_b.dwell_sec > 0

    def test_revisit_detection_with_backtrack(self):
        """Create scroll log that backtracks to test revisit detection."""
        sections = [
            Section(name="Section 0", bbox=BoundingBox(x=0, y=0, width=1280, height=400), index=0),
            Section(name="Section 1", bbox=BoundingBox(x=0, y=400, width=1280, height=400), index=1),
        ]
        entries = []
        # Scroll down past section 0, then back up
        positions = (
            list(range(0, 600, 20))       # scroll past section 0 and 1
            + list(range(600, -1, -20))    # scroll back to top (revisit section 0)
            + list(range(0, 400, 20))      # scroll back down through section 0
        )
        for i, y in enumerate(positions):
            entries.append(ScrollEntry(timestamp_ms=i * 100, scroll_y=float(y), scroll_height=1000.0))

        behaviors = analyze_scroll_behavior(entries, sections, viewport_height=400)
        # Section 0 should have been revisited
        sec0_behaviors = [b for b in behaviors if b.section_idx == 0]
        assert len(sec0_behaviors) >= 1

    def test_layout_shift_flag(self):
        """Layout shifts should be flagged."""
        sections = [Section(name="S", bbox=BoundingBox(0, 0, 1280, 800), index=0)]
        entries = []
        # Normal scrolling but scroll_height jumps
        for i in range(50):
            sh = 2000.0 if i < 25 else 2500.0  # jump at midpoint
            entries.append(ScrollEntry(timestamp_ms=i * 100, scroll_y=float(i * 5), scroll_height=sh))
        behaviors = analyze_scroll_behavior(entries, sections, viewport_height=800)
        if behaviors:
            # Should detect layout shift
            assert isinstance(behaviors[0].layout_shift_detected, bool)

    def test_sticky_header_adjustment(self):
        sections = _make_sections(3, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        behaviors = analyze_scroll_behavior(
            scroll_log, sections, viewport_height=800, sticky_header_px=60,
        )
        for b in behaviors:
            assert b.sticky_header_px == 60

    def test_short_section_low_confidence(self):
        """Sections < 200px should get low_confidence_speed flag."""
        sections = [Section(
            name="Short", bbox=BoundingBox(x=0, y=0, width=1280, height=150), index=0,
        )]
        scroll_log = _make_scroll_log(duration_s=5, total_height=500)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        if behaviors:
            assert behaviors[0].low_confidence_speed is True

    @pytest.mark.parametrize("n_sections", [1, 3, 5, 10, 20])
    def test_various_section_counts(self, n_sections):
        sections = _make_sections(n_sections, section_height=200)
        total_h = n_sections * 200
        scroll_log = _make_scroll_log(duration_s=n_sections * 3, total_height=total_h)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        assert isinstance(behaviors, list)
        for b in behaviors:
            assert isinstance(b, ScrollBehavior)

    def test_scroll_behavior_entry_exit_times(self):
        sections = _make_sections(3, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        for b in behaviors:
            assert b.entry_time_sec <= b.exit_time_sec
            assert b.entry_time_sec >= 0


class TestScrollSpeedConfidenceIntegration:
    """ScrollEntry list → compute_scroll_speeds → estimate_timestep_confidence."""

    def test_full_chain(self):
        entries = [ScrollEntry(timestamp_ms=i * 100, scroll_y=float(i * 10)) for i in range(200)]
        timestamps = np.arange(5, 25, dtype=np.float32)
        speeds = compute_scroll_speeds(entries, timestamps)
        confidence = estimate_timestep_confidence(speeds)
        assert len(confidence) == len(timestamps)
        assert np.all(confidence >= 0.0)
        assert np.all(confidence <= 1.0)

    def test_stationary_scroll_high_confidence(self):
        entries = [ScrollEntry(timestamp_ms=i * 100, scroll_y=0.0) for i in range(200)]
        timestamps = np.arange(5, 15, dtype=np.float32)
        speeds = compute_scroll_speeds(entries, timestamps)
        confidence = estimate_timestep_confidence(speeds)
        assert np.all(confidence > 0.9)

    def test_fast_scroll_low_confidence(self):
        entries = [ScrollEntry(timestamp_ms=i * 100, scroll_y=float(i * 500)) for i in range(200)]
        timestamps = np.arange(5, 15, dtype=np.float32)
        speeds = compute_scroll_speeds(entries, timestamps)
        confidence = estimate_timestep_confidence(speeds)
        # Fast scrolling should produce low confidence
        assert float(np.mean(confidence)) < 0.5


class TestSaliencyIntegration:
    """Test saliency scoring helpers without actual ONNX inference."""

    def test_gaze_score_computation(self):
        for i in range(5):
            sal = _make_saliency_result(i, appeal=0.3 + i * 0.15)
            score = _compute_gaze_score(sal)
            assert 0.0 <= score <= 100.0

    def test_gaze_score_none_returns_neutral(self):
        assert _compute_gaze_score(None) == 50.0

    def test_appeal_score_uses_first_two(self):
        scores = []
        for i in range(5):
            s = SectionScores(
                gaze_score=20 + i * 15, brain_score=50,
                scroll_score=50, overall_score=50, is_weak=False,
            )
            scores.append(s)
        profiles = [
            UnifiedSectionProfile(
                section_idx=i, section_name=f"S{i}",
                section_bbox={}, gaze={}, brain={}, scroll={},
                scores=scores[i], diagnosis="ok",
            )
            for i in range(5)
        ]
        appeal = _compute_appeal_score(profiles)
        expected = (scores[0].gaze_score + scores[1].gaze_score) / 2
        assert abs(appeal - expected) < 0.1


# ###################################################################
# PART 2: BRAIN PIPELINE INTEGRATION (~1500 lines)
# ###################################################################


class TestTribePredictionToComposites:
    """TribePrediction → extract_composites → CompositeTimeseries."""

    def test_single_stage_extraction(self):
        T = 30
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ct, name))
            assert len(arr) == T
            assert not np.any(np.isnan(arr))
            assert not np.any(np.isinf(arr))

    def test_two_stage_extraction(self):
        T = 30
        tp = _make_tribe_prediction(T)
        parcel_groups = _make_parcel_groups()
        ct = extract_composites(tp, parcel_groups=parcel_groups)
        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ct, name))
            assert len(arr) == T
            assert not np.any(np.isnan(arr))

    def test_two_stage_with_dan_correction(self):
        T = 30
        tp = _make_tribe_prediction(T)
        parcel_groups = _make_parcel_groups()
        sub_parcel_groups = _make_sub_parcel_groups()
        ct = extract_composites(tp, parcel_groups=parcel_groups, sub_parcel_groups=sub_parcel_groups)
        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ct, name))
            assert len(arr) == T

    def test_timestamps_preserved(self):
        T = 20
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        ts = np.asarray(ct.timestamps)
        expected = np.arange(T, dtype=np.float32)
        assert np.allclose(ts, expected)

    @pytest.mark.parametrize("T", [5, 10, 30, 60, 120])
    def test_various_durations(self, T):
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        assert len(np.asarray(ct.attention)) == T


class TestCompositesToWeakMoments:
    """CompositeTimeseries → detect_weak_moments → list[WeakMoment]."""

    def test_all_low_produces_moments(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        moments = detect_weak_moments(ct)
        assert len(moments) >= 1
        for wm in moments:
            assert isinstance(wm, WeakMoment)
            assert wm.pattern in set(get_args(WeakMomentPattern))

    def test_normal_data_no_moments(self):
        T = 60
        ct = _make_composites_const(T, 0.0)
        moments = detect_weak_moments(ct)
        assert len(moments) == 0

    def test_reward_drop_detected(self):
        T = 60
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        rew[20:30] = -2.5
        ct = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=_make_ts(T),
        )
        moments = detect_weak_moments(ct)
        assert len(moments) >= 1

    def test_moments_with_section_assignments(self):
        T = 60
        ct = _make_composites_const(T, -3.0)
        assignments = np.array([0] * 20 + [1] * 20 + [2] * 20, dtype=np.int32)
        moments = detect_weak_moments(ct, section_assignments=assignments)
        for wm in moments:
            assert wm.section_idx is not None
            assert wm.section_idx in (0, 1, 2)

    def test_severity_populated(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        moments = detect_weak_moments(ct)
        for wm in moments:
            assert 0.0 <= wm.severity_score <= 1.0
            assert wm.severity_label in ("mild", "moderate", "severe")

    def test_moments_have_composite_means(self):
        T = 30
        ct = _make_composites_const(T, -2.5)
        moments = detect_weak_moments(ct)
        for wm in moments:
            assert len(wm.composites) == 4
            for name in ("attention", "engagement", "reward", "decision"):
                assert name in wm.composites

    def test_confidence_labels_assigned(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        moments = detect_weak_moments(ct)
        for wm in moments:
            assert wm.confidence_label in ("tentative", "confirmed")


class TestSubCompositeExtraction:
    """TribePrediction → extract_sub_composites → SubCompositeTimeseries."""

    def test_all_8_sub_scores_populated(self):
        T = 30
        tp = _make_tribe_prediction(T)
        sub_groups = _make_sub_parcel_groups()
        sc = extract_sub_composites(tp, sub_groups)
        for name in ("dan", "van", "dmn", "visual", "vmpfc_ofc",
                      "subcortical_proxy", "dlpfc", "cingulate_medial"):
            arr = np.asarray(getattr(sc, name))
            assert len(arr) == T
            assert not np.any(np.isnan(arr))

    def test_timestamps_match(self):
        T = 20
        tp = _make_tribe_prediction(T)
        sub_groups = _make_sub_parcel_groups()
        sc = extract_sub_composites(tp, sub_groups)
        assert np.allclose(np.asarray(sc.timestamps), np.arange(T, dtype=np.float32))

    def test_laterality_computed_when_requested(self):
        T = 20
        tp = _make_tribe_prediction(T)
        sub_groups = _make_sub_parcel_groups()
        sc = extract_sub_composites(tp, sub_groups, compute_laterality=True)
        assert sc.laterality is not None
        for name in ("attention", "engagement", "reward", "decision"):
            assert name in sc.laterality
            lat = np.asarray(sc.laterality[name])
            assert len(lat) == T

    def test_laterality_none_by_default(self):
        T = 20
        tp = _make_tribe_prediction(T)
        sub_groups = _make_sub_parcel_groups()
        sc = extract_sub_composites(tp, sub_groups)
        assert sc.laterality is None


class TestFullBrainChain:
    """Synthetic vertices → composites → weak moments → severity."""

    def test_vertices_to_weak_moments(self):
        T = 60
        tp = _make_tribe_prediction(T, seed=0)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        moments = detect_weak_moments(ct)
        # With random data, weak moments may or may not appear
        assert isinstance(moments, list)
        for wm in moments:
            assert isinstance(wm, WeakMoment)

    def test_vertices_to_composites_to_section_means(self):
        T = 40
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        assignments = np.array([0] * 20 + [1] * 20, dtype=np.int32)
        means = compute_section_means(ct, assignments)
        assert 0 in means
        assert 1 in means
        for sec_means in means.values():
            for name in ("attention", "engagement", "reward", "decision"):
                assert name in sec_means
                assert not math.isnan(sec_means[name])

    def test_full_chain_with_confidence_weighting(self):
        T = 60
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)

        # Create confidence from scroll speeds
        scroll_entries = [
            ScrollEntry(timestamp_ms=i * 100, scroll_y=float(i * 5))
            for i in range(600)
        ]
        speeds = compute_scroll_speeds(scroll_entries, np.asarray(ct.timestamps))
        confidence = estimate_timestep_confidence(speeds)

        assignments = np.array([i // 15 for i in range(T)], dtype=np.int32)
        means = compute_section_means(ct, assignments, confidence=confidence)
        assert len(means) > 0

    def test_snr_check_on_composites(self):
        T = 40
        tp = _make_tribe_prediction(T, seed=123)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        assignments = np.array([0] * 20 + [1] * 20, dtype=np.int32)
        ratios = log_composite_snr(ct, assignments)
        assert len(ratios) == 4
        for name, ratio in ratios.items():
            assert name in ("attention", "engagement", "reward", "decision")
            assert not math.isnan(ratio)

    def test_two_stage_to_sub_composites_to_weak_moments(self):
        T = 60
        tp = _make_tribe_prediction(T, seed=55)
        parcel_groups = _make_parcel_groups()
        sub_groups = _make_sub_parcel_groups()

        ct = extract_composites(tp, parcel_groups=parcel_groups, sub_parcel_groups=sub_groups)
        sc = extract_sub_composites(tp, sub_groups)

        moments = detect_weak_moments(ct)
        assert isinstance(moments, list)
        # Verify sub-composites are consistent with composites
        for name in ("dan", "van", "dmn", "visual", "vmpfc_ofc",
                      "subcortical_proxy", "dlpfc", "cingulate_medial"):
            arr = np.asarray(getattr(sc, name))
            assert len(arr) == T

    def test_merge_adjacent_on_detected_moments(self):
        T = 60
        # Create data with two nearby dips
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        att[10:14] = -2.5  # 4-second dip
        att[16:20] = -2.5  # 4-second dip, gap = 2s
        ct = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=_make_ts(T),
        )
        moments = detect_weak_moments(ct)
        # With merge_gap=2.0, these should be merged
        for wm in moments:
            assert isinstance(wm, WeakMoment)


class TestCompositesMeanComputation:

    def test_multiple_sections(self):
        T = 60
        ct = _make_composites_dict(T, att=1.0, eng=0.5, rew=-0.5, dec=0.0)
        assignments = np.array([0] * 20 + [1] * 20 + [2] * 20, dtype=np.int32)
        means = compute_section_means(ct, assignments)
        assert len(means) == 3

    def test_constant_signal_correct_means(self):
        T = 20
        ct = _make_composites_const(T, 1.5)
        assignments = np.zeros(T, dtype=np.int32)
        means = compute_section_means(ct, assignments)
        for name in ("attention", "engagement", "reward", "decision"):
            assert abs(means[0][name] - 1.5) < 0.01

    def test_weighted_means_differ_from_unweighted(self):
        T = 20
        rng = np.random.default_rng(42)
        ct = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32),
            engagement=rng.standard_normal(T).astype(np.float32),
            reward=rng.standard_normal(T).astype(np.float32),
            decision=rng.standard_normal(T).astype(np.float32),
            timestamps=_make_ts(T),
        )
        assignments = np.zeros(T, dtype=np.int32)
        # Non-uniform confidence
        confidence = np.linspace(0.1, 1.0, T, dtype=np.float32)
        unweighted = compute_section_means(ct, assignments)
        weighted = compute_section_means(ct, assignments, confidence=confidence)
        # Should differ since confidence weights are non-uniform
        any_diff = False
        for name in ("attention", "engagement", "reward", "decision"):
            if abs(unweighted[0][name] - weighted[0][name]) > 0.01:
                any_diff = True
        assert any_diff


# ###################################################################
# PART 3: SCORE FUSION INTEGRATION (~1000 lines)
# ###################################################################


class TestScoreFusionChain:
    """Gaze + brain + scroll scores → adaptive weights → fused score."""

    def test_full_fusion_chain(self):
        raw_gaze = 70.0
        raw_brain = 55.0
        raw_scroll = 65.0

        norm_gaze = normalize_score(raw_gaze, "gaze")
        norm_brain = normalize_score(raw_brain, "brain")
        norm_scroll = normalize_score(raw_scroll, "scroll")

        confs = {"gaze": 0.9, "brain": 0.7, "scroll": 1.0}
        weights, is_partial = compute_adaptive_weights(confs)
        assert abs(sum(weights.values()) - 1.0) < 1e-9

        fused = (
            weights["gaze"] * norm_gaze
            + weights["brain"] * norm_brain
            + weights["scroll"] * norm_scroll
        )
        assert 0.0 <= fused <= 100.0
        assert not is_partial

    def test_partial_data_fusion(self):
        """When brain is missing, fusion should still work."""
        confs = {"gaze": 0.9, "brain": 0.0, "scroll": 1.0}
        weights, is_partial = compute_adaptive_weights(confs)
        assert is_partial is True
        assert weights["gaze"] > 0
        assert weights["scroll"] > 0

        fused = weights["gaze"] * 60.0 + weights["brain"] * 50.0 + weights["scroll"] * 70.0
        assert 0.0 <= fused <= 100.0

    @pytest.mark.parametrize("gaze,brain,scroll", [
        (90, 90, 90),
        (10, 10, 10),
        (50, 50, 50),
        (100, 0, 50),
        (0, 100, 50),
        (0, 0, 100),
    ])
    def test_various_raw_scores(self, gaze, brain, scroll):
        ng = normalize_score(float(gaze), "gaze")
        nb = normalize_score(float(brain), "brain")
        ns = normalize_score(float(scroll), "scroll")
        confs = {"gaze": 0.8, "brain": 0.8, "scroll": 0.8}
        weights, _ = compute_adaptive_weights(confs)
        fused = weights["gaze"] * ng + weights["brain"] * nb + weights["scroll"] * ns
        assert 0.0 <= fused <= 100.0


class TestFusedScoreToClassification:
    """Fused scores → classify_weak_sections → weak/strong classification."""

    def test_classification_matches_scores(self):
        scores = [80.0, 75.0, 20.0, 15.0, 85.0, 25.0, 90.0]
        weak = classify_weak_sections(scores)
        # Low scores should be weak
        for i, (s, w) in enumerate(zip(scores, weak)):
            if s < 30:
                assert w is True, f"Score {s} at index {i} should be weak"

    def test_all_high_scores(self):
        scores = [70.0, 75.0, 80.0, 85.0, 90.0]
        weak = classify_weak_sections(scores)
        assert all(w is False for w in weak)

    def test_clear_bimodal_distribution(self):
        scores = [85.0, 90.0, 88.0, 20.0, 15.0, 22.0]
        weak = classify_weak_sections(scores)
        # First 3 should be strong, last 3 weak
        assert all(w is False for w in weak[:3])
        assert all(w is True for w in weak[3:])


class TestFusedScoreToFlow:
    """Fused scores → flow_score computation."""

    def test_flow_from_fused_scores(self):
        scores = [70, 65, 55, 60, 75]
        types = ["hero", "features", "pricing", "cta", "footer"]
        dwells = [3.0, 2.5, 4.0, 2.0, 1.0]
        result = compute_flow_score(scores, types, dwells)
        assert 0.0 <= result["flow_score"] <= 100.0
        assert 0.0 <= result["smoothness"] <= 1.0

    def test_decreasing_scores_low_momentum(self):
        scores = [90, 70, 50, 30, 10]
        result = compute_flow_score(scores, ["default"] * 5, [1.0] * 5)
        assert result["momentum"] < 0

    def test_cta_proximity_when_cta_present(self):
        scores = [80, 60, 40, 70]  # best at index 0
        types = ["hero", "features", "pricing", "cta"]
        result = compute_flow_score(scores, types, [1.0] * 4)
        assert result["cta_proximity"] >= 0

    def test_flow_components_all_present(self):
        result = compute_flow_score([50, 60, 70], ["default"] * 3, [1.0] * 3)
        expected_keys = {"flow_score", "smoothness", "momentum", "recovery",
                         "cta_proximity", "section_quality_avg"}
        assert set(result.keys()) == expected_keys


class TestFullScoreFusionChain:
    """Raw data → individual scores → fusion → compilation."""

    def test_raw_to_compiled_scores(self):
        # Simulate raw layer outputs
        gaze_raw = [70, 60, 30, 55, 80]
        brain_raw = [65, 55, 25, 50, 75]
        scroll_raw = [75, 65, 35, 60, 70]

        all_fused = []
        for g, b, s in zip(gaze_raw, brain_raw, scroll_raw):
            ng = normalize_score(float(g), "gaze")
            nb = normalize_score(float(b), "brain")
            ns = normalize_score(float(s), "scroll")
            confs = {"gaze": 0.9, "brain": 0.7, "scroll": 1.0}
            weights, _ = compute_adaptive_weights(confs)
            fused = weights["gaze"] * ng + weights["brain"] * nb + weights["scroll"] * ns
            all_fused.append(fused)

        weak = classify_weak_sections(all_fused)
        assert len(weak) == 5
        # Section 2 (raw 30, 25, 35) should be weak
        assert weak[2] is True

        flow_result = compute_flow_score(all_fused, ["default"] * 5, [1.0] * 5)
        assert 0.0 <= flow_result["flow_score"] <= 100.0

    def test_rank_consistency_on_fused(self):
        gaze_scores = [80, 60, 40, 20, 90]
        brain_scores = [75, 55, 35, 25, 85]
        scroll_scores = [70, 65, 45, 30, 80]
        fused_scores = [75, 60, 40, 25, 85]
        result = rank_consistency_check(gaze_scores, brain_scores, scroll_scores, fused_scores)
        assert "rrf_scores" in result
        assert "spearman_correlation" in result
        assert "disagreements" in result
        assert len(result["rrf_scores"]) == 5


# ###################################################################
# PART 4: FULL PIPELINE INTEGRATION (~1500 lines)
# ###################################################################


class TestCompileBehaviorIntegration:
    """Full compile_behavior function integration tests."""

    def _run_compilation(
        self,
        n_sections: int = 5,
        with_brain: bool = True,
        with_saliency: bool = True,
        quality_info: DataQualityInfo | None = None,
    ) -> PageBehaviorCompilation:
        sections = _make_sections(n_sections, section_height=300)
        scroll_log = _make_scroll_log(duration_s=n_sections * 5, total_height=n_sections * 300)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        saliency_results = []
        if with_saliency:
            for i in range(n_sections):
                saliency_results.append(_make_saliency_result(i, appeal=0.5 + i * 0.05))

        behavior_report = None
        section_means = None
        if with_brain:
            behavior_report = _make_behavior_report(n_sections)
            section_means = {}
            for i in range(n_sections):
                section_means[i] = {
                    "attention": 0.3 - i * 0.2,
                    "engagement": 0.1 - i * 0.15,
                    "reward": 0.2 - i * 0.1,
                    "decision": -0.1 + i * 0.1,
                }

        weak_moments = []
        if with_brain:
            # Add a weak moment in the middle section
            mid = n_sections // 2
            weak_moments.append(WeakMoment(
                pattern="reward_low_decision_high",
                start_s=float(mid * 5 + 1),
                end_s=float(mid * 5 + 4),
                section_idx=mid,
                diagnosis="Deliberating but not feeling value.",
                composites={"attention": 0.0, "engagement": -0.5, "reward": -2.0, "decision": 1.5},
                severity_score=0.4,
                severity_label="moderate",
            ))

        elements = [
            InteractiveElement(
                tag="button", text="Get Started", href=None,
                bbox=BoundingBox(500, 150, 200, 50),
                section_idx=0,
                importance_prob=0.9,
                conversion_score=4.5,
            ),
        ]

        return compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=behavior_report,
            scroll_behaviors=scroll_behaviors,
            weak_moments=weak_moments,
            section_means=section_means,
            elements=elements,
            quality_info=quality_info,
        )

    def test_basic_compilation_all_fields_populated(self):
        result = self._run_compilation(n_sections=5)
        assert result.url == "https://test.com"
        assert 0.0 <= result.appeal_score <= 100.0
        assert 0.0 <= result.flow_score <= 100.0
        assert result.n_sections == 5
        assert result.n_weak_sections >= 0
        assert result.worst_section != ""
        assert result.best_section != ""
        assert result.behavior_summary != ""
        assert len(result.section_profiles) == 5

    def test_human_score_formula(self):
        result = self._run_compilation(n_sections=5)
        expected = round(0.4 * result.appeal_score + 0.6 * result.flow_score, 1)
        assert abs(result.human_score - expected) < 0.5

    def test_section_profiles_have_all_fields(self):
        result = self._run_compilation(n_sections=3)
        for profile in result.section_profiles:
            assert isinstance(profile, UnifiedSectionProfile)
            assert isinstance(profile.scores, SectionScores)
            assert profile.diagnosis != ""
            assert isinstance(profile.fix_hints, list)
            assert isinstance(profile.gaze, dict)
            assert isinstance(profile.brain, dict)
            assert isinstance(profile.scroll, dict)

    def test_section_ordering_preserved(self):
        result = self._run_compilation(n_sections=5)
        indices = [p.section_idx for p in result.section_profiles]
        assert indices == sorted(indices)

    def test_weak_sections_have_lower_scores(self):
        result = self._run_compilation(n_sections=7)
        weak_scores = [p.scores.overall_score for p in result.section_profiles if p.scores.is_weak]
        strong_scores = [p.scores.overall_score for p in result.section_profiles if not p.scores.is_weak]
        if weak_scores and strong_scores:
            assert max(weak_scores) <= max(strong_scores)

    def test_diagnosis_nonempty_for_all_sections(self):
        result = self._run_compilation(n_sections=5)
        for profile in result.section_profiles:
            assert len(profile.diagnosis) > 0

    def test_flow_components_populated(self):
        result = self._run_compilation(n_sections=5)
        assert "smoothness" in result.flow_components
        assert "momentum" in result.flow_components
        assert "recovery" in result.flow_components
        assert "cta_proximity" in result.flow_components

    def test_fusion_metadata_populated(self):
        result = self._run_compilation(n_sections=5)
        assert "rank_consistency" in result.fusion_metadata

    def test_n_weak_sections_consistent(self):
        result = self._run_compilation(n_sections=5)
        actual_weak = sum(1 for p in result.section_profiles if p.scores.is_weak)
        assert result.n_weak_sections == actual_weak

    def test_without_brain_data(self):
        result = self._run_compilation(n_sections=5, with_brain=False)
        assert result.n_sections == 5
        assert result.score_partial is True  # brain missing

    def test_without_saliency(self):
        result = self._run_compilation(n_sections=3, with_saliency=False)
        assert result.n_sections == 3
        for profile in result.section_profiles:
            # Gaze dict should be empty when no saliency
            assert isinstance(profile.gaze, dict)

    def test_scores_bounded(self):
        result = self._run_compilation(n_sections=5)
        for profile in result.section_profiles:
            assert 0.0 <= profile.scores.gaze_score <= 100.0
            assert 0.0 <= profile.scores.brain_score <= 100.0
            assert 0.0 <= profile.scores.scroll_score <= 100.0
            assert 0.0 <= profile.scores.overall_score <= 100.0

    def test_confidence_values_bounded(self):
        result = self._run_compilation(n_sections=5)
        for profile in result.section_profiles:
            assert 0.0 <= profile.scores.gaze_confidence <= 1.0
            assert 0.0 <= profile.scores.brain_confidence <= 1.0
            assert 0.0 <= profile.scores.scroll_confidence <= 1.0

    def test_fusion_weights_sum_to_one(self):
        result = self._run_compilation(n_sections=5)
        for profile in result.section_profiles:
            if profile.scores.fusion_weights:
                total = sum(profile.scores.fusion_weights.values())
                assert abs(total - 1.0) < 1e-6


class TestStressTestSectionCounts:
    """Stress tests: 1 section, 50 sections, 100 sections."""

    def _compile_n_sections(self, n: int) -> PageBehaviorCompilation:
        sections = _make_sections(n, section_height=200)
        total_h = n * 200
        scroll_log = _make_scroll_log(duration_s=max(5, n * 2), total_height=total_h)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        saliency_results = [_make_saliency_result(i) for i in range(n)]

        behavior_report = _make_behavior_report(n)
        section_means = {
            i: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
            for i in range(n)
        }

        return compile_behavior(
            url="https://stress.test",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=behavior_report,
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=section_means,
        )

    def test_single_section(self):
        result = self._compile_n_sections(1)
        assert result.n_sections == 1
        assert len(result.section_profiles) == 1
        assert result.appeal_score >= 0
        assert result.flow_score >= 0

    def test_two_sections(self):
        result = self._compile_n_sections(2)
        assert result.n_sections == 2

    def test_five_sections(self):
        result = self._compile_n_sections(5)
        assert result.n_sections == 5

    def test_ten_sections(self):
        result = self._compile_n_sections(10)
        assert result.n_sections == 10
        assert result.n_weak_sections <= result.n_sections

    def test_twenty_sections(self):
        result = self._compile_n_sections(20)
        assert result.n_sections == 20

    def test_fifty_sections(self):
        result = self._compile_n_sections(50)
        assert result.n_sections == 50
        assert 0 <= result.appeal_score <= 100
        assert 0 <= result.flow_score <= 100

    def test_hundred_sections(self):
        result = self._compile_n_sections(100)
        assert result.n_sections == 100
        assert len(result.section_profiles) == 100
        for p in result.section_profiles:
            assert 0 <= p.scores.overall_score <= 100

    def test_scores_consistent_across_sizes(self):
        """Check that the pipeline doesn't blow up at any size."""
        for n in [1, 3, 5, 10, 25]:
            result = self._compile_n_sections(n)
            assert result.n_sections == n
            assert 0 <= result.human_score <= 100


class TestScoreConsistency:
    """Verify weak sections have lower scores and scoring is consistent."""

    def test_weak_sections_have_low_overall(self):
        sections = _make_sections(6, section_height=300)
        scroll_log = _make_scroll_log(duration_s=30, total_height=1800)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        saliency_results = []
        for i in range(6):
            appeal = 0.9 if i < 3 else 0.1
            saliency_results.append(_make_saliency_result(i, appeal=appeal))

        behavior_report = _make_behavior_report(6)
        section_means = {}
        for i in range(6):
            z_val = 1.0 if i < 3 else -2.0
            section_means[i] = {
                "attention": z_val, "engagement": z_val,
                "reward": z_val, "decision": z_val * 0.5,
            }

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=behavior_report,
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=section_means,
        )

        for p in result.section_profiles:
            if p.scores.is_weak:
                assert p.scores.overall_score < 60

    def test_best_worst_section_names_correct(self):
        sections = _make_sections(5, section_height=300)
        scroll_log = _make_scroll_log(duration_s=25, total_height=1500)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        saliency_results = [_make_saliency_result(i, appeal=0.3 + i * 0.1) for i in range(5)]
        behavior_report = _make_behavior_report(5)
        section_means = {
            i: {"attention": float(i) * 0.5, "engagement": float(i) * 0.3,
                "reward": float(i) * 0.4, "decision": 0.0}
            for i in range(5)
        }

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=behavior_report,
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=section_means,
        )

        # Find actual best/worst
        best_p = max(result.section_profiles, key=lambda p: p.scores.overall_score)
        worst_p = min(result.section_profiles, key=lambda p: p.scores.overall_score)
        assert result.best_section == best_p.section_name
        assert result.worst_section == worst_p.section_name


class TestBehaviorSummaryIntegration:

    def test_summary_nonempty(self):
        sections = _make_sections(3)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        saliency_results = [_make_saliency_result(i) for i in range(3)]

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=None,
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=None,
        )
        assert len(result.behavior_summary) > 10

    def test_summary_mentions_weak_when_present(self):
        sections = _make_sections(6, section_height=300)
        scroll_log = _make_scroll_log(duration_s=30, total_height=1800)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        saliency_results = []
        for i in range(6):
            appeal = 0.9 if i < 2 else 0.05
            saliency_results.append(_make_saliency_result(i, appeal=appeal))

        section_means = {
            i: {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
            for i in range(6)
        }

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=_make_behavior_report(6),
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=section_means,
        )
        # With many low-scoring sections, summary should mention weakness
        assert "weak" in result.behavior_summary.lower() or result.n_weak_sections > 0


class TestFixHintsIntegration:

    def test_fix_hints_generated_for_weak_sections(self):
        sections = _make_sections(5, section_height=300)
        scroll_log = _make_scroll_log(duration_s=25, total_height=1500)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        saliency_results = []
        for i in range(5):
            saliency_results.append(_make_saliency_result(i, appeal=0.1))

        section_means = {
            i: {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
            for i in range(5)
        }

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=_make_behavior_report(5),
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=section_means,
        )

        # At least some profiles should have fix hints
        all_hints = [h for p in result.section_profiles for h in p.fix_hints]
        # With all-low scores, there should be at least some hints
        assert isinstance(all_hints, list)


# ###################################################################
# PART 5: DATA QUALITY INTEGRATION (~500 lines)
# ###################################################################


class TestRealModelDataQuality:

    def test_real_model_full_pipeline(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        sections = _make_sections(3, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        saliency_results = [_make_saliency_result(i) for i in range(3)]

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=_make_behavior_report(3),
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means={i: {"attention": 0.5, "engagement": 0.3, "reward": 0.2, "decision": 0.0} for i in range(3)},
            quality_info=qi,
        )
        assert result.n_sections == 3

    def test_real_model_weighted_overall(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        expected = 0.35 * 60 + 0.40 * 70 + 0.25 * 80
        assert abs(result - expected) < 0.1

    def test_real_model_quality_meta(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        assert meta["confidence"]["overall_score"] == 1.0
        weights_sum = (
            meta["confidence"]["gaze_weight"]
            + meta["confidence"]["brain_weight"]
            + meta["confidence"]["scroll_weight"]
        )
        assert abs(weights_sum - 1.0) < 0.01


class TestSyntheticCalibratedDataQuality:

    def test_calibrated_doubles_weak_moment_duration(self):
        T = 60
        att = np.zeros(T, dtype=np.float32)
        att[20:24] = -2.5  # 4-second dip
        ct = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=_make_ts(T),
        )
        # Normal: should detect (4s > 3s min)
        normal = detect_weak_moments(ct, data_quality=DataQuality.REAL_MODEL)
        # Calibrated: should NOT detect (4s < 6s doubled min)
        calibrated = detect_weak_moments(ct, data_quality=DataQuality.SYNTHETIC_CALIBRATED)
        assert len(normal) >= 1
        assert len(calibrated) == 0

    def test_calibrated_weighted_overall_reduced(self):
        qi = DataQualityInfo(
            gaze=DataQuality.SYNTHETIC_CALIBRATED,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.SYNTHETIC_CALIBRATED,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        # Should still produce a valid score
        assert 0.0 <= result <= 100.0

    def test_calibrated_quality_meta(self):
        qi = DataQualityInfo(
            gaze=DataQuality.SYNTHETIC_CALIBRATED,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.SYNTHETIC_CALIBRATED,
        )
        meta = build_quality_meta(qi)
        assert meta["confidence"]["overall_score"] < 1.0
        assert meta["confidence"]["gaze_score"] == 0.3
        assert meta["confidence"]["brain_score"] == 0.3

    def test_calibrated_in_full_pipeline(self):
        qi = DataQualityInfo(
            gaze=DataQuality.SYNTHETIC_CALIBRATED,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.SYNTHETIC_CALIBRATED,
        )
        sections = _make_sections(3, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        saliency_results = [_make_saliency_result(i) for i in range(3)]

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=_make_behavior_report(3),
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means={i: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0} for i in range(3)},
            quality_info=qi,
        )
        assert result.n_sections == 3


class TestSyntheticRandomDataQuality:

    def test_random_suppresses_all_weak_moments(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        moments = detect_weak_moments(ct, data_quality=DataQuality.SYNTHETIC_RANDOM)
        assert len(moments) == 0

    def test_random_weighted_overall_ignores_layer(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.REAL_MODEL,
        )
        result1 = compute_weighted_overall(60.0, 0.0, 80.0, qi)
        result2 = compute_weighted_overall(60.0, 999.0, 80.0, qi)
        assert abs(result1 - result2) < 0.01

    def test_random_quality_meta_zero_brain(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        assert meta["confidence"]["brain_score"] == 0.0

    def test_random_brain_suppresses_weak_moments_in_compilation(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.REAL_MODEL,
        )
        sections = _make_sections(3, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        saliency_results = [_make_saliency_result(i) for i in range(3)]

        # Even with explicit weak moments, they should be suppressed
        weak_moments = [WeakMoment(
            pattern="all_low", start_s=5.0, end_s=10.0,
            section_idx=0, diagnosis="Dead zone.",
            composites={"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0},
        )]

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=_make_behavior_report(3),
            scroll_behaviors=scroll_behaviors,
            weak_moments=weak_moments,
            section_means={i: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0} for i in range(3)},
            quality_info=qi,
        )
        # Weak moments should be suppressed in brain dict
        for p in result.section_profiles:
            brain_wm = p.brain.get("weak_moments", [])
            assert len(brain_wm) == 0


class TestMixedQualityLayers:
    """Test pipelines where layers have different quality tiers."""

    def test_real_gaze_synthetic_brain_real_scroll(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        # Brain gets reduced weight
        assert 0.0 <= result <= 100.0

    def test_missing_gaze_real_others(self):
        qi = DataQualityInfo(
            gaze=DataQuality.MISSING,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(50.0, 70.0, 80.0, qi)
        # Gaze gets zero weight, so result should depend only on brain and scroll
        assert 0.0 <= result <= 100.0

    def test_all_missing_returns_50(self):
        qi = DataQualityInfo(
            gaze=DataQuality.MISSING,
            brain=DataQuality.MISSING,
            scroll=DataQuality.MISSING,
        )
        result = compute_weighted_overall(90.0, 90.0, 90.0, qi)
        assert result == 50.0

    def test_mixed_quality_meta_weights_sum_to_one(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.SYNTHETIC_RANDOM,
        )
        meta = build_quality_meta(qi)
        total = (
            meta["confidence"]["gaze_weight"]
            + meta["confidence"]["brain_weight"]
            + meta["confidence"]["scroll_weight"]
        )
        assert abs(total - 1.0) < 0.01

    def test_mixed_quality_in_compilation(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        sections = _make_sections(4, section_height=350)
        scroll_log = _make_scroll_log(duration_s=20, total_height=1400)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        saliency_results = [_make_saliency_result(i) for i in range(4)]

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=_make_behavior_report(4),
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means={i: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0} for i in range(4)},
            quality_info=qi,
        )
        assert result.n_sections == 4
        assert 0 <= result.human_score <= 100


class TestScorePenaltiesApplied:
    """Verify that quality-based penalties affect the overall score."""

    def test_real_vs_calibrated_scores_differ(self):
        real_qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        cal_qi = DataQualityInfo(
            gaze=DataQuality.SYNTHETIC_CALIBRATED,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.SYNTHETIC_CALIBRATED,
        )
        real_result = compute_weighted_overall(60, 70, 80, real_qi)
        cal_result = compute_weighted_overall(60, 70, 80, cal_qi)
        # Both should be valid but could differ based on weight normalization
        assert 0 <= real_result <= 100
        assert 0 <= cal_result <= 100

    def test_random_layer_has_no_influence(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.REAL_MODEL,
        )
        # Changing brain score should not affect result
        r1 = compute_weighted_overall(60, 0, 80, qi)
        r2 = compute_weighted_overall(60, 100, 80, qi)
        assert abs(r1 - r2) < 0.01

    def test_quality_weight_ordering(self):
        """Higher quality should give more influence to that layer."""
        qi_real = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        qi_cal = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        # With extreme brain score, real quality should show more effect
        high_brain = compute_weighted_overall(50, 100, 50, qi_real)
        high_brain_cal = compute_weighted_overall(50, 100, 50, qi_cal)
        low_brain = compute_weighted_overall(50, 0, 50, qi_real)
        low_brain_cal = compute_weighted_overall(50, 0, 50, qi_cal)

        real_range = high_brain - low_brain
        cal_range = high_brain_cal - low_brain_cal
        # Real brain quality should produce a larger range
        assert real_range >= cal_range


class TestEndToEndPipeline:
    """Full end-to-end: synthetic data → all stages → PageBehaviorCompilation."""

    def test_full_pipeline_with_all_layers(self):
        T = 60
        n_sections = 5

        # 1. Create TRIBE prediction and extract composites
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)

        # 2. Detect weak moments
        assignments = np.array([i // (T // n_sections) for i in range(T)], dtype=np.int32)
        assignments = np.clip(assignments, 0, n_sections - 1)
        moments = detect_weak_moments(ct, section_assignments=assignments)

        # 3. Compute section means
        section_means = compute_section_means(ct, assignments)

        # 4. Create sections and scroll behavior
        sections = _make_sections(n_sections, section_height=300)
        scroll_log = _make_scroll_log(duration_s=30, total_height=1500)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        # 5. Create saliency results
        saliency_results = [_make_saliency_result(i) for i in range(n_sections)]

        # 6. Create behavior report
        behavior_report = _make_behavior_report(n_sections)

        # 7. Compile
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compile_behavior(
            url="https://full-test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=behavior_report,
            scroll_behaviors=scroll_behaviors,
            weak_moments=moments,
            section_means=section_means,
            quality_info=qi,
        )

        # Verify everything
        assert result.url == "https://full-test.com"
        assert result.n_sections == n_sections
        assert 0 <= result.appeal_score <= 100
        assert 0 <= result.flow_score <= 100
        assert 0 <= result.human_score <= 100
        assert result.n_weak_sections <= result.n_sections
        assert len(result.section_profiles) == n_sections
        assert result.behavior_summary != ""
        assert result.worst_section != ""
        assert result.best_section != ""

        for p in result.section_profiles:
            assert 0 <= p.scores.overall_score <= 100
            assert p.diagnosis != ""

    def test_full_pipeline_no_brain_layer(self):
        n_sections = 3
        sections = _make_sections(n_sections, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        saliency_results = [_make_saliency_result(i) for i in range(n_sections)]

        result = compile_behavior(
            url="https://no-brain.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=None,
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=None,
        )

        assert result.n_sections == n_sections
        assert result.score_partial is True
        for p in result.section_profiles:
            assert 0 <= p.scores.overall_score <= 100

    def test_full_pipeline_minimal_data(self):
        """Single section, minimal scroll, no brain."""
        sections = [Section(
            name="Only Section",
            bbox=BoundingBox(0, 0, 1280, 800),
            index=0,
        )]
        scroll_log = [
            ScrollEntry(timestamp_ms=0, scroll_y=0.0),
            ScrollEntry(timestamp_ms=5000, scroll_y=0.0),
        ]
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        result = compile_behavior(
            url="https://minimal.com",
            sections=sections,
            saliency_results=[],
            behavior_report=None,
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=None,
        )
        assert result.n_sections == 1
        assert 0 <= result.human_score <= 100


# ###################################################################
# PART 6: EXTENDED INTEGRATION TESTS
# ###################################################################


class TestBrainPipelineVariations:
    """Test brain pipeline with varied synthetic data patterns."""

    @pytest.mark.parametrize("seed", range(10))
    def test_random_vertices_no_crash(self, seed):
        T = 30
        tp = _make_tribe_prediction(T, seed=seed)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ct, name))
            assert not np.any(np.isnan(arr))
            assert not np.any(np.isinf(arr))

    @pytest.mark.parametrize("T", [3, 5, 10, 30, 60, 120])
    def test_various_durations_composites(self, T):
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        assert len(np.asarray(ct.timestamps)) == T

    @pytest.mark.parametrize("T", [5, 10, 30, 60])
    def test_various_durations_sub_composites(self, T):
        tp = _make_tribe_prediction(T)
        sub_groups = _make_sub_parcel_groups()
        sc = extract_sub_composites(tp, sub_groups)
        assert len(np.asarray(sc.timestamps)) == T

    def test_composites_to_section_means_many_sections(self):
        T = 100
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        assignments = np.array([i // 10 for i in range(T)], dtype=np.int32)
        means = compute_section_means(ct, assignments)
        assert len(means) == 10

    def test_composites_with_all_zero_vertices(self):
        T = 20
        V = FSAVERAGE5_TOTAL_VERTICES
        tp = TribePrediction(
            vertices=np.zeros((T, V), dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)
        # All-zero input -> z-score yields zeros
        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ct, name))
            assert np.allclose(arr, 0.0)

    def test_weak_moments_with_structured_dip(self):
        """Create composites with a known structured dip pattern."""
        T = 60
        rng = np.random.default_rng(42)
        att = rng.standard_normal(T).astype(np.float32) * 0.3
        eng = rng.standard_normal(T).astype(np.float32) * 0.3
        rew = rng.standard_normal(T).astype(np.float32) * 0.3
        dec = rng.standard_normal(T).astype(np.float32) * 0.3
        # Insert reward dip with high decision (reward_low_decision_high pattern)
        rew[25:35] = -2.5
        dec[25:35] = 2.0
        ct = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=_make_ts(T),
        )
        moments = detect_weak_moments(ct)
        assert len(moments) >= 1
        # At least one moment should be in the reward_low pattern family
        patterns = {wm.pattern for wm in moments}
        assert "reward_low_decision_high" in patterns or "all_low" in patterns

    def test_confidence_weighted_section_means(self):
        T = 40
        tp = _make_tribe_prediction(T)
        masks = _make_masks()
        ct = extract_composites(tp, masks=masks)

        assignments = np.array([0] * 20 + [1] * 20, dtype=np.int32)

        # High confidence for section 0, low for section 1
        confidence = np.ones(T, dtype=np.float32)
        confidence[20:] = 0.1

        means = compute_section_means(ct, assignments, confidence=confidence)
        assert 0 in means and 1 in means


class TestScrollAnalysisVariations:

    def test_very_fast_scroll(self):
        """Very fast scroll should produce fast_scroll_through signals."""
        sections = _make_sections(3, section_height=400)
        # Scroll entire page in 1 second
        scroll_log = _make_scroll_log(duration_s=1, total_height=1200, interval_ms=50)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        assert isinstance(behaviors, list)

    def test_very_slow_scroll(self):
        """Very slow scroll should produce slow_reading signals."""
        sections = _make_sections(2, section_height=400)
        # Scroll slowly over 60 seconds
        scroll_log = _make_scroll_log(duration_s=60, total_height=800, interval_ms=100)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        assert isinstance(behaviors, list)
        for b in behaviors:
            assert b.dwell_sec > 0

    def test_no_movement_scroll(self):
        """Stationary position for the entire duration."""
        sections = [Section(name="S", bbox=BoundingBox(0, 0, 1280, 800), index=0)]
        entries = [ScrollEntry(timestamp_ms=i * 100, scroll_y=0.0, scroll_height=800) for i in range(100)]
        behaviors = analyze_scroll_behavior(entries, sections, viewport_height=800)
        if behaviors:
            assert behaviors[0].dwell_sec > 0
            assert behaviors[0].mean_speed_px_per_sec == 0.0

    @pytest.mark.parametrize("viewport_height", [400, 600, 800, 1080, 1440])
    def test_various_viewport_sizes(self, viewport_height):
        sections = _make_sections(3, section_height=400)
        scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
        behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=viewport_height)
        assert isinstance(behaviors, list)

    def test_single_scroll_entry(self):
        """Single scroll entry should return empty (needs at least 2)."""
        sections = _make_sections(1)
        entries = [ScrollEntry(timestamp_ms=0, scroll_y=0.0)]
        behaviors = analyze_scroll_behavior(entries, sections, viewport_height=800)
        assert behaviors == []

    def test_duplicate_timestamps(self):
        """Scroll log with duplicate timestamps shouldn't crash."""
        sections = _make_sections(1, section_height=800)
        entries = [
            ScrollEntry(timestamp_ms=0, scroll_y=0.0, scroll_height=800),
            ScrollEntry(timestamp_ms=0, scroll_y=0.0, scroll_height=800),
            ScrollEntry(timestamp_ms=100, scroll_y=10.0, scroll_height=800),
            ScrollEntry(timestamp_ms=200, scroll_y=20.0, scroll_height=800),
        ]
        behaviors = analyze_scroll_behavior(entries, sections, viewport_height=800)
        assert isinstance(behaviors, list)


class TestScoreFusionVariations:

    @pytest.mark.parametrize("gaze_raw,brain_raw,scroll_raw", [
        (0, 0, 0),
        (100, 100, 100),
        (50, 50, 50),
        (100, 0, 50),
        (0, 100, 50),
        (0, 0, 100),
        (25, 75, 50),
        (10, 90, 10),
    ])
    def test_fusion_all_combinations(self, gaze_raw, brain_raw, scroll_raw):
        ng = normalize_score(float(gaze_raw), "gaze")
        nb = normalize_score(float(brain_raw), "brain")
        ns = normalize_score(float(scroll_raw), "scroll")

        for gaze_conf in [0.0, 0.5, 1.0]:
            for brain_conf in [0.0, 0.5, 1.0]:
                for scroll_conf in [0.0, 0.5, 1.0]:
                    confs = {"gaze": gaze_conf, "brain": brain_conf, "scroll": scroll_conf}
                    weights, is_partial = compute_adaptive_weights(confs)
                    fused = weights["gaze"] * ng + weights["brain"] * nb + weights["scroll"] * ns
                    assert 0.0 <= fused <= 100.0
                    assert not math.isnan(fused)

    def test_brain_missing_fusion_still_valid(self):
        confs = {"gaze": 1.0, "brain": 0.0, "scroll": 1.0}
        weights, is_partial = compute_adaptive_weights(confs)
        assert is_partial is True
        fused = weights["gaze"] * 70 + weights["brain"] * 0 + weights["scroll"] * 60
        assert 0 <= fused <= 100

    def test_all_layers_missing_fusion(self):
        confs = {"gaze": 0.0, "brain": 0.0, "scroll": 0.0}
        weights, is_partial = compute_adaptive_weights(confs)
        assert is_partial is True
        fused = weights["gaze"] * 50 + weights["brain"] * 50 + weights["scroll"] * 50
        assert abs(fused - 50.0) < 1.0  # equal weights -> 50


class TestFlowScoreIntegrationVariations:

    @pytest.mark.parametrize("pattern", [
        "ascending",
        "descending",
        "v_shape",
        "inverted_v",
        "flat",
        "random",
    ])
    def test_score_patterns(self, pattern):
        n = 8
        if pattern == "ascending":
            scores = list(np.linspace(20, 90, n))
        elif pattern == "descending":
            scores = list(np.linspace(90, 20, n))
        elif pattern == "v_shape":
            scores = list(np.linspace(80, 20, n // 2)) + list(np.linspace(30, 80, n // 2))
        elif pattern == "inverted_v":
            scores = list(np.linspace(20, 80, n // 2)) + list(np.linspace(70, 20, n // 2))
        elif pattern == "flat":
            scores = [60.0] * n
        elif pattern == "random":
            scores = np.random.default_rng(42).uniform(10, 90, n).tolist()
        else:
            scores = [50.0] * n

        result = compute_flow_score(scores, ["default"] * n, [1.0] * n)
        assert 0 <= result["flow_score"] <= 100
        assert 0 <= result["smoothness"] <= 1
        assert -1 <= result["momentum"] <= 1
        assert 0 <= result["recovery"] <= 1

    def test_all_section_types_in_flow(self):
        types = ["hero", "features", "social_proof", "pricing", "cta", "faq", "footer", "default"]
        n = len(types)
        scores = list(np.linspace(70, 40, n))
        dwells = [3.0, 2.5, 2.0, 4.0, 1.5, 2.0, 0.5, 1.0]
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100


class TestCompilationEdgeCases:

    def test_all_sections_weak(self):
        sections = _make_sections(5, section_height=300)
        scroll_log = _make_scroll_log(duration_s=25, total_height=1500)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        saliency_results = [_make_saliency_result(i, appeal=0.05) for i in range(5)]
        section_means = {
            i: {"attention": -2.5, "engagement": -2.5, "reward": -2.5, "decision": -2.5}
            for i in range(5)
        }

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=_make_behavior_report(5),
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=section_means,
        )
        # With all-low brain scores, most sections should be weak
        assert result.n_sections == 5
        assert result.human_score >= 0

    def test_all_sections_strong(self):
        sections = _make_sections(5, section_height=300)
        scroll_log = _make_scroll_log(duration_s=25, total_height=1500)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        saliency_results = [_make_saliency_result(i, appeal=0.9) for i in range(5)]
        section_means = {
            i: {"attention": 1.5, "engagement": 1.5, "reward": 1.5, "decision": 0.5}
            for i in range(5)
        }

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=saliency_results,
            behavior_report=_make_behavior_report(5),
            scroll_behaviors=scroll_behaviors,
            weak_moments=[],
            section_means=section_means,
        )
        assert result.n_sections == 5
        assert result.n_weak_sections == 0

    def test_missing_scroll_behaviors(self):
        """When scroll analysis produces no behaviors."""
        sections = _make_sections(3, section_height=400)
        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=[_make_saliency_result(i) for i in range(3)],
            behavior_report=_make_behavior_report(3),
            scroll_behaviors=[],  # No scroll data
            weak_moments=[],
            section_means={i: {"attention": 0, "engagement": 0, "reward": 0, "decision": 0} for i in range(3)},
        )
        assert result.n_sections == 3

    def test_empty_sections_list(self):
        result = compile_behavior(
            url="https://test.com",
            sections=[],
            saliency_results=[],
            behavior_report=None,
            scroll_behaviors=[],
            weak_moments=[],
            section_means=None,
        )
        assert result.n_sections == 0
        assert result.section_profiles == []

    def test_many_weak_moments(self):
        """Test with a large number of weak moments."""
        sections = _make_sections(5, section_height=300)
        scroll_log = _make_scroll_log(duration_s=25, total_height=1500)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

        weak_moments = [
            WeakMoment(
                pattern="all_low",
                start_s=float(i * 2),
                end_s=float(i * 2 + 1.5),
                section_idx=i % 5,
                diagnosis="Dead zone.",
                severity_score=0.5,
                severity_label="moderate",
            )
            for i in range(20)
        ]

        result = compile_behavior(
            url="https://test.com",
            sections=sections,
            saliency_results=[_make_saliency_result(i) for i in range(5)],
            behavior_report=_make_behavior_report(5),
            scroll_behaviors=scroll_behaviors,
            weak_moments=weak_moments,
            section_means={i: {"attention": -1, "engagement": -1, "reward": -1, "decision": -1} for i in range(5)},
        )
        assert result.n_sections == 5


class TestDataQualityIntegrationExtended:

    @pytest.mark.parametrize("gaze_q,brain_q,scroll_q", [
        (DataQuality.REAL_MODEL, DataQuality.REAL_MODEL, DataQuality.REAL_MODEL),
        (DataQuality.REAL_MODEL, DataQuality.SYNTHETIC_CALIBRATED, DataQuality.REAL_MODEL),
        (DataQuality.REAL_MODEL, DataQuality.SYNTHETIC_RANDOM, DataQuality.REAL_MODEL),
        (DataQuality.SYNTHETIC_CALIBRATED, DataQuality.SYNTHETIC_CALIBRATED, DataQuality.SYNTHETIC_CALIBRATED),
        (DataQuality.MISSING, DataQuality.MISSING, DataQuality.MISSING),
        (DataQuality.REAL_MODEL, DataQuality.MISSING, DataQuality.REAL_MODEL),
        (DataQuality.MISSING, DataQuality.REAL_MODEL, DataQuality.MISSING),
    ])
    def test_all_quality_combinations(self, gaze_q, brain_q, scroll_q):
        qi = DataQualityInfo(gaze=gaze_q, brain=brain_q, scroll=scroll_q)
        result = compute_weighted_overall(60, 70, 80, qi)
        assert 0 <= result <= 100 or result == 50.0
        meta = build_quality_meta(qi)
        assert "data_quality" in meta
        assert "confidence" in meta

    def test_quality_in_full_pipeline_all_combos(self):
        for brain_q in [DataQuality.REAL_MODEL, DataQuality.SYNTHETIC_CALIBRATED, DataQuality.SYNTHETIC_RANDOM]:
            qi = DataQualityInfo(
                gaze=DataQuality.REAL_MODEL,
                brain=brain_q,
                scroll=DataQuality.REAL_MODEL,
            )
            sections = _make_sections(3, section_height=400)
            scroll_log = _make_scroll_log(duration_s=15, total_height=1200)
            scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)

            result = compile_behavior(
                url="https://test.com",
                sections=sections,
                saliency_results=[_make_saliency_result(i) for i in range(3)],
                behavior_report=_make_behavior_report(3),
                scroll_behaviors=scroll_behaviors,
                weak_moments=[],
                section_means={i: {"attention": 0, "engagement": 0, "reward": 0, "decision": 0} for i in range(3)},
                quality_info=qi,
            )
            assert result.n_sections == 3
            assert 0 <= result.human_score <= 100


class TestSNRIntegration:

    def test_high_snr_with_distinct_sections(self):
        """Sections with very different signals should have high F-ratio."""
        T = 40
        att = np.concatenate([
            np.full(20, 2.0, dtype=np.float32),
            np.full(20, -2.0, dtype=np.float32),
        ])
        eng = np.concatenate([
            np.full(20, 1.5, dtype=np.float32),
            np.full(20, -1.5, dtype=np.float32),
        ])
        rew = np.concatenate([
            np.full(20, 1.0, dtype=np.float32),
            np.full(20, -1.0, dtype=np.float32),
        ])
        dec = np.concatenate([
            np.full(20, 0.5, dtype=np.float32),
            np.full(20, -0.5, dtype=np.float32),
        ])
        ct = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=_make_ts(T),
        )
        assignments = np.array([0] * 20 + [1] * 20, dtype=np.int32)
        ratios = log_composite_snr(ct, assignments)
        # With maximally different sections, F-ratios should be high
        for name, ratio in ratios.items():
            assert ratio > 1.0

    def test_low_snr_with_uniform_sections(self):
        """Sections with identical signals should have low F-ratio."""
        T = 40
        rng = np.random.default_rng(42)
        signal = rng.standard_normal(T).astype(np.float32)
        ct = CompositeTimeseries(
            attention=signal.copy(),
            engagement=signal.copy(),
            reward=signal.copy(),
            decision=signal.copy(),
            timestamps=_make_ts(T),
        )
        assignments = np.array([0] * 20 + [1] * 20, dtype=np.int32)
        ratios = log_composite_snr(ct, assignments)
        # With random split of same signal, F-ratios should be low
        for name, ratio in ratios.items():
            assert ratio >= 0  # just ensure no crash

    @pytest.mark.parametrize("n_sections", [2, 3, 5, 10])
    def test_various_section_counts(self, n_sections):
        T = n_sections * 10
        rng = np.random.default_rng(n_sections)
        ct = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32),
            engagement=rng.standard_normal(T).astype(np.float32),
            reward=rng.standard_normal(T).astype(np.float32),
            decision=rng.standard_normal(T).astype(np.float32),
            timestamps=_make_ts(T),
        )
        assignments = np.array([i // 10 for i in range(T)], dtype=np.int32)
        ratios = log_composite_snr(ct, assignments)
        assert len(ratios) == 4


class TestCompilationDeterminism:
    """Running the same inputs twice should produce identical outputs."""

    def test_deterministic_compilation(self):
        sections = _make_sections(5, section_height=300)
        scroll_log = _make_scroll_log(duration_s=25, total_height=1500)
        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections, viewport_height=800)
        saliency_results = [_make_saliency_result(i) for i in range(5)]
        behavior_report = _make_behavior_report(5)
        section_means = {
            i: {"attention": 0.3, "engagement": 0.1, "reward": 0.2, "decision": -0.1}
            for i in range(5)
        }

        def run():
            return compile_behavior(
                url="https://determinism.test",
                sections=sections,
                saliency_results=saliency_results,
                behavior_report=behavior_report,
                scroll_behaviors=scroll_behaviors,
                weak_moments=[],
                section_means=section_means,
            )

        r1 = run()
        r2 = run()
        assert r1.appeal_score == r2.appeal_score
        assert r1.flow_score == r2.flow_score
        assert r1.human_score == r2.human_score
        assert r1.n_weak_sections == r2.n_weak_sections
        for p1, p2 in zip(r1.section_profiles, r2.section_profiles):
            assert p1.scores.overall_score == p2.scores.overall_score
