"""Tests for Foveacast saliency calibration module.

Covers all 7 test categories from the calibration plan:
1. Identity test
2. Monotonicity test
3. Range test
4. Platt reduces to temperature
5. Reliability diagram
6. fit_temperature
7. Integration (analyze_section with default params)
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from human.inference.calibration import (
    CalibrationParams,
    apply_platt,
    apply_temperature,
    calibrate_heatmap,
    fit_temperature,
    load_params,
    reliability_diagram,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _random_hmap(shape: tuple[int, int] = (240, 320), seed: int = 42) -> np.ndarray:
    """Return a random heatmap in (0, 1) with no exact 0s or 1s."""
    rng = np.random.default_rng(seed)
    return rng.uniform(0.05, 0.95, size=shape).astype(np.float32)


# ---------------------------------------------------------------------------
# 1. Identity test: T=1.0 returns input unchanged
# ---------------------------------------------------------------------------

class TestIdentity:
    def test_temperature_identity(self):
        hmap = _random_hmap()
        result = apply_temperature(hmap, T=1.0)
        np.testing.assert_allclose(result, hmap, atol=1e-5)

    def test_calibrate_heatmap_identity(self):
        hmap = _random_hmap()
        params = CalibrationParams(method="temperature", temperature=1.0)
        result = calibrate_heatmap(hmap, params)
        np.testing.assert_allclose(result, hmap, atol=1e-5)


# ---------------------------------------------------------------------------
# 2. Monotonicity test: ranking preserved
# ---------------------------------------------------------------------------

class TestMonotonicity:
    @pytest.mark.parametrize("T", [0.5, 1.0, 2.0, 5.0])
    def test_argmax_argmin_preserved_temperature(self, T: float):
        hmap = _random_hmap()
        result = apply_temperature(hmap, T)
        assert np.argmax(result) == np.argmax(hmap)
        assert np.argmin(result) == np.argmin(hmap)

    @pytest.mark.parametrize("a,b", [(0.5, 0.0), (2.0, 0.0), (1.0, 0.1)])
    def test_argmax_argmin_preserved_platt(self, a: float, b: float):
        hmap = _random_hmap()
        result = apply_platt(hmap, a, b)
        # Platt with b=0 is monotonic; b!=0 shifts but preserves order
        # since logit is monotonic and sigmoid is monotonic.
        assert np.argmax(result) == np.argmax(hmap)
        assert np.argmin(result) == np.argmin(hmap)


# ---------------------------------------------------------------------------
# 3. Range test: output stays in (0, 1)
# ---------------------------------------------------------------------------

class TestRange:
    @pytest.mark.parametrize("T", [0.5, 1.0, 2.0, 10.0])
    def test_temperature_range(self, T: float):
        hmap = _random_hmap()
        result = apply_temperature(hmap, T)
        assert result.min() > 0.0
        assert result.max() < 1.0

    def test_extreme_temperature_range_bounded(self):
        """Very small T can saturate float32 to 0/1, but values stay in [0, 1]."""
        hmap = _random_hmap()
        result = apply_temperature(hmap, T=0.1)
        assert result.min() >= 0.0
        assert result.max() <= 1.0

    def test_platt_range(self):
        hmap = _random_hmap()
        result = apply_platt(hmap, a=2.0, b=0.5)
        assert result.min() > 0.0
        assert result.max() < 1.0

    def test_extreme_values_clamped(self):
        """Input very close to 0 and 1 still produces valid output."""
        hmap = np.array([[1e-8, 0.5, 1.0 - 1e-8]], dtype=np.float32)
        result = apply_temperature(hmap, T=0.5)
        assert np.all(np.isfinite(result))
        assert result.min() >= 0.0
        assert result.max() <= 1.0

    def test_negative_temperature_raises(self):
        hmap = _random_hmap()
        with pytest.raises(ValueError, match="positive"):
            apply_temperature(hmap, T=-1.0)


# ---------------------------------------------------------------------------
# 4. Platt reduces to temperature
# ---------------------------------------------------------------------------

class TestPlattReducesToTemperature:
    @pytest.mark.parametrize("T", [0.5, 1.0, 2.0, 5.0])
    def test_equivalence(self, T: float):
        hmap = _random_hmap()
        temp_result = apply_temperature(hmap, T)
        platt_result = apply_platt(hmap, a=1.0 / T, b=0.0)
        np.testing.assert_allclose(platt_result, temp_result, atol=1e-5)


# ---------------------------------------------------------------------------
# 5. Reliability diagram: perfectly calibrated -> ECE near 0
# ---------------------------------------------------------------------------

class TestReliabilityDiagram:
    def test_perfect_calibration(self):
        """Perfectly calibrated predictions have ECE near 0."""
        rng = np.random.default_rng(123)
        n = 10000
        # Predicted probabilities spread across [0, 1]
        predicted = rng.uniform(0.0, 1.0, size=n).astype(np.float32)
        # Observed is drawn from Bernoulli(predicted) -- perfectly calibrated
        observed = (rng.random(n) < predicted).astype(np.float32)

        diag = reliability_diagram(predicted, observed, n_bins=15)
        assert diag["ece"] < 0.05  # should be very small with 10k samples

    def test_bin_counts_sum_to_n(self):
        n = 500
        predicted = np.linspace(0, 1, n).astype(np.float32)
        observed = np.ones(n, dtype=np.float32)
        diag = reliability_diagram(predicted, observed, n_bins=10)
        assert diag["bin_counts"].sum() == n

    def test_badly_calibrated_has_high_ece(self):
        """All-high predictions with all-low actuals -> high ECE."""
        predicted = np.full(1000, 0.9, dtype=np.float32)
        observed = np.zeros(1000, dtype=np.float32)
        diag = reliability_diagram(predicted, observed)
        assert diag["ece"] > 0.5


# ---------------------------------------------------------------------------
# 6. fit_temperature: recovers known T
# ---------------------------------------------------------------------------

class TestFitTemperature:
    def test_recovers_known_temperature(self):
        """Generate data with known T, verify fit_temperature recovers it."""
        rng = np.random.default_rng(99)
        n = 5000
        true_T = 2.0

        # Raw probabilities
        raw = rng.uniform(0.1, 0.9, size=n).astype(np.float32)
        # "Ground truth" is calibrated version of raw
        calibrated = apply_temperature(raw, true_T)
        observed = (rng.random(n) < calibrated).astype(np.float32)

        fitted_T = fit_temperature(raw, observed, t_min=0.5, t_max=5.0, n_steps=100)
        # Should be within 0.5 of true T (grid search with 100 steps)
        assert abs(fitted_T - true_T) < 0.5


# ---------------------------------------------------------------------------
# 7. Integration: analyze_section(calibrate=True) with defaults = calibrate=False
# ---------------------------------------------------------------------------

class TestIntegration:
    def test_default_calibration_is_identity(self):
        """With T=1.0 defaults, calibrate=True produces same output as False."""
        from PIL import Image

        from human.inference.foveacast_runner import FoveacastRunner

        runner = FoveacastRunner()
        img = Image.new("RGB", (320, 240), color=(128, 128, 128))

        # Mock the ONNX session to return a known heatmap
        fake_hmap = _random_hmap((240, 320), seed=7)
        fake_output = fake_hmap[np.newaxis, np.newaxis]  # (1, 1, H, W)

        mock_sess = MagicMock()
        mock_sess.run.return_value = (fake_output,)

        # Inject mock session for all windows
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = mock_sess

        result_uncalibrated = runner.predict(img, "3s", calibrate=False)
        result_calibrated = runner.predict(img, "3s", calibrate=True)

        np.testing.assert_allclose(result_calibrated, result_uncalibrated, atol=1e-5)

    def test_predict_all_calibrate_flag(self):
        """predict_all forwards calibrate flag correctly."""
        from PIL import Image

        from human.inference.foveacast_runner import FoveacastRunner

        runner = FoveacastRunner()
        img = Image.new("RGB", (320, 240), color=(128, 128, 128))

        fake_hmap = _random_hmap((240, 320), seed=11)
        fake_output = fake_hmap[np.newaxis, np.newaxis]

        mock_sess = MagicMock()
        mock_sess.run.return_value = (fake_output,)
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = mock_sess

        results_no_cal = runner.predict_all(img, calibrate=False)
        results_cal = runner.predict_all(img, calibrate=True)

        for w in ("1s", "3s", "7s"):
            np.testing.assert_allclose(results_cal[w], results_no_cal[w], atol=1e-5)


# ---------------------------------------------------------------------------
# Parameter loading
# ---------------------------------------------------------------------------

class TestLoadParams:
    def test_loads_defaults_when_file_missing(self, tmp_path: Path):
        """When params file doesn't exist, returns T=1.0 defaults."""
        with patch("human.inference.calibration._PARAMS_PATH", tmp_path / "nonexistent.json"):
            params = load_params()

        assert set(params.keys()) == {"1s", "3s", "7s"}
        for w, p in params.items():
            assert p.temperature == 1.0
            assert p.method == "temperature"

    def test_loads_from_json(self, tmp_path: Path):
        """Correctly parses a valid calibration_params.json."""
        import json

        params_file = tmp_path / "cal.json"
        params_file.write_text(json.dumps({
            "1s": {"method": "temperature", "temperature": 0.8},
            "3s": {"method": "platt", "platt_a": 1.5, "platt_b": -0.1},
        }))

        with patch("human.inference.calibration._PARAMS_PATH", params_file):
            params = load_params()

        assert params["1s"].temperature == 0.8
        assert params["3s"].method == "platt"
        assert params["3s"].platt_a == 1.5
        assert params["3s"].platt_b == -0.1
        # 7s should be backfilled with defaults
        assert params["7s"].temperature == 1.0

    def test_handles_malformed_json(self, tmp_path: Path):
        """Malformed JSON falls back to defaults."""
        params_file = tmp_path / "bad.json"
        params_file.write_text("not json at all")

        with patch("human.inference.calibration._PARAMS_PATH", params_file):
            params = load_params()

        assert set(params.keys()) == {"1s", "3s", "7s"}
        for p in params.values():
            assert p.temperature == 1.0


# ---------------------------------------------------------------------------
# calibrate_heatmap dispatch
# ---------------------------------------------------------------------------

class TestCalibrateHeatmap:
    def test_dispatches_temperature(self):
        hmap = _random_hmap()
        params = CalibrationParams(method="temperature", temperature=0.5)
        result = calibrate_heatmap(hmap, params)
        expected = apply_temperature(hmap, 0.5)
        np.testing.assert_allclose(result, expected, atol=1e-6)

    def test_dispatches_platt(self):
        hmap = _random_hmap()
        params = CalibrationParams(method="platt", platt_a=1.5, platt_b=0.1)
        result = calibrate_heatmap(hmap, params)
        expected = apply_platt(hmap, 1.5, 0.1)
        np.testing.assert_allclose(result, expected, atol=1e-6)

    def test_unknown_method_raises(self):
        hmap = _random_hmap()
        params = CalibrationParams(method="unknown")  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="Unknown calibration method"):
            calibrate_heatmap(hmap, params)
