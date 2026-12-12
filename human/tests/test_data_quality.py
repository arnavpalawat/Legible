"""Tests for data quality tracking, weighted scoring, and confidence propagation."""

from __future__ import annotations

import pytest

from human.analysis.data_quality import build_quality_meta, compute_weighted_overall
from human.config import DataQuality, DataQualityInfo, QUALITY_WEIGHTS


# ---------------------------------------------------------------------------
# compute_weighted_overall
# ---------------------------------------------------------------------------


class TestComputeWeightedOverall:
    """Tests for quality-aware score reweighting."""

    def test_all_real_returns_standard_weighted(self):
        """With all-real quality, returns the standard 0.35/0.40/0.25 weighted average."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 70.0, 80.0, qi)
        expected = 0.35 * 60.0 + 0.40 * 70.0 + 0.25 * 80.0
        assert abs(result - expected) < 0.01

    def test_brain_scroll_synthetic_random_returns_gaze_only(self):
        """When brain and scroll are SYNTHETIC_RANDOM, overall = gaze_score."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.SYNTHETIC_RANDOM,
        )
        result = compute_weighted_overall(75.0, 50.0, 50.0, qi)
        assert abs(result - 75.0) < 0.01

    def test_brain_synthetic_calibrated_contributes_at_reduced_weight(self):
        """With brain=SYNTHETIC_CALIBRATED, brain contributes at 0.3 weight."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        result = compute_weighted_overall(60.0, 80.0, 70.0, qi)
        # Effective weights: gaze=0.35*1.0=0.35, brain=0.40*0.3=0.12, scroll=0.25*1.0=0.25
        # Total = 0.72
        eff_gaze = 0.35 / 0.72
        eff_brain = 0.12 / 0.72
        eff_scroll = 0.25 / 0.72
        expected = eff_gaze * 60.0 + eff_brain * 80.0 + eff_scroll * 70.0
        assert abs(result - expected) < 0.01

    def test_all_missing_returns_50(self):
        """When all layers are MISSING, return neutral 50.0."""
        qi = DataQualityInfo()  # defaults to all MISSING
        result = compute_weighted_overall(90.0, 90.0, 90.0, qi)
        assert result == 50.0

    def test_all_synthetic_random_returns_50(self):
        """When all layers are SYNTHETIC_RANDOM, weights are all zero -> 50.0."""
        qi = DataQualityInfo(
            gaze=DataQuality.SYNTHETIC_RANDOM,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.SYNTHETIC_RANDOM,
        )
        result = compute_weighted_overall(90.0, 90.0, 90.0, qi)
        assert result == 50.0

    def test_mixed_quality_scenario(self):
        """Real gaze + calibrated brain + missing scroll."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.MISSING,
        )
        result = compute_weighted_overall(80.0, 60.0, 50.0, qi)
        # Effective: gaze=0.35, brain=0.12, scroll=0.0, total=0.47
        expected = (0.35 / 0.47) * 80.0 + (0.12 / 0.47) * 60.0
        assert abs(result - expected) < 0.01


# ---------------------------------------------------------------------------
# build_quality_meta
# ---------------------------------------------------------------------------


class TestBuildQualityMeta:
    """Tests for JSON metadata output."""

    def test_structure(self):
        """Output has data_quality and confidence sub-dicts."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_RANDOM,
            scroll=DataQuality.SYNTHETIC_RANDOM,
        )
        meta = build_quality_meta(qi)
        assert "data_quality" in meta
        assert "confidence" in meta

    def test_data_quality_values(self):
        """data_quality dict contains string enum values."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.MISSING,
        )
        meta = build_quality_meta(qi)
        dq = meta["data_quality"]
        assert dq["gaze"] == "real_model"
        assert dq["brain"] == "synthetic_calibrated"
        assert dq["scroll"] == "missing"

    def test_confidence_values_all_real(self):
        """When all real, confidence scores are all 1.0."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.REAL_MODEL,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        conf = meta["confidence"]
        assert conf["gaze_score"] == 1.0
        assert conf["brain_score"] == 1.0
        assert conf["scroll_score"] == 1.0

    def test_confidence_overall_zero_when_all_missing(self):
        """When all missing, overall confidence is 0."""
        qi = DataQualityInfo()
        meta = build_quality_meta(qi)
        assert meta["confidence"]["overall_score"] == 0.0

    def test_weights_sum_to_one_when_nonzero(self):
        """Normalized weights should sum to approximately 1.0."""
        qi = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=DataQuality.SYNTHETIC_CALIBRATED,
            scroll=DataQuality.REAL_MODEL,
        )
        meta = build_quality_meta(qi)
        conf = meta["confidence"]
        total = conf["gaze_weight"] + conf["brain_weight"] + conf["scroll_weight"]
        assert abs(total - 1.0) < 0.01


# ---------------------------------------------------------------------------
# DataQualityInfo defaults
# ---------------------------------------------------------------------------


class TestDataQualityInfo:
    """Tests for the DataQualityInfo dataclass."""

    def test_defaults_to_missing(self):
        qi = DataQualityInfo()
        assert qi.gaze == DataQuality.MISSING
        assert qi.brain == DataQuality.MISSING
        assert qi.scroll == DataQuality.MISSING

    def test_quality_weights_coverage(self):
        """QUALITY_WEIGHTS has an entry for every DataQuality value."""
        for dq in DataQuality:
            assert dq in QUALITY_WEIGHTS
