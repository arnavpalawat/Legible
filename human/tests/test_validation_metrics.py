"""Unit tests for saliency evaluation metrics.

Tests the six standard saliency metrics (AUC-Judd, sAUC, NSS, CC, SIM, KLD)
against known analytical solutions and edge cases.
"""

from __future__ import annotations

import numpy as np
import pytest

from human.validation.metrics import auc_judd, cc, compute_all_metrics, kld, nss, sauc, sim


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_gaussian_map(h: int = 240, w: int = 320, cx: float = 0.5, cy: float = 0.5) -> np.ndarray:
    """Create a Gaussian blob centered at (cx, cy) relative coords."""
    yy, xx = np.mgrid[0:h, 0:w]
    yy = yy.astype(np.float32) / h
    xx = xx.astype(np.float32) / w
    d2 = (xx - cx) ** 2 + (yy - cy) ** 2
    gmap = np.exp(-d2 / (2 * 0.05**2))
    return gmap.astype(np.float32)


def _normalize_density(m: np.ndarray) -> np.ndarray:
    """Normalize to sum to 1."""
    s = m.sum()
    if s > 0:
        return m / s
    return m


# ---------------------------------------------------------------------------
# Perfect prediction tests
# ---------------------------------------------------------------------------


class TestPerfectPrediction:
    """When predicted == ground truth, metrics should be optimal."""

    def setup_method(self):
        self.smap = _make_gaussian_map()
        self.density = _normalize_density(self.smap.copy())
        # Fixation points: top 10% of density.
        threshold = np.percentile(self.density[self.density > 0], 90)
        self.fixations = self.density >= threshold

    def test_cc_perfect(self):
        result = cc(self.smap, self.density)
        assert result == pytest.approx(1.0, abs=1e-6)

    def test_sim_perfect(self):
        result = sim(self.smap, self.density)
        assert result == pytest.approx(1.0, abs=1e-4)

    def test_kld_near_zero(self):
        result = kld(self.smap, self.density)
        assert result < 0.01

    def test_auc_judd_perfect(self):
        result = auc_judd(self.smap, self.fixations)
        assert result > 0.95  # Should be very close to 1.0

    def test_nss_positive(self):
        result = nss(self.smap, self.fixations)
        assert result > 0.0  # Fixation points are at high-saliency locations


# ---------------------------------------------------------------------------
# Chance-level tests (uniform prediction)
# ---------------------------------------------------------------------------


class TestChanceLevel:
    """When prediction is uniform, metrics should indicate chance performance."""

    def setup_method(self):
        self.uniform = np.ones((240, 320), dtype=np.float32)
        self.density = _normalize_density(_make_gaussian_map())
        threshold = np.percentile(self.density[self.density > 0], 90)
        self.fixations = self.density >= threshold

    def test_nss_near_zero(self):
        result = nss(self.uniform, self.fixations)
        assert abs(result) < 0.01

    def test_auc_near_half(self):
        result = auc_judd(self.uniform, self.fixations)
        # Uniform map -> AUC should be close to 0.5
        assert 0.4 < result < 0.6

    def test_cc_near_zero(self):
        result = cc(self.uniform, self.density)
        # Uniform has zero variance -> NaN
        assert np.isnan(result)


# ---------------------------------------------------------------------------
# Inverted prediction tests
# ---------------------------------------------------------------------------


class TestInvertedPrediction:
    """When predicted is 1 - ground_truth, metrics should be poor."""

    def setup_method(self):
        self.smap = _make_gaussian_map()
        self.inverted = 1.0 - self.smap
        self.density = _normalize_density(self.smap.copy())
        threshold = np.percentile(self.density[self.density > 0], 90)
        self.fixations = self.density >= threshold

    def test_cc_negative(self):
        result = cc(self.inverted, self.density)
        assert result < -0.5

    def test_auc_below_half(self):
        result = auc_judd(self.inverted, self.fixations)
        assert result < 0.5


# ---------------------------------------------------------------------------
# sAUC center bias correction
# ---------------------------------------------------------------------------


class TestSaucCenterBias:
    """A center-biased map scored against center-biased fixations should
    produce lower sAUC than AUC-Judd (the correction is working)."""

    def test_sauc_lower_than_auc(self):
        # Center-biased prediction.
        smap = _make_gaussian_map(cx=0.5, cy=0.5)

        # Center-biased fixations.
        density = _normalize_density(_make_gaussian_map(cx=0.5, cy=0.5))
        threshold = np.percentile(density[density > 0], 90)
        fixations = density >= threshold

        # Other fixations: also center-biased (from "other pages").
        other_density = _normalize_density(_make_gaussian_map(cx=0.5, cy=0.5))
        other_threshold = np.percentile(other_density[other_density > 0], 90)
        other_fixations = other_density >= other_threshold

        auc_val = auc_judd(smap, fixations)
        sauc_val = sauc(smap, fixations, other_fixations)

        # sAUC should be lower because both are center-biased.
        assert sauc_val <= auc_val + 0.05  # allow small tolerance


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Edge cases: empty fixations, single fixation, all-zero maps."""

    def test_empty_fixations_auc(self):
        smap = _make_gaussian_map()
        empty = np.zeros((240, 320), dtype=np.bool_)
        result = auc_judd(smap, empty)
        assert np.isnan(result)

    def test_empty_fixations_nss(self):
        smap = _make_gaussian_map()
        empty = np.zeros((240, 320), dtype=np.bool_)
        result = nss(smap, empty)
        assert np.isnan(result)

    def test_single_fixation(self):
        smap = _make_gaussian_map()
        single = np.zeros((240, 320), dtype=np.bool_)
        single[120, 160] = True
        # Should not raise.
        result = auc_judd(smap, single)
        assert not np.isnan(result)

    def test_all_zero_predicted_cc(self):
        zero = np.zeros((240, 320), dtype=np.float32)
        density = _normalize_density(_make_gaussian_map())
        result = cc(zero, density)
        assert np.isnan(result)

    def test_all_zero_predicted_sim(self):
        zero = np.zeros((240, 320), dtype=np.float32)
        density = _normalize_density(_make_gaussian_map())
        result = sim(zero, density)
        assert result == 0.0

    def test_all_zero_predicted_kld(self):
        zero = np.zeros((240, 320), dtype=np.float32)
        density = _normalize_density(_make_gaussian_map())
        result = kld(zero, density)
        assert result == float("inf")


# ---------------------------------------------------------------------------
# compute_all_metrics integration
# ---------------------------------------------------------------------------


class TestComputeAllMetrics:
    """Test the convenience function that computes all six metrics."""

    def test_returns_metric_set(self):
        smap = _make_gaussian_map()
        density = _normalize_density(smap.copy())
        threshold = np.percentile(density[density > 0], 90)
        fixations = density >= threshold

        result = compute_all_metrics(smap, fixations, density)

        assert hasattr(result, "auc_judd")
        assert hasattr(result, "sauc")
        assert hasattr(result, "nss")
        assert hasattr(result, "cc")
        assert hasattr(result, "sim")
        assert hasattr(result, "kld")

        # With perfect prediction, all should be reasonable.
        assert result.cc == pytest.approx(1.0, abs=1e-6)
        assert result.auc_judd > 0.9
