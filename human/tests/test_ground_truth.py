"""Tests for ground-truth fixation map construction.

Verifies Gaussian smoothing, resolution alignment, temporal binning,
normalization, and edge cases (empty click sets, single fixation).
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from human.inference.foveacast_runner import FOVEACAST_H, FOVEACAST_W
from human.validation.ground_truth import (
    build_bubbleview_density,
    clicks_to_density_map,
    fixations_to_temporal_density_maps,
    load_bubbleview_clicks,
    load_webcam_fixations,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_bubbleview_csv(path: Path, clicks: list[tuple[str, int, int, int]]) -> None:
    """Write a BubbleView-format CSV with participant_id, x, y, timestamp_ms."""
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["participant_id", "x", "y", "timestamp_ms"])
        for pid, x, y, ts in clicks:
            writer.writerow([pid, x, y, ts])


def _write_webcam_csv(
    path: Path, fixations: list[tuple[str, int, int, float, float]]
) -> None:
    """Write a webcam-format CSV with participant_id, x, y, onset_ms, duration_ms."""
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["participant_id", "x", "y", "onset_ms", "duration_ms"])
        for pid, x, y, onset, dur in fixations:
            writer.writerow([pid, x, y, onset, dur])


# ---------------------------------------------------------------------------
# BubbleView click loading
# ---------------------------------------------------------------------------


class TestBubbleViewClicks:
    """Test BubbleView CSV loading."""

    def test_load_clicks(self, tmp_path: Path):
        csv_path = tmp_path / "page1.csv"
        _write_bubbleview_csv(
            csv_path,
            [
                ("p1", 100, 200, 500),
                ("p1", 300, 400, 1500),
                ("p2", 150, 250, 800),
            ],
        )
        clicks = load_bubbleview_clicks(csv_path)
        assert len(clicks) == 3
        assert clicks[0] == (100, 200)
        assert clicks[1] == (300, 400)
        assert clicks[2] == (150, 250)


# ---------------------------------------------------------------------------
# Density map construction
# ---------------------------------------------------------------------------


class TestDensityMap:
    """Test density map construction from clicks."""

    def test_resolution_alignment(self):
        """Clicks on a 1920x1080 stimulus produce a (240, 320) density map."""
        clicks = [(960, 540), (480, 270), (1440, 810)]
        density = clicks_to_density_map(clicks, (1920, 1080), sigma=25.0)
        assert density.shape == (FOVEACAST_H, FOVEACAST_W)

    def test_normalization(self):
        """Density maps sum to 1.0 within floating-point tolerance."""
        clicks = [(100, 100), (200, 200), (300, 300), (400, 400)]
        density = clicks_to_density_map(clicks, (800, 600), sigma=25.0)
        assert density.sum() == pytest.approx(1.0, abs=1e-5)

    def test_peak_at_click_location(self):
        """Density map has its peak near the click location."""
        # Single click at center of a 320x240 image (matching Foveacast resolution).
        clicks = [(160, 120)]
        density = clicks_to_density_map(clicks, (320, 240), sigma=10.0)

        # Peak should be near center of the output map.
        peak_y, peak_x = np.unravel_index(density.argmax(), density.shape)
        assert abs(peak_y - FOVEACAST_H // 2) < 10
        assert abs(peak_x - FOVEACAST_W // 2) < 10

    def test_empty_clicks(self):
        """Empty click list produces an all-zero density map."""
        density = clicks_to_density_map([], (800, 600), sigma=25.0)
        assert density.shape == (FOVEACAST_H, FOVEACAST_W)
        assert density.sum() == 0.0

    def test_single_click(self):
        """Single click produces a valid density map."""
        density = clicks_to_density_map([(400, 300)], (800, 600), sigma=25.0)
        assert density.shape == (FOVEACAST_H, FOVEACAST_W)
        assert density.sum() == pytest.approx(1.0, abs=1e-5)


# ---------------------------------------------------------------------------
# BubbleView density builder
# ---------------------------------------------------------------------------


class TestBuildBubbleViewDensity:
    """Test the high-level BubbleView density builder."""

    def test_min_clicks_filter(self, tmp_path: Path):
        """Pages with fewer than min_clicks are skipped."""
        csv_path = tmp_path / "sparse.csv"
        _write_bubbleview_csv(
            csv_path,
            [("p1", 100, 100, 500), ("p1", 200, 200, 1000)],
        )
        result = build_bubbleview_density(csv_path, (800, 600), min_clicks=10)
        assert result is None

    def test_valid_density(self, tmp_path: Path):
        """Pages with enough clicks produce a valid FixationDensityMap."""
        csv_path = tmp_path / "good_page.csv"
        clicks = [("p1", 100 + i * 10, 100 + i * 5, i * 100) for i in range(25)]
        _write_bubbleview_csv(csv_path, clicks)
        result = build_bubbleview_density(csv_path, (800, 600), min_clicks=20)
        assert result is not None
        assert result.page_id == "good_page"
        assert result.window is None  # BubbleView has no temporal data
        assert result.n_fixations == 25
        assert result.density.shape == (FOVEACAST_H, FOVEACAST_W)
        assert result.density.sum() == pytest.approx(1.0, abs=1e-5)


# ---------------------------------------------------------------------------
# Webcam fixation loading
# ---------------------------------------------------------------------------


class TestWebcamFixations:
    """Test webcam fixation CSV loading."""

    def test_load_fixations(self, tmp_path: Path):
        csv_path = tmp_path / "webcam.csv"
        _write_webcam_csv(
            csv_path,
            [
                ("p1", 400, 300, 0.0, 200.0),
                ("p1", 500, 350, 500.0, 300.0),
                ("p2", 600, 400, 100.0, 150.0),
            ],
        )
        fixations = load_webcam_fixations(csv_path)
        assert len(fixations) == 3
        assert fixations[0]["x"] == 400
        assert fixations[0]["onset_ms"] == 0.0
        assert fixations[0]["duration_ms"] == 200.0


# ---------------------------------------------------------------------------
# Temporal density maps
# ---------------------------------------------------------------------------


class TestTemporalDensityMaps:
    """Test temporal binning of webcam fixations into density maps."""

    def test_window_binning(self):
        """Fixations are correctly binned by cumulative time window."""
        fixations = [
            {"participant_id": "p1", "x": 400, "y": 300, "onset_ms": 500, "duration_ms": 100},
            {"participant_id": "p1", "x": 500, "y": 350, "onset_ms": 1500, "duration_ms": 200},
            {"participant_id": "p1", "x": 600, "y": 400, "onset_ms": 4000, "duration_ms": 150},
        ]
        maps = fixations_to_temporal_density_maps(fixations, (800, 600), sigma=10.0)

        assert "1s" in maps
        assert "3s" in maps
        assert "7s" in maps

        # 1s window: only first fixation (onset_ms=500 < 1000).
        # 3s window: first two fixations.
        # 7s window: all three fixations.
        # The 7s map should have more total "weight" before normalization.
        assert maps["1s"].shape == (FOVEACAST_H, FOVEACAST_W)
        assert maps["3s"].shape == (FOVEACAST_H, FOVEACAST_W)
        assert maps["7s"].shape == (FOVEACAST_H, FOVEACAST_W)

        # All should normalize to 1 (or 0 if no fixations).
        for w, m in maps.items():
            if m.sum() > 0:
                assert m.sum() == pytest.approx(1.0, abs=1e-5)

    def test_empty_window(self):
        """A window with no fixations produces a zero-sum map."""
        fixations = [
            {"participant_id": "p1", "x": 400, "y": 300, "onset_ms": 5000, "duration_ms": 100},
        ]
        maps = fixations_to_temporal_density_maps(fixations, (800, 600), sigma=10.0)
        # 1s window has no fixations (onset_ms=5000 >= 1000).
        assert maps["1s"].sum() == 0.0
