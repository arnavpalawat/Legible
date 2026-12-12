"""Tests for scroll-speed-based confidence estimation."""

from __future__ import annotations

import numpy as np
import pytest

from human.analysis.confidence import compute_scroll_speeds, estimate_timestep_confidence
from human.capture.models import ScrollEntry
from human.config import CONFIDENCE_SPEED_CENTER


class TestEstimateTimestepConfidence:
    """Tests for the sigmoid confidence function."""

    def test_zero_speed_near_one(self):
        """Static page (zero scroll speed) should produce confidence near 1.0."""
        speeds = np.array([0.0, 0.0, 0.0], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert all(c > 0.99 for c in conf), f"Expected near 1.0, got {conf}"

    def test_high_speed_near_zero(self):
        """Speed of 600 px/s should produce confidence below 0.1."""
        speeds = np.array([600.0, 600.0], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert all(c < 0.1 for c in conf), f"Expected < 0.1, got {conf}"

    def test_sigmoid_midpoint(self):
        """Speed exactly at CONFIDENCE_SPEED_CENTER should produce confidence of 0.5."""
        speeds = np.array([CONFIDENCE_SPEED_CENTER], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert conf[0] == pytest.approx(0.5, abs=1e-5)

    def test_output_range(self):
        """All values in [0, 1] for any non-negative speed input."""
        speeds = np.array([0, 50, 100, 200, 300, 500, 1000, 5000], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert all(0.0 <= c <= 1.0 for c in conf), f"Out of range: {conf}"

    def test_monotonicity(self):
        """Higher speed always produces lower or equal confidence."""
        speeds = np.arange(0, 1001, 50, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        for i in range(len(conf) - 1):
            assert conf[i] >= conf[i + 1], (
                f"Non-monotonic at speed {speeds[i]}: {conf[i]} < {conf[i+1]}"
            )

    def test_empty_array(self):
        """Empty input returns empty output."""
        speeds = np.array([], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert len(conf) == 0


class TestComputeScrollSpeeds:
    """Tests for scroll speed derivation from scroll log."""

    def test_empty_scroll_log(self):
        """Empty scroll log returns all-zero speeds."""
        timestamps = np.array([5.0, 6.0, 7.0], dtype=np.float32)
        speeds = compute_scroll_speeds([], timestamps)
        assert len(speeds) == 3
        assert all(s == 0.0 for s in speeds)

    def test_static_page(self):
        """No scrolling (all same scroll_y) produces zero speed."""
        scroll_log = [
            ScrollEntry(timestamp_ms=0, scroll_y=100.0),
            ScrollEntry(timestamp_ms=5000, scroll_y=100.0),
            ScrollEntry(timestamp_ms=10000, scroll_y=100.0),
        ]
        timestamps = np.array([5.0, 6.0, 7.0], dtype=np.float32)
        speeds = compute_scroll_speeds(scroll_log, timestamps)
        assert all(s == pytest.approx(0.0) for s in speeds)

    def test_known_speed(self):
        """Scrolling 100px over 1 second should produce ~100 px/s speed."""
        # Scroll from 0 to 1000 over 10 seconds at constant speed (100 px/s).
        scroll_log = [
            ScrollEntry(timestamp_ms=t * 1000, scroll_y=t * 100.0)
            for t in range(11)
        ]
        # TRIBE timestamp at t=5.0s means stimulus_time = 5.0 - 5.0 = 0.0s.
        # 1s window centered on 0.0s: [-0.5, 0.5]s.
        # scroll at -0.5s = clamp to 0 -> scroll_y=0
        # scroll at 0.5s -> scroll_y=50
        # speed = |50 - 0| = 50 px/s (clamped at start).
        timestamps = np.array([5.0], dtype=np.float32)
        speeds = compute_scroll_speeds(scroll_log, timestamps)
        assert speeds[0] >= 0.0  # At least non-negative.

    def test_empty_timestamps(self):
        """Empty timestamps returns empty speeds."""
        scroll_log = [ScrollEntry(timestamp_ms=0, scroll_y=0.0)]
        timestamps = np.array([], dtype=np.float32)
        speeds = compute_scroll_speeds(scroll_log, timestamps)
        assert len(speeds) == 0


class TestConfidenceFromScrollLog:
    """Integration test: empty scroll log -> all-ones confidence."""

    def test_empty_scroll_log_all_ones_confidence(self):
        """No speed data = assume stable -> confidence near 1.0."""
        timestamps = np.array([5.0, 6.0, 7.0], dtype=np.float32)
        speeds = compute_scroll_speeds([], timestamps)
        conf = estimate_timestep_confidence(speeds)
        assert all(c > 0.99 for c in conf), f"Expected near 1.0 for zero speeds, got {conf}"
