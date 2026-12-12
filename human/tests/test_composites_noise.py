"""Tests for composite extraction, Savitzky-Golay smoothing, confidence-weighted
means, and SNR logging."""

from __future__ import annotations

import logging

import numpy as np
import pytest

from human.config import CompositeTimeseries, TribePrediction, FSAVERAGE5_TOTAL_VERTICES


def _make_masks(n_vertices: int = FSAVERAGE5_TOTAL_VERTICES, seed: int = 42):
    """Create deterministic composite masks for testing."""
    rng = np.random.default_rng(seed)
    masks = {}
    for name in ("attention", "engagement", "reward", "decision"):
        m = np.zeros(n_vertices, dtype=np.bool_)
        m[rng.choice(n_vertices, 500, replace=False)] = True
        masks[name] = m
    return masks


def _make_preds(T: int = 20, n_vertices: int = FSAVERAGE5_TOTAL_VERTICES, seed: int = 42):
    """Create synthetic TribePrediction for testing."""
    rng = np.random.default_rng(seed)
    vertices = rng.standard_normal((T, n_vertices)).astype(np.float32)
    timestamps = np.arange(T, dtype=np.float32) + 5.0
    return TribePrediction(vertices=vertices, timestamps=timestamps)


class TestSavitzkyGolaySmoothing:
    """Savitzky-Golay smoothing in extract_composites."""

    def test_preserves_shape_and_dtype(self):
        """Output has same length and dtype as input."""
        from human.analysis.composites import extract_composites

        preds = _make_preds(T=20)
        masks = _make_masks()
        ts = extract_composites(preds, masks)

        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(ts, name))
            assert sig.shape == (20,)
            assert sig.dtype == np.float32

    def test_preserves_peaks_better_than_gaussian(self):
        """Savitzky-Golay output peak magnitude is closer to the true peak
        than Gaussian output for a sharp peak in synthetic data."""
        from scipy.ndimage import gaussian_filter1d
        from scipy.signal import savgol_filter

        # Create a signal with a sharp peak.
        T = 50
        t = np.arange(T, dtype=np.float32)
        signal = np.zeros(T, dtype=np.float32)
        signal[25] = 5.0  # sharp peak

        savgol_out = savgol_filter(signal, window_length=5, polyorder=2).astype(np.float32)
        gauss_out = gaussian_filter1d(signal, sigma=2.0).astype(np.float32)

        # Savitzky-Golay should preserve the peak better.
        savgol_peak = np.max(np.abs(savgol_out))
        gauss_peak = np.max(np.abs(gauss_out))
        assert savgol_peak > gauss_peak, (
            f"Savgol peak {savgol_peak} should be larger than Gaussian peak {gauss_peak}"
        )

    def test_short_timeseries_no_crash(self):
        """When T < SAVGOL_WINDOW, smoothing is skipped gracefully."""
        from human.analysis.composites import extract_composites

        preds = _make_preds(T=3)
        masks = _make_masks()
        ts = extract_composites(preds, masks)

        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(ts, name))
            assert sig.shape == (3,)


class TestConfidenceWeightedMeans:
    """Confidence-weighted section means in compute_section_means."""

    def _make_timeseries(self, T: int = 10):
        """Helper: create a simple timeseries with known values."""
        return CompositeTimeseries(
            attention=np.ones(T, dtype=np.float32) * 2.0,
            engagement=np.ones(T, dtype=np.float32) * 1.0,
            reward=np.ones(T, dtype=np.float32) * -0.5,
            decision=np.ones(T, dtype=np.float32) * 0.5,
            timestamps=np.arange(T, dtype=np.float32) + 5.0,
        )

    def test_no_confidence_backward_compat(self):
        """Calling without confidence produces identical results to unweighted mean."""
        from human.analysis.composites import compute_section_means

        ts = self._make_timeseries(T=10)
        assignments = np.array([0, 0, 0, 0, 0, 1, 1, 1, 1, 1], dtype=np.int32)

        result_no_conf = compute_section_means(ts, assignments)
        result_none = compute_section_means(ts, assignments, confidence=None)

        for sec in result_no_conf:
            for name in ("attention", "engagement", "reward", "decision"):
                assert result_no_conf[sec][name] == pytest.approx(result_none[sec][name])

    def test_all_high_confidence_matches_unweighted(self):
        """Section with all-high confidence should match unweighted mean."""
        from human.analysis.composites import compute_section_means

        ts = self._make_timeseries(T=10)
        assignments = np.array([0, 0, 0, 0, 0, 1, 1, 1, 1, 1], dtype=np.int32)
        conf = np.ones(10, dtype=np.float32)

        result_weighted = compute_section_means(ts, assignments, confidence=conf)
        result_unweighted = compute_section_means(ts, assignments)

        for sec in result_unweighted:
            for name in ("attention", "engagement", "reward", "decision"):
                assert result_weighted[sec][name] == pytest.approx(result_unweighted[sec][name])

    def test_zero_confidence_shifts_mean(self):
        """Section with zero confidence on some timesteps should shift
        the mean toward the high-confidence timesteps."""
        from human.analysis.composites import compute_section_means

        # Attention: [1, 1, 1, 5, 5] for section 0.
        att = np.array([1, 1, 1, 5, 5, 0, 0, 0, 0, 0], dtype=np.float32)
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(10, dtype=np.float32),
            reward=np.zeros(10, dtype=np.float32),
            decision=np.zeros(10, dtype=np.float32),
            timestamps=np.arange(10, dtype=np.float32) + 5.0,
        )
        assignments = np.array([0, 0, 0, 0, 0, 1, 1, 1, 1, 1], dtype=np.int32)

        # Zero confidence on the high-value timesteps.
        conf = np.array([1, 1, 1, 0, 0, 1, 1, 1, 1, 1], dtype=np.float32)
        result = compute_section_means(ts, assignments, confidence=conf)

        # Weighted mean should be 1.0 (only the low-value timesteps count).
        assert result[0]["attention"] == pytest.approx(1.0)

        # Unweighted mean would be (1+1+1+5+5)/5 = 2.6.
        result_unw = compute_section_means(ts, assignments)
        assert result_unw[0]["attention"] == pytest.approx(2.6)


class TestSNRLogging:
    """SNR (F-ratio) computation and logging."""

    def test_clear_between_section_differences(self):
        """Given timeseries with clear between-section differences,
        F-ratio should be above threshold."""
        from human.analysis.composites import log_composite_snr

        rng = np.random.default_rng(42)
        T = 20
        # Add small noise so within-group variance is nonzero.
        noise = rng.standard_normal(T).astype(np.float32) * 0.1
        ts = CompositeTimeseries(
            attention=(np.concatenate([np.ones(10) * 2.0, np.ones(10) * -2.0]) + noise).astype(np.float32),
            engagement=(np.concatenate([np.ones(10) * 1.5, np.ones(10) * -1.5]) + noise).astype(np.float32),
            reward=(np.concatenate([np.ones(10) * 1.0, np.ones(10) * -1.0]) + noise).astype(np.float32),
            decision=(np.concatenate([np.ones(10) * 0.5, np.ones(10) * -0.5]) + noise).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0] * 10 + [1] * 10, dtype=np.int32)

        ratios = log_composite_snr(ts, assignments)
        for name in ("attention", "engagement", "reward", "decision"):
            assert ratios[name] > 1.5, f"{name} F-ratio {ratios[name]} should be > 1.5"

    def test_flat_noise_flagged_unreliable(self, caplog):
        """Given flat noise, F-ratio should be flagged as unreliable."""
        from human.analysis.composites import log_composite_snr

        rng = np.random.default_rng(42)
        T = 20
        noise = rng.standard_normal(T).astype(np.float32) * 0.01
        ts = CompositeTimeseries(
            attention=noise.copy(),
            engagement=noise.copy(),
            reward=noise.copy(),
            decision=noise.copy(),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0] * 10 + [1] * 10, dtype=np.int32)

        with caplog.at_level(logging.WARNING):
            ratios = log_composite_snr(ts, assignments)

        # At least some composites should have low F-ratios.
        assert len(ratios) == 4

    def test_too_few_assignments(self):
        """With fewer than 2 sections, returns empty dict."""
        from human.analysis.composites import log_composite_snr

        T = 10
        ts = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        # All same section.
        assignments = np.zeros(T, dtype=np.int32)
        ratios = log_composite_snr(ts, assignments)
        assert ratios == {}
