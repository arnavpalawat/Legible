"""Tests for confidence-aware weak moment detection."""

from __future__ import annotations

import numpy as np
import pytest

from human.analysis.weak_moments import detect_weak_moments
from human.config import CompositeTimeseries


def _make_timeseries(
    T: int = 20,
    att_val: float = 0.0,
    eng_val: float = 0.0,
    rew_val: float = 0.0,
    dec_val: float = 0.0,
) -> CompositeTimeseries:
    """Helper: uniform-value timeseries."""
    return CompositeTimeseries(
        attention=np.full(T, att_val, dtype=np.float32),
        engagement=np.full(T, eng_val, dtype=np.float32),
        reward=np.full(T, rew_val, dtype=np.float32),
        decision=np.full(T, dec_val, dtype=np.float32),
        timestamps=np.arange(T, dtype=np.float32) + 5.0,
    )


class TestNoConfidenceBackwardCompat:
    """Without confidence parameter, detection matches current behavior exactly."""

    def test_basic_weak_moment_detected(self):
        """A long run of below-threshold values is detected."""
        # All composites at -2.0 for 10 seconds (below threshold of -1.0).
        ts = _make_timeseries(T=10, att_val=-2.0, eng_val=-2.0, rew_val=-2.0, dec_val=-2.0)
        moments = detect_weak_moments(ts, threshold=-1.0, min_duration=2.0)
        assert len(moments) >= 1

    def test_no_weak_moments_above_threshold(self):
        """All composites above threshold: no weak moments."""
        ts = _make_timeseries(T=10, att_val=0.5, eng_val=0.5, rew_val=0.5, dec_val=0.5)
        moments = detect_weak_moments(ts, threshold=-1.0, min_duration=2.0)
        assert len(moments) == 0

    def test_short_run_not_detected(self):
        """A run shorter than min_duration is not detected."""
        # Only 1 timestep below threshold (at 1s TR, that's 1s < 2s min_duration).
        att = np.zeros(10, dtype=np.float32)
        att[5] = -2.0
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(10, dtype=np.float32),
            reward=np.zeros(10, dtype=np.float32),
            decision=np.zeros(10, dtype=np.float32),
            timestamps=np.arange(10, dtype=np.float32) + 5.0,
        )
        moments = detect_weak_moments(ts, threshold=-1.0, min_duration=2.0)
        assert len(moments) == 0


class TestLowConfidenceRunRejected:
    """A below-threshold run where all timesteps have confidence < 0.3
    is not reported as a weak moment."""

    def test_all_low_confidence_rejected(self):
        ts = _make_timeseries(T=10, att_val=-2.0, eng_val=-2.0, rew_val=-2.0, dec_val=-2.0)
        # All confidence below the threshold.
        confidence = np.full(10, 0.1, dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3)
        assert len(moments) == 0


class TestMixedConfidenceRun:
    """A 5-second below-threshold run where only 1 second has high confidence
    is rejected (needs 2 seconds)."""

    def test_insufficient_high_confidence(self):
        # 5 timesteps below threshold, only 1 has high confidence.
        T = 5
        ts = _make_timeseries(T=T, att_val=-2.0, eng_val=-2.0, rew_val=-2.0, dec_val=-2.0)
        confidence = np.array([0.1, 0.1, 0.9, 0.1, 0.1], dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3, min_duration=2.0)
        assert len(moments) == 0

    def test_sufficient_high_confidence(self):
        """3 out of 5 timesteps with high confidence (3s >= 2s min_duration)."""
        T = 5
        ts = _make_timeseries(T=T, att_val=-2.0, eng_val=-2.0, rew_val=-2.0, dec_val=-2.0)
        confidence = np.array([0.9, 0.9, 0.9, 0.1, 0.1], dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3, min_duration=2.0)
        assert len(moments) >= 1


class TestHighConfidenceRunAccepted:
    """Normal weak moment detection works when confidence is high throughout."""

    def test_all_high_confidence(self):
        ts = _make_timeseries(T=10, att_val=-2.0, eng_val=-2.0, rew_val=-2.0, dec_val=-2.0)
        confidence = np.ones(10, dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.3)
        assert len(moments) >= 1


class TestPatternClassificationUnchanged:
    """Pattern classification is based on mean z-scores, not confidence."""

    def test_all_low_pattern(self):
        ts = _make_timeseries(T=10, att_val=-2.0, eng_val=-2.0, rew_val=-2.0, dec_val=-2.0)
        confidence = np.ones(10, dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence)
        assert len(moments) >= 1
        assert moments[0].pattern == "all_low"

    def test_decision_high_pattern(self):
        ts = _make_timeseries(T=10, att_val=-2.0, eng_val=-2.0, rew_val=-2.0, dec_val=1.5)  # above WEAK_MOMENT_HIGH_THRESHOLD (1.0, raised from 0.5 in #45)
        confidence = np.ones(10, dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence)
        assert len(moments) >= 1
        assert moments[0].pattern == "decision_high_all_others_low"
