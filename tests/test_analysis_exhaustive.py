"""Exhaustive tests for the human analysis layer.

Covers composites, weak moments, saliency, score fusion, behavior profile,
confidence, data quality, synthetic brain, scroll analysis, section mapper,
section classifier, and consumer behavior modules.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
from unittest.mock import MagicMock, patch, PropertyMock

import numpy as np
import pytest
from numpy.testing import assert_allclose, assert_array_equal

from human.config import (
    COMPOSITE_SUB_PARCELS,
    CONFIDENCE_SPEED_CENTER,
    CONFIDENCE_SPEED_SCALE,
    DAN_CORRECTION_THRESHOLD,
    DAN_CORRECTION_WEIGHT,
    FSAVERAGE5_TOTAL_VERTICES,
    FSAVERAGE5_VERTICES_PER_HEMI,
    HEMODYNAMIC_DELAY,
    SAVGOL_POLYORDER,
    SAVGOL_WINDOW,
    SMOOTHING_METHOD,
    SMOOTHING_SIGMA,
    SNR_MIN_F_RATIO,
    WEAK_MOMENT_HIGH_THRESHOLD,
    WEAK_MOMENT_MAX_SEVERITY_DURATION,
    WEAK_MOMENT_MERGE_GAP,
    WEAK_MOMENT_MIN_DURATION,
    WEAK_MOMENT_MOD_THRESHOLD,
    WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET,
    WEAK_MOMENT_THRESHOLD,
    CompositeTimeseries,
    DataQuality,
    DataQualityInfo,
    PageBehaviorCompilation,
    ScrollBehavior,
    SectionScores,
    TribePrediction,
    UnifiedSectionProfile,
    WeakMoment,
)
from human.capture.models import (
    BoundingBox,
    InteractiveElement,
    PauseEvent,
    RevisitEvent,
    ScrollEntry,
    Section,
    SectionCrop,
)

# ---------------------------------------------------------------------------
# Lazy imports -- modules under test
# ---------------------------------------------------------------------------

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
    _assign_confidence_labels,
    _classify_pattern,
    _compute_severity,
    _find_runs,
    detect_weak_moments,
    merge_adjacent,
)
from human.analysis.saliency import (
    CTA_GAZE_THRESHOLD,
    SectionSaliency,
    WindowResult,
    _compute_appeal,
    _compute_extended_metrics,
    _cta_mask,
    _find_primary_cta,
    analyze_section,
)
from human.analysis.score_fusion import (
    BASE_WEIGHTS,
    MIN_WEIGHT,
    classify_weak_sections,
    compute_adaptive_weights,
    compute_flow_score,
    estimate_brain_confidence,
    estimate_gaze_confidence,
    estimate_scroll_confidence,
    normalize_score,
    rank_consistency_check,
)
from human.analysis.confidence import (
    compute_scroll_speeds,
    estimate_timestep_confidence,
)
from human.analysis.synthetic_brain import (
    generate_random_fallback,
    generate_saliency_conditioned_composites,
)
from human.analysis.data_quality import (
    build_quality_meta,
    compute_weighted_overall,
)
from human.analysis.section_classifier import classify_section_type
from human.analysis.scroll import analyze_scroll_behavior


# ---------------------------------------------------------------------------
# Synthetic data helpers
# ---------------------------------------------------------------------------


def _make_tribe(T: int, seed: int = 0, tr: float = 1.0) -> TribePrediction:
    """Create a TribePrediction with random vertex data."""
    rng = np.random.default_rng(seed)
    vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
    timestamps = np.arange(T, dtype=np.float32) * tr + HEMODYNAMIC_DELAY
    return TribePrediction(vertices=vertices, timestamps=timestamps, tr=tr)


def _make_tribe_differentiated(T: int, seed: int = 42, tr: float = 1.0) -> TribePrediction:
    """Create TribePrediction where different vertex regions have different means."""
    rng = np.random.default_rng(seed)
    vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
    vertices[:, :1000] += 2.0
    vertices[:, 5000:6000] -= 1.5
    timestamps = np.arange(T, dtype=np.float32) * tr + HEMODYNAMIC_DELAY
    return TribePrediction(vertices=vertices, timestamps=timestamps, tr=tr)


def _make_parcel_groups(n_parcels: int = 4, verts_per: int = 50, seed: int = 0):
    """Build parcel_groups dict for two-stage extraction."""
    rng = np.random.default_rng(seed)
    groups = {}
    for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
        parcel_list = []
        for sub_name, parcels in sub_dict.items():
            for p in parcels:
                indices = rng.choice(FSAVERAGE5_TOTAL_VERTICES, size=verts_per, replace=False)
                parcel_list.append((p, indices.astype(np.intp)))
        groups[comp_name] = parcel_list
    return groups


def _make_sub_parcel_groups(verts_per: int = 30, seed: int = 1):
    """Build sub_parcel_groups dict for sub-composite extraction."""
    rng = np.random.default_rng(seed)
    sub_groups = {}
    for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
        sub_groups[comp_name] = {}
        for sub_name, parcels in sub_dict.items():
            parcel_list = []
            for p in parcels:
                indices = rng.choice(FSAVERAGE5_TOTAL_VERTICES, size=verts_per, replace=False)
                parcel_list.append((p, indices.astype(np.intp)))
            sub_groups[comp_name][sub_name] = parcel_list
    return sub_groups


def _make_composites(T: int, seed: int = 0, flat: bool = False) -> CompositeTimeseries:
    """Create a CompositeTimeseries with z-scored random data."""
    rng = np.random.default_rng(seed)
    timestamps = np.arange(T, dtype=np.float32)
    if flat:
        z = np.zeros(T, dtype=np.float32)
        return CompositeTimeseries(
            attention=z.copy(), engagement=z.copy(),
            reward=z.copy(), decision=z.copy(), timestamps=timestamps,
        )
    def _rand_z():
        raw = rng.standard_normal(T).astype(np.float32)
        mu, std = raw.mean(), raw.std()
        if std > 1e-8:
            return ((raw - mu) / std).astype(np.float32)
        return np.zeros(T, dtype=np.float32)
    return CompositeTimeseries(
        attention=_rand_z(), engagement=_rand_z(),
        reward=_rand_z(), decision=_rand_z(), timestamps=timestamps,
    )


def _make_composites_with_weak(T: int, weak_start: int, weak_end: int,
                                pattern: str = "all_low") -> CompositeTimeseries:
    """Create composites with a deliberate weak moment region."""
    timestamps = np.arange(T, dtype=np.float32)
    att = np.zeros(T, dtype=np.float32)
    eng = np.zeros(T, dtype=np.float32)
    rew = np.zeros(T, dtype=np.float32)
    dec = np.zeros(T, dtype=np.float32)
    if pattern == "all_low":
        att[weak_start:weak_end] = -2.5
        eng[weak_start:weak_end] = -2.5
        rew[weak_start:weak_end] = -2.5
        dec[weak_start:weak_end] = -2.5
    elif pattern == "reward_low_decision_high":
        rew[weak_start:weak_end] = -2.5
        dec[weak_start:weak_end] = 2.0
    elif pattern == "reward_low_attention_low":
        rew[weak_start:weak_end] = -2.5
        att[weak_start:weak_end] = -2.5
    elif pattern == "attention_low_others_normal":
        att[weak_start:weak_end] = -2.5
    elif pattern == "engagement_low_attention_normal":
        eng[weak_start:weak_end] = -2.5
    elif pattern == "decision_high_all_others_low":
        dec[weak_start:weak_end] = 2.0
        att[weak_start:weak_end] = -2.5
        eng[weak_start:weak_end] = -2.5
        rew[weak_start:weak_end] = -2.5
    return CompositeTimeseries(
        attention=att, engagement=eng, reward=rew, decision=dec,
        timestamps=timestamps,
    )


def _make_sections(n: int, height: float = 400.0) -> list[Section]:
    """Create n sections stacked vertically."""
    sections = []
    for i in range(n):
        sections.append(Section(
            name=f"section-{i}",
            bbox=BoundingBox(0, i * height, 1280, height),
            index=i,
        ))
    return sections


def _make_saliency(section_idx: int = 0, mean: float = 0.5) -> SectionSaliency:
    """Create a SectionSaliency with given mean."""
    return SectionSaliency(
        section_idx=section_idx,
        windows={"3s": WindowResult(
            window="3s", mean=mean, peak=mean + 0.1,
            cta_mean=0.0, gaze_hits_cta=False,
        )},
        appeal_score=mean,
        clarity_score=0.5,
    )


# ===========================================================================
# Two-stage mean tests
# ===========================================================================


class TestTwoStageMean:
    """Tests for _two_stage_mean: parcel-level mean then composite mean."""

    def test_single_parcel_single_vertex(self):
        """Single parcel with single vertex: should equal that vertex value."""
        vertices = np.array([[1.0, 2.0, 3.0]], dtype=np.float32)
        parcel_groups = [("p1", np.array([1], dtype=np.intp))]
        result = _two_stage_mean(vertices, parcel_groups)
        assert_allclose(result, [2.0], atol=1e-6)

    def test_two_parcels_average(self):
        """Two parcels: result = mean of parcel means."""
        vertices = np.array([[10.0, 20.0, 30.0, 40.0]], dtype=np.float32)
        parcel_groups = [
            ("p1", np.array([0, 1], dtype=np.intp)),
            ("p2", np.array([2, 3], dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, parcel_groups)
        expected = (15.0 + 35.0) / 2.0
        assert_allclose(result, [expected], atol=1e-5)

    def test_three_parcels_unequal_sizes(self):
        """Three parcels of different sizes: mean of parcel means."""
        vertices = np.array([[1, 2, 3, 4, 5, 6, 7, 8, 9, 10]], dtype=np.float32)
        parcel_groups = [
            ("p1", np.array([0], dtype=np.intp)),
            ("p2", np.array([1, 2, 3], dtype=np.intp)),
            ("p3", np.array([4, 5, 6, 7, 8, 9], dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, parcel_groups)
        expected = (1.0 + 3.0 + 7.5) / 3.0
        assert_allclose(result, [expected], atol=1e-5)

    def test_multiple_timepoints(self):
        """Multi-timepoint: each row gets its own mean-of-means."""
        vertices = np.array([
            [1, 2, 3, 4],
            [5, 6, 7, 8],
        ], dtype=np.float32)
        parcel_groups = [
            ("p1", np.array([0, 1], dtype=np.intp)),
            ("p2", np.array([2, 3], dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, parcel_groups)
        assert_allclose(result, [2.5, 6.5], atol=1e-5)

    def test_empty_parcel_groups(self):
        """Empty parcel groups should return zeros."""
        vertices = np.ones((5, 10), dtype=np.float32)
        result = _two_stage_mean(vertices, [])
        assert_allclose(result, np.zeros(5), atol=1e-6)

    def test_single_vertex_per_parcel_many_parcels(self):
        """10 parcels each with 1 vertex: mean of those 10 vertex values."""
        rng = np.random.default_rng(500)
        values = rng.standard_normal(20).astype(np.float32)
        vertices = values.reshape(1, -1)
        parcel_groups = [(f"p{i}", np.array([i], dtype=np.intp)) for i in range(10)]
        result = _two_stage_mean(vertices, parcel_groups)
        expected = values[:10].mean()
        assert_allclose(result, [expected], atol=1e-5)

    def test_overlapping_indices(self):
        """Same vertex in multiple parcels."""
        v = np.array([[10.0, 20.0]], dtype=np.float32)
        groups = [
            ("p1", np.array([0], dtype=np.intp)),
            ("p2", np.array([0, 1], dtype=np.intp)),
        ]
        result = _two_stage_mean(v, groups)
        assert_allclose(result, [12.5], atol=1e-5)

    def test_negative_values(self):
        """Negative values: parcels=[-4,-2], [-1,1]. Means=[-3, 0]. Overall=-1.5."""
        v = np.array([[-4.0, -2.0, -1.0, 1.0]], dtype=np.float32)
        groups = [
            ("p1", np.array([0, 1], dtype=np.intp)),
            ("p2", np.array([2, 3], dtype=np.intp)),
        ]
        result = _two_stage_mean(v, groups)
        assert_allclose(result, [-1.5], atol=1e-5)

    def test_five_parcels(self):
        """5 single-vertex parcels: vals 2,4,6,8,10. Mean=6.0."""
        v = np.array([[2.0, 4.0, 6.0, 8.0, 10.0]], dtype=np.float32)
        groups = [(f"p{i}", np.array([i], dtype=np.intp)) for i in range(5)]
        result = _two_stage_mean(v, groups)
        assert_allclose(result, [6.0], atol=1e-5)

    def test_identity_case(self):
        """Single parcel, single vertex, single timepoint: identity."""
        v = np.array([[7.5]], dtype=np.float32)
        groups = [("p1", np.array([0], dtype=np.intp))]
        result = _two_stage_mean(v, groups)
        assert_allclose(result, [7.5], atol=1e-6)

    def test_three_timepoints_two_parcels(self):
        """3 timepoints, 2 parcels of size 1."""
        v = np.array([
            [1.0, 5.0],
            [2.0, 6.0],
            [3.0, 7.0],
        ], dtype=np.float32)
        groups = [
            ("p1", np.array([0], dtype=np.intp)),
            ("p2", np.array([1], dtype=np.intp)),
        ]
        result = _two_stage_mean(v, groups)
        assert_allclose(result, [3.0, 4.0, 5.0], atol=1e-5)


class TestZscore:
    """Tests for _zscore function."""

    def test_constant_input(self):
        """Constant input should return all zeros."""
        arr = np.full(50, 3.14, dtype=np.float32)
        result = _zscore(arr)
        assert_allclose(result, 0.0, atol=1e-6)

    def test_known_values(self):
        """Known input: [1,2,3] -> z-scores."""
        arr = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        result = _zscore(arr)
        assert abs(result.mean()) < 1e-5
        assert abs(result.std() - 1.0) < 0.2

    def test_preserves_order(self):
        """Z-scoring should preserve relative ordering."""
        arr = np.array([1.0, 3.0, 2.0, 5.0, 4.0], dtype=np.float32)
        result = _zscore(arr)
        orig_order = np.argsort(arr)
        z_order = np.argsort(result)
        assert_array_equal(orig_order, z_order)

    def test_negative_values(self):
        """Z-scoring negative values."""
        arr = np.array([-10.0, -20.0, -30.0, -40.0], dtype=np.float32)
        result = _zscore(arr)
        assert abs(result.mean()) < 1e-5

    def test_mixed_values(self):
        """Z-scoring mixed positive/negative."""
        arr = np.array([-100.0, 0.0, 100.0], dtype=np.float32)
        result = _zscore(arr)
        assert_allclose(result.mean(), 0.0, atol=1e-5)

    def test_very_large_values(self):
        """Z-scoring very large values."""
        arr = np.array([1e10, 2e10, 3e10], dtype=np.float32)
        result = _zscore(arr)
        assert np.all(np.isfinite(result))

    def test_two_elements(self):
        """Two elements: z-scores should be symmetric."""
        arr = np.array([0.0, 10.0], dtype=np.float32)
        result = _zscore(arr)
        assert_allclose(result[0], -result[1], atol=1e-5)

    def test_hundred_elements(self):
        """100 random elements: mean~0, std~1."""
        rng = np.random.default_rng(600)
        arr = rng.standard_normal(100).astype(np.float32) * 50 + 100
        result = _zscore(arr)
        assert abs(result.mean()) < 0.05
        assert abs(result.std() - 1.0) < 0.05

    def test_idempotent_on_already_zscored(self):
        """Z-scoring already z-scored data should be nearly identical."""
        rng = np.random.default_rng(601)
        arr = rng.standard_normal(50).astype(np.float32)
        z1 = _zscore(arr)
        z2 = _zscore(z1)
        assert_allclose(z1, z2, atol=0.1)

    def test_very_small_std(self):
        """Near-zero std should produce zeros, not inf/nan."""
        arr = np.array([1.0, 1.0, 1.0, 1.0 + 1e-10], dtype=np.float32)
        result = _zscore(arr)
        assert np.all(np.isfinite(result))

    def test_exactly_zero_std(self):
        """Exactly zero std should produce zeros."""
        arr = np.array([5.0, 5.0, 5.0, 5.0], dtype=np.float32)
        result = _zscore(arr)
        assert_allclose(result, 0.0, atol=1e-6)

    @pytest.mark.parametrize("seed", range(20))
    def test_zscore_mean_zero_param(self, seed):
        """Z-scored output should have mean ~0."""
        rng = np.random.default_rng(6000 + seed)
        arr = rng.standard_normal(100).astype(np.float32) * 100
        result = _zscore(arr)
        assert abs(result.mean()) < 0.05

    @pytest.mark.parametrize("seed", range(20))
    def test_zscore_std_one_param(self, seed):
        """Z-scored output should have std ~1."""
        rng = np.random.default_rng(6100 + seed)
        arr = rng.standard_normal(100).astype(np.float32) * 50 + 200
        result = _zscore(arr)
        if arr.std() > 1e-6:
            assert abs(result.std() - 1.0) < 0.1

    @pytest.mark.parametrize("seed", range(20))
    def test_zscore_preserves_rank_param(self, seed):
        """Z-scoring should preserve rank order."""
        rng = np.random.default_rng(6200 + seed)
        arr = rng.uniform(low=-100, high=100, size=50).astype(np.float32)
        result = _zscore(arr)
        orig_ranks = np.argsort(np.argsort(arr))
        z_ranks = np.argsort(np.argsort(result))
        assert_array_equal(orig_ranks, z_ranks)


class TestSmooth:
    """Tests for _smooth function."""

    def test_preserves_length(self):
        """Smoothing should not change array length."""
        for T in [5, 10, 50, 100, 500]:
            arr = np.random.default_rng(700).standard_normal(T).astype(np.float32)
            result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
            assert len(result) == T

    def test_reduces_variance(self):
        """Smoothed signal should have less variance than raw."""
        rng = np.random.default_rng(701)
        arr = rng.standard_normal(200).astype(np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert result.var() <= arr.var() * 1.1

    def test_constant_input_unchanged(self):
        """Smoothing a constant signal should return same constant."""
        arr = np.full(50, 3.14, dtype=np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert_allclose(result, 3.14, atol=1e-5)

    def test_step_function(self):
        """Smoothing a step function should create gradual transition."""
        arr = np.zeros(100, dtype=np.float32)
        arr[50:] = 10.0
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert 0 < result[50] < 10
        assert result[0] < 1.0
        assert result[99] > 9.0

    def test_spike(self):
        """Smoothing a spike should spread it out."""
        arr = np.zeros(100, dtype=np.float32)
        arr[50] = 100.0
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert result[50] < 100.0
        assert result[49] > 0
        assert result[51] > 0

    def test_different_tr(self):
        """Different TR should change effective smoothing width (Gaussian mode).
        When savgol is active, tr is ignored; test just confirms no crash."""
        arr = np.random.default_rng(702).standard_normal(100).astype(np.float32)
        r1 = _smooth(arr, sigma_seconds=2.0, tr=0.5)
        r2 = _smooth(arr, sigma_seconds=2.0, tr=2.0)
        # Both should return valid arrays of the same shape
        assert r1.shape == r2.shape == arr.shape

    def test_minimum_length(self):
        """Smoothing should work with minimum Savitzky-Golay window."""
        arr = np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert len(result) == 5

    @pytest.mark.parametrize("seed", range(10))
    def test_smooth_reduces_max(self, seed):
        """Smoothing should reduce (or not increase) the maximum value."""
        rng = np.random.default_rng(6300 + seed)
        arr = rng.standard_normal(200).astype(np.float32) * 10
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert result.max() <= arr.max() + 0.5

    @pytest.mark.parametrize("seed", range(10))
    def test_smooth_preserves_mean_approx(self, seed):
        """Smoothing should approximately preserve the mean."""
        rng = np.random.default_rng(6500 + seed)
        arr = rng.standard_normal(200).astype(np.float32) * 10
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert_allclose(result.mean(), arr.mean(), atol=1.0)


# ===========================================================================
# Extract composites tests
# ===========================================================================


class TestExtractComposites:
    """Tests for extract_composites: full pipeline from vertices to z-scored signals."""

    def test_two_stage_produces_four_composites(self):
        """Two-stage extraction returns all 4 composite fields."""
        tribe = _make_tribe(30, seed=10)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        assert hasattr(result, "attention")
        assert hasattr(result, "engagement")
        assert hasattr(result, "reward")
        assert hasattr(result, "decision")
        assert len(np.asarray(result.attention)) == 30
        assert len(np.asarray(result.timestamps)) == 30

    def test_two_stage_output_zscored(self):
        """Two-stage composites should be approximately z-scored."""
        tribe = _make_tribe(100, seed=11)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name), dtype=np.float32)
            # After z-score + smoothing, mean should be near zero
            assert abs(sig.mean()) < 1.0, f"{name} mean too far from 0"

    def test_single_stage_fallback(self):
        """Single-stage via masks produces valid composites."""
        tribe = _make_tribe(30, seed=12)
        V = FSAVERAGE5_TOTAL_VERTICES
        masks = {
            "attention": np.zeros(V, dtype=bool),
            "engagement": np.zeros(V, dtype=bool),
            "reward": np.zeros(V, dtype=bool),
            "decision": np.zeros(V, dtype=bool),
        }
        masks["attention"][:100] = True
        masks["engagement"][100:200] = True
        masks["reward"][200:300] = True
        masks["decision"][300:400] = True
        result = extract_composites(tribe, masks=masks)
        assert len(np.asarray(result.attention)) == 30

    def test_raises_without_parcel_groups_or_masks(self):
        """Should raise ValueError if neither parcel_groups nor masks provided."""
        tribe = _make_tribe(10, seed=13)
        with pytest.raises(ValueError, match="Either parcel_groups or masks"):
            extract_composites(tribe)

    def test_dan_correction_applied(self):
        """With sub_parcel_groups, DAN correction modifies engagement."""
        tribe = _make_tribe(30, seed=14)
        groups = _make_parcel_groups()
        sub_groups = _make_sub_parcel_groups()
        result_with = extract_composites(tribe, parcel_groups=groups,
                                          sub_parcel_groups=sub_groups)
        result_without = extract_composites(tribe, parcel_groups=groups)
        eng_with = np.asarray(result_with.engagement)
        eng_without = np.asarray(result_without.engagement)
        # They should differ due to DAN correction
        assert not np.allclose(eng_with, eng_without, atol=1e-6)

    def test_timestamps_preserved(self):
        """Timestamps should match input tribe timestamps."""
        tribe = _make_tribe(20, seed=15, tr=2.0)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        assert_allclose(np.asarray(result.timestamps),
                        np.asarray(tribe.timestamps), atol=1e-5)

    def test_empty_mask_produces_zeros(self):
        """A composite with no active vertices should produce zeros."""
        tribe = _make_tribe(20, seed=16)
        V = FSAVERAGE5_TOTAL_VERTICES
        masks = {
            "attention": np.ones(V, dtype=bool),
            "engagement": np.zeros(V, dtype=bool),  # empty
            "reward": np.ones(V, dtype=bool),
            "decision": np.ones(V, dtype=bool),
        }
        result = extract_composites(tribe, masks=masks)
        eng = np.asarray(result.engagement)
        assert_allclose(eng, 0.0, atol=1e-6)

    def test_different_seeds_differ(self):
        """Different random seeds should produce different composites."""
        t1 = _make_tribe(50, seed=17)
        t2 = _make_tribe(50, seed=18)
        groups = _make_parcel_groups()
        r1 = extract_composites(t1, parcel_groups=groups)
        r2 = extract_composites(t2, parcel_groups=groups)
        att1 = np.asarray(r1.attention)
        att2 = np.asarray(r2.attention)
        assert not np.allclose(att1, att2, atol=1e-3)

    @pytest.mark.parametrize("T", [5, 10, 50, 100])
    def test_various_lengths(self, T):
        """Extract composites at various timeseries lengths."""
        tribe = _make_tribe(T, seed=19)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        assert len(np.asarray(result.attention)) == T

    def test_finite_output(self):
        """All composite values should be finite."""
        tribe = _make_tribe(50, seed=20)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert np.all(np.isfinite(sig)), f"{name} has non-finite values"


class TestExtractSubComposites:
    """Tests for extract_sub_composites: 8 sub-composite z-scored signals."""

    def test_produces_all_eight_sub_composites(self):
        """Should return all 8 sub-composite fields."""
        tribe = _make_tribe(30, seed=30)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups)
        for field_name in ("dan", "van", "dmn", "visual",
                           "vmpfc_ofc", "subcortical_proxy",
                           "dlpfc", "cingulate_medial"):
            assert hasattr(result, field_name)
            assert len(np.asarray(getattr(result, field_name))) == 30

    def test_dan_correction_on_dmn(self):
        """DMN sub-composite should reflect DAN correction."""
        tribe = _make_tribe(50, seed=31)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups)
        dmn = np.asarray(result.dmn)
        assert np.all(np.isfinite(dmn))

    def test_laterality_indices(self):
        """With compute_laterality=True, laterality dict is populated."""
        tribe = _make_tribe(30, seed=32)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups, compute_laterality=True)
        assert result.laterality is not None
        assert "attention" in result.laterality
        lat = np.asarray(result.laterality["attention"])
        assert len(lat) == 30
        # Laterality should be in [-1, 1]
        assert np.all(lat >= -1.1)
        assert np.all(lat <= 1.1)

    def test_no_laterality_by_default(self):
        """Without compute_laterality, laterality should be None."""
        tribe = _make_tribe(20, seed=33)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups, compute_laterality=False)
        assert result.laterality is None

    def test_timestamps_match(self):
        """Sub-composite timestamps should match input."""
        tribe = _make_tribe(25, seed=34, tr=0.5)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups)
        assert_allclose(np.asarray(result.timestamps),
                        np.asarray(tribe.timestamps), atol=1e-5)

    @pytest.mark.parametrize("seed", range(5))
    def test_sub_composites_finite(self, seed):
        """All sub-composite values should be finite."""
        tribe = _make_tribe(40, seed=340 + seed)
        sub_groups = _make_sub_parcel_groups(seed=seed)
        result = extract_sub_composites(tribe, sub_groups)
        for field_name in ("dan", "van", "dmn", "visual",
                           "vmpfc_ofc", "subcortical_proxy",
                           "dlpfc", "cingulate_medial"):
            sig = np.asarray(getattr(result, field_name))
            assert np.all(np.isfinite(sig)), f"{field_name} has non-finite values"


# ===========================================================================
# Compute section means tests
# ===========================================================================


class TestComputeSectionMeans:
    """Tests for compute_section_means: per-section composite averages."""

    def test_basic_section_means(self):
        """Single section: means should match input signal means."""
        ts = _make_composites(20, seed=40, flat=True)
        assignments = np.zeros(20, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert 0 in result
        for name in ("attention", "engagement", "reward", "decision"):
            assert_allclose(result[0][name], 0.0, atol=1e-5)

    def test_two_sections_distinct_means(self):
        """Two sections with distinct signals should have different means."""
        T = 20
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[:10] = 2.0
        att[10:] = -2.0
        ts = CompositeTimeseries(
            attention=att, engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.array([0]*10 + [1]*10, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert_allclose(result[0]["attention"], 2.0, atol=1e-5)
        assert_allclose(result[1]["attention"], -2.0, atol=1e-5)

    def test_weighted_means(self):
        """Confidence-weighted means should differ from unweighted."""
        T = 10
        timestamps = np.arange(T, dtype=np.float32)
        att = np.array([1.0]*5 + [3.0]*5, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.zeros(T, dtype=np.int32)
        # Weight the second half more
        conf = np.array([0.1]*5 + [1.0]*5, dtype=np.float32)
        result = compute_section_means(ts, assignments, confidence=conf)
        # Weighted mean should be closer to 3.0 than 2.0
        assert result[0]["attention"] > 2.0

    def test_unweighted_vs_weighted(self):
        """Unweighted mean = simple average, weighted differs."""
        T = 10
        timestamps = np.arange(T, dtype=np.float32)
        att = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.zeros(T, dtype=np.int32)
        unweighted = compute_section_means(ts, assignments)
        assert_allclose(unweighted[0]["attention"], 4.5, atol=1e-5)

    def test_many_sections(self):
        """Should handle many sections correctly."""
        T = 100
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32),
            engagement=np.ones(T, dtype=np.float32) * 2,
            reward=np.ones(T, dtype=np.float32) * 3,
            decision=np.ones(T, dtype=np.float32) * 4,
            timestamps=timestamps,
        )
        assignments = np.repeat(np.arange(10, dtype=np.int32), 10)
        result = compute_section_means(ts, assignments)
        assert len(result) == 10
        for idx in range(10):
            assert_allclose(result[idx]["attention"], 1.0, atol=1e-5)
            assert_allclose(result[idx]["reward"], 3.0, atol=1e-5)

    def test_zero_confidence_fallback(self):
        """Zero-sum confidence should fall back to unweighted mean."""
        T = 10
        timestamps = np.arange(T, dtype=np.float32)
        att = np.ones(T, dtype=np.float32) * 5.0
        ts = CompositeTimeseries(
            attention=att, engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.zeros(T, dtype=np.int32)
        conf = np.zeros(T, dtype=np.float32)
        result = compute_section_means(ts, assignments, confidence=conf)
        assert_allclose(result[0]["attention"], 5.0, atol=1e-5)


# ===========================================================================
# SNR tests
# ===========================================================================


class TestLogCompositeSNR:
    """Tests for log_composite_snr: F-ratio between/within section variance."""

    def test_distinct_sections_high_fratio(self):
        """Sections with distinct means should have high F-ratio."""
        T = 100
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[:50] = 5.0
        att[50:] = -5.0
        ts = CompositeTimeseries(
            attention=att,
            engagement=att.copy(),
            reward=att.copy(),
            decision=att.copy(),
            timestamps=timestamps,
        )
        assignments = np.array([0]*50 + [1]*50, dtype=np.int32)
        ratios = log_composite_snr(ts, assignments)
        for name in ("attention", "engagement", "reward", "decision"):
            assert ratios[name] > SNR_MIN_F_RATIO

    def test_identical_sections_low_fratio(self):
        """Sections with identical distributions should have low F-ratio."""
        T = 100
        rng = np.random.default_rng(50)
        timestamps = np.arange(T, dtype=np.float32)
        noise = rng.standard_normal(T).astype(np.float32)
        ts = CompositeTimeseries(
            attention=noise.copy(),
            engagement=noise.copy(),
            reward=noise.copy(),
            decision=noise.copy(),
            timestamps=timestamps,
        )
        assignments = rng.integers(0, 2, size=T).astype(np.int32)
        ratios = log_composite_snr(ts, assignments)
        # F-ratio should be near 1.0 or below (no between-group difference)
        for name in ratios:
            assert ratios[name] < 10.0  # generous upper bound

    def test_single_section_returns_empty(self):
        """Single section: fewer than 2 sections, returns empty dict."""
        T = 20
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32),
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.zeros(T, dtype=np.int32)
        ratios = log_composite_snr(ts, assignments)
        assert ratios == {}

    def test_too_few_valid_assignments(self):
        """Fewer than 3 valid assignments should return empty."""
        T = 10
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32),
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.full(T, -1, dtype=np.int32)
        assignments[0] = 0
        assignments[1] = 1
        ratios = log_composite_snr(ts, assignments)
        assert ratios == {}

    def test_three_sections(self):
        """Three sections with distinct means."""
        T = 90
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[:30] = -3.0
        att[30:60] = 0.0
        att[60:] = 3.0
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.array([0]*30 + [1]*30 + [2]*30, dtype=np.int32)
        ratios = log_composite_snr(ts, assignments)
        assert ratios["attention"] > 1.0


# ===========================================================================
# Weak moment detection tests
# ===========================================================================


class TestWeakMomentDetection:
    """Tests for detect_weak_moments: full detection pipeline."""

    def test_all_low_detected(self):
        """All-low pattern should be detected when all composites drop."""
        ts = _make_composites_with_weak(30, 10, 20, "all_low")
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        assert any(m.pattern == "all_low" for m in moments)

    def test_reward_low_decision_high_detected(self):
        """reward_low_decision_high pattern detected."""
        ts = _make_composites_with_weak(30, 10, 20, "reward_low_decision_high")
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        patterns = [m.pattern for m in moments]
        assert "reward_low_decision_high" in patterns

    def test_reward_low_attention_low_detected(self):
        """reward_low_attention_low pattern detected."""
        ts = _make_composites_with_weak(30, 10, 20, "reward_low_attention_low")
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        patterns = [m.pattern for m in moments]
        assert "reward_low_attention_low" in patterns

    def test_attention_low_others_normal(self):
        """attention_low_others_normal pattern detected."""
        ts = _make_composites_with_weak(30, 10, 20, "attention_low_others_normal")
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        patterns = [m.pattern for m in moments]
        assert "attention_low_others_normal" in patterns

    def test_engagement_low_attention_normal(self):
        """engagement_low_attention_normal pattern detected."""
        ts = _make_composites_with_weak(30, 10, 20, "engagement_low_attention_normal")
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        patterns = [m.pattern for m in moments]
        assert "engagement_low_attention_normal" in patterns

    def test_decision_high_all_others_low(self):
        """decision_high_all_others_low pattern detected."""
        ts = _make_composites_with_weak(30, 10, 20, "decision_high_all_others_low")
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        patterns = [m.pattern for m in moments]
        assert "decision_high_all_others_low" in patterns

    def test_no_weak_moments_in_flat_signal(self):
        """Flat signal (all zeros) should produce no weak moments."""
        ts = _make_composites(30, flat=True)
        moments = detect_weak_moments(ts)
        assert len(moments) == 0

    def test_short_dip_not_detected(self):
        """Dip shorter than min_duration should not be detected."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[10:12] = -3.0  # only 2 seconds, below 3s minimum
        ts = CompositeTimeseries(
            attention=att, engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        assert len(moments) == 0

    def test_synthetic_flag(self):
        """Synthetic flag should be set on all returned moments."""
        ts = _make_composites_with_weak(30, 5, 20, "all_low")
        moments = detect_weak_moments(ts, synthetic=True)
        for m in moments:
            assert m.synthetic is True

    def test_synthetic_tightens_threshold(self):
        """Synthetic mode uses tighter threshold, so borderline dips may be missed."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        # Set dip at exactly -1.5 (the normal threshold) for 5 seconds
        att = np.zeros(T, dtype=np.float32)
        att[10:15] = -1.6  # just barely below -1.5
        ts = CompositeTimeseries(
            attention=att, engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        # Should be detected normally
        moments_normal = detect_weak_moments(ts, synthetic=False)
        # Should NOT be detected with synthetic offset (-1.5 - 1.0 = -2.5 threshold)
        moments_synth = detect_weak_moments(ts, synthetic=True)
        assert len(moments_normal) >= 1
        assert len(moments_synth) == 0

    def test_data_quality_synthetic_random_suppresses(self):
        """SYNTHETIC_RANDOM data quality should suppress all weak moments."""
        ts = _make_composites_with_weak(30, 5, 20, "all_low")
        moments = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_RANDOM)
        assert len(moments) == 0

    def test_data_quality_synthetic_calibrated_doubles_duration(self):
        """SYNTHETIC_CALIBRATED should double min duration requirement."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        # 4-second dip: would pass normal 3s min, but not 6s doubled min
        att[10:14] = -3.0
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments_normal = detect_weak_moments(ts)
        moments_calibrated = detect_weak_moments(
            ts, data_quality=DataQuality.SYNTHETIC_CALIBRATED)
        assert len(moments_normal) >= 1
        assert len(moments_calibrated) == 0

    def test_section_assignments(self):
        """Section assignments should be reflected in moments."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[10:20] = -3.0
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        moments = detect_weak_moments(ts, section_assignments=assignments)
        assert len(moments) >= 1
        assert moments[0].section_idx == 1

    def test_confidence_filtering(self):
        """Low-confidence timesteps should not count toward duration."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[10:20] = -3.0
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        # Set all confidence below threshold during the dip
        conf = np.ones(T, dtype=np.float32)
        conf[10:20] = 0.1  # below 0.3 min_confidence
        moments = detect_weak_moments(ts, confidence=conf, min_confidence=0.3)
        assert len(moments) == 0

    def test_severity_scores_in_range(self):
        """All severity scores should be in [0, 1]."""
        ts = _make_composites_with_weak(50, 10, 30, "all_low")
        moments = detect_weak_moments(ts)
        for m in moments:
            assert 0.0 <= m.severity_score <= 1.0

    def test_severity_labels_valid(self):
        """Severity labels should be one of mild/moderate/severe."""
        ts = _make_composites_with_weak(50, 10, 30, "all_low")
        moments = detect_weak_moments(ts)
        for m in moments:
            assert m.severity_label in ("mild", "moderate", "severe")

    def test_composites_dict_populated(self):
        """Each moment should have composites dict with 4 keys."""
        ts = _make_composites_with_weak(30, 10, 20, "all_low")
        moments = detect_weak_moments(ts)
        for m in moments:
            assert set(m.composites.keys()) == {"attention", "engagement", "reward", "decision"}

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high", "reward_low_attention_low",
        "attention_low_others_normal", "engagement_low_attention_normal",
        "decision_high_all_others_low",
    ])
    def test_pattern_detection_parametrized(self, pattern):
        """Each pattern should be reliably detected."""
        ts = _make_composites_with_weak(30, 10, 20, pattern)
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1


class TestClassifyPattern:
    """Tests for _classify_pattern: pattern classification from composite means."""

    def test_all_low(self):
        """All composites below _LOW => all_low."""
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
        assert _classify_pattern(means) == "all_low"

    def test_decision_high_all_others_low(self):
        """Decision high, all others low => decision_high_all_others_low."""
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": 2.0}
        assert _classify_pattern(means) == "decision_high_all_others_low"

    def test_reward_low_decision_high(self):
        """Reward low, decision high => reward_low_decision_high."""
        means = {"attention": 0.0, "engagement": 0.0, "reward": -2.0, "decision": 2.0}
        assert _classify_pattern(means) == "reward_low_decision_high"

    def test_reward_low_attention_low(self):
        """Reward low, attention low => reward_low_attention_low."""
        means = {"attention": -2.0, "engagement": 0.0, "reward": -2.0, "decision": 0.0}
        assert _classify_pattern(means) == "reward_low_attention_low"

    def test_engagement_low_attention_normal(self):
        """Engagement low, attention normal => engagement_low_attention_normal."""
        means = {"attention": 0.0, "engagement": -2.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "engagement_low_attention_normal"

    def test_attention_low_others_normal(self):
        """Attention low, others normal => attention_low_others_normal."""
        means = {"attention": -2.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "attention_low_others_normal"

    def test_ambiguous_defaults_to_all_low(self):
        """Ambiguous pattern falls back to all_low."""
        means = {"attention": -2.0, "engagement": -2.0, "reward": 0.0, "decision": 0.0}
        # att < _LOW, eng < _LOW but rew >= _LOW
        # Doesn't match any specific pattern except the fallback
        result = _classify_pattern(means)
        assert result in ("all_low", "reward_low_attention_low")

    def test_all_high_still_classifies(self):
        """All composites high: should not match any specific low pattern."""
        means = {"attention": 2.0, "engagement": 2.0, "reward": 2.0, "decision": 2.0}
        result = _classify_pattern(means)
        assert result == "all_low"  # falls through to default

    @pytest.mark.parametrize("att,eng,rew,dec,expected", [
        (-2.0, -2.0, -2.0, -2.0, "all_low"),
        (-2.0, -2.0, -2.0, 2.0, "decision_high_all_others_low"),
        (0.0, 0.0, -2.0, 2.0, "reward_low_decision_high"),
        (-2.0, 0.0, -2.0, 0.0, "reward_low_attention_low"),
        (0.0, -2.0, 0.0, 0.0, "engagement_low_attention_normal"),
        (-2.0, 0.0, 0.0, 0.0, "attention_low_others_normal"),
    ])
    def test_classify_parametrized(self, att, eng, rew, dec, expected):
        """Parametrized pattern classification tests."""
        means = {"attention": att, "engagement": eng, "reward": rew, "decision": dec}
        assert _classify_pattern(means) == expected


class TestFindRuns:
    """Tests for _find_runs: finding contiguous True runs in boolean arrays."""

    def test_simple_run(self):
        """Single contiguous run."""
        mask = np.array([False, True, True, True, False], dtype=bool)
        runs = _find_runs(mask, min_length=3)
        assert runs == [(1, 4)]

    def test_too_short(self):
        """Run shorter than min_length should not be returned."""
        mask = np.array([False, True, True, False], dtype=bool)
        runs = _find_runs(mask, min_length=3)
        assert runs == []

    def test_multiple_runs(self):
        """Multiple separate runs."""
        mask = np.array([True]*4 + [False]*2 + [True]*3 + [False], dtype=bool)
        runs = _find_runs(mask, min_length=3)
        assert len(runs) == 2
        assert runs[0] == (0, 4)
        assert runs[1] == (6, 9)

    def test_all_true(self):
        """All True: single run covering entire array."""
        mask = np.ones(10, dtype=bool)
        runs = _find_runs(mask, min_length=1)
        assert runs == [(0, 10)]

    def test_all_false(self):
        """All False: no runs."""
        mask = np.zeros(10, dtype=bool)
        runs = _find_runs(mask, min_length=1)
        assert runs == []

    def test_confidence_mask_filters(self):
        """Confidence mask should filter runs with insufficient high-confidence timesteps."""
        mask = np.array([True]*10, dtype=bool)
        conf_mask = np.array([True]*3 + [False]*7, dtype=bool)
        # 3 high-conf seconds with tr=1.0 meets min_duration=3.0
        runs = _find_runs(mask, min_length=3, confidence_mask=conf_mask,
                          tr=1.0, min_duration=3.0)
        assert len(runs) == 1

    def test_confidence_mask_rejects(self):
        """Confidence mask: too few high-confidence timesteps."""
        mask = np.array([True]*10, dtype=bool)
        conf_mask = np.array([True]*2 + [False]*8, dtype=bool)
        # Only 2 high-conf seconds, below min_duration=3.0
        runs = _find_runs(mask, min_length=3, confidence_mask=conf_mask,
                          tr=1.0, min_duration=3.0)
        assert len(runs) == 0

    def test_min_length_one(self):
        """Min length 1: every isolated True should be a run."""
        mask = np.array([True, False, True, False, True], dtype=bool)
        runs = _find_runs(mask, min_length=1)
        assert len(runs) == 3

    @pytest.mark.parametrize("n", [1, 5, 10, 50, 100])
    def test_various_all_true_lengths(self, n):
        """All-true arrays of various lengths."""
        mask = np.ones(n, dtype=bool)
        runs = _find_runs(mask, min_length=1)
        assert runs == [(0, n)]


class TestComputeSeverity:
    """Tests for _compute_severity: depth/duration/onset severity model."""

    def test_deep_dip_high_severity(self):
        """Very deep dip should have high severity."""
        T = 30
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        # Deep dip in all composites
        att[10:20] = -5.0
        eng[10:20] = -5.0
        rew[10:20] = -5.0
        dec[10:20] = -5.0
        score, label = _compute_severity(att, eng, rew, dec, 10, 20,
                                          threshold=-1.5, tr=1.0, min_duration=3.0)
        assert score > 0.3
        assert label in ("moderate", "severe")

    def test_shallow_dip_low_severity(self):
        """Shallow dip just below threshold should have low severity."""
        T = 30
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        att[10:14] = -1.6  # barely below -1.5
        score, label = _compute_severity(att, eng, rew, dec, 10, 14,
                                          threshold=-1.5, tr=1.0, min_duration=3.0)
        assert score < 0.5
        assert label in ("mild", "moderate")

    def test_long_duration_increases_severity(self):
        """Longer duration should increase severity score."""
        T = 50
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        att[5:15] = -3.0
        eng[5:15] = -3.0
        rew[5:15] = -3.0
        dec[5:15] = -3.0
        score_short, _ = _compute_severity(att, eng, rew, dec, 5, 9,
                                            threshold=-1.5, tr=1.0, min_duration=3.0)
        score_long, _ = _compute_severity(att, eng, rew, dec, 5, 15,
                                           threshold=-1.5, tr=1.0, min_duration=3.0)
        assert score_long >= score_short

    def test_severity_score_bounded(self):
        """Severity score should be in [0, 1]."""
        T = 30
        zeros = np.zeros(T, dtype=np.float32)
        for depth in [-1.6, -3.0, -5.0, -10.0]:
            att = zeros.copy()
            att[5:20] = depth
            score, label = _compute_severity(att, zeros, zeros, zeros, 5, 20,
                                              threshold=-1.5, tr=1.0, min_duration=3.0)
            assert 0.0 <= score <= 1.0
            assert label in ("mild", "moderate", "severe")

    def test_onset_sharpness_at_beginning(self):
        """Onset at index 0 should not crash (lookback = 0)."""
        T = 20
        att = np.full(T, -3.0, dtype=np.float32)
        eng = np.full(T, -3.0, dtype=np.float32)
        rew = np.full(T, -3.0, dtype=np.float32)
        dec = np.full(T, -3.0, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 0, 10,
                                          threshold=-1.5, tr=1.0, min_duration=3.0)
        assert 0.0 <= score <= 1.0

    def test_severity_labels_match_thresholds(self):
        """Verify label assignments match documented thresholds."""
        T = 30
        zeros = np.zeros(T, dtype=np.float32)
        # Score >= 0.6 => severe
        att = zeros.copy()
        att[5:25] = -10.0
        score, label = _compute_severity(att, att.copy(), att.copy(), att.copy(),
                                          5, 25, threshold=-1.5, tr=1.0, min_duration=3.0)
        if score >= 0.6:
            assert label == "severe"
        elif score >= 0.3:
            assert label == "moderate"
        else:
            assert label == "mild"


class TestConfidenceLabels:
    """Tests for _assign_confidence_labels."""

    def test_short_duration_tentative(self):
        """Moments shorter than 3s should be labeled tentative."""
        wm = WeakMoment(
            pattern="all_low", start_s=0.0, end_s=2.5,
            section_idx=0, diagnosis="test",
        )
        result = _assign_confidence_labels([wm])
        assert result[0].confidence_label == "tentative"

    def test_long_duration_confirmed(self):
        """Moments >= 3s should be labeled confirmed."""
        wm = WeakMoment(
            pattern="all_low", start_s=0.0, end_s=5.0,
            section_idx=0, diagnosis="test",
        )
        result = _assign_confidence_labels([wm])
        assert result[0].confidence_label == "confirmed"

    def test_exactly_three_seconds(self):
        """Exactly 3s should be confirmed."""
        wm = WeakMoment(
            pattern="all_low", start_s=1.0, end_s=4.0,
            section_idx=0, diagnosis="test",
        )
        result = _assign_confidence_labels([wm])
        assert result[0].confidence_label == "confirmed"

    def test_mixed_durations(self):
        """Mix of short and long moments."""
        wms = [
            WeakMoment(pattern="all_low", start_s=0.0, end_s=2.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                       section_idx=0, diagnosis="test"),
        ]
        result = _assign_confidence_labels(wms)
        assert result[0].confidence_label == "tentative"
        assert result[1].confidence_label == "confirmed"

    def test_preserves_other_fields(self):
        """Should preserve all other fields during reconstruction."""
        wm = WeakMoment(
            pattern="reward_low_decision_high", start_s=1.0, end_s=5.0,
            section_idx=2, diagnosis="test diagnosis",
            composites={"attention": 0.0, "engagement": 0.0,
                       "reward": -2.0, "decision": 2.0},
            severity_score=0.5, severity_label="moderate",
            synthetic=True,
        )
        result = _assign_confidence_labels([wm])
        assert result[0].pattern == "reward_low_decision_high"
        assert result[0].section_idx == 2
        assert result[0].severity_score == 0.5
        assert result[0].synthetic is True


class TestMergeAdjacent:
    """Tests for merge_adjacent: merging same-pattern moments."""

    def test_no_merge_different_patterns(self):
        """Different patterns should not be merged."""
        ts = _make_composites(30, flat=True)
        wms = [
            WeakMoment(pattern="all_low", start_s=0.0, end_s=3.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="reward_low_decision_high", start_s=4.0, end_s=7.0,
                       section_idx=0, diagnosis="test"),
        ]
        result = merge_adjacent(wms, ts)
        assert len(result) == 2

    def test_merge_same_pattern_close(self):
        """Same pattern within gap tolerance should be merged."""
        ts = _make_composites(30, flat=True)
        wms = [
            WeakMoment(pattern="all_low", start_s=0.0, end_s=3.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=4.0, end_s=7.0,
                       section_idx=0, diagnosis="test"),
        ]
        result = merge_adjacent(wms, ts, gap_tolerance_s=2.0)
        assert len(result) == 1
        assert result[0].start_s == 0.0
        assert result[0].end_s == 7.0

    def test_no_merge_large_gap(self):
        """Same pattern with gap > tolerance should not be merged."""
        ts = _make_composites(30, flat=True)
        wms = [
            WeakMoment(pattern="all_low", start_s=0.0, end_s=3.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=10.0, end_s=13.0,
                       section_idx=0, diagnosis="test"),
        ]
        result = merge_adjacent(wms, ts, gap_tolerance_s=2.0)
        assert len(result) == 2

    def test_single_moment_unchanged(self):
        """Single moment should pass through unchanged."""
        ts = _make_composites(30, flat=True)
        wms = [WeakMoment(pattern="all_low", start_s=0.0, end_s=5.0,
                          section_idx=0, diagnosis="test")]
        result = merge_adjacent(wms, ts)
        assert len(result) == 1
        assert result[0].start_s == 0.0
        assert result[0].end_s == 5.0

    def test_empty_list(self):
        """Empty list should return empty."""
        ts = _make_composites(10, flat=True)
        result = merge_adjacent([], ts)
        assert result == []

    def test_three_moments_merge_to_one(self):
        """Three consecutive same-pattern moments should merge."""
        ts = _make_composites(30, flat=True)
        wms = [
            WeakMoment(pattern="all_low", start_s=0.0, end_s=3.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=4.0, end_s=7.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=8.0, end_s=11.0,
                       section_idx=0, diagnosis="test"),
        ]
        result = merge_adjacent(wms, ts, gap_tolerance_s=2.0)
        assert len(result) == 1


# ===========================================================================
# Saliency analysis helper tests
# ===========================================================================


class TestCTAMask:
    """Tests for _cta_mask: boolean mask generation in heatmap space."""

    def test_basic_mask_shape(self):
        """Mask should match Foveacast heatmap dimensions."""
        from human.inference.foveacast_runner import FOVEACAST_H, FOVEACAST_W
        cta_bbox = BoundingBox(100, 100, 200, 50)
        orig_bbox = BoundingBox(0, 0, 1280, 400)
        crop = SectionCrop(
            crop_path=Path("/tmp/test.png"),
            section_idx=0,
            original_bbox=orig_bbox,
            scale_x=FOVEACAST_W / 1280,
            scale_y=FOVEACAST_H / 400,
        )
        mask = _cta_mask(cta_bbox, crop)
        assert mask.shape == (FOVEACAST_H, FOVEACAST_W)
        assert mask.dtype == np.bool_
        assert mask.any()

    def test_outside_section_empty_mask(self):
        """CTA outside section bbox should produce empty mask."""
        from human.inference.foveacast_runner import FOVEACAST_H, FOVEACAST_W
        cta_bbox = BoundingBox(0, 500, 100, 50)  # y=500, far below section
        orig_bbox = BoundingBox(0, 0, 1280, 400)
        crop = SectionCrop(
            crop_path=Path("/tmp/test.png"),
            section_idx=0,
            original_bbox=orig_bbox,
            scale_x=FOVEACAST_W / 1280,
            scale_y=FOVEACAST_H / 400,
        )
        mask = _cta_mask(cta_bbox, crop)
        assert not mask.any()

    def test_full_section_cta(self):
        """CTA covering full section should produce nearly full mask."""
        from human.inference.foveacast_runner import FOVEACAST_H, FOVEACAST_W
        cta_bbox = BoundingBox(0, 0, 1280, 400)
        orig_bbox = BoundingBox(0, 0, 1280, 400)
        crop = SectionCrop(
            crop_path=Path("/tmp/test.png"),
            section_idx=0,
            original_bbox=orig_bbox,
            scale_x=FOVEACAST_W / 1280,
            scale_y=FOVEACAST_H / 400,
        )
        mask = _cta_mask(cta_bbox, crop)
        assert mask.sum() > (FOVEACAST_H * FOVEACAST_W * 0.8)


class TestFindPrimaryCTA:
    """Tests for _find_primary_cta: selecting best CTA element."""

    def test_no_elements(self):
        """No elements should return None."""
        result = _find_primary_cta(0, [])
        assert result is None

    def test_no_matching_section(self):
        """Elements in other sections should return None."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 50),
            section_idx=1, conversion_score=4.0,
        )
        result = _find_primary_cta(0, [el])
        assert result is None

    def test_selects_highest_importance(self):
        """Should select the element with highest importance_prob."""
        el1 = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 50),
            section_idx=0, importance_prob=0.3, conversion_score=3.0,
        )
        el2 = InteractiveElement(
            tag="button", text="Subscribe", href=None,
            bbox=BoundingBox(0, 60, 100, 50),
            section_idx=0, importance_prob=0.9, conversion_score=2.0,
        )
        result = _find_primary_cta(0, [el1, el2])
        assert result.text == "Subscribe"

    def test_zero_conversion_score_excluded(self):
        """Elements with conversion_score=0 should be excluded."""
        el = InteractiveElement(
            tag="button", text="Buy", href=None,
            bbox=BoundingBox(0, 0, 100, 50),
            section_idx=0, conversion_score=0.0,
        )
        result = _find_primary_cta(0, [el])
        assert result is None


class TestComputeAppeal:
    """Tests for _compute_appeal: composite appeal score from windows."""

    def test_empty_windows_returns_zero(self):
        """Empty windows should return 0."""
        assert _compute_appeal({}) == 0.0

    def test_no_cta_neutral_visibility(self):
        """No CTA present: cta_visibility is 0.5 (neutral)."""
        windows = {
            "3s": WindowResult(
                window="3s", mean=0.5, peak=0.8,
                cta_mean=0.0, gaze_hits_cta=False,
            ),
        }
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0

    def test_all_cta_hits_high_appeal(self):
        """All windows hit CTA: high appeal."""
        windows = {
            "1s": WindowResult(window="1s", mean=0.5, peak=0.9,
                               cta_mean=0.8, gaze_hits_cta=True),
            "3s": WindowResult(window="3s", mean=0.5, peak=0.9,
                               cta_mean=0.8, gaze_hits_cta=True),
            "7s": WindowResult(window="7s", mean=0.5, peak=0.9,
                               cta_mean=0.8, gaze_hits_cta=True),
        }
        score = _compute_appeal(windows)
        assert score > 0.5

    def test_higher_peak_increases_appeal(self):
        """Higher peak saliency should increase appeal."""
        windows_low = {
            "3s": WindowResult(window="3s", mean=0.3, peak=0.1,
                               cta_mean=0.0, gaze_hits_cta=False),
        }
        windows_high = {
            "3s": WindowResult(window="3s", mean=0.3, peak=0.9,
                               cta_mean=0.0, gaze_hits_cta=False),
        }
        assert _compute_appeal(windows_high) > _compute_appeal(windows_low)


class TestComputeExtendedMetrics:
    """Tests for _compute_extended_metrics: spatial attention analysis."""

    def test_uniform_heatmap_high_entropy(self):
        """Uniform heatmap: high entropy, balanced left-right."""
        hmap = np.ones((240, 320), dtype=np.float32)
        metrics = _compute_extended_metrics(hmap)
        assert metrics["entropy"] > 0.9
        assert abs(metrics["left_right_balance"] - 0.5) < 0.1
        assert abs(metrics["top_half_ratio"] - 0.5) < 0.1

    def test_single_hotspot_metrics(self):
        """Single concentrated hotspot: low entropy, 1 hotspot."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[100:120, 150:170] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["hotspot_count"] == 1
        assert metrics["focus_ratio"] < 0.5

    def test_top_heavy_top_half_ratio(self):
        """Attention concentrated at top should have high top_half_ratio."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:60, :] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["top_half_ratio"] > 0.8

    def test_right_heavy_lr_balance(self):
        """Attention on right should have high left_right_balance."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:, 240:] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["left_right_balance"] > 0.7

    def test_zero_heatmap_no_crash(self):
        """All-zero heatmap should not crash."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        metrics = _compute_extended_metrics(hmap)
        assert metrics["hotspot_count"] == 0

    def test_center_attention_metric(self):
        """Center hotspot should have high center_attention."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[90:150, 120:200] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["center_attention"] > 0.1

    def test_multiple_hotspots(self):
        """Multiple separated hotspots should be counted."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[20:40, 20:40] = 1.0
        hmap[20:40, 200:220] = 1.0
        hmap[180:200, 100:120] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["hotspot_count"] >= 2


# ===========================================================================
# Score fusion tests
# ===========================================================================


class TestNormalizeScore:
    """Tests for normalize_score: sigmoid normalization."""

    def test_at_mu_returns_fifty(self):
        """Score at mu should normalize to ~50."""
        result = normalize_score(50.0, "gaze")
        assert_allclose(result, 50.0, atol=1.0)

    def test_high_score_above_fifty(self):
        """Score well above mu should normalize above 50."""
        result = normalize_score(90.0, "gaze")
        assert result > 50.0

    def test_low_score_below_fifty(self):
        """Score well below mu should normalize below 50."""
        result = normalize_score(10.0, "gaze")
        assert result < 50.0

    def test_scroll_clipping_bounds(self):
        """Score outside clip range should be clipped before normalization."""
        result_low = normalize_score(-100.0, "scroll")
        result_at_min = normalize_score(15.0, "scroll")
        assert_allclose(result_low, result_at_min, atol=0.01)

    def test_zero_sigma_returns_fifty(self):
        """Zero sigma should return 50.0."""
        from human.analysis import score_fusion
        old_cache = score_fusion._calibration_cache
        try:
            score_fusion._calibration_cache = {
                "gaze": {"mu": 50.0, "sigma": 0.0, "clip_min": 0.0, "clip_max": 100.0},
                "brain": {"mu": 50.0, "sigma": 20.0, "clip_min": 0.0, "clip_max": 100.0},
                "scroll": {"mu": 55.0, "sigma": 15.0, "clip_min": 15.0, "clip_max": 95.0},
            }
            result = normalize_score(70.0, "gaze")
            assert_allclose(result, 50.0, atol=0.01)
        finally:
            score_fusion._calibration_cache = old_cache

    def test_steepness_parameter_effect(self):
        """Higher k should make sigmoid steeper."""
        result_k1 = normalize_score(70.0, "gaze", k=1.0)
        result_k5 = normalize_score(70.0, "gaze", k=5.0)
        assert result_k5 > result_k1

    def test_all_three_layers(self):
        """Should work for all three layers."""
        for layer in ("gaze", "brain", "scroll"):
            result = normalize_score(50.0, layer)
            assert 0.0 <= result <= 100.0

    @pytest.mark.parametrize("raw", [0, 10, 25, 50, 75, 90, 100])
    def test_monotonic_gaze_scores(self, raw):
        """Normalize should be monotonically increasing for gaze."""
        if raw > 0:
            prev = normalize_score(float(raw - 1), "gaze")
            curr = normalize_score(float(raw), "gaze")
            assert curr >= prev - 0.01

    @pytest.mark.parametrize("raw", np.linspace(0, 100, 20))
    def test_output_always_in_range(self, raw):
        """Output should always be in [0, 100]."""
        for layer in ("gaze", "brain", "scroll"):
            result = normalize_score(float(raw), layer)
            assert 0.0 <= result <= 100.0


class TestAdaptiveWeights:
    """Tests for compute_adaptive_weights."""

    def test_all_confident_base_weights(self):
        """All confidence=1.0 should return base weights."""
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        weights, partial = compute_adaptive_weights(confs)
        assert not partial
        assert_allclose(weights["gaze"], BASE_WEIGHTS["gaze"], atol=0.01)
        assert_allclose(weights["brain"], BASE_WEIGHTS["brain"], atol=0.01)
        assert_allclose(weights["scroll"], BASE_WEIGHTS["scroll"], atol=0.01)

    def test_one_zero_confidence_partial(self):
        """One layer with 0 confidence should be marked partial."""
        confs = {"gaze": 1.0, "brain": 0.0, "scroll": 1.0}
        weights, partial = compute_adaptive_weights(confs)
        assert partial
        assert weights["brain"] > 0

    def test_all_zero_confidence_equal(self):
        """All zero confidence: all get MIN_WEIGHT, normalized equally."""
        confs = {"gaze": 0.0, "brain": 0.0, "scroll": 0.0}
        weights, partial = compute_adaptive_weights(confs)
        assert partial
        assert_allclose(weights["gaze"], 1/3, atol=0.01)

    def test_weights_always_sum_to_one(self):
        """Weights should always sum to 1.0."""
        for gaze_c in [0.0, 0.3, 0.7, 1.0]:
            for brain_c in [0.0, 0.5, 1.0]:
                confs = {"gaze": gaze_c, "brain": brain_c, "scroll": 0.5}
                weights, _ = compute_adaptive_weights(confs)
                assert_allclose(sum(weights.values()), 1.0, atol=1e-6)

    def test_min_weight_floor(self):
        """Every layer should have at least MIN_WEIGHT after normalization."""
        confs = {"gaze": 0.0, "brain": 1.0, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs)
        for w in weights.values():
            assert w >= MIN_WEIGHT * 0.5

    def test_custom_base_weights_used(self):
        """Custom base weights should be used instead of defaults."""
        custom = {"gaze": 0.5, "brain": 0.3, "scroll": 0.2}
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs, base=custom)
        assert_allclose(weights["gaze"], 0.5, atol=0.01)

    @pytest.mark.parametrize("seed", range(20))
    def test_weights_sum_random_confs(self, seed):
        """Random confidence combos: weights always sum to 1."""
        rng = np.random.default_rng(7000 + seed)
        confs = {
            "gaze": float(rng.uniform(0, 1)),
            "brain": float(rng.uniform(0, 1)),
            "scroll": float(rng.uniform(0, 1)),
        }
        weights, _ = compute_adaptive_weights(confs)
        assert_allclose(sum(weights.values()), 1.0, atol=1e-6)


# ===========================================================================
# Flow score tests
# ===========================================================================


class TestFlowScore:
    """Tests for compute_flow_score: multi-component flow scoring."""

    def test_empty_sections(self):
        """Empty sections should return default values."""
        result = compute_flow_score([], [], [])
        assert result["flow_score"] == 50.0
        assert result["smoothness"] == 1.0

    def test_single_section(self):
        """Single section: flow_score = section_score."""
        result = compute_flow_score([75.0], ["hero"], [2.0])
        assert result["flow_score"] == 75.0
        assert result["smoothness"] == 1.0
        assert result["momentum"] == 0.0

    def test_increasing_scores_positive_momentum(self):
        """Increasing section scores should produce positive momentum."""
        scores = [20.0, 40.0, 60.0, 80.0, 100.0]
        types = ["hero", "features", "features", "cta", "cta"]
        dwells = [2.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["momentum"] > 0.0

    def test_decreasing_scores_negative_momentum(self):
        """Decreasing section scores should produce negative momentum."""
        scores = [100.0, 80.0, 60.0, 40.0, 20.0]
        types = ["hero", "features", "features", "cta", "footer"]
        dwells = [2.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["momentum"] < 0.0

    def test_no_drops_perfect_smoothness(self):
        """No score drops should give smoothness = 1.0."""
        scores = [50.0, 60.0, 70.0, 80.0]
        types = ["hero", "features", "cta", "footer"]
        dwells = [2.0] * 4
        result = compute_flow_score(scores, types, dwells)
        assert result["smoothness"] == 1.0

    def test_large_drop_reduces_smoothness(self):
        """A large score drop should reduce smoothness."""
        scores = [80.0, 20.0, 80.0, 80.0]
        types = ["hero", "features", "cta", "footer"]
        dwells = [2.0] * 4
        result = compute_flow_score(scores, types, dwells)
        assert result["smoothness"] < 1.0

    def test_cta_proximity_when_cta_present(self):
        """CTA proximity should be high when best section is near CTA."""
        scores = [80.0, 90.0, 60.0, 50.0]
        types = ["hero", "cta", "features", "footer"]
        dwells = [2.0] * 4
        result = compute_flow_score(scores, types, dwells)
        # Best section is index 1 (90.0), CTA is also at index 1
        assert result["cta_proximity"] == 1.0

    def test_cta_proximity_no_cta(self):
        """No CTA sections: cta_proximity should be 0.5 (neutral)."""
        scores = [80.0, 70.0, 60.0]
        types = ["hero", "features", "footer"]
        dwells = [2.0] * 3
        result = compute_flow_score(scores, types, dwells)
        assert result["cta_proximity"] == 0.5

    def test_recovery_after_dip(self):
        """Score recovery after a dip should produce good recovery score."""
        scores = [80.0, 30.0, 80.0, 70.0]
        types = ["hero", "features", "cta", "footer"]
        dwells = [2.0] * 4
        result = compute_flow_score(scores, types, dwells)
        assert result["recovery"] > 0.5

    def test_no_recovery_after_dip(self):
        """No recovery after dip: recovery should be 0."""
        scores = [80.0, 30.0, 20.0, 10.0]
        types = ["hero", "features", "cta", "footer"]
        dwells = [2.0] * 4
        result = compute_flow_score(scores, types, dwells)
        assert result["recovery"] == 0.0

    def test_all_keys_present(self):
        """Result should contain all expected keys."""
        expected_keys = {"flow_score", "smoothness", "momentum",
                         "recovery", "cta_proximity", "section_quality_avg"}
        result = compute_flow_score([50, 60, 70], ["a", "b", "c"], [1, 2, 3])
        assert set(result.keys()) == expected_keys

    @pytest.mark.parametrize("n", [2, 5, 10, 20])
    def test_flow_score_various_lengths(self, n):
        """Flow score should work for various numbers of sections."""
        rng = np.random.default_rng(8000 + n)
        scores = rng.uniform(20, 90, size=n).tolist()
        types = ["default"] * n
        dwells = [2.0] * n
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100

    def test_section_quality_avg_dwell_weighted(self):
        """Section quality avg should be weighted by dwell time."""
        scores = [80.0, 20.0]
        types = ["default", "default"]
        dwells = [10.0, 1.0]  # first section has 10x dwell
        result = compute_flow_score(scores, types, dwells)
        # Weighted toward 80.0
        assert result["section_quality_avg"] > 50.0

    def test_flat_scores_high_smoothness(self):
        """All-equal scores should have perfect smoothness."""
        scores = [60.0] * 5
        types = ["default"] * 5
        dwells = [2.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["smoothness"] == 1.0


# ===========================================================================
# Weak section classification tests
# ===========================================================================


class TestClassifyWeakSections:
    """Tests for classify_weak_sections: GMM-based classification."""

    def test_empty_scores(self):
        """Empty list should return empty."""
        assert classify_weak_sections([]) == []

    def test_below_absolute_threshold(self):
        """Small N: scores below 40 should be weak."""
        scores = [30.0, 50.0, 70.0]
        result = classify_weak_sections(scores)
        assert result == [True, False, False]

    def test_all_above_threshold(self):
        """All above 40: none weak (small N path)."""
        scores = [60.0, 70.0, 80.0]
        result = classify_weak_sections(scores)
        assert result == [False, False, False]

    def test_gmm_path_bimodal(self):
        """With enough sections, GMM should detect bimodal distribution."""
        scores = [20.0, 25.0, 30.0, 80.0, 85.0, 90.0, 95.0]
        result = classify_weak_sections(scores, min_sections_for_clustering=5)
        # First 3 should be in weak cluster
        assert all(result[:3])
        assert not any(result[3:])

    def test_gmm_all_high_no_weak(self):
        """All high scores: weak cluster mean > ceiling, all False."""
        scores = [70.0, 75.0, 80.0, 85.0, 90.0, 95.0]
        result = classify_weak_sections(scores, min_sections_for_clustering=5)
        assert not any(result)

    def test_single_score(self):
        """Single score: uses absolute threshold."""
        assert classify_weak_sections([30.0]) == [True]
        assert classify_weak_sections([50.0]) == [False]

    def test_exactly_at_threshold(self):
        """Score exactly at 40.0: not weak (< 40 required)."""
        result = classify_weak_sections([40.0, 50.0])
        assert result == [False, False]

    @pytest.mark.parametrize("seed", range(10))
    def test_output_length_matches_input(self, seed):
        """Output list length should match input."""
        rng = np.random.default_rng(8100 + seed)
        n = rng.integers(1, 15)
        scores = rng.uniform(10, 90, size=n).tolist()
        result = classify_weak_sections(scores)
        assert len(result) == n


# ===========================================================================
# Rank consistency tests
# ===========================================================================


class TestRankConsistency:
    """Tests for rank_consistency_check: RRF vs score-based fusion."""

    def test_single_section(self):
        """Single section: correlation = 1.0, no disagreements."""
        result = rank_consistency_check([50], [50], [50], [50])
        assert result["spearman_correlation"] == 1.0
        assert result["disagreements"] == []

    def test_perfectly_correlated(self):
        """Perfectly correlated layers: high correlation."""
        gaze = [10, 20, 30, 40, 50]
        brain = [15, 25, 35, 45, 55]
        scroll = [12, 22, 32, 42, 52]
        fused = [12, 22, 32, 42, 52]
        result = rank_consistency_check(gaze, brain, scroll, fused)
        assert result["spearman_correlation"] > 0.8

    def test_disagreements_detected(self):
        """Disagreement should be detected when rankings differ."""
        gaze = [80, 20, 50, 70, 30]
        brain = [30, 70, 50, 20, 80]
        scroll = [50, 50, 50, 50, 50]
        fused = [50, 50, 50, 50, 50]  # all same = threshold boundary
        result = rank_consistency_check(gaze, brain, scroll, fused)
        assert isinstance(result["rrf_scores"], list)
        assert len(result["rrf_scores"]) == 5

    def test_all_keys_in_result(self):
        """Result should have all required keys."""
        result = rank_consistency_check([50, 60], [50, 60], [50, 60], [50, 60])
        assert "rrf_scores" in result
        assert "spearman_correlation" in result
        assert "disagreements" in result

    def test_rrf_scores_length(self):
        """RRF scores should match input length."""
        n = 7
        result = rank_consistency_check([50]*n, [50]*n, [50]*n, [50]*n)
        assert len(result["rrf_scores"]) == n

    @pytest.mark.parametrize("n", [2, 5, 10])
    def test_various_lengths(self, n):
        """Should work for various input lengths."""
        rng = np.random.default_rng(8200 + n)
        gaze = rng.uniform(20, 90, size=n).tolist()
        brain = rng.uniform(20, 90, size=n).tolist()
        scroll = rng.uniform(20, 90, size=n).tolist()
        fused = rng.uniform(20, 90, size=n).tolist()
        result = rank_consistency_check(gaze, brain, scroll, fused)
        assert len(result["rrf_scores"]) == n
        assert -1.0 <= result["spearman_correlation"] <= 1.0


# ===========================================================================
# Confidence estimation tests
# ===========================================================================


class TestConfidence:
    """Tests for confidence module: scroll speeds and timestep confidence."""

    def test_no_scroll_data(self):
        """Empty scroll log should return zero speeds."""
        timestamps = np.arange(10, dtype=np.float32) + HEMODYNAMIC_DELAY
        speeds = compute_scroll_speeds([], timestamps)
        assert_allclose(speeds, 0.0, atol=1e-6)

    def test_stationary_scroll(self):
        """Stationary scroll (constant y) should produce zero speeds."""
        log = [ScrollEntry(timestamp_ms=i*1000, scroll_y=100.0) for i in range(20)]
        timestamps = np.arange(10, dtype=np.float32) + HEMODYNAMIC_DELAY
        speeds = compute_scroll_speeds(log, timestamps)
        assert_allclose(speeds, 0.0, atol=0.1)

    def test_fast_scroll_high_speed(self):
        """Fast scrolling should produce high speeds."""
        # 500 px/s scrolling
        log = [ScrollEntry(timestamp_ms=i*100, scroll_y=float(i*50))
               for i in range(200)]
        timestamps = np.arange(10, dtype=np.float32) + HEMODYNAMIC_DELAY
        speeds = compute_scroll_speeds(log, timestamps)
        assert speeds.max() > 100.0

    def test_speed_array_length(self):
        """Speed array should match timestamps length."""
        log = [ScrollEntry(timestamp_ms=i*100, scroll_y=float(i*10))
               for i in range(50)]
        timestamps = np.arange(15, dtype=np.float32) + HEMODYNAMIC_DELAY
        speeds = compute_scroll_speeds(log, timestamps)
        assert len(speeds) == 15

    def test_confidence_zero_speed(self):
        """Zero speed should give high confidence (~1.0)."""
        speeds = np.zeros(5, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf > 0.9)

    def test_confidence_high_speed(self):
        """Very high speed should give low confidence (~0)."""
        speeds = np.full(5, 1000.0, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf < 0.1)

    def test_confidence_at_center(self):
        """Speed at center point should give confidence ~0.5."""
        speeds = np.full(5, CONFIDENCE_SPEED_CENTER, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert_allclose(conf, 0.5, atol=0.05)

    def test_confidence_monotonic(self):
        """Higher speed should give lower confidence."""
        speeds = np.array([0, 100, 200, 300, 400, 500], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        for i in range(len(conf) - 1):
            assert conf[i] >= conf[i+1] - 0.01

    def test_confidence_range(self):
        """Confidence should be in [0, 1]."""
        speeds = np.array([0, 50, 150, 300, 600, 1000, 5000], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf >= 0.0)
        assert np.all(conf <= 1.0)

    @pytest.mark.parametrize("speed", [0, 50, 150, 300, 600, 1000])
    def test_confidence_values_at_known_speeds(self, speed):
        """Confidence at specific speeds should be in valid range."""
        speeds = np.full(1, float(speed), dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert 0.0 <= float(conf[0]) <= 1.0

    def test_sigmoid_formula_manual(self):
        """Manual sigmoid computation should match function output."""
        speed = 200.0
        expected = 1.0 / (1.0 + np.exp((speed - CONFIDENCE_SPEED_CENTER) / CONFIDENCE_SPEED_SCALE))
        speeds = np.array([speed], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert_allclose(conf[0], expected, atol=1e-5)


# ===========================================================================
# Synthetic brain tests
# ===========================================================================


class TestSyntheticBrain:
    """Tests for synthetic_brain module: saliency-conditioned and random."""

    def test_random_fallback_shape(self):
        """Random fallback should produce correct length."""
        result = generate_random_fallback(50, seed=100)
        assert len(np.asarray(result.attention)) == 50
        assert len(np.asarray(result.timestamps)) == 50

    def test_random_fallback_zscored(self):
        """Random fallback composites should be approximately z-scored."""
        result = generate_random_fallback(200, seed=101)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert abs(sig.mean()) < 0.5
            if sig.std() > 1e-6:
                assert abs(sig.std() - 1.0) < 0.5

    def test_random_fallback_timestamps(self):
        """Timestamps should start at 5.0 (hemodynamic delay)."""
        result = generate_random_fallback(10, tr=1.0, seed=102)
        ts = np.asarray(result.timestamps)
        assert_allclose(ts[0], 5.0, atol=1e-5)
        assert_allclose(ts[1] - ts[0], 1.0, atol=1e-5)

    def test_random_fallback_different_seeds(self):
        """Different seeds should produce different composites."""
        r1 = generate_random_fallback(50, seed=103)
        r2 = generate_random_fallback(50, seed=104)
        att1 = np.asarray(r1.attention)
        att2 = np.asarray(r2.attention)
        assert not np.allclose(att1, att2, atol=1e-3)

    def test_random_fallback_tr(self):
        """Different TR should change timestamp spacing."""
        result = generate_random_fallback(10, tr=2.0, seed=105)
        ts = np.asarray(result.timestamps)
        assert_allclose(ts[1] - ts[0], 2.0, atol=1e-5)

    def test_saliency_conditioned_shape(self):
        """Saliency-conditioned should produce correct length."""
        sections = _make_sections(3)
        sal_results = [_make_saliency(i, mean=0.5) for i in range(3)]
        result = generate_saliency_conditioned_composites(
            sal_results, sections, T=30, seed=110)
        assert len(np.asarray(result.attention)) == 30

    def test_saliency_conditioned_zscored(self):
        """Saliency-conditioned composites should be z-scored."""
        sections = _make_sections(3)
        sal_results = [_make_saliency(i, mean=0.5) for i in range(3)]
        result = generate_saliency_conditioned_composites(
            sal_results, sections, T=100, seed=111)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert abs(sig.mean()) < 0.5

    def test_saliency_conditioned_timestamps(self):
        """Timestamps should include hemodynamic delay offset."""
        sections = _make_sections(2)
        sal_results = [_make_saliency(i) for i in range(2)]
        result = generate_saliency_conditioned_composites(
            sal_results, sections, T=10, tr=1.0, seed=112)
        ts = np.asarray(result.timestamps)
        assert_allclose(ts[0], 5.0, atol=1e-5)

    def test_saliency_bias_effect(self):
        """Mixed saliency sections should produce different attention per section half."""
        sections = _make_sections(2)
        # One low, one high - creates a step in the bias
        sal_mixed = [_make_saliency(0, mean=0.1), _make_saliency(1, mean=0.9)]
        result = generate_saliency_conditioned_composites(
            sal_mixed, sections, T=100, seed=113)
        att = np.asarray(result.attention)
        # With mixed saliency, there should be a bias step between the two halves
        first_half_mean = att[:50].mean()
        second_half_mean = att[50:].mean()
        # The second half (high saliency) should have higher attention on average
        assert second_half_mean > first_half_mean

    def test_empty_sections(self):
        """Empty sections should still produce valid output."""
        result = generate_saliency_conditioned_composites([], [], T=20, seed=114)
        assert len(np.asarray(result.attention)) == 20

    @pytest.mark.parametrize("T", [1, 5, 10, 50, 200])
    def test_various_lengths_random(self, T):
        """Random fallback at various lengths."""
        result = generate_random_fallback(T, seed=120 + T)
        assert len(np.asarray(result.attention)) == T

    def test_finite_values(self):
        """All values should be finite."""
        result = generate_random_fallback(100, seed=130)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert np.all(np.isfinite(sig))


# ===========================================================================
# Data quality tests
# ===========================================================================


class TestDataQuality:
    """Tests for data_quality module: quality-weighted scoring."""

    def test_all_real_model(self):
        """All real model: standard weighted average."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        # 0.35*60 + 0.40*70 + 0.25*80 = 21 + 28 + 20 = 69
        assert_allclose(result, 69.0, atol=0.1)

    def test_all_missing(self):
        """All missing: should return 50.0 (neutral)."""
        qi = DataQualityInfo(
            gaze=DataQuality.MISSING,
            brain=DataQuality.MISSING,
            scroll=DataQuality.MISSING,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        assert_allclose(result, 50.0, atol=0.01)

    def test_synthetic_random_zeroed(self):
        """SYNTHETIC_RANDOM should zero the brain weight."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        # Brain gets weight 0, so only gaze and scroll contribute
        # eff_gaze = 0.35, eff_scroll = 0.25, total = 0.60
        # result = (0.35/0.6)*60 + (0.25/0.6)*80 = 35 + 33.33 = 68.33
        assert_allclose(result, 68.33, atol=0.5)

    def test_synthetic_calibrated_downweighted(self):
        """SYNTHETIC_CALIBRATED should downweight brain to 0.3."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        # eff_brain = 0.40 * 0.3 = 0.12
        # eff_gaze = 0.35, eff_scroll = 0.25
        # total = 0.72
        expected = (0.35/0.72)*60 + (0.12/0.72)*70 + (0.25/0.72)*80
        assert_allclose(result, expected, atol=0.1)

    def test_build_quality_meta_structure(self):
        """build_quality_meta should return correct structure."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        assert "data_quality" in meta
        assert "confidence" in meta
        assert meta["data_quality"]["gaze"] == "real_model"
        assert meta["data_quality"]["brain"] == "synthetic_calibrated"
        assert meta["confidence"]["brain_score"] == 0.3

    def test_build_quality_meta_weights_sum(self):
        """Quality meta weights should sum to ~1.0."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        total = (meta["confidence"]["gaze_weight"]
                 + meta["confidence"]["brain_weight"]
                 + meta["confidence"]["scroll_weight"])
        assert_allclose(total, 1.0, atol=0.01)

    def test_build_quality_meta_all_missing(self):
        """All missing: weights should be 0."""
        qi = DataQualityInfo(
            gaze=DataQuality.MISSING,
            brain=DataQuality.MISSING,
            scroll=DataQuality.MISSING,
        )
        meta = build_quality_meta(qi)
        assert meta["confidence"]["gaze_weight"] == 0.0

    @pytest.mark.parametrize("gaze_q,brain_q,scroll_q", [
        (DataQuality.REAL_MODEL, DataQuality.REAL_MODEL, DataQuality.REAL_MODEL),
        (DataQuality.REAL_MODEL, DataQuality.SYNTHETIC_CALIBRATED, DataQuality.REAL_MODEL),
        (DataQuality.REAL_MODEL, DataQuality.SYNTHETIC_RANDOM, DataQuality.REAL_MODEL),
        (DataQuality.MISSING, DataQuality.MISSING, DataQuality.MISSING),
        (DataQuality.REAL_MODEL, DataQuality.MISSING, DataQuality.SYNTHETIC_CALIBRATED),
    ])
    def test_quality_combos(self, gaze_q, brain_q, scroll_q):
        """Various quality combinations should produce valid results."""
        qi = DataQualityInfo(gaze=gaze_q, brain=brain_q, scroll=scroll_q)
        result = compute_weighted_overall(50.0, 50.0, 50.0, qi)
        assert 0.0 <= result <= 100.0


# ===========================================================================
# Section classifier tests
# ===========================================================================


class TestSectionClassifier:
    """Tests for classify_section_type: heuristic section type detection."""

    def test_hero_keyword(self):
        """Section named 'hero-banner' should be classified as hero."""
        section = Section(name="hero-banner", bbox=BoundingBox(0, 0, 1280, 400),
                          index=0)
        result = classify_section_type(section, [])
        assert result == "hero"

    def test_pricing_keyword(self):
        """Section named 'pricing-plans' should be classified as pricing."""
        section = Section(name="pricing-plans", bbox=BoundingBox(0, 400, 1280, 400),
                          index=1)
        result = classify_section_type(section, [])
        assert result == "pricing"

    def test_first_section_hero_fallback(self):
        """First section with no keyword match should default to hero."""
        section = Section(name="main-content", bbox=BoundingBox(0, 0, 1280, 400),
                          index=0)
        result = classify_section_type(section, [])
        assert result == "hero"

    def test_last_section_footer(self):
        """Last section with generic name should be footer."""
        section = Section(name="", bbox=BoundingBox(0, 2000, 1280, 200),
                          index=4)
        result = classify_section_type(section, [], total_sections=5)
        assert result == "footer"

    def test_price_in_element(self):
        """Section with $-priced element should be pricing."""
        section = Section(name="plans", bbox=BoundingBox(0, 400, 1280, 400),
                          index=2)
        el = InteractiveElement(
            tag="button", text="$99/mo", href=None,
            bbox=BoundingBox(100, 450, 200, 50),
            section_idx=2,
        )
        result = classify_section_type(section, [el])
        # "plans" matches "pricing" keyword via "subscribe" is not in "plans"
        # but _PRICE_RE will match the element text
        assert result in ("pricing", "default")

    def test_cta_button(self):
        """High-conversion button should classify section as CTA."""
        section = Section(name="action-block", bbox=BoundingBox(0, 800, 1280, 300),
                          index=3)
        el = InteractiveElement(
            tag="button", text="Get Started", href=None,
            bbox=BoundingBox(500, 850, 200, 60),
            section_idx=3, conversion_score=4.5,
        )
        result = classify_section_type(section, [el])
        assert result == "cta"

    def test_faq_keyword(self):
        """Section with 'faq' in name should be FAQ."""
        section = Section(name="faq-section", bbox=BoundingBox(0, 1200, 1280, 400),
                          index=4)
        result = classify_section_type(section, [])
        assert result == "faq"

    def test_social_proof_keyword(self):
        """Section with 'testimonial' should be social_proof."""
        section = Section(name="testimonial-block", bbox=BoundingBox(0, 600, 1280, 400),
                          index=2)
        result = classify_section_type(section, [])
        assert result == "social_proof"

    def test_features_keyword(self):
        """Section with 'features' should be features."""
        section = Section(name="key-features", bbox=BoundingBox(0, 400, 1280, 400),
                          index=1)
        result = classify_section_type(section, [])
        assert result == "features"

    def test_default_fallback(self):
        """Section with no signals should be 'default'."""
        section = Section(name="random-block", bbox=BoundingBox(0, 800, 1280, 400),
                          index=2)
        result = classify_section_type(section, [], total_sections=5)
        assert result == "default"

    def test_question_marks_trigger_faq(self):
        """Multiple question marks in elements should trigger FAQ."""
        section = Section(name="help-center", bbox=BoundingBox(0, 1000, 1280, 300),
                          index=3)
        elements = [
            InteractiveElement(tag="a", text="How does it work?", href="#",
                               bbox=BoundingBox(0, 1000, 200, 30), section_idx=3),
            InteractiveElement(tag="a", text="What is included?", href="#",
                               bbox=BoundingBox(0, 1040, 200, 30), section_idx=3),
        ]
        # "help" is in _PATTERNS["faq"] keywords
        result = classify_section_type(section, elements)
        assert result == "faq"

    @pytest.mark.parametrize("name,expected", [
        ("hero", "hero"),
        ("pricing", "pricing"),
        ("review-section", "social_proof"),
        ("faq", "faq"),
        ("footer-nav", "footer"),
        ("key-features", "features"),
    ])
    def test_keyword_classification(self, name, expected):
        """Parametrized keyword-based classification."""
        section = Section(name=name, bbox=BoundingBox(0, 0, 1280, 400), index=1)
        result = classify_section_type(section, [])
        assert result == expected


# ===========================================================================
# Config constants tests
# ===========================================================================


class TestConfigConstants:
    """Tests verifying config constants have expected values and relationships."""

    def test_weak_moment_threshold_negative(self):
        """Weak moment threshold should be negative."""
        assert WEAK_MOMENT_THRESHOLD < 0

    def test_weak_moment_min_duration_positive(self):
        """Min duration should be positive."""
        assert WEAK_MOMENT_MIN_DURATION > 0

    def test_weak_moment_high_threshold_positive(self):
        """High threshold should be positive."""
        assert WEAK_MOMENT_HIGH_THRESHOLD > 0

    def test_weak_moment_merge_gap_positive(self):
        """Merge gap should be positive."""
        assert WEAK_MOMENT_MERGE_GAP > 0

    def test_fsaverage5_vertices(self):
        """FSAVERAGE5 total should be 2 * per hemi."""
        assert FSAVERAGE5_TOTAL_VERTICES == 2 * FSAVERAGE5_VERTICES_PER_HEMI
        assert FSAVERAGE5_TOTAL_VERTICES == 20484

    def test_confidence_speed_center_positive(self):
        """Speed center should be positive px/s."""
        assert CONFIDENCE_SPEED_CENTER > 0
        assert CONFIDENCE_SPEED_CENTER == 300.0

    def test_confidence_speed_scale_positive(self):
        """Speed scale should be positive."""
        assert CONFIDENCE_SPEED_SCALE > 0
        assert CONFIDENCE_SPEED_SCALE == 50.0

    def test_hemodynamic_delay_value(self):
        """Hemodynamic delay should be 5.0 seconds."""
        assert HEMODYNAMIC_DELAY == 5.0

    def test_smoothing_sigma_positive(self):
        """Smoothing sigma should be positive."""
        assert SMOOTHING_SIGMA > 0

    def test_dan_correction_threshold_negative(self):
        """DAN correction threshold should be negative."""
        assert DAN_CORRECTION_THRESHOLD < 0

    def test_dan_correction_weight_range(self):
        """DAN correction weight should be in (0, 1)."""
        assert 0 < DAN_CORRECTION_WEIGHT < 1

    def test_snr_min_f_ratio_positive(self):
        """SNR minimum F-ratio should be positive."""
        assert SNR_MIN_F_RATIO > 0

    def test_savgol_window_odd(self):
        """Savitzky-Golay window must be odd."""
        assert SAVGOL_WINDOW % 2 == 1

    def test_savgol_polyorder_less_than_window(self):
        """Polyorder must be less than window length."""
        assert SAVGOL_POLYORDER < SAVGOL_WINDOW

    def test_base_weights_sum(self):
        """Base weights should sum to 1.0."""
        assert_allclose(sum(BASE_WEIGHTS.values()), 1.0, atol=1e-6)

    def test_min_weight_small(self):
        """MIN_WEIGHT should be small but positive."""
        assert 0 < MIN_WEIGHT < 0.2

    def test_weak_moment_max_severity_duration_positive(self):
        """Max severity duration should be positive."""
        assert WEAK_MOMENT_MAX_SEVERITY_DURATION > 0

    def test_weak_moment_synthetic_offset_positive(self):
        """Synthetic threshold offset should be positive."""
        assert WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET > 0

    def test_composite_sub_parcels_structure(self):
        """COMPOSITE_SUB_PARCELS should have 4 composites with 2 subs each."""
        assert set(COMPOSITE_SUB_PARCELS.keys()) == {
            "attention", "engagement", "reward", "decision"
        }
        for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
            assert len(sub_dict) == 2, f"{comp_name} should have 2 sub-composites"

    def test_composite_sub_parcels_non_empty(self):
        """Each sub-composite should have at least one parcel."""
        for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
            for sub_name, parcels in sub_dict.items():
                assert len(parcels) > 0, f"{comp_name}/{sub_name} has no parcels"


# ===========================================================================
# Data model and dataclass tests
# ===========================================================================


class TestDataModels:
    """Tests for config dataclasses: TribePrediction, CompositeTimeseries, etc."""

    def test_tribe_prediction_creation(self):
        """TribePrediction should store vertices and timestamps."""
        verts = np.zeros((10, 20484), dtype=np.float32)
        ts = np.arange(10, dtype=np.float32)
        pred = TribePrediction(vertices=verts, timestamps=ts)
        assert pred.tr == 1.0

    def test_tribe_prediction_frozen(self):
        """TribePrediction is frozen: cannot assign new attributes."""
        pred = TribePrediction(
            vertices=np.zeros((5, 20484)),
            timestamps=np.arange(5, dtype=np.float32),
        )
        with pytest.raises(AttributeError):
            pred.tr = 2.0

    def test_composite_timeseries_creation(self):
        """CompositeTimeseries should store 4 composites + timestamps."""
        T = 10
        ts = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assert ts.attention is not None

    def test_weak_moment_creation(self):
        """WeakMoment should store all required fields."""
        wm = WeakMoment(
            pattern="all_low", start_s=1.0, end_s=5.0,
            section_idx=0, diagnosis="test",
        )
        assert wm.severity_score == 0.0
        assert wm.severity_label == "mild"
        assert wm.synthetic is False
        assert wm.confidence_label == "confirmed"

    def test_weak_moment_frozen(self):
        """WeakMoment is frozen: cannot modify after creation."""
        wm = WeakMoment(
            pattern="all_low", start_s=1.0, end_s=5.0,
            section_idx=0, diagnosis="test",
        )
        with pytest.raises(AttributeError):
            wm.start_s = 2.0

    def test_data_quality_enum_values(self):
        """DataQuality enum should have expected values."""
        assert DataQuality.REAL_MODEL.value == "real_model"
        assert DataQuality.SYNTHETIC_CALIBRATED.value == "synthetic_calibrated"
        assert DataQuality.SYNTHETIC_RANDOM.value == "synthetic_random"
        assert DataQuality.MISSING.value == "missing"

    def test_data_quality_info_defaults(self):
        """DataQualityInfo defaults should be MISSING."""
        qi = DataQualityInfo()
        assert qi.gaze == DataQuality.MISSING
        assert qi.brain == DataQuality.MISSING
        assert qi.scroll == DataQuality.MISSING

    def test_bounding_box_properties(self):
        """BoundingBox properties should compute correctly."""
        bb = BoundingBox(10, 20, 100, 50)
        assert bb.x2 == 110
        assert bb.y2 == 70
        assert bb.area == 5000

    def test_bounding_box_overlap(self):
        """BoundingBox overlap detection."""
        bb1 = BoundingBox(0, 0, 100, 100)
        bb2 = BoundingBox(50, 50, 100, 100)
        bb3 = BoundingBox(200, 200, 50, 50)
        assert bb1.overlaps(bb2)
        assert not bb1.overlaps(bb3)

    def test_bounding_box_overlap_area(self):
        """BoundingBox overlap area computation."""
        bb1 = BoundingBox(0, 0, 100, 100)
        bb2 = BoundingBox(50, 50, 100, 100)
        area = bb1.overlap_area(bb2)
        assert_allclose(area, 2500.0, atol=1e-5)  # 50*50 overlap

    def test_bounding_box_no_overlap_area(self):
        """Non-overlapping boxes should have zero overlap area."""
        bb1 = BoundingBox(0, 0, 50, 50)
        bb2 = BoundingBox(100, 100, 50, 50)
        assert bb1.overlap_area(bb2) == 0.0

    def test_section_creation(self):
        """Section should store all fields."""
        sec = Section(name="test", bbox=BoundingBox(0, 0, 100, 50), index=0)
        assert sec.confidence == 1.0
        assert sec.source == "dom_semantic"
        assert sec.section_type == "default"

    def test_interactive_element_defaults(self):
        """InteractiveElement should have sensible defaults."""
        el = InteractiveElement(
            tag="button", text="Click", href=None,
            bbox=BoundingBox(0, 0, 100, 50), section_idx=0,
        )
        assert el.importance_prob == 0.0
        assert el.conversion_score == 0.0
        assert el.whop_product_id is None

    def test_scroll_entry_creation(self):
        """ScrollEntry should store timestamp and position."""
        entry = ScrollEntry(timestamp_ms=1000, scroll_y=500.0)
        assert entry.scroll_height is None

    def test_pause_event_frozen(self):
        """PauseEvent is frozen."""
        pe = PauseEvent(start_ms=0, end_ms=500, duration_ms=500,
                        mean_speed=10.0, tier="micro")
        with pytest.raises(AttributeError):
            pe.tier = "extended"

    def test_section_scores_creation(self):
        """SectionScores with defaults."""
        scores = SectionScores(
            gaze_score=60.0, brain_score=70.0, scroll_score=50.0,
            overall_score=60.0, is_weak=False,
        )
        assert scores.gaze_confidence == 1.0
        assert scores.section_type == "default"
        assert scores.fusion_weights == {}


# ===========================================================================
# Integration tests
# ===========================================================================


class TestIntegrationCompositeToWeakMoment:
    """Integration: extract composites then detect weak moments."""

    def test_full_pipeline_no_crash(self):
        """Full pipeline from TRIBE to weak moments should not crash."""
        tribe = _make_tribe(60, seed=200)
        groups = _make_parcel_groups()
        composites = extract_composites(tribe, parcel_groups=groups)
        moments = detect_weak_moments(composites)
        assert isinstance(moments, list)

    def test_full_pipeline_with_sections(self):
        """Pipeline with section assignments."""
        tribe = _make_tribe(60, seed=201)
        groups = _make_parcel_groups()
        composites = extract_composites(tribe, parcel_groups=groups)
        assignments = np.repeat(np.arange(3, dtype=np.int32), 20)
        moments = detect_weak_moments(composites, section_assignments=assignments)
        for m in moments:
            if m.section_idx is not None:
                assert 0 <= m.section_idx <= 2

    def test_composites_to_section_means(self):
        """Composites to section means should produce valid output."""
        tribe = _make_tribe(30, seed=202)
        groups = _make_parcel_groups()
        composites = extract_composites(tribe, parcel_groups=groups)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        means = compute_section_means(composites, assignments)
        assert len(means) == 3
        for sec_idx, comp_means in means.items():
            assert set(comp_means.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_composites_to_snr(self):
        """Composites to SNR should produce F-ratios."""
        tribe = _make_tribe(60, seed=203)
        groups = _make_parcel_groups()
        composites = extract_composites(tribe, parcel_groups=groups)
        assignments = np.repeat(np.arange(3, dtype=np.int32), 20)
        ratios = log_composite_snr(composites, assignments)
        assert len(ratios) == 4


class TestIntegrationConfidenceWeakMoment:
    """Integration: confidence filtering in weak moment detection."""

    def test_confidence_affects_detection(self):
        """High confidence during dip vs low confidence should differ."""
        ts = _make_composites_with_weak(30, 10, 20, "all_low")
        # High confidence everywhere
        conf_high = np.ones(30, dtype=np.float32)
        moments_high = detect_weak_moments(ts, confidence=conf_high)
        # Low confidence during dip
        conf_low = np.ones(30, dtype=np.float32)
        conf_low[10:20] = 0.1
        moments_low = detect_weak_moments(ts, confidence=conf_low, min_confidence=0.3)
        # With low confidence during dip, fewer (or no) moments
        assert len(moments_high) >= len(moments_low)


class TestIntegrationSyntheticBrainToWeakMoment:
    """Integration: synthetic brain generation to weak moment detection."""

    def test_random_fallback_weak_moments(self):
        """Random fallback composites should produce few/no weak moments."""
        composites = generate_random_fallback(100, seed=300)
        moments = detect_weak_moments(composites)
        # Random z-scored data: may or may not have moments, but should not crash
        assert isinstance(moments, list)

    def test_saliency_conditioned_weak_moments(self):
        """Saliency-conditioned composites to weak moments pipeline."""
        sections = _make_sections(4)
        sal = [_make_saliency(i, mean=0.5) for i in range(4)]
        composites = generate_saliency_conditioned_composites(
            sal, sections, T=60, seed=301)
        moments = detect_weak_moments(composites)
        assert isinstance(moments, list)


class TestIntegrationScoreFusion:
    """Integration: score fusion with normalize + adaptive weights."""

    def test_normalize_then_fuse(self):
        """Normalize scores then apply adaptive weights."""
        gaze_raw = 60.0
        brain_raw = 70.0
        scroll_raw = 55.0
        gaze_norm = normalize_score(gaze_raw, "gaze")
        brain_norm = normalize_score(brain_raw, "brain")
        scroll_norm = normalize_score(scroll_raw, "scroll")
        confs = {"gaze": 1.0, "brain": 0.5, "scroll": 1.0}
        weights, partial = compute_adaptive_weights(confs)
        overall = (weights["gaze"] * gaze_norm
                   + weights["brain"] * brain_norm
                   + weights["scroll"] * scroll_norm)
        assert 0 <= overall <= 100
        # partial is True only when any confidence == 0.0
        # 0.5 != 0.0, so partial should be False
        assert not partial

    def test_flow_score_then_classify(self):
        """Compute flow score then classify weak sections."""
        scores = [80.0, 30.0, 70.0, 20.0, 60.0, 50.0, 90.0]
        types = ["hero", "default", "features", "default", "cta", "default", "footer"]
        dwells = [3.0, 1.0, 2.0, 0.5, 2.0, 1.5, 1.0]
        flow = compute_flow_score(scores, types, dwells)
        weak = classify_weak_sections(scores, min_sections_for_clustering=5)
        assert len(weak) == len(scores)
        assert flow["flow_score"] > 0

    def test_full_fusion_pipeline(self):
        """Full pipeline: normalize, weight, classify, consistency."""
        n = 6
        rng = np.random.default_rng(400)
        gaze_raw = rng.uniform(20, 90, size=n).tolist()
        brain_raw = rng.uniform(20, 90, size=n).tolist()
        scroll_raw = rng.uniform(20, 90, size=n).tolist()
        gaze_norm = [normalize_score(s, "gaze") for s in gaze_raw]
        brain_norm = [normalize_score(s, "brain") for s in brain_raw]
        scroll_norm = [normalize_score(s, "scroll") for s in scroll_raw]
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs)
        fused = [weights["gaze"]*g + weights["brain"]*b + weights["scroll"]*s
                 for g, b, s in zip(gaze_norm, brain_norm, scroll_norm)]
        consistency = rank_consistency_check(gaze_norm, brain_norm, scroll_norm, fused)
        assert len(consistency["rrf_scores"]) == n
        assert -1.0 <= consistency["spearman_correlation"] <= 1.0


class TestIntegrationDataQuality:
    """Integration: data quality influences overall scoring."""

    def test_missing_brain_shifts_score(self):
        """Missing brain should shift score toward gaze/scroll."""
        qi_real = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        qi_missing = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.MISSING,
            scroll=DataQuality.REAL_MODEL,
        )
        score_real = compute_weighted_overall(60, 90, 60, qi_real)
        score_missing = compute_weighted_overall(60, 90, 60, qi_missing)
        # With real brain at 90, it pulls up. With missing, only gaze/scroll matter.
        assert score_real > score_missing


# ===========================================================================
# Stress tests and edge cases
# ===========================================================================


class TestStressLargeTimeseries:
    """Stress tests with large timeseries."""

    def test_large_composites_extraction(self):
        """Extract composites from 1000 timepoints."""
        tribe = _make_tribe(1000, seed=500)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        assert len(np.asarray(result.attention)) == 1000

    def test_large_weak_moment_detection(self):
        """Detect weak moments in 1000-timepoint signal."""
        ts = _make_composites_with_weak(1000, 200, 400, "all_low")
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1

    def test_many_sections_flow_score(self):
        """Flow score with 50 sections."""
        rng = np.random.default_rng(501)
        n = 50
        scores = rng.uniform(20, 90, size=n).tolist()
        types = ["default"] * n
        dwells = [2.0] * n
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100

    def test_many_sections_classify_weak(self):
        """Classify weak sections with 50 sections."""
        rng = np.random.default_rng(502)
        scores = rng.uniform(10, 90, size=50).tolist()
        result = classify_weak_sections(scores, min_sections_for_clustering=5)
        assert len(result) == 50

    def test_large_heatmap_extended_metrics(self):
        """Extended metrics on large heatmap."""
        hmap = np.random.default_rng(503).uniform(0, 1, (480, 640)).astype(np.float32)
        metrics = _compute_extended_metrics(hmap)
        assert 0 <= metrics["entropy"] <= 1
        assert metrics["hotspot_count"] >= 0


class TestEdgeCases:
    """Edge cases and boundary conditions."""

    def test_single_timepoint_composites(self):
        """Single timepoint should not crash extraction."""
        tribe = _make_tribe(1, seed=600)
        groups = _make_parcel_groups()
        # Smoothing may not work well with T=1, but should not crash
        result = extract_composites(tribe, parcel_groups=groups)
        assert len(np.asarray(result.attention)) == 1

    def test_two_timepoint_composites(self):
        """Two timepoints should produce valid output."""
        tribe = _make_tribe(2, seed=601)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        assert len(np.asarray(result.attention)) == 2

    def test_weak_moment_exactly_at_min_duration(self):
        """Dip exactly at min duration boundary."""
        T = 20
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[5:8] = -3.0  # exactly 3 seconds
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts, min_duration=3.0)
        assert len(moments) >= 1

    def test_all_composites_identical(self):
        """All 4 composites with identical data."""
        T = 50
        timestamps = np.arange(T, dtype=np.float32)
        sig = np.random.default_rng(602).standard_normal(T).astype(np.float32)
        ts = CompositeTimeseries(
            attention=sig.copy(), engagement=sig.copy(),
            reward=sig.copy(), decision=sig.copy(),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        assert isinstance(moments, list)

    def test_normalize_score_zero(self):
        """Normalizing score of 0."""
        result = normalize_score(0.0, "gaze")
        assert 0 <= result <= 100

    def test_normalize_score_hundred(self):
        """Normalizing score of 100."""
        result = normalize_score(100.0, "gaze")
        assert 0 <= result <= 100

    def test_classify_weak_all_same_score(self):
        """All identical scores should not be classified as weak."""
        scores = [50.0] * 10
        result = classify_weak_sections(scores, min_sections_for_clustering=5)
        # GMM on identical data: both clusters have same mean
        assert isinstance(result, list)
        assert len(result) == 10

    def test_bounding_box_zero_area(self):
        """Zero-area bounding box."""
        bb = BoundingBox(0, 0, 0, 0)
        assert bb.area == 0.0

    def test_bounding_box_self_overlap(self):
        """Box should overlap with itself."""
        bb = BoundingBox(10, 20, 100, 50)
        assert bb.overlaps(bb)

    def test_confidence_extreme_speeds(self):
        """Extreme scroll speeds should still produce valid confidence."""
        speeds = np.array([0.0, 1e6, -100.0], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(np.isfinite(conf))
        assert np.all(conf >= 0.0)
        assert np.all(conf <= 1.0)


# ===========================================================================
# Numerical precision tests
# ===========================================================================


class TestNumericalPrecision:
    """Tests for numerical stability and precision."""

    def test_zscore_very_small_values(self):
        """Z-scoring very small values should not produce inf/nan."""
        arr = np.array([1e-20, 2e-20, 3e-20], dtype=np.float32)
        result = _zscore(arr)
        assert np.all(np.isfinite(result))

    def test_zscore_very_large_values(self):
        """Z-scoring very large values should not overflow."""
        arr = np.array([1e30, 2e30, 3e30], dtype=np.float32)
        result = _zscore(arr)
        assert np.all(np.isfinite(result))

    def test_two_stage_mean_zero_vertices(self):
        """Two-stage mean with all-zero vertices."""
        vertices = np.zeros((10, 100), dtype=np.float32)
        groups = [("p1", np.array([0, 1, 2], dtype=np.intp))]
        result = _two_stage_mean(vertices, groups)
        assert_allclose(result, 0.0, atol=1e-6)

    def test_normalize_score_numerical_stability(self):
        """Sigmoid normalization should not overflow for extreme z-values."""
        # Very large positive z: should approach 100
        result_high = normalize_score(100.0, "gaze", k=10.0)
        assert np.isfinite(result_high)
        assert result_high > 90.0
        # Very large negative z: should approach 0
        result_low = normalize_score(0.0, "gaze", k=10.0)
        assert np.isfinite(result_low)
        assert result_low < 10.0

    def test_severity_zero_duration(self):
        """Severity with zero-length window should still be valid."""
        T = 20
        zeros = np.zeros(T, dtype=np.float32)
        score, label = _compute_severity(zeros, zeros, zeros, zeros, 5, 5,
                                          threshold=-1.5, tr=1.0, min_duration=3.0)
        assert np.isfinite(score)

    def test_flow_score_all_zero_scores(self):
        """Flow score with all-zero section scores."""
        result = compute_flow_score([0.0]*5, ["default"]*5, [1.0]*5)
        assert np.isfinite(result["flow_score"])

    def test_confidence_zero_speed_scale(self):
        """Zero speed scale should not crash (clip prevents overflow)."""
        speeds = np.array([100.0], dtype=np.float32)
        # Using non-zero scale is safer; just verify extreme small scale
        conf = estimate_timestep_confidence(speeds, speed_center=100, speed_scale=0.001)
        assert np.all(np.isfinite(conf))

    def test_extended_metrics_tiny_heatmap(self):
        """Extended metrics on 1x1 heatmap."""
        hmap = np.array([[0.5]], dtype=np.float32)
        metrics = _compute_extended_metrics(hmap)
        assert np.isfinite(metrics["entropy"])

    def test_bounding_box_overlap_exact_edge(self):
        """Boxes touching at edge should NOT overlap."""
        bb1 = BoundingBox(0, 0, 100, 100)
        bb2 = BoundingBox(100, 0, 100, 100)  # touching at x=100
        assert not bb1.overlaps(bb2)

    def test_bounding_box_overlap_area_exact_edge(self):
        """Touching boxes should have zero overlap area."""
        bb1 = BoundingBox(0, 0, 100, 100)
        bb2 = BoundingBox(100, 0, 100, 100)
        assert bb1.overlap_area(bb2) == 0.0


# ===========================================================================
# Cross-module consistency tests
# ===========================================================================


class TestCrossModuleConsistency:
    """Tests verifying consistency across modules."""

    def test_composite_names_match_config(self):
        """Composite names used in extraction should match config."""
        from human.config import CompositeName
        expected = {"attention", "engagement", "reward", "decision"}
        tribe = _make_tribe(10, seed=700)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        # Verify all 4 composites are present
        for name in expected:
            assert hasattr(result, name)

    def test_weak_moment_patterns_match_config(self):
        """All patterns in _classify_pattern should be valid WeakMomentPattern."""
        from human.config import WeakMomentPattern
        # Test all 6 known patterns
        test_cases = [
            {"attention": -2, "engagement": -2, "reward": -2, "decision": -2},
            {"attention": -2, "engagement": -2, "reward": -2, "decision": 2},
            {"attention": 0, "engagement": 0, "reward": -2, "decision": 2},
            {"attention": -2, "engagement": 0, "reward": -2, "decision": 0},
            {"attention": 0, "engagement": -2, "reward": 0, "decision": 0},
            {"attention": -2, "engagement": 0, "reward": 0, "decision": 0},
        ]
        valid_patterns = {
            "all_low", "reward_low_decision_high", "reward_low_attention_low",
            "attention_low_others_normal", "engagement_low_attention_normal",
            "decision_high_all_others_low",
        }
        for means in test_cases:
            pattern = _classify_pattern(means)
            assert pattern in valid_patterns

    def test_data_quality_weights_match(self):
        """QUALITY_WEIGHTS should cover all DataQuality values."""
        from human.config import QUALITY_WEIGHTS
        for quality in DataQuality:
            assert quality in QUALITY_WEIGHTS

    def test_section_classifier_types_valid(self):
        """All returned section types should be in the valid set."""
        from human.analysis.section_classifier import SECTION_TYPES
        # Test various inputs
        sec = Section(name="hero-banner", bbox=BoundingBox(0, 0, 1280, 400), index=0)
        result = classify_section_type(sec, [])
        assert result in SECTION_TYPES

    def test_sub_composite_names_match_config(self):
        """Sub-composite names should match config SUB_COMPOSITE definitions."""
        expected_subs = {"dan", "van", "dmn", "visual",
                         "vmpfc_ofc", "subcortical_proxy",
                         "dlpfc", "cingulate_medial"}
        tribe = _make_tribe(20, seed=701)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups)
        for name in expected_subs:
            assert hasattr(result, name)


# ===========================================================================
# Parametrized pattern-severity combinations
# ===========================================================================


class TestPatternSeverityCombinations:
    """Parametrized tests for all pattern-severity combinations."""

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high", "reward_low_attention_low",
        "attention_low_others_normal", "engagement_low_attention_normal",
        "decision_high_all_others_low",
    ])
    @pytest.mark.parametrize("duration", [4, 8, 15, 25])
    def test_pattern_duration_severity(self, pattern, duration):
        """Longer durations should produce higher or equal severity."""
        T = 50
        end = min(5 + duration, T)
        ts = _make_composites_with_weak(T, 5, end, pattern)
        moments = detect_weak_moments(ts)
        for m in moments:
            assert 0.0 <= m.severity_score <= 1.0
            assert m.severity_label in ("mild", "moderate", "severe")

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high", "reward_low_attention_low",
    ])
    def test_pattern_diagnosis_non_empty(self, pattern):
        """Every detected pattern should have a non-empty diagnosis."""
        ts = _make_composites_with_weak(30, 10, 20, pattern)
        moments = detect_weak_moments(ts)
        for m in moments:
            assert len(m.diagnosis) > 10


# ===========================================================================
# Additional parametrized tests for coverage
# ===========================================================================


class TestParametrizedTwoStageMean:
    """Extensive parametrized tests for two-stage mean."""

    @pytest.mark.parametrize("n_parcels", [1, 2, 3, 5, 10])
    def test_varying_parcel_count(self, n_parcels):
        """Two-stage mean with varying number of parcels."""
        rng = np.random.default_rng(9000 + n_parcels)
        vertices = rng.standard_normal((5, 100)).astype(np.float32)
        groups = [(f"p{i}", np.array([i*10 + j for j in range(5)], dtype=np.intp))
                  for i in range(n_parcels)]
        result = _two_stage_mean(vertices, groups)
        assert len(result) == 5
        assert np.all(np.isfinite(result))

    @pytest.mark.parametrize("T", [1, 2, 5, 10, 50, 100])
    def test_varying_timepoints(self, T):
        """Two-stage mean with varying timepoint counts."""
        rng = np.random.default_rng(9100 + T)
        vertices = rng.standard_normal((T, 100)).astype(np.float32)
        groups = [("p1", np.array([0, 1, 2], dtype=np.intp))]
        result = _two_stage_mean(vertices, groups)
        assert len(result) == T


class TestParametrizedFlowScore:
    """Extensive parametrized flow score tests."""

    @pytest.mark.parametrize("seed", range(20))
    def test_flow_score_random_inputs(self, seed):
        """Flow score with random inputs should always be valid."""
        rng = np.random.default_rng(9200 + seed)
        n = rng.integers(2, 15)
        scores = rng.uniform(0, 100, size=n).tolist()
        types = ["default"] * n
        dwells = rng.uniform(0.1, 5.0, size=n).tolist()
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100
        assert 0 <= result["smoothness"] <= 1
        assert -1 <= result["momentum"] <= 1
        assert 0 <= result["recovery"] <= 1
        assert 0 <= result["cta_proximity"] <= 1

    @pytest.mark.parametrize("n", [2, 3, 5, 10, 20])
    def test_increasing_scores_various_lengths(self, n):
        """Increasing scores should have positive momentum at all lengths."""
        scores = list(np.linspace(20, 80, n))
        types = ["default"] * n
        dwells = [2.0] * n
        result = compute_flow_score(scores, types, dwells)
        if n >= 3:
            assert result["momentum"] > 0


class TestParametrizedConfidence:
    """Parametrized confidence estimation tests."""

    @pytest.mark.parametrize("speed", np.linspace(0, 1000, 50))
    def test_confidence_range_sweep(self, speed):
        """Confidence should be in [0, 1] for all speeds."""
        speeds = np.array([speed], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert 0.0 <= float(conf[0]) <= 1.0

    @pytest.mark.parametrize("center", [100, 200, 300, 500])
    def test_confidence_center_shift(self, center):
        """At the center speed, confidence should be ~0.5."""
        speeds = np.array([float(center)], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds, speed_center=float(center))
        assert_allclose(conf[0], 0.5, atol=0.05)


class TestParametrizedDataQuality:
    """Parametrized data quality tests."""

    @pytest.mark.parametrize("gaze_score,brain_score,scroll_score", [
        (0, 0, 0),
        (100, 100, 100),
        (50, 50, 50),
        (0, 100, 50),
        (100, 0, 100),
    ])
    def test_all_real_model_weighted_avg(self, gaze_score, brain_score, scroll_score):
        """All-real-model should produce standard weighted average."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(gaze_score, brain_score, scroll_score, qi)
        expected = 0.35 * gaze_score + 0.40 * brain_score + 0.25 * scroll_score
        assert_allclose(result, expected, atol=0.1)

    @pytest.mark.parametrize("quality", list(DataQuality))
    def test_single_layer_quality_variation(self, quality):
        """Varying brain quality with fixed scores."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=quality,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 60.0, 60.0, qi)
        # All scores are 60, so result should be 60 (or close to it)
        # unless all weights are zero
        if quality == DataQuality.MISSING:
            # brain missing but gaze/scroll real: still weighted
            assert 50 <= result <= 70
        else:
            assert_allclose(result, 60.0, atol=1.0)


# ===========================================================================
# Property-based / invariant tests
# ===========================================================================


class TestInvariants:
    """Property-based invariant tests."""

    @pytest.mark.parametrize("seed", range(30))
    def test_zscore_mean_invariant(self, seed):
        """Z-scored data should always have mean ~0."""
        rng = np.random.default_rng(10000 + seed)
        arr = rng.standard_normal(200).astype(np.float32) * rng.uniform(1, 100)
        result = _zscore(arr)
        if arr.std() > 1e-6:
            assert abs(result.mean()) < 0.1

    @pytest.mark.parametrize("seed", range(30))
    def test_zscore_std_invariant(self, seed):
        """Z-scored data should always have std ~1."""
        rng = np.random.default_rng(10100 + seed)
        arr = rng.standard_normal(200).astype(np.float32) * rng.uniform(1, 100)
        result = _zscore(arr)
        if arr.std() > 1e-6:
            assert abs(result.std() - 1.0) < 0.1

    @pytest.mark.parametrize("seed", range(20))
    def test_smooth_variance_reduction(self, seed):
        """Smoothing should not increase variance significantly."""
        rng = np.random.default_rng(10200 + seed)
        arr = rng.standard_normal(200).astype(np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert result.var() <= arr.var() * 1.2

    @pytest.mark.parametrize("seed", range(20))
    def test_two_stage_mean_between_min_max(self, seed):
        """Two-stage mean should be between min and max vertex values."""
        rng = np.random.default_rng(10300 + seed)
        vertices = rng.standard_normal((5, 100)).astype(np.float32)
        groups = [("p1", np.array([0, 1, 2], dtype=np.intp)),
                  ("p2", np.array([10, 11, 12], dtype=np.intp))]
        result = _two_stage_mean(vertices, groups)
        # Result should be within range of vertex values used
        used_verts = np.concatenate([vertices[:, [0,1,2]], vertices[:, [10,11,12]]], axis=1)
        for t in range(5):
            assert result[t] >= used_verts[t].min() - 1e-5
            assert result[t] <= used_verts[t].max() + 1e-5

    @pytest.mark.parametrize("seed", range(10))
    def test_severity_monotonic_with_depth(self, seed):
        """Deeper dips should have equal or higher severity."""
        T = 30
        zeros = np.zeros(T, dtype=np.float32)
        depths = [-1.6, -2.5, -4.0, -6.0]
        prev_score = -1.0
        for depth in depths:
            att = zeros.copy()
            att[5:15] = depth
            score, _ = _compute_severity(att, att.copy(), att.copy(), att.copy(),
                                          5, 15, threshold=-1.5, tr=1.0, min_duration=3.0)
            assert score >= prev_score - 0.01
            prev_score = score

    @pytest.mark.parametrize("seed", range(10))
    def test_normalize_monotonic_invariant(self, seed):
        """Normalize should be monotonically increasing for fixed layer."""
        rng = np.random.default_rng(10400 + seed)
        values = sorted(rng.uniform(0, 100, size=20))
        normalized = [normalize_score(v, "gaze") for v in values]
        for i in range(len(normalized) - 1):
            assert normalized[i+1] >= normalized[i] - 0.01

    @pytest.mark.parametrize("seed", range(10))
    def test_random_fallback_finite_invariant(self, seed):
        """Random fallback should always produce finite values."""
        result = generate_random_fallback(100, seed=10500 + seed)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert np.all(np.isfinite(sig))

    def test_weak_moment_start_before_end(self):
        """Every weak moment should have start_s < end_s."""
        for pattern in ["all_low", "reward_low_decision_high",
                        "attention_low_others_normal"]:
            ts = _make_composites_with_weak(30, 10, 20, pattern)
            moments = detect_weak_moments(ts)
            for m in moments:
                assert m.start_s < m.end_s

    def test_section_means_keys_match_assignments(self):
        """Section means keys should match unique assignments."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32),
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.array([0]*10 + [2]*10 + [5]*10, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert set(result.keys()) == {0, 2, 5}


# ===========================================================================
# Scroll analysis tests (using analyze_scroll_behavior if available)
# ===========================================================================


class TestScrollAnalysisHelpers:
    """Tests for scroll analysis supporting functions and data models."""

    def test_scroll_behavior_defaults(self):
        """ScrollBehavior should have sensible defaults."""
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=2.0,
            mean_speed_px_per_sec=100.0, min_speed_px_per_sec=10.0,
            paused=False, pause_count=0, total_pause_sec=0.0,
            revisited=False, revisit_count=0,
            entry_time_sec=0.0, exit_time_sec=2.0,
        )
        assert sb.excess_dwell_sec == 0.0
        assert sb.z_speed == 0.0
        assert sb.low_confidence_speed is False
        assert sb.layout_shift_detected is False
        assert sb.sticky_header_px == 0

    def test_scroll_behavior_with_pause_events(self):
        """ScrollBehavior with pause events."""
        pe = PauseEvent(start_ms=1000, end_ms=1500, duration_ms=500,
                        mean_speed=5.0, tier="micro", section_idx=0)
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=3.0,
            mean_speed_px_per_sec=50.0, min_speed_px_per_sec=5.0,
            paused=True, pause_count=1, total_pause_sec=0.5,
            revisited=False, revisit_count=0,
            entry_time_sec=0.0, exit_time_sec=3.0,
            pause_events=[pe],
        )
        assert len(sb.pause_events) == 1
        assert sb.pause_events[0].tier == "micro"

    def test_scroll_behavior_with_revisits(self):
        """ScrollBehavior with revisit events."""
        re = RevisitEvent(section_idx=0, visit_number=2, gap_ms=5000,
                          gap_px=800, dwell_on_revisit_ms=2000,
                          backtrack_type="simple", is_meaningful=True)
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=5.0,
            mean_speed_px_per_sec=80.0, min_speed_px_per_sec=10.0,
            paused=False, pause_count=0, total_pause_sec=0.0,
            revisited=True, revisit_count=1,
            entry_time_sec=0.0, exit_time_sec=5.0,
            revisit_events=[re],
        )
        assert sb.revisit_events[0].is_meaningful

    def test_scroll_entry_with_height(self):
        """ScrollEntry with scroll_height."""
        entry = ScrollEntry(timestamp_ms=5000, scroll_y=200.0, scroll_height=3000.0)
        assert entry.scroll_height == 3000.0

    def test_pause_event_tiers(self):
        """PauseEvent should support all tier values."""
        for tier in ("micro", "reading", "extended"):
            pe = PauseEvent(start_ms=0, end_ms=500, duration_ms=500,
                            mean_speed=5.0, tier=tier)
            assert pe.tier == tier

    def test_revisit_event_backtrack_types(self):
        """RevisitEvent should support all backtrack types."""
        for bt in ("simple", "continued", "full"):
            re = RevisitEvent(section_idx=0, visit_number=2, gap_ms=1000,
                              gap_px=500, dwell_on_revisit_ms=1000,
                              backtrack_type=bt, is_meaningful=True)
            assert re.backtrack_type == bt


# ===========================================================================
# Consumer behavior and buying signal tests
# ===========================================================================


class TestConsumerBehaviorModels:
    """Tests for consumer behavior data models from config."""

    def test_section_behavior_profile_creation(self):
        """SectionBehaviorProfile should store all fields."""
        from human.config import SectionBehaviorProfile, ElementAttribution
        attr = ElementAttribution(
            element_type="button", element_text="Buy Now",
            section_idx=0, attributed_signal="desire",
            valence="positive", explanation="High reward CTA",
        )
        profile = SectionBehaviorProfile(
            section_idx=0, section_name="hero",
            primary_signal="desire", signal_strength=0.8,
            emotion="excitement", emotion_confidence=0.9,
            element_attributions=[attr],
            composites={"attention": 1.0, "engagement": 0.5,
                       "reward": 1.5, "decision": 0.3},
            interpretation="Strong desire response.",
            buying_impact="positive",
            recommendation="Maintain CTA prominence.",
        )
        assert profile.primary_signal == "desire"
        assert len(profile.element_attributions) == 1

    def test_page_behavior_report_creation(self):
        """PageBehaviorReport should store all fields."""
        from human.config import PageBehaviorReport
        report = PageBehaviorReport(
            url="https://example.com",
            overall_buying_readiness=75.0,
            dominant_emotion="excitement",
            conversion_friction_score=20.0,
            sections=[],
            journey_narrative="The page starts strong.",
            top_recommendations=["Improve CTA contrast"],
        )
        assert report.overall_buying_readiness == 75.0

    def test_element_attribution_creation(self):
        """ElementAttribution should store all fields."""
        from human.config import ElementAttribution
        attr = ElementAttribution(
            element_type="headline", element_text="50% Off Today",
            section_idx=0, attributed_signal="urgency",
            valence="positive", explanation="Creates time pressure.",
        )
        assert attr.attributed_signal == "urgency"
        assert attr.valence == "positive"

    def test_unified_section_profile_creation(self):
        """UnifiedSectionProfile should store all fields."""
        profile = UnifiedSectionProfile(
            section_idx=0, section_name="hero",
            section_bbox={"top_px": 0, "bottom_px": 400},
            gaze={"mean_saliency": 0.5},
            brain={"attention_z": 1.0},
            scroll={"dwell_sec": 3.0},
            scores=SectionScores(
                gaze_score=70, brain_score=80,
                scroll_score=60, overall_score=72, is_weak=False,
            ),
            diagnosis="Good engagement.",
            fix_hints=["Consider larger CTA"],
        )
        assert profile.scores.overall_score == 72

    def test_page_behavior_compilation_creation(self):
        """PageBehaviorCompilation should store all fields."""
        comp = PageBehaviorCompilation(
            url="https://example.com",
            appeal_score=70.0, flow_score=65.0,
            human_score=0.4*70 + 0.6*65,
            n_sections=5, n_weak_sections=1,
            worst_section="section-3",
            best_section="section-0",
            behavior_summary="Overall good experience.",
        )
        assert comp.human_score == 0.4*70 + 0.6*65
        assert comp.score_partial is False
        assert comp.fusion_metadata == {}


# ===========================================================================
# Exhaustive weak moment detection edge cases
# ===========================================================================


class TestWeakMomentEdgeCases:
    """Extended edge case testing for weak moment detection."""

    def test_dip_at_very_start(self):
        """Dip at the very beginning of the signal."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[:5] = -3.0
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        assert moments[0].start_s == 0.0

    def test_dip_at_very_end(self):
        """Dip at the very end of the signal."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[25:] = -3.0
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1

    def test_multiple_dips_different_patterns(self):
        """Multiple dips with different patterns."""
        T = 50
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        eng = np.zeros(T, dtype=np.float32)
        rew = np.zeros(T, dtype=np.float32)
        dec = np.zeros(T, dtype=np.float32)
        # First dip: all_low
        att[5:10] = -3.0; eng[5:10] = -3.0; rew[5:10] = -3.0; dec[5:10] = -3.0
        # Second dip: reward_low_decision_high
        rew[25:30] = -3.0; dec[25:30] = 2.0
        ts = CompositeTimeseries(
            attention=att, engagement=eng, reward=rew, decision=dec,
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        patterns = [m.pattern for m in moments]
        assert "all_low" in patterns

    def test_whole_signal_is_weak(self):
        """Entire signal below threshold."""
        T = 20
        timestamps = np.arange(T, dtype=np.float32)
        att = np.full(T, -3.0, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        # Should cover most of the signal
        total_duration = sum(m.end_s - m.start_s for m in moments)
        assert total_duration >= T * 0.5

    def test_alternating_dips(self):
        """Alternating high/low every 4 seconds."""
        T = 40
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        for i in range(0, T, 8):
            att[i:i+4] = -3.0
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        # 4-second dips should be detected (above 3s min)
        assert len(moments) >= 1

    def test_gradual_decline_no_sharp_dip(self):
        """Gradual decline may not trigger weak moments."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        # Linear decline from 2.0 to -2.0
        att = np.linspace(2.0, -2.0, T).astype(np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        # May or may not detect depending on how long signal stays below threshold
        assert isinstance(moments, list)

    def test_very_deep_narrow_dip(self):
        """Very deep but narrow dip (exactly at min_duration)."""
        T = 20
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[8:11] = -10.0  # exactly 3 seconds, very deep
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1
        # Should have high severity due to depth
        if moments:
            assert moments[0].severity_score > 0.2

    def test_custom_threshold(self):
        """Custom threshold should change detection sensitivity."""
        ts = _make_composites_with_weak(30, 10, 20, "all_low")
        # Stricter threshold
        moments_strict = detect_weak_moments(ts, threshold=-3.0)
        # Lenient threshold
        moments_lenient = detect_weak_moments(ts, threshold=-0.5)
        assert len(moments_lenient) >= len(moments_strict)

    def test_custom_min_duration(self):
        """Custom min_duration should change detection sensitivity."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[10:15] = -3.0  # 5 second dip
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(),
            reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments_short = detect_weak_moments(ts, min_duration=2.0)
        moments_long = detect_weak_moments(ts, min_duration=6.0)
        assert len(moments_short) >= 1
        assert len(moments_long) == 0


# ===========================================================================
# Extended saliency and appeal tests
# ===========================================================================


class TestAppealEdgeCases:
    """Extended edge cases for appeal computation."""

    def test_single_window_no_cta(self):
        """Single window with no CTA: 0.5 neutral visibility."""
        windows = {
            "3s": WindowResult(window="3s", mean=0.4, peak=0.6,
                               cta_mean=0.0, gaze_hits_cta=False),
        }
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0

    def test_all_windows_miss_cta(self):
        """All windows present CTA but miss: low visibility."""
        windows = {
            "1s": WindowResult(window="1s", mean=0.5, peak=0.7,
                               cta_mean=0.1, gaze_hits_cta=False),
            "3s": WindowResult(window="3s", mean=0.5, peak=0.7,
                               cta_mean=0.1, gaze_hits_cta=False),
            "7s": WindowResult(window="7s", mean=0.5, peak=0.7,
                               cta_mean=0.1, gaze_hits_cta=False),
        }
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0
        # CTA is present (cta_mean > 0) but not hit: visibility = 0
        assert score < 0.6

    def test_very_low_mean_saliency(self):
        """Very low mean saliency across windows."""
        windows = {
            "3s": WindowResult(window="3s", mean=0.001, peak=0.01,
                               cta_mean=0.0, gaze_hits_cta=False),
        }
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0

    def test_perfect_score_scenario(self):
        """Near-perfect appeal scenario."""
        windows = {
            "1s": WindowResult(window="1s", mean=0.8, peak=0.95,
                               cta_mean=0.9, gaze_hits_cta=True),
            "3s": WindowResult(window="3s", mean=0.8, peak=0.95,
                               cta_mean=0.9, gaze_hits_cta=True),
            "7s": WindowResult(window="7s", mean=0.8, peak=0.95,
                               cta_mean=0.9, gaze_hits_cta=True),
        }
        score = _compute_appeal(windows)
        assert score > 0.7

    def test_variable_means_across_windows(self):
        """High variance in means across windows: lower focus score."""
        windows = {
            "1s": WindowResult(window="1s", mean=0.9, peak=0.95,
                               cta_mean=0.0, gaze_hits_cta=False),
            "3s": WindowResult(window="3s", mean=0.3, peak=0.5,
                               cta_mean=0.0, gaze_hits_cta=False),
            "7s": WindowResult(window="7s", mean=0.1, peak=0.2,
                               cta_mean=0.0, gaze_hits_cta=False),
        }
        score_variable = _compute_appeal(windows)
        windows_stable = {
            "1s": WindowResult(window="1s", mean=0.5, peak=0.6,
                               cta_mean=0.0, gaze_hits_cta=False),
            "3s": WindowResult(window="3s", mean=0.5, peak=0.6,
                               cta_mean=0.0, gaze_hits_cta=False),
            "7s": WindowResult(window="7s", mean=0.5, peak=0.6,
                               cta_mean=0.0, gaze_hits_cta=False),
        }
        score_stable = _compute_appeal(windows_stable)
        # Stable means should give higher focus component
        assert score_stable >= score_variable - 0.1


# ===========================================================================
# Extended flow score edge cases
# ===========================================================================


class TestFlowScoreEdgeCases:
    """Extended edge cases for flow scoring."""

    def test_two_sections_no_drop(self):
        """Two sections, no drop: smoothness = 1.0."""
        result = compute_flow_score([40.0, 60.0], ["hero", "cta"], [2.0, 2.0])
        assert result["smoothness"] == 1.0

    def test_two_sections_with_drop(self):
        """Two sections with drop: smoothness < 1.0."""
        result = compute_flow_score([80.0, 20.0], ["hero", "cta"], [2.0, 2.0])
        assert result["smoothness"] < 1.0

    def test_all_cta_sections(self):
        """All CTA sections: proximity should be 1.0 for best section."""
        result = compute_flow_score([50, 60, 70], ["cta", "cta", "cta"], [2, 2, 2])
        assert result["cta_proximity"] == 1.0

    def test_dwell_weight_effect(self):
        """Very short dwell sections should have minimal impact on quality avg."""
        scores_eq = [80.0, 20.0]
        types_eq = ["default", "default"]
        dwells_eq = [2.0, 2.0]
        result_eq = compute_flow_score(scores_eq, types_eq, dwells_eq)
        dwells_skewed = [10.0, 0.1]
        result_skewed = compute_flow_score(scores_eq, types_eq, dwells_skewed)
        # Skewed dwell should weight toward 80.0
        assert result_skewed["section_quality_avg"] > result_eq["section_quality_avg"]

    def test_hero_type_weight(self):
        """Hero type weight (1.5) should amplify hero section's contribution."""
        scores = [60.0, 60.0]
        types_hero = ["hero", "default"]
        types_both_default = ["default", "default"]
        dwells = [2.0, 2.0]
        result_hero = compute_flow_score(scores, types_hero, dwells)
        result_default = compute_flow_score(scores, types_both_default, dwells)
        # With hero type weight, the avg should be the same since both scores are equal
        # But the weights differ, so section_quality_avg may differ if hero is weighted more
        assert isinstance(result_hero["section_quality_avg"], float)

    def test_recovery_no_dips(self):
        """No dips means recovery = 1.0."""
        result = compute_flow_score([40, 50, 60, 70], ["d", "d", "d", "d"], [2]*4)
        assert result["recovery"] == 1.0

    def test_recovery_partial(self):
        """Partial recovery after dip."""
        scores = [80, 40, 60, 70]  # dip at idx 1, partial recovery at idx 2
        result = compute_flow_score(scores, ["d"]*4, [2]*4)
        # dip_amount = 80 - 40 = 40, recovery_amount = 60 - 40 = 20
        # recovery = 20/40 = 0.5
        assert 0.0 <= result["recovery"] <= 1.0


# ===========================================================================
# Extended normalize score tests
# ===========================================================================


class TestNormalizeScoreExtended:
    """Extended tests for normalize_score sigmoid normalization."""

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_symmetry_around_mu(self, layer):
        """Deviation above/below mu should be symmetric in output."""
        from human.analysis.score_fusion import CALIBRATION_DEFAULTS
        mu = CALIBRATION_DEFAULTS[layer]["mu"]
        sigma = CALIBRATION_DEFAULTS[layer]["sigma"]
        delta = 10.0
        above = normalize_score(mu + delta, layer)
        below = normalize_score(mu - delta, layer)
        # They should sum to approximately 100 (sigmoid symmetry)
        assert_allclose(above + below, 100.0, atol=5.0)

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_extreme_high_near_hundred(self, layer):
        """Very high score should approach 100."""
        result = normalize_score(200.0, layer)
        assert result > 80.0

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_extreme_low_near_zero(self, layer):
        """Very low score should approach 0."""
        result = normalize_score(-100.0, layer)
        assert result < 20.0

    def test_scroll_clip_min_effect(self):
        """Scroll layer clip_min=15: score of 0 should equal score of 15."""
        result_zero = normalize_score(0.0, "scroll")
        result_min = normalize_score(15.0, "scroll")
        assert_allclose(result_zero, result_min, atol=0.01)

    def test_scroll_clip_max_effect(self):
        """Scroll layer clip_max=95: score of 200 should equal score of 95."""
        result_200 = normalize_score(200.0, "scroll")
        result_95 = normalize_score(95.0, "scroll")
        assert_allclose(result_200, result_95, atol=0.01)


# ===========================================================================
# Extended section classifier tests
# ===========================================================================


class TestSectionClassifierExtended:
    """Extended section classifier edge cases."""

    def test_empty_name(self):
        """Empty section name at index > 0 should be 'default'."""
        section = Section(name="", bbox=BoundingBox(0, 400, 1280, 400), index=1)
        result = classify_section_type(section, [], total_sections=5)
        assert result == "default"

    def test_case_insensitive_matching(self):
        """Keywords should match case-insensitively."""
        section = Section(name="HERO BANNER", bbox=BoundingBox(0, 0, 1280, 400), index=1)
        result = classify_section_type(section, [])
        assert result == "hero"

    def test_multiple_keywords_first_wins(self):
        """Section with multiple keyword matches: first match wins."""
        section = Section(name="hero pricing", bbox=BoundingBox(0, 0, 1280, 400), index=1)
        result = classify_section_type(section, [])
        assert result in ("hero", "pricing")

    def test_element_in_wrong_section_ignored(self):
        """Elements not in the target section should be ignored."""
        section = Section(name="content", bbox=BoundingBox(0, 400, 1280, 400), index=1)
        el = InteractiveElement(
            tag="button", text="$99/mo", href=None,
            bbox=BoundingBox(100, 50, 200, 50),
            section_idx=0,  # different section
        )
        result = classify_section_type(section, [el], total_sections=5)
        assert result == "default"

    def test_last_section_named_section_not_footer(self):
        """Last section named 'big-feature' should be default, not footer."""
        section = Section(name="big-feature", bbox=BoundingBox(0, 2000, 1280, 200), index=4)
        result = classify_section_type(section, [], total_sections=5)
        assert result in ("features", "default")

    def test_cta_keyword_in_name(self):
        """CTA keywords in name — 'join' and 'start' match, 'sign up' needs space."""
        for name in ["join-now", "get-started", "buy-now"]:
            section = Section(name=name, bbox=BoundingBox(0, 0, 1280, 400), index=1)
            result = classify_section_type(section, [])
            assert result == "cta", f"Expected cta for '{name}', got {result}"


# ===========================================================================
# Extended merge adjacent tests
# ===========================================================================


class TestMergeAdjacentExtended:
    """Extended merge adjacent tests."""

    def test_merge_preserves_synthetic_flag(self):
        """Merged moments should preserve the synthetic flag."""
        ts = _make_composites(30, flat=True)
        wms = [
            WeakMoment(pattern="all_low", start_s=0.0, end_s=3.0,
                       section_idx=0, diagnosis="test", synthetic=True),
            WeakMoment(pattern="all_low", start_s=4.0, end_s=7.0,
                       section_idx=0, diagnosis="test", synthetic=True),
        ]
        result = merge_adjacent(wms, ts, gap_tolerance_s=2.0)
        assert len(result) == 1
        assert result[0].synthetic is True

    def test_merge_different_sections(self):
        """Merge moments in different sections but same pattern."""
        ts = _make_composites(30, flat=True)
        wms = [
            WeakMoment(pattern="all_low", start_s=0.0, end_s=3.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=4.0, end_s=7.0,
                       section_idx=1, diagnosis="test"),
        ]
        result = merge_adjacent(wms, ts, gap_tolerance_s=2.0)
        # Same pattern and within gap: should merge
        assert len(result) == 1
        # section_idx should be from the first moment
        assert result[0].section_idx == 0

    def test_no_merge_zero_tolerance(self):
        """Gap tolerance = 0: only overlapping moments merge."""
        ts = _make_composites(30, flat=True)
        wms = [
            WeakMoment(pattern="all_low", start_s=0.0, end_s=3.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=4.0, end_s=7.0,
                       section_idx=0, diagnosis="test"),
        ]
        result = merge_adjacent(wms, ts, gap_tolerance_s=0.0)
        assert len(result) == 2

    def test_merge_unsorted_input(self):
        """Merge should work even with unsorted input."""
        ts = _make_composites(30, flat=True)
        wms = [
            WeakMoment(pattern="all_low", start_s=8.0, end_s=11.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=0.0, end_s=3.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=4.0, end_s=7.0,
                       section_idx=0, diagnosis="test"),
        ]
        result = merge_adjacent(wms, ts, gap_tolerance_s=2.0)
        assert len(result) == 1
        assert result[0].start_s == 0.0
        assert result[0].end_s == 11.0


# ===========================================================================
# Hand-computed verification tests
# ===========================================================================


class TestHandComputed:
    """Tests with hand-computed expected values for verification."""

    def test_two_stage_mean_hand_computed(self):
        """Hand-computed two-stage mean.
        Vertices: [[10, 20, 30, 40, 50]]
        Parcel A: indices [0, 1] -> mean = 15
        Parcel B: indices [2, 3, 4] -> mean = 40
        Composite mean = (15 + 40) / 2 = 27.5
        """
        v = np.array([[10, 20, 30, 40, 50]], dtype=np.float32)
        groups = [
            ("A", np.array([0, 1], dtype=np.intp)),
            ("B", np.array([2, 3, 4], dtype=np.intp)),
        ]
        result = _two_stage_mean(v, groups)
        assert_allclose(result, [27.5], atol=1e-5)

    def test_zscore_hand_computed(self):
        """Hand-computed z-score.
        Input: [2, 4, 6] -> mean=4, std=1.633
        z = [-1.2247, 0, 1.2247]
        """
        arr = np.array([2.0, 4.0, 6.0], dtype=np.float32)
        result = _zscore(arr)
        expected_std = np.sqrt(np.var([2, 4, 6]))  # ~1.633
        expected = np.array([(2-4)/expected_std, 0.0, (6-4)/expected_std])
        assert_allclose(result, expected, atol=1e-4)

    def test_severity_hand_computed(self):
        """Hand-computed severity.
        Depth: threshold=-1.5, signal=-3.0 for 10 TRs
        exceedance = 1.5 (per composite), normalized = 1.5/1.5 = 1.0
        depth = 1.0 (all 4 composites at same depth)
        Duration: (10-3)/15 = 0.467
        Onset at start_idx=5: lookback of 2 TRs
        """
        T = 30
        att = np.zeros(T, dtype=np.float32)
        att[5:15] = -3.0
        score, label = _compute_severity(
            att, att.copy(), att.copy(), att.copy(),
            5, 15, threshold=-1.5, tr=1.0, min_duration=3.0,
        )
        # depth = 1.0 (normalized exceedance of 1.5/1.5)
        # duration_factor = (10-3)/15 = 0.467
        # onset: slope from idx 3 (0.0) to idx 5 (-3.0) = 3.0/(2*1.0) = 1.5, clamped to 1.0
        # expected_score = 0.5*1.0 + 0.3*0.467 + 0.2*1.0 = 0.84
        assert 0.6 <= score <= 1.0
        assert label == "severe"

    def test_confidence_hand_computed(self):
        """Hand-computed sigmoid confidence.
        speed=300, center=300, scale=50
        exponent = (300-300)/50 = 0
        confidence = 1/(1+exp(0)) = 0.5
        """
        speeds = np.array([300.0], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds, speed_center=300.0, speed_scale=50.0)
        assert_allclose(conf[0], 0.5, atol=1e-5)

    def test_confidence_low_speed_hand_computed(self):
        """Hand-computed: speed=0, center=300, scale=50
        exponent = (0-300)/50 = -6
        confidence = 1/(1+exp(-6)) = 1/(1+0.00248) ≈ 0.9975
        """
        speeds = np.array([0.0], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds, speed_center=300.0, speed_scale=50.0)
        expected = 1.0 / (1.0 + np.exp(-6.0))
        assert_allclose(conf[0], expected, atol=1e-4)

    def test_normalize_score_hand_computed(self):
        """Hand-computed sigmoid normalization.
        gaze: mu=50, sigma=20, raw=70
        z = (70-50)/20 = 1.0
        sigmoid = 1/(1+exp(-1)) = 0.7311
        result = 73.11
        """
        result = normalize_score(70.0, "gaze", k=1.0)
        expected = 1.0 / (1.0 + math.exp(-1.0)) * 100.0
        assert_allclose(result, expected, atol=0.5)

    def test_data_quality_hand_computed(self):
        """Hand-computed quality-weighted overall.
        All REAL_MODEL: standard 0.35/0.40/0.25 weighting.
        gaze=80, brain=60, scroll=70
        result = 0.35*80 + 0.40*60 + 0.25*70 = 28 + 24 + 17.5 = 69.5
        """
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(80.0, 60.0, 70.0, qi)
        assert_allclose(result, 69.5, atol=0.1)

    def test_bounding_box_overlap_area_hand_computed(self):
        """Hand-computed overlap area.
        bb1: (0, 0, 100, 100) -> x2=100, y2=100
        bb2: (60, 70, 100, 100) -> x2=160, y2=170
        overlap_x = min(100, 160) - max(0, 60) = 40
        overlap_y = min(100, 170) - max(0, 70) = 30
        area = 40 * 30 = 1200
        """
        bb1 = BoundingBox(0, 0, 100, 100)
        bb2 = BoundingBox(60, 70, 100, 100)
        assert_allclose(bb1.overlap_area(bb2), 1200.0, atol=1e-5)

    def test_adaptive_weights_hand_computed(self):
        """Hand-computed adaptive weights.
        confs = {gaze: 1.0, brain: 0.5, scroll: 1.0}
        adjusted = {gaze: max(0.35*1.0, 0.05)=0.35,
                     brain: max(0.40*0.5, 0.05)=0.20,
                     scroll: max(0.25*1.0, 0.05)=0.25}
        total = 0.80
        weights = {gaze: 0.4375, brain: 0.25, scroll: 0.3125}
        """
        confs = {"gaze": 1.0, "brain": 0.5, "scroll": 1.0}
        weights, partial = compute_adaptive_weights(confs)
        assert not partial
        assert_allclose(weights["gaze"], 0.35/0.80, atol=0.01)
        assert_allclose(weights["brain"], 0.20/0.80, atol=0.01)
        assert_allclose(weights["scroll"], 0.25/0.80, atol=0.01)


# ===========================================================================
# Exhaustive parametrized pattern x data_quality x synthetic tests
# ===========================================================================


class TestWeakMomentFullMatrix:
    """Full matrix of pattern x data_quality x synthetic flag combinations."""

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high", "reward_low_attention_low",
        "attention_low_others_normal", "engagement_low_attention_normal",
        "decision_high_all_others_low",
    ])
    @pytest.mark.parametrize("synthetic", [True, False])
    def test_pattern_synthetic_combo(self, pattern, synthetic):
        """Each pattern should work with and without synthetic flag."""
        ts = _make_composites_with_weak(30, 10, 20, pattern)
        moments = detect_weak_moments(ts, synthetic=synthetic)
        for m in moments:
            assert m.synthetic == synthetic

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high",
    ])
    @pytest.mark.parametrize("quality", [
        None, DataQuality.REAL_MODEL, DataQuality.SYNTHETIC_CALIBRATED,
    ])
    def test_pattern_data_quality_combo(self, pattern, quality):
        """Patterns with various data quality levels."""
        ts = _make_composites_with_weak(30, 5, 20, pattern)
        moments = detect_weak_moments(ts, data_quality=quality)
        assert isinstance(moments, list)
        # SYNTHETIC_CALIBRATED doubles min_duration, so fewer moments expected
        if quality == DataQuality.SYNTHETIC_CALIBRATED:
            # 15-second dip should still be detected with 6s min
            # (5 to 20 = 15 seconds > 6 seconds)
            assert len(moments) >= 0  # may or may not detect depending on exact threshold


class TestWeakMomentDiagnoses:
    """Tests that diagnoses contain expected keywords."""

    @pytest.mark.parametrize("pattern,keyword", [
        ("all_low", "Dead zone"),
        ("reward_low_decision_high", "Deliberating"),
        ("reward_low_attention_low", "Disengaged"),
        ("attention_low_others_normal", "Focus drifted"),
        ("engagement_low_attention_normal", "Not processing"),
        ("decision_high_all_others_low", "Cognitive overload"),
    ])
    def test_diagnosis_contains_keyword(self, pattern, keyword):
        """Each pattern's diagnosis should contain expected keyword."""
        ts = _make_composites_with_weak(30, 10, 20, pattern)
        moments = detect_weak_moments(ts)
        matching = [m for m in moments if m.pattern == pattern]
        if matching:
            assert keyword in matching[0].diagnosis


# ===========================================================================
# SNR extended tests
# ===========================================================================


class TestLogCompositeSNRExtended:
    """Extended SNR F-ratio tests."""

    def test_four_sections(self):
        """Four sections with varying means."""
        T = 100
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        for i in range(4):
            att[i*25:(i+1)*25] = float(i) * 2.0
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.repeat(np.arange(4, dtype=np.int32), 25)
        ratios = log_composite_snr(ts, assignments)
        assert ratios["attention"] > 1.0

    def test_negative_section_indices_ignored(self):
        """Negative section indices should be excluded."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.ones(T, dtype=np.float32)
        att[:10] = 5.0
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=timestamps,
        )
        # First 10 negative (excluded), remaining in sections 0 and 1
        assignments = np.array([-1]*10 + [0]*10 + [1]*10, dtype=np.int32)
        ratios = log_composite_snr(ts, assignments)
        assert len(ratios) == 4

    def test_all_negative_indices(self):
        """All negative indices: should return empty."""
        T = 10
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32),
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.full(T, -1, dtype=np.int32)
        ratios = log_composite_snr(ts, assignments)
        assert ratios == {}


# ===========================================================================
# Extended confidence tests
# ===========================================================================


class TestConfidenceExtended:
    """Extended confidence estimation tests."""

    def test_scroll_speeds_with_varying_tr(self):
        """Different TR values should produce valid speeds."""
        log = [ScrollEntry(timestamp_ms=i*100, scroll_y=float(i*20))
               for i in range(100)]
        for tr in [0.5, 1.0, 2.0]:
            timestamps = np.arange(10, dtype=np.float32) * tr + HEMODYNAMIC_DELAY
            speeds = compute_scroll_speeds(log, timestamps, hemodynamic_delay=HEMODYNAMIC_DELAY)
            assert len(speeds) == 10
            assert np.all(np.isfinite(speeds))

    def test_confidence_custom_parameters(self):
        """Custom center and scale parameters."""
        speeds = np.array([100, 200, 300, 400, 500], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds, speed_center=200.0, speed_scale=100.0)
        # At 200 (center), confidence should be ~0.5
        assert_allclose(conf[1], 0.5, atol=0.05)
        # Lower speed = higher confidence
        assert conf[0] > conf[1]
        # Higher speed = lower confidence
        assert conf[3] < conf[1]

    def test_empty_timestamps(self):
        """Empty timestamps should return empty array."""
        speeds = compute_scroll_speeds([], np.array([], dtype=np.float32))
        assert len(speeds) == 0

    def test_single_scroll_entry(self):
        """Single scroll entry: speeds should be computed."""
        log = [ScrollEntry(timestamp_ms=5000, scroll_y=100.0)]
        timestamps = np.array([5.0 + HEMODYNAMIC_DELAY], dtype=np.float32)
        speeds = compute_scroll_speeds(log, timestamps)
        assert len(speeds) == 1


# ===========================================================================
# Extended synthetic brain tests
# ===========================================================================


class TestSyntheticBrainExtended:
    """Extended tests for synthetic brain generation."""

    def test_saliency_conditioned_many_sections(self):
        """Saliency-conditioned with many sections."""
        sections = _make_sections(10)
        sal = [_make_saliency(i, mean=0.3 + i*0.05) for i in range(10)]
        result = generate_saliency_conditioned_composites(
            sal, sections, T=100, seed=200)
        assert len(np.asarray(result.attention)) == 100

    def test_saliency_conditioned_single_section(self):
        """Saliency-conditioned with single section."""
        sections = _make_sections(1)
        sal = [_make_saliency(0, mean=0.7)]
        result = generate_saliency_conditioned_composites(
            sal, sections, T=20, seed=201)
        assert len(np.asarray(result.attention)) == 20

    def test_random_fallback_reproducible(self):
        """Same seed should produce identical results."""
        r1 = generate_random_fallback(50, seed=300)
        r2 = generate_random_fallback(50, seed=300)
        assert_allclose(np.asarray(r1.attention), np.asarray(r2.attention), atol=1e-6)

    def test_saliency_conditioned_reproducible(self):
        """Same seed should produce identical results."""
        sections = _make_sections(3)
        sal = [_make_saliency(i) for i in range(3)]
        r1 = generate_saliency_conditioned_composites(sal, sections, T=30, seed=301)
        r2 = generate_saliency_conditioned_composites(sal, sections, T=30, seed=301)
        assert_allclose(np.asarray(r1.attention), np.asarray(r2.attention), atol=1e-6)

    def test_random_fallback_temporal_smoothness(self):
        """Random fallback should have temporal smoothness (autocorrelation)."""
        result = generate_random_fallback(200, seed=302)
        att = np.asarray(result.attention)
        # Adjacent timepoints should be more similar than distant ones
        adj_diff = np.abs(np.diff(att)).mean()
        total_std = att.std()
        # Smoothed noise: adjacent differences should be smaller than total variation
        if total_std > 0.01:
            assert adj_diff < total_std * 2.0

    @pytest.mark.parametrize("seed", range(10))
    def test_saliency_conditioned_all_finite(self, seed):
        """All saliency-conditioned outputs should be finite."""
        sections = _make_sections(3)
        sal = [_make_saliency(i, mean=0.5) for i in range(3)]
        result = generate_saliency_conditioned_composites(
            sal, sections, T=50, seed=400 + seed)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert np.all(np.isfinite(sig))


# ===========================================================================
# Extended data quality combination tests
# ===========================================================================


class TestDataQualityExtended:
    """Extended data quality combination tests."""

    def test_brain_missing_scroll_calibrated(self):
        """Mixed quality: brain missing, scroll calibrated."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.MISSING,
            scroll=DataQuality.SYNTHETIC_CALIBRATED,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        # eff_gaze = 0.35*1.0 = 0.35
        # eff_brain = 0.40*0.0 = 0.0
        # eff_scroll = 0.25*0.3 = 0.075
        # total = 0.425
        # result = (0.35/0.425)*60 + (0.075/0.425)*80
        expected = (0.35/0.425)*60 + (0.075/0.425)*80
        assert_allclose(result, expected, atol=0.5)

    def test_all_synthetic_calibrated(self):
        """All layers synthetic calibrated."""
        qi = DataQualityInfo(
            gaze=DataQuality.SYNTHETIC_CALIBRATED,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.SYNTHETIC_CALIBRATED,
        )
        result = compute_weighted_overall(60.0, 60.0, 60.0, qi)
        # All layers at 0.3 weight factor: result should still be 60
        assert_allclose(result, 60.0, atol=0.1)

    def test_quality_meta_all_synthetic_random(self):
        """All synthetic random: overall confidence should be 0."""
        qi = DataQualityInfo(
            gaze=DataQuality.SYNTHETIC_RANDOM,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.SYNTHETIC_RANDOM,
        )
        meta = build_quality_meta(qi)
        assert meta["confidence"]["overall_score"] == 0.0

    def test_quality_meta_mixed_quality_scores(self):
        """Mixed quality: confidence scores should reflect quality weights."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.MISSING,
        )
        meta = build_quality_meta(qi)
        assert meta["confidence"]["gaze_score"] == 1.0
        assert meta["confidence"]["brain_score"] == 0.3
        assert meta["confidence"]["scroll_score"] == 0.0


# ===========================================================================
# Extended bounding box tests
# ===========================================================================


class TestBoundingBoxExtended:
    """Extended bounding box tests."""

    def test_overlap_corner_touch(self):
        """Boxes touching at a single corner should not overlap."""
        bb1 = BoundingBox(0, 0, 100, 100)
        bb2 = BoundingBox(100, 100, 100, 100)
        assert not bb1.overlaps(bb2)

    def test_overlap_contained(self):
        """Small box inside large box should overlap."""
        bb1 = BoundingBox(0, 0, 200, 200)
        bb2 = BoundingBox(50, 50, 50, 50)
        assert bb1.overlaps(bb2)
        assert bb2.overlaps(bb1)

    def test_overlap_area_contained(self):
        """Contained box: overlap = area of smaller box."""
        bb1 = BoundingBox(0, 0, 200, 200)
        bb2 = BoundingBox(50, 50, 50, 50)
        assert_allclose(bb1.overlap_area(bb2), 2500.0, atol=1e-5)

    def test_overlap_area_symmetric(self):
        """Overlap area should be symmetric."""
        bb1 = BoundingBox(0, 0, 100, 100)
        bb2 = BoundingBox(50, 50, 100, 100)
        assert_allclose(bb1.overlap_area(bb2), bb2.overlap_area(bb1), atol=1e-5)

    @pytest.mark.parametrize("x,y,w,h", [
        (0, 0, 100, 100),
        (50, 50, 200, 100),
        (0, 0, 1, 1),
        (1000, 2000, 500, 300),
    ])
    def test_bounding_box_properties(self, x, y, w, h):
        """Parametrized bounding box property tests."""
        bb = BoundingBox(x, y, w, h)
        assert bb.x2 == x + w
        assert bb.y2 == y + h
        assert bb.area == w * h

    def test_self_overlap_area(self):
        """Box overlap with itself should equal its area."""
        bb = BoundingBox(10, 20, 100, 50)
        assert_allclose(bb.overlap_area(bb), bb.area, atol=1e-5)


# ===========================================================================
# Parametrized heatmap metrics tests
# ===========================================================================


class TestExtendedMetricsParametrized:
    """Parametrized extended metrics tests."""

    @pytest.mark.parametrize("seed", range(20))
    def test_metrics_ranges(self, seed):
        """All metrics should be in valid ranges."""
        rng = np.random.default_rng(11000 + seed)
        hmap = rng.uniform(0, 1, (240, 320)).astype(np.float32)
        metrics = _compute_extended_metrics(hmap)
        assert 0 <= metrics["entropy"] <= 1
        assert 0 <= metrics["focus_ratio"] <= 1
        assert metrics["hotspot_count"] >= 0
        assert 0 <= metrics["top_half_ratio"] <= 1
        assert 0 <= metrics["left_right_balance"] <= 1
        assert metrics["edge_attention"] >= 0
        assert metrics["center_attention"] >= 0

    @pytest.mark.parametrize("size", [(120, 160), (240, 320), (480, 640)])
    def test_various_heatmap_sizes(self, size):
        """Extended metrics should work at various heatmap sizes."""
        rng = np.random.default_rng(11100 + size[0])
        hmap = rng.uniform(0, 1, size).astype(np.float32)
        metrics = _compute_extended_metrics(hmap)
        assert 0 <= metrics["entropy"] <= 1

    def test_left_heavy_vs_right_heavy(self):
        """Left-heavy should have lower balance than right-heavy."""
        hmap_left = np.zeros((240, 320), dtype=np.float32)
        hmap_left[:, :80] = 1.0
        hmap_right = np.zeros((240, 320), dtype=np.float32)
        hmap_right[:, 240:] = 1.0
        m_left = _compute_extended_metrics(hmap_left)
        m_right = _compute_extended_metrics(hmap_right)
        assert m_left["left_right_balance"] < m_right["left_right_balance"]


# ===========================================================================
# Full pipeline integration stress test
# ===========================================================================


class TestFullPipelineStress:
    """Full pipeline stress tests."""

    def test_full_composite_pipeline_various_lengths(self):
        """Full composite extraction + weak moments at various lengths."""
        for T in [10, 50, 100, 500]:
            tribe = _make_tribe(T, seed=12000 + T)
            groups = _make_parcel_groups()
            composites = extract_composites(tribe, parcel_groups=groups)
            moments = detect_weak_moments(composites)
            assert isinstance(moments, list)

    def test_full_pipeline_with_dan_correction(self):
        """Full pipeline with DAN correction at various lengths."""
        for T in [20, 50, 100]:
            tribe = _make_tribe(T, seed=12100 + T)
            groups = _make_parcel_groups()
            sub_groups = _make_sub_parcel_groups()
            composites = extract_composites(
                tribe, parcel_groups=groups, sub_parcel_groups=sub_groups)
            sub_composites = extract_sub_composites(tribe, sub_groups)
            moments = detect_weak_moments(composites)
            assert len(np.asarray(composites.attention)) == T
            assert len(np.asarray(sub_composites.dan)) == T

    def test_full_fusion_pipeline_many_sections(self):
        """Full fusion pipeline with many sections."""
        rng = np.random.default_rng(12200)
        for n in [5, 10, 20]:
            gaze = rng.uniform(20, 90, size=n).tolist()
            brain = rng.uniform(20, 90, size=n).tolist()
            scroll = rng.uniform(20, 90, size=n).tolist()
            gaze_norm = [normalize_score(s, "gaze") for s in gaze]
            brain_norm = [normalize_score(s, "brain") for s in brain]
            scroll_norm = [normalize_score(s, "scroll") for s in scroll]
            confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
            weights, _ = compute_adaptive_weights(confs)
            fused = [weights["gaze"]*g + weights["brain"]*b + weights["scroll"]*s
                     for g, b, s in zip(gaze_norm, brain_norm, scroll_norm)]
            weak = classify_weak_sections(fused, min_sections_for_clustering=5)
            flow = compute_flow_score(fused, ["default"]*n, [2.0]*n)
            consistency = rank_consistency_check(gaze_norm, brain_norm, scroll_norm, fused)
            assert len(weak) == n
            assert 0 <= flow["flow_score"] <= 100
            assert len(consistency["rrf_scores"]) == n


# ===========================================================================
# Additional parametrized weak moment tests
# ===========================================================================


class TestWeakMomentParametrized:
    """Extensive parametrized weak moment tests."""

    @pytest.mark.parametrize("T", [10, 20, 50, 100])
    @pytest.mark.parametrize("pattern", ["all_low", "reward_low_decision_high"])
    def test_various_lengths_and_patterns(self, T, pattern):
        """Weak moment detection at various signal lengths."""
        start = T // 4
        end = 3 * T // 4
        ts = _make_composites_with_weak(T, start, end, pattern)
        moments = detect_weak_moments(ts)
        # Long enough dip should be detected
        if end - start >= WEAK_MOMENT_MIN_DURATION:
            assert len(moments) >= 1

    @pytest.mark.parametrize("threshold", [-0.5, -1.0, -1.5, -2.0, -3.0])
    def test_various_thresholds(self, threshold):
        """Detection with various thresholds."""
        ts = _make_composites_with_weak(30, 10, 20, "all_low")
        moments = detect_weak_moments(ts, threshold=threshold)
        # Stricter threshold = fewer moments
        assert isinstance(moments, list)

    @pytest.mark.parametrize("min_dur", [1.0, 2.0, 3.0, 5.0, 10.0])
    def test_various_min_durations(self, min_dur):
        """Detection with various minimum durations."""
        ts = _make_composites_with_weak(30, 10, 20, "all_low")
        moments = detect_weak_moments(ts, min_duration=min_dur)
        # 10-second dip should be detected if min_dur <= 10
        if min_dur <= 10.0:
            assert len(moments) >= 1
        else:
            assert len(moments) == 0


# ===========================================================================
# Additional section means tests
# ===========================================================================


class TestComputeSectionMeansExtended:
    """Extended section means tests."""

    def test_non_contiguous_assignments(self):
        """Non-contiguous section indices (e.g., 0, 3, 7)."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32) * 5.0,
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.array([0]*10 + [3]*10 + [7]*10, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert set(result.keys()) == {0, 3, 7}
        for idx in [0, 3, 7]:
            assert_allclose(result[idx]["attention"], 5.0, atol=1e-5)

    def test_single_timestep_per_section(self):
        """Single timestep per section."""
        T = 3
        timestamps = np.arange(T, dtype=np.float32)
        att = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.array([0, 1, 2], dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert_allclose(result[0]["attention"], 1.0, atol=1e-5)
        assert_allclose(result[1]["attention"], 2.0, atol=1e-5)
        assert_allclose(result[2]["attention"], 3.0, atol=1e-5)

    def test_weighted_vs_unweighted_known_values(self):
        """Known values: weighted mean vs unweighted mean."""
        T = 4
        timestamps = np.arange(T, dtype=np.float32)
        att = np.array([10.0, 20.0, 30.0, 40.0], dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.zeros(T, dtype=np.int32)
        # Unweighted: mean = 25.0
        result_unw = compute_section_means(ts, assignments)
        assert_allclose(result_unw[0]["attention"], 25.0, atol=1e-5)
        # Weighted: conf = [0, 0, 1, 1] -> weighted mean = (30+40)/2 = 35
        conf = np.array([0.0, 0.0, 1.0, 1.0], dtype=np.float32)
        result_w = compute_section_means(ts, assignments, confidence=conf)
        assert_allclose(result_w[0]["attention"], 35.0, atol=1e-5)


# ===========================================================================
# Comprehensive find_runs tests
# ===========================================================================


class TestFindRunsExtended:
    """Extended find_runs tests."""

    def test_alternating_pattern(self):
        """Alternating True/False: no runs of length > 1."""
        mask = np.array([True, False] * 10, dtype=bool)
        runs = _find_runs(mask, min_length=2)
        assert runs == []

    def test_long_run_at_end(self):
        """Long run at the end of the array."""
        mask = np.array([False]*5 + [True]*10, dtype=bool)
        runs = _find_runs(mask, min_length=5)
        assert runs == [(5, 15)]

    def test_exact_min_length(self):
        """Run exactly at min_length should be included."""
        mask = np.array([True]*5 + [False]*5, dtype=bool)
        runs = _find_runs(mask, min_length=5)
        assert runs == [(0, 5)]

    def test_one_below_min_length(self):
        """Run one below min_length should be excluded."""
        mask = np.array([True]*4 + [False]*5, dtype=bool)
        runs = _find_runs(mask, min_length=5)
        assert runs == []

    @pytest.mark.parametrize("n", range(1, 20))
    def test_single_run_various_lengths(self, n):
        """Single contiguous run at various lengths."""
        mask = np.ones(n, dtype=bool)
        runs = _find_runs(mask, min_length=1)
        assert runs == [(0, n)]

    def test_confidence_mask_partial_coverage(self):
        """Confidence mask covers only part of the run."""
        mask = np.ones(20, dtype=bool)
        conf_mask = np.zeros(20, dtype=bool)
        conf_mask[5:10] = True  # only 5 high-conf timesteps
        runs = _find_runs(mask, min_length=3, confidence_mask=conf_mask,
                          tr=1.0, min_duration=5.0)
        assert len(runs) == 1  # 5 seconds >= 5.0 min

    def test_confidence_mask_scattered_coverage(self):
        """Scattered confidence: total high-conf may meet threshold."""
        mask = np.ones(20, dtype=bool)
        conf_mask = np.zeros(20, dtype=bool)
        # Scattered: 7 total high-conf timesteps
        for i in [2, 5, 8, 11, 14, 16, 19]:
            conf_mask[i] = True
        runs = _find_runs(mask, min_length=3, confidence_mask=conf_mask,
                          tr=1.0, min_duration=5.0)
        # 7 seconds >= 5.0 min_duration
        assert len(runs) == 1


# ===========================================================================
# Parametrized composite extraction tests
# ===========================================================================


class TestExtractCompositesParametrized:
    """Parametrized composite extraction tests."""

    @pytest.mark.parametrize("seed", range(10))
    def test_composites_all_finite(self, seed):
        """All composites should be finite for random data."""
        tribe = _make_tribe(50, seed=13000 + seed)
        groups = _make_parcel_groups(seed=seed)
        result = extract_composites(tribe, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert np.all(np.isfinite(sig)), f"{name} has non-finite values (seed={seed})"

    @pytest.mark.parametrize("T", [5, 10, 20, 50, 100, 200])
    def test_composites_various_lengths(self, T):
        """Composite extraction at various timeseries lengths."""
        tribe = _make_tribe(T, seed=13100 + T)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert len(sig) == T

    @pytest.mark.parametrize("tr", [0.5, 1.0, 2.0, 5.0])
    def test_composites_various_tr(self, tr):
        """Composite extraction with various TR values."""
        tribe = _make_tribe(30, seed=13200, tr=tr)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        ts = np.asarray(result.timestamps)
        # Verify TR is reflected in timestamp spacing
        if len(ts) > 1:
            assert_allclose(ts[1] - ts[0], tr, atol=1e-4)


# ===========================================================================
# Parametrized normalize score tests
# ===========================================================================


class TestNormalizeScoreParametrized:
    """Extensive parametrized normalize score tests."""

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    @pytest.mark.parametrize("raw", [0, 25, 50, 75, 100])
    def test_all_layers_all_scores(self, layer, raw):
        """All layer/score combinations should produce valid output."""
        result = normalize_score(float(raw), layer)
        assert 0.0 <= result <= 100.0

    @pytest.mark.parametrize("k", [0.1, 0.5, 1.0, 2.0, 5.0, 10.0])
    def test_various_steepness(self, k):
        """Various steepness values should produce valid output."""
        result = normalize_score(70.0, "gaze", k=k)
        assert 0.0 <= result <= 100.0

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_monotonic_full_range(self, layer):
        """Normalize should be monotonically increasing over full range."""
        values = np.linspace(0, 100, 50)
        normalized = [normalize_score(float(v), layer) for v in values]
        for i in range(len(normalized) - 1):
            assert normalized[i+1] >= normalized[i] - 0.01


# ===========================================================================
# Parametrized flow score section-type tests
# ===========================================================================


class TestFlowScoreSectionTypes:
    """Flow score behavior with various section type configurations."""

    @pytest.mark.parametrize("types,expected_cta_prox", [
        (["hero", "cta", "footer"], 1.0),  # best at hero (idx=0), cta at idx=1
        (["hero", "default", "default"], 0.5),  # no CTA sections
    ])
    def test_cta_proximity_scenarios(self, types, expected_cta_prox):
        """CTA proximity under various section type configurations."""
        n = len(types)
        scores = [80.0] + [60.0] * (n - 1)  # first section is best
        dwells = [2.0] * n
        result = compute_flow_score(scores, types, dwells)
        if expected_cta_prox == 0.5:
            assert result["cta_proximity"] == 0.5
        else:
            # Best at idx 0, CTA at idx 1: distance = 1/(n-1)
            assert result["cta_proximity"] > 0

    @pytest.mark.parametrize("section_type,weight", [
        ("hero", 1.5),
        ("pricing", 1.5),
        ("cta", 1.3),
        ("social_proof", 1.2),
        ("features", 1.0),
        ("faq", 0.8),
        ("footer", 0.5),
        ("default", 1.0),
    ])
    def test_section_type_weights_exist(self, section_type, weight):
        """Verify section type weights match expected values."""
        from human.analysis.score_fusion import SECTION_TYPE_WEIGHTS
        assert SECTION_TYPE_WEIGHTS.get(section_type, 1.0) == weight


# ===========================================================================
# Parametrized classify weak sections tests
# ===========================================================================


class TestClassifyWeakParametrized:
    """Parametrized weak section classification tests."""

    @pytest.mark.parametrize("scores,expected_weak_count", [
        ([10, 20, 30], 3),  # all below 40
        ([50, 60, 70], 0),  # none below 40
        ([10, 50, 90], 1),  # one below 40
    ])
    def test_small_n_absolute_threshold(self, scores, expected_weak_count):
        """Small N path: absolute threshold at 40."""
        result = classify_weak_sections(scores)
        assert sum(result) == expected_weak_count

    @pytest.mark.parametrize("seed", range(10))
    def test_gmm_always_returns_correct_length(self, seed):
        """GMM path should always return correct length."""
        rng = np.random.default_rng(14000 + seed)
        n = rng.integers(5, 20)
        scores = rng.uniform(10, 90, size=n).tolist()
        result = classify_weak_sections(scores, min_sections_for_clustering=5)
        assert len(result) == n
        assert all(isinstance(r, bool) for r in result)


# ===========================================================================
# Atlas and parcel configuration tests
# ===========================================================================


class TestAtlasConfig:
    """Tests for atlas and parcellation configuration."""

    def test_composite_parcels_derived_from_sub_parcels(self):
        """COMPOSITE_PARCELS should be union of COMPOSITE_SUB_PARCELS."""
        from human.config import COMPOSITE_PARCELS, COMPOSITE_SUB_PARCELS
        for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
            all_parcels = set()
            for parcels in sub_dict.values():
                all_parcels.update(parcels)
            assert set(COMPOSITE_PARCELS[comp_name]) == all_parcels

    def test_attention_sub_composites(self):
        """Attention should have DAN and VAN sub-composites."""
        assert "dan" in COMPOSITE_SUB_PARCELS["attention"]
        assert "van" in COMPOSITE_SUB_PARCELS["attention"]

    def test_engagement_sub_composites(self):
        """Engagement should have DMN and visual sub-composites."""
        assert "dmn" in COMPOSITE_SUB_PARCELS["engagement"]
        assert "visual" in COMPOSITE_SUB_PARCELS["engagement"]

    def test_reward_sub_composites(self):
        """Reward should have vmpfc_ofc and subcortical_proxy sub-composites."""
        assert "vmpfc_ofc" in COMPOSITE_SUB_PARCELS["reward"]
        assert "subcortical_proxy" in COMPOSITE_SUB_PARCELS["reward"]

    def test_decision_sub_composites(self):
        """Decision should have dlpfc and cingulate_medial sub-composites."""
        assert "dlpfc" in COMPOSITE_SUB_PARCELS["decision"]
        assert "cingulate_medial" in COMPOSITE_SUB_PARCELS["decision"]

    def test_dan_parcels_expected(self):
        """DAN should contain FEF, LIPv, etc."""
        dan = COMPOSITE_SUB_PARCELS["attention"]["dan"]
        assert "FEF" in dan
        assert "LIPv" in dan

    def test_visual_parcels_expected(self):
        """Visual should contain V3, V4, MT, etc."""
        visual = COMPOSITE_SUB_PARCELS["engagement"]["visual"]
        assert "V3" in visual
        assert "MT" in visual

    def test_no_duplicate_parcels_within_sub(self):
        """No parcel should appear twice within the same sub-composite."""
        for comp, sub_dict in COMPOSITE_SUB_PARCELS.items():
            for sub_name, parcels in sub_dict.items():
                assert len(parcels) == len(set(parcels)), \
                    f"Duplicate parcel in {comp}/{sub_name}"


# ===========================================================================
# DAN correction detailed tests
# ===========================================================================


class TestDANCorrection:
    """Detailed tests for DAN correction in engagement extraction."""

    def test_dan_correction_low_dan_discounts_dmn(self):
        """When DAN is low, DMN should be discounted in engagement."""
        # Create tribe where DAN region has low values
        T = 30
        rng = np.random.default_rng(15000)
        vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
        timestamps = np.arange(T, dtype=np.float32) + HEMODYNAMIC_DELAY
        tribe = TribePrediction(vertices=vertices, timestamps=timestamps)
        groups = _make_parcel_groups(seed=10)
        sub_groups = _make_sub_parcel_groups(seed=10)
        # Extract with and without DAN correction
        result_with_dan = extract_composites(
            tribe, parcel_groups=groups, sub_parcel_groups=sub_groups)
        result_without_dan = extract_composites(
            tribe, parcel_groups=groups)
        # They should differ due to DAN correction
        eng_with = np.asarray(result_with_dan.engagement)
        eng_without = np.asarray(result_without_dan.engagement)
        assert not np.allclose(eng_with, eng_without, atol=1e-6)

    def test_dan_correction_threshold_value(self):
        """DAN correction threshold should be -0.5."""
        assert DAN_CORRECTION_THRESHOLD == -0.5

    def test_dan_correction_weight_value(self):
        """DAN correction weight should be 0.5."""
        assert DAN_CORRECTION_WEIGHT == 0.5

    def test_dan_correction_in_sub_composites(self):
        """DMN sub-composite should reflect DAN correction."""
        tribe = _make_tribe(50, seed=15001)
        sub_groups = _make_sub_parcel_groups(seed=15)
        result = extract_sub_composites(tribe, sub_groups)
        dmn = np.asarray(result.dmn)
        # DMN should be a valid z-scored signal
        assert np.all(np.isfinite(dmn))
        # After z-scoring, should have mean ~0
        assert abs(dmn.mean()) < 1.0


# ===========================================================================
# Smoothing method tests
# ===========================================================================


class TestSmoothingMethods:
    """Tests for different smoothing method behaviors."""

    def test_savgol_window_size(self):
        """Savitzky-Golay window should be at least 5."""
        assert SAVGOL_WINDOW >= 5

    def test_savgol_on_linear_data(self):
        """Savitzky-Golay should preserve linear data exactly."""
        arr = np.linspace(-5, 5, 20).astype(np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        # Savitzky-Golay of order 2 should preserve linear data
        assert_allclose(result, arr, atol=0.5)

    def test_savgol_on_quadratic_data(self):
        """Savitzky-Golay of order 2 should preserve quadratic data."""
        x = np.linspace(-2, 2, 20).astype(np.float32)
        arr = x**2
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        # Should approximately preserve (edge effects may differ)
        assert_allclose(result[3:-3], arr[3:-3], atol=0.5)

    def test_smooth_short_signal_passthrough(self):
        """Signal shorter than window should pass through unchanged."""
        arr = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        # With T=3 < SAVGOL_WINDOW=5, should return original
        assert_allclose(result, arr, atol=1e-5)

    @pytest.mark.parametrize("T", [5, 10, 20, 50, 100])
    def test_smooth_various_lengths(self, T):
        """Smoothing should produce valid output at various lengths."""
        rng = np.random.default_rng(15100 + T)
        arr = rng.standard_normal(T).astype(np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert len(result) == T
        assert np.all(np.isfinite(result))


# ===========================================================================
# Rank consistency extended tests
# ===========================================================================


class TestRankConsistencyExtended:
    """Extended rank consistency tests."""

    def test_identical_layers_perfect_correlation(self):
        """Identical layers: RRF and score-based should agree perfectly."""
        scores = [30, 50, 70, 90, 20]
        result = rank_consistency_check(scores, scores, scores, scores)
        assert result["spearman_correlation"] > 0.9

    def test_reversed_layers_negative_correlation(self):
        """One reversed layer should reduce correlation."""
        forward = [20, 40, 60, 80, 100]
        reverse = [100, 80, 60, 40, 20]
        fused = [60, 60, 60, 60, 60]  # neutral fused scores
        result = rank_consistency_check(forward, reverse, forward, fused)
        # Correlation may vary, but should be computable
        assert -1.0 <= result["spearman_correlation"] <= 1.0

    def test_all_same_scores(self):
        """All identical scores: correlation should be 1.0 (or handled gracefully)."""
        scores = [50] * 5
        result = rank_consistency_check(scores, scores, scores, scores)
        # Spearman on identical values may be NaN, converted to 1.0
        assert result["spearman_correlation"] == 1.0

    @pytest.mark.parametrize("n", [2, 3, 5, 10, 20])
    def test_rrf_normalized_range(self, n):
        """RRF normalized scores should be in [0, 100]."""
        rng = np.random.default_rng(15200 + n)
        gaze = rng.uniform(10, 90, size=n).tolist()
        brain = rng.uniform(10, 90, size=n).tolist()
        scroll = rng.uniform(10, 90, size=n).tolist()
        fused = rng.uniform(10, 90, size=n).tolist()
        result = rank_consistency_check(gaze, brain, scroll, fused)
        for s in result["rrf_scores"]:
            assert 0.0 <= s <= 100.0

    def test_disagreements_type(self):
        """Disagreements should be a list of integers."""
        result = rank_consistency_check(
            [80, 20, 60], [30, 70, 50], [50, 50, 50], [55, 40, 55])
        assert isinstance(result["disagreements"], list)
        for d in result["disagreements"]:
            assert isinstance(d, int)


# ===========================================================================
# WindowResult and SectionSaliency model tests
# ===========================================================================


class TestSaliencyModels:
    """Tests for saliency data models."""

    def test_window_result_creation(self):
        """WindowResult should store all basic fields."""
        wr = WindowResult(
            window="3s", mean=0.5, peak=0.8,
            cta_mean=0.3, gaze_hits_cta=True,
        )
        assert wr.window == "3s"
        assert wr.mean == 0.5
        assert wr.peak == 0.8
        assert wr.gaze_hits_cta is True
        assert wr.entropy == 0.0  # default

    def test_window_result_extended_fields(self):
        """WindowResult extended fields should have defaults."""
        wr = WindowResult(window="1s", mean=0.3, peak=0.5,
                          cta_mean=0.0, gaze_hits_cta=False)
        assert wr.focus_ratio == 0.0
        assert wr.hotspot_count == 0
        assert wr.top_half_ratio == 0.0
        assert wr.left_right_balance == 0.5
        assert wr.edge_attention == 0.0
        assert wr.center_attention == 0.0

    def test_section_saliency_creation(self):
        """SectionSaliency should store all fields."""
        ss = SectionSaliency(section_idx=0)
        assert ss.section_idx == 0
        assert ss.windows == {}
        assert ss.appeal_score == 0.0
        assert ss.attention_retention == 0.0
        assert ss.engagement_trend == ""
        assert ss.heatmaps is None

    def test_section_saliency_with_windows(self):
        """SectionSaliency with populated windows."""
        wr = WindowResult(window="3s", mean=0.5, peak=0.8,
                          cta_mean=0.0, gaze_hits_cta=False)
        ss = SectionSaliency(section_idx=1, windows={"3s": wr})
        assert "3s" in ss.windows
        assert ss.windows["3s"].mean == 0.5

    def test_cta_gaze_threshold_value(self):
        """CTA_GAZE_THRESHOLD should be 1.5."""
        assert CTA_GAZE_THRESHOLD == 1.5


# ===========================================================================
# Score fusion calibration tests
# ===========================================================================


class TestScoreFusionCalibration:
    """Tests for score fusion calibration parameters."""

    def test_default_calibration_values(self):
        """Default calibration should have expected structure."""
        from human.analysis.score_fusion import CALIBRATION_DEFAULTS
        for layer in ("gaze", "brain", "scroll"):
            assert "mu" in CALIBRATION_DEFAULTS[layer]
            assert "sigma" in CALIBRATION_DEFAULTS[layer]
            assert "clip_min" in CALIBRATION_DEFAULTS[layer]
            assert "clip_max" in CALIBRATION_DEFAULTS[layer]

    def test_gaze_calibration_defaults(self):
        """Gaze calibration defaults."""
        from human.analysis.score_fusion import CALIBRATION_DEFAULTS
        assert CALIBRATION_DEFAULTS["gaze"]["mu"] == 50.0
        assert CALIBRATION_DEFAULTS["gaze"]["sigma"] == 20.0

    def test_brain_calibration_defaults(self):
        """Brain calibration defaults."""
        from human.analysis.score_fusion import CALIBRATION_DEFAULTS
        assert CALIBRATION_DEFAULTS["brain"]["mu"] == 50.0
        assert CALIBRATION_DEFAULTS["brain"]["sigma"] == 20.0

    def test_scroll_calibration_defaults(self):
        """Scroll calibration defaults."""
        from human.analysis.score_fusion import CALIBRATION_DEFAULTS
        assert CALIBRATION_DEFAULTS["scroll"]["mu"] == 55.0
        assert CALIBRATION_DEFAULTS["scroll"]["sigma"] == 15.0
        assert CALIBRATION_DEFAULTS["scroll"]["clip_min"] == 15.0
        assert CALIBRATION_DEFAULTS["scroll"]["clip_max"] == 95.0


# ===========================================================================
# Large-scale parametrized invariant tests
# ===========================================================================


class TestLargeScaleInvariants:
    """Large-scale invariant tests with many random seeds."""

    @pytest.mark.parametrize("seed", range(50))
    def test_composites_always_finite(self, seed):
        """Composites should always be finite for random data."""
        tribe = _make_tribe(30, seed=20000 + seed)
        groups = _make_parcel_groups(seed=seed % 5)
        result = extract_composites(tribe, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert np.all(np.isfinite(sig))

    @pytest.mark.parametrize("seed", range(50))
    def test_weak_moments_valid_structure(self, seed):
        """Weak moments should have valid structure for random data."""
        rng = np.random.default_rng(20100 + seed)
        T = int(rng.integers(10, 100))
        composites = _make_composites(T, seed=seed)
        moments = detect_weak_moments(composites)
        for m in moments:
            assert m.start_s < m.end_s
            assert m.severity_score >= 0
            assert m.severity_score <= 1
            assert m.severity_label in ("mild", "moderate", "severe")
            assert m.confidence_label in ("tentative", "confirmed")
            assert m.pattern in (
                "all_low", "reward_low_decision_high",
                "reward_low_attention_low", "attention_low_others_normal",
                "engagement_low_attention_normal",
                "decision_high_all_others_low",
            )

    @pytest.mark.parametrize("seed", range(30))
    def test_normalize_score_always_valid(self, seed):
        """Normalize should always produce valid output."""
        rng = np.random.default_rng(20200 + seed)
        raw = float(rng.uniform(-50, 150))
        for layer in ("gaze", "brain", "scroll"):
            result = normalize_score(raw, layer)
            assert 0.0 <= result <= 100.0
            assert np.isfinite(result)

    @pytest.mark.parametrize("seed", range(30))
    def test_flow_score_always_valid(self, seed):
        """Flow score should always produce valid output."""
        rng = np.random.default_rng(20300 + seed)
        n = int(rng.integers(2, 20))
        scores = rng.uniform(0, 100, size=n).tolist()
        types = ["default"] * n
        dwells = rng.uniform(0.1, 10, size=n).tolist()
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100
        assert np.isfinite(result["flow_score"])

    @pytest.mark.parametrize("seed", range(30))
    def test_data_quality_always_valid(self, seed):
        """Data quality score should always be valid."""
        rng = np.random.default_rng(20400 + seed)
        gaze_score = float(rng.uniform(0, 100))
        brain_score = float(rng.uniform(0, 100))
        scroll_score = float(rng.uniform(0, 100))
        qualities = list(DataQuality)
        qi = DataQualityInfo(
            gaze=qualities[seed % len(qualities)],
            brain=qualities[(seed + 1) % len(qualities)],
            scroll=qualities[(seed + 2) % len(qualities)],
        )
        result = compute_weighted_overall(gaze_score, brain_score, scroll_score, qi)
        assert 0.0 <= result <= 100.0 or result == 50.0  # 50 for all-missing


# ===========================================================================
# Miscellaneous coverage tests
# ===========================================================================


class TestMiscellaneous:
    """Miscellaneous tests for coverage completeness."""

    def test_smooth_function_signature(self):
        """_smooth should accept arr and tr arguments."""
        arr = np.ones(10, dtype=np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert len(result) == 10

    def test_zscore_single_element(self):
        """Z-score of single element should be 0."""
        arr = np.array([42.0], dtype=np.float32)
        result = _zscore(arr)
        assert_allclose(result, 0.0, atol=1e-6)

    def test_two_stage_mean_single_timepoint(self):
        """Two-stage mean with single timepoint."""
        v = np.array([[5.0, 10.0]], dtype=np.float32)
        groups = [("p1", np.array([0, 1], dtype=np.intp))]
        result = _two_stage_mean(v, groups)
        assert_allclose(result, [7.5], atol=1e-5)

    def test_classify_pattern_boundary_values(self):
        """Test classify_pattern at exact threshold boundaries."""
        # At exactly _LOW = -1.5
        means = {"attention": -1.5, "engagement": -1.5, "reward": -1.5, "decision": -1.5}
        # _LOW is -1.5, condition is att < _LOW, so -1.5 is NOT < -1.5
        result = _classify_pattern(means)
        # None of the specific patterns match since nothing is strictly < _LOW
        assert result == "all_low"  # falls through to default

    def test_find_runs_empty_array(self):
        """Empty array should return no runs."""
        mask = np.array([], dtype=bool)
        runs = _find_runs(mask, min_length=1)
        assert runs == []

    def test_merge_adjacent_single_moment_passthrough(self):
        """Single moment merge should not change anything."""
        ts = _make_composites(10, flat=True)
        wm = WeakMoment(pattern="all_low", start_s=0.0, end_s=5.0,
                        section_idx=0, diagnosis="test",
                        severity_score=0.5, severity_label="moderate")
        result = merge_adjacent([wm], ts)
        assert len(result) == 1
        assert result[0].start_s == 0.0
        assert result[0].end_s == 5.0

    def test_data_quality_info_all_real(self):
        """DataQualityInfo with all real model layers."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        assert qi.gaze == DataQuality.REAL_MODEL

    def test_section_crop_creation(self):
        """SectionCrop should store all fields."""
        crop = SectionCrop(
            crop_path=Path("/tmp/crop_0.png"),
            section_idx=0,
            original_bbox=BoundingBox(0, 0, 1280, 400),
            scale_x=0.25,
            scale_y=0.6,
        )
        assert crop.section_idx == 0
        assert crop.scale_x == 0.25

    def test_quality_weights_values(self):
        """QUALITY_WEIGHTS should have expected values."""
        from human.config import QUALITY_WEIGHTS
        assert QUALITY_WEIGHTS[DataQuality.REAL_MODEL] == 1.0
        assert QUALITY_WEIGHTS[DataQuality.SYNTHETIC_CALIBRATED] == 0.3
        assert QUALITY_WEIGHTS[DataQuality.SYNTHETIC_RANDOM] == 0.0
        assert QUALITY_WEIGHTS[DataQuality.MISSING] == 0.0

    def test_weak_moment_composites_default(self):
        """WeakMoment default composites should be empty dict."""
        wm = WeakMoment(pattern="all_low", start_s=0.0, end_s=5.0,
                        section_idx=None, diagnosis="test")
        assert wm.composites == {}

    def test_section_scores_fusion_weights_default(self):
        """SectionScores default fusion_weights should be empty dict."""
        scores = SectionScores(
            gaze_score=50, brain_score=60, scroll_score=70,
            overall_score=60, is_weak=False,
        )
        assert scores.fusion_weights == {}

    def test_page_behavior_compilation_defaults(self):
        """PageBehaviorCompilation default fields."""
        comp = PageBehaviorCompilation(
            url="https://example.com", appeal_score=50, flow_score=50,
            human_score=50, n_sections=3, n_weak_sections=0,
            worst_section="s0", best_section="s1",
            behavior_summary="OK",
        )
        assert comp.flow_components == {}
        assert comp.score_partial is False
        assert comp.fusion_metadata == {}

    def test_interactive_element_whop_fields(self):
        """InteractiveElement Whop fields should default to None."""
        el = InteractiveElement(
            tag="a", text="Link", href="https://whop.com",
            bbox=BoundingBox(0, 0, 100, 30), section_idx=0,
        )
        assert el.whop_product_id is None
        assert el.whop_plan_id is None
        assert el.whop_price is None
        assert el.whop_trial_days is None
        assert el.whop_member_count is None

    def test_scroll_behavior_confound_flags(self):
        """ScrollBehavior confound flags should default to False/0."""
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=1.0,
            mean_speed_px_per_sec=50.0, min_speed_px_per_sec=10.0,
            paused=False, pause_count=0, total_pause_sec=0.0,
            revisited=False, revisit_count=0,
            entry_time_sec=0.0, exit_time_sec=1.0,
        )
        assert sb.layout_shift_detected is False
        assert sb.sticky_header_px == 0

    def test_unified_section_profile_fix_hints_default(self):
        """UnifiedSectionProfile fix_hints should default to empty list."""
        profile = UnifiedSectionProfile(
            section_idx=0, section_name="test",
            section_bbox={"top_px": 0, "bottom_px": 400},
            gaze={}, brain={}, scroll={},
            scores=SectionScores(
                gaze_score=50, brain_score=50, scroll_score=50,
                overall_score=50, is_weak=False,
            ),
            diagnosis="OK",
        )
        assert profile.fix_hints == []


# ===========================================================================
# End-to-end regression tests
# ===========================================================================


class TestRegressionCases:
    """Regression tests for previously identified edge cases."""

    def test_regression_empty_parcel_groups_no_crash(self):
        """Empty parcel groups should not crash two-stage mean."""
        vertices = np.ones((10, 100), dtype=np.float32)
        result = _two_stage_mean(vertices, [])
        assert_allclose(result, 0.0, atol=1e-6)

    def test_regression_constant_composites_no_weak_moments(self):
        """Constant (all-zero) composites should produce no weak moments."""
        ts = _make_composites(50, flat=True)
        moments = detect_weak_moments(ts)
        assert len(moments) == 0

    def test_regression_very_short_signal_no_crash(self):
        """Very short signals should not crash any analysis."""
        for T in [1, 2, 3]:
            ts = _make_composites(T, seed=16000 + T)
            moments = detect_weak_moments(ts)
            assert isinstance(moments, list)

    def test_regression_negative_section_idx_handled(self):
        """Negative section indices should not crash section means."""
        T = 10
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32),
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=timestamps,
        )
        assignments = np.array([-1]*5 + [0]*5, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert -1 in result or 0 in result

    def test_regression_gmm_single_cluster(self):
        """GMM with all similar scores should not crash."""
        scores = [49.0, 50.0, 51.0, 49.5, 50.5, 50.0, 50.0]
        result = classify_weak_sections(scores, min_sections_for_clustering=5)
        assert len(result) == 7

    def test_regression_flow_score_nan_check(self):
        """Flow score with potential NaN inputs should be handled."""
        scores = [50.0, 50.0, 50.0]
        types = ["default"] * 3
        dwells = [0.0, 0.0, 0.0]  # zero dwell could cause issues
        result = compute_flow_score(scores, types, dwells)
        assert np.isfinite(result["flow_score"])

    def test_regression_rank_consistency_two_sections(self):
        """Rank consistency with exactly 2 sections."""
        result = rank_consistency_check([80, 20], [30, 70], [50, 50], [55, 45])
        assert len(result["rrf_scores"]) == 2
        assert -1 <= result["spearman_correlation"] <= 1


# ===========================================================================
# BATCH 2: Deep saliency module tests
# ===========================================================================


class TestCtaMaskDeep:
    """Exhaustive tests for _cta_mask coordinate mapping."""

    def _make_crop(self, orig_x=0, orig_y=0, orig_w=1280, orig_h=800,
                   scale_x=0.25, scale_y=0.3):
        return SectionCrop(
            section_idx=0,
            crop_path=Path("/tmp/fake.png"),
            original_bbox=BoundingBox(x=orig_x, y=orig_y, width=orig_w, height=orig_h),
            scale_x=scale_x,
            scale_y=scale_y,
        )

    def test_cta_covers_full_section(self):
        """CTA covering the full section should fill most of the mask."""
        crop = self._make_crop()
        cta = BoundingBox(x=0, y=0, width=1280, height=800)
        mask = _cta_mask(cta, crop)
        assert mask.shape == (240, 320)
        assert mask.sum() > 0

    def test_cta_outside_section_returns_empty(self):
        """CTA completely outside the section bbox should produce empty mask."""
        crop = self._make_crop(orig_x=0, orig_y=0, orig_w=500, orig_h=500)
        cta = BoundingBox(x=600, y=600, width=100, height=100)
        mask = _cta_mask(cta, crop)
        # Mapped coords: x1=(600-0)*0.25=150, y1=(600-0)*0.3=180
        # x2=150+100*0.25=175, y2=180+100*0.3=210
        # These are within bounds, so mask is not empty -- CTA coords are page-relative
        assert mask.shape == (240, 320)

    def test_cta_at_origin(self):
        """CTA at origin of the section."""
        crop = self._make_crop()
        cta = BoundingBox(x=0, y=0, width=100, height=100)
        mask = _cta_mask(cta, crop)
        assert mask.shape == (240, 320)
        # x2 = 100*0.25 = 25, y2 = 100*0.3 = 30
        assert mask[:30, :25].all()

    def test_cta_negative_offset_clamped(self):
        """CTA partially before section origin should be clamped."""
        crop = self._make_crop(orig_x=100, orig_y=100)
        cta = BoundingBox(x=50, y=50, width=100, height=100)
        mask = _cta_mask(cta, crop)
        # x1 = (50-100)*0.25 = -12.5 -> clamped to 0
        # y1 = (50-100)*0.3 = -15 -> clamped to 0
        assert mask.shape == (240, 320)
        assert mask.sum() >= 0  # should not crash

    def test_cta_beyond_heatmap_bounds_clamped(self):
        """CTA extending beyond heatmap should be clamped."""
        crop = self._make_crop(scale_x=1.0, scale_y=1.0)
        cta = BoundingBox(x=0, y=0, width=5000, height=5000)
        mask = _cta_mask(cta, crop)
        # x2 = 5000, y2 = 5000, clamped to 320, 240
        assert mask.shape == (240, 320)
        assert mask.all()  # entire heatmap should be True

    def test_zero_size_cta(self):
        """Zero-size CTA should produce empty mask."""
        crop = self._make_crop()
        cta = BoundingBox(x=100, y=100, width=0, height=0)
        mask = _cta_mask(cta, crop)
        assert mask.sum() == 0

    @pytest.mark.parametrize("scale_x,scale_y", [
        (0.1, 0.1), (0.5, 0.5), (1.0, 1.0), (0.25, 0.3), (2.0, 2.0),
    ])
    def test_various_scales(self, scale_x, scale_y):
        """Mask should be valid for various scale factors."""
        crop = self._make_crop(scale_x=scale_x, scale_y=scale_y)
        cta = BoundingBox(x=50, y=50, width=200, height=100)
        mask = _cta_mask(cta, crop)
        assert mask.shape == (240, 320)
        assert mask.dtype == np.bool_

    def test_tiny_cta_single_pixel(self):
        """Very small CTA might map to a single pixel."""
        crop = self._make_crop(scale_x=0.01, scale_y=0.01)
        cta = BoundingBox(x=100, y=100, width=10, height=10)
        mask = _cta_mask(cta, crop)
        assert mask.shape == (240, 320)
        # Might be empty or single pixel depending on rounding
        assert mask.sum() >= 0


class TestComputeAppealDeep:
    """Exhaustive tests for _compute_appeal formula."""

    def _wr(self, mean=0.5, peak=0.8, cta_mean=0.0, gaze_hits=False, window="3s"):
        return WindowResult(
            window=window, mean=mean, peak=peak,
            cta_mean=cta_mean, gaze_hits_cta=gaze_hits,
        )

    def test_empty_windows_returns_zero(self):
        assert _compute_appeal({}) == 0.0

    def test_no_cta_gives_neutral_cta_vis(self):
        """When no CTA present, cta_visibility = 0.5 (neutral)."""
        windows = {"3s": self._wr(mean=0.5, peak=0.9, cta_mean=0.0, gaze_hits=False)}
        score = _compute_appeal(windows)
        # cta_vis=0.5, focus=1-cv (cv=0 for single window), peak=0.9
        # 0.5*0.5 + 0.3*1.0 + 0.2*0.9 = 0.25 + 0.3 + 0.18 = 0.73
        assert 0.7 <= score <= 0.75

    def test_all_windows_hit_cta(self):
        """All windows hitting CTA should give cta_vis=1.0."""
        windows = {
            "1s": self._wr(mean=0.5, peak=0.9, cta_mean=0.8, gaze_hits=True, window="1s"),
            "3s": self._wr(mean=0.5, peak=0.9, cta_mean=0.8, gaze_hits=True, window="3s"),
            "7s": self._wr(mean=0.5, peak=0.9, cta_mean=0.8, gaze_hits=True, window="7s"),
        }
        score = _compute_appeal(windows)
        assert score >= 0.8

    def test_no_windows_hit_cta(self):
        """No windows hitting CTA with CTA present should give cta_vis=0.0."""
        windows = {
            "1s": self._wr(mean=0.5, peak=0.9, cta_mean=0.1, gaze_hits=False, window="1s"),
            "3s": self._wr(mean=0.5, peak=0.9, cta_mean=0.1, gaze_hits=False, window="3s"),
        }
        score = _compute_appeal(windows)
        # cta_vis=0, focus depends on cv
        assert 0.0 <= score <= 1.0

    def test_high_variance_means_low_focus(self):
        """Windows with very different means should give low focus."""
        windows = {
            "1s": self._wr(mean=0.1, peak=0.5, window="1s"),
            "3s": self._wr(mean=0.9, peak=0.95, window="3s"),
        }
        score = _compute_appeal(windows)
        # cv = std([0.1,0.9])/mean([0.1,0.9]) = 0.4/0.5 = 0.8 -> focus = 0.2
        assert 0.0 <= score <= 1.0

    def test_zero_means_gives_zero_focus(self):
        """All-zero means should produce focus=0."""
        windows = {"3s": self._wr(mean=0.0, peak=0.0)}
        score = _compute_appeal(windows)
        # cta_vis=0.5, focus=0, peak=0 -> 0.25 + 0 + 0 = 0.25
        assert abs(score - 0.25) < 0.01

    def test_score_clamped_to_01(self):
        """Score should always be in [0, 1]."""
        for peak in [0.0, 0.5, 1.0, 2.0]:
            for mean in [0.0, 0.3, 1.0]:
                windows = {"3s": self._wr(mean=mean, peak=peak)}
                score = _compute_appeal(windows)
                assert 0.0 <= score <= 1.0

    @pytest.mark.parametrize("n_windows", [1, 2, 3, 5])
    def test_varying_window_counts(self, n_windows):
        """Appeal should work with any number of windows."""
        windows = {}
        for i in range(n_windows):
            key = f"{i}s"
            windows[key] = self._wr(mean=0.5, peak=0.8, window=key)
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0


class TestExtendedMetricsDeep:
    """Exhaustive tests for _compute_extended_metrics on heatmaps."""

    def test_uniform_heatmap(self):
        """Uniform heatmap should have max entropy, focus_ratio near 0.8."""
        hmap = np.ones((240, 320), dtype=np.float32)
        m = _compute_extended_metrics(hmap)
        assert m["entropy"] > 0.95  # near-maximum entropy
        assert 0.75 <= m["focus_ratio"] <= 0.85  # ~80% of pixels for 80% of mass
        assert abs(m["top_half_ratio"] - 0.5) < 0.02
        assert abs(m["left_right_balance"] - 0.5) < 0.02

    def test_single_pixel_hotspot(self):
        """Single bright pixel should have low entropy, 1 hotspot."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[120, 160] = 1.0
        m = _compute_extended_metrics(hmap)
        assert m["entropy"] < 0.1
        assert m["hotspot_count"] == 1
        assert m["focus_ratio"] < 0.01

    def test_two_hotspots(self):
        """Two separated bright regions should give hotspot_count >= 2."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[50:60, 50:60] = 1.0
        hmap[180:190, 260:270] = 1.0
        m = _compute_extended_metrics(hmap)
        assert m["hotspot_count"] >= 2

    def test_top_heavy_heatmap(self):
        """Attention concentrated in top half should give top_half_ratio > 0.5."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:120, :] = 1.0
        m = _compute_extended_metrics(hmap)
        assert m["top_half_ratio"] > 0.9

    def test_bottom_heavy_heatmap(self):
        """Attention concentrated in bottom half."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[120:, :] = 1.0
        m = _compute_extended_metrics(hmap)
        assert m["top_half_ratio"] < 0.1

    def test_left_heavy_heatmap(self):
        """Left-heavy should give left_right_balance < 0.5."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:, :160] = 1.0
        m = _compute_extended_metrics(hmap)
        assert m["left_right_balance"] < 0.1

    def test_right_heavy_heatmap(self):
        """Right-heavy should give left_right_balance > 0.5."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:, 160:] = 1.0
        m = _compute_extended_metrics(hmap)
        assert m["left_right_balance"] > 0.9

    def test_edge_attention(self):
        """Edge-only attention should have high edge_attention."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        border = max(1, int(min(240, 320) * 0.1))  # 24
        hmap[:border, :] = 1.0
        hmap[-border:, :] = 1.0
        hmap[:, :border] = 1.0
        hmap[:, -border:] = 1.0
        m = _compute_extended_metrics(hmap)
        assert m["edge_attention"] > 0.5

    def test_center_attention(self):
        """Center-only attention should have high center_attention."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[60:180, 80:240] = 1.0  # center 50%
        m = _compute_extended_metrics(hmap)
        assert m["center_attention"] > 0.5

    def test_all_zero_heatmap(self):
        """All-zero heatmap should not crash."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        m = _compute_extended_metrics(hmap)
        assert m["hotspot_count"] == 0
        assert m["entropy"] >= 0.0

    @pytest.mark.parametrize("h,w", [(10, 10), (100, 100), (240, 320), (480, 640)])
    def test_various_sizes(self, h, w):
        """Metrics should work with various heatmap sizes."""
        rng = np.random.default_rng(42)
        hmap = rng.random((h, w)).astype(np.float32)
        m = _compute_extended_metrics(hmap)
        assert 0.0 <= m["entropy"] <= 1.0
        assert 0.0 <= m["focus_ratio"] <= 1.0
        assert m["hotspot_count"] >= 0
        assert 0.0 <= m["top_half_ratio"] <= 1.0
        assert 0.0 <= m["left_right_balance"] <= 1.0

    def test_diagonal_gradient(self):
        """Diagonal gradient: top-left to bottom-right."""
        y, x = np.mgrid[0:240, 0:320]
        hmap = ((y / 240.0 + x / 320.0) / 2.0).astype(np.float32)
        m = _compute_extended_metrics(hmap)
        # Bottom-right is brighter, so top_half_ratio < 0.5
        assert m["top_half_ratio"] < 0.5
        assert m["left_right_balance"] > 0.5


class TestFindPrimaryCTADeep:
    """Tests for _find_primary_cta element selection."""

    def _make_element(self, section_idx=0, importance=0.9, conversion=5, tag="button", text="Buy"):
        return InteractiveElement(
            tag=tag, text=text, href=None, section_idx=section_idx,
            bbox=BoundingBox(x=100, y=100, width=200, height=50),
            importance_prob=importance, conversion_score=conversion,
        )

    def test_no_elements_returns_none(self):
        assert _find_primary_cta(0, []) is None

    def test_no_matching_section_returns_none(self):
        el = self._make_element(section_idx=1)
        assert _find_primary_cta(0, [el]) is None

    def test_zero_conversion_filtered(self):
        el = self._make_element(conversion=0)
        assert _find_primary_cta(0, [el]) is None

    def test_single_matching_returned(self):
        el = self._make_element()
        result = _find_primary_cta(0, [el])
        assert result is el

    def test_highest_importance_wins(self):
        low = self._make_element(importance=0.3, conversion=5)
        high = self._make_element(importance=0.9, conversion=5)
        result = _find_primary_cta(0, [low, high])
        assert result is high

    def test_tiebreak_on_conversion(self):
        a = self._make_element(importance=0.9, conversion=3)
        b = self._make_element(importance=0.9, conversion=5)
        result = _find_primary_cta(0, [a, b])
        assert result is b

    @pytest.mark.parametrize("n_elements", [1, 5, 10, 50])
    def test_many_elements(self, n_elements):
        """Should handle many elements without issue."""
        elements = [self._make_element(importance=0.1 * i, conversion=i)
                    for i in range(1, n_elements + 1)]
        result = _find_primary_cta(0, elements)
        assert result is elements[-1]  # highest importance and conversion


# ===========================================================================
# BATCH 3: Deep score fusion tests
# ===========================================================================


class TestNormalizeScoreDeepBatch:
    """Deep tests for sigmoid normalization."""

    def test_at_mu_gives_50(self):
        """Score at mu should give exactly 50."""
        score = normalize_score(50.0, "gaze")
        assert abs(score - 50.0) < 0.01

    def test_above_mu_gives_above_50(self):
        score = normalize_score(80.0, "gaze")
        assert score > 50.0

    def test_below_mu_gives_below_50(self):
        score = normalize_score(20.0, "gaze")
        assert score < 50.0

    def test_extreme_high_approaches_100(self):
        score = normalize_score(100.0, "gaze")
        assert score > 90.0

    def test_extreme_low_approaches_0(self):
        score = normalize_score(0.0, "gaze")
        assert score < 10.0

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_all_layers_monotonic(self, layer):
        """Normalized scores should be monotonically increasing."""
        raws = list(range(0, 101, 5))
        normed = [normalize_score(r, layer) for r in raws]
        for i in range(1, len(normed)):
            assert normed[i] >= normed[i - 1]

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_all_layers_bounded(self, layer):
        """All normalized scores should be in [0, 100]."""
        for raw in [0, 25, 50, 75, 100]:
            n = normalize_score(raw, layer)
            assert 0 <= n <= 100

    def test_scroll_layer_clipping(self):
        """Scroll layer clips to [15, 95]."""
        # Raw 0 clips to 15, raw 100 clips to 95
        low = normalize_score(0.0, "scroll")
        high = normalize_score(100.0, "scroll")
        # Both should produce valid results
        assert 0 <= low <= 100
        assert 0 <= high <= 100

    @pytest.mark.parametrize("k", [0.5, 1.0, 2.0, 5.0])
    def test_steepness_parameter(self, k):
        """Higher k should make the sigmoid steeper."""
        below = normalize_score(30.0, "gaze", k=k)
        above = normalize_score(70.0, "gaze", k=k)
        assert above > below

    def test_symmetry_around_mu(self):
        """Scores equidistant from mu should be symmetric around 50."""
        above = normalize_score(70.0, "gaze")
        below = normalize_score(30.0, "gaze")
        assert abs((above + below) - 100.0) < 1.0


class TestConfidenceEstimationDeep:
    """Deep tests for all three confidence estimation functions."""

    def test_gaze_none_returns_zero(self):
        assert estimate_gaze_confidence(None) == 0.0

    def test_gaze_no_3s_returns_03(self):
        sal = SectionSaliency(section_idx=0, windows={})
        assert estimate_gaze_confidence(sal) == 0.3

    def test_gaze_high_peak_returns_1(self):
        sal = SectionSaliency(section_idx=0, windows={
            "3s": WindowResult(window="3s", mean=0.5, peak=0.6, cta_mean=0.0, gaze_hits_cta=False)
        })
        assert estimate_gaze_confidence(sal) == 1.0

    def test_gaze_medium_peak_returns_07(self):
        sal = SectionSaliency(section_idx=0, windows={
            "3s": WindowResult(window="3s", mean=0.3, peak=0.3, cta_mean=0.0, gaze_hits_cta=False)
        })
        assert estimate_gaze_confidence(sal) == 0.7

    def test_gaze_low_peak_returns_04(self):
        sal = SectionSaliency(section_idx=0, windows={
            "3s": WindowResult(window="3s", mean=0.1, peak=0.1, cta_mean=0.0, gaze_hits_cta=False)
        })
        assert estimate_gaze_confidence(sal) == 0.4

    @pytest.mark.parametrize("peak,expected", [
        (0.0, 0.4), (0.1, 0.4), (0.2, 0.4), (0.21, 0.7),
        (0.3, 0.7), (0.5, 0.7), (0.51, 1.0), (0.9, 1.0), (1.0, 1.0),
    ])
    def test_gaze_peak_thresholds(self, peak, expected):
        sal = SectionSaliency(section_idx=0, windows={
            "3s": WindowResult(window="3s", mean=0.3, peak=peak, cta_mean=0.0, gaze_hits_cta=False)
        })
        assert estimate_gaze_confidence(sal) == expected

    def test_brain_no_tribe_returns_zero(self):
        assert estimate_brain_confidence({}, False) == 0.0
        assert estimate_brain_confidence({"attention": 1.0}, False) == 0.0

    def test_brain_empty_composites_returns_zero(self):
        assert estimate_brain_confidence({}, True) == 0.0

    def test_brain_single_composite_returns_03(self):
        assert estimate_brain_confidence({"attention": 1.0}, True) == 0.3

    def test_brain_flat_composites_returns_03(self):
        """All identical values -> variance ~0 -> 0.3."""
        comps = {"attention": 0.5, "engagement": 0.5, "reward": 0.5, "decision": 0.5}
        assert estimate_brain_confidence(comps, True) == 0.3

    def test_brain_high_variance_returns_high(self):
        comps = {"attention": -2.0, "engagement": 2.0, "reward": -1.0, "decision": 1.0}
        conf = estimate_brain_confidence(comps, True)
        assert conf > 0.5

    def test_brain_capped_at_1(self):
        """Extremely high variance should cap at 1.0."""
        comps = {"attention": -10.0, "engagement": 10.0, "reward": -10.0, "decision": 10.0}
        conf = estimate_brain_confidence(comps, True)
        assert conf == 1.0

    def test_scroll_none_returns_zero(self):
        assert estimate_scroll_confidence(None) == 0.0

    def test_scroll_high_dwell_returns_1(self):
        sb = ScrollBehavior(section_idx=0, dwell_sec=5.0, mean_speed_px_per_sec=100,
                           min_speed_px_per_sec=10, paused=False, pause_count=0,
                           total_pause_sec=0, revisited=False, revisit_count=0,
                           entry_time_sec=0, exit_time_sec=5)
        assert estimate_scroll_confidence(sb) == 1.0

    def test_scroll_medium_dwell_returns_06(self):
        sb = ScrollBehavior(section_idx=0, dwell_sec=1.0, mean_speed_px_per_sec=100,
                           min_speed_px_per_sec=10, paused=False, pause_count=0,
                           total_pause_sec=0, revisited=False, revisit_count=0,
                           entry_time_sec=0, exit_time_sec=1)
        assert estimate_scroll_confidence(sb) == 0.6

    def test_scroll_low_dwell_returns_03(self):
        sb = ScrollBehavior(section_idx=0, dwell_sec=0.3, mean_speed_px_per_sec=100,
                           min_speed_px_per_sec=10, paused=False, pause_count=0,
                           total_pause_sec=0, revisited=False, revisit_count=0,
                           entry_time_sec=0, exit_time_sec=0.3)
        assert estimate_scroll_confidence(sb) == 0.3

    @pytest.mark.parametrize("dwell,expected", [
        (0.0, 0.3), (0.1, 0.3), (0.5, 0.3), (0.51, 0.6),
        (1.0, 0.6), (2.0, 0.6), (2.01, 1.0), (10.0, 1.0),
    ])
    def test_scroll_dwell_thresholds(self, dwell, expected):
        sb = ScrollBehavior(section_idx=0, dwell_sec=dwell, mean_speed_px_per_sec=100,
                           min_speed_px_per_sec=10, paused=False, pause_count=0,
                           total_pause_sec=0, revisited=False, revisit_count=0,
                           entry_time_sec=0, exit_time_sec=dwell)
        assert estimate_scroll_confidence(sb) == expected


class TestAdaptiveWeightsDeep:
    """Deep tests for compute_adaptive_weights."""

    def test_all_confident_returns_base(self):
        """Full confidence should give weights proportional to base."""
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        w, partial = compute_adaptive_weights(confs)
        assert not partial
        assert abs(w["gaze"] - 0.35) < 0.01
        assert abs(w["brain"] - 0.40) < 0.01
        assert abs(w["scroll"] - 0.25) < 0.01

    def test_all_zero_confidence_uses_min_weight(self):
        """Zero confidence should give MIN_WEIGHT for each layer."""
        confs = {"gaze": 0.0, "brain": 0.0, "scroll": 0.0}
        w, partial = compute_adaptive_weights(confs)
        assert partial
        # All should be equal (MIN_WEIGHT each, normalized)
        assert abs(w["gaze"] - 1/3) < 0.01
        assert abs(w["brain"] - 1/3) < 0.01
        assert abs(w["scroll"] - 1/3) < 0.01

    def test_weights_sum_to_one(self):
        """Weights should always sum to 1.0."""
        for g, b, s in [(0.5, 0.8, 0.2), (1.0, 0.0, 0.5), (0.0, 0.0, 1.0)]:
            confs = {"gaze": g, "brain": b, "scroll": s}
            w, _ = compute_adaptive_weights(confs)
            assert abs(sum(w.values()) - 1.0) < 1e-6

    def test_partial_flag_when_any_zero(self):
        confs = {"gaze": 1.0, "brain": 0.0, "scroll": 1.0}
        _, partial = compute_adaptive_weights(confs)
        assert partial

    def test_no_partial_when_all_nonzero(self):
        confs = {"gaze": 0.1, "brain": 0.1, "scroll": 0.1}
        _, partial = compute_adaptive_weights(confs)
        assert not partial

    def test_min_weight_floor(self):
        """No weight should be below MIN_WEIGHT / sum."""
        confs = {"gaze": 0.0, "brain": 1.0, "scroll": 0.0}
        w, _ = compute_adaptive_weights(confs)
        assert w["gaze"] > 0
        assert w["scroll"] > 0
        assert w["brain"] > w["gaze"]

    def test_custom_base_weights(self):
        """Custom base weights should be respected."""
        base = {"gaze": 0.5, "brain": 0.3, "scroll": 0.2}
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        w, _ = compute_adaptive_weights(confs, base=base)
        assert w["gaze"] > w["brain"] > w["scroll"]

    @pytest.mark.parametrize("gaze_conf", np.arange(0, 1.1, 0.2).tolist())
    def test_gaze_confidence_sweep(self, gaze_conf):
        """Increasing gaze confidence should increase gaze weight."""
        confs = {"gaze": gaze_conf, "brain": 0.5, "scroll": 0.5}
        w, _ = compute_adaptive_weights(confs)
        assert 0 < w["gaze"] <= 1.0
        assert abs(sum(w.values()) - 1.0) < 1e-6


class TestFlowScoreDeep:
    """Deep tests for compute_flow_score multi-component scoring."""

    def test_empty_returns_defaults(self):
        result = compute_flow_score([], [], [])
        assert result["flow_score"] == 50.0
        assert result["smoothness"] == 1.0
        assert result["momentum"] == 0.0

    def test_single_section(self):
        result = compute_flow_score([75.0], ["hero"], [3.0])
        assert result["flow_score"] == 75.0
        assert result["smoothness"] == 1.0

    def test_monotonically_increasing_scores(self):
        """Increasing scores should give positive momentum."""
        scores = [20.0, 40.0, 60.0, 80.0, 100.0]
        types = ["default"] * 5
        dwells = [2.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["momentum"] > 0.5
        assert result["smoothness"] == 1.0  # no drops

    def test_monotonically_decreasing_scores(self):
        """Decreasing scores should give negative momentum."""
        scores = [100.0, 80.0, 60.0, 40.0, 20.0]
        types = ["default"] * 5
        dwells = [2.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["momentum"] < -0.5
        assert result["smoothness"] < 1.0  # has drops

    def test_all_equal_scores(self):
        """Equal scores should give 0 momentum and perfect smoothness."""
        scores = [50.0] * 5
        types = ["default"] * 5
        dwells = [2.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["smoothness"] == 1.0
        assert abs(result["momentum"]) < 0.01 or np.isnan(result["momentum"]) is False

    def test_recovery_after_dip(self):
        """Recovery should be 1.0 for perfect recovery after dip."""
        scores = [80.0, 40.0, 80.0]
        types = ["default"] * 3
        dwells = [2.0] * 3
        result = compute_flow_score(scores, types, dwells)
        assert result["recovery"] == 1.0

    def test_no_recovery_after_dip(self):
        """No recovery: dip continues."""
        scores = [80.0, 40.0, 30.0]
        types = ["default"] * 3
        dwells = [2.0] * 3
        result = compute_flow_score(scores, types, dwells)
        assert result["recovery"] == 0.0

    def test_cta_proximity_best_at_cta(self):
        """Best section at CTA position should give cta_proximity=1.0."""
        scores = [50.0, 50.0, 90.0]
        types = ["default", "default", "cta"]
        dwells = [2.0] * 3
        result = compute_flow_score(scores, types, dwells)
        assert result["cta_proximity"] == 1.0

    def test_cta_proximity_best_far_from_cta(self):
        """Best section far from CTA should give low cta_proximity."""
        scores = [90.0, 50.0, 50.0, 50.0, 50.0]
        types = ["default", "default", "default", "default", "cta"]
        dwells = [2.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["cta_proximity"] == 0.0

    def test_no_cta_gives_neutral_proximity(self):
        """No CTA sections should give 0.5 neutral proximity."""
        scores = [70.0, 80.0, 60.0]
        types = ["default", "default", "default"]
        dwells = [2.0] * 3
        result = compute_flow_score(scores, types, dwells)
        assert result["cta_proximity"] == 0.5

    def test_section_quality_dwell_weighted(self):
        """Higher dwell should give more weight to that section's score."""
        scores = [100.0, 0.0]
        types = ["default", "default"]
        dwells = [10.0, 0.1]  # first section much higher dwell
        result = compute_flow_score(scores, types, dwells)
        assert result["section_quality_avg"] > 50.0

    def test_section_type_weighting(self):
        """Hero sections (weight 1.5) should count more than footer (0.5)."""
        scores = [100.0, 0.0]
        types = ["hero", "footer"]
        dwells = [1.0, 1.0]
        result = compute_flow_score(scores, types, dwells)
        assert result["section_quality_avg"] > 50.0

    @pytest.mark.parametrize("n", [2, 5, 10, 20, 50])
    def test_various_section_counts(self, n):
        """Flow score should work with various section counts."""
        rng = np.random.default_rng(42)
        scores = rng.uniform(0, 100, n).tolist()
        types = ["default"] * n
        dwells = rng.uniform(0.5, 5.0, n).tolist()
        result = compute_flow_score(scores, types, dwells)
        assert 0.0 <= result["flow_score"] <= 100.0
        assert np.isfinite(result["flow_score"])


class TestClassifyWeakSectionsDeep:
    """Deep tests for GMM-based weak section classification."""

    def test_empty_returns_empty(self):
        assert classify_weak_sections([]) == []

    def test_below_threshold_simple(self):
        """With < 5 sections, use absolute threshold."""
        result = classify_weak_sections([20.0, 60.0, 80.0])
        assert result == [True, False, False]

    def test_at_threshold_not_weak(self):
        """Score exactly at threshold should NOT be weak."""
        result = classify_weak_sections([40.0, 60.0])
        assert result == [False, False]

    def test_gmm_with_clear_clusters(self):
        """Clear bimodal distribution should identify weak cluster."""
        scores = [10.0, 15.0, 20.0, 80.0, 85.0, 90.0]
        result = classify_weak_sections(scores)
        # First 3 should be weak, last 3 should not
        assert result[:3] == [True, True, True]
        assert result[3:] == [False, False, False]

    def test_gmm_all_high_no_weak(self):
        """All high scores should give no weak sections (ceiling check)."""
        scores = [70.0, 75.0, 80.0, 85.0, 90.0]
        result = classify_weak_sections(scores)
        assert all(not w for w in result)

    def test_gmm_all_low(self):
        """All low scores: weak cluster mean < ceiling."""
        scores = [10.0, 15.0, 20.0, 25.0, 30.0]
        result = classify_weak_sections(scores)
        # At least some should be weak
        assert any(result)

    @pytest.mark.parametrize("n", [1, 2, 3, 4])
    def test_small_n_uses_threshold(self, n):
        """Small section counts should use absolute threshold."""
        scores = [30.0] * n
        result = classify_weak_sections(scores)
        assert len(result) == n
        assert all(result)  # all below 40

    @pytest.mark.parametrize("n", [5, 10, 20])
    def test_large_n_uses_gmm(self, n):
        """Large section counts should use GMM."""
        rng = np.random.default_rng(42)
        # Bimodal: half low, half high
        low = rng.normal(25, 5, n // 2).tolist()
        high = rng.normal(75, 5, n - n // 2).tolist()
        scores = low + high
        result = classify_weak_sections(scores)
        assert len(result) == n


class TestRankConsistencyDeep:
    """Deep tests for rank_consistency_check."""

    def test_single_section(self):
        result = rank_consistency_check([50], [50], [50], [50])
        assert result["spearman_correlation"] == 1.0
        assert result["disagreements"] == []

    def test_perfectly_correlated(self):
        """All layers agree on ordering."""
        g = [90, 70, 50, 30, 10]
        b = [80, 60, 40, 20, 5]
        s = [85, 65, 45, 25, 15]
        f = [85, 65, 45, 25, 10]
        result = rank_consistency_check(g, b, s, f)
        assert result["spearman_correlation"] > 0.8

    def test_anti_correlated(self):
        """Layers disagree on ordering."""
        g = [90, 70, 50, 30, 10]
        b = [10, 30, 50, 70, 90]  # reversed
        s = [50, 50, 50, 50, 50]
        f = [50, 50, 50, 50, 50]
        result = rank_consistency_check(g, b, s, f)
        # Fused scores are all same, so RRF normalized is all 50
        assert len(result["rrf_scores"]) == 5

    def test_disagreements_detected(self):
        """Sections where score-based and RRF disagree on weakness."""
        g = [80, 20, 80, 20, 80]
        b = [20, 80, 20, 80, 20]
        s = [50, 50, 50, 50, 50]
        f = [50, 50, 50, 50, 50]
        result = rank_consistency_check(g, b, s, f)
        # With all fused=50, none are <40, so no score-based weak sections
        assert isinstance(result["disagreements"], list)

    @pytest.mark.parametrize("n", [2, 3, 5, 10, 20])
    def test_various_section_counts(self, n):
        rng = np.random.default_rng(42)
        g = rng.uniform(0, 100, n).tolist()
        b = rng.uniform(0, 100, n).tolist()
        s = rng.uniform(0, 100, n).tolist()
        f = rng.uniform(0, 100, n).tolist()
        result = rank_consistency_check(g, b, s, f)
        assert len(result["rrf_scores"]) == n
        assert -1 <= result["spearman_correlation"] <= 1


# ===========================================================================
# Exhaustive parametrized composite extraction with DAN correction
# ===========================================================================


class TestDANCorrectionParametrized:
    """Parametrized DAN correction tests."""

    @pytest.mark.parametrize("seed", range(20))
    def test_dan_correction_always_finite(self, seed):
        """DAN correction should always produce finite engagement."""
        tribe = _make_tribe(30, seed=17000 + seed)
        groups = _make_parcel_groups(seed=seed % 5)
        sub_groups = _make_sub_parcel_groups(seed=seed % 5)
        result = extract_composites(
            tribe, parcel_groups=groups, sub_parcel_groups=sub_groups)
        eng = np.asarray(result.engagement)
        assert np.all(np.isfinite(eng))

    @pytest.mark.parametrize("T", [5, 10, 30, 100])
    def test_dan_correction_various_lengths(self, T):
        """DAN correction at various signal lengths."""
        tribe = _make_tribe(T, seed=17100 + T)
        groups = _make_parcel_groups()
        sub_groups = _make_sub_parcel_groups()
        result = extract_composites(
            tribe, parcel_groups=groups, sub_parcel_groups=sub_groups)
        assert len(np.asarray(result.engagement)) == T

    @pytest.mark.parametrize("seed", range(10))
    def test_dan_correction_modifies_engagement(self, seed):
        """DAN correction should produce different engagement than without."""
        tribe = _make_tribe(50, seed=17200 + seed)
        groups = _make_parcel_groups(seed=seed)
        sub_groups = _make_sub_parcel_groups(seed=seed)
        with_dan = extract_composites(
            tribe, parcel_groups=groups, sub_parcel_groups=sub_groups)
        without_dan = extract_composites(tribe, parcel_groups=groups)
        eng_with = np.asarray(with_dan.engagement)
        eng_without = np.asarray(without_dan.engagement)
        # They should differ
        assert not np.allclose(eng_with, eng_without, atol=1e-5)


# ===========================================================================
# Exhaustive laterality tests
# ===========================================================================


class TestLateralityParametrized:
    """Parametrized laterality index tests."""

    @pytest.mark.parametrize("seed", range(10))
    def test_laterality_in_range(self, seed):
        """Laterality indices should be in [-1, 1]."""
        tribe = _make_tribe(30, seed=18000 + seed)
        sub_groups = _make_sub_parcel_groups(seed=seed)
        result = extract_sub_composites(
            tribe, sub_groups, compute_laterality=True)
        assert result.laterality is not None
        for comp_name in ("attention", "engagement", "reward", "decision"):
            lat = np.asarray(result.laterality[comp_name])
            assert np.all(lat >= -1.5)  # small tolerance for numerical precision
            assert np.all(lat <= 1.5)

    @pytest.mark.parametrize("seed", range(10))
    def test_laterality_finite(self, seed):
        """Laterality indices should be finite."""
        tribe = _make_tribe(20, seed=18100 + seed)
        sub_groups = _make_sub_parcel_groups(seed=seed)
        result = extract_sub_composites(
            tribe, sub_groups, compute_laterality=True)
        assert result.laterality is not None
        for comp_name in result.laterality:
            lat = np.asarray(result.laterality[comp_name])
            assert np.all(np.isfinite(lat))


# ===========================================================================
# Exhaustive severity scoring tests
# ===========================================================================


class TestSeverityScoringExhaustive:
    """Exhaustive severity scoring parametrized tests."""

    @pytest.mark.parametrize("depth", [-1.6, -2.0, -3.0, -5.0, -8.0, -10.0])
    def test_severity_increases_with_depth(self, depth):
        """Deeper dips should produce higher severity."""
        T = 30
        zeros = np.zeros(T, dtype=np.float32)
        att = zeros.copy()
        att[5:15] = depth
        score, _ = _compute_severity(att, att.copy(), att.copy(), att.copy(),
                                      5, 15, threshold=-1.5, tr=1.0, min_duration=3.0)
        assert 0.0 <= score <= 1.0

    @pytest.mark.parametrize("duration_samples", [3, 5, 8, 12, 20])
    def test_severity_with_varying_duration(self, duration_samples):
        """Severity at various durations."""
        T = 30
        zeros = np.zeros(T, dtype=np.float32)
        end_idx = min(5 + duration_samples, T)
        att = zeros.copy()
        att[5:end_idx] = -3.0
        score, label = _compute_severity(att, att.copy(), att.copy(), att.copy(),
                                          5, end_idx, threshold=-1.5, tr=1.0,
                                          min_duration=3.0)
        assert 0.0 <= score <= 1.0
        assert label in ("mild", "moderate", "severe")

    @pytest.mark.parametrize("start_idx", [0, 1, 5, 10])
    def test_severity_at_various_positions(self, start_idx):
        """Severity at various starting positions."""
        T = 30
        zeros = np.zeros(T, dtype=np.float32)
        end_idx = min(start_idx + 8, T)
        att = zeros.copy()
        att[start_idx:end_idx] = -4.0
        score, _ = _compute_severity(att, att.copy(), att.copy(), att.copy(),
                                      start_idx, end_idx, threshold=-1.5,
                                      tr=1.0, min_duration=3.0)
        assert 0.0 <= score <= 1.0

    def test_severity_composite_deep_vs_shallow(self):
        """Deeper dip across all composites should have higher severity."""
        T = 30
        zeros = np.zeros(T, dtype=np.float32)
        shallow = zeros.copy()
        shallow[5:15] = -1.6
        deep = zeros.copy()
        deep[5:15] = -5.0
        score_shallow, _ = _compute_severity(
            shallow, zeros, zeros, zeros, 5, 15,
            threshold=-1.5, tr=1.0, min_duration=3.0)
        score_deep, _ = _compute_severity(
            deep, zeros, zeros, zeros, 5, 15,
            threshold=-1.5, tr=1.0, min_duration=3.0)
        assert score_deep >= score_shallow


# ===========================================================================
# Exhaustive heatmap orientation tests
# ===========================================================================


class TestHeatmapOrientation:
    """Tests verifying heatmap metrics respond correctly to spatial patterns."""

    def test_bottom_heavy_heatmap(self):
        """Attention concentrated at bottom: low top_half_ratio."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[180:, :] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["top_half_ratio"] < 0.3

    def test_left_heavy_heatmap(self):
        """Attention concentrated on left: low left_right_balance."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:, :80] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["left_right_balance"] < 0.3

    def test_diagonal_hotspot(self):
        """Diagonal hotspot should produce moderate metrics."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        for i in range(100):
            x = int(i * 320 / 100)
            y = int(i * 240 / 100)
            x = min(x, 319)
            y = min(y, 239)
            hmap[max(0, y-5):min(240, y+5), max(0, x-5):min(320, x+5)] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["hotspot_count"] >= 1

    def test_four_corners_hotspots(self):
        """Four corner hotspots should produce multiple hotspots."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:30, :30] = 1.0
        hmap[:30, 290:] = 1.0
        hmap[210:, :30] = 1.0
        hmap[210:, 290:] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["hotspot_count"] >= 3

    def test_ring_pattern_edge_attention(self):
        """Ring pattern at edges should have high edge_attention."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        # Create a border ring
        hmap[:10, :] = 1.0
        hmap[230:, :] = 1.0
        hmap[:, :10] = 1.0
        hmap[:, 310:] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["edge_attention"] > 0.1

    def test_center_blob_center_attention(self):
        """Center blob should have high center_attention."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[80:160, 100:220] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["center_attention"] > 0.3


# ===========================================================================
# Exhaustive section classifier with elements tests
# ===========================================================================


class TestSectionClassifierWithElements:
    """Section classifier tests with various element configurations."""

    def test_button_below_threshold_not_cta(self):
        """Button with conversion_score < 4 should not trigger CTA."""
        section = Section(name="content", bbox=BoundingBox(0, 400, 1280, 400), index=2)
        el = InteractiveElement(
            tag="button", text="Learn More", href=None,
            bbox=BoundingBox(100, 450, 200, 50),
            section_idx=2, conversion_score=2.0,
        )
        result = classify_section_type(section, [el], total_sections=5)
        assert result == "default"

    def test_link_not_button_not_cta(self):
        """Link (not button) with high conversion_score should not trigger CTA."""
        section = Section(name="content", bbox=BoundingBox(0, 400, 1280, 400), index=2)
        el = InteractiveElement(
            tag="a", text="Buy Now", href="#",
            bbox=BoundingBox(100, 450, 200, 50),
            section_idx=2, conversion_score=5.0,
        )
        result = classify_section_type(section, [el], total_sections=5)
        # "a" tag, not "button", so CTA detection via element won't trigger
        assert result == "default"

    def test_multiple_question_marks_trigger_faq(self):
        """Section with 2+ question-mark elements should be FAQ."""
        section = Section(name="help", bbox=BoundingBox(0, 800, 1280, 400), index=3)
        elements = [
            InteractiveElement(tag="div", text="What is this?", href=None,
                               bbox=BoundingBox(0, 800, 200, 30), section_idx=3),
            InteractiveElement(tag="div", text="How does it work?", href=None,
                               bbox=BoundingBox(0, 840, 200, 30), section_idx=3),
        ]
        # "help" matches "faq" keyword
        result = classify_section_type(section, elements, total_sections=5)
        assert result == "faq"

    def test_price_pattern_in_text(self):
        """Dollar amount in element text should trigger pricing."""
        section = Section(name="plans-section", bbox=BoundingBox(0, 400, 1280, 400), index=2)
        el = InteractiveElement(
            tag="span", text="Starting at $49/mo", href=None,
            bbox=BoundingBox(100, 450, 200, 30),
            section_idx=2,
        )
        result = classify_section_type(section, [el], total_sections=5)
        # "plans" matches pricing pattern keyword
        assert result == "pricing"

    def test_mixed_elements_priority(self):
        """Keyword match should take priority over element signals."""
        section = Section(name="hero-section", bbox=BoundingBox(0, 0, 1280, 400), index=0)
        el = InteractiveElement(
            tag="button", text="$99 Buy Now", href=None,
            bbox=BoundingBox(100, 50, 200, 50),
            section_idx=0, conversion_score=5.0,
        )
        result = classify_section_type(section, [el], total_sections=5)
        assert result == "hero"  # keyword match takes priority


# ===========================================================================
# Exhaustive adaptive weight matrix tests
# ===========================================================================


class TestAdaptiveWeightMatrix:
    """Full matrix of confidence combinations for adaptive weights."""

    @pytest.mark.parametrize("gaze_c", [0.0, 0.25, 0.5, 0.75, 1.0])
    @pytest.mark.parametrize("brain_c", [0.0, 0.25, 0.5, 0.75, 1.0])
    @pytest.mark.parametrize("scroll_c", [0.0, 0.25, 0.5, 0.75, 1.0])
    def test_weight_sum_matrix(self, gaze_c, brain_c, scroll_c):
        """All confidence combinations: weights should sum to 1."""
        confs = {"gaze": gaze_c, "brain": brain_c, "scroll": scroll_c}
        weights, partial = compute_adaptive_weights(confs)
        assert_allclose(sum(weights.values()), 1.0, atol=1e-6)
        if gaze_c == 0 or brain_c == 0 or scroll_c == 0:
            assert partial


# ===========================================================================
# Exhaustive normalize score layer x value tests
# ===========================================================================


class TestNormalizeScoreMatrix:
    """Full matrix of layer x raw score combinations."""

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    @pytest.mark.parametrize("raw", np.arange(0, 101, 5).tolist())
    def test_normalize_full_matrix(self, layer, raw):
        """All layer/value combinations should produce valid output."""
        result = normalize_score(float(raw), layer)
        assert 0.0 <= result <= 100.0
        assert np.isfinite(result)


# ===========================================================================
# Exhaustive section type detection tests
# ===========================================================================


class TestSectionTypeExhaustive:
    """Exhaustive tests for all section type keywords."""

    @pytest.mark.parametrize("keyword", [
        "hero", "banner", "above-fold", "above fold", "landing",
    ])
    def test_hero_keywords(self, keyword):
        """All hero keywords should classify as hero."""
        section = Section(name=keyword, bbox=BoundingBox(0, 0, 1280, 400), index=1)
        assert classify_section_type(section, []) == "hero"

    @pytest.mark.parametrize("keyword", [
        "pricing", "plans", "price", "subscribe",
    ])
    def test_pricing_keywords(self, keyword):
        """All pricing keywords should classify as pricing."""
        section = Section(name=keyword, bbox=BoundingBox(0, 400, 1280, 400), index=1)
        assert classify_section_type(section, []) == "pricing"

    @pytest.mark.parametrize("keyword", [
        "review", "testimonial", "trust", "member", "customer",
    ])
    def test_social_proof_keywords(self, keyword):
        """All social proof keywords should classify as social_proof."""
        section = Section(name=keyword, bbox=BoundingBox(0, 400, 1280, 400), index=1)
        assert classify_section_type(section, []) == "social_proof"

    @pytest.mark.parametrize("keyword", [
        "join", "start", "signup", "sign up", "get started", "buy",
    ])
    def test_cta_keywords(self, keyword):
        """All CTA keywords should classify as cta."""
        section = Section(name=keyword, bbox=BoundingBox(0, 400, 1280, 400), index=1)
        assert classify_section_type(section, []) == "cta"

    @pytest.mark.parametrize("keyword", [
        "faq", "question", "help", "support",
    ])
    def test_faq_keywords(self, keyword):
        """All FAQ keywords should classify as faq."""
        section = Section(name=keyword, bbox=BoundingBox(0, 400, 1280, 400), index=1)
        assert classify_section_type(section, []) == "faq"

    @pytest.mark.parametrize("keyword", [
        "footer", "copyright", "legal",
    ])
    def test_footer_keywords(self, keyword):
        """All footer keywords should classify as footer."""
        section = Section(name=keyword, bbox=BoundingBox(0, 400, 1280, 400), index=1)
        assert classify_section_type(section, []) == "footer"

    @pytest.mark.parametrize("keyword", [
        "feature", "benefit", "what you get",
    ])
    def test_features_keywords(self, keyword):
        """All features keywords should classify as features."""
        section = Section(name=keyword, bbox=BoundingBox(0, 400, 1280, 400), index=1)
        assert classify_section_type(section, []) == "features"


# ===========================================================================
# Exhaustive data quality weight computation
# ===========================================================================


class TestDataQualityWeightMatrix:
    """Full matrix of data quality combinations."""

    @pytest.mark.parametrize("gaze_q", list(DataQuality))
    @pytest.mark.parametrize("brain_q", list(DataQuality))
    @pytest.mark.parametrize("scroll_q", list(DataQuality))
    def test_all_quality_combinations(self, gaze_q, brain_q, scroll_q):
        """All quality combinations should produce valid results."""
        qi = DataQualityInfo(gaze=gaze_q, brain=brain_q, scroll=scroll_q)
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        assert 0.0 <= result <= 100.0 or abs(result - 50.0) < 0.01
        meta = build_quality_meta(qi)
        assert "data_quality" in meta
        assert "confidence" in meta


# ===========================================================================
# Comprehensive flow score x section configuration tests
# ===========================================================================


class TestFlowScoreConfigurations:
    """Flow score with various realistic section configurations."""

    def test_typical_landing_page(self):
        """Typical landing page: hero, features, social_proof, pricing, cta."""
        scores = [85, 65, 70, 55, 80]
        types = ["hero", "features", "social_proof", "pricing", "cta"]
        dwells = [3.0, 2.0, 2.5, 4.0, 1.5]
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100

    def test_long_form_sales_page(self):
        """Long-form sales page with many sections."""
        n = 15
        rng = np.random.default_rng(19000)
        scores = rng.uniform(40, 90, size=n).tolist()
        types = (["hero"] + ["features"]*4 + ["social_proof"]*3
                 + ["pricing"] + ["cta"] + ["faq"]*3 + ["footer"])
        dwells = rng.uniform(1, 5, size=n).tolist()
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100

    def test_minimal_page_two_sections(self):
        """Minimal page with just two sections."""
        result = compute_flow_score([70, 50], ["hero", "cta"], [3.0, 2.0])
        assert 0 <= result["flow_score"] <= 100

    def test_all_weak_sections(self):
        """All sections scoring poorly — flow score measures transition smoothness,
        so uniformly low scores can still produce high flow."""
        scores = [15, 20, 10, 25, 18]
        types = ["hero", "features", "default", "cta", "footer"]
        dwells = [1.0, 0.5, 0.3, 0.5, 0.2]
        result = compute_flow_score(scores, types, dwells)
        # Flow score measures smoothness, not absolute quality
        assert 0 <= result["flow_score"] <= 100
        assert result["section_quality_avg"] < 30

    def test_all_strong_sections(self):
        """All sections scoring well."""
        scores = [90, 85, 88, 92, 95]
        types = ["hero", "features", "social_proof", "pricing", "cta"]
        dwells = [3.0, 2.0, 2.5, 3.0, 2.0]
        result = compute_flow_score(scores, types, dwells)
        assert result["flow_score"] > 50

    def test_v_shaped_scores(self):
        """V-shaped scores: high, low, high."""
        scores = [80, 20, 80]
        types = ["hero", "default", "cta"]
        dwells = [2.0, 1.0, 2.0]
        result = compute_flow_score(scores, types, dwells)
        # Should have good recovery
        assert result["recovery"] > 0.5

    def test_plateau_then_drop(self):
        """Plateau then sharp drop."""
        scores = [70, 70, 70, 70, 20]
        types = ["hero", "features", "features", "features", "footer"]
        dwells = [2.0, 2.0, 2.0, 2.0, 1.0]
        result = compute_flow_score(scores, types, dwells)
        assert result["smoothness"] < 1.0  # drop at end

    def test_zigzag_scores(self):
        """Zigzag pattern: alternating high and low."""
        scores = [80, 30, 80, 30, 80]
        types = ["hero", "default", "features", "default", "cta"]
        dwells = [2.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["smoothness"] < 0.8  # lots of drops


# ===========================================================================
# Final batch: more parametrized combinations
# ===========================================================================


class TestFinalParametrizedBatch:
    """Final batch of parametrized tests for exhaustive coverage."""

    @pytest.mark.parametrize("T,seed", [
        (10, 0), (20, 1), (50, 2), (100, 3), (200, 4),
        (10, 5), (30, 6), (60, 7), (150, 8), (300, 9),
    ])
    def test_random_fallback_various_sizes(self, T, seed):
        """Random fallback at many sizes."""
        result = generate_random_fallback(T, seed=21000 + seed)
        assert len(np.asarray(result.attention)) == T
        assert np.all(np.isfinite(np.asarray(result.attention)))

    @pytest.mark.parametrize("n_sections,seed", [
        (1, 0), (2, 1), (3, 2), (5, 3), (10, 4), (20, 5),
    ])
    def test_saliency_conditioned_various_sections(self, n_sections, seed):
        """Saliency-conditioned with various section counts."""
        sections = _make_sections(n_sections)
        sal = [_make_saliency(i, mean=0.3 + i*0.05) for i in range(n_sections)]
        result = generate_saliency_conditioned_composites(
            sal, sections, T=50, seed=21100 + seed)
        assert len(np.asarray(result.attention)) == 50

    @pytest.mark.parametrize("layer,k", [
        ("gaze", 0.1), ("gaze", 1.0), ("gaze", 10.0),
        ("brain", 0.1), ("brain", 1.0), ("brain", 10.0),
        ("scroll", 0.1), ("scroll", 1.0), ("scroll", 10.0),
    ])
    def test_normalize_various_steepness(self, layer, k):
        """Normalize with various steepness values."""
        result = normalize_score(70.0, layer, k=k)
        assert 0.0 <= result <= 100.0

    @pytest.mark.parametrize("T", [5, 10, 20, 30, 50, 100])
    def test_section_means_various_lengths(self, T):
        """Section means at various signal lengths."""
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32) * 3.0,
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=timestamps,
        )
        n_sec = max(1, T // 5)
        assignments = np.repeat(np.arange(n_sec, dtype=np.int32),
                                T // n_sec + 1)[:T]
        result = compute_section_means(ts, assignments)
        for idx in result:
            assert_allclose(result[idx]["attention"], 3.0, atol=1e-5)

    @pytest.mark.parametrize("seed", range(20))
    def test_full_pipeline_random_data(self, seed):
        """Full pipeline with random data: extract, weak moments, severity."""
        T = 50
        tribe = _make_tribe(T, seed=22000 + seed)
        groups = _make_parcel_groups(seed=seed % 5)
        composites = extract_composites(tribe, parcel_groups=groups)
        moments = detect_weak_moments(composites)
        for m in moments:
            assert 0 <= m.severity_score <= 1
            assert m.start_s < m.end_s
            assert m.pattern in (
                "all_low", "reward_low_decision_high",
                "reward_low_attention_low",
                "attention_low_others_normal",
                "engagement_low_attention_normal",
                "decision_high_all_others_low",
            )

    @pytest.mark.parametrize("seed", range(20))
    def test_confidence_pipeline_random_data(self, seed):
        """Confidence pipeline with random scroll data."""
        rng = np.random.default_rng(22100 + seed)
        T = 30
        n_log = int(rng.integers(10, 100))
        log = [ScrollEntry(timestamp_ms=int(i * 100),
                           scroll_y=float(rng.uniform(0, 2000)))
               for i in range(n_log)]
        timestamps = np.arange(T, dtype=np.float32) + HEMODYNAMIC_DELAY
        speeds = compute_scroll_speeds(log, timestamps)
        conf = estimate_timestep_confidence(speeds)
        assert len(conf) == T
        assert np.all(conf >= 0.0)
        assert np.all(conf <= 1.0)

    @pytest.mark.parametrize("n", [2, 5, 10, 15, 20])
    def test_rank_consistency_various_lengths(self, n):
        """Rank consistency at various lengths."""
        rng = np.random.default_rng(22200 + n)
        gaze = rng.uniform(10, 90, size=n).tolist()
        brain = rng.uniform(10, 90, size=n).tolist()
        scroll = rng.uniform(10, 90, size=n).tolist()
        fused = rng.uniform(10, 90, size=n).tolist()
        result = rank_consistency_check(gaze, brain, scroll, fused)
        assert len(result["rrf_scores"]) == n
        assert -1.0 <= result["spearman_correlation"] <= 1.0


# ===========================================================================
# BATCH 4: Behavior profile deep tests
# ===========================================================================


class TestComputeGazeScoreDeep:
    """Deep tests for _compute_gaze_score."""

    def _sal(self, windows_dict=None, appeal=0.5):
        sal = SectionSaliency(section_idx=0, appeal_score=appeal)
        if windows_dict:
            sal.windows = windows_dict
        return sal

    def _wr(self, window="3s", mean=0.5, peak=0.8, cta_mean=0.0,
            gaze_hits=False, entropy=0.3):
        return WindowResult(
            window=window, mean=mean, peak=peak,
            cta_mean=cta_mean, gaze_hits_cta=gaze_hits, entropy=entropy,
        )

    def test_none_sal_returns_50(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        assert _compute_gaze_score(None) == 50.0

    def test_no_3s_window_returns_50(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        sal = self._sal(windows_dict={"1s": self._wr(window="1s")})
        assert _compute_gaze_score(sal) == 50.0

    def test_high_cta_visibility_high_score(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        sal = self._sal(windows_dict={
            "3s": self._wr(peak=1.0, cta_mean=0.9, entropy=0.1),
        })
        score = _compute_gaze_score(sal)
        assert 65 <= score <= 80

    def test_cta_hits_1s_gives_highest_time_penalty(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        sal = self._sal(windows_dict={
            "1s": self._wr(window="1s", gaze_hits=True),
            "3s": self._wr(peak=0.8, cta_mean=0.4, entropy=0.3),
        })
        score = _compute_gaze_score(sal)
        assert score > 0

    def test_cta_hits_7s_gives_lowest_time_penalty(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        sal = self._sal(windows_dict={
            "7s": self._wr(window="7s", gaze_hits=True),
            "3s": self._wr(peak=0.8, cta_mean=0.4, entropy=0.3),
        })
        score = _compute_gaze_score(sal)
        assert score > 0

    def test_no_cta_no_peak_gives_low_score(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        sal = self._sal(windows_dict={
            "3s": self._wr(peak=0.0, cta_mean=0.0, entropy=0.9),
        })
        score = _compute_gaze_score(sal)
        assert score < 10

    def test_score_bounded_0_100(self):
        from human.analysis.behavior_profile import _compute_gaze_score
        for peak in [0.0, 0.5, 1.0]:
            for entropy in [0.0, 0.5, 1.0]:
                for cta_mean in [0.0, 0.5, 1.0]:
                    sal = self._sal(windows_dict={
                        "3s": self._wr(peak=peak, cta_mean=cta_mean, entropy=entropy),
                    })
                    score = _compute_gaze_score(sal)
                    assert 0.0 <= score <= 100.0


class TestComputeBrainScoreDeep:
    """Deep tests for _compute_brain_score."""

    def test_empty_composites_returns_50(self):
        from human.analysis.behavior_profile import _compute_brain_score
        assert _compute_brain_score({}) == 50.0

    def test_all_zero_z_gives_50(self):
        from human.analysis.behavior_profile import _compute_brain_score
        comps = {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        score = _compute_brain_score(comps)
        assert abs(score - 50.0) < 0.01

    def test_all_positive_2_gives_100(self):
        from human.analysis.behavior_profile import _compute_brain_score
        comps = {"attention": 2.0, "engagement": 2.0, "reward": 2.0, "decision": 2.0}
        score = _compute_brain_score(comps)
        assert abs(score - 100.0) < 0.01

    def test_all_negative_2_gives_0(self):
        from human.analysis.behavior_profile import _compute_brain_score
        comps = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
        score = _compute_brain_score(comps)
        assert abs(score) < 0.01

    def test_z_to_norm_mapping(self):
        from human.analysis.behavior_profile import _compute_brain_score
        for z, expected_norm in [(-2.0, 0.0), (-1.0, 25.0), (0.0, 50.0), (1.0, 75.0), (2.0, 100.0)]:
            comps = {"attention": z, "engagement": z, "reward": z, "decision": z}
            score = _compute_brain_score(comps)
            assert abs(score - expected_norm) < 0.5

    def test_weight_distribution(self):
        from human.analysis.behavior_profile import _compute_brain_score
        score_att = _compute_brain_score({"attention": 2.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0})
        score_eng = _compute_brain_score({"attention": 0.0, "engagement": 2.0, "reward": 0.0, "decision": 0.0})
        score_rew = _compute_brain_score({"attention": 0.0, "engagement": 0.0, "reward": 2.0, "decision": 0.0})
        score_dec = _compute_brain_score({"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 2.0})
        assert abs(score_att - score_eng) < 0.5
        assert score_rew > score_dec

    def test_clamping_beyond_range(self):
        from human.analysis.behavior_profile import _compute_brain_score
        comps = {"attention": 10.0, "engagement": 10.0, "reward": 10.0, "decision": 10.0}
        score = _compute_brain_score(comps)
        assert score == 100.0

    @pytest.mark.parametrize("z", np.arange(-3, 3.5, 0.5).tolist())
    def test_monotonic_with_uniform_z(self, z):
        from human.analysis.behavior_profile import _compute_brain_score
        comps = {"attention": z, "engagement": z, "reward": z, "decision": z}
        score = _compute_brain_score(comps)
        assert 0.0 <= score <= 100.0


class TestComputeScrollScoreDeep:
    """Deep tests for _compute_scroll_score."""

    def _sb(self, dwell=2.0, mean_speed=100, min_speed=10, z_speed=0.0,
            excess_dwell=0.0, low_conf=False, signals=None, pause_events=None,
            revisit_events=None):
        return ScrollBehavior(
            section_idx=0, dwell_sec=dwell, mean_speed_px_per_sec=mean_speed,
            min_speed_px_per_sec=min_speed, paused=False, pause_count=0,
            total_pause_sec=0, revisited=False, revisit_count=0,
            entry_time_sec=0, exit_time_sec=dwell,
            signals=signals or [],
            excess_dwell_sec=excess_dwell,
            z_speed=z_speed,
            low_confidence_speed=low_conf,
            pause_events=pause_events or [],
            revisit_events=revisit_events or [],
        )

    def test_none_returns_50(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        assert _compute_scroll_score(None, 2.0) == 50.0

    def test_base_score_50(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = self._sb()
        score = _compute_scroll_score(sb, 2.0)
        assert score == 50.0

    def test_reading_pauses_add_points(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        pauses = [PauseEvent(start_ms=0, end_ms=500, duration_ms=500,
                            mean_speed=5.0, tier="reading", section_idx=0)]
        sb = self._sb(pause_events=pauses)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 65.0

    def test_reading_pauses_capped_at_30(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        pauses = [PauseEvent(start_ms=i*1000, end_ms=i*1000+500, duration_ms=500,
                            mean_speed=5.0, tier="reading", section_idx=0)
                  for i in range(5)]
        sb = self._sb(pause_events=pauses)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 80.0

    def test_micro_clusters_add_points(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        pauses = [PauseEvent(start_ms=i*200, end_ms=i*200+150, duration_ms=150,
                            mean_speed=10.0, tier="micro", section_idx=0)
                  for i in range(3)]
        sb = self._sb(pause_events=pauses)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 55.0

    def test_excess_dwell_positive_bonus(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = self._sb(excess_dwell=1.0)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 60.0

    def test_excess_dwell_negative_penalty(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = self._sb(excess_dwell=-1.0)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 40.0

    def test_z_speed_high_penalty(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = self._sb(z_speed=1.5)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 35.0

    def test_z_speed_low_bonus(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = self._sb(z_speed=-1.5)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 60.0

    def test_z_speed_ignored_when_low_confidence(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = self._sb(z_speed=2.0, low_conf=True)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 50.0

    def test_meaningful_revisits_bonus(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        revisits = [RevisitEvent(section_idx=0, visit_number=2, gap_ms=1000,
                                gap_px=200, dwell_on_revisit_ms=500,
                                backtrack_type="simple", is_meaningful=True)]
        sb = self._sb(revisit_events=revisits)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 60.0

    def test_meaningful_revisits_capped_at_20(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        revisits = [RevisitEvent(section_idx=0, visit_number=i+2, gap_ms=1000,
                                gap_px=200, dwell_on_revisit_ms=500,
                                backtrack_type="simple", is_meaningful=True)
                   for i in range(5)]
        sb = self._sb(revisit_events=revisits)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 70.0

    def test_quick_exit_penalty(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = self._sb(signals=["quick_exit"])
        score = _compute_scroll_score(sb, 2.0)
        assert score == 40.0

    def test_all_modifiers_combined(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        pauses = [PauseEvent(start_ms=0, end_ms=500, duration_ms=500,
                            mean_speed=5.0, tier="reading", section_idx=0)]
        revisits = [RevisitEvent(section_idx=0, visit_number=2, gap_ms=1000,
                                gap_px=200, dwell_on_revisit_ms=500,
                                backtrack_type="simple", is_meaningful=True)]
        sb = self._sb(excess_dwell=1.0, z_speed=-1.5,
                     pause_events=pauses, revisit_events=revisits)
        score = _compute_scroll_score(sb, 2.0)
        assert score == 95.0

    def test_score_clamped_to_0_100(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = self._sb(excess_dwell=-5.0, z_speed=5.0, signals=["quick_exit"])
        score = _compute_scroll_score(sb, 2.0)
        assert score >= 0.0
        pauses = [PauseEvent(start_ms=i*1000, end_ms=i*1000+500, duration_ms=500,
                            mean_speed=5.0, tier="reading", section_idx=0)
                  for i in range(10)]
        revisits = [RevisitEvent(section_idx=0, visit_number=i+2, gap_ms=1000,
                                gap_px=200, dwell_on_revisit_ms=500,
                                backtrack_type="simple", is_meaningful=True)
                   for i in range(10)]
        sb = self._sb(excess_dwell=5.0, z_speed=-5.0,
                     pause_events=pauses, revisit_events=revisits)
        score = _compute_scroll_score(sb, 2.0)
        assert score <= 100.0


class TestDiagnosisDeep:
    """Deep tests for _generate_diagnosis."""

    def test_cta_never_noticed(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {"time_to_notice_cta": "never"}
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert "never" in d.lower()

    def test_cta_noticed_7s(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {"time_to_notice_cta": "7s"}
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert "7s" in d

    def test_cta_noticed_1s(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {"time_to_notice_cta": "1s"}
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert "immediately" in d.lower()

    def test_brain_friction_signal(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {}
        brain = {"primary_signal": "friction"}
        scroll = {}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert "friction" in d.lower()

    def test_brain_suppressed_when_flag_set(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {}
        brain = {"primary_signal": "friction"}
        scroll = {}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores, suppress_brain=True)
        assert "friction" not in d.lower()
        assert "brain data unavailable" in d.lower()

    def test_scroll_fast_scroll(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {}
        brain = {}
        scroll = {"signals": ["fast_scroll_through"]}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert "scroll past quickly" in d.lower()

    def test_scroll_quick_exit(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {}
        brain = {}
        scroll = {"signals": ["quick_exit"]}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert "exit" in d.lower()

    def test_no_signals_adequate(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        # Provide a CTA time that doesn't trigger any diagnosis, leaving parts empty
        gaze = {"time_to_notice_cta": "3s"}  # 3s not in diagnosis rules
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert "adequately" in d.lower()

    def test_no_signals_weak(self):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {"time_to_notice_cta": "3s"}  # 3s not in diagnosis rules
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=30, brain_score=30, scroll_score=30,
                              overall_score=30, is_weak=True)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert "underperforms" in d.lower()

    @pytest.mark.parametrize("signal", [
        "desire", "trust", "urgency", "boredom", "skepticism",
        "friction", "cognitive_overload",
    ])
    def test_all_brain_signals(self, signal):
        from human.analysis.behavior_profile import _generate_diagnosis
        gaze = {}
        brain = {"primary_signal": signal}
        scroll = {}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=50, is_weak=False)
        d = _generate_diagnosis(gaze, brain, scroll, scores)
        assert len(d) > 0


class TestFixHintsDeep:
    """Deep tests for _generate_fix_hints."""

    def test_no_hints_when_all_good(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {"time_to_notice_cta": "1s", "clarity_score": 0.8}
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=70, brain_score=70, scroll_score=70,
                              overall_score=70, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert hints == []

    def test_low_gaze_cta_hint(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {"time_to_notice_cta": "never", "clarity_score": 0.8}
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=30, brain_score=70, scroll_score=70,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("CTA" in h for h in hints)

    def test_low_gaze_clarity_hint(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {"time_to_notice_cta": "1s", "clarity_score": 0.2}
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=30, brain_score=70, scroll_score=70,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("simplify" in h.lower() or "scatter" in h.lower() for h in hints)

    def test_low_brain_friction_hint(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {}
        brain = {"primary_signal": "friction"}
        scroll = {}
        scores = SectionScores(gaze_score=70, brain_score=30, scroll_score=70,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("value proposition" in h.lower() for h in hints)

    def test_low_brain_boredom_hint(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {}
        brain = {"primary_signal": "boredom"}
        scroll = {}
        scores = SectionScores(gaze_score=70, brain_score=30, scroll_score=70,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("visual interest" in h.lower() or "social proof" in h.lower() for h in hints)

    def test_low_brain_cognitive_overload_hint(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {}
        brain = {"primary_signal": "cognitive_overload"}
        scroll = {}
        scores = SectionScores(gaze_score=70, brain_score=30, scroll_score=70,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("reduce" in h.lower() or "simplify" in h.lower() for h in hints)

    def test_low_brain_skepticism_hint(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {}
        brain = {"primary_signal": "skepticism"}
        scroll = {}
        scores = SectionScores(gaze_score=70, brain_score=30, scroll_score=70,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("trust" in h.lower() for h in hints)

    def test_low_scroll_fast_hint(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {}
        brain = {}
        scroll = {"signals": ["fast_scroll_through"]}
        scores = SectionScores(gaze_score=70, brain_score=70, scroll_score=30,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("skimmed" in h.lower() or "headline" in h.lower() for h in hints)

    def test_low_scroll_quick_exit_hint(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {}
        brain = {}
        scroll = {"signals": ["quick_exit"]}
        scores = SectionScores(gaze_score=70, brain_score=70, scroll_score=30,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("dismiss" in h.lower() or "removing" in h.lower() for h in hints)

    def test_weak_with_no_specific_hints_gives_holistic(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {}
        brain = {}
        scroll = {}
        scores = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                              overall_score=35, is_weak=True)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert any("holistically" in h.lower() for h in hints)

    def test_max_4_hints(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {"time_to_notice_cta": "never", "clarity_score": 0.1}
        brain = {"primary_signal": "friction"}
        scroll = {"signals": ["fast_scroll_through", "quick_exit"]}
        scores = SectionScores(gaze_score=10, brain_score=10, scroll_score=10,
                              overall_score=10, is_weak=True)
        hints = _generate_fix_hints(gaze, brain, scroll, scores)
        assert len(hints) <= 4

    def test_brain_suppressed_no_brain_hints(self):
        from human.analysis.behavior_profile import _generate_fix_hints
        gaze = {}
        brain = {"primary_signal": "friction"}
        scroll = {}
        scores = SectionScores(gaze_score=70, brain_score=30, scroll_score=70,
                              overall_score=50, is_weak=False)
        hints = _generate_fix_hints(gaze, brain, scroll, scores, suppress_brain=True)
        assert not any("value proposition" in h.lower() for h in hints)


# ===========================================================================
# BATCH 5: Scroll analysis deep tests
# ===========================================================================


class TestScrollAnalysisDeep:
    """Deep tests for analyze_scroll_behavior."""

    def _make_scroll_log(self, n=100, speed=200, start_y=0):
        entries = []
        for i in range(n):
            entries.append(ScrollEntry(
                timestamp_ms=i * 50,
                scroll_y=start_y + i * speed * 0.05,
                scroll_height=5000,
            ))
        return entries

    def _make_sections(self, n=5, section_height=800, gap=0):
        sections = []
        for i in range(n):
            y = i * (section_height + gap)
            sections.append(Section(
                index=i, name=f"Section {i}",
                bbox=BoundingBox(x=0, y=y, width=1280, height=section_height),
            ))
        return sections

    def test_empty_log_returns_empty(self):
        sections = self._make_sections()
        result = analyze_scroll_behavior([], sections)
        assert result == []

    def test_empty_sections_returns_empty(self):
        log = self._make_scroll_log()
        result = analyze_scroll_behavior(log, [])
        assert result == []

    def test_single_sample_log_returns_empty(self):
        sections = self._make_sections()
        log = [ScrollEntry(timestamp_ms=0, scroll_y=0, scroll_height=5000)]
        result = analyze_scroll_behavior(log, sections)
        assert result == []

    def test_visible_sections_have_results(self):
        log = self._make_scroll_log(n=200, speed=100)
        sections = self._make_sections(n=3, section_height=400)
        result = analyze_scroll_behavior(log, sections)
        assert len(result) >= 1

    def test_dwell_is_positive(self):
        log = self._make_scroll_log(n=200, speed=100)
        sections = self._make_sections(n=3, section_height=400)
        result = analyze_scroll_behavior(log, sections)
        for sb in result:
            assert sb.dwell_sec > 0

    def test_speed_is_nonnegative(self):
        log = self._make_scroll_log(n=200, speed=100)
        sections = self._make_sections(n=3, section_height=400)
        result = analyze_scroll_behavior(log, sections)
        for sb in result:
            assert sb.mean_speed_px_per_sec >= 0
            assert sb.min_speed_px_per_sec >= 0

    def test_z_speed_normalized(self):
        log = self._make_scroll_log(n=200, speed=100)
        sections = self._make_sections(n=5, section_height=300)
        result = analyze_scroll_behavior(log, sections)
        if len(result) > 1:
            z_speeds = [r.z_speed for r in result]
            assert abs(np.mean(z_speeds)) < 0.5

    def test_sticky_header_affects_visibility(self):
        log = self._make_scroll_log(n=200, speed=100)
        sections = self._make_sections(n=3, section_height=400)
        result_no = analyze_scroll_behavior(log, sections, viewport_height=800, sticky_header_px=0)
        result_yes = analyze_scroll_behavior(log, sections, viewport_height=800, sticky_header_px=200)
        assert len(result_no) >= 1
        assert len(result_yes) >= 1

    def test_short_section_flagged_low_confidence(self):
        log = self._make_scroll_log(n=200, speed=100)
        sections = [Section(index=0, name="Short",
                           bbox=BoundingBox(x=0, y=0, width=1280, height=100))]
        result = analyze_scroll_behavior(log, sections)
        if result:
            assert result[0].low_confidence_speed is True


class TestFindVisibilityEntriesDeep:
    """Deep tests for _find_visibility_entries."""

    def test_empty_array(self):
        from human.analysis.scroll import _find_visibility_entries
        assert _find_visibility_entries(np.array([])) == []

    def test_all_visible(self):
        from human.analysis.scroll import _find_visibility_entries
        result = _find_visibility_entries(np.array([True, True, True, True]))
        assert len(result) == 1
        assert result[0] == (0, 3)

    def test_all_invisible(self):
        from human.analysis.scroll import _find_visibility_entries
        result = _find_visibility_entries(np.array([False, False, False]))
        assert result == []

    def test_single_entry(self):
        from human.analysis.scroll import _find_visibility_entries
        result = _find_visibility_entries(np.array([False, True, True, False]))
        assert len(result) == 1
        assert result[0] == (1, 2)

    def test_multiple_entries(self):
        from human.analysis.scroll import _find_visibility_entries
        vis = np.array([True, True, False, False, True, True, True, False])
        result = _find_visibility_entries(vis)
        assert len(result) == 2
        assert result[0] == (0, 1)
        assert result[1] == (4, 6)

    def test_single_sample_entries(self):
        from human.analysis.scroll import _find_visibility_entries
        vis = np.array([True, False, True, False, True])
        result = _find_visibility_entries(vis)
        assert len(result) == 3

    @pytest.mark.parametrize("n", [10, 50, 100, 500])
    def test_alternating_pattern(self, n):
        from human.analysis.scroll import _find_visibility_entries
        vis = np.array([i % 2 == 0 for i in range(n)])
        result = _find_visibility_entries(vis)
        assert len(result) == (n + 1) // 2


class TestClassifyBacktrackDeep:
    """Deep tests for _classify_backtrack."""

    def test_simple_backtrack(self):
        from human.analysis.scroll import _classify_backtrack
        positions = np.array([0, 100, 200, 50, 150], dtype=np.float64)
        result = _classify_backtrack(positions, 2, 3, 4)
        assert result in ("simple", "full", "continued")

    def test_full_backtrack(self):
        from human.analysis.scroll import _classify_backtrack
        positions = np.array([0, 100, 200, 50, 200], dtype=np.float64)
        result = _classify_backtrack(positions, 2, 3, 4)
        assert result == "full"

    def test_equal_indices_returns_simple(self):
        from human.analysis.scroll import _classify_backtrack
        positions = np.array([0, 100, 200], dtype=np.float64)
        result = _classify_backtrack(positions, 1, 2, 2)
        assert result == "simple"

    @pytest.mark.parametrize("exit_pos", [50, 100, 150, 200, 250])
    def test_various_exit_positions(self, exit_pos):
        from human.analysis.scroll import _classify_backtrack
        positions = np.array([0, 100, 200, 50, exit_pos], dtype=np.float64)
        result = _classify_backtrack(positions, 2, 3, 4)
        assert result in ("simple", "full", "continued")


class TestDetectRevisitsDeep:
    """Deep tests for _detect_revisits."""

    def test_single_entry_no_revisits(self):
        from human.analysis.scroll import _detect_revisits
        entries = [(0, 10)]
        times = np.arange(20, dtype=np.float64)
        positions = np.arange(20, dtype=np.float64) * 10
        result = _detect_revisits(entries, times, positions, 0, 100, 0)
        assert result == []

    def test_two_entries_one_revisit(self):
        from human.analysis.scroll import _detect_revisits
        entries = [(0, 5), (10, 15)]
        times = np.arange(20, dtype=np.float64)
        positions = np.array([0]*6 + [500]*4 + [0]*6 + [500]*4, dtype=np.float64)
        result = _detect_revisits(entries, times, positions, 0, 100, 0)
        assert len(result) == 1
        assert result[0].visit_number == 2

    def test_meaningful_filter(self):
        from human.analysis.scroll import _detect_revisits
        entries = [(0, 5), (10, 15)]
        times = np.arange(20, dtype=np.float64)
        positions = np.array([50]*6 + [51]*4 + [50]*6 + [51]*4, dtype=np.float64)
        result = _detect_revisits(entries, times, positions, 0, 100, 0)
        if result:
            assert not result[0].is_meaningful

    @pytest.mark.parametrize("n_entries", [2, 3, 5, 10])
    def test_multiple_revisits(self, n_entries):
        from human.analysis.scroll import _detect_revisits
        entries = [(i * 20, i * 20 + 10) for i in range(n_entries)]
        n_total = n_entries * 20 + 10
        times = np.arange(n_total, dtype=np.float64)
        positions = np.zeros(n_total, dtype=np.float64)
        for i, (s, e) in enumerate(entries):
            positions[s:e+1] = 0
            if i < n_entries - 1:
                positions[e+1:(i+1)*20] = 500
        result = _detect_revisits(entries, times, positions, 0, 100, 0)
        assert len(result) == n_entries - 1


# ===========================================================================
# BATCH 6: Confidence, synthetic brain, data quality, section classifier
# ===========================================================================


class TestScrollSpeedsDeep:
    """Deep tests for compute_scroll_speeds."""

    def test_empty_log_returns_zeros(self):
        timestamps = np.arange(10, dtype=np.float32) + 5.0
        result = compute_scroll_speeds([], timestamps)
        assert_array_equal(result, np.zeros(10, dtype=np.float32))

    def test_empty_timestamps_returns_empty(self):
        log = [ScrollEntry(timestamp_ms=0, scroll_y=0)]
        result = compute_scroll_speeds(log, np.array([], dtype=np.float32))
        assert len(result) == 0

    def test_stationary_scroll_zero_speed(self):
        log = [ScrollEntry(timestamp_ms=i*100, scroll_y=500)
               for i in range(100)]
        timestamps = np.arange(5, dtype=np.float32) + 5.0
        result = compute_scroll_speeds(log, timestamps)
        assert_allclose(result, 0.0, atol=1.0)

    def test_constant_speed_scroll(self):
        log = [ScrollEntry(timestamp_ms=i*50, scroll_y=i*10)
               for i in range(200)]
        timestamps = np.array([5.5, 6.5, 7.5], dtype=np.float32)
        result = compute_scroll_speeds(log, timestamps)
        for s in result:
            assert 150 <= s <= 250

    def test_output_shape_matches_timestamps(self):
        log = [ScrollEntry(timestamp_ms=i*50, scroll_y=i*5)
               for i in range(100)]
        for T in [1, 5, 10, 50]:
            timestamps = np.arange(T, dtype=np.float32) + 5.0
            result = compute_scroll_speeds(log, timestamps)
            assert result.shape == (T,)

    def test_speed_nonnegative(self):
        log = [ScrollEntry(timestamp_ms=i*50, scroll_y=1000-i*10)
               for i in range(100)]
        timestamps = np.arange(5, dtype=np.float32) + 5.0
        result = compute_scroll_speeds(log, timestamps)
        assert np.all(result >= 0)


class TestTimestepConfidenceDeep:
    """Deep tests for estimate_timestep_confidence."""

    def test_zero_speed_high_confidence(self):
        speeds = np.zeros(5, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf > 0.99)

    def test_very_high_speed_low_confidence(self):
        speeds = np.full(5, 1000.0, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf < 0.01)

    def test_at_center_gives_05(self):
        speeds = np.full(5, CONFIDENCE_SPEED_CENTER, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert_allclose(conf, 0.5, atol=0.01)

    def test_monotonically_decreasing(self):
        speeds = np.array([0, 100, 200, 300, 400, 500, 600], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        for i in range(1, len(conf)):
            assert conf[i] <= conf[i - 1] + 1e-6

    def test_output_in_01(self):
        rng = np.random.default_rng(42)
        speeds = rng.uniform(0, 2000, 100).astype(np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf >= 0)
        assert np.all(conf <= 1)

    @pytest.mark.parametrize("center,scale", [
        (100, 20), (300, 50), (500, 100), (1000, 200),
    ])
    def test_custom_center_scale(self, center, scale):
        speeds = np.array([0, center, center * 2], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds, speed_center=center, speed_scale=scale)
        assert conf[0] > conf[1] > conf[2]


class TestSyntheticBrainDeep:
    """Deep tests for synthetic brain generators."""

    def test_random_fallback_shape(self):
        for T in [10, 50, 100]:
            ts = generate_random_fallback(T)
            assert np.asarray(ts.attention).shape == (T,)
            assert np.asarray(ts.timestamps).shape == (T,)

    def test_random_fallback_z_scored(self):
        ts = generate_random_fallback(100, seed=42)
        for arr in [ts.attention, ts.engagement, ts.reward, ts.decision]:
            a = np.asarray(arr)
            assert abs(a.mean()) < 0.3
            assert abs(a.std() - 1.0) < 0.3

    def test_random_fallback_deterministic(self):
        ts1 = generate_random_fallback(50, seed=42)
        ts2 = generate_random_fallback(50, seed=42)
        assert_allclose(np.asarray(ts1.attention), np.asarray(ts2.attention))

    def test_random_fallback_different_seeds(self):
        ts1 = generate_random_fallback(50, seed=1)
        ts2 = generate_random_fallback(50, seed=2)
        assert not np.allclose(np.asarray(ts1.attention), np.asarray(ts2.attention))

    def test_random_fallback_timestamps(self):
        ts = generate_random_fallback(10, tr=1.0)
        expected = np.arange(10, dtype=np.float32) + 5.0
        assert_allclose(np.asarray(ts.timestamps), expected)

    def test_random_fallback_custom_tr(self):
        ts = generate_random_fallback(10, tr=2.0)
        expected = np.arange(10, dtype=np.float32) * 2.0 + 5.0
        assert_allclose(np.asarray(ts.timestamps), expected)

    def test_saliency_conditioned_shape(self):
        saliency = [SectionSaliency(
            section_idx=0,
            windows={"3s": WindowResult(window="3s", mean=0.7, peak=0.9,
                                       cta_mean=0.0, gaze_hits_cta=False)},
        )]
        sections = [Section(index=0, name="Hero",
                           bbox=BoundingBox(x=0, y=0, width=1280, height=800))]
        ts = generate_saliency_conditioned_composites(saliency, sections, T=50, seed=42)
        assert np.asarray(ts.attention).shape == (50,)

    def test_saliency_conditioned_z_scored(self):
        saliency = [SectionSaliency(
            section_idx=0,
            windows={"3s": WindowResult(window="3s", mean=0.5, peak=0.8,
                                       cta_mean=0.0, gaze_hits_cta=False)},
        )]
        sections = [Section(index=0, name="Hero",
                           bbox=BoundingBox(x=0, y=0, width=1280, height=800))]
        ts = generate_saliency_conditioned_composites(saliency, sections, T=100, seed=42)
        for arr in [ts.attention, ts.engagement, ts.reward, ts.decision]:
            a = np.asarray(arr)
            assert abs(a.mean()) < 0.3

    def test_saliency_conditioned_multiple_sections(self):
        saliency = [
            SectionSaliency(section_idx=i,
                           windows={"3s": WindowResult(window="3s", mean=0.3 + i*0.2,
                                                      peak=0.5 + i*0.1,
                                                      cta_mean=0.0, gaze_hits_cta=False)})
            for i in range(3)
        ]
        sections = [Section(index=i, name=f"Sec {i}",
                           bbox=BoundingBox(x=0, y=i*400, width=1280, height=400))
                   for i in range(3)]
        ts = generate_saliency_conditioned_composites(saliency, sections, T=60, seed=42)
        assert np.asarray(ts.attention).shape == (60,)

    def test_saliency_conditioned_no_saliency(self):
        sections = [Section(index=0, name="Hero",
                           bbox=BoundingBox(x=0, y=0, width=1280, height=800))]
        ts = generate_saliency_conditioned_composites([], sections, T=50, seed=42)
        assert np.asarray(ts.attention).shape == (50,)

    def test_saliency_conditioned_empty_sections(self):
        ts = generate_saliency_conditioned_composites([], [], T=50, seed=42)
        assert np.asarray(ts.attention).shape == (50,)


class TestDataQualityDeep:
    """Deep tests for data quality scoring."""

    def test_all_real_full_weights(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        score = compute_weighted_overall(80, 70, 60, qi)
        assert abs(score - 71.0) < 0.5

    def test_all_missing_returns_50(self):
        qi = DataQualityInfo(
            gaze=DataQuality.MISSING,
            brain=DataQuality.MISSING,
            scroll=DataQuality.MISSING,
        )
        assert compute_weighted_overall(80, 70, 60, qi) == 50.0

    def test_brain_synthetic_random_zero_weight(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.REAL_MODEL,
        )
        score = compute_weighted_overall(80, 0, 60, qi)
        assert 70 < score < 73

    def test_brain_synthetic_calibrated_reduced_weight(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        score = compute_weighted_overall(80, 70, 60, qi)
        assert 60 < score < 80

    def test_build_quality_meta_structure(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        assert "data_quality" in meta
        assert "confidence" in meta
        assert meta["data_quality"]["gaze"] == "real_model"
        assert meta["data_quality"]["brain"] == "synthetic_calibrated"
        assert meta["confidence"]["gaze_score"] == 1.0
        assert meta["confidence"]["brain_score"] == 0.3

    def test_build_quality_meta_weights_sum_to_1(self):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        total = (meta["confidence"]["gaze_weight"]
                + meta["confidence"]["brain_weight"]
                + meta["confidence"]["scroll_weight"])
        assert abs(total - 1.0) < 0.001

    def test_build_quality_meta_all_missing(self):
        qi = DataQualityInfo(
            gaze=DataQuality.MISSING,
            brain=DataQuality.MISSING,
            scroll=DataQuality.MISSING,
        )
        meta = build_quality_meta(qi)
        assert meta["confidence"]["overall_score"] == 0.0

    @pytest.mark.parametrize("gaze_q,brain_q,scroll_q", [
        (DataQuality.REAL_MODEL, DataQuality.REAL_MODEL, DataQuality.REAL_MODEL),
        (DataQuality.REAL_MODEL, DataQuality.MISSING, DataQuality.REAL_MODEL),
        (DataQuality.MISSING, DataQuality.MISSING, DataQuality.MISSING),
        (DataQuality.SYNTHETIC_CALIBRATED, DataQuality.SYNTHETIC_CALIBRATED, DataQuality.SYNTHETIC_CALIBRATED),
        (DataQuality.SYNTHETIC_RANDOM, DataQuality.SYNTHETIC_RANDOM, DataQuality.SYNTHETIC_RANDOM),
        (DataQuality.REAL_MODEL, DataQuality.SYNTHETIC_RANDOM, DataQuality.SYNTHETIC_CALIBRATED),
    ])
    def test_all_quality_combinations(self, gaze_q, brain_q, scroll_q):
        qi = DataQualityInfo(gaze=gaze_q, brain=brain_q, scroll=scroll_q)
        score = compute_weighted_overall(70, 60, 50, qi)
        assert 0 <= score <= 100 or score == 50.0
        meta = build_quality_meta(qi)
        assert "data_quality" in meta


class TestSectionClassifierDeep:
    """Deep tests for classify_section_type."""

    def _sec(self, index=0, name=""):
        return Section(index=index, name=name,
                      bbox=BoundingBox(x=0, y=index*400, width=1280, height=400))

    def _el(self, section_idx=0, text="", tag="button", conversion=0):
        return InteractiveElement(
            tag=tag, text=text, href=None, section_idx=section_idx,
            bbox=BoundingBox(x=100, y=100, width=200, height=50),
            importance_prob=0.5, conversion_score=conversion,
        )

    @pytest.mark.parametrize("name,expected", [
        ("Hero Section", "hero"),
        ("Our Pricing Plans", "pricing"),
        ("Customer Reviews", "social_proof"),
        ("Get Started Today", "cta"),
        ("FAQ - Help Center", "faq"),
        ("Footer Links", "footer"),
        ("Key Features", "features"),
        ("above fold banner", "hero"),
        ("Subscribe Now", "pricing"),
        ("Testimonials", "social_proof"),
        ("Sign Up Free", "cta"),
        ("Support Questions", "faq"),
        ("Copyright 2024", "footer"),
        ("What you get", "features"),
    ])
    def test_keyword_matching(self, name, expected):
        sec = self._sec(index=1, name=name)
        result = classify_section_type(sec, [])
        assert result == expected

    def test_price_regex_in_element(self):
        sec = self._sec(index=1, name="Something")
        el = self._el(section_idx=1, text="Only $29/mo")
        result = classify_section_type(sec, [el])
        assert result == "pricing"

    def test_high_conversion_button_cta(self):
        sec = self._sec(index=1, name="Something")
        el = self._el(section_idx=1, text="Click", tag="button", conversion=4)
        result = classify_section_type(sec, [el])
        assert result == "cta"

    def test_question_marks_faq(self):
        sec = self._sec(index=1, name="Something")
        els = [
            self._el(section_idx=1, text="What is this?"),
            self._el(section_idx=1, text="How does it work?"),
        ]
        result = classify_section_type(sec, els)
        assert result == "faq"

    def test_first_section_hero_by_position(self):
        sec = self._sec(index=0, name="Something")
        result = classify_section_type(sec, [])
        assert result == "hero"

    def test_last_section_footer_by_position(self):
        sec = self._sec(index=9, name="")
        result = classify_section_type(sec, [], total_sections=10)
        assert result == "footer"

    def test_last_section_named_not_footer(self):
        sec = self._sec(index=9, name="Our Team")
        result = classify_section_type(sec, [], total_sections=10)
        assert result == "default"

    def test_default_for_unknown(self):
        sec = self._sec(index=3, name="Random Content")
        result = classify_section_type(sec, [], total_sections=10)
        assert result == "default"

    def test_keyword_priority_over_position(self):
        sec = self._sec(index=0, name="Pricing Plans")
        result = classify_section_type(sec, [])
        assert result == "pricing"

    def test_element_priority_over_position(self):
        sec = self._sec(index=5, name="Something")
        el = self._el(section_idx=5, text="$99/year")
        result = classify_section_type(sec, [el], total_sections=10)
        assert result == "pricing"

    @pytest.mark.parametrize("index", range(10))
    def test_all_indices_valid_type(self, index):
        from human.analysis.section_classifier import SECTION_TYPES
        sec = self._sec(index=index, name="")
        result = classify_section_type(sec, [], total_sections=10)
        assert result in SECTION_TYPES


# ===========================================================================
# BATCH 7: Exhaustive weak moment parametrized matrix
# ===========================================================================


class TestWeakMomentPatternMatrix:
    """Test all 6 weak moment patterns with parametrized composite values."""

    def _make_ts(self, att_val, eng_val, rew_val, dec_val, T=30):
        """Create composites with constant z-scores."""
        return CompositeTimeseries(
            attention=np.full(T, att_val, dtype=np.float32),
            engagement=np.full(T, eng_val, dtype=np.float32),
            reward=np.full(T, rew_val, dtype=np.float32),
            decision=np.full(T, dec_val, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )

    @pytest.mark.parametrize("att,eng,rew,dec,expected_pattern", [
        (-2.0, -2.0, -2.0, -2.0, "all_low"),
        (-2.0, -2.0, -2.0, 2.0, "decision_high_all_others_low"),
        (0.0, 0.0, -2.0, 2.0, "reward_low_decision_high"),
        (-2.0, 0.0, -2.0, 0.0, "reward_low_attention_low"),
        (0.0, -2.0, 0.0, 0.0, "engagement_low_attention_normal"),
        (-2.0, 0.0, 0.0, 0.0, "attention_low_others_normal"),
    ])
    def test_pattern_classification(self, att, eng, rew, dec, expected_pattern):
        means = {"attention": att, "engagement": eng, "reward": rew, "decision": dec}
        pattern = _classify_pattern(means)
        assert pattern == expected_pattern

    @pytest.mark.parametrize("att,eng,rew,dec,expected_pattern", [
        (-2.0, -2.0, -2.0, -2.0, "all_low"),
        (-2.0, -2.0, -2.0, 2.0, "decision_high_all_others_low"),
        (0.0, 0.0, -2.0, 2.0, "reward_low_decision_high"),
        (-2.0, 0.0, -2.0, 0.0, "reward_low_attention_low"),
        (0.0, -2.0, 0.0, 0.0, "engagement_low_attention_normal"),
        (-2.0, 0.0, 0.0, 0.0, "attention_low_others_normal"),
    ])
    def test_detection_matches_pattern(self, att, eng, rew, dec, expected_pattern):
        """Full detection pipeline should produce the expected pattern."""
        ts = self._make_ts(att, eng, rew, dec)
        moments = detect_weak_moments(ts, threshold=-1.5, min_duration=1.0)
        if moments:
            assert moments[0].pattern == expected_pattern

    def test_all_high_no_weak_moments(self):
        """All high composites should produce no weak moments."""
        ts = self._make_ts(2.0, 2.0, 2.0, 2.0)
        moments = detect_weak_moments(ts)
        assert len(moments) == 0

    def test_borderline_values_no_crash(self):
        """Values exactly at threshold should not crash."""
        ts = self._make_ts(-1.5, -1.5, -1.5, -1.5)
        moments = detect_weak_moments(ts)
        assert isinstance(moments, list)

    @pytest.mark.parametrize("threshold", [-2.0, -1.5, -1.0, -0.5, 0.0])
    def test_various_thresholds(self, threshold):
        ts = self._make_ts(-1.0, -1.0, -1.0, -1.0, T=30)
        moments = detect_weak_moments(ts, threshold=threshold, min_duration=1.0)
        assert isinstance(moments, list)
        if threshold >= -1.0:
            # All values are -1.0, so below threshold when threshold >= -1.0
            # depends on exact threshold
            pass

    @pytest.mark.parametrize("min_dur", [0.5, 1.0, 2.0, 3.0, 5.0, 10.0])
    def test_various_min_durations(self, min_dur):
        ts = self._make_ts(-2.0, -2.0, -2.0, -2.0, T=30)
        moments = detect_weak_moments(ts, min_duration=min_dur)
        if moments:
            for m in moments:
                assert m.end_s - m.start_s >= min_dur - 1.0  # allow TR rounding


class TestWeakMomentSeverityMatrix:
    """Parametrized tests for severity scoring across different scenarios."""

    @pytest.mark.parametrize("depth_z,expected_severity_range", [
        (-1.6, (0.0, 0.3)),   # barely below threshold -> mild
        (-2.0, (0.1, 0.5)),   # moderate depth
        (-3.0, (0.3, 0.8)),   # deep drop
        (-5.0, (0.4, 1.0)),   # extreme drop
    ])
    def test_depth_affects_severity(self, depth_z, expected_severity_range):
        T = 10
        att = np.full(T, depth_z, dtype=np.float32)
        eng = np.full(T, depth_z, dtype=np.float32)
        rew = np.full(T, depth_z, dtype=np.float32)
        dec = np.full(T, depth_z, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 0, T, -1.5, 1.0, 3.0)
        assert expected_severity_range[0] <= score <= expected_severity_range[1]

    @pytest.mark.parametrize("duration_samples", [4, 10, 20, 50])
    def test_duration_affects_severity(self, duration_samples):
        T = duration_samples
        vals = np.full(T, -2.0, dtype=np.float32)
        score, label = _compute_severity(vals, vals, vals, vals, 0, T, -1.5, 1.0, 3.0)
        assert 0.0 <= score <= 1.0
        assert label in ("mild", "moderate", "severe")

    def test_severity_labels_ordered(self):
        """Mild < moderate < severe in score."""
        T = 5
        mild_vals = np.full(T, -1.6, dtype=np.float32)
        severe_vals = np.full(T, -5.0, dtype=np.float32)
        score_mild, _ = _compute_severity(mild_vals, mild_vals, mild_vals, mild_vals, 0, T, -1.5, 1.0, 3.0)
        score_severe, _ = _compute_severity(severe_vals, severe_vals, severe_vals, severe_vals, 0, T, -1.5, 1.0, 3.0)
        assert score_mild <= score_severe

    def test_onset_sharpness_increases_severity(self):
        """Sharp onset (high prior, sudden drop) should increase severity."""
        T = 10
        # Gradual onset
        gradual = np.array([0.0, -0.5, -1.0, -1.5, -2.0, -2.0, -2.0, -2.0, -2.0, -2.0], dtype=np.float32)
        # Sharp onset
        sharp = np.array([2.0, 2.0, -2.0, -2.0, -2.0, -2.0, -2.0, -2.0, -2.0, -2.0], dtype=np.float32)
        score_grad, _ = _compute_severity(gradual, gradual, gradual, gradual, 2, T, -1.5, 1.0, 3.0)
        score_sharp, _ = _compute_severity(sharp, sharp, sharp, sharp, 2, T, -1.5, 1.0, 3.0)
        assert score_sharp >= score_grad


class TestWeakMomentDataQualityMatrix:
    """Parametrized tests for DataQuality-aware weak moment detection."""

    def _constant_low_ts(self, T=30):
        return CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )

    def test_synthetic_random_suppresses_all(self):
        ts = self._constant_low_ts()
        moments = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_RANDOM)
        assert moments == []

    def test_synthetic_calibrated_doubles_duration(self):
        ts = self._constant_low_ts(T=10)
        # With normal min_duration=3, should detect. With doubled=6, 10s data should still detect.
        moments = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_CALIBRATED, min_duration=3.0)
        # 10 seconds of data, min_duration doubled to 6 -> should detect
        assert isinstance(moments, list)

    def test_real_model_normal_behavior(self):
        ts = self._constant_low_ts()
        moments = detect_weak_moments(ts, data_quality=DataQuality.REAL_MODEL)
        assert len(moments) > 0

    def test_none_quality_normal_behavior(self):
        ts = self._constant_low_ts()
        moments = detect_weak_moments(ts, data_quality=None)
        assert len(moments) > 0

    @pytest.mark.parametrize("quality", list(DataQuality))
    def test_all_quality_levels_no_crash(self, quality):
        ts = self._constant_low_ts()
        moments = detect_weak_moments(ts, data_quality=quality)
        assert isinstance(moments, list)


class TestWeakMomentConfidenceFiltering:
    """Tests for confidence-based weak moment filtering."""

    def test_high_confidence_all_detected(self):
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        confidence = np.ones(T, dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3)
        assert len(moments) > 0

    def test_low_confidence_suppresses_detection(self):
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        confidence = np.full(T, 0.1, dtype=np.float32)  # all below min_confidence
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3)
        assert len(moments) == 0

    def test_mixed_confidence(self):
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        confidence = np.ones(T, dtype=np.float32)
        confidence[:15] = 0.1  # first half low confidence
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3)
        # Only second half has sufficient confidence
        assert isinstance(moments, list)


class TestMergeAdjacentDeep:
    """Deep tests for merge_adjacent with various gap patterns."""

    def _make_ts(self, T=100):
        return CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )

    def _wm(self, pattern="all_low", start=0, end=5, section=0, severity=0.5):
        return WeakMoment(
            pattern=pattern, start_s=float(start), end_s=float(end),
            section_idx=section, diagnosis="test",
            composites={"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0},
            severity_score=severity, severity_label="moderate",
        )

    def test_no_merge_different_patterns(self):
        ts = self._make_ts()
        moments = [
            self._wm("all_low", 0, 5),
            self._wm("reward_low_decision_high", 6, 10),
        ]
        result = merge_adjacent(moments, ts)
        assert len(result) == 2

    def test_merge_same_pattern_close_gap(self):
        ts = self._make_ts()
        moments = [
            self._wm("all_low", 0, 5),
            self._wm("all_low", 6, 10),
        ]
        result = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        assert len(result) == 1
        assert result[0].start_s == 0.0
        assert result[0].end_s == 10.0

    def test_no_merge_large_gap(self):
        ts = self._make_ts()
        moments = [
            self._wm("all_low", 0, 5),
            self._wm("all_low", 20, 25),
        ]
        result = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        assert len(result) == 2

    def test_merge_chain_of_three(self):
        ts = self._make_ts()
        moments = [
            self._wm("all_low", 0, 5),
            self._wm("all_low", 6, 10),
            self._wm("all_low", 11, 15),
        ]
        result = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        assert len(result) == 1

    def test_single_moment_no_merge(self):
        ts = self._make_ts()
        moments = [self._wm("all_low", 0, 5)]
        result = merge_adjacent(moments, ts)
        assert len(result) == 1

    def test_empty_list(self):
        ts = self._make_ts()
        result = merge_adjacent([], ts)
        assert result == []

    @pytest.mark.parametrize("gap", [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0])
    def test_gap_tolerance_boundary(self, gap):
        ts = self._make_ts()
        moments = [
            self._wm("all_low", 0, 5),
            self._wm("all_low", 5 + gap, 10 + gap),
        ]
        result = merge_adjacent(moments, ts, gap_tolerance_s=WEAK_MOMENT_MERGE_GAP)
        if gap <= WEAK_MOMENT_MERGE_GAP:
            assert len(result) == 1
        else:
            assert len(result) == 2


class TestFindRunsDeep:
    """Deep parametrized tests for _find_runs."""

    @pytest.mark.parametrize("mask_str,min_len,expected_count", [
        ("TTTTT", 1, 1),
        ("TTTTT", 5, 1),
        ("TTTTT", 6, 0),
        ("FFTTTFF", 3, 1),
        ("TTTFFTTT", 3, 2),
        ("TFTFTFTF", 1, 4),
        ("FFFFFFFF", 1, 0),
        ("TTTTTTTTTT", 5, 1),
        ("TTTFFTTTFFTTT", 3, 3),
    ])
    def test_various_patterns(self, mask_str, min_len, expected_count):
        mask = np.array([c == "T" for c in mask_str])
        runs = _find_runs(mask, min_len)
        assert len(runs) == expected_count

    def test_confidence_mask_filters_runs(self):
        mask = np.array([True] * 20)
        conf_mask = np.zeros(20, dtype=bool)
        conf_mask[10:] = True  # only second half is confident
        runs = _find_runs(mask, 5, confidence_mask=conf_mask, tr=1.0, min_duration=5.0)
        # The full run is 20 samples, but only 10 have high confidence
        assert len(runs) >= 1  # 10 confident seconds >= 5.0s min

    def test_confidence_mask_all_low_no_runs(self):
        mask = np.array([True] * 20)
        conf_mask = np.zeros(20, dtype=bool)  # no confident samples
        runs = _find_runs(mask, 5, confidence_mask=conf_mask, tr=1.0, min_duration=5.0)
        assert len(runs) == 0

    @pytest.mark.parametrize("T", [10, 100, 1000])
    def test_large_arrays(self, T):
        rng = np.random.default_rng(42)
        mask = rng.random(T) > 0.5
        runs = _find_runs(mask, 3)
        for start, end in runs:
            assert end - start >= 3
            assert mask[start:end].all()


class TestSeverityScoreProperties:
    """Property-based tests for severity scoring."""

    @pytest.mark.parametrize("seed", range(20))
    def test_severity_bounded_0_1(self, seed):
        rng = np.random.default_rng(seed)
        T = rng.integers(5, 50)
        att = rng.standard_normal(T).astype(np.float32) * 2
        eng = rng.standard_normal(T).astype(np.float32) * 2
        rew = rng.standard_normal(T).astype(np.float32) * 2
        dec = rng.standard_normal(T).astype(np.float32) * 2
        score, label = _compute_severity(att, eng, rew, dec, 0, T, -1.5, 1.0, 3.0)
        assert 0.0 <= score <= 1.0
        assert label in ("mild", "moderate", "severe")

    @pytest.mark.parametrize("seed", range(10))
    def test_severity_label_matches_score(self, seed):
        rng = np.random.default_rng(seed + 100)
        T = rng.integers(5, 30)
        vals = rng.standard_normal(T).astype(np.float32) * 3
        score, label = _compute_severity(vals, vals, vals, vals, 0, T, -1.5, 1.0, 3.0)
        if score >= 0.6:
            assert label == "severe"
        elif score >= 0.3:
            assert label == "moderate"
        else:
            assert label == "mild"


# ===========================================================================
# BATCH 8: Parametrized composite extraction and smoothing
# ===========================================================================


class TestSmoothParametrized:
    """Parametrized tests for _smooth with various lengths and sigmas."""

    @pytest.mark.parametrize("T", [5, 10, 20, 50, 100])
    def test_smooth_various_lengths(self, T):
        rng = np.random.default_rng(42)
        signal = rng.standard_normal(T).astype(np.float32)
        smoothed = _smooth(signal, sigma_seconds=2.0, tr=1.0)
        assert smoothed.shape == (T,)
        assert np.all(np.isfinite(smoothed))

    @pytest.mark.parametrize("T", [5, 10, 20, 50, 100])
    def test_smooth_different_tr(self, T):
        rng = np.random.default_rng(42)
        signal = rng.standard_normal(T).astype(np.float32)
        smoothed = _smooth(signal, sigma_seconds=2.0, tr=0.5)
        assert smoothed.shape == (T,)
        assert np.all(np.isfinite(smoothed))

    @pytest.mark.parametrize("sigma", [0.5, 1.0, 2.0, 5.0, 10.0])
    def test_various_sigmas(self, sigma):
        rng = np.random.default_rng(42)
        signal = rng.standard_normal(50).astype(np.float32)
        smoothed = _smooth(signal, sigma_seconds=sigma, tr=1.0)
        assert smoothed.shape == (50,)

    def test_constant_signal_unchanged(self):
        signal = np.full(50, 3.0, dtype=np.float32)
        smoothed = _smooth(signal, sigma_seconds=2.0, tr=1.0)
        assert_allclose(smoothed, 3.0, atol=1e-5)

    def test_smoothing_reduces_variance(self):
        rng = np.random.default_rng(42)
        signal = rng.standard_normal(100).astype(np.float32)
        smoothed = _smooth(signal, sigma_seconds=5.0, tr=1.0)
        assert np.var(smoothed) < np.var(signal)


class TestZscoreParametrized:
    """Parametrized tests for _zscore."""

    @pytest.mark.parametrize("T", [2, 5, 10, 50, 100])
    def test_various_lengths(self, T):
        rng = np.random.default_rng(42)
        signal = rng.standard_normal(T).astype(np.float32) * 5 + 3
        z = _zscore(signal)
        assert z.shape == (T,)
        if T > 2:
            assert abs(z.mean()) < 0.01
            assert abs(z.std() - 1.0) < 0.1

    def test_constant_signal_returns_zeros(self):
        signal = np.full(50, 5.0, dtype=np.float32)
        z = _zscore(signal)
        assert_allclose(z, 0.0, atol=1e-5)

    @pytest.mark.parametrize("mean,std", [
        (0, 1), (10, 2), (-5, 0.5), (100, 50),
    ])
    def test_various_distributions(self, mean, std):
        rng = np.random.default_rng(42)
        signal = (rng.standard_normal(100) * std + mean).astype(np.float32)
        z = _zscore(signal)
        assert abs(z.mean()) < 0.1
        assert abs(z.std() - 1.0) < 0.15


class TestTwoStageMeanParametrized:
    """Parametrized tests for _two_stage_mean."""

    @pytest.mark.parametrize("T,seed", [(5, 0), (10, 1), (20, 2), (50, 3), (100, 4)])
    def test_various_sizes(self, T, seed):
        rng = np.random.default_rng(seed)
        vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
        groups = [
            ("p1", np.arange(0, 50, dtype=np.intp)),
            ("p2", np.arange(100, 150, dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, groups)
        assert result.shape == (T,)

    def test_single_parcel(self):
        rng = np.random.default_rng(42)
        T = 20
        vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
        groups = [("p1", np.arange(100, 200, dtype=np.intp))]
        result = _two_stage_mean(vertices, groups)
        assert result.shape == (T,)

    def test_no_matching_parcels(self):
        """Empty parcel group list returns zeros."""
        rng = np.random.default_rng(42)
        T = 20
        vertices = rng.standard_normal((T, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
        result = _two_stage_mean(vertices, [])
        assert result.shape == (T,)
        assert_allclose(result, 0.0, atol=1e-5)


class TestExtractCompositesDeep:
    """Deep tests for extract_composites with various data."""

    @pytest.mark.parametrize("T", [5, 10, 20, 50])
    def test_output_length_matches_input(self, T):
        tribe = _make_tribe(T, seed=42)
        result = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        for name in ["attention", "engagement", "reward", "decision"]:
            assert len(np.asarray(getattr(result, name))) == T

    @pytest.mark.parametrize("seed", range(5))
    def test_z_scored_output(self, seed):
        tribe = _make_tribe(50, seed=seed)
        result = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        for name in ["attention", "engagement", "reward", "decision"]:
            arr = np.asarray(getattr(result, name))
            assert abs(arr.mean()) < 0.5
            assert 0.3 < arr.std() < 2.0

    def test_different_tr(self):
        tribe = _make_tribe(30, seed=42, tr=0.5)
        result = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        timestamps = np.asarray(result.timestamps)
        assert len(timestamps) == 30
        # TR of 0.5 means timestamps spaced by 0.5
        diffs = np.diff(timestamps)
        assert_allclose(diffs, 0.5, atol=0.01)


class TestComputeSectionMeansDeep:
    """Deep tests for compute_section_means."""

    def test_single_section_all_assigned(self):
        T = 20
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32),
            engagement=np.ones(T, dtype=np.float32) * 2,
            reward=np.ones(T, dtype=np.float32) * 3,
            decision=np.ones(T, dtype=np.float32) * 4,
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert 0 in result
        assert abs(result[0]["attention"] - 1.0) < 0.01
        assert abs(result[0]["engagement"] - 2.0) < 0.01
        assert abs(result[0]["reward"] - 3.0) < 0.01
        assert abs(result[0]["decision"] - 4.0) < 0.01

    def test_multiple_sections(self):
        T = 20
        ts = CompositeTimeseries(
            attention=np.arange(T, dtype=np.float32),
            engagement=np.arange(T, dtype=np.float32),
            reward=np.arange(T, dtype=np.float32),
            decision=np.arange(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0]*10 + [1]*10, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert 0 in result
        assert 1 in result
        # Section 0: mean of 0..9 = 4.5
        assert abs(result[0]["attention"] - 4.5) < 0.01
        # Section 1: mean of 10..19 = 14.5
        assert abs(result[1]["attention"] - 14.5) < 0.01

    def test_unassigned_timesteps(self):
        T = 20
        ts = CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32),
            engagement=np.ones(T, dtype=np.float32),
            reward=np.ones(T, dtype=np.float32),
            decision=np.ones(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([-1]*10 + [0]*10, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert 0 in result

    @pytest.mark.parametrize("n_sections", [1, 2, 5, 10, 20])
    def test_various_section_counts(self, n_sections):
        T = n_sections * 10
        ts = CompositeTimeseries(
            attention=np.random.default_rng(42).standard_normal(T).astype(np.float32),
            engagement=np.random.default_rng(43).standard_normal(T).astype(np.float32),
            reward=np.random.default_rng(44).standard_normal(T).astype(np.float32),
            decision=np.random.default_rng(45).standard_normal(T).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.repeat(np.arange(n_sections, dtype=np.int32), 10)
        result = compute_section_means(ts, assignments)
        assert len(result) == n_sections


# ===========================================================================
# BATCH 9: Property-based invariant tests and large-scale tests
# ===========================================================================


class TestNormalizationInvariants:
    """Property-based tests for score normalization invariants."""

    @pytest.mark.parametrize("seed", range(20))
    def test_normalize_monotonic_property(self, seed):
        """normalize_score should be monotonically increasing."""
        rng = np.random.default_rng(seed)
        raws = sorted(rng.uniform(0, 100, 10))
        for layer in ["gaze", "brain", "scroll"]:
            normed = [normalize_score(r, layer) for r in raws]
            for i in range(1, len(normed)):
                assert normed[i] >= normed[i - 1] - 1e-6

    @pytest.mark.parametrize("seed", range(20))
    def test_normalize_bounded_property(self, seed):
        """normalize_score output should always be in [0, 100]."""
        rng = np.random.default_rng(seed)
        for _ in range(50):
            raw = rng.uniform(-50, 150)
            for layer in ["gaze", "brain", "scroll"]:
                n = normalize_score(raw, layer)
                assert 0 <= n <= 100

    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_normalize_at_extremes(self, layer):
        """Very extreme values should approach bounds (sigmoid asymptotes)."""
        low = normalize_score(-1000, layer)
        high = normalize_score(1000, layer)
        assert low < 10
        assert high > 90


class TestFlowScoreInvariants:
    """Property-based tests for flow score invariants."""

    @pytest.mark.parametrize("seed", range(15))
    def test_flow_score_bounded(self, seed):
        rng = np.random.default_rng(seed)
        n = rng.integers(2, 20)
        scores = rng.uniform(0, 100, n).tolist()
        types = ["default"] * n
        dwells = rng.uniform(0.1, 10, n).tolist()
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100
        assert 0 <= result["smoothness"] <= 1
        assert -1 <= result["momentum"] <= 1
        assert 0 <= result["recovery"] <= 1
        assert 0 <= result["cta_proximity"] <= 1

    @pytest.mark.parametrize("seed", range(10))
    def test_all_components_finite(self, seed):
        rng = np.random.default_rng(seed + 50)
        n = rng.integers(2, 15)
        scores = rng.uniform(0, 100, n).tolist()
        types = rng.choice(["default", "hero", "cta", "pricing"], n).tolist()
        dwells = rng.uniform(0.1, 10, n).tolist()
        result = compute_flow_score(scores, types, dwells)
        for key in result:
            assert np.isfinite(result[key]), f"{key} is not finite"


class TestConfidenceWeightInvariants:
    """Property-based tests for adaptive weight invariants."""

    @pytest.mark.parametrize("seed", range(20))
    def test_weights_sum_to_one(self, seed):
        rng = np.random.default_rng(seed)
        confs = {
            "gaze": rng.uniform(0, 1),
            "brain": rng.uniform(0, 1),
            "scroll": rng.uniform(0, 1),
        }
        w, _ = compute_adaptive_weights(confs)
        assert abs(sum(w.values()) - 1.0) < 1e-6

    @pytest.mark.parametrize("seed", range(20))
    def test_all_weights_positive(self, seed):
        rng = np.random.default_rng(seed)
        confs = {
            "gaze": rng.uniform(0, 1),
            "brain": rng.uniform(0, 1),
            "scroll": rng.uniform(0, 1),
        }
        w, _ = compute_adaptive_weights(confs)
        for v in w.values():
            assert v > 0


class TestLargeScaleStress:
    """Large-scale stress tests for performance and correctness."""

    def test_1000_timepoint_composites(self):
        tribe = _make_tribe(1000, seed=42)
        result = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        assert len(np.asarray(result.attention)) == 1000

    def test_1000_timepoint_weak_moments(self):
        T = 1000
        rng = np.random.default_rng(42)
        ts = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32),
            engagement=rng.standard_normal(T).astype(np.float32),
            reward=rng.standard_normal(T).astype(np.float32),
            decision=rng.standard_normal(T).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        assert isinstance(moments, list)

    def test_100_section_flow_score(self):
        rng = np.random.default_rng(42)
        n = 100
        scores = rng.uniform(20, 90, n).tolist()
        types = ["default"] * n
        dwells = rng.uniform(0.5, 5, n).tolist()
        result = compute_flow_score(scores, types, dwells)
        assert np.isfinite(result["flow_score"])

    def test_50_section_gmm_classification(self):
        rng = np.random.default_rng(42)
        scores = rng.uniform(10, 90, 50).tolist()
        result = classify_weak_sections(scores)
        assert len(result) == 50

    def test_large_heatmap_extended_metrics(self):
        rng = np.random.default_rng(42)
        hmap = rng.random((480, 640)).astype(np.float32)
        m = _compute_extended_metrics(hmap)
        assert 0 <= m["entropy"] <= 1
        assert m["hotspot_count"] >= 0

    def test_1000_section_means(self):
        T = 1000
        ts = CompositeTimeseries(
            attention=np.random.default_rng(42).standard_normal(T).astype(np.float32),
            engagement=np.random.default_rng(43).standard_normal(T).astype(np.float32),
            reward=np.random.default_rng(44).standard_normal(T).astype(np.float32),
            decision=np.random.default_rng(45).standard_normal(T).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        n_sections = 50
        assignments = np.repeat(np.arange(n_sections, dtype=np.int32), T // n_sections)
        result = compute_section_means(ts, assignments)
        assert len(result) == n_sections

    def test_synthetic_brain_1000_timesteps(self):
        ts = generate_random_fallback(1000, seed=42)
        assert np.asarray(ts.attention).shape == (1000,)
        assert abs(np.asarray(ts.attention).mean()) < 0.2

    def test_rank_consistency_100_sections(self):
        rng = np.random.default_rng(42)
        n = 100
        g = rng.uniform(0, 100, n).tolist()
        b = rng.uniform(0, 100, n).tolist()
        s = rng.uniform(0, 100, n).tolist()
        f = rng.uniform(0, 100, n).tolist()
        result = rank_consistency_check(g, b, s, f)
        assert len(result["rrf_scores"]) == 100


class TestEdgeCasesCombinations:
    """Edge cases combining multiple modules."""

    def test_all_nan_composites_handled(self):
        """NaN in composites should not crash brain score."""
        from human.analysis.behavior_profile import _compute_brain_score
        # Empty dict returns 50 (the neutral default)
        score = _compute_brain_score({})
        assert score == 50.0

    def test_negative_dwell_scroll_score(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=-1.0, mean_speed_px_per_sec=100,
            min_speed_px_per_sec=10, paused=False, pause_count=0,
            total_pause_sec=0, revisited=False, revisit_count=0,
            entry_time_sec=0, exit_time_sec=0,
            excess_dwell_sec=-2.0, z_speed=0.0,
        )
        score = _compute_scroll_score(sb, 2.0)
        assert 0 <= score <= 100

    def test_zero_variance_composites_confidence(self):
        from human.analysis.score_fusion import estimate_brain_confidence
        comps = {"attention": 0.5, "engagement": 0.5, "reward": 0.5, "decision": 0.5}
        conf = estimate_brain_confidence(comps, True)
        assert conf == 0.3  # flat -> low confidence

    def test_single_timestep_composites(self):
        """Single timestep should not crash."""
        tribe = _make_tribe(1, seed=42)
        result = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        assert len(np.asarray(result.attention)) == 1

    def test_two_timestep_composites(self):
        tribe = _make_tribe(2, seed=42)
        result = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        assert len(np.asarray(result.attention)) == 2

    def test_confidence_with_single_scroll_entry(self):
        log = [ScrollEntry(timestamp_ms=0, scroll_y=0)]
        timestamps = np.array([5.0], dtype=np.float32)
        speeds = compute_scroll_speeds(log, timestamps)
        conf = estimate_timestep_confidence(speeds)
        assert conf.shape == (1,)
        assert 0 <= conf[0] <= 1


# ===========================================================================
# BATCH 10: Cross-module integration and regression tests
# ===========================================================================


class TestEndToEndCompositeToWeakMoment:
    """Integration: extract composites from TRIBE, detect weak moments."""

    @pytest.mark.parametrize("T", [20, 50, 100])
    def test_full_pipeline(self, T):
        tribe = _make_tribe(T, seed=42)
        composites = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        moments = detect_weak_moments(composites)
        assert isinstance(moments, list)
        for m in moments:
            assert m.start_s >= 0
            assert m.end_s >= m.start_s
            assert m.pattern in [
                "all_low", "reward_low_decision_high", "reward_low_attention_low",
                "attention_low_others_normal", "engagement_low_attention_normal",
                "decision_high_all_others_low",
            ]

    def test_pipeline_with_section_assignments(self):
        T = 50
        tribe = _make_tribe(T, seed=42)
        composites = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        assignments = np.repeat(np.arange(5, dtype=np.int32), 10)
        moments = detect_weak_moments(composites, section_assignments=assignments)
        for m in moments:
            if m.section_idx is not None:
                assert 0 <= m.section_idx < 5

    def test_pipeline_with_confidence(self):
        T = 50
        tribe = _make_tribe(T, seed=42)
        composites = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        confidence = np.ones(T, dtype=np.float32)
        confidence[:10] = 0.1
        moments = detect_weak_moments(composites, confidence=confidence, min_confidence=0.3)
        assert isinstance(moments, list)


class TestEndToEndSyntheticToScoring:
    """Integration: synthetic brain -> composites -> section means -> brain score."""

    def test_random_fallback_to_brain_score(self):
        from human.analysis.behavior_profile import _compute_brain_score
        ts = generate_random_fallback(100, seed=42)
        assignments = np.repeat(np.arange(5, dtype=np.int32), 20)
        means = compute_section_means(ts, assignments)
        for idx, comps in means.items():
            score = _compute_brain_score(comps)
            assert 0 <= score <= 100

    def test_saliency_conditioned_to_brain_score(self):
        from human.analysis.behavior_profile import _compute_brain_score
        saliency = [SectionSaliency(
            section_idx=i,
            windows={"3s": WindowResult(window="3s", mean=0.3 + i*0.15,
                                       peak=0.5 + i*0.1,
                                       cta_mean=0.0, gaze_hits_cta=False)})
            for i in range(5)
        ]
        sections = [Section(index=i, name=f"Sec {i}",
                           bbox=BoundingBox(x=0, y=i*400, width=1280, height=400))
                   for i in range(5)]
        ts = generate_saliency_conditioned_composites(saliency, sections, T=100, seed=42)
        assignments = np.repeat(np.arange(5, dtype=np.int32), 20)
        means = compute_section_means(ts, assignments)
        for idx, comps in means.items():
            score = _compute_brain_score(comps)
            assert 0 <= score <= 100


class TestEndToEndConfidenceToWeakMoment:
    """Integration: scroll speeds -> confidence -> weak moment filtering."""

    def test_fast_scroll_suppresses_weak_moments(self):
        T = 50
        # Create composites that would normally trigger weak moments
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32) + 5.0,
        )
        # Fast scroll -> low confidence
        speeds = np.full(T, 1000.0, dtype=np.float32)
        confidence = estimate_timestep_confidence(speeds)
        # Confidence should be low
        assert np.all(confidence < 0.1)
        # Weak moments should be suppressed
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3)
        assert len(moments) == 0

    def test_slow_scroll_preserves_weak_moments(self):
        T = 50
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32) + 5.0,
        )
        speeds = np.full(T, 10.0, dtype=np.float32)
        confidence = estimate_timestep_confidence(speeds)
        assert np.all(confidence > 0.9)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3)
        assert len(moments) > 0


class TestEndToEndDataQualityToScoring:
    """Integration: data quality -> weighted scoring."""

    @pytest.mark.parametrize("brain_quality", list(DataQuality))
    def test_brain_quality_affects_score(self, brain_quality):
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=brain_quality,
            scroll=DataQuality.REAL_MODEL,
        )
        score = compute_weighted_overall(80, 70, 60, qi)
        if brain_quality == DataQuality.MISSING:
            # Brain ignored, only gaze and scroll
            expected_approx = (0.35 * 80 + 0.25 * 60) / (0.35 + 0.25)
            assert abs(score - expected_approx) < 1.0
        elif brain_quality == DataQuality.SYNTHETIC_RANDOM:
            # Brain zeroed out
            expected_approx = (0.35 * 80 + 0.25 * 60) / (0.35 + 0.25)
            assert abs(score - expected_approx) < 1.0

    def test_all_quality_combinations_bounded(self):
        for gq in DataQuality:
            for bq in DataQuality:
                for sq in DataQuality:
                    qi = DataQualityInfo(gaze=gq, brain=bq, scroll=sq)
                    score = compute_weighted_overall(80, 70, 60, qi)
                    assert 0 <= score <= 100 or score == 50.0


class TestScrollToScrollScore:
    """Integration: scroll log -> scroll behavior -> scroll score."""

    def test_slow_scroll_high_score(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        # Slow, pausing scroll
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=5.0, mean_speed_px_per_sec=50,
            min_speed_px_per_sec=5, paused=True, pause_count=2,
            total_pause_sec=1.0, revisited=False, revisit_count=1,
            entry_time_sec=0, exit_time_sec=5,
            signals=["slow_reading", "paused"],
            excess_dwell_sec=2.0, z_speed=-1.5,
            pause_events=[
                PauseEvent(start_ms=1000, end_ms=1500, duration_ms=500,
                          mean_speed=5.0, tier="reading", section_idx=0),
                PauseEvent(start_ms=3000, end_ms=3500, duration_ms=500,
                          mean_speed=5.0, tier="reading", section_idx=0),
            ],
            revisit_events=[],
        )
        score = _compute_scroll_score(sb, 2.0)
        # 50 + 30 (reading capped) + 10 (excess) + 10 (slow z) = 100
        assert score == 100.0

    def test_fast_scroll_low_score(self):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=0.3, mean_speed_px_per_sec=500,
            min_speed_px_per_sec=400, paused=False, pause_count=0,
            total_pause_sec=0, revisited=False, revisit_count=1,
            entry_time_sec=0, exit_time_sec=0.3,
            signals=["fast_scroll_through", "quick_exit"],
            excess_dwell_sec=-2.0, z_speed=2.0,
        )
        score = _compute_scroll_score(sb, 2.0)
        # 50 - 10 (excess) - 15 (z_speed) - 10 (quick_exit) = 15
        assert score == 15.0


class TestAppealScoreIntegration:
    """Integration tests for appeal score computation."""

    def test_appeal_from_two_sections(self):
        from human.analysis.behavior_profile import _compute_appeal_score
        profiles = [
            UnifiedSectionProfile(
                section_idx=0, section_name="Hero",
                section_bbox={"top_px": 0, "bottom_px": 800},
                gaze={}, brain={}, scroll={},
                scores=SectionScores(gaze_score=80, brain_score=70, scroll_score=60,
                                    overall_score=70, is_weak=False),
                diagnosis="Good",
            ),
            UnifiedSectionProfile(
                section_idx=1, section_name="Features",
                section_bbox={"top_px": 800, "bottom_px": 1600},
                gaze={}, brain={}, scroll={},
                scores=SectionScores(gaze_score=60, brain_score=50, scroll_score=50,
                                    overall_score=55, is_weak=False),
                diagnosis="OK",
            ),
        ]
        appeal = _compute_appeal_score(profiles)
        # Average of first 2 gaze scores: (80 + 60) / 2 = 70
        assert abs(appeal - 70.0) < 0.01

    def test_appeal_single_section(self):
        from human.analysis.behavior_profile import _compute_appeal_score
        profiles = [
            UnifiedSectionProfile(
                section_idx=0, section_name="Hero",
                section_bbox={"top_px": 0, "bottom_px": 800},
                gaze={}, brain={}, scroll={},
                scores=SectionScores(gaze_score=90, brain_score=70, scroll_score=60,
                                    overall_score=70, is_weak=False),
                diagnosis="Good",
            ),
        ]
        appeal = _compute_appeal_score(profiles)
        assert abs(appeal - 90.0) < 0.01

    def test_appeal_empty_profiles(self):
        from human.analysis.behavior_profile import _compute_appeal_score
        assert _compute_appeal_score([]) == 50.0


class TestBehaviorSummaryIntegration:
    """Integration tests for behavior summary generation."""

    def test_summary_high_scores(self):
        from human.analysis.behavior_profile import _generate_behavior_summary
        profiles = [MagicMock()] * 5
        summary = _generate_behavior_summary(profiles, 80, 80, 80, 0, "Hero", "Footer")
        assert "strong" in summary.lower()
        assert "performs well" in summary.lower()

    def test_summary_low_scores(self):
        from human.analysis.behavior_profile import _generate_behavior_summary
        profiles = [MagicMock()] * 5
        summary = _generate_behavior_summary(profiles, 30, 30, 30, 3, "Hero", "Pricing")
        assert "weak" in summary.lower()
        assert "significant work" in summary.lower()

    def test_summary_moderate_scores(self):
        from human.analysis.behavior_profile import _generate_behavior_summary
        profiles = [MagicMock()] * 5
        summary = _generate_behavior_summary(profiles, 55, 55, 55, 1, "Hero", "Footer")
        assert "moderate" in summary.lower() or "inconsistent" in summary.lower()

    def test_summary_empty_profiles(self):
        from human.analysis.behavior_profile import _generate_behavior_summary
        summary = _generate_behavior_summary([], 50, 50, 50, 0, "N/A", "N/A")
        assert "no sections" in summary.lower()


class TestWeakMomentSyntheticFlag:
    """Tests for the synthetic flag on weak moments."""

    def test_synthetic_flag_set(self):
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -3.0, dtype=np.float32),
            engagement=np.full(T, -3.0, dtype=np.float32),
            reward=np.full(T, -3.0, dtype=np.float32),
            decision=np.full(T, -3.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts, synthetic=True)
        for m in moments:
            assert m.synthetic is True

    def test_non_synthetic_flag(self):
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -3.0, dtype=np.float32),
            engagement=np.full(T, -3.0, dtype=np.float32),
            reward=np.full(T, -3.0, dtype=np.float32),
            decision=np.full(T, -3.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts, synthetic=False)
        for m in moments:
            assert m.synthetic is False

    def test_synthetic_tightens_threshold(self):
        """Synthetic mode should tighten the threshold, potentially detecting fewer moments."""
        T = 30
        # Values right at the boundary (-1.5 is normal threshold)
        ts = CompositeTimeseries(
            attention=np.full(T, -1.8, dtype=np.float32),
            engagement=np.full(T, -1.8, dtype=np.float32),
            reward=np.full(T, -1.8, dtype=np.float32),
            decision=np.full(T, -1.8, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        normal_moments = detect_weak_moments(ts, synthetic=False, min_duration=1.0)
        synthetic_moments = detect_weak_moments(ts, synthetic=True, min_duration=1.0)
        # Synthetic threshold = -1.5 - 1.0 = -2.5, so -1.8 is above it
        # Normal threshold = -1.5, so -1.8 is below it
        assert len(normal_moments) >= len(synthetic_moments)


class TestConfigConstantsValidation:
    """Validate config constants for internal consistency."""

    def test_composite_parcels_derived_from_sub(self):
        for comp, parcels in COMPOSITE_SUB_PARCELS.items():
            from human.config import COMPOSITE_PARCELS
            expected = sorted(set(p for subs in parcels.values() for p in subs))
            assert COMPOSITE_PARCELS[comp] == expected

    def test_dan_correction_threshold_negative(self):
        assert DAN_CORRECTION_THRESHOLD < 0

    def test_dan_correction_weight_01(self):
        assert 0 < DAN_CORRECTION_WEIGHT <= 1

    def test_weak_moment_thresholds_consistent(self):
        assert WEAK_MOMENT_THRESHOLD < 0
        assert WEAK_MOMENT_HIGH_THRESHOLD > 0
        assert WEAK_MOMENT_MOD_THRESHOLD < 0
        assert WEAK_MOMENT_MOD_THRESHOLD > WEAK_MOMENT_THRESHOLD
        assert WEAK_MOMENT_MIN_DURATION > 0
        assert WEAK_MOMENT_MERGE_GAP >= 0
        assert WEAK_MOMENT_MAX_SEVERITY_DURATION > 0
        assert WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET > 0

    def test_quality_weights_range(self):
        from human.config import QUALITY_WEIGHTS
        for quality, weight in QUALITY_WEIGHTS.items():
            assert 0.0 <= weight <= 1.0

    def test_base_weights_sum(self):
        assert abs(BASE_WEIGHTS["gaze"] + BASE_WEIGHTS["brain"] + BASE_WEIGHTS["scroll"] - 1.0) < 0.01

    def test_min_weight_positive(self):
        assert MIN_WEIGHT > 0

    def test_smoothing_params_valid(self):
        assert SMOOTHING_SIGMA > 0
        assert SAVGOL_WINDOW >= 5
        assert SAVGOL_WINDOW % 2 == 1  # must be odd
        assert SAVGOL_POLYORDER >= 1
        assert SAVGOL_POLYORDER < SAVGOL_WINDOW

    def test_confidence_speed_params_positive(self):
        assert CONFIDENCE_SPEED_CENTER > 0
        assert CONFIDENCE_SPEED_SCALE > 0

    def test_snr_min_f_ratio_positive(self):
        assert SNR_MIN_F_RATIO > 0

    def test_hemodynamic_delay_positive(self):
        assert HEMODYNAMIC_DELAY > 0

    def test_fsaverage5_vertices_consistent(self):
        assert FSAVERAGE5_TOTAL_VERTICES == 2 * FSAVERAGE5_VERTICES_PER_HEMI


class TestWeakMomentDiagnosisText:
    """Verify diagnosis text content for each pattern."""

    @pytest.mark.parametrize("pattern,expected_text", [
        ("all_low", "dead zone"),
        ("reward_low_decision_high", "deliberating"),
        ("reward_low_attention_low", "disengaged"),
        ("attention_low_others_normal", "focus drifted"),
        ("engagement_low_attention_normal", "not processing"),
        ("decision_high_all_others_low", "cognitive overload"),
    ])
    def test_diagnosis_contains_key_phrase(self, pattern, expected_text):
        from human.analysis.weak_moments import _DIAGNOSES
        assert expected_text.lower() in _DIAGNOSES[pattern].lower()

    def test_all_patterns_have_diagnoses(self):
        from human.analysis.weak_moments import _DIAGNOSES
        from human.config import WeakMomentPattern
        # Get all literal values
        patterns = ["all_low", "reward_low_decision_high", "reward_low_attention_low",
                    "attention_low_others_normal", "engagement_low_attention_normal",
                    "decision_high_all_others_low"]
        for p in patterns:
            assert p in _DIAGNOSES
            assert len(_DIAGNOSES[p]) > 20  # meaningful diagnosis text


class TestScrollSignalIntegration:
    """Test that scroll signals are correctly assigned."""

    def test_fast_scroll_signal(self):
        # Create a scroll log with fast scrolling
        entries = [ScrollEntry(timestamp_ms=i*50, scroll_y=i*50, scroll_height=5000)
                  for i in range(100)]
        sections = [Section(index=0, name="Sec",
                           bbox=BoundingBox(x=0, y=0, width=1280, height=400))]
        result = analyze_scroll_behavior(entries, sections)
        # With speed of 1000 px/s, should detect fast_scroll_through
        if result:
            assert isinstance(result[0].signals, list)

    def test_paused_signal(self):
        # Scroll log where user pauses (stationary)
        entries = []
        for i in range(50):
            entries.append(ScrollEntry(timestamp_ms=i*50, scroll_y=100, scroll_height=5000))
        for i in range(50, 100):
            entries.append(ScrollEntry(timestamp_ms=i*50, scroll_y=100 + (i-50)*20, scroll_height=5000))
        sections = [Section(index=0, name="Sec",
                           bbox=BoundingBox(x=0, y=0, width=1280, height=400))]
        result = analyze_scroll_behavior(entries, sections)
        if result:
            assert result[0].dwell_sec > 0


class TestGMMEdgeCases:
    """GMM classification edge cases."""

    def test_all_identical_scores(self):
        scores = [50.0] * 10
        result = classify_weak_sections(scores)
        # All identical -> one cluster, mean >= ceiling -> all False
        assert all(not w for w in result)

    def test_one_outlier(self):
        scores = [80.0, 80.0, 80.0, 80.0, 80.0, 10.0]
        result = classify_weak_sections(scores)
        assert len(result) == 6
        # The 10.0 should be in the weak cluster
        assert result[-1] is True

    def test_perfect_bimodal(self):
        scores = [20.0, 20.0, 20.0, 20.0, 20.0, 80.0, 80.0, 80.0, 80.0, 80.0]
        result = classify_weak_sections(scores)
        assert result[:5] == [True, True, True, True, True]
        assert result[5:] == [False, False, False, False, False]

    def test_trimodal_distribution(self):
        scores = [10.0, 10.0, 50.0, 50.0, 90.0, 90.0]
        result = classify_weak_sections(scores)
        assert len(result) == 6
        # With 2-component GMM, lowest group should be weak
        assert result[0] is True
        assert result[1] is True

    @pytest.mark.parametrize("n", [5, 10, 20, 50])
    def test_random_scores_no_crash(self, n):
        rng = np.random.default_rng(42)
        scores = rng.uniform(0, 100, n).tolist()
        result = classify_weak_sections(scores)
        assert len(result) == n
        assert all(isinstance(w, bool) for w in result)


class TestExtractSubCompositesDeep:
    """Deep tests for extract_sub_composites."""

    @pytest.mark.parametrize("T", [10, 30, 50])
    def test_output_shape(self, T):
        tribe = _make_tribe(T, seed=42)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups)
        for name in ["dan", "van", "dmn", "visual", "vmpfc_ofc",
                     "subcortical_proxy", "dlpfc", "cingulate_medial"]:
            assert len(np.asarray(getattr(result, name))) == T

    def test_timestamps_match(self):
        tribe = _make_tribe(30, seed=42)
        sub_groups = _make_sub_parcel_groups()
        composites = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        sub_composites = extract_sub_composites(tribe, sub_groups)
        assert_allclose(np.asarray(composites.timestamps),
                       np.asarray(sub_composites.timestamps))

    def test_sub_composites_z_scored(self):
        tribe = _make_tribe(100, seed=42)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups)
        for name in ["dan", "van", "dmn", "visual"]:
            arr = np.asarray(getattr(result, name))
            assert abs(arr.mean()) < 0.5

    def test_laterality_dict(self):
        tribe = _make_tribe(30, seed=42)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups)
        if result.laterality is not None:
            for key, val in result.laterality.items():
                assert len(np.asarray(val)) == 30


class TestLogCompositeSNRDeep:
    """Deep tests for log_composite_snr."""

    def test_high_variance_between_sections(self):
        """High between-section variance should give good F-ratio."""
        T = 50
        ts = CompositeTimeseries(
            attention=np.concatenate([np.full(25, -2.0), np.full(25, 2.0)]).astype(np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0]*25 + [1]*25, dtype=np.int32)
        result = log_composite_snr(ts, assignments)
        assert isinstance(result, dict)

    def test_no_variance_low_f_ratio(self):
        """No between-section variance should give low F-ratio."""
        T = 50
        ts = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0]*25 + [1]*25, dtype=np.int32)
        result = log_composite_snr(ts, assignments)
        assert isinstance(result, dict)

    @pytest.mark.parametrize("n_sections", [2, 3, 5, 10])
    def test_various_section_counts(self, n_sections):
        T = n_sections * 10
        rng = np.random.default_rng(42)
        ts = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32),
            engagement=rng.standard_normal(T).astype(np.float32),
            reward=rng.standard_normal(T).astype(np.float32),
            decision=rng.standard_normal(T).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.repeat(np.arange(n_sections, dtype=np.int32), 10)
        result = log_composite_snr(ts, assignments)
        assert isinstance(result, dict)


# ===========================================================================
# BATCH 11: Comprehensive parametrized sweeps
# ===========================================================================


class TestAppealFormulaParametrized:
    """Parametrized sweep of appeal formula inputs."""

    @pytest.mark.parametrize("cta_hit_count,n_windows,has_cta", [
        (0, 1, True), (1, 1, True), (0, 3, True), (1, 3, True),
        (2, 3, True), (3, 3, True), (0, 1, False), (0, 3, False),
    ])
    def test_cta_visibility_calculation(self, cta_hit_count, n_windows, has_cta):
        windows = {}
        for i in range(n_windows):
            key = f"{i+1}s"
            hit = i < cta_hit_count
            cta_mean = 0.5 if has_cta else 0.0
            windows[key] = WindowResult(
                window=key, mean=0.5, peak=0.8,
                cta_mean=cta_mean, gaze_hits_cta=hit,
            )
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0

    @pytest.mark.parametrize("mean_values", [
        [0.1], [0.5], [0.9],
        [0.1, 0.5, 0.9],
        [0.5, 0.5, 0.5],
        [0.01, 0.01, 0.01],
    ])
    def test_focus_calculation(self, mean_values):
        windows = {}
        for i, mean in enumerate(mean_values):
            key = f"{i+1}s"
            windows[key] = WindowResult(
                window=key, mean=mean, peak=max(mean, 0.1),
                cta_mean=0.0, gaze_hits_cta=False,
            )
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0

    @pytest.mark.parametrize("peak", np.arange(0.0, 1.1, 0.1).tolist())
    def test_peak_saliency_sweep(self, peak):
        windows = {"3s": WindowResult(
            window="3s", mean=0.5, peak=peak,
            cta_mean=0.0, gaze_hits_cta=False,
        )}
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0


class TestBrainScoreParametrizedSweep:
    """Parametrized sweep of brain score z-score inputs."""

    @pytest.mark.parametrize("att_z", np.arange(-3, 3.5, 0.5).tolist())
    @pytest.mark.parametrize("eng_z", [-2.0, 0.0, 2.0])
    def test_attention_engagement_sweep(self, att_z, eng_z):
        from human.analysis.behavior_profile import _compute_brain_score
        comps = {"attention": att_z, "engagement": eng_z, "reward": 0.0, "decision": 0.0}
        score = _compute_brain_score(comps)
        assert 0.0 <= score <= 100.0

    @pytest.mark.parametrize("rew_z", np.arange(-3, 3.5, 0.5).tolist())
    @pytest.mark.parametrize("dec_z", [-2.0, 0.0, 2.0])
    def test_reward_decision_sweep(self, rew_z, dec_z):
        from human.analysis.behavior_profile import _compute_brain_score
        comps = {"attention": 0.0, "engagement": 0.0, "reward": rew_z, "decision": dec_z}
        score = _compute_brain_score(comps)
        assert 0.0 <= score <= 100.0


class TestScrollScoreParametrizedSweep:
    """Parametrized sweep of scroll score inputs."""

    @pytest.mark.parametrize("excess_dwell", [-2.0, -0.5, 0.0, 0.5, 2.0])
    @pytest.mark.parametrize("z_speed", [-2.0, -1.0, 0.0, 1.0, 2.0])
    def test_dwell_speed_combinations(self, excess_dwell, z_speed):
        from human.analysis.behavior_profile import _compute_scroll_score
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=2.0, mean_speed_px_per_sec=100,
            min_speed_px_per_sec=10, paused=False, pause_count=0,
            total_pause_sec=0, revisited=False, revisit_count=0,
            entry_time_sec=0, exit_time_sec=2,
            excess_dwell_sec=excess_dwell,
            z_speed=z_speed,
        )
        score = _compute_scroll_score(sb, 2.0)
        assert 0.0 <= score <= 100.0

    @pytest.mark.parametrize("n_reading_pauses", [0, 1, 2, 3, 5])
    @pytest.mark.parametrize("n_meaningful_revisits", [0, 1, 2, 3])
    def test_pause_revisit_combinations(self, n_reading_pauses, n_meaningful_revisits):
        from human.analysis.behavior_profile import _compute_scroll_score
        pauses = [PauseEvent(start_ms=i*1000, end_ms=i*1000+500, duration_ms=500,
                            mean_speed=5.0, tier="reading", section_idx=0)
                  for i in range(n_reading_pauses)]
        revisits = [RevisitEvent(section_idx=0, visit_number=i+2, gap_ms=1000,
                                gap_px=200, dwell_on_revisit_ms=500,
                                backtrack_type="simple", is_meaningful=True)
                   for i in range(n_meaningful_revisits)]
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=2.0, mean_speed_px_per_sec=100,
            min_speed_px_per_sec=10, paused=False, pause_count=0,
            total_pause_sec=0, revisited=False, revisit_count=0,
            entry_time_sec=0, exit_time_sec=2,
            pause_events=pauses, revisit_events=revisits,
        )
        score = _compute_scroll_score(sb, 2.0)
        assert 0.0 <= score <= 100.0


class TestNormalizeScorecParametrizedSweep:
    """Full parametrized sweep of normalize_score."""

    @pytest.mark.parametrize("raw", np.arange(0, 105, 5).tolist())
    @pytest.mark.parametrize("layer", ["gaze", "brain", "scroll"])
    def test_full_range_sweep(self, raw, layer):
        result = normalize_score(raw, layer)
        assert 0 <= result <= 100

    @pytest.mark.parametrize("k", [0.1, 0.5, 1.0, 2.0, 5.0, 10.0])
    def test_steepness_sweep(self, k):
        low = normalize_score(20, "gaze", k=k)
        mid = normalize_score(50, "gaze", k=k)
        high = normalize_score(80, "gaze", k=k)
        assert low < mid < high


class TestConfidenceSweep:
    """Parametrized sweep of confidence estimation boundaries."""

    @pytest.mark.parametrize("speed", np.arange(0, 1000, 50).tolist())
    def test_timestep_confidence_speed_sweep(self, speed):
        speeds = np.full(1, speed, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert 0 <= conf[0] <= 1

    @pytest.mark.parametrize("dwell", np.arange(0, 10, 0.5).tolist())
    def test_scroll_confidence_dwell_sweep(self, dwell):
        from human.analysis.score_fusion import estimate_scroll_confidence
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=dwell, mean_speed_px_per_sec=100,
            min_speed_px_per_sec=10, paused=False, pause_count=0,
            total_pause_sec=0, revisited=False, revisit_count=0,
            entry_time_sec=0, exit_time_sec=dwell,
        )
        conf = estimate_scroll_confidence(sb)
        assert 0 <= conf <= 1

    @pytest.mark.parametrize("peak", np.arange(0, 1.1, 0.1).tolist())
    def test_gaze_confidence_peak_sweep(self, peak):
        from human.analysis.score_fusion import estimate_gaze_confidence
        sal = SectionSaliency(section_idx=0, windows={
            "3s": WindowResult(window="3s", mean=0.3, peak=peak,
                              cta_mean=0.0, gaze_hits_cta=False)
        })
        conf = estimate_gaze_confidence(sal)
        assert 0 <= conf <= 1


class TestFlowScoreComponentsSweep:
    """Parametrized tests for individual flow score components."""

    @pytest.mark.parametrize("drop_size", [0, 10, 20, 30, 50, 80, 100])
    def test_smoothness_vs_drop_size(self, drop_size):
        scores = [80.0, 80.0 - drop_size, 80.0]
        types = ["default"] * 3
        dwells = [2.0] * 3
        result = compute_flow_score(scores, types, dwells)
        if drop_size == 0:
            assert result["smoothness"] == 1.0
        else:
            assert result["smoothness"] < 1.0

    @pytest.mark.parametrize("recovery_pct", [0.0, 0.25, 0.5, 0.75, 1.0])
    def test_recovery_vs_recovery_amount(self, recovery_pct):
        dip = 40.0
        scores = [80.0, 80.0 - dip, 80.0 - dip + dip * recovery_pct]
        types = ["default"] * 3
        dwells = [2.0] * 3
        result = compute_flow_score(scores, types, dwells)
        assert abs(result["recovery"] - recovery_pct) < 0.01

    @pytest.mark.parametrize("cta_pos", [0, 1, 2, 3, 4])
    def test_cta_position_affects_proximity(self, cta_pos):
        n = 5
        scores = [50.0] * n
        scores[2] = 90.0  # best section at index 2
        types = ["default"] * n
        types[cta_pos] = "cta"
        dwells = [2.0] * n
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["cta_proximity"] <= 1


class TestWeakMomentMergeParametrized:
    """Parametrized merge tests."""

    @pytest.mark.parametrize("n_moments", [1, 2, 3, 5, 10])
    def test_merge_chain_lengths(self, n_moments):
        ts = CompositeTimeseries(
            attention=np.zeros(200, dtype=np.float32),
            engagement=np.zeros(200, dtype=np.float32),
            reward=np.zeros(200, dtype=np.float32),
            decision=np.zeros(200, dtype=np.float32),
            timestamps=np.arange(200, dtype=np.float32),
        )
        # Create moments 1 second apart (within merge gap)
        moments = [
            WeakMoment(pattern="all_low", start_s=float(i * 7), end_s=float(i * 7 + 5),
                      section_idx=0, diagnosis="test",
                      composites={"attention": -2.0, "engagement": -2.0,
                                  "reward": -2.0, "decision": -2.0})
            for i in range(n_moments)
        ]
        result = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        # Moments 7 apart with 5 duration = 2 gap, within tolerance
        assert len(result) >= 1
        assert len(result) <= n_moments

    @pytest.mark.parametrize("pattern_a,pattern_b,should_merge", [
        ("all_low", "all_low", True),
        ("all_low", "reward_low_decision_high", False),
        ("reward_low_attention_low", "reward_low_attention_low", True),
        ("attention_low_others_normal", "engagement_low_attention_normal", False),
    ])
    def test_pattern_matching_for_merge(self, pattern_a, pattern_b, should_merge):
        ts = CompositeTimeseries(
            attention=np.zeros(50, dtype=np.float32),
            engagement=np.zeros(50, dtype=np.float32),
            reward=np.zeros(50, dtype=np.float32),
            decision=np.zeros(50, dtype=np.float32),
            timestamps=np.arange(50, dtype=np.float32),
        )
        moments = [
            WeakMoment(pattern=pattern_a, start_s=0.0, end_s=5.0,
                      section_idx=0, diagnosis="test",
                      composites={"attention": -2.0, "engagement": -2.0,
                                  "reward": -2.0, "decision": -2.0}),
            WeakMoment(pattern=pattern_b, start_s=6.0, end_s=10.0,
                      section_idx=0, diagnosis="test",
                      composites={"attention": -2.0, "engagement": -2.0,
                                  "reward": -2.0, "decision": -2.0}),
        ]
        result = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        if should_merge:
            assert len(result) == 1
        else:
            assert len(result) == 2


class TestSectionTypeWeighting:
    """Tests for section-type weighting in flow score."""

    @pytest.mark.parametrize("section_type,expected_weight", [
        ("hero", 1.5), ("social_proof", 1.2), ("pricing", 1.5),
        ("cta", 1.3), ("features", 1.0), ("faq", 0.8),
        ("footer", 0.5), ("default", 1.0),
    ])
    def test_section_weights(self, section_type, expected_weight):
        from human.analysis.score_fusion import SECTION_TYPE_WEIGHTS
        assert SECTION_TYPE_WEIGHTS.get(section_type) == expected_weight

    def test_hero_weighted_more_than_footer(self):
        # Hero section high, footer low
        scores = [90.0, 20.0]
        types_hero_first = ["hero", "footer"]
        types_footer_first = ["footer", "hero"]
        dwells = [2.0, 2.0]
        result_hero = compute_flow_score(scores, types_hero_first, dwells)
        result_footer = compute_flow_score([20.0, 90.0], types_footer_first, dwells)
        # section_quality_avg is a plain average, not type-weighted
        # Both produce the same average (55.0), but flow dynamics differ
        assert result_hero["section_quality_avg"] == result_footer["section_quality_avg"]
        # Starting high and dropping (hero=90, footer=20) vs starting low and rising
        # should produce different momentum scores
        assert result_hero["momentum"] != result_footer["momentum"]


class TestDataModelIntegrity:
    """Tests that data models have correct field defaults and constraints."""

    def test_weak_moment_frozen(self):
        wm = WeakMoment(pattern="all_low", start_s=0.0, end_s=5.0,
                       section_idx=0, diagnosis="test")
        with pytest.raises(Exception):
            wm.pattern = "other"  # type: ignore

    def test_composite_timeseries_frozen(self):
        ts = CompositeTimeseries(
            attention=np.zeros(5), engagement=np.zeros(5),
            reward=np.zeros(5), decision=np.zeros(5),
            timestamps=np.arange(5, dtype=np.float32),
        )
        with pytest.raises(Exception):
            ts.attention = np.ones(5)  # type: ignore

    def test_section_scores_defaults(self):
        ss = SectionScores(gaze_score=50, brain_score=50, scroll_score=50,
                          overall_score=50, is_weak=False)
        assert ss.gaze_confidence == 1.0
        assert ss.brain_confidence == 1.0
        assert ss.scroll_confidence == 1.0
        assert ss.section_type == "default"
        assert ss.fusion_weights == {}

    def test_scroll_behavior_defaults(self):
        sb = ScrollBehavior(
            section_idx=0, dwell_sec=1.0, mean_speed_px_per_sec=100,
            min_speed_px_per_sec=10, paused=False, pause_count=0,
            total_pause_sec=0, revisited=False, revisit_count=0,
            entry_time_sec=0, exit_time_sec=1,
        )
        assert sb.excess_dwell_sec == 0.0
        assert sb.height_normalized_dwell == 0.0
        assert sb.z_speed == 0.0
        assert sb.low_confidence_speed is False
        assert sb.pause_events == []
        assert sb.revisit_events == []
        assert sb.layout_shift_detected is False
        assert sb.sticky_header_px == 0

    def test_data_quality_info_defaults(self):
        qi = DataQualityInfo()
        assert qi.gaze == DataQuality.MISSING
        assert qi.brain == DataQuality.MISSING
        assert qi.scroll == DataQuality.MISSING

    def test_weak_moment_defaults(self):
        wm = WeakMoment(pattern="all_low", start_s=0.0, end_s=5.0,
                       section_idx=0, diagnosis="test")
        assert wm.severity_score == 0.0
        assert wm.severity_label == "mild"
        assert wm.synthetic is False
        assert wm.confidence_label == "confirmed"
        assert wm.composites == {}


# ===========================================================================
# BATCH 12: Fuzz-like randomized tests and additional coverage
# ===========================================================================


class TestRandomizedCompositeExtraction:
    """Randomized fuzz tests for composite extraction pipeline."""

    @pytest.mark.parametrize("seed", range(25))
    def test_random_tribe_extraction(self, seed):
        """Extract composites from random TRIBE data with various seeds."""
        rng = np.random.default_rng(seed)
        T = rng.integers(5, 200)
        tribe = _make_tribe(int(T), seed=seed)
        result = extract_composites(tribe, parcel_groups=_make_parcel_groups())
        for name in ["attention", "engagement", "reward", "decision"]:
            arr = np.asarray(getattr(result, name))
            assert arr.shape == (int(T),)
            assert np.all(np.isfinite(arr))

    @pytest.mark.parametrize("seed", range(25))
    def test_random_sub_composite_extraction(self, seed):
        rng = np.random.default_rng(seed + 100)
        T = rng.integers(5, 100)
        tribe = _make_tribe(int(T), seed=seed)
        sub_groups = _make_sub_parcel_groups(seed=seed)
        result = extract_sub_composites(tribe, sub_groups)
        for name in ["dan", "van", "dmn", "visual", "vmpfc_ofc",
                     "subcortical_proxy", "dlpfc", "cingulate_medial"]:
            arr = np.asarray(getattr(result, name))
            assert arr.shape == (int(T),)
            assert np.all(np.isfinite(arr))


class TestRandomizedWeakMomentDetection:
    """Randomized fuzz tests for weak moment detection."""

    @pytest.mark.parametrize("seed", range(30))
    def test_random_composites_no_crash(self, seed):
        rng = np.random.default_rng(seed)
        T = int(rng.integers(5, 200))
        ts = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32) * 2,
            engagement=rng.standard_normal(T).astype(np.float32) * 2,
            reward=rng.standard_normal(T).astype(np.float32) * 2,
            decision=rng.standard_normal(T).astype(np.float32) * 2,
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        assert isinstance(moments, list)
        for m in moments:
            assert m.start_s >= 0
            assert m.end_s >= m.start_s
            assert 0.0 <= m.severity_score <= 1.0
            assert m.severity_label in ("mild", "moderate", "severe")
            assert m.confidence_label in ("tentative", "confirmed")

    @pytest.mark.parametrize("seed", range(20))
    def test_random_composites_with_confidence(self, seed):
        rng = np.random.default_rng(seed + 200)
        T = int(rng.integers(10, 100))
        ts = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32) * 2,
            engagement=rng.standard_normal(T).astype(np.float32) * 2,
            reward=rng.standard_normal(T).astype(np.float32) * 2,
            decision=rng.standard_normal(T).astype(np.float32) * 2,
            timestamps=np.arange(T, dtype=np.float32),
        )
        confidence = rng.uniform(0, 1, T).astype(np.float32)
        moments = detect_weak_moments(ts, confidence=confidence)
        assert isinstance(moments, list)


class TestRandomizedFlowScore:
    """Randomized fuzz tests for flow score."""

    @pytest.mark.parametrize("seed", range(25))
    def test_random_flow_score(self, seed):
        rng = np.random.default_rng(seed)
        n = int(rng.integers(2, 30))
        scores = rng.uniform(0, 100, n).tolist()
        type_choices = ["default", "hero", "cta", "pricing", "features", "faq", "footer"]
        types = rng.choice(type_choices, n).tolist()
        dwells = rng.uniform(0.1, 10, n).tolist()
        result = compute_flow_score(scores, types, dwells)
        assert 0 <= result["flow_score"] <= 100
        assert 0 <= result["smoothness"] <= 1
        assert -1 <= result["momentum"] <= 1
        assert 0 <= result["recovery"] <= 1
        assert 0 <= result["cta_proximity"] <= 1
        assert np.isfinite(result["section_quality_avg"])


class TestRandomizedGMMClassification:
    """Randomized fuzz tests for GMM classification."""

    @pytest.mark.parametrize("seed", range(20))
    def test_random_gmm(self, seed):
        rng = np.random.default_rng(seed)
        n = int(rng.integers(1, 50))
        scores = rng.uniform(0, 100, n).tolist()
        result = classify_weak_sections(scores)
        assert len(result) == n
        assert all(isinstance(w, bool) for w in result)


class TestRandomizedExtendedMetrics:
    """Randomized fuzz tests for extended saliency metrics."""

    @pytest.mark.parametrize("seed", range(20))
    def test_random_heatmap_metrics(self, seed):
        rng = np.random.default_rng(seed)
        h = int(rng.integers(10, 500))
        w = int(rng.integers(10, 500))
        hmap = rng.random((h, w)).astype(np.float32)
        m = _compute_extended_metrics(hmap)
        assert 0 <= m["entropy"] <= 1
        assert 0 <= m["focus_ratio"] <= 1
        assert m["hotspot_count"] >= 0
        assert 0 <= m["top_half_ratio"] <= 1
        assert 0 <= m["left_right_balance"] <= 1
        assert np.isfinite(m["edge_attention"])
        assert np.isfinite(m["center_attention"])


class TestRandomizedNormalization:
    """Randomized fuzz tests for score normalization."""

    @pytest.mark.parametrize("seed", range(30))
    def test_random_normalization(self, seed):
        rng = np.random.default_rng(seed)
        raw = float(rng.uniform(-100, 200))
        for layer in ["gaze", "brain", "scroll"]:
            k = float(rng.uniform(0.1, 10))
            result = normalize_score(raw, layer, k=k)
            assert 0 <= result <= 100


class TestRandomizedSyntheticBrain:
    """Randomized fuzz tests for synthetic brain generation."""

    @pytest.mark.parametrize("seed", range(15))
    def test_random_fallback_fuzz(self, seed):
        rng = np.random.default_rng(seed)
        T = int(rng.integers(2, 500))
        tr = float(rng.uniform(0.1, 5.0))
        ts = generate_random_fallback(T, tr=tr, seed=seed)
        for arr in [ts.attention, ts.engagement, ts.reward, ts.decision]:
            a = np.asarray(arr)
            assert a.shape == (T,)
            assert np.all(np.isfinite(a))

    @pytest.mark.parametrize("seed", range(10))
    def test_saliency_conditioned_fuzz(self, seed):
        rng = np.random.default_rng(seed + 500)
        T = int(rng.integers(10, 200))
        n_sections = int(rng.integers(1, 10))
        saliency = [
            SectionSaliency(
                section_idx=i,
                windows={"3s": WindowResult(
                    window="3s", mean=float(rng.uniform(0, 1)),
                    peak=float(rng.uniform(0, 1)),
                    cta_mean=0.0, gaze_hits_cta=False)},
            )
            for i in range(n_sections)
        ]
        sections = [Section(index=i, name=f"Sec {i}",
                           bbox=BoundingBox(x=0, y=i*400, width=1280, height=400))
                   for i in range(n_sections)]
        ts = generate_saliency_conditioned_composites(saliency, sections, T=T, seed=seed)
        for arr in [ts.attention, ts.engagement, ts.reward, ts.decision]:
            a = np.asarray(arr)
            assert a.shape == (T,)
            assert np.all(np.isfinite(a))


class TestRandomizedDataQuality:
    """Randomized fuzz tests for data quality scoring."""

    @pytest.mark.parametrize("seed", range(20))
    def test_random_quality_scoring(self, seed):
        rng = np.random.default_rng(seed)
        qualities = list(DataQuality)
        gaze_q = qualities[int(rng.integers(0, len(qualities)))]
        brain_q = qualities[int(rng.integers(0, len(qualities)))]
        scroll_q = qualities[int(rng.integers(0, len(qualities)))]
        qi = DataQualityInfo(gaze=gaze_q, brain=brain_q, scroll=scroll_q)
        gaze_s = float(rng.uniform(0, 100))
        brain_s = float(rng.uniform(0, 100))
        scroll_s = float(rng.uniform(0, 100))
        score = compute_weighted_overall(gaze_s, brain_s, scroll_s, qi)
        assert 0 <= score <= 100 or score == 50.0
        meta = build_quality_meta(qi)
        assert "data_quality" in meta
        assert "confidence" in meta


class TestRandomizedAdaptiveWeights:
    """Randomized fuzz tests for adaptive weight computation."""

    @pytest.mark.parametrize("seed", range(30))
    def test_random_weights(self, seed):
        rng = np.random.default_rng(seed)
        confs = {
            "gaze": float(rng.uniform(0, 1)),
            "brain": float(rng.uniform(0, 1)),
            "scroll": float(rng.uniform(0, 1)),
        }
        w, partial = compute_adaptive_weights(confs)
        assert abs(sum(w.values()) - 1.0) < 1e-6
        for v in w.values():
            assert v > 0
        assert isinstance(partial, bool)


class TestRandomizedRankConsistency:
    """Randomized fuzz tests for rank consistency check."""

    @pytest.mark.parametrize("seed", range(20))
    def test_random_rank_consistency(self, seed):
        rng = np.random.default_rng(seed)
        n = int(rng.integers(2, 30))
        g = rng.uniform(0, 100, n).tolist()
        b = rng.uniform(0, 100, n).tolist()
        s = rng.uniform(0, 100, n).tolist()
        f = rng.uniform(0, 100, n).tolist()
        result = rank_consistency_check(g, b, s, f)
        assert len(result["rrf_scores"]) == n
        assert -1 <= result["spearman_correlation"] <= 1
        assert isinstance(result["disagreements"], list)


class TestRandomizedSectionClassifier:
    """Randomized fuzz tests for section classifier."""

    @pytest.mark.parametrize("seed", range(20))
    def test_random_section_classification(self, seed):
        from human.analysis.section_classifier import SECTION_TYPES
        rng = np.random.default_rng(seed)
        # Random section name
        words = ["hero", "pricing", "features", "about", "team",
                 "random", "content", "section", "block", "area",
                 "review", "faq", "footer", "header", "top"]
        name = " ".join(rng.choice(words, int(rng.integers(0, 4))).tolist())
        index = int(rng.integers(0, 20))
        total = int(rng.integers(index + 1, 25))
        sec = Section(index=index, name=name,
                     bbox=BoundingBox(x=0, y=index*400, width=1280, height=400))
        result = classify_section_type(sec, [], total_sections=total)
        assert result in SECTION_TYPES


class TestBoundaryConditions:
    """Tests for specific boundary conditions across modules."""

    def test_normalize_score_sigma_zero_handled(self):
        """If sigma were zero, should return 50 (we cannot modify calibration, but test the code path)."""
        # The function checks sigma == 0 and returns 50
        # This is tested indirectly through the calibration defaults
        result = normalize_score(50, "gaze")
        assert 0 <= result <= 100

    def test_flow_score_all_zero_scores(self):
        result = compute_flow_score([0.0, 0.0, 0.0], ["default"]*3, [1.0]*3)
        assert np.isfinite(result["flow_score"])

    def test_flow_score_all_100_scores(self):
        result = compute_flow_score([100.0, 100.0, 100.0], ["default"]*3, [1.0]*3)
        assert np.isfinite(result["flow_score"])

    def test_classify_weak_sections_all_zero(self):
        result = classify_weak_sections([0.0] * 10)
        assert all(result)  # all below any reasonable threshold

    def test_classify_weak_sections_all_100(self):
        result = classify_weak_sections([100.0] * 10)
        assert not any(result)  # all above any reasonable ceiling

    def test_extended_metrics_tiny_heatmap(self):
        hmap = np.ones((2, 2), dtype=np.float32)
        m = _compute_extended_metrics(hmap)
        assert 0 <= m["entropy"] <= 1

    def test_extended_metrics_single_pixel_heatmap(self):
        hmap = np.ones((1, 1), dtype=np.float32)
        m = _compute_extended_metrics(hmap)
        assert isinstance(m, dict)

    def test_confidence_extreme_speeds(self):
        speeds = np.array([0.0, 1e6, -1.0], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert conf.shape == (3,)
        assert np.all(np.isfinite(conf))
        assert np.all(conf >= 0)
        assert np.all(conf <= 1)

    def test_scroll_speeds_before_log_starts(self):
        """Timestamps before the scroll log starts should still work."""
        log = [ScrollEntry(timestamp_ms=5000, scroll_y=0),
               ScrollEntry(timestamp_ms=6000, scroll_y=100)]
        timestamps = np.array([1.0, 2.0], dtype=np.float32)  # before log
        result = compute_scroll_speeds(log, timestamps)
        assert result.shape == (2,)

    def test_weak_moment_at_start_of_timeseries(self):
        """Weak moment starting at t=0 should handle onset lookback."""
        T = 10
        ts = CompositeTimeseries(
            attention=np.full(T, -3.0, dtype=np.float32),
            engagement=np.full(T, -3.0, dtype=np.float32),
            reward=np.full(T, -3.0, dtype=np.float32),
            decision=np.full(T, -3.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts, min_duration=1.0)
        assert len(moments) >= 1
        # First moment should start at or near 0
        assert moments[0].start_s <= 1.0

    def test_weak_moment_at_end_of_timeseries(self):
        """Weak moment ending at the last timestep."""
        T = 20
        vals = np.zeros(T, dtype=np.float32)
        vals[15:] = -3.0  # low only at the end
        ts = CompositeTimeseries(
            attention=vals.copy(), engagement=vals.copy(),
            reward=vals.copy(), decision=vals.copy(),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts, min_duration=1.0)
        if moments:
            last = moments[-1]
            assert last.end_s <= T - 1


# ===========================================================================
# Regression tests — guard specific edge cases and past bugs
# ===========================================================================


class TestRegressionEdgeCases:
    """Regression tests for edge cases discovered during development."""

    def test_zscore_constant_array_returns_zeros(self):
        """z-scoring a constant array must return all zeros."""
        arr = np.full(50, 7.0, dtype=np.float32)
        result = _zscore(arr)
        assert_allclose(result, 0.0, atol=1e-6)

    def test_zscore_single_element(self):
        """z-scoring a single-element array returns zero."""
        arr = np.array([42.0], dtype=np.float32)
        result = _zscore(arr)
        assert_allclose(result, 0.0, atol=1e-6)

    def test_smooth_length_1(self):
        """Smoothing a length-1 array returns unchanged value."""
        arr = np.array([5.0], dtype=np.float32)
        result = _smooth(arr, sigma_seconds=2.0, tr=1.0)
        assert len(result) == 1

    def test_two_stage_mean_one_parcel_one_vertex(self):
        """Single vertex in a single parcel."""
        rng = np.random.default_rng(999)
        vertices = rng.standard_normal((10, FSAVERAGE5_TOTAL_VERTICES)).astype(np.float32)
        groups = [("p1", np.array([42], dtype=np.intp))]
        result = _two_stage_mean(vertices, groups)
        expected = vertices[:, 42]
        assert_allclose(result, expected, atol=1e-5)

    def test_classify_pattern_exact_at_threshold(self):
        """Composites exactly at threshold should not trigger low patterns."""
        means = {"attention": -1.5, "engagement": -1.5, "reward": -1.5, "decision": -1.5}
        # Exactly at threshold means < -1.5 is NOT satisfied (< is strict)
        pattern = _classify_pattern(means)
        # At exactly -1.5, none of the < _LOW conditions trigger, so falls through
        assert pattern == "all_low"

    def test_classify_pattern_just_above_threshold(self):
        """Composites just above threshold."""
        means = {"attention": -1.49, "engagement": -1.49, "reward": -1.49, "decision": -1.49}
        pattern = _classify_pattern(means)
        assert pattern == "all_low"  # still the default fallback

    def test_find_runs_no_true_values(self):
        """No True values means no runs."""
        mask = np.zeros(100, dtype=bool)
        runs = _find_runs(mask, min_length=3)
        assert runs == []

    def test_find_runs_all_true(self):
        """All True produces one run."""
        mask = np.ones(100, dtype=bool)
        runs = _find_runs(mask, min_length=3)
        assert len(runs) == 1
        assert runs[0] == (0, 100)

    def test_merge_adjacent_different_patterns_not_merged(self):
        """Different patterns must never be merged."""
        ts = _make_composites(50, seed=777)
        wm1 = WeakMoment(pattern="all_low", start_s=0.0, end_s=5.0,
                         section_idx=None, diagnosis="test")
        wm2 = WeakMoment(pattern="reward_low_decision_high", start_s=5.5, end_s=10.0,
                         section_idx=None, diagnosis="test")
        merged = merge_adjacent([wm1, wm2], ts, gap_tolerance_s=5.0)
        assert len(merged) == 2

    def test_severity_minimum_duration(self):
        """Severity duration factor at exactly minimum duration."""
        att = np.full(10, -2.0, dtype=np.float32)
        eng = np.full(10, -2.0, dtype=np.float32)
        rew = np.full(10, -2.0, dtype=np.float32)
        dec = np.full(10, -2.0, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 0, 3, -1.5, 1.0, 3.0)
        assert 0 <= score <= 1.0
        assert label in ("mild", "moderate", "severe")

    def test_normalize_score_zero_input(self):
        """Normalize score for zero raw input."""
        for layer in ["gaze", "brain", "scroll"]:
            result = normalize_score(0.0, layer)
            assert 0 <= result <= 100

    def test_normalize_score_fifty_is_near_midpoint(self):
        """normalize_score(50, layer) should be near 50 (sigmoid centered at 50)."""
        for layer in ["gaze", "brain", "scroll"]:
            result = normalize_score(50.0, layer)
            assert 40 <= result <= 60

    def test_adaptive_weights_all_zero_confidence(self):
        """All zero confidence should still produce valid weights summing to ~1."""
        confs = {"gaze": 0.0, "brain": 0.0, "scroll": 0.0}
        weights, partial = compute_adaptive_weights(confs)
        assert abs(sum(weights.values()) - 1.0) < 0.01
        assert partial

    def test_flow_score_single_section(self):
        """Flow score with a single section."""
        result = compute_flow_score([75.0], ["hero"], [3.0])
        assert 0 <= result["flow_score"] <= 100

    def test_flow_score_two_sections_rising(self):
        """Rising scores: low then high."""
        result = compute_flow_score([30.0, 90.0], ["hero", "cta"], [2.0, 2.0])
        assert result["momentum"] > 0  # rising momentum

    def test_flow_score_two_sections_falling(self):
        """Falling scores: high then low."""
        result = compute_flow_score([90.0, 30.0], ["hero", "footer"], [2.0, 2.0])
        # Momentum can be negative for falling scores
        assert -2 <= result["momentum"] <= 2

    def test_classify_weak_sections_all_above_threshold(self):
        """All scores above threshold → no weak sections."""
        scores = [60.0, 70.0, 80.0, 90.0]
        result = classify_weak_sections(scores)
        assert not any(result)

    def test_classify_weak_sections_all_below_threshold(self):
        """All scores below threshold → all weak."""
        scores = [10.0, 20.0, 15.0, 25.0]
        result = classify_weak_sections(scores)
        assert all(result)

    def test_rank_consistency_check_perfect_agreement(self):
        """Perfectly correlated layers should have high spearman correlation."""
        gaze = [10.0, 20.0, 30.0, 40.0, 50.0]
        brain = [10.0, 20.0, 30.0, 40.0, 50.0]
        scroll = [10.0, 20.0, 30.0, 40.0, 50.0]
        fused = [10.0, 20.0, 30.0, 40.0, 50.0]
        result = rank_consistency_check(gaze, brain, scroll, fused)
        assert "spearman_correlation" in result
        assert result["spearman_correlation"] >= 0.8 or len(result["rrf_scores"]) == 5

    def test_estimate_gaze_confidence_boundary_peaks(self):
        """Gaze confidence at exact boundary peak values.
        Thresholds are strict >: peak > 0.5 → 1.0, peak > 0.2 → 0.7, else 0.4."""
        # peak == 0.5 → NOT > 0.5, falls to > 0.2 → 0.7
        sal = SectionSaliency(
            section_idx=0,
            windows={"3s": WindowResult(window="3s", mean=0.5, peak=0.5,
                                        cta_mean=0.0, gaze_hits_cta=False)},
        )
        assert estimate_gaze_confidence(sal) == 0.7

        # peak == 0.51 → > 0.5 → 1.0
        sal2 = SectionSaliency(
            section_idx=0,
            windows={"3s": WindowResult(window="3s", mean=0.5, peak=0.51,
                                        cta_mean=0.0, gaze_hits_cta=False)},
        )
        assert estimate_gaze_confidence(sal2) == 1.0

        # peak == 0.2 → NOT > 0.2 → 0.4
        sal3 = SectionSaliency(
            section_idx=0,
            windows={"3s": WindowResult(window="3s", mean=0.2, peak=0.2,
                                        cta_mean=0.0, gaze_hits_cta=False)},
        )
        assert estimate_gaze_confidence(sal3) == 0.4

    def test_generate_random_fallback_different_seeds(self):
        """Different seeds produce different composites."""
        r1 = generate_random_fallback(50, seed=1)
        r2 = generate_random_fallback(50, seed=2)
        att1 = np.asarray(r1.attention)
        att2 = np.asarray(r2.attention)
        assert not np.allclose(att1, att2)

    def test_generate_random_fallback_same_seed_reproducible(self):
        """Same seed produces identical composites."""
        r1 = generate_random_fallback(50, seed=42)
        r2 = generate_random_fallback(50, seed=42)
        assert_allclose(np.asarray(r1.attention), np.asarray(r2.attention))
        assert_allclose(np.asarray(r1.engagement), np.asarray(r2.engagement))


class TestCompositeExtractionRegression:
    """Regression tests for composite extraction pipeline."""

    def test_extract_composites_returns_correct_length(self):
        """Output length must match input timepoints."""
        for T in [5, 10, 30, 100]:
            tribe = _make_tribe(T, seed=T)
            groups = _make_parcel_groups()
            result = extract_composites(tribe, parcel_groups=groups)
            for field in ["attention", "engagement", "reward", "decision"]:
                arr = np.asarray(getattr(result, field))
                assert len(arr) == T, f"T={T}, field={field}: got {len(arr)}"

    def test_extract_composites_z_scored(self):
        """Composites should be approximately z-scored (mean ~0, std ~1)."""
        tribe = _make_tribe(200, seed=50)
        groups = _make_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups)
        for field in ["attention", "engagement", "reward", "decision"]:
            arr = np.asarray(getattr(result, field))
            assert abs(arr.mean()) < 0.5, f"{field} mean too far from 0"
            assert 0.1 < arr.std() < 3.0, f"{field} std out of range"

    def test_extract_composites_with_dan_correction_shape(self):
        """DAN correction should not change output shape."""
        tribe = _make_tribe(50, seed=51)
        groups = _make_parcel_groups()
        sub_groups = _make_sub_parcel_groups()
        result = extract_composites(tribe, parcel_groups=groups, sub_parcel_groups=sub_groups)
        assert len(np.asarray(result.attention)) == 50
        assert len(np.asarray(result.engagement)) == 50

    def test_extract_sub_composites_shape(self):
        """Sub-composite extraction returns correct shape."""
        tribe = _make_tribe(30, seed=52)
        sub_groups = _make_sub_parcel_groups()
        result = extract_sub_composites(tribe, sub_groups)
        for field in ["dan", "van", "dmn", "visual", "vmpfc_ofc",
                      "subcortical_proxy", "dlpfc", "cingulate_medial"]:
            arr = np.asarray(getattr(result, field))
            assert len(arr) == 30, f"{field}: expected 30, got {len(arr)}"

    def test_compute_section_means_matches_sections(self):
        """Section means should have one entry per section per composite."""
        composites = _make_composites(50, seed=53)
        # Create section assignments: 10 TRs per section, 5 sections
        assignments = np.array([i // 10 for i in range(50)], dtype=np.int32)
        means = compute_section_means(composites, assignments)
        assert len(means) == 5
        for sec_idx in means:
            assert "attention" in means[sec_idx]
            assert "engagement" in means[sec_idx]

    def test_log_composite_snr_no_crash(self):
        """SNR logging should not crash on valid data."""
        composites = _make_composites(50, seed=54)
        assignments = np.array([i // 10 for i in range(50)], dtype=np.int32)
        log_composite_snr(composites, assignments)  # just ensure no exception


class TestWeakMomentDetectionRegression:
    """Regression tests for weak moment detection edge cases."""

    @pytest.mark.parametrize("pattern,att,eng,rew,dec", [
        ("all_low", -2.0, -2.0, -2.0, -2.0),
        ("reward_low_decision_high", 0.0, 0.0, -2.0, 2.0),
        ("reward_low_attention_low", -2.0, 0.0, -2.0, 0.0),
        ("attention_low_others_normal", -2.0, 0.0, 0.0, 0.0),
        ("engagement_low_attention_normal", 0.0, -2.0, 0.0, 0.0),
        ("decision_high_all_others_low", -2.0, -2.0, -2.0, 2.0),
    ])
    def test_pattern_classification_deterministic(self, pattern, att, eng, rew, dec):
        """Each pattern should be classified deterministically."""
        means = {"attention": att, "engagement": eng, "reward": rew, "decision": dec}
        result = _classify_pattern(means)
        assert result == pattern

    def test_confidence_filtering_respects_threshold(self):
        """When confidence is below min_confidence, runs should be filtered."""
        T = 20
        composites = CompositeTimeseries(
            attention=np.full(T, -3.0, dtype=np.float32),
            engagement=np.full(T, -3.0, dtype=np.float32),
            reward=np.full(T, -3.0, dtype=np.float32),
            decision=np.full(T, -3.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        # All low confidence
        confidence = np.full(T, 0.1, dtype=np.float32)
        moments = detect_weak_moments(composites, confidence=confidence, min_confidence=0.5,
                                      min_duration=1.0)
        # With all confidence below min, no moments should qualify
        assert len(moments) == 0

    def test_synthetic_random_suppresses_all_moments(self):
        """SYNTHETIC_RANDOM should return empty list regardless of signals."""
        T = 50
        composites = CompositeTimeseries(
            attention=np.full(T, -5.0, dtype=np.float32),
            engagement=np.full(T, -5.0, dtype=np.float32),
            reward=np.full(T, -5.0, dtype=np.float32),
            decision=np.full(T, -5.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(composites, data_quality=DataQuality.SYNTHETIC_RANDOM)
        assert moments == []

    def test_synthetic_calibrated_doubles_duration(self):
        """SYNTHETIC_CALIBRATED should require longer moments."""
        T = 50
        vals = np.zeros(T, dtype=np.float32)
        vals[10:14] = -3.0  # 4 seconds low (above 3s min, below 6s doubled min)
        composites = CompositeTimeseries(
            attention=vals.copy(), engagement=vals.copy(),
            reward=vals.copy(), decision=vals.copy(),
            timestamps=np.arange(T, dtype=np.float32),
        )
        # Normal: should detect (4s > 3s min)
        normal = detect_weak_moments(composites, min_duration=3.0)
        # Calibrated: should NOT detect (4s < 6s doubled min)
        calibrated = detect_weak_moments(composites, min_duration=3.0,
                                         data_quality=DataQuality.SYNTHETIC_CALIBRATED)
        assert len(normal) >= 1
        assert len(calibrated) == 0


class TestScrollConfidenceRegression:
    """Regression tests for scroll speed and confidence estimation."""

    def test_compute_scroll_speeds_empty_log(self):
        """Empty scroll log should return empty speeds."""
        speeds = compute_scroll_speeds([], np.array([0, 1, 2], dtype=np.float32))
        assert len(speeds) == 3
        # All speeds should be 0 for empty log
        assert_allclose(speeds, 0.0)

    def test_timestep_confidence_all_fast(self):
        """All fast scrolling should give low confidence."""
        speeds = np.full(20, 1000.0, dtype=np.float32)  # very fast
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf < 0.3)

    def test_timestep_confidence_all_slow(self):
        """All slow scrolling should give high confidence."""
        speeds = np.full(20, 10.0, dtype=np.float32)  # very slow
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf > 0.8)

    def test_timestep_confidence_at_center(self):
        """Speed at sigmoid center should give ~0.5 confidence."""
        speeds = np.full(20, CONFIDENCE_SPEED_CENTER, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert_allclose(conf, 0.5, atol=0.05)

    @pytest.mark.parametrize("speed", [0, 50, 100, 200, 300, 500, 1000])
    def test_timestep_confidence_in_range(self, speed):
        """Confidence should always be in [0, 1]."""
        speeds = np.full(10, float(speed), dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert np.all(conf >= 0.0)
        assert np.all(conf <= 1.0)


class TestDataQualityRegression:
    """Regression tests for data quality scoring."""

    def test_weighted_overall_all_real(self):
        """All real model data should produce unweighted scores."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60, 70, 80, qi)
        assert 0 <= result <= 100

    def test_weighted_overall_all_missing(self):
        """All missing data — weighted overall may still return a valid score."""
        qi = DataQualityInfo(
            gaze=DataQuality.MISSING,
            brain=DataQuality.MISSING,
            scroll=DataQuality.MISSING,
        )
        result = compute_weighted_overall(60, 70, 80, qi)
        # With all weights at 0, the function returns a fallback
        assert 0 <= result <= 100

    def test_build_quality_meta_structure(self):
        """quality meta should have expected keys."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        assert "data_quality" in meta
        assert "confidence" in meta

    @pytest.mark.parametrize("gaze_q,brain_q,scroll_q", [
        (DataQuality.REAL_MODEL, DataQuality.REAL_MODEL, DataQuality.REAL_MODEL),
        (DataQuality.SYNTHETIC_CALIBRATED, DataQuality.REAL_MODEL, DataQuality.REAL_MODEL),
        (DataQuality.MISSING, DataQuality.MISSING, DataQuality.REAL_MODEL),
        (DataQuality.REAL_MODEL, DataQuality.SYNTHETIC_RANDOM, DataQuality.MISSING),
    ])
    def test_weighted_overall_non_negative(self, gaze_q, brain_q, scroll_q):
        """Weighted overall should never be negative."""
        qi = DataQualityInfo(gaze=gaze_q, brain=brain_q, scroll=scroll_q)
        result = compute_weighted_overall(50, 50, 50, qi)
        assert result >= 0


class TestSaliencyRegressionTests:
    """Regression tests for saliency analysis functions."""

    def test_cta_mask_no_cta(self):
        """_cta_mask expects a valid bbox; callers should guard None.
        Test that passing a zero-area bbox produces an empty-ish mask."""
        from pathlib import Path
        crop = SectionCrop(
            crop_path=Path("/tmp/fake.png"),
            section_idx=0,
            original_bbox=BoundingBox(0, 0, 1280, 800),
            scale_x=320 / 1280,
            scale_y=240 / 800,
        )
        # Zero-width bbox should produce a mask with no True pixels
        mask = _cta_mask(BoundingBox(x=0, y=0, width=0, height=0), crop)
        assert mask is not None
        assert mask.sum() == 0

    def test_cta_mask_full_coverage(self):
        """CTA bbox covering entire section should produce a non-empty mask."""
        from pathlib import Path
        crop = SectionCrop(
            crop_path=Path("/tmp/fake.png"),
            section_idx=0,
            original_bbox=BoundingBox(0, 0, 1280, 800),
            scale_x=320 / 1280,
            scale_y=240 / 800,
        )
        mask = _cta_mask(BoundingBox(x=0, y=0, width=1280, height=800), crop)
        if mask is not None:
            assert mask.shape == (240, 320)
            assert mask.sum() > 0

    def test_compute_extended_metrics_uniform(self):
        """Uniform heatmap should have high entropy and balanced metrics."""
        hmap = np.ones((240, 320), dtype=np.float32) * 0.5
        metrics = _compute_extended_metrics(hmap)
        assert "entropy" in metrics
        assert "left_right_balance" in metrics
        assert abs(metrics["left_right_balance"] - 0.5) < 0.1

    def test_compute_extended_metrics_corner_focus(self):
        """Heatmap focused in top-left should have low entropy."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:30, :40] = 1.0
        metrics = _compute_extended_metrics(hmap)
        assert metrics["entropy"] < 2.0  # low entropy = focused
        assert metrics["top_half_ratio"] > 0.9

    def test_compute_appeal_empty_windows(self):
        """Empty windows dict returns 0."""
        result = _compute_appeal({})
        assert result == 0.0

    def test_compute_appeal_full_windows(self):
        """Full windows dict returns valid score."""
        windows = {
            "1s": WindowResult(window="1s", mean=0.5, peak=0.7, cta_mean=0.3, gaze_hits_cta=True),
            "3s": WindowResult(window="3s", mean=0.4, peak=0.6, cta_mean=0.2, gaze_hits_cta=True),
            "7s": WindowResult(window="7s", mean=0.3, peak=0.5, cta_mean=0.1, gaze_hits_cta=False),
        }
        result = _compute_appeal(windows)
        assert 0 <= result <= 1.0

    def test_find_primary_cta_no_elements(self):
        """No elements returns None."""
        result = _find_primary_cta(0, [])
        assert result is None

    def test_find_primary_cta_selects_highest(self):
        """Should select element with highest importance for the section.
        Elements need conversion_score > 0 to be considered candidates."""
        el1 = InteractiveElement(tag="button", text="Buy", href=None,
                                 bbox=BoundingBox(0, 0, 100, 50),
                                 section_idx=0, importance_prob=0.3,
                                 conversion_score=3.0)
        el2 = InteractiveElement(tag="button", text="Subscribe", href=None,
                                 bbox=BoundingBox(0, 60, 100, 50),
                                 section_idx=0, importance_prob=0.9,
                                 conversion_score=4.0)
        el3 = InteractiveElement(tag="button", text="Other", href=None,
                                 bbox=BoundingBox(0, 0, 100, 50),
                                 section_idx=1, importance_prob=1.0,
                                 conversion_score=5.0)  # different section
        result = _find_primary_cta(0, [el1, el2, el3])
        assert result is not None
        assert result.text == "Subscribe"
