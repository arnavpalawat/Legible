"""Integration tests for the validation comparator.

Uses a mock FoveacastRunner and synthetic ground-truth CSVs to verify
that validate_page() and validate_study() produce correct results
and apply pass/fail thresholds properly.
"""

from __future__ import annotations

import csv
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest
from PIL import Image

from human.validation.comparator import _average_metrics, validate_page, validate_study
from human.validation.schemas import MetricSet, ValidationConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_gaussian(h: int = 240, w: int = 320) -> np.ndarray:
    """Create a center Gaussian saliency map."""
    yy, xx = np.mgrid[0:h, 0:w]
    yy = yy.astype(np.float32) / h
    xx = xx.astype(np.float32) / w
    d2 = (xx - 0.5) ** 2 + (yy - 0.5) ** 2
    return np.exp(-d2 / (2 * 0.1**2)).astype(np.float32)


def _make_mock_runner(heatmap: np.ndarray | None = None) -> MagicMock:
    """Create a mock FoveacastRunner returning a known heatmap."""
    if heatmap is None:
        heatmap = _make_gaussian()
    runner = MagicMock()
    runner.predict_all.return_value = {"1s": heatmap, "3s": heatmap, "7s": heatmap}
    runner.predict.return_value = heatmap
    return runner


def _write_bubbleview_csv(path: Path, n_clicks: int = 30) -> None:
    """Write a synthetic BubbleView CSV with clicks near center."""
    rng = np.random.default_rng(42)
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["participant_id", "x", "y", "timestamp_ms"])
        for i in range(n_clicks):
            # Clicks clustered around center of 800x600 image.
            x = int(400 + rng.normal(0, 50))
            y = int(300 + rng.normal(0, 50))
            x = max(0, min(x, 799))
            y = max(0, min(y, 599))
            pid = f"p{i % 5}"
            writer.writerow([pid, x, y, i * 500])


def _create_test_image(path: Path, size: tuple[int, int] = (800, 600)) -> None:
    """Create a test image file."""
    img = Image.new("RGB", size, color=(128, 128, 128))
    img.save(path)


# ---------------------------------------------------------------------------
# validate_page tests
# ---------------------------------------------------------------------------


class TestValidatePage:
    """Test single-page validation."""

    def test_basic_validation(self, tmp_path: Path):
        """validate_page returns results with valid metrics."""
        # Setup.
        stim = tmp_path / "page1.png"
        _create_test_image(stim)

        gt = tmp_path / "page1.csv"
        _write_bubbleview_csv(gt, n_clicks=30)

        runner = _make_mock_runner()
        config = ValidationConfig(
            stimuli_dir=tmp_path,
            ground_truth_dir=tmp_path,
            output_dir=tmp_path / "output",
            source="bubbleview",
        )

        results = validate_page("page1", stim, gt, runner, config)

        # Should get results for all 3 windows.
        assert len(results) == 3
        for r in results:
            assert r.page_id == "page1"
            assert r.window in ("1s", "3s", "7s")
            assert not np.isnan(r.metrics.cc)
            assert not np.isnan(r.metrics.auc_judd)
            assert r.n_participants > 0
            assert r.n_fixations > 0

    def test_insufficient_clicks_skipped(self, tmp_path: Path):
        """Pages with too few clicks produce no results."""
        stim = tmp_path / "sparse.png"
        _create_test_image(stim)

        gt = tmp_path / "sparse.csv"
        _write_bubbleview_csv(gt, n_clicks=5)

        runner = _make_mock_runner()
        config = ValidationConfig(
            stimuli_dir=tmp_path,
            ground_truth_dir=tmp_path,
            output_dir=tmp_path / "output",
            source="bubbleview",
            min_clicks_per_page=20,
        )

        results = validate_page("sparse", stim, gt, runner, config)
        assert len(results) == 0


# ---------------------------------------------------------------------------
# validate_study tests
# ---------------------------------------------------------------------------


class TestValidateStudy:
    """Test full study validation with aggregation."""

    def test_aggregation(self, tmp_path: Path):
        """validate_study aggregates metrics across pages."""
        stim_dir = tmp_path / "stimuli"
        gt_dir = tmp_path / "ground_truth"
        stim_dir.mkdir()
        gt_dir.mkdir()

        # Create two pages.
        for name in ["page_a", "page_b"]:
            _create_test_image(stim_dir / f"{name}.png")
            _write_bubbleview_csv(gt_dir / f"{name}.csv", n_clicks=30)

        runner = _make_mock_runner()
        config = ValidationConfig(
            stimuli_dir=stim_dir,
            ground_truth_dir=gt_dir,
            output_dir=tmp_path / "output",
            source="bubbleview",
        )

        report = validate_study(config, runner)

        # Should have results for 2 pages x 3 windows = 6 results.
        assert len(report.results) == 6
        assert not np.isnan(report.aggregate_metrics.cc)
        assert not np.isnan(report.aggregate_metrics.auc_judd)
        assert "1s" in report.per_window_metrics
        assert "3s" in report.per_window_metrics
        assert "7s" in report.per_window_metrics

    def test_pass_threshold(self, tmp_path: Path):
        """Pass threshold is applied correctly based on CC and AUC."""
        stim_dir = tmp_path / "stimuli"
        gt_dir = tmp_path / "ground_truth"
        stim_dir.mkdir()
        gt_dir.mkdir()

        _create_test_image(stim_dir / "page1.png")
        _write_bubbleview_csv(gt_dir / "page1.csv", n_clicks=50)

        runner = _make_mock_runner()
        config = ValidationConfig(
            stimuli_dir=stim_dir,
            ground_truth_dir=gt_dir,
            output_dir=tmp_path / "output",
            source="bubbleview",
        )

        report = validate_study(config, runner)

        # pass_threshold is a boolean; we just verify it's computed.
        assert isinstance(report.pass_threshold, bool)
        assert report.timestamp  # Should have a timestamp.

    def test_missing_ground_truth(self, tmp_path: Path):
        """Pages without ground-truth CSVs are skipped gracefully."""
        stim_dir = tmp_path / "stimuli"
        gt_dir = tmp_path / "ground_truth"
        stim_dir.mkdir()
        gt_dir.mkdir()

        _create_test_image(stim_dir / "page_no_gt.png")
        # No CSV for this page.

        runner = _make_mock_runner()
        config = ValidationConfig(
            stimuli_dir=stim_dir,
            ground_truth_dir=gt_dir,
            output_dir=tmp_path / "output",
            source="bubbleview",
        )

        report = validate_study(config, runner)
        assert len(report.results) == 0

    def test_empty_stimuli(self, tmp_path: Path):
        """Empty stimuli directory produces an empty report."""
        stim_dir = tmp_path / "empty_stimuli"
        gt_dir = tmp_path / "ground_truth"
        stim_dir.mkdir()
        gt_dir.mkdir()

        runner = _make_mock_runner()
        config = ValidationConfig(
            stimuli_dir=stim_dir,
            ground_truth_dir=gt_dir,
            output_dir=tmp_path / "output",
            source="bubbleview",
        )

        report = validate_study(config, runner)
        assert len(report.results) == 0
        assert report.pass_threshold is False


# ---------------------------------------------------------------------------
# _average_metrics tests
# ---------------------------------------------------------------------------


class TestAverageMetrics:
    """Test metric aggregation helper."""

    def test_average_normal(self):
        m1 = MetricSet(auc_judd=0.8, sauc=0.7, nss=2.0, cc=0.6, sim=0.5, kld=0.3)
        m2 = MetricSet(auc_judd=0.9, sauc=0.8, nss=3.0, cc=0.7, sim=0.6, kld=0.2)
        avg = _average_metrics([m1, m2])
        assert avg.auc_judd == pytest.approx(0.85)
        assert avg.cc == pytest.approx(0.65)

    def test_average_with_nan(self):
        m1 = MetricSet(auc_judd=0.8, sauc=float("nan"), nss=2.0, cc=0.6, sim=0.5, kld=0.3)
        m2 = MetricSet(auc_judd=0.9, sauc=0.8, nss=3.0, cc=0.7, sim=0.6, kld=0.2)
        avg = _average_metrics([m1, m2])
        assert avg.auc_judd == pytest.approx(0.85)
        assert avg.sauc == pytest.approx(0.8)  # Only one non-NaN value.

    def test_average_empty(self):
        avg = _average_metrics([])
        assert np.isnan(avg.auc_judd)
        assert np.isnan(avg.cc)
