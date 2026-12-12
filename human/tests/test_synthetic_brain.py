"""Tests for synthetic brain composite generators.

Verifies saliency conditioning, temporal smoothness, z-scoring, and
shape correctness for both the saliency-conditioned and random fallback
generators.
"""

from __future__ import annotations

import numpy as np
import pytest

from human.analysis.synthetic_brain import (
    generate_random_fallback,
    generate_saliency_conditioned_composites,
)
from human.config import CompositeTimeseries


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_section(index: int, name: str, y: float, height: float):
    """Create a minimal Section for testing."""
    from human.capture.models import BoundingBox, Section
    return Section(
        name=name,
        bbox=BoundingBox(x=0, y=y, width=1280, height=height),
        index=index,
    )


def _make_saliency(section_idx: int, mean_sal: float):
    """Create a minimal SectionSaliency with a 3s window."""
    from human.analysis.saliency import SectionSaliency, WindowResult
    wr = WindowResult(
        window="3s",
        mean=mean_sal,
        peak=mean_sal + 0.1,
        cta_mean=0.0,
        gaze_hits_cta=False,
    )
    return SectionSaliency(
        section_idx=section_idx,
        appeal_score=mean_sal,
        clarity_score=0.5,
        attention_retention=0.5,
        engagement_trend="stable",
        visual_complexity=0.5,
        windows={"3s": wr},
    )


def _lag1_autocorrelation(arr: np.ndarray) -> float:
    """Compute lag-1 autocorrelation of a 1D array."""
    if len(arr) < 3:
        return 0.0
    x = arr - arr.mean()
    c0 = np.sum(x ** 2)
    if c0 < 1e-12:
        return 0.0
    c1 = np.sum(x[:-1] * x[1:])
    return float(c1 / c0)


# ---------------------------------------------------------------------------
# generate_saliency_conditioned_composites
# ---------------------------------------------------------------------------


class TestSaliencyConditionedComposites:
    """Tests for saliency-conditioned composite generation."""

    def test_output_shape(self):
        """Output arrays have shape (T,)."""
        T = 50
        sections = [_make_section(0, "hero", 0, 400)]
        sal = [_make_saliency(0, 0.8)]
        ts = generate_saliency_conditioned_composites(sal, sections, T, seed=42)

        assert isinstance(ts, CompositeTimeseries)
        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ts, name))
            assert arr.shape == (T,), f"{name} shape mismatch"
        assert np.asarray(ts.timestamps).shape == (T,)

    def test_z_scored_output(self):
        """Output composites have mean near 0 and std near 1."""
        T = 200
        sections = [_make_section(0, "hero", 0, 400), _make_section(1, "pricing", 400, 600)]
        sal = [_make_saliency(0, 0.9), _make_saliency(1, 0.3)]
        ts = generate_saliency_conditioned_composites(sal, sections, T, seed=42)

        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ts, name))
            assert abs(arr.mean()) < 0.3, f"{name} mean too far from 0"
            assert 0.3 < arr.std() < 2.0, f"{name} std out of range"

    def test_attention_correlates_with_saliency(self):
        """Attention composite should positively correlate with saliency input.

        We create sections with very different saliency values and check that
        attention is higher where saliency is high.
        """
        T = 100
        sections = [
            _make_section(0, "hero", 0, 400),
            _make_section(1, "boring", 400, 400),
        ]
        # High saliency for section 0, low for section 1.
        sal = [_make_saliency(0, 0.95), _make_saliency(1, 0.05)]
        ts = generate_saliency_conditioned_composites(sal, sections, T, seed=42)

        att = np.asarray(ts.attention)
        half = T // 2
        # Mean attention in first half (high saliency) should be higher than second half.
        mean_first = att[:half].mean()
        mean_second = att[half:].mean()
        assert mean_first > mean_second, (
            f"Expected higher attention in high-saliency half: {mean_first} vs {mean_second}"
        )

    def test_reward_uncorrelated_with_saliency(self):
        """Reward and decision should have near-zero correlation with saliency.

        Since reward has no saliency prior, the bias is 0 everywhere.
        """
        T = 200
        sections = [
            _make_section(0, "hero", 0, 400),
            _make_section(1, "boring", 400, 400),
        ]
        sal = [_make_saliency(0, 0.95), _make_saliency(1, 0.05)]

        # Run multiple seeds and check average correlation.
        correlations = []
        for seed in range(10):
            ts = generate_saliency_conditioned_composites(sal, sections, T, seed=seed)
            rew = np.asarray(ts.reward)
            half = T // 2
            diff = rew[:half].mean() - rew[half:].mean()
            correlations.append(abs(diff))

        mean_abs_diff = np.mean(correlations)
        # Should be small (not systematically biased).
        assert mean_abs_diff < 0.5, f"Reward too correlated with saliency: {mean_abs_diff}"

    def test_temporal_smoothness(self):
        """Output should have lag-1 autocorrelation > 0.5 (not i.i.d.)."""
        T = 100
        sections = [_make_section(0, "content", 0, 800)]
        sal = [_make_saliency(0, 0.5)]
        ts = generate_saliency_conditioned_composites(sal, sections, T, seed=42)

        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ts, name))
            ac = _lag1_autocorrelation(arr)
            assert ac > 0.5, f"{name} lag-1 autocorrelation too low: {ac}"

    def test_seed_reproducibility(self):
        """Same seed produces identical output."""
        T = 30
        sections = [_make_section(0, "hero", 0, 400)]
        sal = [_make_saliency(0, 0.7)]

        ts1 = generate_saliency_conditioned_composites(sal, sections, T, seed=99)
        ts2 = generate_saliency_conditioned_composites(sal, sections, T, seed=99)

        np.testing.assert_array_equal(
            np.asarray(ts1.attention), np.asarray(ts2.attention)
        )


# ---------------------------------------------------------------------------
# generate_random_fallback
# ---------------------------------------------------------------------------


class TestRandomFallback:
    """Tests for the random fallback generator."""

    def test_output_shape(self):
        T = 40
        ts = generate_random_fallback(T, seed=42)
        assert isinstance(ts, CompositeTimeseries)
        for name in ("attention", "engagement", "reward", "decision"):
            assert np.asarray(getattr(ts, name)).shape == (T,)

    def test_z_scored(self):
        T = 200
        ts = generate_random_fallback(T, seed=42)
        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ts, name))
            assert abs(arr.mean()) < 0.2
            assert 0.3 < arr.std() < 2.0

    def test_temporal_smoothness(self):
        """Random fallback should still have temporal smoothing (lag-1 ac > 0.3)."""
        T = 100
        ts = generate_random_fallback(T, seed=42)
        for name in ("attention", "engagement", "reward", "decision"):
            arr = np.asarray(getattr(ts, name))
            ac = _lag1_autocorrelation(arr)
            assert ac > 0.3, f"{name} lag-1 autocorrelation too low: {ac}"

    def test_seed_reproducibility(self):
        ts1 = generate_random_fallback(30, seed=42)
        ts2 = generate_random_fallback(30, seed=42)
        np.testing.assert_array_equal(
            np.asarray(ts1.attention), np.asarray(ts2.attention)
        )

    def test_different_seeds_differ(self):
        ts1 = generate_random_fallback(30, seed=1)
        ts2 = generate_random_fallback(30, seed=2)
        assert not np.array_equal(
            np.asarray(ts1.attention), np.asarray(ts2.attention)
        )
