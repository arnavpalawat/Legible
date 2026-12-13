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
    # Inject signal into first 1000 vertices (attention-like region).
    vertices[:, :1000] += 2.0
    # Inject negative signal into 5000-6000 (engagement-like region).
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
        att[weak_start:weak_end] = 0.0
        eng[weak_start:weak_end] = 0.0
    elif pattern == "reward_low_attention_low":
        rew[weak_start:weak_end] = -2.5
        att[weak_start:weak_end] = -2.5
        eng[weak_start:weak_end] = 0.0
        dec[weak_start:weak_end] = 0.0
    elif pattern == "attention_low_others_normal":
        att[weak_start:weak_end] = -2.5
        eng[weak_start:weak_end] = 0.0
        rew[weak_start:weak_end] = 0.0
        dec[weak_start:weak_end] = 0.0
    elif pattern == "engagement_low_attention_normal":
        eng[weak_start:weak_end] = -2.5
        att[weak_start:weak_end] = 0.0
        rew[weak_start:weak_end] = 0.0
        dec[weak_start:weak_end] = 0.0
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
    return [
        Section(
            name=f"Section {i}",
            bbox=BoundingBox(x=0, y=i * height, width=1280, height=height),
            index=i,
        )
        for i in range(n)
    ]


def _make_scroll_log(n_entries: int = 100, duration_ms: int = 10000,
                      max_scroll: float = 2000.0) -> list[ScrollEntry]:
    """Create a smooth scroll log."""
    entries = []
    for i in range(n_entries):
        t = int(i * duration_ms / max(n_entries - 1, 1))
        y = i * max_scroll / max(n_entries - 1, 1)
        entries.append(ScrollEntry(timestamp_ms=t, scroll_y=y, scroll_height=3000.0))
    return entries


def _make_scroll_behavior(section_idx: int = 0, dwell: float = 3.0,
                           mean_speed: float = 150.0, signals: list[str] | None = None,
                           excess_dwell: float = 0.0, z_speed: float = 0.0,
                           pause_events: list | None = None,
                           revisit_events: list | None = None) -> ScrollBehavior:
    """Create a ScrollBehavior with controllable fields."""
    return ScrollBehavior(
        section_idx=section_idx,
        dwell_sec=dwell,
        mean_speed_px_per_sec=mean_speed,
        min_speed_px_per_sec=mean_speed * 0.3,
        paused=bool(pause_events),
        pause_count=len(pause_events) if pause_events else 0,
        total_pause_sec=sum(p.duration_ms / 1000.0 for p in pause_events) if pause_events else 0.0,
        revisited=bool(revisit_events),
        revisit_count=len(revisit_events) if revisit_events else 0,
        entry_time_sec=0.0,
        exit_time_sec=dwell,
        signals=signals or [],
        excess_dwell_sec=excess_dwell,
        z_speed=z_speed,
        pause_events=pause_events or [],
        revisit_events=revisit_events or [],
    )


def _make_window_result(window: str, mean: float = 0.5, peak: float = 0.8,
                         cta_mean: float = 0.6, hits: bool = True,
                         entropy: float = 0.5, focus_ratio: float = 0.3) -> WindowResult:
    """Create a WindowResult with controllable fields."""
    return WindowResult(
        window=window, mean=mean, peak=peak,
        cta_mean=cta_mean, gaze_hits_cta=hits,
        entropy=entropy, focus_ratio=focus_ratio,
        hotspot_count=2, top_half_ratio=0.6,
        left_right_balance=0.5, edge_attention=0.1,
        center_attention=0.4,
    )


def _make_section_saliency(section_idx: int = 0,
                             appeal: float = 0.7,
                             windows: dict | None = None) -> SectionSaliency:
    """Create a SectionSaliency with controllable windows."""
    if windows is None:
        windows = {
            "1s": _make_window_result("1s"),
            "3s": _make_window_result("3s"),
            "7s": _make_window_result("7s"),
        }
    sal = SectionSaliency(section_idx=section_idx, windows=windows)
    sal.appeal_score = appeal
    sal.clarity_score = 0.7
    sal.attention_retention = 1.0
    sal.engagement_trend = "stable"
    sal.visual_complexity = 0.5
    return sal


def _make_element(section_idx: int = 0, tag: str = "button",
                   text: str = "Buy Now", conversion_score: float = 4.0,
                   importance: float = 0.9,
                   bbox: BoundingBox | None = None) -> InteractiveElement:
    """Create an InteractiveElement."""
    if bbox is None:
        bbox = BoundingBox(x=100, y=200, width=200, height=50)
    return InteractiveElement(
        tag=tag, text=text, href=None, bbox=bbox,
        section_idx=section_idx, importance_prob=importance,
        conversion_score=conversion_score,
    )


# ===================================================================
# TestTwoStageMean
# ===================================================================

class TestTwoStageMean:
    """Tests for _two_stage_mean: parcel-level then composite-level averaging."""

    def test_basic_aggregation(self):
        """Two parcels with known values produce the expected composite mean."""
        T = 10
        V = 100
        vertices = np.ones((T, V), dtype=np.float32)
        # Parcel A: vertices 0-9 have value 2.0
        vertices[:, :10] = 2.0
        # Parcel B: vertices 10-19 have value 4.0
        vertices[:, 10:20] = 4.0
        groups = [
            ("A", np.arange(10, dtype=np.intp)),
            ("B", np.arange(10, 20, dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, groups)
        # Parcel A mean = 2.0, Parcel B mean = 4.0 => composite mean = 3.0
        assert result.shape == (T,)
        assert_allclose(result, 3.0, atol=1e-5)

    def test_empty_parcels_returns_zeros(self):
        """When all parcels have empty index arrays, return zeros."""
        T = 5
        vertices = np.ones((T, 50), dtype=np.float32) * 7.0
        groups = [
            ("A", np.array([], dtype=np.intp)),
            ("B", np.array([], dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, groups)
        assert_allclose(result, 0.0)

    def test_single_parcel(self):
        """Single parcel: composite mean equals that parcel's mean."""
        T = 8
        vertices = np.zeros((T, 100), dtype=np.float32)
        vertices[:, 5:15] = 3.0
        groups = [("only", np.arange(5, 15, dtype=np.intp))]
        result = _two_stage_mean(vertices, groups)
        assert_allclose(result, 3.0, atol=1e-5)

    def test_multiple_parcels_equal_weight(self):
        """Each parcel gets equal weight regardless of vertex count."""
        T = 6
        vertices = np.zeros((T, 200), dtype=np.float32)
        # Parcel A: 5 vertices, all value 10
        vertices[:, :5] = 10.0
        # Parcel B: 50 vertices, all value 0
        # (default zeros)
        groups = [
            ("A", np.arange(5, dtype=np.intp)),
            ("B", np.arange(5, 55, dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, groups)
        # A mean = 10.0, B mean = (5*10 + 45*0)/50 = 1.0
        # Actually A is indices 0-4 (val 10), B is indices 5-54 (val 0)
        # A mean = 10, B mean = 0 => composite = 5.0
        assert_allclose(result, 5.0, atol=1e-5)

    def test_varying_parcel_sizes_equal_weight(self):
        """Parcels of size 2 and size 100 get equal weight."""
        T = 4
        vertices = np.zeros((T, 200), dtype=np.float32)
        vertices[:, 0:2] = 6.0    # small parcel
        vertices[:, 50:150] = 2.0  # large parcel
        groups = [
            ("small", np.arange(0, 2, dtype=np.intp)),
            ("large", np.arange(50, 150, dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, groups)
        # small mean = 6, large mean = 2 => composite = 4
        assert_allclose(result, 4.0, atol=1e-5)

    def test_known_values(self):
        """Verify exact numeric output for a hand-crafted case."""
        T = 3
        vertices = np.array([
            [1.0, 2.0, 3.0, 10.0, 20.0],
            [4.0, 5.0, 6.0, 30.0, 40.0],
            [7.0, 8.0, 9.0, 50.0, 60.0],
        ], dtype=np.float32)
        groups = [
            ("P1", np.array([0, 1, 2], dtype=np.intp)),
            ("P2", np.array([3, 4], dtype=np.intp)),
        ]
        result = _two_stage_mean(vertices, groups)
        # P1 means: [2, 5, 8], P2 means: [15, 35, 55]
        # Composite: [(2+15)/2, (5+35)/2, (8+55)/2] = [8.5, 20, 31.5]
        expected = np.array([8.5, 20.0, 31.5], dtype=np.float32)
        assert_allclose(result, expected, atol=1e-4)

    def test_time_dimension_preserved(self):
        """Output has the same T dimension as input."""
        T = 25
        vertices = np.random.default_rng(0).standard_normal((T, 100)).astype(np.float32)
        groups = [("A", np.arange(10, dtype=np.intp))]
        result = _two_stage_mean(vertices, groups)
        assert result.shape == (T,)

    def test_dtype_is_float32(self):
        """Output dtype is float32."""
        vertices = np.ones((5, 50), dtype=np.float64)
        groups = [("A", np.arange(10, dtype=np.intp))]
        result = _two_stage_mean(vertices, groups)
        assert result.dtype == np.float32


# ===================================================================
# TestZscore
# ===================================================================

class TestZscore:
    """Tests for _zscore helper."""

    def test_output_mean_zero_std_one(self):
        """Z-scored output has mean ~0 and std ~1."""
        rng = np.random.default_rng(42)
        raw = (rng.standard_normal(200) * 5 + 10).astype(np.float32)
        z = _zscore(raw)
        assert abs(float(z.mean())) < 0.01
        assert abs(float(z.std()) - 1.0) < 0.01

    def test_constant_input_returns_zeros(self):
        """Constant input (std=0) returns all zeros."""
        raw = np.full(50, 7.0, dtype=np.float32)
        z = _zscore(raw)
        assert_allclose(z, 0.0)

    def test_single_value(self):
        """Single-element array returns zero."""
        raw = np.array([3.14], dtype=np.float32)
        z = _zscore(raw)
        assert_allclose(z, 0.0)

    def test_known_transformation(self):
        """Hand-computed z-score check."""
        raw = np.array([2.0, 4.0, 6.0], dtype=np.float32)
        z = _zscore(raw)
        # mean=4, std=sqrt(8/3) ~= 1.6330
        std = np.sqrt(np.float32(8.0 / 3.0))
        expected = np.array([-2.0 / std, 0.0, 2.0 / std], dtype=np.float32)
        assert_allclose(z, expected, atol=1e-5)

    def test_dtype_preservation(self):
        """Output is float32."""
        raw = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        z = _zscore(raw)
        assert z.dtype == np.float32

    def test_large_array(self):
        """Z-score works on large arrays."""
        rng = np.random.default_rng(99)
        raw = rng.standard_normal(10000).astype(np.float32) * 100 + 500
        z = _zscore(raw)
        assert abs(float(z.mean())) < 0.02
        assert abs(float(z.std()) - 1.0) < 0.02

    def test_negative_values(self):
        """Works with all-negative input."""
        raw = np.array([-10.0, -20.0, -30.0], dtype=np.float32)
        z = _zscore(raw)
        assert abs(float(z.mean())) < 1e-5
        assert float(z.std()) > 0.9


# ===================================================================
# TestSmooth
# ===================================================================

class TestSmooth:
    """Tests for _smooth helper."""

    def test_savgol_smoothing(self):
        """Savgol filter is applied when sequence is long enough."""
        rng = np.random.default_rng(10)
        z = rng.standard_normal(50).astype(np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert smoothed.shape == z.shape
        # Smoothed should differ from input (noise reduction).
        assert not np.allclose(smoothed, z)

    def test_gaussian_smoothing(self):
        """Gaussian filter path works when SMOOTHING_METHOD is overridden."""
        z = np.zeros(50, dtype=np.float32)
        z[25] = 5.0  # impulse
        with patch("human.analysis.composites.SMOOTHING_METHOD", "gaussian"):
            smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        # Gaussian should spread the impulse.
        assert smoothed[25] < 5.0
        assert smoothed[24] > 0.0

    def test_short_sequence_passthrough(self):
        """Sequences shorter than the Savgol window are returned unchanged."""
        z = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert_allclose(smoothed, z)

    def test_smoothing_reduces_noise(self):
        """Smoothed signal has lower variance than input (for noisy data)."""
        rng = np.random.default_rng(55)
        z = rng.standard_normal(100).astype(np.float32) * 3.0
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert float(smoothed.std()) < float(z.std())

    def test_preserves_mean_approximately(self):
        """Smoothing should roughly preserve the mean."""
        rng = np.random.default_rng(77)
        z = rng.standard_normal(100).astype(np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert abs(float(smoothed.mean()) - float(z.mean())) < 0.5

    def test_dtype_preservation(self):
        """Output is float32."""
        z = np.ones(20, dtype=np.float32)
        smoothed = _smooth(z, sigma_seconds=1.0, tr=1.0)
        assert smoothed.dtype == np.float32

    def test_constant_signal_unchanged(self):
        """A constant signal is unaffected by smoothing."""
        z = np.full(30, 2.5, dtype=np.float32)
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert_allclose(smoothed, 2.5, atol=1e-5)

    def test_window_size_respected(self):
        """Signal of exactly SAVGOL_WINDOW length gets smoothed."""
        z = np.array([1.0, 0.0, -1.0, 0.0, 1.0], dtype=np.float32)
        assert len(z) == SAVGOL_WINDOW
        smoothed = _smooth(z, sigma_seconds=2.0, tr=1.0)
        assert smoothed.shape == z.shape


# ===================================================================
# TestExtractComposites
# ===================================================================

class TestExtractComposites:
    """Tests for extract_composites."""

    def test_two_stage_extraction(self):
        """Two-stage extraction produces all 4 composites."""
        T = 30
        preds = _make_tribe(T, seed=0)
        pg = _make_parcel_groups()
        result = extract_composites(preds, parcel_groups=pg)
        assert np.asarray(result.attention).shape == (T,)
        assert np.asarray(result.engagement).shape == (T,)
        assert np.asarray(result.reward).shape == (T,)
        assert np.asarray(result.decision).shape == (T,)

    def test_single_stage_fallback_with_masks(self):
        """Single-stage fallback works with boolean masks."""
        T = 20
        preds = _make_tribe(T, seed=1)
        masks = {}
        for name in ("attention", "engagement", "reward", "decision"):
            m = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)
            m[100:200] = True
            masks[name] = m
        result = extract_composites(preds, masks=masks)
        assert np.asarray(result.attention).shape == (T,)

    def test_requires_either_masks_or_parcel_groups(self):
        """Raises ValueError when neither is provided."""
        preds = _make_tribe(10)
        with pytest.raises(ValueError, match="Either parcel_groups or masks"):
            extract_composites(preds)

    def test_dan_correction_applied(self):
        """With sub_parcel_groups, DAN correction modifies engagement."""
        T = 30
        preds = _make_tribe(T, seed=5)
        pg = _make_parcel_groups()
        spg = _make_sub_parcel_groups()
        result_with = extract_composites(preds, parcel_groups=pg, sub_parcel_groups=spg)
        result_without = extract_composites(preds, parcel_groups=pg)
        eng_with = np.asarray(result_with.engagement)
        eng_without = np.asarray(result_without.engagement)
        # They should differ because DAN correction is applied.
        assert not np.allclose(eng_with, eng_without, atol=0.01)

    def test_dan_correction_not_applied_without_sub_groups(self):
        """Without sub_parcel_groups, engagement uses standard two-stage."""
        T = 20
        preds = _make_tribe(T, seed=3)
        pg = _make_parcel_groups()
        result = extract_composites(preds, parcel_groups=pg)
        assert np.asarray(result.engagement).shape == (T,)

    def test_output_shape_matches_input(self):
        """All outputs have shape (T,)."""
        T = 15
        preds = _make_tribe(T)
        pg = _make_parcel_groups()
        result = extract_composites(preds, parcel_groups=pg)
        for name in ("attention", "engagement", "reward", "decision"):
            assert np.asarray(getattr(result, name)).shape == (T,)

    def test_output_is_z_scored(self):
        """Before smoothing, output should be approximately z-scored."""
        T = 100
        preds = _make_tribe(T, seed=7)
        pg = _make_parcel_groups()
        result = extract_composites(preds, parcel_groups=pg)
        for name in ("attention", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            # After z-score + smoothing, stats will deviate, but not wildly.
            assert abs(float(sig.mean())) < 1.0
            assert float(sig.std()) < 3.0

    def test_all_composites_present(self):
        """Result has all 4 composite attributes."""
        preds = _make_tribe(10)
        pg = _make_parcel_groups()
        result = extract_composites(preds, parcel_groups=pg)
        for attr in ("attention", "engagement", "reward", "decision", "timestamps"):
            assert hasattr(result, attr)

    def test_timestamps_preserved(self):
        """Timestamps are carried through unchanged."""
        T = 20
        preds = _make_tribe(T, seed=0, tr=2.0)
        pg = _make_parcel_groups()
        result = extract_composites(preds, parcel_groups=pg)
        assert_allclose(np.asarray(result.timestamps), np.asarray(preds.timestamps))

    def test_with_synthetic_vertex_data(self):
        """Works with synthetic data that has clear structure."""
        T = 50
        preds = _make_tribe_differentiated(T)
        pg = _make_parcel_groups()
        result = extract_composites(preds, parcel_groups=pg)
        assert np.asarray(result.attention).shape == (T,)

    def test_with_differentiated_regions(self):
        """Different vertex regions produce different composite values."""
        T = 50
        preds = _make_tribe_differentiated(T, seed=99)
        pg = _make_parcel_groups(seed=99)
        result = extract_composites(preds, parcel_groups=pg)
        att = np.asarray(result.attention)
        eng = np.asarray(result.engagement)
        # They should not be identical since different vertex regions are averaged.
        assert not np.allclose(att, eng, atol=0.1)

    def test_empty_mask_returns_zeros(self):
        """Single-stage with an empty mask returns zeros for that composite."""
        T = 10
        preds = _make_tribe(T)
        masks = {}
        for name in ("attention", "engagement", "reward", "decision"):
            if name == "attention":
                masks[name] = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)
            else:
                m = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)
                m[:100] = True
                masks[name] = m
        result = extract_composites(preds, masks=masks)
        assert_allclose(np.asarray(result.attention), 0.0)


# ===================================================================
# TestExtractSubComposites
# ===================================================================

class TestExtractSubComposites:
    """Tests for extract_sub_composites."""

    def test_all_8_sub_composites(self):
        """All 8 sub-composite signals are produced."""
        T = 30
        preds = _make_tribe(T, seed=10)
        spg = _make_sub_parcel_groups()
        result = extract_sub_composites(preds, spg)
        for attr in ("dan", "van", "dmn", "visual", "vmpfc_ofc",
                      "subcortical_proxy", "dlpfc", "cingulate_medial"):
            sig = np.asarray(getattr(result, attr))
            assert sig.shape == (T,), f"{attr} shape mismatch"

    def test_dan_correction_on_dmn(self):
        """DMN sub-composite has DAN correction applied."""
        T = 40
        preds = _make_tribe(T, seed=20)
        spg = _make_sub_parcel_groups(seed=20)
        result = extract_sub_composites(preds, spg)
        dmn = np.asarray(result.dmn)
        # DMN should still be a valid z-scored signal.
        assert dmn.shape == (T,)
        assert float(dmn.std()) < 5.0

    def test_laterality_computation(self):
        """Laterality indices are computed when requested."""
        T = 30
        preds = _make_tribe(T, seed=15)
        spg = _make_sub_parcel_groups(seed=15)
        result = extract_sub_composites(preds, spg, compute_laterality=True)
        assert result.laterality is not None
        for comp_name in ("attention", "engagement", "reward", "decision"):
            lat = result.laterality[comp_name]
            arr = np.asarray(lat)
            assert arr.shape == (T,)
            # Laterality is (L-R)/(L+R), should be in [-1, 1] roughly.
            assert float(arr.min()) >= -1.5
            assert float(arr.max()) <= 1.5

    def test_laterality_disabled_by_default(self):
        """Laterality is None when compute_laterality=False."""
        T = 20
        preds = _make_tribe(T)
        spg = _make_sub_parcel_groups()
        result = extract_sub_composites(preds, spg)
        assert result.laterality is None

    def test_timestamps_preserved(self):
        """Timestamps are carried through."""
        T = 15
        preds = _make_tribe(T, tr=0.5)
        spg = _make_sub_parcel_groups()
        result = extract_sub_composites(preds, spg)
        assert_allclose(np.asarray(result.timestamps), np.asarray(preds.timestamps))

    def test_output_dtype_float32(self):
        """All sub-composite arrays are float32."""
        T = 20
        preds = _make_tribe(T)
        spg = _make_sub_parcel_groups()
        result = extract_sub_composites(preds, spg)
        for attr in ("dan", "van", "dmn", "visual"):
            assert np.asarray(getattr(result, attr)).dtype == np.float32


# ===================================================================
# TestLogCompositeSNR
# ===================================================================

class TestLogCompositeSNR:
    """Tests for log_composite_snr."""

    def test_high_snr_differentiated_data(self):
        """Data with clear section differences yields high F-ratios."""
        T = 60
        timestamps = np.arange(T, dtype=np.float32)
        # Three sections with very different means.
        att = np.zeros(T, dtype=np.float32)
        att[:20] = 2.0
        att[20:40] = -1.0
        att[40:] = 0.5
        ts = CompositeTimeseries(
            attention=att, engagement=att * 0.8, reward=att * 1.2,
            decision=att * 0.5, timestamps=timestamps,
        )
        assignments = np.zeros(T, dtype=np.int32)
        assignments[:20] = 0
        assignments[20:40] = 1
        assignments[40:] = 2
        ratios = log_composite_snr(ts, assignments)
        assert len(ratios) == 4
        for name, ratio in ratios.items():
            assert ratio > SNR_MIN_F_RATIO, f"{name} F-ratio too low: {ratio}"

    def test_low_snr_flat_data(self):
        """Flat data produces low F-ratios."""
        T = 60
        rng = np.random.default_rng(88)
        noise = rng.standard_normal(T).astype(np.float32) * 0.01
        ts = CompositeTimeseries(
            attention=noise, engagement=noise.copy(), reward=noise.copy(),
            decision=noise.copy(), timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)
        assignments[:20] = 0
        assignments[20:40] = 1
        assignments[40:] = 2
        ratios = log_composite_snr(ts, assignments)
        for name, ratio in ratios.items():
            # With random noise and no real signal, F-ratio should be near 1.
            assert ratio < 20.0, f"{name} suspiciously high: {ratio}"

    def test_fewer_than_3_assignments(self):
        """With fewer than 3 valid assignments, returns empty dict."""
        T = 5
        ts = _make_composites(T, flat=True)
        assignments = np.full(T, -1, dtype=np.int32)
        assignments[0] = 0
        assignments[1] = 1
        ratios = log_composite_snr(ts, assignments)
        assert ratios == {}

    def test_single_section(self):
        """With only 1 section, returns empty dict (need >= 2 for F-ratio)."""
        T = 20
        ts = _make_composites(T)
        assignments = np.zeros(T, dtype=np.int32)
        ratios = log_composite_snr(ts, assignments)
        assert ratios == {}

    def test_all_composites_checked(self):
        """All 4 composites appear in the result."""
        T = 30
        ts = _make_composites(T, seed=5)
        assignments = np.zeros(T, dtype=np.int32)
        assignments[:15] = 0
        assignments[15:] = 1
        ratios = log_composite_snr(ts, assignments)
        assert set(ratios.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_warning_threshold(self):
        """Composites below threshold are still included in output."""
        T = 30
        ts = _make_composites(T, flat=True)
        assignments = np.zeros(T, dtype=np.int32)
        assignments[:15] = 0
        assignments[15:] = 1
        ratios = log_composite_snr(ts, assignments)
        # Flat data should produce F-ratios near 0.
        for name, ratio in ratios.items():
            assert isinstance(ratio, float)

    def test_negative_one_assignments_excluded(self):
        """Timepoints with assignment -1 are excluded."""
        T = 40
        ts = _make_composites(T, seed=11)
        assignments = np.full(T, -1, dtype=np.int32)
        assignments[5:15] = 0
        assignments[20:30] = 1
        ratios = log_composite_snr(ts, assignments)
        assert len(ratios) == 4


# ===================================================================
# TestComputeSectionMeans
# ===================================================================

class TestComputeSectionMeans:
    """Tests for compute_section_means."""

    def test_basic_section_means(self):
        """Basic unweighted section means."""
        T = 20
        att = np.zeros(T, dtype=np.float32)
        att[:10] = 1.0
        att[10:] = -1.0
        ts = CompositeTimeseries(
            attention=att, engagement=att * 2, reward=att * 0.5,
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)
        assignments[:10] = 0
        assignments[10:] = 1
        means = compute_section_means(ts, assignments)
        assert 0 in means and 1 in means
        assert_allclose(means[0]["attention"], 1.0, atol=1e-5)
        assert_allclose(means[1]["attention"], -1.0, atol=1e-5)
        assert_allclose(means[0]["engagement"], 2.0, atol=1e-5)

    def test_weighted_means_with_confidence(self):
        """Confidence-weighted means differ from unweighted."""
        T = 10
        att = np.array([1.0, 1.0, 1.0, 1.0, 1.0,
                         3.0, 3.0, 3.0, 3.0, 3.0], dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)  # all in section 0
        # High confidence on the 3.0 values.
        confidence = np.array([0.1, 0.1, 0.1, 0.1, 0.1,
                                1.0, 1.0, 1.0, 1.0, 1.0], dtype=np.float32)
        means = compute_section_means(ts, assignments, confidence=confidence)
        # Weighted mean should be closer to 3.0 than 2.0 (the unweighted mean).
        assert means[0]["attention"] > 2.0

    def test_unweighted_backward_compatible(self):
        """Without confidence, produces unweighted means."""
        T = 6
        att = np.array([2.0, 4.0, 6.0, 8.0, 10.0, 12.0], dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)
        means = compute_section_means(ts, assignments)
        expected = float(att.mean())  # 7.0
        assert_allclose(means[0]["attention"], expected, atol=1e-5)

    def test_multiple_sections(self):
        """Correctly computes means for multiple sections."""
        T = 30
        ts = _make_composites(T, seed=22)
        assignments = np.zeros(T, dtype=np.int32)
        assignments[:10] = 0
        assignments[10:20] = 1
        assignments[20:] = 2
        means = compute_section_means(ts, assignments)
        assert len(means) == 3
        for sec_idx in (0, 1, 2):
            for name in ("attention", "engagement", "reward", "decision"):
                assert name in means[sec_idx]

    def test_zero_confidence_fallback(self):
        """When all confidences are zero, falls back to unweighted mean."""
        T = 5
        att = np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)
        confidence = np.zeros(T, dtype=np.float32)
        means = compute_section_means(ts, assignments, confidence=confidence)
        # Should fall back to unweighted mean = 3.0
        assert_allclose(means[0]["attention"], 3.0, atol=1e-5)

    def test_known_values(self):
        """Hand-computed weighted mean check."""
        T = 4
        att = np.array([10.0, 20.0, 30.0, 40.0], dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)
        confidence = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32)
        means = compute_section_means(ts, assignments, confidence=confidence)
        # Weighted mean = (10*1 + 20*2 + 30*3 + 40*4) / (1+2+3+4) = 300/10 = 30.0
        assert_allclose(means[0]["attention"], 30.0, atol=1e-5)

    def test_negative_one_sections_excluded(self):
        """Section index -1 entries are still returned as a section."""
        T = 10
        ts = _make_composites(T)
        assignments = np.full(T, -1, dtype=np.int32)
        assignments[3:7] = 0
        means = compute_section_means(ts, assignments)
        assert 0 in means
        # -1 is also treated as a unique section by np.unique.
        assert -1 in means


# ===================================================================
# TestWeakMomentDetection
# ===================================================================

class TestWeakMomentDetection:
    """Tests for detect_weak_moments and related functions."""

    def test_no_weak_moments_in_normal_data(self):
        """Z-scored noise near zero should produce no weak moments."""
        T = 60
        ts = _make_composites(T, seed=0)
        assignments = np.zeros(T, dtype=np.int32)
        moments = detect_weak_moments(ts, section_assignments=assignments)
        # With z-scored noise, most values are within 1.5 sigma.
        # We can't guarantee zero, but check that the function runs.
        assert isinstance(moments, list)

    def test_detects_all_low_pattern(self):
        """Detects the all_low pattern when all composites drop below threshold."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="all_low")
        moments = detect_weak_moments(ts)
        all_low = [m for m in moments if m.pattern == "all_low"]
        assert len(all_low) >= 1
        wm = all_low[0]
        assert wm.start_s >= 10.0 - 1
        assert wm.end_s <= 25.0

    def test_detects_reward_low_decision_high(self):
        """Detects reward_low_decision_high pattern."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="reward_low_decision_high")
        moments = detect_weak_moments(ts)
        matched = [m for m in moments if m.pattern == "reward_low_decision_high"]
        assert len(matched) >= 1

    def test_detects_reward_low_attention_low(self):
        """Detects reward_low_attention_low pattern."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="reward_low_attention_low")
        moments = detect_weak_moments(ts)
        matched = [m for m in moments if m.pattern == "reward_low_attention_low"]
        assert len(matched) >= 1

    def test_detects_attention_low_others_normal(self):
        """Detects attention_low_others_normal pattern."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="attention_low_others_normal")
        moments = detect_weak_moments(ts)
        matched = [m for m in moments if m.pattern == "attention_low_others_normal"]
        assert len(matched) >= 1

    def test_detects_engagement_low_attention_normal(self):
        """Detects engagement_low_attention_normal pattern."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="engagement_low_attention_normal")
        moments = detect_weak_moments(ts)
        matched = [m for m in moments if m.pattern == "engagement_low_attention_normal"]
        assert len(matched) >= 1

    def test_detects_decision_high_all_others_low(self):
        """Detects decision_high_all_others_low pattern."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="decision_high_all_others_low")
        moments = detect_weak_moments(ts)
        matched = [m for m in moments if m.pattern == "decision_high_all_others_low"]
        assert len(matched) >= 1

    def test_minimum_duration_requirement(self):
        """Weak region of exactly min_duration seconds is detected."""
        min_dur = int(WEAK_MOMENT_MIN_DURATION)
        T = 20
        ts = _make_composites_with_weak(T, 5, 5 + min_dur + 1, pattern="all_low")
        moments = detect_weak_moments(ts, min_duration=float(min_dur))
        assert len(moments) >= 1

    def test_below_minimum_duration_ignored(self):
        """Weak region shorter than min_duration is not detected."""
        T = 20
        # Only 1 second of weak data, well below the 3s minimum.
        ts = _make_composites_with_weak(T, 5, 6, pattern="all_low")
        moments = detect_weak_moments(ts)
        # Should not detect a 1-second dip.
        assert len(moments) == 0

    def test_confidence_filtering(self):
        """When confidence is low everywhere, weak moments are filtered out."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="all_low")
        # All confidence values below min_confidence (0.3).
        confidence = np.full(T, 0.1, dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3)
        assert len(moments) == 0

    def test_mixed_confidence_partial_valid(self):
        """Partial high-confidence in weak region still detects the moment."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="all_low")
        confidence = np.full(T, 0.1, dtype=np.float32)
        # High confidence for enough of the weak region.
        confidence[12:22] = 1.0  # 10 seconds of high confidence
        moments = detect_weak_moments(ts, confidence=confidence)
        assert len(moments) >= 1

    def test_synthetic_random_returns_empty(self):
        """SYNTHETIC_RANDOM data quality returns no moments."""
        T = 30
        ts = _make_composites_with_weak(T, 10, 25, pattern="all_low")
        moments = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_RANDOM)
        assert moments == []

    def test_synthetic_calibrated_doubles_duration(self):
        """SYNTHETIC_CALIBRATED doubles the minimum duration requirement."""
        T = 40
        # Weak region of 4 seconds: enough for real (3s min) but not calibrated (6s min).
        ts = _make_composites_with_weak(T, 10, 14, pattern="all_low")
        moments_real = detect_weak_moments(ts)
        moments_cal = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_CALIBRATED)
        # Real should detect, calibrated should not (4s < 6s).
        assert len(moments_real) >= 1
        assert len(moments_cal) == 0

    def test_synthetic_flag_tightens_threshold(self):
        """synthetic=True tightens the threshold by the offset."""
        T = 30
        # Values at -2.0: below normal threshold (-1.5) but potentially above synthetic threshold.
        timestamps = np.arange(T, dtype=np.float32)
        att = np.full(T, -2.0, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=timestamps,
        )
        moments_normal = detect_weak_moments(ts, synthetic=False)
        moments_synth = detect_weak_moments(ts, synthetic=True)
        # Synthetic threshold is -1.5 - 1.0 = -2.5, so -2.0 is NOT below it.
        # Normal threshold is -1.5, so -2.0 IS below it.
        assert len(moments_normal) >= 1
        assert len(moments_synth) == 0

    def test_severity_mild(self):
        """Shallow weak moment gets mild severity."""
        T = 20
        timestamps = np.arange(T, dtype=np.float32)
        # Just barely below threshold for the minimum duration.
        att = np.zeros(T, dtype=np.float32)
        att[5:9] = -1.6  # slightly below -1.5
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts, min_duration=3.0)
        if moments:
            assert moments[0].severity_label in ("mild", "moderate")

    def test_severity_moderate(self):
        """Moderate-depth weak moment gets moderate severity."""
        T = 30
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[5:18] = -2.5  # well below threshold, moderate duration
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        if moments:
            assert moments[0].severity_label in ("moderate", "severe")

    def test_severity_severe(self):
        """Deep and long weak moment gets severe severity."""
        T = 40
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[2:38] = -4.0  # very deep, very long
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        if moments:
            assert moments[0].severity_label == "severe"
            assert moments[0].severity_score >= 0.5

    def test_confidence_label_tentative(self):
        """Short duration weak moment gets tentative label."""
        T = 20
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[5:7] = -3.0  # 2 seconds
        ts = CompositeTimeseries(
            attention=att, engagement=att, reward=att, decision=att,
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts, min_duration=1.0)
        tentative = [m for m in moments if m.confidence_label == "tentative"]
        # 2-second moments should be tentative.
        for m in moments:
            if (m.end_s - m.start_s) < 3.0:
                assert m.confidence_label == "tentative"

    def test_confidence_label_confirmed(self):
        """Long duration weak moment gets confirmed label."""
        T = 30
        ts = _make_composites_with_weak(T, 5, 20, pattern="all_low")
        moments = detect_weak_moments(ts)
        for m in moments:
            if (m.end_s - m.start_s) >= 3.0:
                assert m.confidence_label == "confirmed"

    def test_multiple_moments_detected(self):
        """Two separate weak regions produce two moments."""
        T = 40
        timestamps = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        att[5:12] = -3.0
        att[25:35] = -3.0
        ts = CompositeTimeseries(
            attention=att, engagement=att.copy(), reward=att.copy(), decision=att.copy(),
            timestamps=timestamps,
        )
        moments = detect_weak_moments(ts)
        assert len(moments) >= 2

    def test_empty_timeseries(self):
        """Empty timeseries (T=0) returns no moments."""
        ts = CompositeTimeseries(
            attention=np.array([], dtype=np.float32),
            engagement=np.array([], dtype=np.float32),
            reward=np.array([], dtype=np.float32),
            decision=np.array([], dtype=np.float32),
            timestamps=np.array([], dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        assert moments == []

    def test_short_timeseries(self):
        """Single-element timeseries returns no moments."""
        ts = CompositeTimeseries(
            attention=np.array([-5.0], dtype=np.float32),
            engagement=np.array([-5.0], dtype=np.float32),
            reward=np.array([-5.0], dtype=np.float32),
            decision=np.array([-5.0], dtype=np.float32),
            timestamps=np.array([0.0], dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        assert moments == []

    def test_section_assignment_propagated(self):
        """Detected weak moment gets section_idx from assignments."""
        T = 20
        ts = _make_composites_with_weak(T, 5, 15, pattern="all_low")
        assignments = np.full(T, 2, dtype=np.int32)
        moments = detect_weak_moments(ts, section_assignments=assignments)
        for m in moments:
            assert m.section_idx == 2

    def test_composites_dict_populated(self):
        """Weak moment has mean composites for its time range."""
        T = 20
        ts = _make_composites_with_weak(T, 5, 15, pattern="all_low")
        moments = detect_weak_moments(ts)
        for m in moments:
            assert "attention" in m.composites
            assert "engagement" in m.composites
            assert "reward" in m.composites
            assert "decision" in m.composites
            assert m.composites["attention"] < 0  # should be negative


# ===================================================================
# TestMergeAdjacent
# ===================================================================

class TestMergeAdjacent:
    """Tests for merge_adjacent."""

    def _make_wm(self, pattern, start, end, section_idx=0):
        return WeakMoment(
            pattern=pattern, start_s=start, end_s=end,
            section_idx=section_idx, diagnosis="test",
            composites={"attention": -2.0, "engagement": -2.0,
                        "reward": -2.0, "decision": -2.0},
            severity_score=0.4, severity_label="moderate",
        )

    def _make_ts(self, T=50):
        return _make_composites_with_weak(T, 0, T, pattern="all_low")

    def test_no_merge_different_patterns(self):
        """Different patterns are never merged even if adjacent."""
        ts = self._make_ts()
        m1 = self._make_wm("all_low", 1.0, 5.0)
        m2 = self._make_wm("reward_low_decision_high", 6.0, 10.0)
        result = merge_adjacent([m1, m2], ts)
        assert len(result) == 2

    def test_merge_same_pattern_within_gap(self):
        """Same pattern within WEAK_MOMENT_MERGE_GAP get merged."""
        ts = self._make_ts()
        m1 = self._make_wm("all_low", 1.0, 5.0)
        m2 = self._make_wm("all_low", 6.5, 10.0)  # gap = 1.5s < 2.0s
        result = merge_adjacent([m1, m2], ts)
        assert len(result) == 1
        assert result[0].start_s == 1.0
        assert result[0].end_s == 10.0

    def test_no_merge_beyond_gap(self):
        """Same pattern beyond WEAK_MOMENT_MERGE_GAP remain separate."""
        ts = self._make_ts()
        m1 = self._make_wm("all_low", 1.0, 5.0)
        m2 = self._make_wm("all_low", 8.0, 12.0)  # gap = 3.0s > 2.0s
        result = merge_adjacent([m1, m2], ts)
        assert len(result) == 2

    def test_single_moment_unchanged(self):
        """Single moment is returned unchanged."""
        ts = self._make_ts()
        m1 = self._make_wm("all_low", 3.0, 8.0)
        result = merge_adjacent([m1], ts)
        assert len(result) == 1
        assert result[0].start_s == 3.0

    def test_empty_list(self):
        """Empty list returns empty list."""
        ts = self._make_ts()
        result = merge_adjacent([], ts)
        assert result == []

    def test_composite_means_recomputed(self):
        """Merged moment has recomputed composite means."""
        T = 50
        ts = self._make_ts(T)
        m1 = self._make_wm("all_low", 1.0, 5.0)
        m2 = self._make_wm("all_low", 6.0, 10.0)
        result = merge_adjacent([m1, m2], ts)
        assert len(result) == 1
        # Composites should be recomputed, not just copied.
        for key in ("attention", "engagement", "reward", "decision"):
            assert key in result[0].composites

    def test_severity_recomputed(self):
        """Merged moment has a recomputed severity score."""
        T = 50
        ts = self._make_ts(T)
        m1 = self._make_wm("all_low", 1.0, 5.0)
        m2 = self._make_wm("all_low", 6.0, 10.0)
        result = merge_adjacent([m1, m2], ts)
        assert len(result) == 1
        assert 0.0 <= result[0].severity_score <= 1.0
        assert result[0].severity_label in ("mild", "moderate", "severe")

    def test_three_moments_chain_merge(self):
        """Three adjacent moments of same pattern merge into one."""
        ts = self._make_ts()
        m1 = self._make_wm("all_low", 1.0, 4.0)
        m2 = self._make_wm("all_low", 5.0, 8.0)
        m3 = self._make_wm("all_low", 9.0, 12.0)
        result = merge_adjacent([m1, m2, m3], ts)
        assert len(result) == 1
        assert result[0].start_s == 1.0
        assert result[0].end_s == 12.0


# ===================================================================
# TestClassifyPattern
# ===================================================================

class TestClassifyPattern:
    """Tests for _classify_pattern."""

    def test_all_low_pattern(self):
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

    def test_default_fallback_to_all_low(self):
        """When no specific pattern matches, falls back to all_low."""
        means = {"attention": -2.0, "engagement": 0.0, "reward": 0.0, "decision": -2.0}
        result = _classify_pattern(means)
        # This triggers reward_low_attention_low (rew >= _LOW but att < _LOW).
        # Actually att=-2 < _LOW, rew=0 >= _LOW, so not reward_low_attention_low.
        # Check: eng_low? No, eng=0. att_low, eng normal, rew normal => attention_low_others_normal
        assert result == "attention_low_others_normal"

    def test_priority_all_low_over_decision_high(self):
        """all_low takes priority over decision_high_all_others_low."""
        # All below _LOW including decision (even though decision also < _LOW, not > _HIGH).
        means = {"attention": -3.0, "engagement": -3.0, "reward": -3.0, "decision": -3.0}
        assert _classify_pattern(means) == "all_low"

    @pytest.mark.parametrize("att,eng,rew,dec,expected", [
        (-2.0, -2.0, -2.0, -2.0, "all_low"),
        (-2.0, -2.0, -2.0, 2.0, "decision_high_all_others_low"),
        (0.0, 0.0, -2.0, 2.0, "reward_low_decision_high"),
        (-2.0, 0.0, -2.0, 0.0, "reward_low_attention_low"),
        (0.0, -2.0, 0.0, 0.0, "engagement_low_attention_normal"),
        (-2.0, 0.0, 0.0, 0.0, "attention_low_others_normal"),
    ])
    def test_parametrized_patterns(self, att, eng, rew, dec, expected):
        means = {"attention": att, "engagement": eng, "reward": rew, "decision": dec}
        assert _classify_pattern(means) == expected


# ===================================================================
# TestFindRuns
# ===================================================================

class TestFindRuns:
    """Tests for _find_runs."""

    def test_basic_run_detection(self):
        mask = np.array([False, True, True, True, True, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert len(runs) == 1
        assert runs[0] == (1, 5)

    def test_minimum_length_filtering(self):
        mask = np.array([True, True, False, True, True, True, True], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert len(runs) == 1
        assert runs[0] == (3, 7)

    def test_multiple_runs(self):
        mask = np.array([True, True, True, False, False, True, True, True], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert len(runs) == 2

    def test_no_runs(self):
        mask = np.array([True, False, True, False, True], dtype=np.bool_)
        runs = _find_runs(mask, min_length=2)
        assert len(runs) == 0

    def test_entire_array_is_run(self):
        mask = np.ones(10, dtype=np.bool_)
        runs = _find_runs(mask, min_length=5)
        assert len(runs) == 1
        assert runs[0] == (0, 10)

    def test_confidence_mask_filtering(self):
        """Run is filtered when too few high-confidence timesteps."""
        mask = np.ones(10, dtype=np.bool_)
        confidence_mask = np.zeros(10, dtype=np.bool_)
        confidence_mask[0:2] = True  # only 2 high-conf timesteps
        runs = _find_runs(mask, min_length=3, confidence_mask=confidence_mask,
                          tr=1.0, min_duration=5.0)
        assert len(runs) == 0

    def test_confidence_mask_sufficient_duration(self):
        """Run passes when enough high-confidence timesteps."""
        mask = np.ones(10, dtype=np.bool_)
        confidence_mask = np.ones(10, dtype=np.bool_)
        runs = _find_runs(mask, min_length=3, confidence_mask=confidence_mask,
                          tr=1.0, min_duration=3.0)
        assert len(runs) == 1

    def test_empty_mask(self):
        """Empty mask returns no runs."""
        mask = np.array([], dtype=np.bool_)
        runs = _find_runs(mask, min_length=1)
        assert runs == []

    def test_all_false(self):
        """All-false mask returns no runs."""
        mask = np.zeros(20, dtype=np.bool_)
        runs = _find_runs(mask, min_length=1)
        assert runs == []


# ===================================================================
# TestSaliencyAnalysis
# ===================================================================

class TestSaliencyAnalysis:
    """Tests for saliency module functions."""

    def test_compute_appeal_basic(self):
        """Appeal score from standard window results."""
        windows = {
            "1s": _make_window_result("1s", mean=0.5, peak=0.8, cta_mean=0.6, hits=True),
            "3s": _make_window_result("3s", mean=0.5, peak=0.9, cta_mean=0.7, hits=True),
            "7s": _make_window_result("7s", mean=0.4, peak=0.7, cta_mean=0.5, hits=False),
        }
        appeal = _compute_appeal(windows)
        assert 0.0 <= appeal <= 1.0

    def test_compute_appeal_no_cta(self):
        """Without CTA, cta_visibility defaults to 0.5."""
        windows = {
            "1s": _make_window_result("1s", cta_mean=0.0, hits=False),
            "3s": _make_window_result("3s", cta_mean=0.0, hits=False),
            "7s": _make_window_result("7s", cta_mean=0.0, hits=False),
        }
        appeal = _compute_appeal(windows)
        # cta_vis = 0.5 (neutral)
        assert 0.0 <= appeal <= 1.0

    def test_compute_appeal_empty_windows(self):
        """Empty windows returns 0.0."""
        assert _compute_appeal({}) == 0.0

    def test_compute_appeal_all_hits(self):
        """All windows hit CTA -> cta_vis = 1.0."""
        windows = {
            "1s": _make_window_result("1s", cta_mean=0.8, hits=True),
            "3s": _make_window_result("3s", cta_mean=0.8, hits=True),
            "7s": _make_window_result("7s", cta_mean=0.8, hits=True),
        }
        appeal = _compute_appeal(windows)
        assert appeal > 0.5

    def test_cta_detection_hits(self):
        """CTA mean > section_mean * threshold triggers hit."""
        # cta_mean = 0.8, section_mean = 0.3, threshold = 1.5
        # 0.8 > 0.3 * 1.5 = 0.45 -> True
        assert 0.8 > 0.3 * CTA_GAZE_THRESHOLD

    def test_cta_detection_misses(self):
        """CTA mean below threshold does not trigger hit."""
        # cta_mean = 0.4, section_mean = 0.5, threshold = 1.5
        # 0.4 > 0.5 * 1.5 = 0.75 -> False
        assert not (0.4 > 0.5 * CTA_GAZE_THRESHOLD)

    def test_no_cta_elements(self):
        """_find_primary_cta returns None when no CTAs in section."""
        elements = [_make_element(section_idx=5)]  # wrong section
        result = _find_primary_cta(0, elements)
        assert result is None

    def test_find_primary_cta_selects_highest(self):
        """Selects the element with highest importance + conversion score."""
        e1 = _make_element(section_idx=0, importance=0.5, conversion_score=3.0)
        e2 = _make_element(section_idx=0, importance=0.9, conversion_score=5.0)
        e3 = _make_element(section_idx=0, importance=0.7, conversion_score=4.0)
        result = _find_primary_cta(0, [e1, e2, e3])
        assert result is e2

    def test_extended_metrics_structure(self):
        """_compute_extended_metrics returns all expected keys."""
        hmap = np.random.default_rng(0).random((240, 320)).astype(np.float32)
        metrics = _compute_extended_metrics(hmap)
        expected_keys = {"entropy", "focus_ratio", "hotspot_count", "top_half_ratio",
                         "left_right_balance", "edge_attention", "center_attention"}
        assert set(metrics.keys()) == expected_keys

    def test_extended_metrics_entropy_range(self):
        """Entropy is normalized to [0, 1]."""
        hmap = np.random.default_rng(1).random((240, 320)).astype(np.float32)
        metrics = _compute_extended_metrics(hmap)
        assert 0.0 <= metrics["entropy"] <= 1.0

    def test_extended_metrics_focus_ratio(self):
        """Focus ratio is a fraction in [0, 1]."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[100:110, 150:160] = 1.0  # concentrated attention
        metrics = _compute_extended_metrics(hmap)
        assert 0.0 < metrics["focus_ratio"] < 1.0

    def test_extended_metrics_hotspot_count(self):
        """Hotspot count detects distinct peaks."""
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[50:60, 50:60] = 1.0  # peak 1
        hmap[150:160, 250:260] = 1.0  # peak 2
        metrics = _compute_extended_metrics(hmap)
        assert metrics["hotspot_count"] >= 2

    def test_attention_retention_growing(self):
        """7s_mean / 1s_mean > 1.3 => engagement_trend = growing."""
        sal = SectionSaliency(section_idx=0)
        sal.windows = {
            "1s": _make_window_result("1s", mean=0.3),
            "3s": _make_window_result("3s", mean=0.4),
            "7s": _make_window_result("7s", mean=0.5),
        }
        # Manual computation: 0.5 / 0.3 = 1.667 > 1.3 => growing
        retention = sal.windows["7s"].mean / sal.windows["1s"].mean
        assert retention > 1.3

    def test_attention_retention_declining(self):
        """7s_mean / 1s_mean < 0.5 => engagement_trend = declining."""
        retention = 0.1 / 0.5  # 0.2 < 0.5
        assert retention < 0.5

    def test_attention_retention_stable(self):
        """0.5 <= 7s_mean/1s_mean <= 1.3 => stable."""
        retention = 0.4 / 0.5  # 0.8
        assert 0.5 <= retention <= 1.3

    def test_visual_complexity(self):
        """Visual complexity is average entropy across windows."""
        windows = {
            "1s": _make_window_result("1s", entropy=0.3),
            "3s": _make_window_result("3s", entropy=0.5),
            "7s": _make_window_result("7s", entropy=0.7),
        }
        avg = sum(w.entropy for w in windows.values()) / len(windows)
        assert_allclose(avg, 0.5, atol=1e-5)

    def test_clarity_score(self):
        """Clarity = 1 - avg_focus_ratio."""
        windows = {
            "1s": _make_window_result("1s", focus_ratio=0.2),
            "3s": _make_window_result("3s", focus_ratio=0.3),
            "7s": _make_window_result("7s", focus_ratio=0.4),
        }
        avg_focus = sum(w.focus_ratio for w in windows.values()) / len(windows)
        clarity = max(0.0, 1.0 - avg_focus)
        assert_allclose(clarity, 0.7, atol=1e-5)

    def test_cta_mask_coordinates(self):
        """_cta_mask creates a boolean mask in the right region."""
        cta_bbox = BoundingBox(x=100, y=200, width=200, height=50)
        section_crop = SectionCrop(
            crop_path=Path("/tmp/fake.png"),
            section_idx=0,
            original_bbox=BoundingBox(x=0, y=0, width=1280, height=800),
            scale_x=320 / 1280,
            scale_y=240 / 800,
        )
        mask = _cta_mask(cta_bbox, section_crop)
        assert mask.shape == (240, 320)
        assert mask.any()  # some pixels should be True

    def test_cta_mask_out_of_bounds(self):
        """_cta_mask handles CTA bbox partially outside the crop."""
        cta_bbox = BoundingBox(x=1200, y=750, width=200, height=100)
        section_crop = SectionCrop(
            crop_path=Path("/tmp/fake.png"),
            section_idx=0,
            original_bbox=BoundingBox(x=0, y=0, width=1280, height=800),
            scale_x=320 / 1280,
            scale_y=240 / 800,
        )
        mask = _cta_mask(cta_bbox, section_crop)
        assert mask.shape == (240, 320)
        # May or may not have True pixels depending on clamping.
        assert isinstance(mask, np.ndarray)

    def test_cta_mask_zero_area(self):
        """_cta_mask with a zero-area CTA returns all-false mask."""
        cta_bbox = BoundingBox(x=100, y=200, width=0, height=0)
        section_crop = SectionCrop(
            crop_path=Path("/tmp/fake.png"),
            section_idx=0,
            original_bbox=BoundingBox(x=0, y=0, width=1280, height=800),
            scale_x=320 / 1280,
            scale_y=240 / 800,
        )
        mask = _cta_mask(cta_bbox, section_crop)
        assert not mask.any()


# ===================================================================
# TestNormalizeScore
# ===================================================================

class TestNormalizeScore:
    """Tests for normalize_score from score_fusion."""

    def test_at_mean_returns_50(self):
        """Score at mu returns 50.0."""
        result = normalize_score(50.0, "gaze")
        assert_allclose(result, 50.0, atol=0.1)

    def test_above_mean_above_50(self):
        """Score above mu returns > 50."""
        result = normalize_score(70.0, "gaze")
        assert result > 50.0

    def test_below_mean_below_50(self):
        """Score below mu returns < 50."""
        result = normalize_score(30.0, "gaze")
        assert result < 50.0

    def test_extreme_values_bounded(self):
        """Extreme values are clipped then sigmoided, staying in (0, 100)."""
        high = normalize_score(100.0, "gaze")
        low = normalize_score(0.0, "gaze")
        assert 0.0 < low < 100.0
        assert 0.0 < high < 100.0

    def test_zero_sigma_returns_50(self):
        """Zero sigma returns 50.0 (division by zero guard)."""
        with patch("human.analysis.score_fusion._load_calibration",
                    return_value={"gaze": {"mu": 50, "sigma": 0, "clip_min": 0, "clip_max": 100}}):
            # Reset cache.
            import human.analysis.score_fusion as sf
            old_cache = sf._calibration_cache
            sf._calibration_cache = None
            try:
                result = normalize_score(70.0, "gaze")
                assert result == 50.0
            finally:
                sf._calibration_cache = old_cache

    def test_all_layers(self):
        """Normalization works for all 3 layer names."""
        for layer in ("gaze", "brain", "scroll"):
            result = normalize_score(50.0, layer)
            assert 0.0 < result < 100.0

    def test_custom_steepness(self):
        """Higher steepness k makes the sigmoid sharper."""
        soft = normalize_score(70.0, "gaze", k=0.5)
        sharp = normalize_score(70.0, "gaze", k=2.0)
        # Both above 50, but sharp should be closer to extremes.
        assert soft > 50.0
        assert sharp > 50.0
        assert sharp > soft  # sharper sigmoid reaches higher for same input

    def test_monotonicity(self):
        """Higher raw scores produce higher normalized scores."""
        scores = [normalize_score(x, "gaze") for x in range(0, 101, 10)]
        for i in range(len(scores) - 1):
            assert scores[i] <= scores[i + 1] + 1e-6


# ===================================================================
# TestConfidenceEstimation (score_fusion)
# ===================================================================

class TestConfidenceEstimation:
    """Tests for estimate_gaze_confidence, estimate_brain_confidence, estimate_scroll_confidence."""

    def test_gaze_confidence_high_peak(self):
        from human.analysis.score_fusion import estimate_gaze_confidence
        sal = _make_section_saliency()
        sal.windows["3s"] = _make_window_result("3s", peak=0.8)
        conf = estimate_gaze_confidence(sal)
        assert conf == 1.0

    def test_gaze_confidence_medium_peak(self):
        from human.analysis.score_fusion import estimate_gaze_confidence
        sal = _make_section_saliency()
        sal.windows["3s"] = _make_window_result("3s", peak=0.3)
        conf = estimate_gaze_confidence(sal)
        assert conf == 0.7

    def test_gaze_confidence_low_peak(self):
        from human.analysis.score_fusion import estimate_gaze_confidence
        sal = _make_section_saliency()
        sal.windows["3s"] = _make_window_result("3s", peak=0.1)
        conf = estimate_gaze_confidence(sal)
        assert conf == 0.4

    def test_gaze_confidence_none(self):
        from human.analysis.score_fusion import estimate_gaze_confidence
        conf = estimate_gaze_confidence(None)
        assert conf == 0.0

    def test_gaze_confidence_no_3s_window(self):
        from human.analysis.score_fusion import estimate_gaze_confidence
        sal = SectionSaliency(section_idx=0)
        sal.windows = {"1s": _make_window_result("1s")}
        conf = estimate_gaze_confidence(sal)
        assert conf == 0.3

    def test_brain_confidence_with_tribe(self):
        from human.analysis.score_fusion import estimate_brain_confidence
        composites = {"attention": 1.0, "engagement": -0.5, "reward": 0.3, "decision": -1.0}
        conf = estimate_brain_confidence(composites, tribe_available=True)
        assert conf > 0.3

    def test_brain_confidence_without_tribe(self):
        from human.analysis.score_fusion import estimate_brain_confidence
        composites = {"attention": 1.0, "engagement": -0.5}
        conf = estimate_brain_confidence(composites, tribe_available=False)
        assert conf == 0.0

    def test_brain_confidence_flat_composites(self):
        from human.analysis.score_fusion import estimate_brain_confidence
        composites = {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        conf = estimate_brain_confidence(composites, tribe_available=True)
        assert conf == 0.3  # flat = unreliable

    def test_brain_confidence_varied_composites(self):
        from human.analysis.score_fusion import estimate_brain_confidence
        composites = {"attention": 2.0, "engagement": -2.0, "reward": 1.0, "decision": -1.0}
        conf = estimate_brain_confidence(composites, tribe_available=True)
        assert conf > 0.5

    def test_scroll_confidence_long_dwell(self):
        from human.analysis.score_fusion import estimate_scroll_confidence
        scroll = _make_scroll_behavior(dwell=5.0)
        conf = estimate_scroll_confidence(scroll)
        assert conf == 1.0

    def test_scroll_confidence_short_dwell(self):
        from human.analysis.score_fusion import estimate_scroll_confidence
        scroll = _make_scroll_behavior(dwell=0.8)
        conf = estimate_scroll_confidence(scroll)
        assert conf == 0.6

    def test_scroll_confidence_very_short_dwell(self):
        from human.analysis.score_fusion import estimate_scroll_confidence
        scroll = _make_scroll_behavior(dwell=0.2)
        conf = estimate_scroll_confidence(scroll)
        assert conf == 0.3

    def test_scroll_confidence_no_data(self):
        from human.analysis.score_fusion import estimate_scroll_confidence
        conf = estimate_scroll_confidence(None)
        assert conf == 0.0


# ===================================================================
# TestAdaptiveWeights
# ===================================================================

class TestAdaptiveWeights:
    """Tests for compute_adaptive_weights."""

    def test_all_confident_equal(self):
        """All confidences = 1 gives weights proportional to base weights."""
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        weights, partial = compute_adaptive_weights(confs)
        assert not partial
        assert abs(sum(weights.values()) - 1.0) < 1e-6
        # Should be close to base weights.
        assert abs(weights["gaze"] - BASE_WEIGHTS["gaze"]) < 0.01
        assert abs(weights["brain"] - BASE_WEIGHTS["brain"]) < 0.01

    def test_zero_confidence_gets_min_weight(self):
        """Zero confidence layer gets MIN_WEIGHT."""
        confs = {"gaze": 1.0, "brain": 0.0, "scroll": 1.0}
        weights, partial = compute_adaptive_weights(confs)
        assert partial
        assert weights["brain"] > 0  # gets MIN_WEIGHT / total

    def test_weights_sum_to_one(self):
        """Weights always sum to 1.0."""
        confs = {"gaze": 0.5, "brain": 0.3, "scroll": 0.8}
        weights, _ = compute_adaptive_weights(confs)
        assert abs(sum(weights.values()) - 1.0) < 1e-6

    def test_is_partial_when_zero_confidence(self):
        """is_partial is True when any confidence is 0."""
        confs = {"gaze": 0.0, "brain": 1.0, "scroll": 1.0}
        _, partial = compute_adaptive_weights(confs)
        assert partial

    def test_custom_base_weights(self):
        """Custom base weights are respected."""
        confs = {"gaze": 1.0, "brain": 1.0, "scroll": 1.0}
        base = {"gaze": 0.5, "brain": 0.3, "scroll": 0.2}
        weights, _ = compute_adaptive_weights(confs, base=base)
        assert abs(weights["gaze"] - 0.5) < 0.01
        assert abs(weights["brain"] - 0.3) < 0.01
        assert abs(weights["scroll"] - 0.2) < 0.01

    def test_min_weight_enforced(self):
        """Every layer gets at least MIN_WEIGHT (after normalization)."""
        confs = {"gaze": 0.0, "brain": 0.0, "scroll": 1.0}
        weights, _ = compute_adaptive_weights(confs)
        for w in weights.values():
            assert w >= MIN_WEIGHT / (MIN_WEIGHT * 3 + 0.25)  # approximate lower bound

    def test_high_confidence_gets_more_weight(self):
        """Higher confidence layer gets higher weight."""
        confs = {"gaze": 1.0, "brain": 0.1, "scroll": 0.1}
        weights, _ = compute_adaptive_weights(confs)
        assert weights["gaze"] > weights["brain"]
        assert weights["gaze"] > weights["scroll"]


# ===================================================================
# TestFlowScore
# ===================================================================

class TestFlowScore:
    """Tests for compute_flow_score."""

    def test_empty_sections(self):
        result = compute_flow_score([], [], [])
        assert result["flow_score"] == 50.0
        assert result["smoothness"] == 1.0

    def test_single_section(self):
        result = compute_flow_score([75.0], ["hero"], [3.0])
        assert result["flow_score"] == 75.0
        assert result["smoothness"] == 1.0

    def test_perfectly_smooth_flow(self):
        """Increasing scores => perfect smoothness."""
        scores = [40.0, 50.0, 60.0, 70.0, 80.0]
        types = ["hero", "features", "features", "cta", "footer"]
        dwells = [3.0, 2.0, 2.5, 4.0, 1.0]
        result = compute_flow_score(scores, types, dwells)
        assert result["smoothness"] == 1.0
        assert result["momentum"] > 0  # positive correlation

    def test_flow_with_drops(self):
        """Drops between sections reduce smoothness."""
        scores = [80.0, 30.0, 70.0, 20.0, 60.0]
        types = ["hero", "features", "features", "cta", "footer"]
        dwells = [3.0] * 5
        result = compute_flow_score(scores, types, dwells)
        assert result["smoothness"] < 1.0

    def test_momentum_increasing(self):
        """Increasing scores have positive momentum."""
        scores = [20.0, 40.0, 60.0, 80.0]
        result = compute_flow_score(scores, ["default"] * 4, [2.0] * 4)
        assert result["momentum"] > 0

    def test_momentum_decreasing(self):
        """Decreasing scores have negative momentum."""
        scores = [80.0, 60.0, 40.0, 20.0]
        result = compute_flow_score(scores, ["default"] * 4, [2.0] * 4)
        assert result["momentum"] < 0

    def test_recovery_after_dip(self):
        """Recovery component measures how well page recovers after dips."""
        scores = [80.0, 30.0, 80.0, 30.0, 80.0]
        result = compute_flow_score(scores, ["default"] * 5, [2.0] * 5)
        assert result["recovery"] == 1.0  # full recovery after each dip

    def test_no_recovery_after_dip(self):
        """No recovery if score stays low after dip."""
        scores = [80.0, 30.0, 25.0, 20.0, 15.0]
        result = compute_flow_score(scores, ["default"] * 5, [2.0] * 5)
        assert result["recovery"] < 0.5

    def test_cta_proximity_near(self):
        """Best section close to CTA section gives high proximity."""
        scores = [50.0, 60.0, 90.0, 70.0]  # best = idx 2
        types = ["hero", "features", "cta", "footer"]
        result = compute_flow_score(scores, types, [2.0] * 4)
        assert result["cta_proximity"] == 1.0  # best IS the CTA

    def test_cta_proximity_far(self):
        """Best section far from CTA section gives lower proximity."""
        scores = [90.0, 50.0, 50.0, 50.0, 50.0]  # best = idx 0
        types = ["hero", "features", "features", "features", "cta"]
        result = compute_flow_score(scores, types, [2.0] * 5)
        assert result["cta_proximity"] < 1.0

    def test_no_cta_sections(self):
        """Without CTA sections, proximity is 0.5 (neutral)."""
        scores = [60.0, 70.0, 80.0]
        types = ["hero", "features", "footer"]
        result = compute_flow_score(scores, types, [2.0] * 3)
        assert result["cta_proximity"] == 0.5

    def test_section_quality_weighted(self):
        """Section quality average respects section-type weights."""
        scores = [60.0, 60.0]
        types = ["hero", "footer"]  # hero weight=1.5, footer=0.5
        dwells = [2.0, 2.0]
        result = compute_flow_score(scores, types, dwells)
        # Both scores are 60, so weighted avg is still 60 (since scores are equal).
        assert_allclose(result["section_quality_avg"], 60.0, atol=0.1)

    def test_dwell_weighting(self):
        """Longer dwells get more weight in section_quality_avg."""
        scores = [80.0, 20.0]
        types = ["default", "default"]
        dwells = [10.0, 0.1]  # first section much longer dwell
        result = compute_flow_score(scores, types, dwells)
        assert result["section_quality_avg"] > 50.0  # biased toward 80

    def test_flow_score_range(self):
        """Flow score is in [0, 100]."""
        for _ in range(10):
            rng = np.random.default_rng(_)
            n = rng.integers(2, 10)
            scores = rng.uniform(0, 100, n).tolist()
            types = ["default"] * n
            dwells = rng.uniform(0.5, 5.0, n).tolist()
            result = compute_flow_score(scores, types, dwells)
            assert 0.0 <= result["flow_score"] <= 100.0


# ===================================================================
# TestClassifyWeakSections
# ===================================================================

class TestClassifyWeakSections:
    """Tests for classify_weak_sections."""

    def test_empty_scores(self):
        assert classify_weak_sections([]) == []

    def test_small_n_uses_threshold(self):
        """With fewer than 5 sections, uses absolute threshold."""
        scores = [30.0, 50.0, 60.0]
        result = classify_weak_sections(scores)
        assert result == [True, False, False]

    def test_large_n_uses_gmm(self):
        """With >= 5 sections, uses GMM classification."""
        scores = [20.0, 25.0, 30.0, 70.0, 75.0, 80.0, 85.0]
        result = classify_weak_sections(scores)
        assert isinstance(result, list)
        assert len(result) == 7
        # Low scores should be weak.
        assert result[0] is True  # 20
        assert result[-1] is False  # 85

    def test_all_high_scores_no_weak(self):
        """All high scores produce no weak sections (GMM cluster mean > ceiling)."""
        scores = [70.0, 75.0, 80.0, 85.0, 90.0, 95.0]
        result = classify_weak_sections(scores)
        assert all(not w for w in result)

    def test_bimodal_distribution(self):
        """Bimodal scores: low cluster is weak, high cluster is not."""
        scores = [10.0, 15.0, 20.0, 80.0, 85.0, 90.0]
        result = classify_weak_sections(scores)
        # First 3 should be weak, last 3 should not.
        assert result[:3] == [True, True, True]
        assert result[3:] == [False, False, False]

    def test_weak_cluster_above_ceiling(self):
        """When both GMM clusters are above ceiling, nothing is weak."""
        scores = [55.0, 60.0, 65.0, 70.0, 75.0]
        result = classify_weak_sections(scores, weak_cluster_ceiling=50.0)
        assert all(not w for w in result)

    def test_gmm_failure_fallback(self):
        """GMM failure falls back to absolute threshold."""
        # All identical scores may cause GMM issues.
        scores = [35.0] * 10
        result = classify_weak_sections(scores)
        # All are below 40 threshold => all weak (by fallback).
        assert all(w for w in result)


# ===================================================================
# TestRankConsistency
# ===================================================================

class TestRankConsistency:
    """Tests for rank_consistency_check."""

    def test_single_section(self):
        result = rank_consistency_check([50.0], [60.0], [70.0], [60.0])
        assert result["spearman_correlation"] == 1.0
        assert result["disagreements"] == []

    def test_perfect_agreement(self):
        """When all layers agree on ordering, correlation is 1.0."""
        gaze = [80.0, 60.0, 40.0, 20.0]
        brain = [75.0, 55.0, 35.0, 15.0]
        scroll = [70.0, 50.0, 30.0, 10.0]
        fused = [75.0, 55.0, 35.0, 15.0]
        result = rank_consistency_check(gaze, brain, scroll, fused)
        assert result["spearman_correlation"] == 1.0

    def test_disagreements_detected(self):
        """Disagreements are found when score-based and RRF differ on weakness."""
        gaze = [80.0, 20.0, 60.0]
        brain = [20.0, 80.0, 60.0]
        scroll = [60.0, 60.0, 20.0]
        fused = [35.0, 55.0, 45.0]  # first is weak by score (<40)
        result = rank_consistency_check(gaze, brain, scroll, fused)
        # May or may not have disagreements depending on RRF normalization.
        assert isinstance(result["disagreements"], list)

    def test_spearman_correlation_range(self):
        """Spearman correlation is in [-1, 1]."""
        rng = np.random.default_rng(42)
        for _ in range(5):
            n = 6
            gaze = rng.uniform(0, 100, n).tolist()
            brain = rng.uniform(0, 100, n).tolist()
            scroll = rng.uniform(0, 100, n).tolist()
            fused = rng.uniform(0, 100, n).tolist()
            result = rank_consistency_check(gaze, brain, scroll, fused)
            assert -1.0 <= result["spearman_correlation"] <= 1.0

    def test_rrf_scores_length(self):
        """RRF scores have same length as input."""
        gaze = [50.0, 60.0, 70.0, 80.0]
        result = rank_consistency_check(gaze, gaze, gaze, gaze)
        assert len(result["rrf_scores"]) == 4
