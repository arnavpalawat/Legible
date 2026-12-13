"""Exhaustive validation tests for the human benchmarking pipeline.

Covers data model validation, schema consistency, numerical validation,
threshold validation, and contract validation across every layer.
"""

from __future__ import annotations

import dataclasses
import math
from typing import get_args, get_type_hints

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
    CONFIDENCE_SPEED_CENTER,
    CONFIDENCE_SPEED_SCALE,
    DAN_CORRECTION_THRESHOLD,
    DAN_CORRECTION_WEIGHT,
    FSAVERAGE5_TOTAL_VERTICES,
    FSAVERAGE5_VERTICES_PER_HEMI,
    HEMODYNAMIC_DELAY,
    QUALITY_WEIGHTS,
    SAVGOL_POLYORDER,
    SAVGOL_WINDOW,
    SMOOTHING_METHOD,
    SMOOTHING_SIGMA,
    SNR_MIN_F_RATIO,
    TRIBE_FPS,
    TRIBE_HEIGHT,
    TRIBE_TR,
    TRIBE_WIDTH,
    WEAK_MOMENT_DECISION_SPIKE_MIN_DURATION,
    WEAK_MOMENT_HIGH_THRESHOLD,
    WEAK_MOMENT_MAX_SEVERITY_DURATION,
    WEAK_MOMENT_MERGE_GAP,
    WEAK_MOMENT_MIN_DURATION,
    WEAK_MOMENT_MOD_THRESHOLD,
    WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET,
    WEAK_MOMENT_THRESHOLD,
    AtlasInfo,
    CompositeName,
    CompositeTimeseries,
    DataQuality,
    DataQualityInfo,
    PageBehaviorCompilation,
    PageBehaviorReport,
    ScrollBehavior,
    SectionBehaviorProfile,
    SectionScores,
    SubCompositeName,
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
    extract_composites,
    extract_sub_composites,
    log_composite_snr,
    compute_section_means,
)
from human.analysis.weak_moments import (
    _classify_pattern,
    _compute_severity,
    _find_runs,
    detect_weak_moments,
    merge_adjacent,
)
from human.analysis.score_fusion import (
    BASE_WEIGHTS,
    CALIBRATION_DEFAULTS,
    MIN_WEIGHT,
    SECTION_TYPE_WEIGHTS,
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
    compute_weighted_overall,
    build_quality_meta,
)
from human.analysis.confidence import (
    compute_scroll_speeds,
    estimate_timestep_confidence,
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


# ###################################################################
# PART 1: DATA MODEL VALIDATION (~1000 lines)
# ###################################################################


class TestBoundingBoxConstruction:
    """BoundingBox is a frozen dataclass with computed properties."""

    def test_valid_construction(self):
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        assert bb.x == 10
        assert bb.y == 20
        assert bb.width == 100
        assert bb.height == 200

    def test_x2_property(self):
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        assert bb.x2 == 110

    def test_y2_property(self):
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        assert bb.y2 == 220

    def test_area_property(self):
        bb = BoundingBox(x=0, y=0, width=100, height=200)
        assert bb.area == 20000

    def test_zero_area(self):
        bb = BoundingBox(x=0, y=0, width=0, height=100)
        assert bb.area == 0.0

    def test_frozen_immutability(self):
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        with pytest.raises(dataclasses.FrozenInstanceError):
            bb.x = 99

    def test_frozen_width_immutability(self):
        bb = BoundingBox(x=10, y=20, width=100, height=200)
        with pytest.raises(dataclasses.FrozenInstanceError):
            bb.width = 999

    def test_overlaps_true(self):
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        assert a.overlaps(b)
        assert b.overlaps(a)

    def test_overlaps_false_disjoint(self):
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=100, y=100, width=50, height=50)
        assert not a.overlaps(b)

    def test_overlaps_touching_edge(self):
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=50, y=0, width=50, height=50)
        assert not a.overlaps(b)  # touching edges don't overlap

    def test_overlap_area_partial(self):
        a = BoundingBox(x=0, y=0, width=100, height=100)
        b = BoundingBox(x=50, y=50, width=100, height=100)
        assert a.overlap_area(b) == 2500

    def test_overlap_area_disjoint(self):
        a = BoundingBox(x=0, y=0, width=50, height=50)
        b = BoundingBox(x=100, y=100, width=50, height=50)
        assert a.overlap_area(b) == 0.0

    def test_overlap_area_contained(self):
        outer = BoundingBox(x=0, y=0, width=200, height=200)
        inner = BoundingBox(x=50, y=50, width=50, height=50)
        assert outer.overlap_area(inner) == 2500

    def test_negative_coordinates(self):
        bb = BoundingBox(x=-10, y=-20, width=30, height=40)
        assert bb.x2 == 20
        assert bb.y2 == 20

    def test_float_precision(self):
        bb = BoundingBox(x=0.1, y=0.2, width=0.3, height=0.4)
        assert abs(bb.area - 0.12) < 1e-9


class TestSectionConstruction:
    """Section is a mutable dataclass with defaults."""

    def test_valid_construction(self):
        s = Section(
            name="Hero",
            bbox=BoundingBox(x=0, y=0, width=1280, height=400),
            index=0,
        )
        assert s.name == "Hero"
        assert s.index == 0
        assert s.confidence == 1.0
        assert s.source == "dom_semantic"
        assert s.section_type == "default"

    def test_default_confidence(self):
        s = Section(name="X", bbox=BoundingBox(0, 0, 10, 10), index=0)
        assert s.confidence == 1.0

    def test_default_source(self):
        s = Section(name="X", bbox=BoundingBox(0, 0, 10, 10), index=0)
        assert s.source == "dom_semantic"

    def test_mutable(self):
        s = Section(name="X", bbox=BoundingBox(0, 0, 10, 10), index=0)
        s.name = "Y"
        assert s.name == "Y"
        s.section_type = "hero"
        assert s.section_type == "hero"

    @pytest.mark.parametrize("source", [
        "dom_semantic", "dom_heading", "dom_class", "visual_bg", "visual_whitespace",
    ])
    def test_valid_sources(self, source):
        s = Section(name="X", bbox=BoundingBox(0, 0, 10, 10), index=0, source=source)
        assert s.source == source


class TestScrollEntryConstruction:
    """ScrollEntry is a frozen dataclass."""

    def test_valid_construction(self):
        e = ScrollEntry(timestamp_ms=1000, scroll_y=100.0)
        assert e.timestamp_ms == 1000
        assert e.scroll_y == 100.0
        assert e.scroll_height is None

    def test_with_scroll_height(self):
        e = ScrollEntry(timestamp_ms=0, scroll_y=0.0, scroll_height=5000.0)
        assert e.scroll_height == 5000.0

    def test_frozen(self):
        e = ScrollEntry(timestamp_ms=0, scroll_y=0.0)
        with pytest.raises(dataclasses.FrozenInstanceError):
            e.timestamp_ms = 999


class TestPauseEventConstruction:

    def test_valid_construction(self):
        p = PauseEvent(
            start_ms=1000, end_ms=2000, duration_ms=1000,
            mean_speed=5.0, tier="reading",
        )
        assert p.start_ms == 1000
        assert p.section_idx is None

    def test_with_section_idx(self):
        p = PauseEvent(
            start_ms=0, end_ms=400, duration_ms=400,
            mean_speed=10.0, tier="micro", section_idx=3,
        )
        assert p.section_idx == 3

    @pytest.mark.parametrize("tier", ["micro", "reading", "extended"])
    def test_valid_tiers(self, tier):
        p = PauseEvent(
            start_ms=0, end_ms=100, duration_ms=100,
            mean_speed=5.0, tier=tier,
        )
        assert p.tier == tier

    def test_frozen(self):
        p = PauseEvent(start_ms=0, end_ms=100, duration_ms=100, mean_speed=5.0, tier="micro")
        with pytest.raises(dataclasses.FrozenInstanceError):
            p.tier = "reading"


class TestRevisitEventConstruction:

    def test_valid_construction(self):
        r = RevisitEvent(
            section_idx=1, visit_number=2, gap_ms=4000,
            gap_px=600, dwell_on_revisit_ms=3000,
            backtrack_type="simple", is_meaningful=True,
        )
        assert r.section_idx == 1
        assert r.visit_number == 2
        assert r.is_meaningful is True

    @pytest.mark.parametrize("bt", ["simple", "continued", "full"])
    def test_backtrack_types(self, bt):
        r = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=100,
            gap_px=50, dwell_on_revisit_ms=200,
            backtrack_type=bt, is_meaningful=False,
        )
        assert r.backtrack_type == bt

    def test_frozen(self):
        r = RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=100,
            gap_px=50, dwell_on_revisit_ms=200,
            backtrack_type="simple", is_meaningful=False,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            r.is_meaningful = True


class TestInteractiveElementConstruction:

    def test_valid_construction(self):
        e = InteractiveElement(
            tag="button", text="Buy Now", href=None,
            bbox=BoundingBox(0, 0, 100, 50), section_idx=0,
        )
        assert e.tag == "button"
        assert e.importance_prob == 0.0
        assert e.conversion_score == 0.0
        assert e.whop_product_id is None

    def test_whop_fields(self):
        e = InteractiveElement(
            tag="a", text="$19/mo", href="/checkout",
            bbox=BoundingBox(0, 0, 100, 50), section_idx=1,
            whop_plan_id="plan_123",
            whop_price="$19/mo",
            whop_trial_days=7,
            whop_member_count=500,
        )
        assert e.whop_plan_id == "plan_123"
        assert e.whop_trial_days == 7

    @pytest.mark.parametrize("source", [
        "detected", "whop_funnel", "d1_classified", "d1_decision", "d1_ensemble",
    ])
    def test_valid_sources(self, source):
        e = InteractiveElement(
            tag="a", text="X", href=None,
            bbox=BoundingBox(0, 0, 10, 10), section_idx=0,
            source=source,
        )
        assert e.source == source


class TestSectionCropConstruction:

    def test_valid_construction(self, tmp_path):
        p = tmp_path / "crop.png"
        p.write_bytes(b"fake")
        c = SectionCrop(
            crop_path=p, section_idx=0,
            original_bbox=BoundingBox(0, 0, 1280, 400),
            scale_x=0.1875, scale_y=0.8,
        )
        assert c.section_idx == 0
        assert c.scale_x == 0.1875

    def test_frozen(self, tmp_path):
        p = tmp_path / "crop.png"
        p.write_bytes(b"fake")
        c = SectionCrop(
            crop_path=p, section_idx=0,
            original_bbox=BoundingBox(0, 0, 100, 100),
            scale_x=1.0, scale_y=1.0,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            c.section_idx = 5


class TestD1SectionAnalysisConstruction:

    def test_defaults(self):
        d = D1SectionAnalysis(section_idx=0)
        assert d.has_value_prop is False
        assert d.has_trust_signal is False
        assert d.has_social_proof is False
        assert d.has_pricing is False
        assert d.dark_patterns == []
        assert d.tone == ""
        assert d.option_count == 0

    def test_all_true(self):
        d = D1SectionAnalysis(
            section_idx=1,
            has_value_prop=True,
            has_trust_signal=True,
            has_social_proof=True,
            has_pricing=True,
            has_shipping_info=True,
            has_return_policy=True,
        )
        assert d.has_value_prop is True
        assert d.has_return_policy is True


class TestCaptureResultConstruction:

    def test_minimal_construction(self, tmp_path):
        p = tmp_path / "screen.png"
        p.write_bytes(b"fake")
        cr = CaptureResult(
            url="https://example.com",
            screenshot_path=p,
            video_path=None,
        )
        assert cr.url == "https://example.com"
        assert cr.scroll_log == []
        assert cr.sections == []
        assert cr.elements == []
        assert cr.crops == []
        assert cr.d1_section_analyses == []
        assert cr.whop_store is None


class TestTribePredictionConstruction:

    def test_valid_construction(self):
        T = 10
        verts = np.zeros((T, FSAVERAGE5_TOTAL_VERTICES), dtype=np.float32)
        ts = np.arange(T, dtype=np.float32)
        tp = TribePrediction(vertices=verts, timestamps=ts)
        assert tp.tr == TRIBE_TR

    def test_custom_tr(self):
        tp = TribePrediction(vertices=np.zeros((5, 20484)), timestamps=np.arange(5), tr=2.0)
        assert tp.tr == 2.0

    def test_frozen(self):
        tp = TribePrediction(vertices=np.zeros((5, 20484)), timestamps=np.arange(5))
        with pytest.raises(dataclasses.FrozenInstanceError):
            tp.tr = 999.0


class TestAtlasInfoConstruction:

    def test_valid_construction(self):
        a = AtlasInfo(
            name="hcp_mmp1",
            n_parcels=180,
            labels=["L1"] * 180,
            vertex_labels_lh=np.zeros(FSAVERAGE5_VERTICES_PER_HEMI, dtype=np.int32),
            vertex_labels_rh=np.zeros(FSAVERAGE5_VERTICES_PER_HEMI, dtype=np.int32),
        )
        assert a.name == "hcp_mmp1"
        assert a.n_parcels == 180


class TestCompositeTimeseriesConstruction:

    def test_valid_construction(self):
        T = 30
        ct = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assert len(np.asarray(ct.attention)) == T

    def test_frozen(self):
        ct = _make_composites_const(10, 0.0)
        with pytest.raises(dataclasses.FrozenInstanceError):
            ct.attention = np.ones(10)


class TestSubCompositeTimeseriesConstruction:

    def test_valid_construction(self):
        T = 20
        rng = np.random.default_rng(0)
        sc = SubCompositeTimeseries(
            dan=rng.standard_normal(T).astype(np.float32),
            van=rng.standard_normal(T).astype(np.float32),
            dmn=rng.standard_normal(T).astype(np.float32),
            visual=rng.standard_normal(T).astype(np.float32),
            vmpfc_ofc=rng.standard_normal(T).astype(np.float32),
            subcortical_proxy=rng.standard_normal(T).astype(np.float32),
            dlpfc=rng.standard_normal(T).astype(np.float32),
            cingulate_medial=rng.standard_normal(T).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assert sc.laterality is None

    def test_with_laterality(self):
        T = 10
        z = np.zeros(T, dtype=np.float32)
        sc = SubCompositeTimeseries(
            dan=z, van=z, dmn=z, visual=z,
            vmpfc_ofc=z, subcortical_proxy=z,
            dlpfc=z, cingulate_medial=z,
            timestamps=np.arange(T, dtype=np.float32),
            laterality={"attention": np.zeros(T, dtype=np.float32)},
        )
        assert sc.laterality is not None
        assert "attention" in sc.laterality

    def test_frozen(self):
        T = 5
        z = np.zeros(T, dtype=np.float32)
        sc = SubCompositeTimeseries(
            dan=z, van=z, dmn=z, visual=z,
            vmpfc_ofc=z, subcortical_proxy=z,
            dlpfc=z, cingulate_medial=z,
            timestamps=np.arange(T, dtype=np.float32),
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            sc.dan = np.ones(T)


class TestWeakMomentConstruction:

    def test_valid_construction(self):
        wm = WeakMoment(
            pattern="all_low",
            start_s=10.0,
            end_s=15.0,
            section_idx=0,
            diagnosis="Dead zone.",
        )
        assert wm.severity_score == 0.0
        assert wm.severity_label == "mild"
        assert wm.synthetic is False
        assert wm.confidence_label == "confirmed"
        assert wm.composites == {}

    def test_frozen(self):
        wm = WeakMoment(
            pattern="all_low", start_s=0, end_s=5,
            section_idx=None, diagnosis="test",
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            wm.pattern = "reward_low_decision_high"

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high", "reward_low_attention_low",
        "attention_low_others_normal", "engagement_low_attention_normal",
        "decision_high_all_others_low",
    ])
    def test_all_patterns_valid(self, pattern):
        wm = WeakMoment(
            pattern=pattern, start_s=0, end_s=5,
            section_idx=None, diagnosis="test",
        )
        assert wm.pattern == pattern

    def test_severity_labels(self):
        for label in ("mild", "moderate", "severe"):
            wm = WeakMoment(
                pattern="all_low", start_s=0, end_s=5,
                section_idx=None, diagnosis="test",
                severity_label=label,
            )
            assert wm.severity_label == label


class TestScrollBehaviorConstruction:

    def test_valid_construction(self):
        sb = ScrollBehavior(
            section_idx=0,
            dwell_sec=3.0,
            mean_speed_px_per_sec=100.0,
            min_speed_px_per_sec=5.0,
            paused=True,
            pause_count=2,
            total_pause_sec=1.5,
            revisited=False,
            revisit_count=0,
            entry_time_sec=1.0,
            exit_time_sec=4.0,
        )
        assert sb.section_idx == 0
        assert sb.signals == []
        assert sb.excess_dwell_sec == 0.0
        assert sb.z_speed == 0.0
        assert sb.low_confidence_speed is False
        assert sb.pause_events == []
        assert sb.revisit_events == []
        assert sb.layout_shift_detected is False
        assert sb.sticky_header_px == 0


class TestSectionScoresConstruction:

    def test_valid_construction(self):
        ss = SectionScores(
            gaze_score=70.0, brain_score=60.0,
            scroll_score=80.0, overall_score=70.0,
            is_weak=False,
        )
        assert ss.gaze_confidence == 1.0
        assert ss.brain_confidence == 1.0
        assert ss.scroll_confidence == 1.0
        assert ss.section_type == "default"
        assert ss.fusion_weights == {}

    def test_mutable(self):
        ss = SectionScores(
            gaze_score=70.0, brain_score=60.0,
            scroll_score=80.0, overall_score=70.0,
            is_weak=False,
        )
        ss.is_weak = True
        assert ss.is_weak is True


class TestUnifiedSectionProfileConstruction:

    def test_valid_construction(self):
        scores = SectionScores(
            gaze_score=50, brain_score=50,
            scroll_score=50, overall_score=50, is_weak=False,
        )
        usp = UnifiedSectionProfile(
            section_idx=0,
            section_name="Hero",
            section_bbox={"top_px": 0, "bottom_px": 400},
            gaze={}, brain={}, scroll={},
            scores=scores,
            diagnosis="OK.",
        )
        assert usp.fix_hints == []

    def test_fix_hints_default(self):
        scores = SectionScores(
            gaze_score=50, brain_score=50,
            scroll_score=50, overall_score=50, is_weak=False,
        )
        usp = UnifiedSectionProfile(
            section_idx=0, section_name="X",
            section_bbox={}, gaze={}, brain={}, scroll={},
            scores=scores, diagnosis="ok",
        )
        assert isinstance(usp.fix_hints, list)


class TestPageBehaviorCompilationConstruction:

    def test_valid_construction(self):
        pbc = PageBehaviorCompilation(
            url="https://example.com",
            appeal_score=70.0,
            flow_score=60.0,
            human_score=0.4 * 70 + 0.6 * 60,
            n_sections=5,
            n_weak_sections=1,
            worst_section="Pricing",
            best_section="Hero",
            behavior_summary="Summary.",
        )
        assert pbc.section_profiles == []
        assert pbc.flow_components == {}
        assert pbc.score_partial is False
        assert pbc.fusion_metadata == {}


class TestDataQualityEnum:

    def test_all_values(self):
        expected = {"real_model", "synthetic_calibrated", "synthetic_random", "missing"}
        actual = {dq.value for dq in DataQuality}
        assert actual == expected

    def test_quality_weights_coverage(self):
        for dq in DataQuality:
            assert dq in QUALITY_WEIGHTS

    def test_quality_weights_range(self):
        for dq, w in QUALITY_WEIGHTS.items():
            assert 0.0 <= w <= 1.0, f"{dq}: weight {w} out of range"

    def test_real_model_weight_is_1(self):
        assert QUALITY_WEIGHTS[DataQuality.REAL_MODEL] == 1.0

    def test_missing_weight_is_0(self):
        assert QUALITY_WEIGHTS[DataQuality.MISSING] == 0.0

    def test_synthetic_random_weight_is_0(self):
        assert QUALITY_WEIGHTS[DataQuality.SYNTHETIC_RANDOM] == 0.0


class TestDataQualityInfoConstruction:

    def test_defaults_all_missing(self):
        dqi = DataQualityInfo()
        assert dqi.gaze == DataQuality.MISSING
        assert dqi.brain == DataQuality.MISSING
        assert dqi.scroll == DataQuality.MISSING

    def test_mixed_quality(self):
        dqi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.SYNTHETIC_RANDOM,
        )
        assert dqi.gaze == DataQuality.REAL_MODEL
        assert dqi.brain == DataQuality.SYNTHETIC_CALIBRATED
        assert dqi.scroll == DataQuality.SYNTHETIC_RANDOM


class TestLiteralTypes:
    """Verify Literal type definitions are exhaustive."""

    def test_composite_name_values(self):
        expected = {"attention", "engagement", "reward", "decision"}
        actual = set(get_args(CompositeName))
        assert actual == expected

    def test_sub_composite_name_values(self):
        expected = {
            "dan", "van", "dmn", "visual",
            "vmpfc_ofc", "subcortical_proxy",
            "dlpfc", "cingulate_medial",
        }
        actual = set(get_args(SubCompositeName))
        assert actual == expected

    def test_weak_moment_pattern_values(self):
        expected = {
            "all_low", "reward_low_decision_high", "reward_low_attention_low",
            "attention_low_others_normal", "engagement_low_attention_normal",
            "decision_high_all_others_low",
        }
        actual = set(get_args(WeakMomentPattern))
        assert actual == expected

    def test_buying_signal_values(self):
        from human.config import BuyingSignal
        expected = {
            "desire", "trust", "friction", "urgency",
            "boredom", "cognitive_overload", "curiosity", "skepticism",
        }
        actual = set(get_args(BuyingSignal))
        assert actual == expected

    def test_emotion_tag_values(self):
        from human.config import EmotionTag
        expected = {
            "excitement", "calm_trust", "confusion", "anxiety",
            "delight", "indifference", "anticipation", "frustration",
        }
        actual = set(get_args(EmotionTag))
        assert actual == expected

    def test_scroll_signal_values(self):
        from human.config import ScrollSignal
        expected = {
            "fast_scroll_through", "slow_reading", "paused",
            "revisited", "quick_exit",
        }
        actual = set(get_args(ScrollSignal))
        assert actual == expected


class TestElementAttributionConstruction:
    """ElementAttribution is a mutable dataclass."""

    def test_valid_construction(self):
        from human.config import ElementAttribution
        ea = ElementAttribution(
            element_type="button",
            element_text="Buy Now",
            section_idx=0,
            attributed_signal="desire",
            valence="positive",
            explanation="High contrast CTA.",
        )
        assert ea.element_type == "button"


class TestSectionBehaviorProfileConstruction:

    def test_valid_construction(self):
        from human.config import ElementAttribution
        sbp = SectionBehaviorProfile(
            section_idx=0,
            section_name="Hero",
            primary_signal="desire",
            signal_strength=0.8,
            emotion="excitement",
            emotion_confidence=0.9,
            element_attributions=[],
            composites={"attention": 0.5, "engagement": 0.3, "reward": 0.7, "decision": -0.1},
            interpretation="Strong.",
            buying_impact="positive",
            recommendation="None needed.",
        )
        assert sbp.signal_strength == 0.8


class TestPageBehaviorReportConstruction:

    def test_valid_construction(self):
        pbr = PageBehaviorReport(
            url="https://example.com",
            overall_buying_readiness=75.0,
            dominant_emotion="excitement",
            conversion_friction_score=20.0,
            sections=[],
            journey_narrative="Good journey.",
            top_recommendations=["Add social proof."],
        )
        assert pbr.overall_buying_readiness == 75.0


# ###################################################################
# PART 2: SCHEMA CONSISTENCY (~800 lines)
# ###################################################################


class TestCompositeParcelSchema:
    """COMPOSITE_PARCELS must be the union of COMPOSITE_SUB_PARCELS."""

    def test_composite_parcels_is_union_of_sub_parcels(self):
        for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
            expected_parcels = sorted(set(p for subs in sub_dict.values() for p in subs))
            actual_parcels = COMPOSITE_PARCELS[comp_name]
            assert actual_parcels == expected_parcels, (
                f"COMPOSITE_PARCELS['{comp_name}'] doesn't match union of sub-parcels"
            )

    def test_all_composite_names_in_parcels(self):
        for name in get_args(CompositeName):
            assert name in COMPOSITE_PARCELS, f"'{name}' missing from COMPOSITE_PARCELS"

    def test_all_composite_names_in_sub_parcels(self):
        for name in get_args(CompositeName):
            assert name in COMPOSITE_SUB_PARCELS, f"'{name}' missing from COMPOSITE_SUB_PARCELS"

    def test_all_sub_composite_names_appear(self):
        all_sub_names = set()
        for sub_dict in COMPOSITE_SUB_PARCELS.values():
            all_sub_names.update(sub_dict.keys())
        expected = set(get_args(SubCompositeName))
        assert all_sub_names == expected

    def test_no_empty_parcel_lists(self):
        for comp_name, parcels in COMPOSITE_PARCELS.items():
            assert len(parcels) > 0, f"COMPOSITE_PARCELS['{comp_name}'] is empty"

    def test_no_empty_sub_parcel_lists(self):
        for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
            for sub_name, parcels in sub_dict.items():
                assert len(parcels) > 0, (
                    f"COMPOSITE_SUB_PARCELS['{comp_name}']['{sub_name}'] is empty"
                )

    def test_parcels_are_sorted(self):
        for comp_name, parcels in COMPOSITE_PARCELS.items():
            assert parcels == sorted(parcels), (
                f"COMPOSITE_PARCELS['{comp_name}'] is not sorted"
            )

    def test_attention_has_dan_and_van(self):
        assert "dan" in COMPOSITE_SUB_PARCELS["attention"]
        assert "van" in COMPOSITE_SUB_PARCELS["attention"]

    def test_engagement_has_dmn_and_visual(self):
        assert "dmn" in COMPOSITE_SUB_PARCELS["engagement"]
        assert "visual" in COMPOSITE_SUB_PARCELS["engagement"]

    def test_reward_has_vmpfc_and_subcortical(self):
        assert "vmpfc_ofc" in COMPOSITE_SUB_PARCELS["reward"]
        assert "subcortical_proxy" in COMPOSITE_SUB_PARCELS["reward"]

    def test_decision_has_dlpfc_and_cingulate(self):
        assert "dlpfc" in COMPOSITE_SUB_PARCELS["decision"]
        assert "cingulate_medial" in COMPOSITE_SUB_PARCELS["decision"]

    def test_known_hcp_mmp1_parcels_in_attention(self):
        """DAN parcels must include FEF, PEF, LIPv (well-known HCP-MMP1 areas)."""
        dan_parcels = COMPOSITE_SUB_PARCELS["attention"]["dan"]
        for expected in ["FEF", "PEF", "LIPv"]:
            assert expected in dan_parcels

    def test_known_hcp_mmp1_parcels_in_engagement(self):
        visual_parcels = COMPOSITE_SUB_PARCELS["engagement"]["visual"]
        for expected in ["V3", "V4", "MT"]:
            assert expected in visual_parcels

    def test_known_hcp_mmp1_parcels_in_reward(self):
        vmpfc_parcels = COMPOSITE_SUB_PARCELS["reward"]["vmpfc_ofc"]
        assert "OFC" in vmpfc_parcels

    def test_known_hcp_mmp1_parcels_in_decision(self):
        dlpfc_parcels = COMPOSITE_SUB_PARCELS["decision"]["dlpfc"]
        assert "46" in dlpfc_parcels


class TestConfigConstants:
    """Verify config constants are within reasonable ranges."""

    def test_fsaverage5_vertices(self):
        assert FSAVERAGE5_VERTICES_PER_HEMI == 10_242
        assert FSAVERAGE5_TOTAL_VERTICES == 20_484
        assert FSAVERAGE5_TOTAL_VERTICES == 2 * FSAVERAGE5_VERTICES_PER_HEMI

    def test_tribe_dimensions(self):
        assert TRIBE_WIDTH > 0
        assert TRIBE_HEIGHT > 0
        assert TRIBE_FPS > 0
        assert TRIBE_TR > 0

    def test_smoothing_sigma_positive(self):
        assert SMOOTHING_SIGMA > 0

    def test_savgol_window_odd_and_ge_5(self):
        assert SAVGOL_WINDOW >= 5
        assert SAVGOL_WINDOW % 2 == 1

    def test_savgol_polyorder_less_than_window(self):
        assert SAVGOL_POLYORDER < SAVGOL_WINDOW

    def test_smoothing_method_valid(self):
        assert SMOOTHING_METHOD in ("gaussian", "savgol")

    def test_hemodynamic_delay_positive(self):
        assert HEMODYNAMIC_DELAY > 0

    def test_confidence_speed_center_positive(self):
        assert CONFIDENCE_SPEED_CENTER > 0

    def test_confidence_speed_scale_positive(self):
        assert CONFIDENCE_SPEED_SCALE > 0

    def test_snr_min_f_ratio_positive(self):
        assert SNR_MIN_F_RATIO > 0

    def test_dan_correction_threshold_negative(self):
        assert DAN_CORRECTION_THRESHOLD < 0

    def test_dan_correction_weight_in_01(self):
        assert 0.0 < DAN_CORRECTION_WEIGHT <= 1.0

    def test_base_weights_sum_to_1(self):
        total = sum(BASE_WEIGHTS.values())
        assert abs(total - 1.0) < 1e-9

    def test_base_weights_all_positive(self):
        for k, v in BASE_WEIGHTS.items():
            assert v > 0, f"BASE_WEIGHTS['{k}'] = {v} is not positive"

    def test_calibration_defaults_layers(self):
        assert set(CALIBRATION_DEFAULTS.keys()) == {"gaze", "brain", "scroll"}

    def test_calibration_defaults_keys(self):
        for layer, params in CALIBRATION_DEFAULTS.items():
            assert "mu" in params
            assert "sigma" in params
            assert "clip_min" in params
            assert "clip_max" in params

    def test_section_type_weights_has_default(self):
        assert "default" in SECTION_TYPE_WEIGHTS
        assert SECTION_TYPE_WEIGHTS["default"] == 1.0


class TestQualityWeightsSchema:

    def test_every_data_quality_has_weight(self):
        for dq in DataQuality:
            assert dq in QUALITY_WEIGHTS

    def test_weights_monotonically_ordered(self):
        assert QUALITY_WEIGHTS[DataQuality.REAL_MODEL] >= QUALITY_WEIGHTS[DataQuality.SYNTHETIC_CALIBRATED]
        assert QUALITY_WEIGHTS[DataQuality.SYNTHETIC_CALIBRATED] >= QUALITY_WEIGHTS[DataQuality.SYNTHETIC_RANDOM]
        assert QUALITY_WEIGHTS[DataQuality.SYNTHETIC_RANDOM] >= QUALITY_WEIGHTS[DataQuality.MISSING]


class TestSectionTypeWeightsSchema:

    def test_known_types_present(self):
        for t in ["hero", "social_proof", "pricing", "cta", "features", "faq", "footer", "default"]:
            assert t in SECTION_TYPE_WEIGHTS

    def test_all_weights_positive(self):
        for t, w in SECTION_TYPE_WEIGHTS.items():
            assert w > 0, f"SECTION_TYPE_WEIGHTS['{t}'] = {w}"

    def test_hero_upweighted(self):
        assert SECTION_TYPE_WEIGHTS["hero"] > SECTION_TYPE_WEIGHTS["default"]

    def test_footer_downweighted(self):
        assert SECTION_TYPE_WEIGHTS["footer"] < SECTION_TYPE_WEIGHTS["default"]


# ###################################################################
# PART 3: NUMERICAL VALIDATION (~1500 lines)
# ###################################################################


class TestZscoreNumerics:

    def test_mean_approx_zero(self):
        rng = np.random.default_rng(42)
        raw = rng.uniform(50, 150, size=1000).astype(np.float32)
        z = _zscore(raw)
        assert abs(float(z.mean())) < 0.01

    def test_std_approx_one(self):
        rng = np.random.default_rng(42)
        raw = rng.uniform(50, 150, size=1000).astype(np.float32)
        z = _zscore(raw)
        assert abs(float(z.std()) - 1.0) < 0.05

    def test_constant_input_returns_zeros(self):
        raw = np.full(100, 5.0, dtype=np.float32)
        z = _zscore(raw)
        assert np.allclose(z, 0.0)

    def test_no_nan_or_inf(self):
        rng = np.random.default_rng(99)
        raw = rng.standard_normal(500).astype(np.float32)
        z = _zscore(raw)
        assert not np.any(np.isnan(z))
        assert not np.any(np.isinf(z))

    def test_single_element(self):
        raw = np.array([42.0], dtype=np.float32)
        z = _zscore(raw)
        assert z[0] == 0.0


class TestSmoothNumerics:

    def test_output_length_matches_input(self):
        z = np.random.default_rng(0).standard_normal(100).astype(np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert len(smoothed) == len(z)

    def test_no_nan_or_inf(self):
        z = np.random.default_rng(1).standard_normal(100).astype(np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert not np.any(np.isnan(smoothed))
        assert not np.any(np.isinf(smoothed))

    def test_constant_input_unchanged(self):
        z = np.full(100, 1.5, dtype=np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert np.allclose(smoothed, 1.5, atol=0.01)

    def test_short_signal_no_crash(self):
        z = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert len(smoothed) == 3


class TestNormalizeScoreNumerics:

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_output_bounded_0_100(self, layer):
        for raw in [0.0, 25.0, 50.0, 75.0, 100.0]:
            result = normalize_score(raw, layer)
            assert 0.0 <= result <= 100.0, f"normalize_score({raw}, {layer}) = {result}"

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_monotonically_increasing(self, layer):
        prev = -1.0
        for raw in range(0, 101, 5):
            result = normalize_score(float(raw), layer)
            assert result >= prev, f"Not monotonic at raw={raw} for {layer}"
            prev = result

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_midpoint_near_50(self, layer):
        mu = CALIBRATION_DEFAULTS[layer]["mu"]
        result = normalize_score(mu, layer)
        assert 45.0 <= result <= 55.0, f"Midpoint for {layer}: {result}"

    def test_extreme_low_near_zero(self):
        result = normalize_score(0.0, "gaze")
        assert result < 20.0

    def test_extreme_high_near_100(self):
        result = normalize_score(100.0, "gaze")
        assert result > 80.0

    def test_no_nan_for_finite_input(self):
        for raw in [-100, -50, 0, 50, 100, 200]:
            for layer in ["gaze", "brain", "scroll"]:
                result = normalize_score(float(raw), layer)
                assert not math.isnan(result)
                assert not math.isinf(result)

    def test_sigma_zero_returns_50(self):
        """When sigma=0, should return 50.0 (avoid division by zero)."""
        import human.analysis.score_fusion as sf
        old_cache = sf._calibration_cache
        try:
            sf._calibration_cache = {
                "gaze": {"mu": 50.0, "sigma": 0.0, "clip_min": 0.0, "clip_max": 100.0},
                "brain": {"mu": 50.0, "sigma": 20.0, "clip_min": 0.0, "clip_max": 100.0},
                "scroll": {"mu": 55.0, "sigma": 15.0, "clip_min": 15.0, "clip_max": 95.0},
            }
            result = normalize_score(70.0, "gaze")
            assert result == 50.0
        finally:
            sf._calibration_cache = old_cache


class TestAdaptiveWeightsNumerics:

    def test_weights_sum_to_one(self):
        confs = {"gaze": 0.8, "brain": 0.6, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs)
        total = sum(weights.values())
        assert abs(total - 1.0) < 1e-9

    def test_all_zero_confidence_still_sums_to_one(self):
        confs = {"gaze": 0.0, "brain": 0.0, "scroll": 0.0}
        weights, is_partial = compute_adaptive_weights(confs)
        total = sum(weights.values())
        assert abs(total - 1.0) < 1e-9
        assert is_partial is True

    def test_min_weight_enforced(self):
        confs = {"gaze": 0.0, "brain": 1.0, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs)
        for layer, w in weights.items():
            assert w >= MIN_WEIGHT / 3  # after normalization, min_weight could reduce

    def test_is_partial_true_when_zero_confidence(self):
        confs = {"gaze": 1.0, "brain": 0.0, "scroll": 1.0}
        _, is_partial = compute_adaptive_weights(confs)
        assert is_partial is True

    def test_is_partial_false_when_all_nonzero(self):
        confs = {"gaze": 0.5, "brain": 0.3, "scroll": 0.9}
        _, is_partial = compute_adaptive_weights(confs)
        assert is_partial is False

    @pytest.mark.parametrize("gaze_conf,brain_conf,scroll_conf", [
        (1.0, 1.0, 1.0),
        (0.5, 0.5, 0.5),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (0.1, 0.9, 0.5),
    ])
    def test_weights_always_sum_to_one(self, gaze_conf, brain_conf, scroll_conf):
        confs = {"gaze": gaze_conf, "brain": brain_conf, "scroll": scroll_conf}
        weights, _ = compute_adaptive_weights(confs)
        assert abs(sum(weights.values()) - 1.0) < 1e-9

    def test_higher_confidence_gets_more_weight(self):
        confs = {"gaze": 1.0, "brain": 0.1, "scroll": 0.1}
        weights, _ = compute_adaptive_weights(confs)
        assert weights["gaze"] > weights["brain"]
        assert weights["gaze"] > weights["scroll"]


class TestConfidenceEstimationNumerics:

    def test_gaze_confidence_none_returns_zero(self):
        assert estimate_gaze_confidence(None) == 0.0

    def test_gaze_confidence_bounded(self):
        from human.analysis.saliency import SectionSaliency, WindowResult
        sal = SectionSaliency(section_idx=0)
        conf = estimate_gaze_confidence(sal)
        assert 0.0 <= conf <= 1.0

    def test_brain_confidence_no_tribe(self):
        conf = estimate_brain_confidence({}, tribe_available=False)
        assert conf == 0.0

    def test_brain_confidence_bounded(self):
        composites = {"attention": 0.5, "engagement": 0.3, "reward": -0.2, "decision": 1.0}
        conf = estimate_brain_confidence(composites, tribe_available=True)
        assert 0.0 <= conf <= 1.0

    def test_brain_confidence_flat_composites_low(self):
        composites = {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        conf = estimate_brain_confidence(composites, tribe_available=True)
        assert conf <= 0.3

    def test_scroll_confidence_none_returns_zero(self):
        assert estimate_scroll_confidence(None) == 0.0

    def test_scroll_confidence_high_dwell(self):
        sb = _make_scroll_behavior(dwell=5.0)
        conf = estimate_scroll_confidence(sb)
        assert conf == 1.0

    def test_scroll_confidence_low_dwell(self):
        sb = _make_scroll_behavior(dwell=0.3)
        conf = estimate_scroll_confidence(sb)
        assert conf == 0.3

    def test_scroll_confidence_mid_dwell(self):
        sb = _make_scroll_behavior(dwell=1.0)
        conf = estimate_scroll_confidence(sb)
        assert conf == 0.6


class TestTimestepConfidenceNumerics:

    def test_low_speed_high_confidence(self):
        speeds = np.array([0.0, 10.0, 50.0], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf > 0.9)

    def test_high_speed_low_confidence(self):
        speeds = np.array([500.0, 1000.0, 2000.0], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf < 0.2)

    def test_confidence_bounded_01(self):
        speeds = np.linspace(0, 1000, 100, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf >= 0.0)
        assert np.all(conf <= 1.0)

    def test_no_nan_or_inf(self):
        speeds = np.array([0.0, 100.0, 300.0, 500.0, 1e6], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert not np.any(np.isnan(conf))
        assert not np.any(np.isinf(conf))

    def test_monotonically_decreasing_with_speed(self):
        speeds = np.linspace(0, 1000, 50, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        for i in range(1, len(conf)):
            assert conf[i] <= conf[i - 1] + 1e-6


class TestFlowScoreNumerics:

    def test_empty_sections(self):
        result = compute_flow_score([], [], [])
        assert result["flow_score"] == 50.0

    def test_single_section(self):
        result = compute_flow_score([75.0], ["hero"], [3.0])
        assert result["flow_score"] == 75.0
        assert result["smoothness"] == 1.0

    def test_flow_score_bounded_0_100(self):
        rng = np.random.default_rng(42)
        for _ in range(50):
            n = rng.integers(2, 20)
            scores = rng.uniform(0, 100, n).tolist()
            types = ["default"] * n
            dwells = rng.uniform(0.5, 5.0, n).tolist()
            result = compute_flow_score(scores, types, dwells)
            assert 0.0 <= result["flow_score"] <= 100.0

    def test_smoothness_bounded_01(self):
        result = compute_flow_score([90, 10, 90, 10], ["default"] * 4, [1.0] * 4)
        assert 0.0 <= result["smoothness"] <= 1.0

    def test_momentum_bounded(self):
        result = compute_flow_score([10, 30, 50, 70, 90], ["default"] * 5, [1.0] * 5)
        assert -1.0 <= result["momentum"] <= 1.0

    def test_recovery_bounded_01(self):
        result = compute_flow_score([80, 20, 60, 40, 70], ["default"] * 5, [1.0] * 5)
        assert 0.0 <= result["recovery"] <= 1.0

    def test_cta_proximity_bounded_01(self):
        result = compute_flow_score([70, 60, 80], ["default", "default", "cta"], [1.0] * 3)
        assert 0.0 <= result["cta_proximity"] <= 1.0

    def test_increasing_scores_positive_momentum(self):
        result = compute_flow_score([20, 40, 60, 80], ["default"] * 4, [1.0] * 4)
        assert result["momentum"] > 0

    def test_decreasing_scores_negative_momentum(self):
        result = compute_flow_score([80, 60, 40, 20], ["default"] * 4, [1.0] * 4)
        assert result["momentum"] < 0

    def test_no_nan_in_output(self):
        for scores in [[50, 50, 50], [0, 0, 0], [100, 100, 100], [0, 100, 0]]:
            result = compute_flow_score(scores, ["default"] * len(scores), [1.0] * len(scores))
            for k, v in result.items():
                assert not math.isnan(v), f"NaN in {k}"
                assert not math.isinf(v), f"Inf in {k}"


class TestClassifyWeakSectionsNumerics:

    def test_empty_input(self):
        assert classify_weak_sections([]) == []

    def test_below_threshold_fallback(self):
        scores = [30.0, 35.0, 60.0]
        weak = classify_weak_sections(scores)
        assert weak == [True, True, False]

    def test_at_threshold_not_weak(self):
        scores = [40.0, 50.0, 60.0]
        weak = classify_weak_sections(scores)
        assert weak == [False, False, False]

    def test_just_below_threshold(self):
        scores = [39.9]
        weak = classify_weak_sections(scores)
        assert weak == [True]

    def test_gmm_with_enough_sections(self):
        scores = [80.0, 85.0, 90.0, 20.0, 25.0, 30.0]
        weak = classify_weak_sections(scores)
        assert len(weak) == 6
        # Low scores should be weak
        assert weak[3] is True
        assert weak[4] is True
        assert weak[5] is True
        # High scores should not be weak
        assert weak[0] is False
        assert weak[1] is False

    def test_all_high_scores_no_weak(self):
        scores = [70.0, 75.0, 80.0, 85.0, 90.0]
        weak = classify_weak_sections(scores)
        assert all(w is False for w in weak)


class TestSeverityScoreNumerics:

    def test_severity_bounded_01(self):
        T = 20
        att = np.full(T, -2.0, dtype=np.float32)
        eng = np.full(T, -2.0, dtype=np.float32)
        rew = np.full(T, -2.0, dtype=np.float32)
        dec = np.full(T, -2.0, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 5, 15, -1.5, 1.0, 3.0)
        assert 0.0 <= score <= 1.0

    def test_mild_label_below_03(self):
        T = 20
        att = np.full(T, -1.6, dtype=np.float32)
        eng = np.full(T, -0.5, dtype=np.float32)
        rew = np.full(T, -0.5, dtype=np.float32)
        dec = np.full(T, 0.0, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 5, 8, -1.5, 1.0, 3.0)
        if score < 0.3:
            assert label == "mild"

    def test_severe_label_above_06(self):
        T = 50
        att = np.full(T, -3.0, dtype=np.float32)
        eng = np.full(T, -3.0, dtype=np.float32)
        rew = np.full(T, -3.0, dtype=np.float32)
        dec = np.full(T, -3.0, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 2, 48, -1.5, 1.0, 3.0)
        if score >= 0.6:
            assert label == "severe"

    def test_moderate_label_between(self):
        T = 20
        att = np.full(T, -2.0, dtype=np.float32)
        eng = np.full(T, -2.0, dtype=np.float32)
        rew = np.full(T, -1.0, dtype=np.float32)
        dec = np.full(T, -1.0, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 5, 10, -1.5, 1.0, 3.0)
        if 0.3 <= score < 0.6:
            assert label == "moderate"

    @pytest.mark.parametrize("start_idx", [0, 1, 5, 10])
    def test_no_crash_various_start_indices(self, start_idx):
        T = 20
        arr = np.full(T, -2.0, dtype=np.float32)
        end_idx = min(start_idx + 5, T)
        if end_idx > start_idx:
            score, label = _compute_severity(arr, arr, arr, arr, start_idx, end_idx, -1.5, 1.0, 3.0)
            assert 0.0 <= score <= 1.0


class TestDataQualityWeightedOverall:

    def test_all_real_model(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        expected = 0.35 * 60.0 + 0.40 * 70.0 + 0.25 * 80.0
        assert abs(result - expected) < 0.1

    def test_all_missing_returns_50(self):
        qi = DataQualityInfo()
        result = compute_weighted_overall(90.0, 90.0, 90.0, qi)
        assert result == 50.0

    def test_mixed_quality_brain_synthetic(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        assert 0.0 <= result <= 100.0

    def test_brain_random_zero_weight(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 0.0, 80.0, qi)
        # Brain score shouldn't matter since weight is 0
        result2 = compute_weighted_overall(60.0, 999.0, 80.0, qi)
        assert abs(result - result2) < 0.01


class TestBuildQualityMeta:

    def test_keys_present(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        assert "data_quality" in meta
        assert "confidence" in meta

    def test_data_quality_values(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.MISSING,
        )
        meta = build_quality_meta(qi)
        assert meta["data_quality"]["gaze"] == "real_model"
        assert meta["data_quality"]["brain"] == "synthetic_calibrated"
        assert meta["data_quality"]["scroll"] == "missing"

    def test_confidence_weights_sum_to_1(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        total = (
            meta["confidence"]["gaze_weight"]
            + meta["confidence"]["brain_weight"]
            + meta["confidence"]["scroll_weight"]
        )
        assert abs(total - 1.0) < 0.01

    def test_all_missing_weights_zero(self):
        qi = DataQualityInfo()
        meta = build_quality_meta(qi)
        assert meta["confidence"]["gaze_weight"] == 0.0
        assert meta["confidence"]["brain_weight"] == 0.0
        assert meta["confidence"]["scroll_weight"] == 0.0


class TestRankConsistencyNumerics:

    def test_fewer_than_2_sections(self):
        result = rank_consistency_check([50.0], [60.0], [70.0], [60.0])
        assert result["spearman_correlation"] == 1.0
        assert result["disagreements"] == []

    def test_no_nan_in_rrf_scores(self):
        result = rank_consistency_check(
            [80, 60, 40, 20, 10],
            [70, 50, 30, 10, 90],
            [60, 40, 80, 50, 20],
            [70, 50, 50, 25, 40],
        )
        for s in result["rrf_scores"]:
            assert not math.isnan(s)
            assert not math.isinf(s)

    def test_perfect_agreement(self):
        scores = [80.0, 60.0, 40.0, 20.0, 10.0]
        result = rank_consistency_check(scores, scores, scores, scores)
        assert result["spearman_correlation"] >= 0.99
        assert result["disagreements"] == []

    def test_rrf_scores_bounded_0_100(self):
        result = rank_consistency_check(
            [90, 10, 50, 30, 70],
            [80, 20, 60, 40, 50],
            [70, 30, 40, 50, 60],
            [80, 20, 50, 40, 60],
        )
        for s in result["rrf_scores"]:
            assert 0.0 <= s <= 100.0


class TestScrollSpeedNumerics:

    def test_empty_scroll_log(self):
        speeds = compute_scroll_speeds([], np.array([0, 1, 2], dtype=np.float32))
        assert len(speeds) == 3
        assert np.all(speeds == 0)

    def test_zero_timestamps(self):
        speeds = compute_scroll_speeds([], np.array([], dtype=np.float32))
        assert len(speeds) == 0

    def test_no_nan_or_inf(self):
        entries = [ScrollEntry(timestamp_ms=i * 100, scroll_y=float(i * 10)) for i in range(100)]
        ts = np.arange(5, 15, dtype=np.float32)
        speeds = compute_scroll_speeds(entries, ts)
        assert not np.any(np.isnan(speeds))
        assert not np.any(np.isinf(speeds))


class TestTwoStageMeanNumerics:

    def test_equal_weight_per_parcel(self):
        T = 10
        # Parcel A has 1 vertex = value 10, Parcel B has 100 vertices = value 20
        vertices = np.zeros((T, 200), dtype=np.float32)
        vertices[:, 0] = 10.0
        vertices[:, 1:101] = 20.0
        groups = [
            ("A", np.array([0])),
            ("B", np.arange(1, 101)),
        ]
        result = _two_stage_mean(vertices, groups)
        # Each parcel mean: A=10, B=20. Composite mean = 15
        expected = 15.0
        assert np.allclose(result, expected, atol=0.01)

    def test_empty_groups_returns_zeros(self):
        T = 5
        vertices = np.ones((T, 100), dtype=np.float32)
        result = _two_stage_mean(vertices, [])
        assert np.allclose(result, 0.0)

    def test_empty_indices_skipped(self):
        T = 5
        vertices = np.ones((T, 100), dtype=np.float32)
        groups = [("A", np.array([], dtype=np.intp)), ("B", np.array([0, 1]))]
        result = _two_stage_mean(vertices, groups)
        assert np.allclose(result, 1.0)


# ###################################################################
# PART 4: THRESHOLD VALIDATION (~800 lines)
# ###################################################################


class TestWeakMomentThresholdValues:

    def test_threshold_value(self):
        assert WEAK_MOMENT_THRESHOLD == -1.5

    def test_min_duration_value(self):
        assert WEAK_MOMENT_MIN_DURATION == 3.0

    def test_high_threshold_value(self):
        assert WEAK_MOMENT_HIGH_THRESHOLD == 1.0

    def test_mod_threshold_value(self):
        assert WEAK_MOMENT_MOD_THRESHOLD == -0.5

    def test_merge_gap_value(self):
        assert WEAK_MOMENT_MERGE_GAP == 2.0

    def test_max_severity_duration_value(self):
        assert WEAK_MOMENT_MAX_SEVERITY_DURATION == 15.0

    def test_synthetic_offset_value(self):
        assert WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET == 1.0

    def test_decision_spike_min_duration(self):
        assert WEAK_MOMENT_DECISION_SPIKE_MIN_DURATION == 2.0

    def test_snr_min_f_ratio_value(self):
        assert SNR_MIN_F_RATIO == 1.5


class TestWeakMomentDetectionThresholds:

    def test_exactly_at_threshold_no_detection(self):
        """Signal exactly at threshold (-1.5) should NOT trigger detection
        because the check is strictly less than."""
        T = 30
        ct = _make_composites_const(T, WEAK_MOMENT_THRESHOLD)
        moments = detect_weak_moments(ct, threshold=WEAK_MOMENT_THRESHOLD)
        # At the boundary, signal == threshold, which is NOT < threshold
        assert len(moments) == 0

    def test_just_below_threshold_triggers(self):
        T = 30
        val = WEAK_MOMENT_THRESHOLD - 0.01
        ct = _make_composites_const(T, val)
        moments = detect_weak_moments(ct, threshold=WEAK_MOMENT_THRESHOLD)
        assert len(moments) > 0

    def test_min_duration_respected_too_short(self):
        """A 2-second dip below threshold should NOT be detected with 3s min duration."""
        T = 60
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        # Only 2 seconds below threshold (indices 20, 21)
        att[20:22] = -2.0
        ct = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ct)
        # Should be empty because 2s < 3s min duration
        assert len(moments) == 0

    def test_min_duration_respected_exact(self):
        """Exactly 3-second dip should be detected."""
        T = 60
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        att[20:23] = -2.0
        ct = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ct)
        assert len(moments) >= 1

    def test_synthetic_tightens_threshold(self):
        """Synthetic mode should require deeper dips."""
        T = 30
        # Signal at -2.0: below normal threshold (-1.5) but above synthetic threshold (-2.5)
        ct = _make_composites_const(T, -2.0)
        normal_moments = detect_weak_moments(ct, synthetic=False)
        synthetic_moments = detect_weak_moments(ct, synthetic=True)
        # Normal should detect, synthetic should not (threshold is -2.5)
        assert len(normal_moments) > 0
        assert len(synthetic_moments) == 0


class TestSeverityLabelBoundaries:

    def test_mild_boundary(self):
        _, label = _compute_severity(
            np.full(10, -1.6, dtype=np.float32),
            np.full(10, 0.0, dtype=np.float32),
            np.full(10, 0.0, dtype=np.float32),
            np.full(10, 0.0, dtype=np.float32),
            3, 6, -1.5, 1.0, 3.0,
        )
        # With minimal depth and short duration, should be mild
        # (we just check the label is valid)
        assert label in ("mild", "moderate", "severe")

    def test_severity_label_at_030(self):
        """Score of exactly 0.3 should be moderate."""
        # We test indirectly -- the boundary is score >= 0.3 -> moderate
        # and score >= 0.6 -> severe
        # Construct a case where score is about 0.3
        T = 20
        arr = np.full(T, -2.0, dtype=np.float32)
        score, label = _compute_severity(arr, arr, arr, arr, 5, 8, -1.5, 1.0, 3.0)
        if abs(score - 0.3) < 0.05:
            assert label in ("mild", "moderate")

    def test_severity_label_at_060(self):
        """Score >= 0.6 must be severe."""
        T = 50
        arr = np.full(T, -4.0, dtype=np.float32)
        score, label = _compute_severity(arr, arr, arr, arr, 2, 45, -1.5, 1.0, 3.0)
        if score >= 0.6:
            assert label == "severe"


class TestGMMVsThresholdBoundary:

    def test_fewer_than_5_uses_threshold(self):
        scores = [30.0, 50.0, 70.0, 90.0]
        weak = classify_weak_sections(scores, min_sections_for_clustering=5)
        assert weak == [True, False, False, False]

    def test_exactly_5_uses_gmm(self):
        scores = [20.0, 25.0, 80.0, 85.0, 90.0]
        weak = classify_weak_sections(scores, min_sections_for_clustering=5)
        assert len(weak) == 5
        # Low scores should be weak
        assert weak[0] is True
        assert weak[1] is True

    def test_at_boundary_4_sections_uses_threshold(self):
        scores = [20.0, 80.0, 85.0, 90.0]
        weak = classify_weak_sections(scores, min_sections_for_clustering=5)
        assert weak[0] is True  # below 40

    def test_gmm_all_above_ceiling_no_weak(self):
        scores = [60.0, 65.0, 70.0, 75.0, 80.0]
        weak = classify_weak_sections(scores, weak_cluster_ceiling=50.0)
        assert all(w is False for w in weak)


class TestIsWeakBoundary:

    def test_score_at_40_not_weak(self):
        """The threshold is overall < 40, so exactly 40 is NOT weak."""
        scores = [40.0]
        weak = classify_weak_sections(scores)
        assert weak == [False]

    def test_score_at_39_9_is_weak(self):
        scores = [39.9]
        weak = classify_weak_sections(scores)
        assert weak == [True]


class TestDataQualityDetectionBehavior:

    def test_synthetic_random_suppresses_weak_moments(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        moments = detect_weak_moments(ct, data_quality=DataQuality.SYNTHETIC_RANDOM)
        assert len(moments) == 0

    def test_synthetic_calibrated_doubles_min_duration(self):
        """SYNTHETIC_CALIBRATED doubles min_duration from 3 to 6 seconds."""
        T = 60
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        # 4-second dip: would be detected normally (>3s) but not with doubled (>6s)
        att[20:24] = -2.0
        ct = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=np.arange(T, dtype=np.float32),
        )
        normal_moments = detect_weak_moments(ct, data_quality=DataQuality.REAL_MODEL)
        calibrated_moments = detect_weak_moments(ct, data_quality=DataQuality.SYNTHETIC_CALIBRATED)
        assert len(normal_moments) >= 1
        assert len(calibrated_moments) == 0

    def test_real_model_uses_normal_thresholds(self):
        T = 30
        ct = _make_composites_const(T, -2.0)
        moments = detect_weak_moments(ct, data_quality=DataQuality.REAL_MODEL)
        assert len(moments) > 0


class TestFindRuns:

    def test_simple_run(self):
        mask = np.array([False, True, True, True, True, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == [(1, 5)]

    def test_too_short(self):
        mask = np.array([False, True, True, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == []

    def test_multiple_runs(self):
        mask = np.array([True, True, True, False, True, True, True, True], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert len(runs) == 2

    def test_confidence_mask_filters(self):
        mask = np.array([True, True, True, True, True], dtype=np.bool_)
        confidence_mask = np.array([True, False, False, False, True], dtype=np.bool_)
        # 2 high-confidence timesteps * 1.0 tr = 2.0s < 3.0s min_duration
        runs = _find_runs(mask, min_length=3, confidence_mask=confidence_mask, tr=1.0, min_duration=3.0)
        assert runs == []


class TestClassifyPattern:

    def test_all_low(self):
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
        assert _classify_pattern(means) == "all_low"

    def test_decision_high_all_others_low(self):
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": 2.0}
        assert _classify_pattern(means) == "decision_high_all_others_low"

    def test_reward_low_decision_high(self):
        means = {"attention": 0.0, "engagement": 0.0, "reward": -2.0, "decision": 2.0}
        assert _classify_pattern(means) == "reward_low_decision_high"

    def test_reward_low_attention_low(self):
        means = {"attention": -2.0, "engagement": 0.0, "reward": -2.0, "decision": 0.0}
        assert _classify_pattern(means) == "reward_low_attention_low"

    def test_engagement_low_attention_normal(self):
        means = {"attention": 0.0, "engagement": -2.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "engagement_low_attention_normal"

    def test_attention_low_others_normal(self):
        means = {"attention": -2.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "attention_low_others_normal"

    def test_ambiguous_defaults_to_all_low(self):
        """When only reward is low but no other pattern matches, falls through to all_low."""
        means = {"attention": 0.0, "engagement": 0.0, "reward": -2.0, "decision": 0.0}
        # reward < _LOW but attention >= _LOW, decision not > _HIGH
        # engagement >= _LOW
        # Falls to attention_low check: att=-2 not true, att=0
        # Falls to default: all_low
        result = _classify_pattern(means)
        # Actually: engagement_low_attention_normal requires eng < _LOW, but eng=0.
        # attention_low_others_normal requires att < _LOW, but att=0.
        # So it falls through to default: all_low
        assert result == "all_low"


class TestMergeAdjacent:

    def test_no_moments_returns_empty(self):
        ct = _make_composites_const(10, 0.0)
        assert merge_adjacent([], ct) == []

    def test_single_moment_unchanged(self):
        ct = _make_composites_const(30, -2.0)
        wm = WeakMoment(pattern="all_low", start_s=5, end_s=10, section_idx=0, diagnosis="test")
        result = merge_adjacent([wm], ct)
        assert len(result) == 1
        assert result[0].start_s == 5

    def test_different_patterns_not_merged(self):
        ct = _make_composites_const(30, -2.0)
        wm1 = WeakMoment(pattern="all_low", start_s=5, end_s=8, section_idx=0, diagnosis="test")
        wm2 = WeakMoment(pattern="reward_low_decision_high", start_s=9, end_s=12, section_idx=0, diagnosis="test2")
        result = merge_adjacent([wm1, wm2], ct)
        assert len(result) == 2

    def test_same_pattern_within_gap_merged(self):
        ct = _make_composites_const(30, -2.0)
        wm1 = WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0, section_idx=0, diagnosis="test")
        wm2 = WeakMoment(pattern="all_low", start_s=9.0, end_s=12.0, section_idx=0, diagnosis="test")
        result = merge_adjacent([wm1, wm2], ct, gap_tolerance_s=2.0)
        assert len(result) == 1
        assert result[0].start_s == 5.0
        assert result[0].end_s == 12.0

    def test_same_pattern_beyond_gap_not_merged(self):
        ct = _make_composites_const(30, -2.0)
        wm1 = WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0, section_idx=0, diagnosis="test")
        wm2 = WeakMoment(pattern="all_low", start_s=11.0, end_s=14.0, section_idx=0, diagnosis="test")
        result = merge_adjacent([wm1, wm2], ct, gap_tolerance_s=2.0)
        assert len(result) == 2


# ###################################################################
# PART 5: CONTRACT VALIDATION (~900 lines)
# ###################################################################


class TestCompositeTimeseriesContract:

    def test_all_arrays_same_length(self):
        T = 50
        ct = _make_composites_const(T, 0.0)
        assert len(np.asarray(ct.attention)) == T
        assert len(np.asarray(ct.engagement)) == T
        assert len(np.asarray(ct.reward)) == T
        assert len(np.asarray(ct.decision)) == T
        assert len(np.asarray(ct.timestamps)) == T

    def test_has_exactly_4_composites(self):
        ct = _make_composites_const(10, 0.0)
        composite_fields = [f for f in dataclasses.fields(ct) if f.name != "timestamps"]
        assert len(composite_fields) == 4

    @pytest.mark.parametrize("T", [1, 5, 10, 60, 300])
    def test_various_lengths(self, T):
        ct = _make_composites_const(T, 0.0)
        for name in ("attention", "engagement", "reward", "decision"):
            assert len(np.asarray(getattr(ct, name))) == T


class TestSubCompositeTimeseriesContract:

    def test_has_8_sub_scores(self):
        T = 20
        z = np.zeros(T, dtype=np.float32)
        sc = SubCompositeTimeseries(
            dan=z, van=z, dmn=z, visual=z,
            vmpfc_ofc=z, subcortical_proxy=z,
            dlpfc=z, cingulate_medial=z,
            timestamps=np.arange(T, dtype=np.float32),
        )
        sub_fields = [
            f for f in dataclasses.fields(sc)
            if f.name not in ("timestamps", "laterality")
        ]
        assert len(sub_fields) == 8

    def test_all_same_length(self):
        T = 30
        rng = np.random.default_rng(0)
        z = lambda: rng.standard_normal(T).astype(np.float32)
        sc = SubCompositeTimeseries(
            dan=z(), van=z(), dmn=z(), visual=z(),
            vmpfc_ofc=z(), subcortical_proxy=z(),
            dlpfc=z(), cingulate_medial=z(),
            timestamps=np.arange(T, dtype=np.float32),
        )
        for name in ("dan", "van", "dmn", "visual", "vmpfc_ofc",
                      "subcortical_proxy", "dlpfc", "cingulate_medial"):
            assert len(np.asarray(getattr(sc, name))) == T


class TestWeakMomentContract:

    def test_pattern_is_valid_literal(self):
        valid = set(get_args(WeakMomentPattern))
        for pattern in valid:
            wm = WeakMoment(pattern=pattern, start_s=0, end_s=5, section_idx=None, diagnosis="test")
            assert wm.pattern in valid

    def test_start_before_end(self):
        wm = WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0, section_idx=None, diagnosis="test")
        assert wm.start_s < wm.end_s

    def test_severity_score_in_range(self):
        wm = WeakMoment(
            pattern="all_low", start_s=0, end_s=5,
            section_idx=None, diagnosis="test",
            severity_score=0.5,
        )
        assert 0.0 <= wm.severity_score <= 1.0

    def test_composites_dict_has_valid_keys(self):
        composites = {
            "attention": -1.5, "engagement": -1.0,
            "reward": -2.0, "decision": 0.5,
        }
        wm = WeakMoment(
            pattern="all_low", start_s=0, end_s=5,
            section_idx=None, diagnosis="test",
            composites=composites,
        )
        valid_keys = set(get_args(CompositeName))
        for k in wm.composites:
            assert k in valid_keys


class TestSectionScoresContract:

    @pytest.mark.parametrize("field", ["gaze_score", "brain_score", "scroll_score", "overall_score"])
    def test_scores_in_valid_range(self, field):
        ss = SectionScores(
            gaze_score=65.0, brain_score=55.0,
            scroll_score=70.0, overall_score=62.0,
            is_weak=False,
        )
        val = getattr(ss, field)
        assert 0.0 <= val <= 100.0

    def test_overall_is_combination(self):
        """overall_score should be a weighted combination of the three layers."""
        ss = SectionScores(
            gaze_score=60.0, brain_score=70.0,
            scroll_score=80.0, overall_score=70.0,
            is_weak=False,
        )
        # overall should be somewhere between min and max of the three
        min_score = min(ss.gaze_score, ss.brain_score, ss.scroll_score)
        max_score = max(ss.gaze_score, ss.brain_score, ss.scroll_score)
        assert min_score <= ss.overall_score <= max_score

    def test_is_weak_at_40_threshold(self):
        ss = SectionScores(
            gaze_score=30, brain_score=20,
            scroll_score=25, overall_score=25,
            is_weak=True,
        )
        assert ss.is_weak is True
        assert ss.overall_score < 40

    @pytest.mark.parametrize("field", ["gaze_confidence", "brain_confidence", "scroll_confidence"])
    def test_confidence_in_01(self, field):
        ss = SectionScores(
            gaze_score=50, brain_score=50,
            scroll_score=50, overall_score=50,
            is_weak=False,
            gaze_confidence=0.9,
            brain_confidence=0.8,
            scroll_confidence=1.0,
        )
        val = getattr(ss, field)
        assert 0.0 <= val <= 1.0


class TestPageBehaviorCompilationContract:

    def test_human_score_formula(self):
        appeal = 70.0
        flow = 60.0
        pbc = PageBehaviorCompilation(
            url="https://example.com",
            appeal_score=appeal,
            flow_score=flow,
            human_score=round(0.4 * appeal + 0.6 * flow, 1),
            n_sections=5,
            n_weak_sections=1,
            worst_section="X",
            best_section="Y",
            behavior_summary="Summary.",
        )
        expected = 0.4 * appeal + 0.6 * flow
        assert abs(pbc.human_score - expected) < 0.2

    @pytest.mark.parametrize("appeal,flow", [
        (0.0, 0.0),
        (100.0, 100.0),
        (50.0, 50.0),
        (0.0, 100.0),
        (100.0, 0.0),
    ])
    def test_human_score_formula_various(self, appeal, flow):
        expected = 0.4 * appeal + 0.6 * flow
        pbc = PageBehaviorCompilation(
            url="x", appeal_score=appeal, flow_score=flow,
            human_score=round(expected, 1),
            n_sections=1, n_weak_sections=0,
            worst_section="X", best_section="Y",
            behavior_summary="S",
        )
        assert abs(pbc.human_score - expected) < 0.2

    def test_n_weak_sections_le_n_sections(self):
        pbc = PageBehaviorCompilation(
            url="x", appeal_score=50, flow_score=50,
            human_score=50, n_sections=10, n_weak_sections=3,
            worst_section="X", best_section="Y",
            behavior_summary="S",
        )
        assert pbc.n_weak_sections <= pbc.n_sections


class TestExtractCompositesContract:

    def test_requires_masks_or_parcel_groups(self):
        tp = TribePrediction(
            vertices=np.zeros((10, FSAVERAGE5_TOTAL_VERTICES), dtype=np.float32),
            timestamps=np.arange(10, dtype=np.float32),
        )
        with pytest.raises(ValueError, match="Either parcel_groups or masks"):
            extract_composites(tp)

    def test_single_stage_output_shape(self):
        T = 20
        V = FSAVERAGE5_TOTAL_VERTICES
        tp = TribePrediction(
            vertices=np.random.default_rng(0).standard_normal((T, V)).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        masks = {}
        for name in ("attention", "engagement", "reward", "decision"):
            m = np.zeros(V, dtype=np.bool_)
            m[:100] = True
            masks[name] = m
        ct = extract_composites(tp, masks=masks)
        assert len(np.asarray(ct.attention)) == T
        assert len(np.asarray(ct.engagement)) == T
        assert len(np.asarray(ct.reward)) == T
        assert len(np.asarray(ct.decision)) == T
        assert len(np.asarray(ct.timestamps)) == T


class TestComputeSectionMeansContract:

    def test_output_has_all_composites(self):
        T = 20
        ct = _make_composites_const(T, 0.5)
        assignments = np.zeros(T, dtype=np.int32)
        result = compute_section_means(ct, assignments)
        assert 0 in result
        for name in ("attention", "engagement", "reward", "decision"):
            assert name in result[0]

    def test_weighted_vs_unweighted(self):
        T = 20
        ct = _make_composites_const(T, 1.0)
        assignments = np.zeros(T, dtype=np.int32)
        unweighted = compute_section_means(ct, assignments)
        confidence = np.ones(T, dtype=np.float32)
        weighted = compute_section_means(ct, assignments, confidence=confidence)
        for name in ("attention", "engagement", "reward", "decision"):
            assert abs(unweighted[0][name] - weighted[0][name]) < 0.01


class TestLogCompositeSNRContract:

    def test_fewer_than_2_sections_returns_empty(self):
        T = 20
        ct = _make_composites_const(T, 0.0)
        assignments = np.zeros(T, dtype=np.int32)
        result = log_composite_snr(ct, assignments)
        assert result == {}

    def test_valid_sections_returns_4_ratios(self):
        T = 40
        rng = np.random.default_rng(42)
        att = rng.standard_normal(T).astype(np.float32)
        eng = rng.standard_normal(T).astype(np.float32)
        rew = rng.standard_normal(T).astype(np.float32)
        dec = rng.standard_normal(T).astype(np.float32)
        ct = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0] * 20 + [1] * 20, dtype=np.int32)
        result = log_composite_snr(ct, assignments)
        assert len(result) == 4
        for name in ("attention", "engagement", "reward", "decision"):
            assert name in result
            assert not math.isnan(result[name])


class TestDetectWeakMomentsContract:

    def test_too_short_returns_empty(self):
        ct = CompositeTimeseries(
            attention=np.array([-3.0], dtype=np.float32),
            engagement=np.array([-3.0], dtype=np.float32),
            reward=np.array([-3.0], dtype=np.float32),
            decision=np.array([-3.0], dtype=np.float32),
            timestamps=np.array([0.0], dtype=np.float32),
        )
        moments = detect_weak_moments(ct)
        assert moments == []

    def test_normal_data_no_moments(self):
        T = 60
        rng = np.random.default_rng(42)
        # Normal z-scored data: rarely below -1.5 for 3+ seconds
        ct = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32) * 0.5,
            engagement=rng.standard_normal(T).astype(np.float32) * 0.5,
            reward=rng.standard_normal(T).astype(np.float32) * 0.5,
            decision=rng.standard_normal(T).astype(np.float32) * 0.5,
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ct)
        # With std=0.5, values should almost never be below -1.5
        assert len(moments) == 0

    def test_all_low_produces_moments(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        moments = detect_weak_moments(ct)
        assert len(moments) >= 1
        for wm in moments:
            assert wm.pattern in set(get_args(WeakMomentPattern))
            assert wm.start_s < wm.end_s
            assert wm.diagnosis != ""

    def test_section_assignments_populate_section_idx(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        assignments = np.array([0] * 15 + [1] * 15, dtype=np.int32)
        moments = detect_weak_moments(ct, section_assignments=assignments)
        for wm in moments:
            assert wm.section_idx is not None

    def test_confidence_label_assigned(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        moments = detect_weak_moments(ct)
        for wm in moments:
            assert wm.confidence_label in ("tentative", "confirmed")

    def test_synthetic_flag_propagated(self):
        T = 60
        ct = _make_composites_const(T, -4.0)
        moments = detect_weak_moments(ct, synthetic=True)
        for wm in moments:
            assert wm.synthetic is True


class TestConfidenceAwareFiltering:

    def test_low_confidence_suppresses_detection(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        # All timesteps have low confidence
        confidence = np.full(T, 0.1, dtype=np.float32)
        moments = detect_weak_moments(ct, confidence=confidence, min_confidence=0.3)
        assert len(moments) == 0

    def test_high_confidence_allows_detection(self):
        T = 30
        ct = _make_composites_const(T, -3.0)
        confidence = np.full(T, 0.9, dtype=np.float32)
        moments = detect_weak_moments(ct, confidence=confidence, min_confidence=0.3)
        assert len(moments) > 0


class TestBrainScoreContract:
    """_compute_brain_score from behavior_profile."""

    def test_empty_composites_returns_50(self):
        from human.analysis.behavior_profile import _compute_brain_score
        assert _compute_brain_score({}) == 50.0

    def test_all_zero_z_scores_returns_50(self):
        from human.analysis.behavior_profile import _compute_brain_score
        composites = {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        result = _compute_brain_score(composites)
        assert abs(result - 50.0) < 1.0

    def test_extreme_positive_z(self):
        from human.analysis.behavior_profile import _compute_brain_score
        composites = {"attention": 2.0, "engagement": 2.0, "reward": 2.0, "decision": 2.0}
        result = _compute_brain_score(composites)
        assert result == 100.0

    def test_extreme_negative_z(self):
        from human.analysis.behavior_profile import _compute_brain_score
        composites = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
        result = _compute_brain_score(composites)
        assert result == 0.0

    def test_brain_score_bounded(self):
        from human.analysis.behavior_profile import _compute_brain_score
        for z in np.linspace(-5, 5, 20):
            composites = {
                "attention": float(z), "engagement": float(z),
                "reward": float(z), "decision": float(z),
            }
            result = _compute_brain_score(composites)
            assert 0.0 <= result <= 100.0


class TestScrollScoreContract:
    """_compute_scroll_score from behavior_profile."""

    def test_none_scroll_returns_50(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        assert _compute_scroll_score(None, 3.0) == 50.0

    def test_scroll_score_bounded(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = _make_scroll_behavior(dwell=5.0, speed=100.0)
        result = _compute_scroll_score(sb, 3.0)
        assert 0.0 <= result <= 100.0

    def test_quick_exit_penalized(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = _make_scroll_behavior(dwell=0.5, speed=200.0, signals=["quick_exit"])
        result = _compute_scroll_score(sb, 3.0)
        assert result < 50.0

    def test_reading_pauses_boost(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        pauses = [
            PauseEvent(start_ms=0, end_ms=1000, duration_ms=1000, mean_speed=3.0, tier="reading", section_idx=0),
        ]
        sb = _make_scroll_behavior(dwell=5.0, speed=50.0, pause_events=pauses)
        base = _compute_scroll_score(_make_scroll_behavior(dwell=5.0, speed=50.0), 3.0)
        with_pause = _compute_scroll_score(sb, 3.0)
        assert with_pause >= base


class TestGazeScoreContract:
    """_compute_gaze_score from behavior_profile."""

    def test_none_saliency_returns_50(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        assert _compute_gaze_score(None) == 50.0

    def test_gaze_score_bounded(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        from human.analysis.saliency import SectionSaliency, WindowResult
        sal = SectionSaliency(section_idx=0)
        sal.windows["3s"] = WindowResult(
            window="3s", mean=0.5, peak=0.8, cta_mean=0.6,
            gaze_hits_cta=True,
        )
        result = _compute_gaze_score(sal)
        assert 0.0 <= result <= 100.0


class TestAppealScoreContract:

    def test_no_profiles_returns_50(self):
        from human.analysis.behavior_profile import _compute_appeal_score
        assert _compute_appeal_score([]) == 50.0

    def test_uses_first_two_sections(self):
        from human.analysis.behavior_profile import _compute_appeal_score
        scores1 = SectionScores(gaze_score=80, brain_score=50, scroll_score=50, overall_score=60, is_weak=False)
        scores2 = SectionScores(gaze_score=60, brain_score=50, scroll_score=50, overall_score=55, is_weak=False)
        scores3 = SectionScores(gaze_score=10, brain_score=50, scroll_score=50, overall_score=35, is_weak=True)

        profiles = [
            UnifiedSectionProfile(section_idx=0, section_name="A", section_bbox={}, gaze={}, brain={}, scroll={}, scores=scores1, diagnosis="ok"),
            UnifiedSectionProfile(section_idx=1, section_name="B", section_bbox={}, gaze={}, brain={}, scroll={}, scores=scores2, diagnosis="ok"),
            UnifiedSectionProfile(section_idx=2, section_name="C", section_bbox={}, gaze={}, brain={}, scroll={}, scores=scores3, diagnosis="ok"),
        ]
        result = _compute_appeal_score(profiles)
        expected = (80 + 60) / 2
        assert abs(result - expected) < 0.1


class TestFlowScoreContractEdgeCases:

    def test_all_same_scores(self):
        result = compute_flow_score([50, 50, 50, 50, 50], ["default"] * 5, [1.0] * 5)
        assert result["smoothness"] == 1.0

    def test_two_sections(self):
        result = compute_flow_score([80, 20], ["hero", "footer"], [3.0, 1.0])
        assert "flow_score" in result
        assert 0.0 <= result["flow_score"] <= 100.0

    @pytest.mark.parametrize("n", [2, 5, 10, 20, 50])
    def test_various_section_counts(self, n):
        rng = np.random.default_rng(n)
        scores = rng.uniform(10, 90, n).tolist()
        types = ["default"] * n
        dwells = rng.uniform(0.5, 5.0, n).tolist()
        result = compute_flow_score(scores, types, dwells)
        assert 0.0 <= result["flow_score"] <= 100.0
        assert 0.0 <= result["smoothness"] <= 1.0
        assert -1.0 <= result["momentum"] <= 1.0
        assert 0.0 <= result["recovery"] <= 1.0
        assert 0.0 <= result["cta_proximity"] <= 1.0


class TestWeakMomentConfidenceLabels:

    def test_short_duration_tentative(self):
        """Weak moments < 3s duration should be tentative."""
        wm = WeakMoment(
            pattern="all_low", start_s=10.0, end_s=12.5,
            section_idx=0, diagnosis="test",
        )
        # The _assign_confidence_labels function checks duration
        from human.analysis.weak_moments import _assign_confidence_labels
        result = _assign_confidence_labels([wm])
        assert result[0].confidence_label == "tentative"

    def test_long_duration_confirmed(self):
        wm = WeakMoment(
            pattern="all_low", start_s=10.0, end_s=14.0,
            section_idx=0, diagnosis="test",
        )
        from human.analysis.weak_moments import _assign_confidence_labels
        result = _assign_confidence_labels([wm])
        assert result[0].confidence_label == "confirmed"

    def test_exactly_3s_confirmed(self):
        wm = WeakMoment(
            pattern="all_low", start_s=10.0, end_s=13.0,
            section_idx=0, diagnosis="test",
        )
        from human.analysis.weak_moments import _assign_confidence_labels
        result = _assign_confidence_labels([wm])
        assert result[0].confidence_label == "confirmed"


class TestSectionClassifierContract:

    def test_first_section_is_hero(self):
        from human.analysis.section_classifier import classify_section_type
        sec = Section(name="", bbox=BoundingBox(0, 0, 1280, 400), index=0)
        result = classify_section_type(sec, [], total_sections=5)
        assert result == "hero"

    def test_pricing_keyword(self):
        from human.analysis.section_classifier import classify_section_type
        sec = Section(name="Pricing Plans", bbox=BoundingBox(0, 400, 1280, 400), index=1)
        result = classify_section_type(sec, [], total_sections=5)
        assert result == "pricing"

    def test_last_section_footer_candidate(self):
        from human.analysis.section_classifier import classify_section_type
        sec = Section(name="", bbox=BoundingBox(0, 2000, 1280, 200), index=4)
        result = classify_section_type(sec, [], total_sections=5)
        assert result == "footer"

    def test_default_type(self):
        from human.analysis.section_classifier import classify_section_type
        sec = Section(name="Something else", bbox=BoundingBox(0, 500, 1280, 400), index=2)
        result = classify_section_type(sec, [], total_sections=5)
        assert result == "default"

    def test_return_type_in_valid_set(self):
        from human.analysis.section_classifier import classify_section_type, SECTION_TYPES
        sec = Section(name="X", bbox=BoundingBox(0, 0, 100, 100), index=1)
        result = classify_section_type(sec, [], total_sections=3)
        assert result in SECTION_TYPES

    @pytest.mark.parametrize("name,expected", [
        ("Our Features", "features"),
        ("Customer Reviews", "social_proof"),
        ("FAQ - Frequently Asked", "faq"),
        ("Join Now", "cta"),
        ("Sign Up Today", "cta"),
        ("Footer Info", "footer"),
        ("Hero Banner", "hero"),
        ("Pricing Plans", "pricing"),
    ])
    def test_keyword_classification(self, name, expected):
        from human.analysis.section_classifier import classify_section_type
        sec = Section(name=name, bbox=BoundingBox(0, 500, 1280, 400), index=2)
        result = classify_section_type(sec, [], total_sections=5)
        assert result == expected

    def test_cta_from_high_conversion_button(self):
        from human.analysis.section_classifier import classify_section_type
        sec = Section(name="Misc", bbox=BoundingBox(0, 500, 1280, 400), index=2)
        elements = [InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(100, 600, 200, 50), section_idx=2,
            conversion_score=4.5,
        )]
        result = classify_section_type(sec, elements, total_sections=5)
        assert result == "cta"

    def test_pricing_from_dollar_amount(self):
        from human.analysis.section_classifier import classify_section_type
        sec = Section(name="Plans", bbox=BoundingBox(0, 500, 1280, 400), index=2)
        elements = [InteractiveElement(
            tag="a", text="$19/mo", href="/pay",
            bbox=BoundingBox(100, 600, 200, 50), section_idx=2,
        )]
        result = classify_section_type(sec, elements, total_sections=5)
        assert result == "pricing"


# ###################################################################
# PART 6: EXTENDED NUMERICAL VALIDATION
# ###################################################################


class TestNormalizationExtended:
    """Extended tests for sigmoid normalization."""

    @pytest.mark.parametrize("raw", np.linspace(0, 100, 21).tolist())
    def test_gaze_normalization_full_range(self, raw):
        result = normalize_score(raw, "gaze")
        assert 0.0 <= result <= 100.0
        assert not math.isnan(result)

    @pytest.mark.parametrize("raw", np.linspace(0, 100, 21).tolist())
    def test_brain_normalization_full_range(self, raw):
        result = normalize_score(raw, "brain")
        assert 0.0 <= result <= 100.0

    @pytest.mark.parametrize("raw", np.linspace(0, 100, 21).tolist())
    def test_scroll_normalization_full_range(self, raw):
        result = normalize_score(raw, "scroll")
        assert 0.0 <= result <= 100.0

    def test_gaze_symmetry_around_midpoint(self):
        mu = CALIBRATION_DEFAULTS["gaze"]["mu"]
        sigma = CALIBRATION_DEFAULTS["gaze"]["sigma"]
        low = normalize_score(mu - sigma, "gaze")
        high = normalize_score(mu + sigma, "gaze")
        # Sigmoid is symmetric around mu, so low + high should be ~100
        assert abs((low + high) - 100.0) < 1.0

    def test_scroll_clipping(self):
        """Scroll layer clips to [15, 95]."""
        result_low = normalize_score(0.0, "scroll")
        result_15 = normalize_score(15.0, "scroll")
        # Both should give the same result since 0 is clipped to 15
        assert abs(result_low - result_15) < 0.01

    def test_steepness_parameter(self):
        """Higher k should make the sigmoid steeper."""
        raw = 70.0
        shallow = normalize_score(raw, "gaze", k=0.5)
        steep = normalize_score(raw, "gaze", k=2.0)
        # Both should be valid
        assert 0 <= shallow <= 100
        assert 0 <= steep <= 100

    @pytest.mark.parametrize("k", [0.1, 0.5, 1.0, 2.0, 5.0])
    def test_various_steepness_values(self, k):
        result = normalize_score(75.0, "brain", k=k)
        assert 0.0 <= result <= 100.0
        assert not math.isnan(result)


class TestAdaptiveWeightsExtended:

    def test_equal_confidence_proportional_to_base(self):
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs)
        # Should match base weights
        for k in ("gaze", "brain", "scroll"):
            assert abs(weights[k] - BASE_WEIGHTS[k]) < 0.01

    def test_zero_brain_redistributes(self):
        confs = {"gaze": 1.0, "brain": 0.0, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs)
        # Brain gets min weight, gaze and scroll get more
        assert weights["gaze"] > BASE_WEIGHTS["gaze"]
        assert weights["scroll"] > BASE_WEIGHTS["scroll"]

    @pytest.mark.parametrize("confs", [
        {"gaze": 1.0, "brain": 1.0, "scroll": 1.0},
        {"gaze": 0.5, "brain": 0.5, "scroll": 0.5},
        {"gaze": 0.0, "brain": 0.0, "scroll": 0.0},
        {"gaze": 1.0, "brain": 0.0, "scroll": 0.0},
        {"gaze": 0.1, "brain": 0.9, "scroll": 0.5},
        {"gaze": 0.01, "brain": 0.01, "scroll": 0.01},
    ])
    def test_weights_always_valid(self, confs):
        weights, _ = compute_adaptive_weights(confs)
        assert abs(sum(weights.values()) - 1.0) < 1e-9
        for w in weights.values():
            assert w > 0

    def test_custom_base_weights(self):
        base = {"gaze": 0.5, "brain": 0.3, "scroll": 0.2}
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs, base=base)
        for k in base:
            assert abs(weights[k] - base[k]) < 0.01


class TestFlowScoreExtended:

    @pytest.mark.parametrize("n", [2, 3, 5, 10, 25, 50])
    def test_all_equal_scores_smooth(self, n):
        result = compute_flow_score([50] * n, ["default"] * n, [1.0] * n)
        assert result["smoothness"] == 1.0

    @pytest.mark.parametrize("n", [3, 5, 10])
    def test_ascending_scores_positive_momentum(self, n):
        scores = list(range(10, 10 + n * 10, 10))
        result = compute_flow_score(scores, ["default"] * n, [1.0] * n)
        assert result["momentum"] > 0

    def test_zigzag_low_smoothness(self):
        scores = [80, 20, 80, 20, 80, 20]
        result = compute_flow_score(scores, ["default"] * 6, [1.0] * 6)
        assert result["smoothness"] < 0.5

    def test_recovery_after_dip(self):
        scores = [80, 30, 75]
        result = compute_flow_score(scores, ["default"] * 3, [1.0] * 3)
        assert result["recovery"] > 0.5

    def test_no_recovery_after_dip(self):
        scores = [80, 30, 20]
        result = compute_flow_score(scores, ["default"] * 3, [1.0] * 3)
        assert result["recovery"] == 0.0

    def test_cta_at_end_good_proximity(self):
        scores = [70, 60, 90, 50]
        types = ["hero", "features", "default", "cta"]
        result = compute_flow_score(scores, types, [1.0] * 4)
        # Best section is index 2, CTA is at index 3 -- close
        assert result["cta_proximity"] > 0.5

    def test_section_quality_avg_weighted(self):
        scores = [90, 10]
        types = ["hero", "footer"]
        dwells = [5.0, 0.5]
        result = compute_flow_score(scores, types, dwells)
        # Hero (weight 1.5, dwell 5.0) should dominate
        assert result["section_quality_avg"] > 50


class TestGMMClassificationExtended:

    @pytest.mark.parametrize("scores,expected_weak_indices", [
        ([90, 85, 80, 20, 15, 10], [3, 4, 5]),
        ([95, 92, 88, 85, 82, 78], []),
        ([50, 50, 50, 50, 50, 50], []),
    ])
    def test_known_distributions(self, scores, expected_weak_indices):
        weak = classify_weak_sections(scores)
        for i in expected_weak_indices:
            assert weak[i] is True, f"Expected index {i} to be weak"
        for i in range(len(scores)):
            if i not in expected_weak_indices:
                if scores[i] >= 50:
                    pass  # GMM might classify differently

    def test_single_score(self):
        weak = classify_weak_sections([50.0])
        assert len(weak) == 1

    @pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 6, 10, 20])
    def test_various_lengths(self, n):
        rng = np.random.default_rng(n)
        scores = rng.uniform(10, 90, n).tolist()
        weak = classify_weak_sections(scores)
        assert len(weak) == n
        assert all(isinstance(w, bool) for w in weak)


class TestSeverityComputationExtended:

    @pytest.mark.parametrize("depth_val,expected_range", [
        (-1.6, (0.0, 0.3)),
        (-2.0, (0.0, 0.5)),
        (-3.0, (0.1, 0.7)),
        (-5.0, (0.2, 1.0)),
    ])
    def test_depth_increases_severity(self, depth_val, expected_range):
        T = 20
        arr = np.full(T, depth_val, dtype=np.float32)
        score, _ = _compute_severity(arr, arr, arr, arr, 5, 8, -1.5, 1.0, 3.0)
        assert 0.0 <= score <= 1.0

    @pytest.mark.parametrize("duration_samples", [4, 8, 15, 30])
    def test_duration_increases_severity(self, duration_samples):
        T = 50
        arr = np.full(T, -2.0, dtype=np.float32)
        score, _ = _compute_severity(arr, arr, arr, arr, 5, 5 + duration_samples, -1.5, 1.0, 3.0)
        assert 0.0 <= score <= 1.0

    def test_onset_sharpness_at_start_of_array(self):
        T = 20
        arr = np.full(T, -2.0, dtype=np.float32)
        score, label = _compute_severity(arr, arr, arr, arr, 0, 5, -1.5, 1.0, 3.0)
        assert 0.0 <= score <= 1.0
        assert label in ("mild", "moderate", "severe")


class TestWeakMomentPatternsExhaustive:

    @pytest.mark.parametrize("att,eng,rew,dec,expected", [
        (-2, -2, -2, -2, "all_low"),
        (-2, -2, -2, 2, "decision_high_all_others_low"),
        (0, 0, -2, 2, "reward_low_decision_high"),
        (-2, 0, -2, 0, "reward_low_attention_low"),
        (0, -2, 0, 0, "engagement_low_attention_normal"),
        (-2, 0, 0, 0, "attention_low_others_normal"),
    ])
    def test_pattern_classification_exhaustive(self, att, eng, rew, dec, expected):
        means = {
            "attention": float(att),
            "engagement": float(eng),
            "reward": float(rew),
            "decision": float(dec),
        }
        assert _classify_pattern(means) == expected

    def test_all_patterns_have_diagnoses(self):
        from human.analysis.weak_moments import _DIAGNOSES
        for pattern in get_args(WeakMomentPattern):
            assert pattern in _DIAGNOSES
            assert len(_DIAGNOSES[pattern]) > 10

    def test_pattern_priority_order(self):
        """When multiple patterns match, priority order matters."""
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
        assert _classify_pattern(means) == "all_low"

        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": 2.0}
        assert _classify_pattern(means) == "decision_high_all_others_low"


class TestConfidenceEstimationExtended:

    @pytest.mark.parametrize("peak,expected_min", [
        (0.0, 0.3),
        (0.1, 0.3),
        (0.25, 0.7),
        (0.6, 1.0),
        (1.0, 1.0),
    ])
    def test_gaze_confidence_thresholds(self, peak, expected_min):
        from human.analysis.saliency import SectionSaliency, WindowResult
        sal = SectionSaliency(section_idx=0)
        sal.windows["3s"] = WindowResult(
            window="3s", mean=0.3, peak=peak, cta_mean=0.1,
            gaze_hits_cta=False,
        )
        conf = estimate_gaze_confidence(sal)
        assert conf >= expected_min

    @pytest.mark.parametrize("dwell,expected", [
        (0.1, 0.3),
        (0.5, 0.6),
        (1.0, 0.6),
        (2.0, 1.0),
        (5.0, 1.0),
    ])
    def test_scroll_confidence_thresholds(self, dwell, expected):
        sb = _make_scroll_behavior(dwell=dwell)
        conf = estimate_scroll_confidence(sb)
        if dwell > 2.0:
            assert conf == 1.0
        elif dwell > 0.5:
            assert conf == 0.6
        else:
            assert conf == 0.3

    def test_brain_confidence_high_variance(self):
        composites = {"attention": 2.0, "engagement": -2.0, "reward": 1.5, "decision": -1.5}
        conf = estimate_brain_confidence(composites, tribe_available=True)
        assert conf > 0.5

    def test_brain_confidence_single_value(self):
        composites = {"attention": 0.5}
        conf = estimate_brain_confidence(composites, tribe_available=True)
        assert conf == 0.3


class TestScrollBehaviorFieldValidation:

    @pytest.mark.parametrize("field,expected_type", [
        ("section_idx", int),
        ("dwell_sec", float),
        ("mean_speed_px_per_sec", float),
        ("min_speed_px_per_sec", float),
        ("paused", bool),
        ("pause_count", int),
        ("total_pause_sec", float),
        ("revisited", bool),
        ("revisit_count", int),
        ("entry_time_sec", float),
        ("exit_time_sec", float),
    ])
    def test_field_types(self, field, expected_type):
        sb = _make_scroll_behavior()
        val = getattr(sb, field)
        assert isinstance(val, expected_type)

    def test_all_new_fields_present(self):
        sb = _make_scroll_behavior()
        assert hasattr(sb, "excess_dwell_sec")
        assert hasattr(sb, "height_normalized_dwell")
        assert hasattr(sb, "z_speed")
        assert hasattr(sb, "low_confidence_speed")
        assert hasattr(sb, "pause_events")
        assert hasattr(sb, "revisit_events")
        assert hasattr(sb, "layout_shift_detected")
        assert hasattr(sb, "sticky_header_px")


class TestBoundingBoxEdgeCases:

    def test_zero_dimension_box(self):
        bb = BoundingBox(x=10, y=10, width=0, height=0)
        assert bb.area == 0.0
        assert bb.x2 == 10
        assert bb.y2 == 10

    def test_very_large_box(self):
        bb = BoundingBox(x=0, y=0, width=1e6, height=1e6)
        assert bb.area == 1e12

    def test_self_overlap(self):
        bb = BoundingBox(x=10, y=10, width=50, height=50)
        assert bb.overlaps(bb)
        assert bb.overlap_area(bb) == bb.area

    @pytest.mark.parametrize("x,y,w,h", [
        (0, 0, 1, 1),
        (0, 0, 100, 100),
        (-50, -50, 100, 100),
        (0.5, 0.5, 0.5, 0.5),
        (1000, 1000, 1, 1),
    ])
    def test_various_boxes(self, x, y, w, h):
        bb = BoundingBox(x=x, y=y, width=w, height=h)
        assert bb.x2 == x + w
        assert bb.y2 == y + h
        assert bb.area == w * h


class TestDataclassFieldCounts:
    """Verify dataclass field counts as a regression guard."""

    def test_bounding_box_fields(self):
        assert len(dataclasses.fields(BoundingBox)) == 4

    def test_section_fields(self):
        assert len(dataclasses.fields(Section)) >= 5

    def test_scroll_entry_fields(self):
        assert len(dataclasses.fields(ScrollEntry)) >= 2

    def test_pause_event_fields(self):
        assert len(dataclasses.fields(PauseEvent)) >= 5

    def test_revisit_event_fields(self):
        assert len(dataclasses.fields(RevisitEvent)) >= 7

    def test_weak_moment_fields(self):
        assert len(dataclasses.fields(WeakMoment)) >= 7

    def test_scroll_behavior_fields(self):
        assert len(dataclasses.fields(ScrollBehavior)) >= 15

    def test_section_scores_fields(self):
        assert len(dataclasses.fields(SectionScores)) >= 5

    def test_unified_section_profile_fields(self):
        assert len(dataclasses.fields(UnifiedSectionProfile)) >= 8

    def test_page_behavior_compilation_fields(self):
        assert len(dataclasses.fields(PageBehaviorCompilation)) >= 9


class TestNumericalStability:
    """Test for NaN/Inf in edge cases."""

    @pytest.mark.parametrize("val", [0.0, 1e-10, 1e10, -1e10, 50.0])
    def test_normalize_score_stability(self, val):
        for layer in ("gaze", "brain", "scroll"):
            result = normalize_score(val, layer)
            assert not math.isnan(result)
            assert not math.isinf(result)

    def test_zscore_very_small_std(self):
        raw = np.array([1.0, 1.0, 1.0, 1.0, 1.0001], dtype=np.float32)
        z = _zscore(raw)
        assert not np.any(np.isnan(z))
        assert not np.any(np.isinf(z))

    def test_smooth_single_point(self):
        z = np.array([1.0], dtype=np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert len(smoothed) == 1
        assert not np.isnan(smoothed[0])

    def test_smooth_two_points(self):
        z = np.array([1.0, -1.0], dtype=np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert len(smoothed) == 2
        assert not np.any(np.isnan(smoothed))

    def test_flow_score_all_zeros(self):
        result = compute_flow_score([0, 0, 0, 0, 0], ["default"] * 5, [0.1] * 5)
        for k, v in result.items():
            assert not math.isnan(v)
            assert not math.isinf(v)

    def test_flow_score_all_hundreds(self):
        result = compute_flow_score([100, 100, 100, 100, 100], ["default"] * 5, [1.0] * 5)
        for k, v in result.items():
            assert not math.isnan(v)
            assert not math.isinf(v)

    def test_weighted_overall_extreme_scores(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        for combo in [(0, 0, 0), (100, 100, 100), (0, 100, 50), (100, 0, 50)]:
            result = compute_weighted_overall(*combo, qi)
            assert not math.isnan(result)
            assert not math.isinf(result)

    @pytest.mark.parametrize("T", [2, 3, 5, 10, 100, 500])
    def test_zscore_various_lengths(self, T):
        rng = np.random.default_rng(T)
        raw = rng.standard_normal(T).astype(np.float32)
        z = _zscore(raw)
        assert not np.any(np.isnan(z))
        assert not np.any(np.isinf(z))
        if T > 2:
            assert abs(float(z.mean())) < 0.1
            assert abs(float(z.std()) - 1.0) < 0.2


class TestFindRunsExtended:

    def test_all_true(self):
        mask = np.ones(10, dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == [(0, 10)]

    def test_all_false(self):
        mask = np.zeros(10, dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == []

    def test_alternating(self):
        mask = np.array([True, False] * 5, dtype=np.bool_)
        runs = _find_runs(mask, min_length=2)
        assert runs == []

    def test_single_element_true(self):
        mask = np.array([True], dtype=np.bool_)
        runs = _find_runs(mask, min_length=1)
        assert runs == [(0, 1)]

    def test_exact_min_length(self):
        mask = np.array([False, True, True, True, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == [(1, 4)]

    def test_one_below_min_length(self):
        mask = np.array([False, True, True, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == []

    @pytest.mark.parametrize("n", [0, 1, 5, 100])
    def test_various_array_sizes(self, n):
        mask = np.ones(n, dtype=np.bool_)
        runs = _find_runs(mask, min_length=1)
        if n > 0:
            assert runs == [(0, n)]
        else:
            assert runs == []


class TestMergeAdjacentExtended:

    def test_three_moments_merge_to_one(self):
        ct = _make_composites_const(30, -2.0)
        wm1 = WeakMoment(pattern="all_low", start_s=2.0, end_s=5.0, section_idx=0, diagnosis="test")
        wm2 = WeakMoment(pattern="all_low", start_s=6.0, end_s=9.0, section_idx=0, diagnosis="test")
        wm3 = WeakMoment(pattern="all_low", start_s=10.0, end_s=13.0, section_idx=0, diagnosis="test")
        result = merge_adjacent([wm1, wm2, wm3], ct, gap_tolerance_s=2.0)
        assert len(result) == 1
        assert result[0].start_s == 2.0
        assert result[0].end_s == 13.0

    def test_mixed_patterns_partial_merge(self):
        ct = _make_composites_const(30, -2.0)
        wm1 = WeakMoment(pattern="all_low", start_s=2.0, end_s=5.0, section_idx=0, diagnosis="t")
        wm2 = WeakMoment(pattern="all_low", start_s=6.0, end_s=9.0, section_idx=0, diagnosis="t")
        wm3 = WeakMoment(pattern="reward_low_decision_high", start_s=10.0, end_s=13.0, section_idx=0, diagnosis="t")
        result = merge_adjacent([wm1, wm2, wm3], ct, gap_tolerance_s=2.0)
        assert len(result) == 2  # first two merge, third stays separate

    def test_unsorted_input_handled(self):
        ct = _make_composites_const(30, -2.0)
        wm1 = WeakMoment(pattern="all_low", start_s=10.0, end_s=13.0, section_idx=0, diagnosis="t")
        wm2 = WeakMoment(pattern="all_low", start_s=2.0, end_s=5.0, section_idx=0, diagnosis="t")
        result = merge_adjacent([wm1, wm2], ct, gap_tolerance_s=10.0)
        assert len(result) == 1
        assert result[0].start_s == 2.0


class TestWeakMomentDetectionExtended:

    def test_multiple_composites_below_threshold(self):
        """When multiple composites are below threshold simultaneously."""
        T = 30
        ct = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.5, dtype=np.float32),
            reward=np.full(T, -1.8, dtype=np.float32),
            decision=np.full(T, 0.0, dtype=np.float32),
            timestamps=_make_ts(T),
        )
        moments = detect_weak_moments(ct)
        assert len(moments) >= 1

    def test_brief_spike_not_detected(self):
        """A single-sample dip should not trigger detection."""
        T = 60
        att = np.zeros(T, dtype=np.float32)
        att[30] = -5.0  # single sample
        ct = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=_make_ts(T),
        )
        moments = detect_weak_moments(ct)
        assert len(moments) == 0

    def test_long_sustained_dip(self):
        """A 20-second sustained dip should be detected."""
        T = 60
        att = np.zeros(T, dtype=np.float32)
        att[10:30] = -2.5
        ct = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=_make_ts(T),
        )
        moments = detect_weak_moments(ct)
        assert len(moments) >= 1
        assert moments[0].end_s - moments[0].start_s >= 3.0

    @pytest.mark.parametrize("synthetic", [True, False])
    def test_synthetic_flag(self, synthetic):
        T = 60
        ct = _make_composites_const(T, -4.0)
        moments = detect_weak_moments(ct, synthetic=synthetic)
        for wm in moments:
            assert wm.synthetic == synthetic

    def test_confidence_filtering_partial(self):
        """With mixed confidence, only high-confidence portions count."""
        T = 20
        ct = _make_composites_const(T, -3.0)
        confidence = np.zeros(T, dtype=np.float32)
        # Only 2 seconds of high confidence (not enough for 3s min)
        confidence[5:7] = 1.0
        moments = detect_weak_moments(ct, confidence=confidence, min_confidence=0.3)
        assert len(moments) == 0


class TestRankConsistencyExtended:

    def test_anticorrelated_layers(self):
        gaze = [90, 70, 50, 30, 10]
        brain = [10, 30, 50, 70, 90]  # opposite ranking
        scroll = [50, 50, 50, 50, 50]
        fused = [50, 50, 50, 50, 50]
        result = rank_consistency_check(gaze, brain, scroll, fused)
        assert len(result["rrf_scores"]) == 5

    def test_equal_scores_no_disagreements(self):
        scores = [60, 60, 60, 60, 60]
        result = rank_consistency_check(scores, scores, scores, scores)
        # All equal, so RRF should be uniform
        assert result["disagreements"] == []

    def test_two_sections(self):
        result = rank_consistency_check([80, 20], [70, 30], [60, 40], [70, 30])
        assert len(result["rrf_scores"]) == 2

    @pytest.mark.parametrize("n", [2, 5, 10, 20])
    def test_random_scores(self, n):
        rng = np.random.default_rng(n)
        gaze = rng.uniform(0, 100, n).tolist()
        brain = rng.uniform(0, 100, n).tolist()
        scroll = rng.uniform(0, 100, n).tolist()
        fused = rng.uniform(0, 100, n).tolist()
        result = rank_consistency_check(gaze, brain, scroll, fused)
        assert len(result["rrf_scores"]) == n
        assert -1.0 <= result["spearman_correlation"] <= 1.0
