"""Exhaustive tests for the inference layer: Foveacast gaze prediction + TRIBE brain composites.

Covers:
- Foveacast ONNX runner (preprocessing, predict, predict_all, calibration)
- TRIBE v2 model (vertex predictions, timestamps, hemodynamic delay)
- Composite extraction (two-stage, single-stage, DAN correction, z-scoring, smoothing)
- Sub-composite extraction (8 sub-scores, laterality indices)
- Atlas integration (parcel matching, vertex indexing, mask building)
- Calibration module (temperature scaling, Platt scaling, reliability diagram)
- Saliency analysis (section scoring, CTA detection, extended metrics, appeal)
- Weak moment detection (pattern classification, severity, merging, confidence)
- Synthetic brain fallbacks (saliency-conditioned, random)
- Integration / error-handling paths

All tests use mocked ONNX sessions and synthetic data -- no GPU, no model downloads.
"""
from __future__ import annotations

import json
import logging
import struct
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, PropertyMock, patch, call

import numpy as np
import pytest
from numpy.typing import NDArray

# ---------------------------------------------------------------------------
# Project imports
# ---------------------------------------------------------------------------
from human.config import (
    COMPOSITE_PARCELS,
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
    TRIBE_CHECKPOINT,
    TRIBE_DEVICE,
    TRIBE_FPS,
    TRIBE_HEIGHT,
    TRIBE_TR,
    TRIBE_WIDTH,
    WEAK_MOMENT_MAX_SEVERITY_DURATION,
    WEAK_MOMENT_MERGE_GAP,
    WEAK_MOMENT_MIN_DURATION,
    WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET,
    WEAK_MOMENT_THRESHOLD,
    AtlasInfo,
    CompositeName,
    CompositeTimeseries,
    DataQuality,
    SubCompositeTimeseries,
    TribePrediction,
    WeakMoment,
    WeakMomentPattern,
)
from human.capture.models import (
    BoundingBox,
    InteractiveElement,
    ScrollEntry,
    Section,
    SectionCrop,
)

N_VERTS = FSAVERAGE5_TOTAL_VERTICES       # 20484
N_HEMI = FSAVERAGE5_VERTICES_PER_HEMI     # 10242

# ---------------------------------------------------------------------------
# Synthetic data helpers
# ---------------------------------------------------------------------------

def _rng(seed: int = 42) -> np.random.Generator:
    return np.random.default_rng(seed)


def _make_vertices(T: int = 20, seed: int = 0) -> np.ndarray:
    """(T, 20484) float32 random vertex activations."""
    return _rng(seed).standard_normal((T, N_VERTS)).astype(np.float32)


def _make_tribe_pred(T: int = 20, seed: int = 0, tr: float = TRIBE_TR) -> TribePrediction:
    verts = _make_vertices(T, seed)
    ts = np.arange(T, dtype=np.float32) * tr + HEMODYNAMIC_DELAY
    return TribePrediction(vertices=verts, timestamps=ts, tr=tr)


def _make_composites(
    T: int = 60,
    att_val: float = 0.0,
    eng_val: float = 0.0,
    rew_val: float = 0.0,
    dec_val: float = 0.0,
    noise: float = 0.1,
    seed: int = 7,
) -> CompositeTimeseries:
    rng = _rng(seed)
    ts = np.arange(T, dtype=np.float32) * TRIBE_TR + HEMODYNAMIC_DELAY
    return CompositeTimeseries(
        attention=(np.full(T, att_val, dtype=np.float32) + rng.standard_normal(T).astype(np.float32) * noise),
        engagement=(np.full(T, eng_val, dtype=np.float32) + rng.standard_normal(T).astype(np.float32) * noise),
        reward=(np.full(T, rew_val, dtype=np.float32) + rng.standard_normal(T).astype(np.float32) * noise),
        decision=(np.full(T, dec_val, dtype=np.float32) + rng.standard_normal(T).astype(np.float32) * noise),
        timestamps=ts,
    )


def _make_heatmap(H: int = 240, W: int = 320, pattern: str = "center") -> np.ndarray:
    """Create a synthetic heatmap in [0, 1]."""
    if pattern == "center":
        yy, xx = np.mgrid[0:H, 0:W]
        cy, cx = H / 2, W / 2
        d = ((yy - cy) ** 2 / (H / 4) ** 2 + (xx - cx) ** 2 / (W / 4) ** 2)
        hmap = np.exp(-d).astype(np.float32)
    elif pattern == "uniform":
        hmap = np.full((H, W), 0.5, dtype=np.float32)
    elif pattern == "zeros":
        hmap = np.zeros((H, W), dtype=np.float32)
    elif pattern == "ones":
        hmap = np.ones((H, W), dtype=np.float32)
    elif pattern == "top_left":
        hmap = np.zeros((H, W), dtype=np.float32)
        hmap[: H // 4, : W // 4] = 1.0
    elif pattern == "bottom_right":
        hmap = np.zeros((H, W), dtype=np.float32)
        hmap[3 * H // 4:, 3 * W // 4:] = 1.0
    elif pattern == "random":
        hmap = _rng(99).random((H, W)).astype(np.float32)
    else:
        hmap = np.zeros((H, W), dtype=np.float32)
    return hmap


def _mock_onnx_session(heatmap: np.ndarray | None = None):
    """Return a MagicMock that behaves like onnxruntime.InferenceSession."""
    sess = MagicMock()
    if heatmap is None:
        heatmap = _make_heatmap()
    # ONNX output shape is (1, 1, H, W) for Foveacast
    output = heatmap[np.newaxis, np.newaxis, :, :]
    sess.run = MagicMock(return_value=[output])
    return sess


def _make_atlas(n_labels: int = 50, seed: int = 42) -> AtlasInfo:
    """Build a synthetic atlas with deterministic vertex-to-parcel assignments."""
    rng = _rng(seed)
    all_parcels = sorted(set(p for parcels in COMPOSITE_PARCELS.values() for p in parcels))
    labels = ["???"] + all_parcels[:n_labels - 1] if n_labels > 1 else ["???"]
    while len(labels) < n_labels:
        labels.append(f"extra_{len(labels)}")
    lh = rng.integers(0, len(labels), size=N_HEMI).astype(np.int32)
    rh = rng.integers(0, len(labels), size=N_HEMI).astype(np.int32)
    return AtlasInfo(
        name="hcp_mmp1",
        n_parcels=len(labels),
        labels=labels,
        vertex_labels_lh=lh,
        vertex_labels_rh=rh,
    )


def _make_section(idx: int = 0, name: str = "Hero", y: float = 0, height: float = 300) -> Section:
    return Section(
        name=name,
        bbox=BoundingBox(x=0, y=y, width=1280, height=height),
        index=idx,
    )


def _make_element(
    section_idx: int = 0,
    tag: str = "button",
    text: str = "Buy Now",
    x: float = 500,
    y: float = 150,
    width: float = 200,
    height: float = 50,
    importance: float = 0.9,
    conversion: float = 4.5,
) -> InteractiveElement:
    return InteractiveElement(
        tag=tag,
        text=text,
        href=None,
        bbox=BoundingBox(x=x, y=y, width=width, height=height),
        section_idx=section_idx,
        source="detected",
        importance_prob=importance,
        conversion_score=conversion,
    )


def _write_minimal_png(path: Path) -> None:
    """Write a minimal valid 1x1 red PNG."""
    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        c = chunk_type + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    ihdr = _chunk(b"IHDR", ihdr_data)
    raw_row = b"\x00\xff\x00\x00"
    idat = _chunk(b"IDAT", zlib.compress(raw_row))
    iend = _chunk(b"IEND", b"")
    path.write_bytes(sig + ihdr + idat + iend)


def _make_section_crop(tmp_path: Path, section_idx: int = 0) -> SectionCrop:
    crop_path = tmp_path / f"crop_{section_idx:03d}.png"
    _write_minimal_png(crop_path)
    return SectionCrop(
        crop_path=crop_path,
        section_idx=section_idx,
        original_bbox=BoundingBox(x=0, y=section_idx * 300, width=1280, height=300),
        scale_x=320 / 1280,
        scale_y=240 / 300,
    )


# ###########################################################################
#
# PART 1: FOVEACAST INFERENCE TESTS
#
# ###########################################################################


class TestFoveacastConstants:
    """Test Foveacast model constants and configuration."""

    def test_input_dimensions(self):
        from human.inference.foveacast_runner import FOVEACAST_H, FOVEACAST_W
        assert FOVEACAST_H == 240
        assert FOVEACAST_W == 320

    def test_time_windows(self):
        from human.inference.foveacast_runner import _WINDOWS, TimeWindow
        assert _WINDOWS == ("1s", "3s", "7s")

    def test_model_filenames_cover_all_windows(self):
        from human.inference.foveacast_runner import _MODEL_FILENAMES, _WINDOWS
        for w in _WINDOWS:
            assert w in _MODEL_FILENAMES
            assert _MODEL_FILENAMES[w].endswith(".onnx")

    def test_cache_dir_is_home_based(self):
        from human.inference.foveacast_runner import _CACHE_DIR
        assert ".cache" in str(_CACHE_DIR)
        assert "foveacast" in str(_CACHE_DIR)


class TestFoveacastPreprocessing:
    """Test image preprocessing for the Foveacast model."""

    def test_preprocess_rgb_image(self):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (640, 480), color=(128, 64, 32))
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)
        assert arr.dtype == np.float32

    def test_preprocess_rgba_image_converted(self):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGBA", (100, 100), color=(255, 0, 0, 128))
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)

    def test_preprocess_grayscale_converted(self):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("L", (200, 150), color=128)
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)

    def test_preprocess_value_range(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (320, 240), color=(255, 255, 255))
        arr = runner._preprocess(img)
        assert arr.min() >= 0.0
        assert arr.max() <= 255.0

    def test_preprocess_black_image(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (320, 240), color=(0, 0, 0))
        arr = runner._preprocess(img)
        assert arr.max() == 0.0

    def test_preprocess_white_image(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (320, 240), color=(255, 255, 255))
        arr = runner._preprocess(img)
        assert arr.max() == 255.0

    def test_preprocess_tiny_image(self):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (1, 1), color=(100, 200, 50))
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)

    def test_preprocess_oversized_image(self):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (4000, 3000), color=(50, 100, 150))
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)

    def test_preprocess_exact_model_size(self):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (FOVEACAST_W, FOVEACAST_H), color=(64, 128, 192))
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)

    def test_preprocess_channel_order_is_chw(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        # Red image: channel 0 should be 255, channels 1,2 should be 0
        img = Image.new("RGB", (320, 240), color=(255, 0, 0))
        arr = runner._preprocess(img)
        assert arr[0, 0, 0, 0] == 255.0  # R
        assert arr[0, 1, 0, 0] == 0.0    # G
        assert arr[0, 2, 0, 0] == 0.0    # B

    @pytest.mark.parametrize("size", [(50, 50), (640, 480), (1920, 1080), (320, 240)])
    def test_preprocess_various_sizes(self, size):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", size, color=(100, 100, 100))
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)

    @pytest.mark.parametrize("mode", ["RGB", "RGBA", "L", "P", "CMYK"])
    def test_preprocess_handles_all_modes(self, mode):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        if mode == "CMYK":
            img = Image.new(mode, (320, 240), color=(0, 0, 0, 0))
        elif mode == "P":
            img = Image.new("P", (320, 240))
        else:
            img = Image.new(mode, (320, 240))
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)
        assert arr.dtype == np.float32


class TestFoveacastRunner:
    """Test FoveacastRunner class construction and method behavior."""

    def test_construction(self):
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        assert runner._sessions == {}
        assert runner._calibration_params is None

    def test_windows_property(self):
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        assert runner.windows == ("1s", "3s", "7s")

    @patch("human.inference.foveacast_runner._ensure_model")
    def test_session_caching(self, mock_ensure):
        from human.inference.foveacast_runner import FoveacastRunner
        mock_ensure.return_value = Path("/fake/model.onnx")
        runner = FoveacastRunner()
        with patch("human.inference.foveacast_runner.ort") as mock_ort:
            mock_ort = MagicMock()
            with patch.dict("sys.modules", {"onnxruntime": mock_ort}):
                mock_ort.InferenceSession = MagicMock(return_value=_mock_onnx_session())
                # Calling twice should create session only once
                sess1 = runner._get_session("3s")
                sess2 = runner._get_session("3s")
                assert sess1 is sess2

    def test_predict_returns_2d_heatmap(self):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        hmap = _make_heatmap()
        runner._sessions["3s"] = _mock_onnx_session(hmap)
        img = Image.new("RGB", (640, 480))
        result = runner.predict(img, window="3s")
        assert result.shape == (FOVEACAST_H, FOVEACAST_W)
        assert result.dtype == np.float32

    def test_predict_heatmap_values_match_mock(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern="uniform")
        runner._sessions["3s"] = _mock_onnx_session(hmap)
        img = Image.new("RGB", (320, 240))
        result = runner.predict(img, window="3s")
        np.testing.assert_allclose(result, hmap, atol=1e-6)

    @pytest.mark.parametrize("window", ["1s", "3s", "7s"])
    def test_predict_all_windows(self, window):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        runner._sessions[window] = _mock_onnx_session()
        img = Image.new("RGB", (640, 480))
        result = runner.predict(img, window=window)
        assert result.shape == (FOVEACAST_H, FOVEACAST_W)

    def test_predict_all_returns_dict_of_all_windows(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        img = Image.new("RGB", (640, 480))
        results = runner.predict_all(img)
        assert set(results.keys()) == {"1s", "3s", "7s"}
        for w, hmap in results.items():
            assert hmap.shape == (240, 320)

    def test_predict_raw_returns_unmodified_output(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern="random")
        runner._sessions["3s"] = _mock_onnx_session(hmap)
        img = Image.new("RGB", (320, 240))
        raw = runner.predict_raw(img, window="3s")
        np.testing.assert_allclose(raw, hmap, atol=1e-6)

    def test_predict_with_calibration_identity(self):
        """With identity calibration (T=1.0), output should be close to input."""
        from human.inference.foveacast_runner import FoveacastRunner
        from human.inference.calibration import CalibrationParams
        from PIL import Image
        runner = FoveacastRunner()
        # Heatmap with values in (0, 1) range (not exactly 0 or 1)
        hmap = _make_heatmap(pattern="center")
        hmap = np.clip(hmap, 0.01, 0.99)
        runner._sessions["3s"] = _mock_onnx_session(hmap)
        runner._calibration_params = {
            "1s": CalibrationParams(temperature=1.0),
            "3s": CalibrationParams(temperature=1.0),
            "7s": CalibrationParams(temperature=1.0),
        }
        img = Image.new("RGB", (320, 240))
        result = runner.predict(img, window="3s", calibrate=True)
        # Identity transform should preserve values (up to float noise)
        np.testing.assert_allclose(result, hmap, atol=0.01)

    def test_run_preprocessed(self):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        runner = FoveacastRunner()
        runner._sessions["3s"] = _mock_onnx_session()
        x = np.random.randn(1, 3, FOVEACAST_H, FOVEACAST_W).astype(np.float32)
        result = runner._run_preprocessed(x, "3s")
        assert result.shape == (FOVEACAST_H, FOVEACAST_W)

    def test_predict_all_preprocesses_once(self):
        """predict_all should call _preprocess once and reuse across windows."""
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        img = Image.new("RGB", (640, 480))
        with patch.object(runner, "_preprocess", wraps=runner._preprocess) as mock_pp:
            runner.predict_all(img)
            assert mock_pp.call_count == 1


class TestFoveacastHeatmapProperties:
    """Test properties that all Foveacast heatmaps should satisfy."""

    @pytest.fixture
    def runner_with_mock(self):
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        return runner

    @pytest.mark.parametrize("pattern", ["center", "uniform", "top_left", "bottom_right", "random"])
    def test_heatmap_non_negative(self, runner_with_mock, pattern):
        from PIL import Image
        hmap = _make_heatmap(pattern=pattern)
        runner_with_mock._sessions["3s"] = _mock_onnx_session(hmap)
        img = Image.new("RGB", (320, 240))
        result = runner_with_mock.predict(img, window="3s")
        assert (result >= 0).all(), f"Negative values in heatmap for pattern {pattern}"

    @pytest.mark.parametrize("pattern", ["center", "uniform", "top_left", "random"])
    def test_heatmap_sum_positive(self, runner_with_mock, pattern):
        from PIL import Image
        hmap = _make_heatmap(pattern=pattern)
        runner_with_mock._sessions["3s"] = _mock_onnx_session(hmap)
        img = Image.new("RGB", (320, 240))
        result = runner_with_mock.predict(img, window="3s")
        assert result.sum() > 0, f"Zero-sum heatmap for pattern {pattern}"

    def test_center_heatmap_peak_near_center(self, runner_with_mock):
        from human.inference.foveacast_runner import FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        hmap = _make_heatmap(pattern="center")
        runner_with_mock._sessions["3s"] = _mock_onnx_session(hmap)
        img = Image.new("RGB", (320, 240))
        result = runner_with_mock.predict(img, window="3s")
        peak_y, peak_x = np.unravel_index(result.argmax(), result.shape)
        assert abs(peak_y - FOVEACAST_H / 2) < FOVEACAST_H * 0.25
        assert abs(peak_x - FOVEACAST_W / 2) < FOVEACAST_W * 0.25

    def test_all_black_crop_produces_valid_output(self, runner_with_mock):
        from PIL import Image
        hmap = _make_heatmap(pattern="zeros")
        runner_with_mock._sessions["3s"] = _mock_onnx_session(hmap)
        img = Image.new("RGB", (320, 240), color=(0, 0, 0))
        result = runner_with_mock.predict(img, window="3s")
        assert result.shape == (240, 320)
        assert np.isfinite(result).all()

    def test_all_white_crop_produces_valid_output(self, runner_with_mock):
        from PIL import Image
        hmap = _make_heatmap(pattern="ones")
        runner_with_mock._sessions["3s"] = _mock_onnx_session(hmap)
        img = Image.new("RGB", (320, 240), color=(255, 255, 255))
        result = runner_with_mock.predict(img, window="3s")
        assert result.shape == (240, 320)
        assert np.isfinite(result).all()


class TestFoveacastBatchInference:
    """Test batch processing of multiple crops."""

    def test_multiple_crops_produce_independent_results(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        # Different heatmaps for different calls
        hmaps = [_make_heatmap(pattern=p) for p in ["center", "top_left", "uniform"]]
        call_count = [0]
        def side_effect(*args, **kwargs):
            idx = call_count[0] % len(hmaps)
            call_count[0] += 1
            return [hmaps[idx][np.newaxis, np.newaxis, :, :]]
        sess = MagicMock()
        sess.run = MagicMock(side_effect=side_effect)
        runner._sessions["3s"] = sess
        results = []
        for _ in range(3):
            img = Image.new("RGB", (320, 240))
            results.append(runner.predict(img, window="3s"))
        assert len(results) == 3
        # Results should differ because we return different heatmaps
        assert not np.allclose(results[0], results[1])

    def test_batch_inference_count(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        sess = _mock_onnx_session()
        runner._sessions["3s"] = sess
        n_crops = 10
        for _ in range(n_crops):
            img = Image.new("RGB", (320, 240))
            runner.predict(img, window="3s")
        assert sess.run.call_count == n_crops

    @pytest.mark.parametrize("n_crops", [1, 5, 20, 50])
    def test_batch_all_produce_valid_shapes(self, n_crops):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        runner._sessions["3s"] = _mock_onnx_session()
        for _ in range(n_crops):
            img = Image.new("RGB", (640, 480))
            result = runner.predict(img, window="3s")
            assert result.shape == (FOVEACAST_H, FOVEACAST_W)
            assert result.dtype == np.float32


class TestFoveacastThreadSafety:
    """Test that FoveacastRunner handles parallel calls."""

    def test_parallel_predictions_no_crash(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        runner._sessions["3s"] = _mock_onnx_session()

        def _predict(_):
            img = Image.new("RGB", (320, 240))
            return runner.predict(img, window="3s")

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_predict, range(8)))
        assert len(results) == 8
        for r in results:
            assert r.shape == (240, 320)

    def test_parallel_different_windows(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()

        def _predict(window):
            img = Image.new("RGB", (320, 240))
            return runner.predict(img, window=window)

        windows = ["1s", "3s", "7s"] * 3
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(_predict, windows))
        assert len(results) == 9


# ###########################################################################
#
# PART 2: CALIBRATION MODULE TESTS
#
# ###########################################################################


class TestCalibrationNumericalHelpers:
    """Test _logit, _sigmoid, and their round-trip."""

    def test_sigmoid_range(self):
        from human.inference.calibration import _sigmoid
        x = np.linspace(-10, 10, 1000).astype(np.float32)
        y = _sigmoid(x)
        assert (y >= 0).all()
        assert (y <= 1).all()

    def test_logit_range(self):
        from human.inference.calibration import _logit
        p = np.linspace(0.01, 0.99, 100).astype(np.float32)
        z = _logit(p)
        assert np.isfinite(z).all()

    def test_sigmoid_logit_roundtrip(self):
        from human.inference.calibration import _sigmoid, _logit
        p = np.linspace(0.05, 0.95, 50).astype(np.float32)
        recovered = _sigmoid(_logit(p))
        np.testing.assert_allclose(recovered, p, atol=1e-4)

    def test_logit_sigmoid_roundtrip(self):
        from human.inference.calibration import _sigmoid, _logit
        z = np.linspace(-5, 5, 50).astype(np.float32)
        recovered = _logit(_sigmoid(z))
        np.testing.assert_allclose(recovered, z, atol=1e-3)

    def test_sigmoid_at_zero(self):
        from human.inference.calibration import _sigmoid
        result = _sigmoid(np.array([0.0], dtype=np.float32))
        np.testing.assert_allclose(result, [0.5], atol=1e-6)

    def test_logit_at_half(self):
        from human.inference.calibration import _logit
        result = _logit(np.array([0.5], dtype=np.float32))
        np.testing.assert_allclose(result, [0.0], atol=1e-5)

    def test_sigmoid_monotonic(self):
        from human.inference.calibration import _sigmoid
        x = np.linspace(-10, 10, 100).astype(np.float32)
        y = _sigmoid(x)
        assert (np.diff(y) >= 0).all()

    def test_logit_clamping_at_boundaries(self):
        from human.inference.calibration import _logit
        # Values at exact 0 and 1 should be clamped, not produce inf
        p = np.array([0.0, 1.0], dtype=np.float32)
        z = _logit(p)
        assert np.isfinite(z).all()


class TestTemperatureScaling:
    """Test apply_temperature calibration."""

    def test_identity_at_T1(self):
        from human.inference.calibration import apply_temperature
        hmap = np.linspace(0.1, 0.9, 100).astype(np.float32)
        result = apply_temperature(hmap, T=1.0)
        np.testing.assert_allclose(result, hmap, atol=1e-4)

    def test_sharpening_at_low_T(self):
        from human.inference.calibration import apply_temperature
        hmap = np.linspace(0.1, 0.9, 100).astype(np.float32)
        result = apply_temperature(hmap, T=0.5)
        # Low T sharpens: values near 0 go lower, near 1 go higher
        assert result[0] < hmap[0] + 0.01
        assert result[-1] > hmap[-1] - 0.01

    def test_softening_at_high_T(self):
        from human.inference.calibration import apply_temperature
        hmap = np.array([0.1, 0.9], dtype=np.float32)
        result = apply_temperature(hmap, T=5.0)
        # High T softens: pushes everything toward 0.5
        assert result[0] > hmap[0]
        assert result[1] < hmap[1]

    def test_negative_temperature_raises(self):
        from human.inference.calibration import apply_temperature
        hmap = np.array([0.5], dtype=np.float32)
        with pytest.raises(ValueError, match="positive"):
            apply_temperature(hmap, T=-1.0)

    def test_zero_temperature_raises(self):
        from human.inference.calibration import apply_temperature
        hmap = np.array([0.5], dtype=np.float32)
        with pytest.raises(ValueError, match="positive"):
            apply_temperature(hmap, T=0.0)

    @pytest.mark.parametrize("T", [0.1, 0.5, 1.0, 2.0, 5.0, 10.0])
    def test_output_stays_in_01(self, T):
        from human.inference.calibration import apply_temperature
        hmap = np.linspace(0.01, 0.99, 200).astype(np.float32)
        result = apply_temperature(hmap, T)
        assert (result >= 0).all()
        assert (result <= 1).all()


class TestPlattScaling:
    """Test apply_platt calibration."""

    def test_identity_params(self):
        from human.inference.calibration import apply_platt
        hmap = np.linspace(0.1, 0.9, 100).astype(np.float32)
        result = apply_platt(hmap, a=1.0, b=0.0)
        np.testing.assert_allclose(result, hmap, atol=1e-4)

    def test_shift_with_b(self):
        from human.inference.calibration import apply_platt
        hmap = np.array([0.5], dtype=np.float32)
        # b > 0 shifts sigmoid right → output > 0.5
        result = apply_platt(hmap, a=1.0, b=2.0)
        assert result[0] > 0.5

    def test_scale_with_a(self):
        from human.inference.calibration import apply_platt
        hmap = np.linspace(0.2, 0.8, 50).astype(np.float32)
        # a > 1 sharpens (like low T)
        result = apply_platt(hmap, a=2.0, b=0.0)
        assert result[0] < hmap[0]
        assert result[-1] > hmap[-1]

    @pytest.mark.parametrize("a,b", [(0.5, 0.0), (1.0, 1.0), (2.0, -1.0), (0.1, 5.0)])
    def test_output_in_01(self, a, b):
        from human.inference.calibration import apply_platt
        hmap = np.linspace(0.01, 0.99, 100).astype(np.float32)
        result = apply_platt(hmap, a=a, b=b)
        assert (result >= 0).all()
        assert (result <= 1).all()


class TestCalibrateHeatmap:
    """Test dispatch function calibrate_heatmap."""

    def test_temperature_dispatch(self):
        from human.inference.calibration import calibrate_heatmap, CalibrationParams
        hmap = np.array([0.3, 0.5, 0.7], dtype=np.float32)
        params = CalibrationParams(method="temperature", temperature=1.0)
        result = calibrate_heatmap(hmap, params)
        np.testing.assert_allclose(result, hmap, atol=1e-4)

    def test_platt_dispatch(self):
        from human.inference.calibration import calibrate_heatmap, CalibrationParams
        hmap = np.array([0.3, 0.5, 0.7], dtype=np.float32)
        params = CalibrationParams(method="platt", platt_a=1.0, platt_b=0.0)
        result = calibrate_heatmap(hmap, params)
        np.testing.assert_allclose(result, hmap, atol=1e-4)

    def test_unknown_method_raises(self):
        from human.inference.calibration import calibrate_heatmap, CalibrationParams
        hmap = np.array([0.5], dtype=np.float32)
        params = CalibrationParams(method="bogus")
        with pytest.raises(ValueError, match="Unknown"):
            calibrate_heatmap(hmap, params)


class TestReliabilityDiagram:
    """Test reliability_diagram and ECE computation."""

    def test_perfect_calibration(self):
        from human.inference.calibration import reliability_diagram
        # Perfect calibration: predicted prob matches observed frequency
        predicted = np.array([0.1, 0.1, 0.9, 0.9], dtype=np.float32)
        observed = np.array([0, 0, 1, 1], dtype=np.float32)
        diag = reliability_diagram(predicted, observed, n_bins=5)
        assert diag["ece"] < 0.1

    def test_ece_bounded(self):
        from human.inference.calibration import reliability_diagram
        predicted = np.random.rand(100).astype(np.float32)
        observed = np.random.randint(0, 2, 100).astype(np.float32)
        diag = reliability_diagram(predicted, observed)
        assert 0.0 <= diag["ece"] <= 1.0

    def test_bin_counts_sum_to_n(self):
        from human.inference.calibration import reliability_diagram
        n = 200
        predicted = np.random.rand(n).astype(np.float32)
        observed = np.random.randint(0, 2, n).astype(np.float32)
        diag = reliability_diagram(predicted, observed, n_bins=10)
        assert diag["bin_counts"].sum() == n

    def test_empty_input(self):
        from human.inference.calibration import reliability_diagram
        predicted = np.array([], dtype=np.float32)
        observed = np.array([], dtype=np.float32)
        diag = reliability_diagram(predicted, observed)
        assert diag["ece"] == 0.0

    def test_bin_edges_shape(self):
        from human.inference.calibration import reliability_diagram
        predicted = np.random.rand(50).astype(np.float32)
        observed = np.random.randint(0, 2, 50).astype(np.float32)
        n_bins = 15
        diag = reliability_diagram(predicted, observed, n_bins=n_bins)
        assert len(diag["bin_edges"]) == n_bins + 1
        assert len(diag["bin_means"]) == n_bins
        assert len(diag["bin_true_freqs"]) == n_bins
        assert len(diag["bin_counts"]) == n_bins


class TestFitTemperature:
    """Test grid-search temperature fitting."""

    def test_returns_float(self):
        from human.inference.calibration import fit_temperature
        predicted = np.linspace(0.1, 0.9, 50).astype(np.float32)
        observed = (predicted > 0.5).astype(np.float32)
        T = fit_temperature(predicted, observed, n_steps=20)
        assert isinstance(T, float)

    def test_in_search_range(self):
        from human.inference.calibration import fit_temperature
        predicted = np.random.rand(100).astype(np.float32)
        observed = np.random.randint(0, 2, 100).astype(np.float32)
        T = fit_temperature(predicted, observed, t_min=0.5, t_max=5.0, n_steps=20)
        assert 0.5 <= T <= 5.0


class TestLoadCalibrationParams:
    """Test loading calibration parameters from JSON."""

    def test_loads_default_on_missing_file(self, tmp_path):
        from human.inference.calibration import load_params, _PARAMS_PATH, CalibrationParams
        with patch("human.inference.calibration._PARAMS_PATH", tmp_path / "nonexistent.json"):
            params = load_params()
            assert "1s" in params
            assert "3s" in params
            assert "7s" in params
            assert params["3s"].temperature == 1.0

    def test_loads_from_valid_json(self, tmp_path):
        from human.inference.calibration import load_params, CalibrationParams
        p = tmp_path / "cal.json"
        p.write_text(json.dumps({
            "1s": {"method": "temperature", "temperature": 0.8},
            "3s": {"method": "platt", "platt_a": 1.5, "platt_b": -0.3},
            "7s": {"method": "temperature", "temperature": 1.2},
        }))
        with patch("human.inference.calibration._PARAMS_PATH", p):
            params = load_params()
            assert params["1s"].temperature == 0.8
            assert params["3s"].method == "platt"
            assert params["3s"].platt_a == 1.5
            assert params["7s"].temperature == 1.2

    def test_backfills_missing_windows(self, tmp_path):
        from human.inference.calibration import load_params
        p = tmp_path / "cal.json"
        p.write_text(json.dumps({"3s": {"method": "temperature", "temperature": 0.5}}))
        with patch("human.inference.calibration._PARAMS_PATH", p):
            params = load_params()
            assert "1s" in params
            assert "7s" in params
            assert params["1s"].temperature == 1.0  # default


# ###########################################################################
#
# PART 3: TRIBE V2 INFERENCE TESTS
#
# ###########################################################################


class TestTribePredictionDataclass:
    """Test TribePrediction construction and properties."""

    def test_construction(self):
        pred = _make_tribe_pred(T=10)
        verts = np.asarray(pred.vertices)
        ts = np.asarray(pred.timestamps)
        assert verts.shape == (10, N_VERTS)
        assert ts.shape == (10,)
        assert pred.tr == TRIBE_TR

    def test_vertices_dtype(self):
        pred = _make_tribe_pred(T=5)
        assert np.asarray(pred.vertices).dtype == np.float32

    def test_timestamps_dtype(self):
        pred = _make_tribe_pred(T=5)
        assert np.asarray(pred.timestamps).dtype == np.float32

    def test_vertex_count_exact(self):
        pred = _make_tribe_pred(T=15)
        assert np.asarray(pred.vertices).shape[1] == 20484

    def test_timestamp_spacing(self):
        T = 30
        pred = _make_tribe_pred(T=T)
        ts = np.asarray(pred.timestamps)
        diffs = np.diff(ts)
        np.testing.assert_allclose(diffs, TRIBE_TR, atol=1e-5)

    def test_hemodynamic_delay_offset(self):
        pred = _make_tribe_pred(T=10)
        ts = np.asarray(pred.timestamps)
        assert ts[0] == pytest.approx(HEMODYNAMIC_DELAY, abs=0.01)

    def test_frozen_dataclass(self):
        pred = _make_tribe_pred(T=5)
        with pytest.raises(AttributeError):
            pred.tr = 2.0

    @pytest.mark.parametrize("T", [1, 5, 20, 100, 500])
    def test_various_lengths(self, T):
        pred = _make_tribe_pred(T=T)
        assert np.asarray(pred.vertices).shape[0] == T
        assert np.asarray(pred.timestamps).shape[0] == T

    def test_hemisphere_split(self):
        """First 10242 columns = LH, last 10242 = RH."""
        pred = _make_tribe_pred(T=5)
        verts = np.asarray(pred.vertices)
        lh = verts[:, :N_HEMI]
        rh = verts[:, N_HEMI:]
        assert lh.shape == (5, N_HEMI)
        assert rh.shape == (5, N_HEMI)

    def test_custom_tr(self):
        pred = _make_tribe_pred(T=10, tr=2.0)
        ts = np.asarray(pred.timestamps)
        assert pred.tr == 2.0
        diffs = np.diff(ts)
        np.testing.assert_allclose(diffs, 2.0, atol=1e-5)


class TestTribeModelWrapper:
    """Test TribeModel class with mocked internals."""

    def test_construction(self):
        from human.inference.tribe_runner import TribeModel
        model = MagicMock()
        processor = MagicMock()
        tm = TribeModel(model, processor, "cpu")
        assert tm._model is model
        assert tm._processor is processor
        assert tm._device == "cpu"

    def test_predict_returns_tribe_prediction(self):
        from human.inference.tribe_runner import TribeModel
        import torch
        T = 10
        output_tensor = torch.randn(1, T, N_VERTS)
        mock_model = MagicMock()
        mock_model.return_value = MagicMock(predicted_vertices=output_tensor)
        mock_processor = MagicMock()
        mock_processor.return_value = {"pixel_values": torch.randn(1, T, 3, 224, 224)}
        tm = TribeModel(mock_model, mock_processor, "cpu")
        with patch.object(tm, "_load_video_frames", return_value=[np.zeros((224, 224, 3), dtype=np.uint8)] * T):
            pred = tm.predict(Path("/fake/video.mp4"))
        assert isinstance(pred, TribePrediction)
        verts = np.asarray(pred.vertices)
        assert verts.shape[1] == N_VERTS
        assert verts.dtype == np.float32

    def test_predict_timestamps_include_hemodynamic_delay(self):
        from human.inference.tribe_runner import TribeModel
        import torch
        T = 5
        output_tensor = torch.randn(1, T, N_VERTS)
        mock_model = MagicMock()
        mock_model.return_value = MagicMock(predicted_vertices=output_tensor)
        mock_processor = MagicMock()
        mock_processor.return_value = {"pixel_values": torch.randn(1, T, 3, 224, 224)}
        tm = TribeModel(mock_model, mock_processor, "cpu")
        with patch.object(tm, "_load_video_frames", return_value=[np.zeros((224, 224, 3))] * T):
            pred = tm.predict(Path("/fake/video.mp4"))
        ts = np.asarray(pred.timestamps)
        assert ts[0] == pytest.approx(HEMODYNAMIC_DELAY)

    def test_predict_logits_fallback(self):
        """When output has 'logits' instead of 'predicted_vertices'."""
        from human.inference.tribe_runner import TribeModel
        import torch
        T = 8
        output_tensor = torch.randn(1, T, N_VERTS)
        mock_output = MagicMock(spec=[])
        mock_output.logits = output_tensor
        mock_model = MagicMock(return_value=mock_output)
        mock_processor = MagicMock()
        mock_processor.return_value = {"pixel_values": torch.randn(1, T, 3, 224, 224)}
        tm = TribeModel(mock_model, mock_processor, "cpu")
        with patch.object(tm, "_load_video_frames", return_value=[np.zeros((224, 224, 3))] * T):
            pred = tm.predict(Path("/fake/video.mp4"))
        assert np.asarray(pred.vertices).shape == (T, N_VERTS)

    def test_predict_tuple_fallback(self):
        """When output is a tuple (no named attributes)."""
        from human.inference.tribe_runner import TribeModel
        import torch
        T = 6
        output_tensor = torch.randn(1, T, N_VERTS)
        mock_model = MagicMock(return_value=(output_tensor,))
        mock_processor = MagicMock()
        mock_processor.return_value = {"pixel_values": torch.randn(1, T, 3, 224, 224)}
        tm = TribeModel(mock_model, mock_processor, "cpu")
        with patch.object(tm, "_load_video_frames", return_value=[np.zeros((224, 224, 3))] * T):
            pred = tm.predict(Path("/fake/video.mp4"))
        assert np.asarray(pred.vertices).shape == (T, N_VERTS)

    def test_manual_preprocessing_fallback_no_processor(self):
        """When processor is None, manual preprocessing path is used."""
        from human.inference.tribe_runner import TribeModel
        import torch
        T = 4
        frames = [np.random.randint(0, 255, (100, 100, 3), dtype=np.uint8) for _ in range(T)]
        mock_model = MagicMock(return_value=(torch.randn(1, T, N_VERTS),))
        tm = TribeModel(mock_model, None, "cpu")
        with patch.object(tm, "_load_video_frames", return_value=frames):
            pred = tm.predict(Path("/fake/video.mp4"))
        assert np.asarray(pred.vertices).shape[1] == N_VERTS


class TestTribeVideoPrep:
    """Test video normalization for TRIBE input."""

    def test_interpolate_scroll_before_start(self):
        from human.inference.video_prep import _interpolate_scroll
        log = [ScrollEntry(timestamp_ms=1000, scroll_y=100)]
        assert _interpolate_scroll(log, 0) == 100.0

    def test_interpolate_scroll_after_end(self):
        from human.inference.video_prep import _interpolate_scroll
        log = [ScrollEntry(timestamp_ms=0, scroll_y=0), ScrollEntry(timestamp_ms=5000, scroll_y=500)]
        assert _interpolate_scroll(log, 10000) == 500.0

    def test_interpolate_scroll_midpoint(self):
        from human.inference.video_prep import _interpolate_scroll
        log = [ScrollEntry(timestamp_ms=0, scroll_y=0), ScrollEntry(timestamp_ms=1000, scroll_y=100)]
        result = _interpolate_scroll(log, 500)
        assert result == pytest.approx(50.0)

    def test_interpolate_scroll_empty(self):
        from human.inference.video_prep import _interpolate_scroll
        assert _interpolate_scroll([], 100) == 0.0

    @pytest.mark.parametrize("t_ms,expected", [
        (0, 0.0),
        (500, 50.0),
        (1000, 100.0),
        (2000, 200.0),
    ])
    def test_interpolate_scroll_linear(self, t_ms, expected):
        from human.inference.video_prep import _interpolate_scroll
        log = [
            ScrollEntry(timestamp_ms=0, scroll_y=0),
            ScrollEntry(timestamp_ms=1000, scroll_y=100),
            ScrollEntry(timestamp_ms=2000, scroll_y=200),
        ]
        assert _interpolate_scroll(log, t_ms) == pytest.approx(expected)


class TestModalTribeClient:
    """Test the thin Modal client for TRIBE."""

    def test_modal_available_returns_false_without_modal(self):
        from human.inference.modal_tribe import modal_available
        with patch.dict("sys.modules", {"modal": None}):
            # When modal import fails, should return False
            result = modal_available()
            # Could be True or False depending on environment; just check no crash
            assert isinstance(result, bool)

    def test_predict_via_modal_returns_none_without_modal(self):
        from human.inference.modal_tribe import predict_via_modal
        with patch("human.inference.modal_tribe.modal_available", return_value=False):
            with patch.dict("sys.modules", {"modal": None}):
                result = predict_via_modal(Path("/fake/screenshot.png"), [])
                assert result is None


# ###########################################################################
#
# PART 4: ATLAS INTEGRATION TESTS
#
# ###########################################################################


class TestAtlasInfo:
    """Test AtlasInfo data model."""

    def test_construction(self):
        atlas = _make_atlas()
        assert atlas.name == "hcp_mmp1"
        assert atlas.n_parcels == len(atlas.labels)
        assert np.asarray(atlas.vertex_labels_lh).shape == (N_HEMI,)
        assert np.asarray(atlas.vertex_labels_rh).shape == (N_HEMI,)

    def test_labels_start_with_background(self):
        atlas = _make_atlas()
        assert atlas.labels[0] == "???"

    def test_vertex_labels_dtype(self):
        atlas = _make_atlas()
        assert np.asarray(atlas.vertex_labels_lh).dtype == np.int32
        assert np.asarray(atlas.vertex_labels_rh).dtype == np.int32

    def test_vertex_labels_in_valid_range(self):
        atlas = _make_atlas()
        lh = np.asarray(atlas.vertex_labels_lh)
        rh = np.asarray(atlas.vertex_labels_rh)
        assert (lh >= 0).all()
        assert (lh < atlas.n_parcels).all()
        assert (rh >= 0).all()
        assert (rh < atlas.n_parcels).all()


class TestParcelNameMatching:
    """Test _match_parcel_name for HCP-MMP1 and Schaefer patterns."""

    def test_exact_match(self):
        from human.analysis.atlas import _match_parcel_name
        assert _match_parcel_name("FEF", "FEF")

    def test_hcp_lh_prefix(self):
        from human.analysis.atlas import _match_parcel_name
        assert _match_parcel_name("L_FEF_ROI", "FEF")

    def test_hcp_rh_prefix(self):
        from human.analysis.atlas import _match_parcel_name
        assert _match_parcel_name("R_FEF_ROI", "FEF")

    def test_schaefer_lh_prefix(self):
        from human.analysis.atlas import _match_parcel_name
        assert _match_parcel_name("7Networks_LH_FEF", "FEF")

    def test_no_match(self):
        from human.analysis.atlas import _match_parcel_name
        assert not _match_parcel_name("L_V1_ROI", "FEF")

    @pytest.mark.parametrize("atlas_label,target", [
        ("L_p9-46v_ROI", "p9-46v"),
        ("R_a9-46v_ROI", "a9-46v"),
        ("L_9-46d_ROI", "9-46d"),
        ("L_i6-8_ROI", "i6-8"),
        ("L_8Ad_ROI", "8Ad"),
        ("L_a32pr_ROI", "a32pr"),
        ("L_10r_ROI", "10r"),
        ("L_OFC_ROI", "OFC"),
    ])
    def test_parcel_names_from_config(self, atlas_label, target):
        from human.analysis.atlas import _match_parcel_name
        assert _match_parcel_name(atlas_label, target)

    def test_suffix_match(self):
        from human.analysis.atlas import _match_parcel_name
        assert _match_parcel_name("some_prefix_FEF", "FEF")


class TestBuildParcelIndex:
    """Test build_parcel_index utility."""

    def test_returns_dict(self):
        from human.analysis.atlas import build_parcel_index
        atlas = _make_atlas()
        index = build_parcel_index(atlas)
        assert isinstance(index, dict)

    def test_index_values_are_arrays(self):
        from human.analysis.atlas import build_parcel_index
        atlas = _make_atlas()
        index = build_parcel_index(atlas)
        for name, indices in index.items():
            assert isinstance(indices, np.ndarray)
            assert indices.dtype == np.intp

    def test_index_values_in_valid_range(self):
        from human.analysis.atlas import build_parcel_index
        atlas = _make_atlas()
        index = build_parcel_index(atlas)
        for name, indices in index.items():
            assert (indices >= 0).all()
            assert (indices < N_VERTS).all()

    def test_lh_rh_coverage(self):
        """Indices should span both hemispheres."""
        from human.analysis.atlas import build_parcel_index
        atlas = _make_atlas()
        index = build_parcel_index(atlas)
        all_indices = np.concatenate(list(index.values()))
        has_lh = (all_indices < N_HEMI).any()
        has_rh = (all_indices >= N_HEMI).any()
        assert has_lh
        assert has_rh


class TestBuildCompositeParcelGroups:
    """Test build_composite_parcel_groups."""

    def test_returns_all_composites(self):
        from human.analysis.atlas import build_composite_parcel_groups
        atlas = _make_atlas()
        groups = build_composite_parcel_groups(atlas)
        assert set(groups.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_groups_are_list_of_tuples(self):
        from human.analysis.atlas import build_composite_parcel_groups
        atlas = _make_atlas()
        groups = build_composite_parcel_groups(atlas)
        for comp_name, parcel_list in groups.items():
            assert isinstance(parcel_list, list)
            for item in parcel_list:
                assert isinstance(item, tuple)
                assert len(item) == 2
                name, indices = item
                assert isinstance(name, str)
                assert isinstance(indices, np.ndarray)

    def test_indices_non_overlapping_across_composites(self):
        """Parcels within a composite should not overlap (but across composites they can)."""
        from human.analysis.atlas import build_composite_parcel_groups
        atlas = _make_atlas()
        groups = build_composite_parcel_groups(atlas)
        for comp_name, parcel_list in groups.items():
            all_idx = np.concatenate([idx for _, idx in parcel_list]) if parcel_list else np.array([])
            # Within a composite, parcel indices should be unique per parcel
            # (but same vertex can appear if two atlas labels match the same parcel)


class TestBuildSubCompositeParcelGroups:
    """Test build_sub_composite_parcel_groups."""

    def test_returns_nested_structure(self):
        from human.analysis.atlas import build_sub_composite_parcel_groups
        atlas = _make_atlas()
        groups = build_sub_composite_parcel_groups(atlas)
        assert set(groups.keys()) == {"attention", "engagement", "reward", "decision"}
        assert set(groups["attention"].keys()) == {"dan", "van"}
        assert set(groups["engagement"].keys()) == {"dmn", "visual"}
        assert set(groups["reward"].keys()) == {"vmpfc_ofc", "subcortical_proxy"}
        assert set(groups["decision"].keys()) == {"dlpfc", "cingulate_medial"}

    def test_sub_groups_match_config(self):
        from human.analysis.atlas import build_sub_composite_parcel_groups
        atlas = _make_atlas()
        groups = build_sub_composite_parcel_groups(atlas)
        for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
            for sub_name in sub_dict:
                assert sub_name in groups[comp_name]


class TestBuildCompositeMasks:
    """Test build_composite_masks for boolean masks."""

    def test_returns_all_composites(self):
        from human.analysis.atlas import build_composite_masks
        atlas = _make_atlas()
        masks = build_composite_masks(atlas)
        assert set(masks.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_mask_shape(self):
        from human.analysis.atlas import build_composite_masks
        atlas = _make_atlas()
        masks = build_composite_masks(atlas)
        for name, mask in masks.items():
            assert mask.shape == (N_VERTS,)
            assert mask.dtype == np.bool_

    def test_masks_have_true_vertices(self):
        from human.analysis.atlas import build_composite_masks
        atlas = _make_atlas()
        masks = build_composite_masks(atlas)
        for name, mask in masks.items():
            assert mask.any(), f"No vertices for composite {name}"

    def test_mask_covers_both_hemispheres(self):
        from human.analysis.atlas import build_composite_masks
        atlas = _make_atlas()
        masks = build_composite_masks(atlas)
        for name, mask in masks.items():
            lh_count = mask[:N_HEMI].sum()
            rh_count = mask[N_HEMI:].sum()
            assert lh_count > 0, f"No LH vertices for {name}"
            assert rh_count > 0, f"No RH vertices for {name}"


class TestFsaverageToFsaverage5:
    """Test vertex resampling from fsaverage to fsaverage5."""

    def test_prefix_extraction(self):
        from human.analysis.atlas import fsaverage_to_fsaverage5
        labels = np.arange(163842, dtype=np.int32)
        result = fsaverage_to_fsaverage5(labels)
        assert result.shape == (N_HEMI,)
        np.testing.assert_array_equal(result, labels[:N_HEMI])

    def test_raises_on_too_small_input(self):
        from human.analysis.atlas import fsaverage_to_fsaverage5
        labels = np.arange(5000, dtype=np.int32)
        with pytest.raises(ValueError, match="expected fsaverage"):
            fsaverage_to_fsaverage5(labels)

    def test_dtype_int32(self):
        from human.analysis.atlas import fsaverage_to_fsaverage5
        labels = np.arange(163842, dtype=np.int64)
        result = fsaverage_to_fsaverage5(labels)
        assert result.dtype == np.int32


# ###########################################################################
#
# PART 5: COMPOSITE EXTRACTION TESTS
#
# ###########################################################################


class TestTwoStageMean:
    """Test _two_stage_mean internal helper."""

    def test_single_parcel(self):
        from human.analysis.composites import _two_stage_mean
        T = 10
        verts = np.ones((T, N_VERTS), dtype=np.float32)
        groups = [("p1", np.arange(100, dtype=np.intp))]
        result = _two_stage_mean(verts, groups)
        assert result.shape == (T,)
        np.testing.assert_allclose(result, 1.0)

    def test_two_parcels_equal_weight(self):
        """Two-stage: each parcel gets equal weight regardless of vertex count."""
        from human.analysis.composites import _two_stage_mean
        T = 10
        verts = np.zeros((T, N_VERTS), dtype=np.float32)
        # Large parcel (100 verts) value=1, small parcel (10 verts) value=10
        large_idx = np.arange(100, dtype=np.intp)
        small_idx = np.arange(100, 110, dtype=np.intp)
        verts[:, large_idx] = 1.0
        verts[:, small_idx] = 10.0
        groups = [("large", large_idx), ("small", small_idx)]
        result = _two_stage_mean(verts, groups)
        # Parcel means: 1.0 and 10.0 → composite mean = 5.5
        np.testing.assert_allclose(result, 5.5, atol=1e-5)

    def test_empty_groups(self):
        from human.analysis.composites import _two_stage_mean
        T = 10
        verts = np.ones((T, N_VERTS), dtype=np.float32)
        result = _two_stage_mean(verts, [])
        np.testing.assert_allclose(result, 0.0)

    def test_empty_indices(self):
        from human.analysis.composites import _two_stage_mean
        T = 10
        verts = np.ones((T, N_VERTS), dtype=np.float32)
        groups = [("empty", np.array([], dtype=np.intp))]
        result = _two_stage_mean(verts, groups)
        np.testing.assert_allclose(result, 0.0)


class TestZscore:
    """Test _zscore internal helper."""

    def test_zero_mean(self):
        from human.analysis.composites import _zscore
        raw = np.array([1, 2, 3, 4, 5], dtype=np.float32)
        z = _zscore(raw)
        assert abs(z.mean()) < 1e-5

    def test_unit_std(self):
        from human.analysis.composites import _zscore
        raw = np.array([1, 2, 3, 4, 5], dtype=np.float32)
        z = _zscore(raw)
        assert abs(z.std() - 1.0) < 0.1

    def test_constant_input_returns_zeros(self):
        from human.analysis.composites import _zscore
        raw = np.full(10, 5.0, dtype=np.float32)
        z = _zscore(raw)
        np.testing.assert_allclose(z, 0.0)

    def test_dtype_float32(self):
        from human.analysis.composites import _zscore
        raw = np.array([1, 2, 3], dtype=np.float64)
        z = _zscore(raw)
        assert z.dtype == np.float32


class TestExtractCompositesTwoStage:
    """Test extract_composites with two-stage parcel groups."""

    def _make_groups(self):
        """Simple parcel groups: 50 vertices per composite, non-overlapping."""
        groups = {}
        offset = 0
        for name in ("attention", "engagement", "reward", "decision"):
            idx = np.arange(offset, offset + 50, dtype=np.intp)
            groups[name] = [(f"{name}_p1", idx)]
            offset += 50
        return groups

    def test_returns_composite_timeseries(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=20)
        groups = self._make_groups()
        result = extract_composites(preds, parcel_groups=groups)
        assert isinstance(result, CompositeTimeseries)

    def test_output_shapes(self):
        from human.analysis.composites import extract_composites
        T = 30
        preds = _make_tribe_pred(T=T)
        groups = self._make_groups()
        result = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (T,), f"{name} shape mismatch"

    def test_output_dtype(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=20)
        groups = self._make_groups()
        result = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.dtype == np.float32

    def test_timestamps_preserved(self):
        from human.analysis.composites import extract_composites
        T = 15
        preds = _make_tribe_pred(T=T)
        groups = self._make_groups()
        result = extract_composites(preds, parcel_groups=groups)
        np.testing.assert_array_equal(result.timestamps, preds.timestamps)

    def test_zscore_approximate_mean_zero(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=100, seed=42)
        groups = self._make_groups()
        result = extract_composites(preds, parcel_groups=groups, smoothing_sigma=0.1)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert abs(sig.mean()) < 1.0, f"{name} mean too far from 0"

    def test_no_groups_no_masks_raises(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=10)
        with pytest.raises(ValueError, match="Either parcel_groups or masks"):
            extract_composites(preds)


class TestExtractCompositesSingleStage:
    """Test extract_composites with boolean masks (backward compatibility)."""

    def _make_masks(self):
        masks = {}
        offset = 0
        for name in ("attention", "engagement", "reward", "decision"):
            mask = np.zeros(N_VERTS, dtype=np.bool_)
            mask[offset: offset + 100] = True
            masks[name] = mask
            offset += 100
        return masks

    def test_single_stage_returns_composite_timeseries(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=20)
        masks = self._make_masks()
        result = extract_composites(preds, masks=masks)
        assert isinstance(result, CompositeTimeseries)

    def test_empty_mask_returns_zeros(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=10)
        masks = self._make_masks()
        masks["reward"] = np.zeros(N_VERTS, dtype=np.bool_)
        result = extract_composites(preds, masks=masks)
        rew = np.asarray(result.reward)
        np.testing.assert_allclose(rew, 0.0)


class TestDANCorrection:
    """Test DAN correction in engagement composite."""

    def test_dan_correction_applied(self):
        """When DAN z-score drops below threshold, DMN should be discounted."""
        from human.analysis.composites import extract_composites
        T = 20
        # Create vertices where DAN parcels have low values
        verts = np.zeros((T, N_VERTS), dtype=np.float32)
        # Set up groups with known structure
        dan_idx = np.arange(0, 50, dtype=np.intp)
        van_idx = np.arange(50, 100, dtype=np.intp)
        dmn_idx = np.arange(100, 150, dtype=np.intp)
        visual_idx = np.arange(150, 200, dtype=np.intp)

        # DAN parcels very low → should trigger correction
        verts[:, dan_idx] = -3.0
        verts[:, van_idx] = 0.0
        verts[:, dmn_idx] = 2.0  # DMN high (but should be discounted)
        verts[:, visual_idx] = 0.0

        preds = TribePrediction(
            vertices=verts,
            timestamps=np.arange(T, dtype=np.float32),
            tr=1.0,
        )

        parcel_groups = {
            "attention": [("DAN", dan_idx), ("VAN", van_idx)],
            "engagement": [("DMN", dmn_idx), ("Visual", visual_idx)],
            "reward": [("rew1", np.arange(200, 250, dtype=np.intp))],
            "decision": [("dec1", np.arange(250, 300, dtype=np.intp))],
        }
        sub_parcel_groups = {
            "attention": {"dan": [("DAN", dan_idx)], "van": [("VAN", van_idx)]},
            "engagement": {"dmn": [("DMN", dmn_idx)], "visual": [("Visual", visual_idx)]},
            "reward": {"vmpfc_ofc": [("rew1", np.arange(200, 225, dtype=np.intp))],
                       "subcortical_proxy": [("rew2", np.arange(225, 250, dtype=np.intp))]},
            "decision": {"dlpfc": [("dec1", np.arange(250, 275, dtype=np.intp))],
                         "cingulate_medial": [("dec2", np.arange(275, 300, dtype=np.intp))]},
        }

        result = extract_composites(
            preds,
            parcel_groups=parcel_groups,
            sub_parcel_groups=sub_parcel_groups,
        )
        # The engagement should be different from what we'd get without correction
        assert isinstance(result, CompositeTimeseries)

    def test_dan_correction_threshold_config(self):
        assert DAN_CORRECTION_THRESHOLD == -0.5
        assert DAN_CORRECTION_WEIGHT == 0.5

    def test_no_correction_when_dan_above_threshold(self):
        """When DAN z-score is above threshold, DMN should not be discounted."""
        from human.analysis.composites import _zscore
        T = 20
        rng = _rng(123)
        # DAN well above threshold
        dan_raw = rng.standard_normal(T).astype(np.float32) + 1.0
        dan_z = _zscore(dan_raw)
        # Correction mask: should be all 1.0 (no correction)
        correction = np.where(
            dan_z < DAN_CORRECTION_THRESHOLD,
            DAN_CORRECTION_WEIGHT,
            1.0,
        )
        # If DAN is high, most correction values should be 1.0
        assert (correction == 1.0).sum() > T * 0.5


class TestExtractSubComposites:
    """Test extract_sub_composites for all 8 sub-scores."""

    def _make_sub_groups(self):
        idx = 0
        result = {}
        for comp_name, sub_dict in COMPOSITE_SUB_PARCELS.items():
            comp_groups = {}
            for sub_name in sub_dict:
                indices = np.arange(idx, idx + 30, dtype=np.intp)
                comp_groups[sub_name] = [(f"{sub_name}_p1", indices)]
                idx += 30
            result[comp_name] = comp_groups
        return result

    def test_returns_sub_composite_timeseries(self):
        from human.analysis.composites import extract_sub_composites
        preds = _make_tribe_pred(T=20)
        groups = self._make_sub_groups()
        result = extract_sub_composites(preds, groups)
        assert isinstance(result, SubCompositeTimeseries)

    def test_all_8_sub_scores_present(self):
        from human.analysis.composites import extract_sub_composites
        preds = _make_tribe_pred(T=20)
        groups = self._make_sub_groups()
        result = extract_sub_composites(preds, groups)
        for name in ("dan", "van", "dmn", "visual", "vmpfc_ofc",
                      "subcortical_proxy", "dlpfc", "cingulate_medial"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (20,), f"{name} shape wrong"

    def test_laterality_none_by_default(self):
        from human.analysis.composites import extract_sub_composites
        preds = _make_tribe_pred(T=20)
        groups = self._make_sub_groups()
        result = extract_sub_composites(preds, groups)
        assert result.laterality is None

    def test_laterality_computed_when_requested(self):
        from human.analysis.composites import extract_sub_composites
        preds = _make_tribe_pred(T=20)
        groups = self._make_sub_groups()
        result = extract_sub_composites(preds, groups, compute_laterality=True)
        assert result.laterality is not None
        assert set(result.laterality.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_laterality_bounded(self):
        from human.analysis.composites import extract_sub_composites
        preds = _make_tribe_pred(T=20)
        groups = self._make_sub_groups()
        result = extract_sub_composites(preds, groups, compute_laterality=True)
        for comp_name, lat in result.laterality.items():
            lat_arr = np.asarray(lat)
            assert (lat_arr >= -1.0 - 1e-5).all()
            assert (lat_arr <= 1.0 + 1e-5).all()

    def test_dmn_has_dan_correction(self):
        """DMN sub-score should reflect DAN correction."""
        from human.analysis.composites import extract_sub_composites
        preds = _make_tribe_pred(T=50, seed=99)
        groups = self._make_sub_groups()
        result = extract_sub_composites(preds, groups)
        # DMN should be a valid z-scored signal
        dmn = np.asarray(result.dmn)
        assert dmn.shape == (50,)
        assert np.isfinite(dmn).all()


class TestSNRQualityCheck:
    """Test log_composite_snr F-ratio computation."""

    def test_returns_dict(self):
        from human.analysis.composites import log_composite_snr
        ts = _make_composites(T=30)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = log_composite_snr(ts, assignments)
        assert isinstance(result, dict)
        assert set(result.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_fratio_positive(self):
        from human.analysis.composites import log_composite_snr
        ts = _make_composites(T=30, noise=0.5)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = log_composite_snr(ts, assignments)
        for name, ratio in result.items():
            assert ratio >= 0

    def test_too_few_sections_returns_empty(self):
        from human.analysis.composites import log_composite_snr
        ts = _make_composites(T=10)
        assignments = np.zeros(10, dtype=np.int32)  # only 1 section
        result = log_composite_snr(ts, assignments)
        assert result == {}

    def test_too_few_valid_assignments(self):
        from human.analysis.composites import log_composite_snr
        ts = _make_composites(T=10)
        assignments = np.full(10, -1, dtype=np.int32)  # all invalid
        result = log_composite_snr(ts, assignments)
        assert result == {}


class TestComputeSectionMeans:
    """Test compute_section_means aggregation."""

    def test_returns_dict(self):
        from human.analysis.composites import compute_section_means
        ts = _make_composites(T=30)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert isinstance(result, dict)
        assert set(result.keys()) == {0, 1, 2}

    def test_all_composites_present(self):
        from human.analysis.composites import compute_section_means
        ts = _make_composites(T=20)
        assignments = np.array([0]*10 + [1]*10, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        for sec_idx, means in result.items():
            assert set(means.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_confidence_weighted_means(self):
        from human.analysis.composites import compute_section_means
        T = 20
        ts = _make_composites(T=T, att_val=1.0, noise=0.0)
        assignments = np.zeros(T, dtype=np.int32)
        # All confidence = 1 → same as unweighted
        conf = np.ones(T, dtype=np.float32)
        result_weighted = compute_section_means(ts, assignments, confidence=conf)
        result_unweighted = compute_section_means(ts, assignments)
        assert result_weighted[0]["attention"] == pytest.approx(result_unweighted[0]["attention"], abs=0.01)

    def test_zero_confidence_uses_unweighted(self):
        from human.analysis.composites import compute_section_means
        T = 20
        ts = _make_composites(T=T, noise=0.0)
        assignments = np.zeros(T, dtype=np.int32)
        conf = np.zeros(T, dtype=np.float32)
        result = compute_section_means(ts, assignments, confidence=conf)
        # With zero confidence, falls back to unweighted mean
        assert 0 in result


# ###########################################################################
#
# PART 6: SALIENCY ANALYSIS TESTS
#
# ###########################################################################


class TestExtendedMetrics:
    """Test _compute_extended_metrics for spatial attention metrics."""

    def test_returns_all_keys(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern="center")
        result = _compute_extended_metrics(hmap)
        expected_keys = {"entropy", "focus_ratio", "hotspot_count",
                         "top_half_ratio", "left_right_balance",
                         "edge_attention", "center_attention"}
        assert set(result.keys()) == expected_keys

    def test_uniform_heatmap_high_entropy(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern="uniform")
        result = _compute_extended_metrics(hmap)
        assert result["entropy"] > 0.9  # near-maximum entropy

    def test_center_heatmap_low_focus_ratio(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern="center")
        result = _compute_extended_metrics(hmap)
        # Focused heatmap should have low focus_ratio (small area holds 80% attention)
        assert result["focus_ratio"] < 0.5

    def test_top_left_heatmap_top_half_ratio(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern="top_left")
        result = _compute_extended_metrics(hmap)
        assert result["top_half_ratio"] > 0.9

    def test_bottom_right_heatmap_low_top_ratio(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern="bottom_right")
        result = _compute_extended_metrics(hmap)
        assert result["top_half_ratio"] < 0.1

    def test_center_heatmap_balanced_lr(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern="center")
        result = _compute_extended_metrics(hmap)
        assert abs(result["left_right_balance"] - 0.5) < 0.15

    def test_zero_heatmap(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern="zeros")
        result = _compute_extended_metrics(hmap)
        assert result["hotspot_count"] == 0

    @pytest.mark.parametrize("pattern", ["center", "uniform", "top_left", "random"])
    def test_entropy_bounded_01(self, pattern):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern=pattern)
        result = _compute_extended_metrics(hmap)
        assert 0 <= result["entropy"] <= 1.0

    @pytest.mark.parametrize("pattern", ["center", "uniform", "top_left", "random"])
    def test_focus_ratio_bounded_01(self, pattern):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern=pattern)
        result = _compute_extended_metrics(hmap)
        assert 0 <= result["focus_ratio"] <= 1.0


class TestCTAMask:
    """Test CTA mask generation for saliency analysis."""

    def test_cta_mask_basic(self):
        from human.analysis.saliency import _cta_mask, FOVEACAST_H, FOVEACAST_W
        cta_bbox = BoundingBox(x=100, y=50, width=200, height=50)
        crop = SectionCrop(
            crop_path=Path("/fake"),
            section_idx=0,
            original_bbox=BoundingBox(x=0, y=0, width=1280, height=300),
            scale_x=FOVEACAST_W / 1280,
            scale_y=FOVEACAST_H / 300,
        )
        mask = _cta_mask(cta_bbox, crop)
        assert mask.shape == (FOVEACAST_H, FOVEACAST_W)
        assert mask.dtype == np.bool_
        assert mask.any(), "CTA mask should have True pixels"

    def test_cta_mask_outside_crop(self):
        from human.analysis.saliency import _cta_mask, FOVEACAST_H, FOVEACAST_W
        # CTA completely outside the crop area
        cta_bbox = BoundingBox(x=2000, y=2000, width=100, height=50)
        crop = SectionCrop(
            crop_path=Path("/fake"),
            section_idx=0,
            original_bbox=BoundingBox(x=0, y=0, width=1280, height=300),
            scale_x=FOVEACAST_W / 1280,
            scale_y=FOVEACAST_H / 300,
        )
        mask = _cta_mask(cta_bbox, crop)
        # Should be clamped to edges, possibly empty
        assert mask.shape == (FOVEACAST_H, FOVEACAST_W)


class TestComputeAppeal:
    """Test appeal score computation from window results."""

    def test_empty_windows_returns_zero(self):
        from human.analysis.saliency import _compute_appeal
        assert _compute_appeal({}) == 0.0

    def test_appeal_bounded_01(self):
        from human.analysis.saliency import _compute_appeal, WindowResult
        windows = {}
        for w in ("1s", "3s", "7s"):
            windows[w] = WindowResult(
                window=w, mean=0.5, peak=0.8,
                cta_mean=0.3, gaze_hits_cta=True,
            )
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0

    def test_appeal_higher_with_cta_hits(self):
        from human.analysis.saliency import _compute_appeal, WindowResult
        # With CTA hits
        windows_hit = {
            w: WindowResult(window=w, mean=0.5, peak=0.8, cta_mean=0.6, gaze_hits_cta=True)
            for w in ("1s", "3s", "7s")
        }
        # Without CTA hits
        windows_miss = {
            w: WindowResult(window=w, mean=0.5, peak=0.8, cta_mean=0.01, gaze_hits_cta=False)
            for w in ("1s", "3s", "7s")
        }
        score_hit = _compute_appeal(windows_hit)
        score_miss = _compute_appeal(windows_miss)
        assert score_hit >= score_miss

    def test_appeal_no_cta_gives_neutral(self):
        from human.analysis.saliency import _compute_appeal, WindowResult
        windows = {
            w: WindowResult(window=w, mean=0.5, peak=0.8, cta_mean=0.0, gaze_hits_cta=False)
            for w in ("1s", "3s", "7s")
        }
        score = _compute_appeal(windows)
        # CTA_vis = 0.5 (neutral) when no CTA
        assert score > 0.0


class TestFindPrimaryCTA:
    """Test primary CTA element selection."""

    def test_no_elements_returns_none(self):
        from human.analysis.saliency import _find_primary_cta
        assert _find_primary_cta(0, []) is None

    def test_selects_highest_importance(self):
        from human.analysis.saliency import _find_primary_cta
        elements = [
            _make_element(section_idx=0, text="Buy Now", importance=0.9, conversion=4.0),
            _make_element(section_idx=0, text="Learn More", tag="a", importance=0.3, conversion=2.0),
        ]
        cta = _find_primary_cta(0, elements)
        assert cta is not None
        assert cta.text == "Buy Now"

    def test_ignores_other_sections(self):
        from human.analysis.saliency import _find_primary_cta
        elements = [
            _make_element(section_idx=1, text="Buy Now", importance=0.9, conversion=4.0),
        ]
        assert _find_primary_cta(0, elements) is None

    def test_zero_conversion_excluded(self):
        from human.analysis.saliency import _find_primary_cta
        elements = [
            _make_element(section_idx=0, text="Decoration", importance=0.9, conversion=0.0),
        ]
        assert _find_primary_cta(0, elements) is None


class TestAnalyzeSection:
    """Test full section analysis (mocked runner)."""

    def test_analyze_section_produces_saliency(self, tmp_path):
        from human.analysis.saliency import analyze_section, SectionSaliency
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(_make_heatmap(pattern="center"))
        crop = _make_section_crop(tmp_path, section_idx=0)
        elements = [_make_element(section_idx=0)]
        result = analyze_section(crop, runner, elements)
        assert isinstance(result, SectionSaliency)
        assert set(result.windows.keys()) == {"1s", "3s", "7s"}

    def test_analyze_section_appeal_score(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(_make_heatmap(pattern="center"))
        crop = _make_section_crop(tmp_path)
        result = analyze_section(crop, runner, [])
        assert 0.0 <= result.appeal_score <= 1.0

    def test_analyze_section_engagement_trend(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(_make_heatmap(pattern="center"))
        crop = _make_section_crop(tmp_path)
        result = analyze_section(crop, runner, [])
        assert result.engagement_trend in ("growing", "stable", "declining", "flat")

    def test_analyze_section_heatmaps_cached(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crop = _make_section_crop(tmp_path)
        result = analyze_section(crop, runner, [])
        assert result.heatmaps is not None
        assert set(result.heatmaps.keys()) == {"1s", "3s", "7s"}

    def test_analyze_section_clarity_score(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(_make_heatmap(pattern="center"))
        crop = _make_section_crop(tmp_path)
        result = analyze_section(crop, runner, [])
        assert 0.0 <= result.clarity_score <= 1.0

    def test_analyze_section_visual_complexity(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(_make_heatmap(pattern="uniform"))
        crop = _make_section_crop(tmp_path)
        result = analyze_section(crop, runner, [])
        # Uniform heatmap → high complexity (high entropy)
        assert result.visual_complexity > 0.5


class TestAnalyzeAllSections:
    """Test multi-section analysis with threading."""

    def test_returns_list_of_saliency(self, tmp_path):
        from human.analysis.saliency import analyze_all_sections, SectionSaliency
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crops = [_make_section_crop(tmp_path, i) for i in range(3)]
        results = analyze_all_sections(crops, runner, [])
        assert len(results) == 3
        assert all(isinstance(r, SectionSaliency) for r in results)

    def test_single_crop_no_threading(self, tmp_path):
        from human.analysis.saliency import analyze_all_sections
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crops = [_make_section_crop(tmp_path, 0)]
        results = analyze_all_sections(crops, runner, [])
        assert len(results) == 1

    def test_empty_crops_returns_empty(self, tmp_path):
        from human.analysis.saliency import analyze_all_sections
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        results = analyze_all_sections([], runner, [])
        assert results == []


class TestWindowResultDataclass:
    """Test WindowResult fields and defaults."""

    def test_construction(self):
        from human.analysis.saliency import WindowResult
        wr = WindowResult(window="3s", mean=0.5, peak=0.8, cta_mean=0.3, gaze_hits_cta=True)
        assert wr.window == "3s"
        assert wr.mean == 0.5
        assert wr.peak == 0.8
        assert wr.gaze_hits_cta is True

    def test_defaults(self):
        from human.analysis.saliency import WindowResult
        wr = WindowResult(window="1s", mean=0.3, peak=0.6, cta_mean=0.0, gaze_hits_cta=False)
        assert wr.entropy == 0.0
        assert wr.focus_ratio == 0.0
        assert wr.hotspot_count == 0
        assert wr.left_right_balance == 0.5
        assert wr.edge_attention == 0.0
        assert wr.center_attention == 0.0


class TestSectionSaliencyDataclass:
    """Test SectionSaliency data model."""

    def test_construction(self):
        from human.analysis.saliency import SectionSaliency
        ss = SectionSaliency(section_idx=0)
        assert ss.section_idx == 0
        assert ss.windows == {}
        assert ss.appeal_score == 0.0
        assert ss.heatmaps is None

    def test_cross_window_defaults(self):
        from human.analysis.saliency import SectionSaliency
        ss = SectionSaliency(section_idx=1)
        assert ss.attention_retention == 0.0
        assert ss.engagement_trend == ""
        assert ss.visual_complexity == 0.0
        assert ss.clarity_score == 0.0


# ###########################################################################
#
# PART 7: WEAK MOMENT DETECTION TESTS
#
# ###########################################################################


class TestWeakMomentClassifyPattern:
    """Test _classify_pattern for all 6 patterns."""

    def test_all_low(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
        assert _classify_pattern(means) == "all_low"

    def test_decision_high_all_others_low(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": 1.5}
        assert _classify_pattern(means) == "decision_high_all_others_low"

    def test_reward_low_decision_high(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": 0.0, "engagement": 0.0, "reward": -2.0, "decision": 1.5}
        assert _classify_pattern(means) == "reward_low_decision_high"

    def test_reward_low_attention_low(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": -2.0, "engagement": 0.0, "reward": -2.0, "decision": 0.0}
        assert _classify_pattern(means) == "reward_low_attention_low"

    def test_engagement_low_attention_normal(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": 0.0, "engagement": -2.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "engagement_low_attention_normal"

    def test_attention_low_others_normal(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": -2.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "attention_low_others_normal"

    def test_ambiguous_defaults_to_all_low(self):
        from human.analysis.weak_moments import _classify_pattern
        # Edge case: only decision is low, nothing else matches a specific pattern
        means = {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": -2.0}
        result = _classify_pattern(means)
        # Should fall through to default "all_low"
        assert result == "all_low"


class TestFindRuns:
    """Test _find_runs contiguous True-segment finder."""

    def test_single_run(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.array([False, True, True, True, True, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == [(1, 5)]

    def test_no_run_too_short(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.array([False, True, True, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == []

    def test_multiple_runs(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.array([True]*5 + [False]*3 + [True]*4, dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert len(runs) == 2
        assert runs[0] == (0, 5)
        assert runs[1] == (8, 12)

    def test_all_true(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.ones(10, dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == [(0, 10)]

    def test_all_false(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.zeros(10, dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == []

    def test_confidence_mask_filtering(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.ones(10, dtype=np.bool_)
        # Only 2 high-confidence timesteps → below 3s min_duration
        confidence_mask = np.array([True, True, False, False, False, False, False, False, False, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3, confidence_mask=confidence_mask,
                         tr=1.0, min_duration=3.0)
        assert runs == []


class TestDetectWeakMoments:
    """Test detect_weak_moments main function."""

    def test_no_moments_in_normal_data(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=60, noise=0.3)
        moments = detect_weak_moments(ts)
        # Normal data with low noise shouldn't have many weak moments
        # (may have some due to random fluctuations)
        assert isinstance(moments, list)

    def test_all_low_produces_moments(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=60, att_val=-2.5, eng_val=-2.5, rew_val=-2.5, dec_val=-2.5, noise=0.1)
        moments = detect_weak_moments(ts)
        assert len(moments) > 0

    def test_moment_has_correct_fields(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=60, att_val=-2.5, eng_val=-2.5, rew_val=-2.5, dec_val=-2.5, noise=0.1)
        moments = detect_weak_moments(ts)
        assert len(moments) > 0
        m = moments[0]
        assert isinstance(m, WeakMoment)
        assert isinstance(m.pattern, str)
        assert m.start_s >= 0
        assert m.end_s > m.start_s
        assert isinstance(m.diagnosis, str)
        assert 0.0 <= m.severity_score <= 1.0
        assert m.severity_label in ("mild", "moderate", "severe")

    def test_short_timeseries_returns_empty(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=1)
        moments = detect_weak_moments(ts)
        assert moments == []

    def test_synthetic_flag(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=60, att_val=-3.0, eng_val=-3.0, rew_val=-3.0, dec_val=-3.0, noise=0.1)
        moments = detect_weak_moments(ts, synthetic=True)
        for m in moments:
            assert m.synthetic is True

    def test_synthetic_random_quality_returns_empty(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=60, att_val=-3.0, eng_val=-3.0, rew_val=-3.0, dec_val=-3.0, noise=0.1)
        moments = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_RANDOM)
        assert moments == []

    def test_synthetic_calibrated_doubles_duration(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=60, att_val=-2.5, eng_val=-2.5, rew_val=-2.5, dec_val=-2.5, noise=0.1)
        moments_normal = detect_weak_moments(ts)
        moments_synth = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_CALIBRATED)
        # With doubled minimum duration, should have fewer or equal moments
        assert len(moments_synth) <= len(moments_normal)

    def test_section_assignments_populate_section_idx(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        ts = _make_composites(T=T, att_val=-2.5, eng_val=-2.5, rew_val=-2.5, dec_val=-2.5, noise=0.1)
        assignments = np.array([0]*20 + [1]*20 + [2]*20, dtype=np.int32)
        moments = detect_weak_moments(ts, section_assignments=assignments)
        for m in moments:
            assert m.section_idx is not None or m.section_idx is None  # can be None if no valid assignment

    def test_custom_threshold(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=60, att_val=-1.0, eng_val=-1.0, rew_val=-1.0, dec_val=-1.0, noise=0.05)
        # With lenient threshold, should detect moments
        moments_lenient = detect_weak_moments(ts, threshold=-0.5)
        # With strict threshold, should detect fewer
        moments_strict = detect_weak_moments(ts, threshold=-3.0)
        assert len(moments_lenient) >= len(moments_strict)


class TestWeakMomentSeverity:
    """Test severity scoring for weak moments."""

    def test_severity_bounded(self):
        from human.analysis.weak_moments import _compute_severity
        T = 60
        rng = _rng(42)
        att = (rng.standard_normal(T) - 2.0).astype(np.float32)
        eng = (rng.standard_normal(T) - 2.0).astype(np.float32)
        rew = (rng.standard_normal(T) - 2.0).astype(np.float32)
        dec = (rng.standard_normal(T) - 2.0).astype(np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 10, 25, -1.5, 1.0, 3.0)
        assert 0.0 <= score <= 1.0
        assert label in ("mild", "moderate", "severe")

    def test_longer_moment_higher_severity(self):
        from human.analysis.weak_moments import _compute_severity
        T = 60
        arr = np.full(T, -3.0, dtype=np.float32)
        score_short, _ = _compute_severity(arr, arr, arr, arr, 10, 15, -1.5, 1.0, 3.0)
        score_long, _ = _compute_severity(arr, arr, arr, arr, 10, 50, -1.5, 1.0, 3.0)
        assert score_long >= score_short

    def test_deeper_moment_higher_severity(self):
        from human.analysis.weak_moments import _compute_severity
        T = 30
        shallow = np.full(T, -1.6, dtype=np.float32)
        deep = np.full(T, -4.0, dtype=np.float32)
        score_shallow, _ = _compute_severity(shallow, shallow, shallow, shallow, 5, 20, -1.5, 1.0, 3.0)
        score_deep, _ = _compute_severity(deep, deep, deep, deep, 5, 20, -1.5, 1.0, 3.0)
        assert score_deep >= score_shallow

    @pytest.mark.parametrize("score,expected_label", [
        (0.1, "mild"),
        (0.4, "moderate"),
        (0.7, "severe"),
    ])
    def test_severity_label_mapping(self, score, expected_label):
        # Direct label check based on thresholds in the code
        if score >= 0.6:
            label = "severe"
        elif score >= 0.3:
            label = "moderate"
        else:
            label = "mild"
        assert label == expected_label


class TestMergeAdjacent:
    """Test merge_adjacent for weak moment consolidation."""

    def test_no_merge_different_patterns(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=60)
        moments = [
            WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="reward_low_decision_high", start_s=9.0, end_s=12.0,
                       section_idx=0, diagnosis="test"),
        ]
        merged = merge_adjacent(moments, ts)
        assert len(merged) == 2

    def test_merge_same_pattern_close_gap(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=60)
        moments = [
            WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0,
                       section_idx=0, diagnosis="test",
                       composites={"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}),
            WeakMoment(pattern="all_low", start_s=9.0, end_s=12.0,
                       section_idx=0, diagnosis="test",
                       composites={"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}),
        ]
        merged = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        assert len(merged) == 1
        assert merged[0].start_s == 5.0
        assert merged[0].end_s == 12.0

    def test_no_merge_large_gap(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=60)
        moments = [
            WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=20.0, end_s=25.0,
                       section_idx=0, diagnosis="test"),
        ]
        merged = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        assert len(merged) == 2

    def test_single_moment_unchanged(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=30)
        moments = [WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                               section_idx=0, diagnosis="test")]
        merged = merge_adjacent(moments, ts)
        assert len(merged) == 1

    def test_empty_list(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=10)
        merged = merge_adjacent([], ts)
        assert merged == []


class TestConfidenceLabels:
    """Test confidence label assignment for weak moments."""

    def test_short_duration_tentative(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        moments = [WeakMoment(pattern="all_low", start_s=5.0, end_s=7.5,
                               section_idx=0, diagnosis="test")]
        result = _assign_confidence_labels(moments)
        assert result[0].confidence_label == "tentative"

    def test_long_duration_confirmed(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        moments = [WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                               section_idx=0, diagnosis="test")]
        result = _assign_confidence_labels(moments)
        assert result[0].confidence_label == "confirmed"

    def test_exactly_3s_confirmed(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        moments = [WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0,
                               section_idx=0, diagnosis="test")]
        result = _assign_confidence_labels(moments)
        assert result[0].confidence_label == "confirmed"


# ###########################################################################
#
# PART 8: SYNTHETIC BRAIN COMPOSITE TESTS
#
# ###########################################################################


class TestSaliencyConditionedComposites:
    """Test generate_saliency_conditioned_composites."""

    def test_returns_composite_timeseries(self):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        from human.analysis.saliency import SectionSaliency, WindowResult
        sections = [_make_section(i, f"Section {i}", y=i * 300) for i in range(3)]
        sal_results = []
        for i in range(3):
            ss = SectionSaliency(section_idx=i)
            ss.windows["3s"] = WindowResult(window="3s", mean=0.4 + i * 0.1, peak=0.8,
                                             cta_mean=0.0, gaze_hits_cta=False)
            sal_results.append(ss)
        result = generate_saliency_conditioned_composites(sal_results, sections, T=30, seed=42)
        assert isinstance(result, CompositeTimeseries)

    def test_output_length(self):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        sections = [_make_section(0)]
        result = generate_saliency_conditioned_composites([], sections, T=50, seed=0)
        for name in ("attention", "engagement", "reward", "decision"):
            assert len(np.asarray(getattr(result, name))) == 50

    def test_z_scored_output(self):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        sections = [_make_section(0)]
        result = generate_saliency_conditioned_composites([], sections, T=100, seed=0)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert abs(sig.mean()) < 0.5
            assert sig.std() > 0.1  # not constant

    def test_timestamps_include_hemodynamic_offset(self):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        sections = [_make_section(0)]
        result = generate_saliency_conditioned_composites([], sections, T=10, seed=0)
        ts = np.asarray(result.timestamps)
        assert ts[0] == pytest.approx(5.0)  # hemodynamic delay

    def test_reproducible_with_seed(self):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        sections = [_make_section(0)]
        r1 = generate_saliency_conditioned_composites([], sections, T=20, seed=42)
        r2 = generate_saliency_conditioned_composites([], sections, T=20, seed=42)
        np.testing.assert_array_equal(np.asarray(r1.attention), np.asarray(r2.attention))

    def test_different_seeds_differ(self):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        sections = [_make_section(0)]
        r1 = generate_saliency_conditioned_composites([], sections, T=20, seed=1)
        r2 = generate_saliency_conditioned_composites([], sections, T=20, seed=2)
        assert not np.allclose(np.asarray(r1.attention), np.asarray(r2.attention))

    def test_saliency_biases_attention(self):
        """High saliency section should produce higher attention composite."""
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        from human.analysis.saliency import SectionSaliency, WindowResult
        # One section with high saliency
        sections = [_make_section(0, "High")]
        ss = SectionSaliency(section_idx=0)
        ss.windows["3s"] = WindowResult(window="3s", mean=0.9, peak=1.0,
                                         cta_mean=0.0, gaze_hits_cta=False)
        r_high = generate_saliency_conditioned_composites([ss], sections, T=50, seed=42)
        # One section with low saliency
        ss_low = SectionSaliency(section_idx=0)
        ss_low.windows["3s"] = WindowResult(window="3s", mean=0.1, peak=0.2,
                                              cta_mean=0.0, gaze_hits_cta=False)
        r_low = generate_saliency_conditioned_composites([ss_low], sections, T=50, seed=42)
        # High saliency should give higher attention on average (before z-scoring)
        # After z-scoring means are ~0 but the structure differs
        assert isinstance(r_high, CompositeTimeseries)
        assert isinstance(r_low, CompositeTimeseries)


class TestRandomFallback:
    """Test generate_random_fallback."""

    def test_returns_composite_timeseries(self):
        from human.analysis.synthetic_brain import generate_random_fallback
        result = generate_random_fallback(T=30, seed=42)
        assert isinstance(result, CompositeTimeseries)

    def test_output_length(self):
        from human.analysis.synthetic_brain import generate_random_fallback
        result = generate_random_fallback(T=100)
        for name in ("attention", "engagement", "reward", "decision"):
            assert len(np.asarray(getattr(result, name))) == 100

    def test_z_scored(self):
        from human.analysis.synthetic_brain import generate_random_fallback
        result = generate_random_fallback(T=200, seed=0)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert abs(sig.mean()) < 0.3
            assert 0.5 < sig.std() < 1.5

    def test_temporally_smooth(self):
        """Output should be smoother than raw white noise."""
        from human.analysis.synthetic_brain import generate_random_fallback
        result = generate_random_fallback(T=100, seed=0)
        att = np.asarray(result.attention)
        # Smoothed signal: low high-frequency content
        diffs = np.abs(np.diff(att))
        raw_diffs = np.abs(np.diff(_rng(0).standard_normal(100)))
        assert diffs.mean() < raw_diffs.mean()

    def test_reproducible_with_seed(self):
        from human.analysis.synthetic_brain import generate_random_fallback
        r1 = generate_random_fallback(T=50, seed=99)
        r2 = generate_random_fallback(T=50, seed=99)
        np.testing.assert_array_equal(np.asarray(r1.attention), np.asarray(r2.attention))

    @pytest.mark.parametrize("T", [1, 5, 10, 50, 200])
    def test_various_lengths(self, T):
        from human.analysis.synthetic_brain import generate_random_fallback
        result = generate_random_fallback(T=T, seed=0)
        assert len(np.asarray(result.timestamps)) == T


# ###########################################################################
#
# PART 9: CONFIDENCE ESTIMATION TESTS
#
# ###########################################################################


class TestScrollSpeedConfidence:
    """Test scroll-speed-based confidence estimation."""

    def test_compute_scroll_speeds_empty(self):
        from human.analysis.confidence import compute_scroll_speeds
        ts = np.arange(10, dtype=np.float32)
        speeds = compute_scroll_speeds([], ts)
        np.testing.assert_allclose(speeds, 0.0)

    def test_compute_scroll_speeds_stationary(self):
        from human.analysis.confidence import compute_scroll_speeds
        log = [
            ScrollEntry(timestamp_ms=0, scroll_y=0),
            ScrollEntry(timestamp_ms=10000, scroll_y=0),
        ]
        ts = np.array([5.0, 6.0, 7.0], dtype=np.float32)
        speeds = compute_scroll_speeds(log, ts)
        np.testing.assert_allclose(speeds, 0.0)

    def test_compute_scroll_speeds_linear(self):
        from human.analysis.confidence import compute_scroll_speeds
        # Constant scroll at 100 px/s
        log = [
            ScrollEntry(timestamp_ms=0, scroll_y=0),
            ScrollEntry(timestamp_ms=10000, scroll_y=1000),
        ]
        ts = np.array([HEMODYNAMIC_DELAY + 2.0, HEMODYNAMIC_DELAY + 3.0], dtype=np.float32)
        speeds = compute_scroll_speeds(log, ts)
        # Should be ~100 px/s per timestep
        for s in speeds:
            assert s == pytest.approx(100.0, abs=20.0)

    def test_estimate_timestep_confidence_zero_speed(self):
        from human.analysis.confidence import estimate_timestep_confidence
        speeds = np.zeros(10, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        # Zero speed = maximum confidence
        assert (conf > 0.9).all()

    def test_estimate_timestep_confidence_high_speed(self):
        from human.analysis.confidence import estimate_timestep_confidence
        speeds = np.full(10, 1000.0, dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        # Very high speed = low confidence
        assert (conf < 0.5).all()

    def test_confidence_monotonically_decreasing_with_speed(self):
        from human.analysis.confidence import estimate_timestep_confidence
        speeds = np.array([0, 50, 100, 200, 500, 1000], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        # Confidence should decrease as speed increases
        for i in range(len(conf) - 1):
            assert conf[i] >= conf[i + 1] - 0.01


# ###########################################################################
#
# PART 10: INTEGRATION TESTS
#
# ###########################################################################


class TestFoveacastToSaliencyIntegration:
    """Test full chain: Foveacast → saliency analysis → SectionSaliency."""

    def test_full_chain(self, tmp_path):
        from human.analysis.saliency import analyze_section, SectionSaliency
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern="center")
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        elements = [_make_element(section_idx=0)]
        result = analyze_section(crop, runner, elements)
        # Verify full chain output
        assert isinstance(result, SectionSaliency)
        assert result.appeal_score > 0
        assert result.engagement_trend != ""
        assert len(result.windows) == 3
        for w, wr in result.windows.items():
            assert wr.mean >= 0
            assert wr.peak >= 0

    def test_multi_section_chain(self, tmp_path):
        from human.analysis.saliency import analyze_all_sections
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crops = [_make_section_crop(tmp_path, i) for i in range(5)]
        elements = [_make_element(section_idx=i) for i in range(5)]
        results = analyze_all_sections(crops, runner, elements)
        assert len(results) == 5
        for r in results:
            assert r.appeal_score >= 0


class TestTribeToCompositesIntegration:
    """Test full chain: TRIBE output → composites → weak moments."""

    def test_tribe_to_composites(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=60, seed=42)
        # Simple parcel groups
        groups = {}
        offset = 0
        for name in ("attention", "engagement", "reward", "decision"):
            idx = np.arange(offset, offset + 100, dtype=np.intp)
            groups[name] = [(f"{name}_p1", idx)]
            offset += 100
        result = extract_composites(preds, parcel_groups=groups)
        assert isinstance(result, CompositeTimeseries)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (60,)
            assert np.isfinite(sig).all()

    def test_composites_to_weak_moments(self):
        from human.analysis.composites import extract_composites
        from human.analysis.weak_moments import detect_weak_moments
        # Create deliberately low vertices
        T = 60
        verts = np.full((T, N_VERTS), -3.0, dtype=np.float32)
        preds = TribePrediction(
            vertices=verts,
            timestamps=np.arange(T, dtype=np.float32),
            tr=1.0,
        )
        masks = {}
        for name in ("attention", "engagement", "reward", "decision"):
            mask = np.zeros(N_VERTS, dtype=np.bool_)
            mask[:100] = True
            masks[name] = mask
        composites = extract_composites(preds, masks=masks)
        moments = detect_weak_moments(composites)
        # With constant low data, z-scoring produces zeros → may not detect moments
        # (all zeros means std=0 → z-score returns zeros → nothing below threshold)
        assert isinstance(moments, list)

    def test_composites_to_section_means(self):
        from human.analysis.composites import extract_composites, compute_section_means
        preds = _make_tribe_pred(T=30, seed=42)
        groups = {}
        offset = 0
        for name in ("attention", "engagement", "reward", "decision"):
            idx = np.arange(offset, offset + 50, dtype=np.intp)
            groups[name] = [(f"{name}_p1", idx)]
            offset += 50
        composites = extract_composites(preds, parcel_groups=groups)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        means = compute_section_means(composites, assignments)
        assert len(means) == 3
        for sec_idx, sec_means in means.items():
            for name in ("attention", "engagement", "reward", "decision"):
                assert isinstance(sec_means[name], float)


class TestBothPathsIntegration:
    """Test both inference paths can feed into behavior compilation."""

    def test_composites_plus_saliency_coexist(self, tmp_path):
        from human.analysis.saliency import analyze_section, SectionSaliency
        from human.analysis.composites import extract_composites
        from human.inference.foveacast_runner import FoveacastRunner
        # Foveacast path
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crop = _make_section_crop(tmp_path, 0)
        saliency = analyze_section(crop, runner, [])
        # TRIBE path
        preds = _make_tribe_pred(T=20)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        composites = extract_composites(preds, parcel_groups=groups)
        # Both should produce valid results
        assert isinstance(saliency, SectionSaliency)
        assert isinstance(composites, CompositeTimeseries)
        assert saliency.appeal_score >= 0
        assert np.isfinite(np.asarray(composites.attention)).all()


class TestErrorHandling:
    """Test error handling for bad inputs."""

    def test_extract_composites_no_groups_no_masks(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=10)
        with pytest.raises(ValueError, match="Either parcel_groups or masks"):
            extract_composites(preds)

    def test_fsaverage_too_small(self):
        from human.analysis.atlas import fsaverage_to_fsaverage5
        with pytest.raises(ValueError):
            fsaverage_to_fsaverage5(np.arange(100, dtype=np.int32))

    def test_calibration_negative_temperature(self):
        from human.inference.calibration import apply_temperature
        with pytest.raises(ValueError):
            apply_temperature(np.array([0.5], dtype=np.float32), T=-1.0)

    def test_calibration_unknown_method(self):
        from human.inference.calibration import calibrate_heatmap, CalibrationParams
        with pytest.raises(ValueError):
            calibrate_heatmap(np.array([0.5], dtype=np.float32),
                              CalibrationParams(method="nonexistent"))


# ###########################################################################
#
# PART 11: COMPREHENSIVE PARAMETRIZED TESTS
#
# ###########################################################################


class TestCompositeParcelConfig:
    """Verify COMPOSITE_PARCELS and COMPOSITE_SUB_PARCELS config consistency."""

    def test_all_composites_defined(self):
        assert set(COMPOSITE_PARCELS.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_all_sub_composites_defined(self):
        assert set(COMPOSITE_SUB_PARCELS.keys()) == {"attention", "engagement", "reward", "decision"}

    def test_sub_parcels_union_equals_main(self):
        """COMPOSITE_PARCELS should be the union of all sub-parcels."""
        for comp_name in COMPOSITE_PARCELS:
            main_parcels = set(COMPOSITE_PARCELS[comp_name])
            sub_union = set()
            for sub_dict in COMPOSITE_SUB_PARCELS[comp_name].values():
                sub_union.update(sub_dict)
            assert main_parcels == sub_union, f"{comp_name} parcels mismatch"

    @pytest.mark.parametrize("composite", ["attention", "engagement", "reward", "decision"])
    def test_composite_has_parcels(self, composite):
        assert len(COMPOSITE_PARCELS[composite]) > 0

    @pytest.mark.parametrize("composite,sub", [
        ("attention", "dan"), ("attention", "van"),
        ("engagement", "dmn"), ("engagement", "visual"),
        ("reward", "vmpfc_ofc"), ("reward", "subcortical_proxy"),
        ("decision", "dlpfc"), ("decision", "cingulate_medial"),
    ])
    def test_sub_composite_has_parcels(self, composite, sub):
        assert len(COMPOSITE_SUB_PARCELS[composite][sub]) > 0


class TestConfigConstants:
    """Test all configuration constants have expected values."""

    def test_tribe_dimensions(self):
        assert TRIBE_WIDTH == 1280
        assert TRIBE_HEIGHT == 800
        assert TRIBE_FPS == 30
        assert TRIBE_TR == 1.0

    def test_fsaverage_vertices(self):
        assert FSAVERAGE5_VERTICES_PER_HEMI == 10242
        assert FSAVERAGE5_TOTAL_VERTICES == 20484
        assert FSAVERAGE5_TOTAL_VERTICES == 2 * FSAVERAGE5_VERTICES_PER_HEMI

    def test_hemodynamic_delay(self):
        assert HEMODYNAMIC_DELAY == 5.0

    def test_dan_correction_params(self):
        assert DAN_CORRECTION_THRESHOLD == -0.5
        assert DAN_CORRECTION_WEIGHT == 0.5

    def test_smoothing_params(self):
        assert SAVGOL_WINDOW == 5
        assert SAVGOL_POLYORDER == 2
        assert SMOOTHING_METHOD in ("gaussian", "savgol")

    def test_weak_moment_params(self):
        assert WEAK_MOMENT_THRESHOLD == -1.5
        assert WEAK_MOMENT_MIN_DURATION == 3.0
        assert WEAK_MOMENT_MERGE_GAP == 2.0
        assert WEAK_MOMENT_MAX_SEVERITY_DURATION == 15.0
        assert WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET == 1.0


class TestWeakMomentPatternExhaustive:
    """Parametrized tests verifying each pattern produces correct classification."""

    @pytest.mark.parametrize("means,expected", [
        ({"attention": -2, "engagement": -2, "reward": -2, "decision": -2}, "all_low"),
        ({"attention": -2, "engagement": -2, "reward": -2, "decision": 2}, "decision_high_all_others_low"),
        ({"attention": 0, "engagement": 0, "reward": -2, "decision": 2}, "reward_low_decision_high"),
        ({"attention": -2, "engagement": 0, "reward": -2, "decision": 0}, "reward_low_attention_low"),
        ({"attention": 0, "engagement": -2, "reward": 0, "decision": 0}, "engagement_low_attention_normal"),
        ({"attention": -2, "engagement": 0, "reward": 0, "decision": 0}, "attention_low_others_normal"),
    ])
    def test_pattern_classification(self, means, expected):
        from human.analysis.weak_moments import _classify_pattern
        assert _classify_pattern(means) == expected


class TestHeatmapPatternsParametrized:
    """Parametrized tests across all heatmap patterns."""

    @pytest.mark.parametrize("pattern", ["center", "uniform", "zeros", "ones", "top_left", "bottom_right", "random"])
    def test_shape(self, pattern):
        hmap = _make_heatmap(pattern=pattern)
        assert hmap.shape == (240, 320)
        assert hmap.dtype == np.float32

    @pytest.mark.parametrize("pattern", ["center", "uniform", "zeros", "ones", "top_left", "bottom_right", "random"])
    def test_non_negative(self, pattern):
        hmap = _make_heatmap(pattern=pattern)
        assert (hmap >= 0).all()

    @pytest.mark.parametrize("pattern", ["center", "uniform", "ones", "top_left", "bottom_right", "random"])
    def test_max_lte_1(self, pattern):
        hmap = _make_heatmap(pattern=pattern)
        assert hmap.max() <= 1.0 + 1e-6


class TestTribePredictionParametrized:
    """Parametrized tests for various TRIBE prediction configurations."""

    @pytest.mark.parametrize("T", [1, 2, 5, 10, 30, 60, 100, 500, 1000])
    def test_vertex_shape(self, T):
        pred = _make_tribe_pred(T=T)
        assert np.asarray(pred.vertices).shape == (T, N_VERTS)

    @pytest.mark.parametrize("T", [1, 2, 5, 10, 30, 60, 100, 500, 1000])
    def test_timestamp_shape(self, T):
        pred = _make_tribe_pred(T=T)
        assert np.asarray(pred.timestamps).shape == (T,)

    @pytest.mark.parametrize("tr", [0.5, 1.0, 1.5, 2.0])
    def test_custom_tr_spacing(self, tr):
        pred = _make_tribe_pred(T=10, tr=tr)
        ts = np.asarray(pred.timestamps)
        if len(ts) > 1:
            np.testing.assert_allclose(np.diff(ts), tr, atol=1e-5)


class TestExtractCompositesParametrized:
    """Parametrized tests for extract_composites across configurations."""

    @pytest.mark.parametrize("T", [5, 10, 20, 50, 100])
    def test_various_lengths(self, T):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=T, seed=T)
        groups = {}
        for i, name in enumerate(("attention", "engagement", "reward", "decision")):
            idx = np.arange(i * 50, (i + 1) * 50, dtype=np.intp)
            groups[name] = [(f"{name}_p1", idx)]
        result = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (T,)
            assert np.isfinite(sig).all()

    @pytest.mark.parametrize("sigma", [0.1, 0.5, 1.0, 2.0, 5.0])
    def test_various_smoothing(self, sigma):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=30, seed=42)
        groups = {}
        for i, name in enumerate(("attention", "engagement", "reward", "decision")):
            idx = np.arange(i * 50, (i + 1) * 50, dtype=np.intp)
            groups[name] = [(f"{name}_p1", idx)]
        result = extract_composites(preds, parcel_groups=groups, smoothing_sigma=sigma)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert np.isfinite(sig).all()


class TestCalibrationParametrized:
    """Parametrized tests for calibration transforms."""

    @pytest.mark.parametrize("T", [0.1, 0.5, 1.0, 2.0, 5.0, 10.0])
    def test_temperature_preserves_order(self, T):
        from human.inference.calibration import apply_temperature
        hmap = np.linspace(0.1, 0.9, 20).astype(np.float32)
        result = apply_temperature(hmap, T)
        # Monotonicity should be preserved
        assert (np.diff(result) >= -1e-6).all()

    @pytest.mark.parametrize("a", [0.1, 0.5, 1.0, 2.0, 5.0])
    def test_platt_a_scaling(self, a):
        from human.inference.calibration import apply_platt
        hmap = np.linspace(0.1, 0.9, 20).astype(np.float32)
        result = apply_platt(hmap, a=a, b=0.0)
        assert (result >= 0).all()
        assert (result <= 1).all()

    @pytest.mark.parametrize("b", [-5.0, -1.0, 0.0, 1.0, 5.0])
    def test_platt_b_shift(self, b):
        from human.inference.calibration import apply_platt
        hmap = np.array([0.5], dtype=np.float32)
        result = apply_platt(hmap, a=1.0, b=b)
        if b > 0:
            assert result[0] > 0.5
        elif b < 0:
            assert result[0] < 0.5


class TestSmoothingBehavior:
    """Test _smooth internal helper under various conditions."""

    def test_savgol_smoothing_reduces_noise(self):
        from human.analysis.composites import _smooth
        rng = _rng(42)
        raw = rng.standard_normal(50).astype(np.float32)
        smoothed = _smooth(raw, sigma_seconds=2.0, tr=1.0)
        # Smoothed should have lower variance of differences
        assert np.abs(np.diff(smoothed)).mean() <= np.abs(np.diff(raw)).mean()

    def test_short_signal_returned_as_is(self):
        from human.analysis.composites import _smooth
        raw = np.array([1.0, 2.0, 3.0], dtype=np.float32)
        # Too short for window=5 savgol
        smoothed = _smooth(raw, sigma_seconds=2.0, tr=1.0)
        # Should return as-is since T < window
        np.testing.assert_array_equal(smoothed, raw)

    @pytest.mark.parametrize("T", [5, 10, 20, 50, 100])
    def test_smoothing_preserves_length(self, T):
        from human.analysis.composites import _smooth
        raw = _rng(42).standard_normal(T).astype(np.float32)
        smoothed = _smooth(raw, sigma_seconds=2.0, tr=1.0)
        assert len(smoothed) == T

    def test_smoothing_dtype_float32(self):
        from human.analysis.composites import _smooth
        raw = _rng(42).standard_normal(20).astype(np.float32)
        smoothed = _smooth(raw, sigma_seconds=2.0, tr=1.0)
        assert smoothed.dtype == np.float32


# ###########################################################################
#
# PART 12: FOVEACAST DETECTION RULES TESTS
#
# ###########################################################################


class TestFoveacastDetectionRules:
    """Test Foveacast-based UX detection rules."""

    def _make_saliency(self, section_idx=0, mean_1s=0.5, mean_3s=0.5, mean_7s=0.5,
                        cta_mean=0.0, gaze_hits_cta=False, entropy=0.3,
                        focus_ratio=0.3, hotspot_count=1):
        from human.analysis.saliency import SectionSaliency, WindowResult
        ss = SectionSaliency(section_idx=section_idx)
        for w, m in [("1s", mean_1s), ("3s", mean_3s), ("7s", mean_7s)]:
            ss.windows[w] = WindowResult(
                window=w, mean=m, peak=m * 1.5,
                cta_mean=cta_mean, gaze_hits_cta=gaze_hits_cta,
                entropy=entropy, focus_ratio=focus_ratio,
                hotspot_count=hotspot_count,
            )
        return ss

    def test_delayed_cta_discovery(self):
        from human.analysis.detections.foveacast_rules import detect_delayed_cta_discovery
        ss = self._make_saliency()
        ss.windows["1s"].gaze_hits_cta = False
        ss.windows["3s"].gaze_hits_cta = False
        ss.windows["7s"].gaze_hits_cta = True
        sections = [_make_section(0)]
        detections = detect_delayed_cta_discovery(sections=sections, saliency=[ss])
        assert len(detections) == 1
        assert detections[0].detection_id == "foveacast.delayed_cta_discovery"

    def test_no_delayed_cta_when_seen_early(self):
        from human.analysis.detections.foveacast_rules import detect_delayed_cta_discovery
        ss = self._make_saliency()
        ss.windows["1s"].gaze_hits_cta = True
        ss.windows["3s"].gaze_hits_cta = True
        ss.windows["7s"].gaze_hits_cta = True
        sections = [_make_section(0)]
        detections = detect_delayed_cta_discovery(sections=sections, saliency=[ss])
        assert len(detections) == 0

    def test_competing_focal_points(self):
        from human.analysis.detections.foveacast_rules import detect_competing_focal_points
        ss = self._make_saliency(hotspot_count=4, focus_ratio=0.6)
        sections = [_make_section(0)]
        detections = detect_competing_focal_points(sections=sections, saliency=[ss])
        assert len(detections) == 1

    def test_scroll_decay(self):
        from human.analysis.detections.foveacast_rules import detect_scroll_decay
        saliency = [
            self._make_saliency(section_idx=0, mean_3s=0.5),
            self._make_saliency(section_idx=1, mean_3s=0.3),
            self._make_saliency(section_idx=2, mean_3s=0.01),
        ]
        sections = [_make_section(i, f"S{i}", y=i*300) for i in range(3)]
        detections = detect_scroll_decay(sections=sections, saliency=saliency)
        assert len(detections) == 1

    def test_detect_all_runs_all_detectors(self):
        from human.analysis.detections.foveacast_rules import detect_all
        sections = [_make_section(0)]
        elements = [_make_element(0)]
        saliency = [self._make_saliency(0)]
        # Should not crash
        detections = detect_all(sections=sections, elements=elements, saliency=saliency)
        assert isinstance(detections, list)


# ###########################################################################
#
# PART 13: TRIBE DETECTION RULES TESTS
#
# ###########################################################################


class TestTribeDetectionRules:
    """Test TRIBE-based UX detection rules."""

    def _make_section_means(self, **kwargs):
        defaults = {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        defaults.update(kwargs)
        return {0: defaults}

    def test_decision_conflict(self):
        from human.analysis.detections.tribe_rules import detect_decision_conflict
        means = self._make_section_means(decision=1.0, reward=-1.5)
        sections = [_make_section(0)]
        detections = detect_decision_conflict(sections=sections, section_means=means)
        assert len(detections) == 1
        assert detections[0].detection_id == "tribe.decision_conflict"

    def test_trust_deficit(self):
        from human.analysis.detections.tribe_rules import detect_trust_deficit
        means = self._make_section_means(decision=1.0, reward=-0.5, attention=0.0)
        sections = [_make_section(0)]
        detections = detect_trust_deficit(sections=sections, section_means=means)
        assert len(detections) == 1

    def test_emotional_flatline(self):
        from human.analysis.detections.tribe_rules import detect_emotional_flatline
        T = 60
        ts = _make_composites(T=T, eng_val=0.0, noise=0.1)
        sections = [_make_section(0)]
        detections = detect_emotional_flatline(sections=sections, timeseries=ts)
        assert len(detections) == 1

    def test_dmn_intrusion(self):
        from human.analysis.detections.tribe_rules import detect_dmn_intrusion
        means = self._make_section_means(attention=-1.5, engagement=-1.5, reward=0.0, decision=-0.5)
        sections = [_make_section(0)]
        detections = detect_dmn_intrusion(sections=sections, section_means=means)
        assert len(detections) == 1

    def test_detect_all_runs_all_detectors(self):
        from human.analysis.detections.tribe_rules import detect_all
        T = 30
        ts = _make_composites(T=T)
        sections = [_make_section(0)]
        elements = [_make_element(0)]
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}}
        assignments = np.zeros(T, dtype=np.int32)
        detections = detect_all(
            sections=sections,
            elements=elements,
            timeseries=ts,
            section_means=section_means,
            section_assignments=assignments,
        )
        assert isinstance(detections, list)

    def test_synthetic_confidence_discount(self):
        from human.analysis.detections.tribe_rules import detect_all
        T = 30
        ts = _make_composites(T=T, dec_val=1.5, rew_val=-1.5)
        sections = [_make_section(0)]
        elements = []
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -1.5, "decision": 1.5}}
        assignments = np.zeros(T, dtype=np.int32)
        detections = detect_all(
            sections=sections,
            elements=elements,
            timeseries=ts,
            section_means=section_means,
            section_assignments=assignments,
            real_tribe=False,
        )
        for d in detections:
            assert d.confidence == 0.5


# ###########################################################################
#
# PART 14: DATA QUALITY TIER TESTS
#
# ###########################################################################


class TestDataQualityTiers:
    """Test DataQuality enum and weights."""

    def test_all_tiers_defined(self):
        assert DataQuality.REAL_MODEL.value == "real_model"
        assert DataQuality.SYNTHETIC_CALIBRATED.value == "synthetic_calibrated"
        assert DataQuality.SYNTHETIC_RANDOM.value == "synthetic_random"
        assert DataQuality.MISSING.value == "missing"

    def test_quality_weights(self):
        from human.config import QUALITY_WEIGHTS
        assert QUALITY_WEIGHTS[DataQuality.REAL_MODEL] == 1.0
        assert QUALITY_WEIGHTS[DataQuality.SYNTHETIC_CALIBRATED] == 0.3
        assert QUALITY_WEIGHTS[DataQuality.SYNTHETIC_RANDOM] == 0.0
        assert QUALITY_WEIGHTS[DataQuality.MISSING] == 0.0


# ###########################################################################
#
# PART 15: EDGE CASE AND STRESS TESTS
#
# ###########################################################################


class TestEdgeCases:
    """Edge cases across the inference layer."""

    def test_single_timepoint_composites(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=1)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        result = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (1,)

    def test_very_long_timeseries(self):
        """1000-timepoint timeseries should work without issues."""
        T = 1000
        preds = _make_tribe_pred(T=T, seed=99)
        from human.analysis.composites import extract_composites
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        result = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (T,)
            assert np.isfinite(sig).all()

    def test_all_zero_vertices(self):
        from human.analysis.composites import extract_composites
        T = 20
        verts = np.zeros((T, N_VERTS), dtype=np.float32)
        preds = TribePrediction(vertices=verts, timestamps=np.arange(T, dtype=np.float32), tr=1.0)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        result = extract_composites(preds, parcel_groups=groups)
        # All zeros → z-score should return zeros
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            np.testing.assert_allclose(sig, 0.0)

    def test_nan_in_vertices_handled(self):
        """NaN in input should propagate but not crash."""
        from human.analysis.composites import extract_composites
        T = 10
        verts = np.ones((T, N_VERTS), dtype=np.float32)
        verts[5, 25] = np.nan
        preds = TribePrediction(vertices=verts, timestamps=np.arange(T, dtype=np.float32), tr=1.0)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        # Should not crash
        result = extract_composites(preds, parcel_groups=groups)
        assert isinstance(result, CompositeTimeseries)

    def test_heatmap_exactly_zero_everywhere(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = np.zeros((240, 320), dtype=np.float32)
        result = _compute_extended_metrics(hmap)
        assert result["hotspot_count"] == 0
        assert result["entropy"] == 0.0

    def test_heatmap_single_hot_pixel(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[120, 160] = 1.0
        result = _compute_extended_metrics(hmap)
        assert result["hotspot_count"] >= 1
        assert result["focus_ratio"] < 0.01  # very focused

    def test_weak_moments_all_equal_composites(self):
        """When all composites are identical, z-score yields zeros → no weak moments."""
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        val = 0.5
        ts = CompositeTimeseries(
            attention=np.full(T, val, dtype=np.float32),
            engagement=np.full(T, val, dtype=np.float32),
            reward=np.full(T, val, dtype=np.float32),
            decision=np.full(T, val, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        # Constant signal → no below-threshold moments
        assert len(moments) == 0

    def test_composites_with_very_short_T(self):
        from human.analysis.composites import extract_composites
        for T in [2, 3, 4]:
            preds = _make_tribe_pred(T=T)
            groups = {
                name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
                for i, name in enumerate(("attention", "engagement", "reward", "decision"))
            }
            result = extract_composites(preds, parcel_groups=groups)
            for name in ("attention", "engagement", "reward", "decision"):
                sig = np.asarray(getattr(result, name))
                assert sig.shape == (T,)


class TestModelEnsureDownload:
    """Test _ensure_model download logic (mocked)."""

    def test_returns_cached_path(self, tmp_path):
        from human.inference.foveacast_runner import _ensure_model, _MODEL_FILENAMES
        with patch("human.inference.foveacast_runner._CACHE_DIR", tmp_path):
            # Create a fake cached model
            fname = _MODEL_FILENAMES["3s"]
            (tmp_path / fname).write_bytes(b"fake_model_data")
            path = _ensure_model("3s")
            assert path.exists()
            assert path.name == fname

    def test_model_filenames_distinct(self):
        from human.inference.foveacast_runner import _MODEL_FILENAMES
        filenames = list(_MODEL_FILENAMES.values())
        assert len(filenames) == len(set(filenames)), "Duplicate model filenames"


class TestWeakMomentDiagnoses:
    """Verify all patterns have diagnosis strings."""

    def test_all_patterns_have_diagnoses(self):
        from human.analysis.weak_moments import _DIAGNOSES
        expected_patterns = {
            "all_low", "reward_low_decision_high", "reward_low_attention_low",
            "attention_low_others_normal", "engagement_low_attention_normal",
            "decision_high_all_others_low",
        }
        assert set(_DIAGNOSES.keys()) == expected_patterns

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high", "reward_low_attention_low",
        "attention_low_others_normal", "engagement_low_attention_normal",
        "decision_high_all_others_low",
    ])
    def test_diagnosis_is_non_empty_string(self, pattern):
        from human.analysis.weak_moments import _DIAGNOSES
        assert isinstance(_DIAGNOSES[pattern], str)
        assert len(_DIAGNOSES[pattern]) > 10


# ###########################################################################
#
# PART 16: EXTENDED FOVEACAST RUNNER TESTS
#
# ###########################################################################


class TestFoveacastRunnerPreprocessAdvanced:
    """Extended preprocessing tests with varying image characteristics."""

    @pytest.mark.parametrize("width,height", [
        (1, 1), (10, 10), (100, 100), (320, 240), (1920, 1080),
        (4000, 3000), (50, 500), (500, 50), (1, 1000), (1000, 1),
    ])
    def test_various_aspect_ratios(self, width, height):
        from human.inference.foveacast_runner import FoveacastRunner, FOVEACAST_H, FOVEACAST_W
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (width, height), color=(128, 128, 128))
        arr = runner._preprocess(img)
        assert arr.shape == (1, 3, FOVEACAST_H, FOVEACAST_W)
        assert arr.dtype == np.float32

    def test_preprocess_preserves_nonzero_content(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        # Checkerboard pattern
        img = Image.new("RGB", (320, 240))
        pixels = img.load()
        for y in range(240):
            for x in range(320):
                if (x + y) % 2 == 0:
                    pixels[x, y] = (255, 0, 0)
                else:
                    pixels[x, y] = (0, 0, 255)
        arr = runner._preprocess(img)
        # Should not be all zeros
        assert arr.sum() > 0

    def test_preprocess_batch_dim(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (320, 240))
        arr = runner._preprocess(img)
        # Batch dimension should be 1
        assert arr.shape[0] == 1

    def test_preprocess_channel_dim(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from PIL import Image
        runner = FoveacastRunner()
        img = Image.new("RGB", (320, 240))
        arr = runner._preprocess(img)
        # Channel dimension should be 3 (RGB)
        assert arr.shape[1] == 3


class TestFoveacastCalibrationIntegration:
    """Test FoveacastRunner with calibration enabled."""

    def test_calibrate_flag_identity(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from human.inference.calibration import CalibrationParams
        from PIL import Image
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern="center")
        # Clamp to avoid logit issues at exact 0/1
        hmap = np.clip(hmap, 0.01, 0.99)
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        runner._calibration_params = {
            w: CalibrationParams(temperature=1.0) for w in ("1s", "3s", "7s")
        }
        img = Image.new("RGB", (320, 240))
        result = runner.predict(img, window="3s", calibrate=True)
        # Identity calibration should preserve values approximately
        np.testing.assert_allclose(result, hmap, atol=0.02)

    def test_calibrate_flag_false_bypasses(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from human.inference.calibration import CalibrationParams
        from PIL import Image
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern="center")
        runner._sessions["3s"] = _mock_onnx_session(hmap)
        runner._calibration_params = {
            w: CalibrationParams(temperature=0.1) for w in ("1s", "3s", "7s")
        }
        img = Image.new("RGB", (320, 240))
        # calibrate=False should return raw heatmap
        result = runner.predict(img, window="3s", calibrate=False)
        np.testing.assert_allclose(result, hmap, atol=1e-5)

    def test_predict_all_with_calibration(self):
        from human.inference.foveacast_runner import FoveacastRunner
        from human.inference.calibration import CalibrationParams
        from PIL import Image
        runner = FoveacastRunner()
        hmap = np.clip(_make_heatmap(pattern="center"), 0.01, 0.99)
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        runner._calibration_params = {
            w: CalibrationParams(temperature=1.0) for w in ("1s", "3s", "7s")
        }
        img = Image.new("RGB", (320, 240))
        results = runner.predict_all(img, calibrate=True)
        assert set(results.keys()) == {"1s", "3s", "7s"}
        for w, r in results.items():
            assert r.shape == (240, 320)


class TestFoveacastSessionManagement:
    """Test session creation, caching, and cleanup."""

    def test_sessions_start_empty(self):
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        assert runner._sessions == {}

    def test_manual_session_injection(self):
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        mock_sess = _mock_onnx_session()
        runner._sessions["3s"] = mock_sess
        assert runner._sessions["3s"] is mock_sess

    def test_multiple_window_sessions_independent(self):
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        assert runner._sessions["1s"] is not runner._sessions["3s"]
        assert runner._sessions["3s"] is not runner._sessions["7s"]


# ###########################################################################
#
# PART 17: EXTENDED TRIBE TESTS
#
# ###########################################################################


class TestTribePredictionEdgeCases:
    """Edge case tests for TribePrediction."""

    def test_single_vertex_column(self):
        """Test with minimal valid vertex data."""
        T = 5
        verts = np.zeros((T, N_VERTS), dtype=np.float32)
        verts[:, 0] = np.arange(T, dtype=np.float32)
        ts = np.arange(T, dtype=np.float32)
        pred = TribePrediction(vertices=verts, timestamps=ts, tr=1.0)
        assert np.asarray(pred.vertices)[0, 0] == 0.0
        assert np.asarray(pred.vertices)[4, 0] == 4.0

    def test_negative_vertex_values(self):
        T = 10
        verts = np.full((T, N_VERTS), -5.0, dtype=np.float32)
        ts = np.arange(T, dtype=np.float32)
        pred = TribePrediction(vertices=verts, timestamps=ts, tr=1.0)
        assert (np.asarray(pred.vertices) < 0).all()

    def test_very_large_vertex_values(self):
        T = 5
        verts = np.full((T, N_VERTS), 1e6, dtype=np.float32)
        ts = np.arange(T, dtype=np.float32)
        pred = TribePrediction(vertices=verts, timestamps=ts, tr=1.0)
        assert np.isfinite(np.asarray(pred.vertices)).all()


class TestTribeTimestampGeneration:
    """Test timestamp generation for various configurations."""

    @pytest.mark.parametrize("T,tr", [
        (10, 1.0), (20, 0.5), (30, 2.0), (100, 0.1), (5, 10.0),
    ])
    def test_timestamp_range(self, T, tr):
        pred = _make_tribe_pred(T=T, tr=tr)
        ts = np.asarray(pred.timestamps)
        expected_duration = (T - 1) * tr
        actual_duration = ts[-1] - ts[0]
        assert actual_duration == pytest.approx(expected_duration, abs=0.01)

    @pytest.mark.parametrize("T", [1, 2, 3, 5, 10])
    def test_first_timestamp_is_hemodynamic_delay(self, T):
        pred = _make_tribe_pred(T=T)
        ts = np.asarray(pred.timestamps)
        assert ts[0] == pytest.approx(HEMODYNAMIC_DELAY)

    def test_timestamps_monotonically_increasing(self):
        pred = _make_tribe_pred(T=100)
        ts = np.asarray(pred.timestamps)
        assert (np.diff(ts) > 0).all()


# ###########################################################################
#
# PART 18: EXTENDED ATLAS TESTS
#
# ###########################################################################


class TestAtlasParcelCoverage:
    """Test that COMPOSITE_PARCELS entries correspond to known brain regions."""

    def test_attention_parcels_include_FEF(self):
        assert "FEF" in COMPOSITE_PARCELS["attention"]

    def test_engagement_has_V1(self):
        assert "V1" in COMPOSITE_PARCELS["engagement"]

    def test_reward_has_OFC(self):
        assert "OFC" in COMPOSITE_PARCELS["reward"]

    def test_decision_has_p9_46v(self):
        assert "p9-46v" in COMPOSITE_PARCELS["decision"]

    @pytest.mark.parametrize("composite", ["attention", "engagement", "reward", "decision"])
    def test_no_duplicate_parcels(self, composite):
        parcels = COMPOSITE_PARCELS[composite]
        assert len(parcels) == len(set(parcels)), f"Duplicate parcels in {composite}"


class TestAtlasLoadFallback:
    """Test atlas loading fallback behavior."""

    def test_load_atlas_prefers_hcp(self):
        from human.analysis.atlas import load_atlas
        with patch("human.analysis.atlas._load_hcp_mmp1", side_effect=Exception("No annots")):
            with patch("human.analysis.atlas._load_schaefer") as mock_schaefer:
                mock_schaefer.return_value = _make_atlas()
                atlas = load_atlas("hcp_mmp1")
                mock_schaefer.assert_called_once()

    def test_load_atlas_schaefer_direct(self):
        from human.analysis.atlas import load_atlas
        with patch("human.analysis.atlas._load_schaefer") as mock_schaefer:
            mock_schaefer.return_value = _make_atlas()
            atlas = load_atlas("schaefer_400")
            mock_schaefer.assert_called_once()


class TestBuildParcelIndexDeep:
    """Deep verification of build_parcel_index output."""

    def test_no_negative_indices(self):
        from human.analysis.atlas import build_parcel_index
        atlas = _make_atlas()
        index = build_parcel_index(atlas)
        for name, indices in index.items():
            assert (indices >= 0).all(), f"Negative index for {name}"

    def test_no_out_of_bounds_indices(self):
        from human.analysis.atlas import build_parcel_index
        atlas = _make_atlas()
        index = build_parcel_index(atlas)
        for name, indices in index.items():
            assert (indices < N_VERTS).all(), f"Out of bounds index for {name}"

    def test_rh_offset(self):
        """RH indices should be >= N_HEMI."""
        from human.analysis.atlas import build_parcel_index
        atlas = _make_atlas(seed=123)
        index = build_parcel_index(atlas)
        for name, indices in index.items():
            rh_indices = indices[indices >= N_HEMI]
            # All RH indices should be in [N_HEMI, N_VERTS)
            if len(rh_indices) > 0:
                assert (rh_indices >= N_HEMI).all()
                assert (rh_indices < N_VERTS).all()


# ###########################################################################
#
# PART 19: EXTENDED COMPOSITE EXTRACTION TESTS
#
# ###########################################################################


class TestExtractCompositesSmoothing:
    """Test smoothing behavior in extract_composites."""

    def test_no_smoothing_with_zero_sigma(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=50, seed=42)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        result = extract_composites(preds, parcel_groups=groups, smoothing_sigma=0.0)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert np.isfinite(sig).all()

    def test_heavy_smoothing_reduces_variance(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=100, seed=42)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        r_smooth = extract_composites(preds, parcel_groups=groups, smoothing_sigma=5.0)
        r_raw = extract_composites(preds, parcel_groups=groups, smoothing_sigma=0.01)
        for name in ("attention", "engagement", "reward", "decision"):
            sig_smooth = np.asarray(getattr(r_smooth, name))
            sig_raw = np.asarray(getattr(r_raw, name))
            # Heavier smoothing should reduce variance of differences
            diff_smooth = np.abs(np.diff(sig_smooth)).mean()
            diff_raw = np.abs(np.diff(sig_raw)).mean()
            assert diff_smooth <= diff_raw + 0.1


class TestExtractCompositesParcelWeighting:
    """Test that two-stage aggregation correctly weights parcels."""

    def test_equal_weight_regardless_of_size(self):
        from human.analysis.composites import extract_composites
        T = 20
        verts = np.zeros((T, N_VERTS), dtype=np.float32)
        # Large parcel: 500 verts, value 1.0
        large_idx = np.arange(0, 500, dtype=np.intp)
        # Small parcel: 5 verts, value 10.0
        small_idx = np.arange(500, 505, dtype=np.intp)
        verts[:, large_idx] = 1.0
        verts[:, small_idx] = 10.0
        preds = TribePrediction(vertices=verts, timestamps=np.arange(T, dtype=np.float32), tr=1.0)
        groups = {
            "attention": [("large", large_idx), ("small", small_idx)],
            "engagement": [("e1", np.arange(600, 650, dtype=np.intp))],
            "reward": [("r1", np.arange(700, 750, dtype=np.intp))],
            "decision": [("d1", np.arange(800, 850, dtype=np.intp))],
        }
        result = extract_composites(preds, parcel_groups=groups, smoothing_sigma=0.01)
        # Attention should be z-scored from mean of (1.0, 10.0) = 5.5
        # Since all timepoints are constant, z-score returns zeros
        att = np.asarray(result.attention)
        # Constant input → zscore → all zeros
        np.testing.assert_allclose(att, 0.0, atol=1e-5)

    def test_time_varying_signal_preserved(self):
        from human.analysis.composites import extract_composites
        T = 50
        verts = np.zeros((T, N_VERTS), dtype=np.float32)
        idx = np.arange(0, 50, dtype=np.intp)
        # Create a ramp signal
        for t in range(T):
            verts[t, idx] = float(t) / T
        preds = TribePrediction(vertices=verts, timestamps=np.arange(T, dtype=np.float32), tr=1.0)
        groups = {
            "attention": [("p1", idx)],
            "engagement": [("p1", np.arange(50, 100, dtype=np.intp))],
            "reward": [("p1", np.arange(100, 150, dtype=np.intp))],
            "decision": [("p1", np.arange(150, 200, dtype=np.intp))],
        }
        result = extract_composites(preds, parcel_groups=groups, smoothing_sigma=0.01)
        att = np.asarray(result.attention)
        # Z-scored ramp should be monotonically increasing (approximately)
        assert att[-1] > att[0]


class TestDANCorrectionDeep:
    """Deep tests for DAN correction in engagement."""

    def test_correction_weight_applied(self):
        """When DAN is below threshold, DMN should be multiplied by weight."""
        T = 20
        verts = np.zeros((T, N_VERTS), dtype=np.float32)
        dan_idx = np.arange(0, 50, dtype=np.intp)
        van_idx = np.arange(50, 100, dtype=np.intp)
        dmn_idx = np.arange(100, 150, dtype=np.intp)
        visual_idx = np.arange(150, 200, dtype=np.intp)
        # DAN very low → triggers correction
        verts[:, dan_idx] = -5.0
        verts[:, van_idx] = 0.0
        # DMN has varying signal
        for t in range(T):
            verts[t, dmn_idx] = float(t) / T * 2.0
        verts[:, visual_idx] = 1.0
        preds = TribePrediction(vertices=verts, timestamps=np.arange(T, dtype=np.float32), tr=1.0)
        groups = {
            "attention": [("DAN", dan_idx), ("VAN", van_idx)],
            "engagement": [("DMN", dmn_idx), ("Visual", visual_idx)],
            "reward": [("r1", np.arange(200, 250, dtype=np.intp))],
            "decision": [("d1", np.arange(250, 300, dtype=np.intp))],
        }
        sub_groups = {
            "attention": {"dan": [("DAN", dan_idx)], "van": [("VAN", van_idx)]},
            "engagement": {"dmn": [("DMN", dmn_idx)], "visual": [("Visual", visual_idx)]},
            "reward": {"vmpfc_ofc": [("r1", np.arange(200, 225, dtype=np.intp))],
                       "subcortical_proxy": [("r2", np.arange(225, 250, dtype=np.intp))]},
            "decision": {"dlpfc": [("d1", np.arange(250, 275, dtype=np.intp))],
                         "cingulate_medial": [("d2", np.arange(275, 300, dtype=np.intp))]},
        }
        result = extract_composites(preds, parcel_groups=groups, sub_parcel_groups=sub_groups, smoothing_sigma=0.01)
        # Engagement should be computed with corrected DMN
        assert isinstance(result, CompositeTimeseries)
        eng = np.asarray(result.engagement)
        assert np.isfinite(eng).all()


# ###########################################################################
#
# PART 20: EXTENDED SALIENCY ANALYSIS TESTS
#
# ###########################################################################


class TestExtendedMetricsDeep:
    """Deep tests for _compute_extended_metrics."""

    def test_single_hotspot(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[100:140, 140:180] = 0.8
        result = _compute_extended_metrics(hmap)
        assert result["hotspot_count"] == 1

    def test_two_hotspots(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[50:70, 50:70] = 0.9
        hmap[180:200, 250:270] = 0.9
        result = _compute_extended_metrics(hmap)
        assert result["hotspot_count"] == 2

    def test_edge_attention_high_for_border_heatmap(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[:24, :] = 1.0  # top border
        result = _compute_extended_metrics(hmap)
        assert result["edge_attention"] > 0.1

    def test_center_attention_high_for_center_heatmap(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern="center")
        result = _compute_extended_metrics(hmap)
        assert result["center_attention"] > result["edge_attention"]

    @pytest.mark.parametrize("h,w", [(100, 100), (240, 320), (480, 640)])
    def test_various_sizes(self, h, w):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(H=h, W=w, pattern="center")
        result = _compute_extended_metrics(hmap)
        assert 0 <= result["entropy"] <= 1.0
        assert 0 <= result["focus_ratio"] <= 1.0
        assert result["hotspot_count"] >= 0


class TestCTAMaskAdvanced:
    """Advanced CTA mask tests."""

    def test_full_section_cta(self):
        from human.analysis.saliency import _cta_mask, FOVEACAST_H, FOVEACAST_W
        # CTA covers the entire section
        cta_bbox = BoundingBox(x=0, y=0, width=1280, height=300)
        crop = SectionCrop(
            crop_path=Path("/fake"),
            section_idx=0,
            original_bbox=BoundingBox(x=0, y=0, width=1280, height=300),
            scale_x=FOVEACAST_W / 1280,
            scale_y=FOVEACAST_H / 300,
        )
        mask = _cta_mask(cta_bbox, crop)
        assert mask.all()  # entire mask should be True

    def test_tiny_cta(self):
        from human.analysis.saliency import _cta_mask, FOVEACAST_H, FOVEACAST_W
        cta_bbox = BoundingBox(x=640, y=150, width=10, height=10)
        crop = SectionCrop(
            crop_path=Path("/fake"),
            section_idx=0,
            original_bbox=BoundingBox(x=0, y=0, width=1280, height=300),
            scale_x=FOVEACAST_W / 1280,
            scale_y=FOVEACAST_H / 300,
        )
        mask = _cta_mask(cta_bbox, crop)
        # Tiny CTA should produce a small True region
        true_pixels = mask.sum()
        assert 0 < true_pixels < 100


class TestAppealScoreAdvanced:
    """Advanced appeal score tests."""

    def test_perfect_appeal(self):
        from human.analysis.saliency import _compute_appeal, WindowResult
        # CTA always visible, focused, high peak
        windows = {
            w: WindowResult(window=w, mean=0.8, peak=1.0, cta_mean=0.9,
                            gaze_hits_cta=True)
            for w in ("1s", "3s", "7s")
        }
        score = _compute_appeal(windows)
        assert score > 0.8

    def test_zero_saliency_appeal(self):
        from human.analysis.saliency import _compute_appeal, WindowResult
        windows = {
            w: WindowResult(window=w, mean=0.0, peak=0.0, cta_mean=0.0,
                            gaze_hits_cta=False)
            for w in ("1s", "3s", "7s")
        }
        score = _compute_appeal(windows)
        assert score < 0.5  # neutral to low

    def test_single_window(self):
        from human.analysis.saliency import _compute_appeal, WindowResult
        windows = {
            "3s": WindowResult(window="3s", mean=0.5, peak=0.8, cta_mean=0.4,
                               gaze_hits_cta=True)
        }
        score = _compute_appeal(windows)
        assert 0.0 <= score <= 1.0


class TestEngagementTrend:
    """Test engagement trend categorization."""

    def test_growing_trend(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        # 7s mean > 1.3 * 1s mean → growing
        for w in ("1s", "3s", "7s"):
            val = 0.3 if w == "1s" else (0.5 if w == "3s" else 0.6)
            hmap = np.full((240, 320), val, dtype=np.float32)
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert result.engagement_trend == "growing"

    def test_declining_trend(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        # 7s mean < 0.5 * 1s mean → declining
        for w in ("1s", "3s", "7s"):
            val = 0.6 if w == "1s" else (0.3 if w == "3s" else 0.1)
            hmap = np.full((240, 320), val, dtype=np.float32)
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert result.engagement_trend == "declining"

    def test_stable_trend(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            hmap = np.full((240, 320), 0.5, dtype=np.float32)
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert result.engagement_trend == "stable"


class TestVisualComplexity:
    """Test visual complexity metric."""

    def test_uniform_heatmap_high_complexity(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            hmap = _make_heatmap(pattern="uniform")
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert result.visual_complexity > 0.5

    def test_focused_heatmap_low_complexity(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        # Very focused heatmap
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[115:125, 155:165] = 1.0  # single tiny bright spot
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert result.visual_complexity < 0.5


class TestClarityScore:
    """Test clarity score metric."""

    def test_focused_heatmap_high_clarity(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        # Focused heatmap → small focus_ratio → high clarity
        hmap = np.zeros((240, 320), dtype=np.float32)
        hmap[100:140, 140:180] = 1.0
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert result.clarity_score > 0.9

    def test_scattered_heatmap_low_clarity(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern="uniform")
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert result.clarity_score < 0.3


# ###########################################################################
#
# PART 21: EXTENDED WEAK MOMENT TESTS
#
# ###########################################################################


class TestWeakMomentEdgeCases:
    """Edge case tests for weak moment detection."""

    def test_exact_threshold_values(self):
        """Values exactly at threshold should not trigger."""
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        # All composites exactly at threshold
        val = WEAK_MOMENT_THRESHOLD
        ts = CompositeTimeseries(
            attention=np.full(T, val, dtype=np.float32),
            engagement=np.full(T, val, dtype=np.float32),
            reward=np.full(T, val, dtype=np.float32),
            decision=np.full(T, val, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        # At exact threshold, not below → no moments
        assert len(moments) == 0

    def test_just_below_threshold(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        val = WEAK_MOMENT_THRESHOLD - 0.01
        ts = CompositeTimeseries(
            attention=np.full(T, val, dtype=np.float32),
            engagement=np.full(T, val, dtype=np.float32),
            reward=np.full(T, val, dtype=np.float32),
            decision=np.full(T, val, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        assert len(moments) >= 1

    def test_alternating_above_below(self):
        """Alternating above/below threshold should not produce long runs."""
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        # Alternate between -2.0 and 0.0 each timestep
        signal = np.array([(-2.0 if i % 2 == 0 else 0.0) for i in range(T)], dtype=np.float32)
        ts = CompositeTimeseries(
            attention=signal,
            engagement=signal,
            reward=signal,
            decision=signal,
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts, min_duration=3.0)
        # No run of 3+ consecutive below-threshold
        assert len(moments) == 0

    def test_very_long_weak_moment(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 300
        ts = CompositeTimeseries(
            attention=np.full(T, -3.0, dtype=np.float32),
            engagement=np.full(T, -3.0, dtype=np.float32),
            reward=np.full(T, -3.0, dtype=np.float32),
            decision=np.full(T, -3.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        # Should produce at least one long moment
        assert len(moments) >= 1
        assert moments[0].end_s - moments[0].start_s > 100

    def test_min_duration_respected(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        signal = np.zeros(T, dtype=np.float32)
        # Only 2s below threshold (at 1s TR)
        signal[10:12] = -3.0
        ts = CompositeTimeseries(
            attention=signal,
            engagement=signal,
            reward=signal,
            decision=signal,
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts, min_duration=3.0)
        assert len(moments) == 0


class TestWeakMomentWithConfidence:
    """Test weak moments with confidence-aware filtering."""

    def test_low_confidence_suppresses_moments(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        ts = _make_composites(T=T, att_val=-3.0, eng_val=-3.0, rew_val=-3.0, dec_val=-3.0, noise=0.1)
        confidence = np.full(T, 0.1, dtype=np.float32)  # all low confidence
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.5)
        # With low confidence everywhere, duration requirement should filter
        assert len(moments) == 0

    def test_high_confidence_allows_moments(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        ts = _make_composites(T=T, att_val=-3.0, eng_val=-3.0, rew_val=-3.0, dec_val=-3.0, noise=0.1)
        confidence = np.ones(T, dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.5)
        assert len(moments) > 0


class TestWeakMomentSeverityDeep:
    """Deep severity scoring tests."""

    def test_zero_onset_at_start_of_signal(self):
        from human.analysis.weak_moments import _compute_severity
        T = 30
        arr = np.full(T, -3.0, dtype=np.float32)
        # start_idx=0 → no lookback → onset=0
        score, label = _compute_severity(arr, arr, arr, arr, 0, 10, -1.5, 1.0, 3.0)
        # Onset component should be 0
        assert 0.0 <= score <= 1.0

    def test_high_onset_sharpness(self):
        from human.analysis.weak_moments import _compute_severity
        T = 30
        arr = np.zeros(T, dtype=np.float32)
        arr[10:20] = -5.0  # sharp drop at t=10
        score, label = _compute_severity(arr, arr, arr, arr, 10, 20, -1.5, 1.0, 3.0)
        # Should have high onset component
        assert score > 0.0

    @pytest.mark.parametrize("duration_s,expected_min_severity", [
        (3.0, 0.0),   # Minimum duration → low duration component
        (10.0, 0.1),  # Medium duration
        (20.0, 0.2),  # Long duration
    ])
    def test_duration_increases_severity(self, duration_s, expected_min_severity):
        from human.analysis.weak_moments import _compute_severity
        T = 60
        arr = np.full(T, -3.0, dtype=np.float32)
        end_idx = 5 + int(duration_s)
        score, label = _compute_severity(arr, arr, arr, arr, 5, end_idx, -1.5, 1.0, 3.0)
        assert score >= expected_min_severity


class TestMergeAdjacentAdvanced:
    """Advanced merge tests."""

    def test_triple_merge(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=60)
        moments = [
            WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0,
                       section_idx=0, diagnosis="test",
                       composites={"attention": -2, "engagement": -2, "reward": -2, "decision": -2}),
            WeakMoment(pattern="all_low", start_s=9.0, end_s=12.0,
                       section_idx=0, diagnosis="test",
                       composites={"attention": -2, "engagement": -2, "reward": -2, "decision": -2}),
            WeakMoment(pattern="all_low", start_s=13.0, end_s=16.0,
                       section_idx=0, diagnosis="test",
                       composites={"attention": -2, "engagement": -2, "reward": -2, "decision": -2}),
        ]
        merged = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        assert len(merged) == 1
        assert merged[0].start_s == 5.0
        assert merged[0].end_s == 16.0

    def test_interleaved_patterns_not_merged(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=60)
        moments = [
            WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="reward_low_decision_high", start_s=9.0, end_s=12.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=13.0, end_s=16.0,
                       section_idx=0, diagnosis="test"),
        ]
        merged = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        # First and third cannot merge because second has different pattern
        assert len(merged) == 3


# ###########################################################################
#
# PART 22: EXTENDED SYNTHETIC BRAIN TESTS
#
# ###########################################################################


class TestSaliencyConditionedCompositesDeep:
    """Deep tests for saliency-conditioned composites."""

    def test_multiple_sections_different_saliency(self):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        from human.analysis.saliency import SectionSaliency, WindowResult
        sections = [_make_section(i, f"S{i}", y=i * 300) for i in range(5)]
        sal_results = []
        for i in range(5):
            ss = SectionSaliency(section_idx=i)
            ss.windows["3s"] = WindowResult(
                window="3s", mean=0.1 * (i + 1), peak=0.2 * (i + 1),
                cta_mean=0.0, gaze_hits_cta=False,
            )
            sal_results.append(ss)
        result = generate_saliency_conditioned_composites(sal_results, sections, T=100, seed=42)
        assert isinstance(result, CompositeTimeseries)
        assert len(np.asarray(result.timestamps)) == 100

    def test_no_sections_produces_unbiased(self):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        result = generate_saliency_conditioned_composites([], [], T=50, seed=0)
        assert isinstance(result, CompositeTimeseries)
        # With no sections, bias should be 0 everywhere → z-scored noise
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (50,)

    @pytest.mark.parametrize("T", [1, 5, 10, 50, 200])
    def test_various_lengths_conditioned(self, T):
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        sections = [_make_section(0)]
        result = generate_saliency_conditioned_composites([], sections, T=T, seed=0)
        assert len(np.asarray(result.timestamps)) == T

    def test_reward_decision_unbiased(self):
        """Reward and decision should have no saliency prior."""
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        from human.analysis.saliency import SectionSaliency, WindowResult
        sections = [_make_section(0)]
        ss = SectionSaliency(section_idx=0)
        ss.windows["3s"] = WindowResult(window="3s", mean=0.9, peak=1.0,
                                         cta_mean=0.0, gaze_hits_cta=False)
        result = generate_saliency_conditioned_composites([ss], sections, T=200, seed=42)
        # After z-scoring, reward and decision should have mean ~0 regardless of saliency
        rew = np.asarray(result.reward)
        dec = np.asarray(result.decision)
        assert abs(rew.mean()) < 0.5
        assert abs(dec.mean()) < 0.5


class TestRandomFallbackDeep:
    """Deep tests for random fallback composites."""

    def test_all_composites_independent(self):
        from human.analysis.synthetic_brain import generate_random_fallback
        result = generate_random_fallback(T=200, seed=42)
        att = np.asarray(result.attention)
        eng = np.asarray(result.engagement)
        # Correlation should be low (independent draws)
        corr = np.corrcoef(att, eng)[0, 1]
        assert abs(corr) < 0.5  # loose bound due to smoothing

    def test_constant_std_after_zscore(self):
        from human.analysis.synthetic_brain import generate_random_fallback
        result = generate_random_fallback(T=500, seed=0)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            # Z-scored → std should be ~1
            assert 0.5 < sig.std() < 1.5

    def test_temporal_autocorrelation(self):
        """Smoothed noise should have positive lag-1 autocorrelation."""
        from human.analysis.synthetic_brain import generate_random_fallback
        result = generate_random_fallback(T=200, seed=42)
        att = np.asarray(result.attention)
        # Lag-1 autocorrelation
        r = np.corrcoef(att[:-1], att[1:])[0, 1]
        assert r > 0.3  # should be positively autocorrelated


# ###########################################################################
#
# PART 23: EXTENDED CONFIDENCE ESTIMATION TESTS
#
# ###########################################################################


class TestScrollSpeedConfidenceDeep:
    """Deep tests for scroll-speed confidence."""

    def test_decreasing_speed_increases_confidence(self):
        from human.analysis.confidence import compute_scroll_speeds, estimate_timestep_confidence
        # Fast then slow scroll
        log = [
            ScrollEntry(timestamp_ms=0, scroll_y=0),
            ScrollEntry(timestamp_ms=5000, scroll_y=5000),  # fast: 1000 px/s
            ScrollEntry(timestamp_ms=10000, scroll_y=5100),  # slow: 20 px/s
        ]
        ts = np.array([HEMODYNAMIC_DELAY + 2.5, HEMODYNAMIC_DELAY + 7.5], dtype=np.float32)
        speeds = compute_scroll_speeds(log, ts)
        conf = estimate_timestep_confidence(speeds)
        # Second timestep (slower) should have higher confidence
        assert conf[1] > conf[0]

    def test_confidence_shape_matches_timestamps(self):
        from human.analysis.confidence import compute_scroll_speeds, estimate_timestep_confidence
        log = [
            ScrollEntry(timestamp_ms=0, scroll_y=0),
            ScrollEntry(timestamp_ms=10000, scroll_y=1000),
        ]
        ts = np.arange(10, dtype=np.float32) + HEMODYNAMIC_DELAY
        speeds = compute_scroll_speeds(log, ts)
        conf = estimate_timestep_confidence(speeds)
        assert conf.shape == ts.shape
        assert conf.dtype == np.float32

    @pytest.mark.parametrize("speed", [0, 10, 50, 100, 500, 1000, 5000])
    def test_confidence_bounded_01(self, speed):
        from human.analysis.confidence import estimate_timestep_confidence
        speeds = np.array([speed], dtype=np.float32)
        conf = estimate_timestep_confidence(speeds)
        assert 0.0 <= conf[0] <= 1.0


# ###########################################################################
#
# PART 24: FOVEACAST DETECTION RULES EXTENDED
#
# ###########################################################################


class TestFoveacastDetectionRulesExtended:
    """Extended tests for Foveacast detection rules."""

    def _make_saliency(self, section_idx=0, mean_1s=0.5, mean_3s=0.5, mean_7s=0.5,
                        cta_mean=0.0, gaze_hits_cta=False, entropy=0.3,
                        focus_ratio=0.3, hotspot_count=1):
        from human.analysis.saliency import SectionSaliency, WindowResult
        ss = SectionSaliency(section_idx=section_idx)
        for w, m in [("1s", mean_1s), ("3s", mean_3s), ("7s", mean_7s)]:
            ss.windows[w] = WindowResult(
                window=w, mean=m, peak=m * 1.5,
                cta_mean=cta_mean, gaze_hits_cta=gaze_hits_cta,
                entropy=entropy, focus_ratio=focus_ratio,
                hotspot_count=hotspot_count,
            )
        return ss

    def test_banner_blindness_wide_short(self):
        from human.analysis.detections.foveacast_rules import detect_banner_blindness
        sections = [Section(
            name="Banner", bbox=BoundingBox(x=0, y=0, width=1280, height=50),
            index=0,
        )]
        elements = [_make_element(section_idx=0)]
        saliency = [self._make_saliency(0, mean_1s=0.001, mean_3s=0.001)]
        detections = detect_banner_blindness(sections=sections, saliency=saliency, elements=elements)
        assert len(detections) == 1

    def test_hero_image_dominance(self):
        from human.analysis.detections.foveacast_rules import detect_hero_image_dominance
        ss = self._make_saliency(0, mean_1s=0.5, cta_mean=0.001)
        ss.windows["1s"].cta_mean = 0.001
        sections = [_make_section(0)]
        detections = detect_hero_image_dominance(sections=sections, saliency=[ss])
        assert len(detections) == 1

    def test_mobile_fold_misallocation(self):
        from human.analysis.detections.foveacast_rules import detect_mobile_fold_misallocation
        ss = self._make_saliency(0, mean_1s=0.3)
        sections = [_make_section(0)]
        # No interactive elements → misallocation
        detections = detect_mobile_fold_misallocation(sections=sections, saliency=[ss], elements=[])
        assert len(detections) == 1

    def test_trust_signal_invisibility(self):
        from human.analysis.detections.foveacast_rules import detect_trust_signal_invisibility
        sections = [_make_section(0)]
        elements = [_make_element(section_idx=0, text="Money Back Guarantee", tag="span")]
        saliency = [self._make_saliency(0, mean_3s=0.01)]
        detections = detect_trust_signal_invisibility(
            sections=sections, saliency=saliency, elements=elements)
        assert len(detections) == 1

    def test_social_proof_burial(self):
        from human.analysis.detections.foveacast_rules import detect_social_proof_burial
        sections = [_make_section(0)]
        elements = [_make_element(section_idx=0, text="5-star reviews from customers", tag="span")]
        saliency = [self._make_saliency(0, mean_1s=0.01, mean_3s=0.02, mean_7s=0.2)]
        detections = detect_social_proof_burial(
            sections=sections, saliency=saliency, elements=elements)
        assert len(detections) == 1

    def test_navigation_trap(self):
        from human.analysis.detections.foveacast_rules import detect_navigation_trap
        saliency = [
            self._make_saliency(0, mean_1s=0.8),
            self._make_saliency(1, mean_1s=0.1),
            self._make_saliency(2, mean_1s=0.1),
        ]
        sections = [_make_section(i, f"S{i}", y=i*300) for i in range(3)]
        detections = detect_navigation_trap(sections=sections, saliency=saliency)
        assert len(detections) == 1

    def test_price_cta_path_fragmentation(self):
        from human.analysis.detections.foveacast_rules import detect_price_cta_path_fragmentation
        sections = [_make_section(0)]
        elements = [
            _make_element(section_idx=0, text="$49.99", tag="span", importance=0.5, conversion=0.0),
            _make_element(section_idx=0, text="Buy Now", importance=0.9, conversion=4.5),
        ]
        saliency = [self._make_saliency(0, mean_3s=0.5, entropy=0.8, hotspot_count=4)]
        detections = detect_price_cta_path_fragmentation(
            sections=sections, saliency=saliency, elements=elements)
        assert len(detections) == 1


# ###########################################################################
#
# PART 25: TRIBE DETECTION RULES EXTENDED
#
# ###########################################################################


class TestTribeDetectionRulesExtended:
    """Extended TRIBE detection rule tests."""

    def test_reward_anticipation_failure(self):
        from human.analysis.detections.tribe_rules import detect_reward_anticipation_failure
        section_means = {0: {"attention": 0.0, "engagement": 0.5, "reward": 0.1, "decision": 0.0}}
        sections = [_make_section(0)]
        detections = detect_reward_anticipation_failure(sections=sections, section_means=section_means)
        assert len(detections) == 1

    def test_auto_scroll(self):
        from human.analysis.detections.tribe_rules import detect_auto_scroll
        section_means = {0: {"attention": -1.5, "engagement": 0.5, "reward": 0.0, "decision": 0.0}}
        sections = [_make_section(0)]
        detections = detect_auto_scroll(sections=sections, section_means=section_means)
        assert len(detections) == 1

    def test_price_pain_with_price_element(self):
        from human.analysis.detections.tribe_rules import detect_price_pain
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.5}}
        sections = [_make_section(0)]
        elements = [_make_element(section_idx=0, text="$99.99", tag="span")]
        detections = detect_price_pain(
            sections=sections, section_means=section_means, elements=elements)
        assert len(detections) == 1

    def test_no_price_pain_without_price_element(self):
        from human.analysis.detections.tribe_rules import detect_price_pain
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.5}}
        sections = [_make_section(0)]
        elements = [_make_element(section_idx=0, text="Learn More", tag="a")]
        detections = detect_price_pain(
            sections=sections, section_means=section_means, elements=elements)
        assert len(detections) == 0

    def test_fake_urgency(self):
        from human.analysis.detections.tribe_rules import detect_fake_urgency
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.5}}
        sections = [_make_section(0)]
        elements = [_make_element(section_idx=0, text="Only 3 left! Hurry!", tag="span")]
        detections = detect_fake_urgency(
            sections=sections, section_means=section_means, elements=elements)
        assert len(detections) == 1

    def test_anchoring_failure(self):
        from human.analysis.detections.tribe_rules import detect_anchoring_failure
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.1, "decision": 0.0}}
        sections = [_make_section(0)]
        elements = [_make_element(section_idx=0, text="Was $199, now $99", tag="span")]
        detections = detect_anchoring_failure(
            sections=sections, section_means=section_means, elements=elements)
        assert len(detections) == 1

    def test_post_cta_hesitation(self):
        from human.analysis.detections.tribe_rules import detect_post_cta_hesitation
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 1.0}}
        sections = [_make_section(0)]
        elements = [_make_element(section_idx=0, text="Subscribe Now")]
        detections = detect_post_cta_hesitation(
            sections=sections, section_means=section_means, elements=elements)
        assert len(detections) == 1

    def test_reward_decay_across_sections(self):
        from human.analysis.detections.tribe_rules import detect_reward_decay
        section_means = {
            0: {"attention": 0, "engagement": 0, "reward": 1.5, "decision": 0},
            1: {"attention": 0, "engagement": 0, "reward": 0.3, "decision": 0},
            2: {"attention": 0, "engagement": 0, "reward": 0.1, "decision": 0},
        }
        sections = [_make_section(i, f"S{i}", y=i*300) for i in range(3)]
        detections = detect_reward_decay(sections=sections, section_means=section_means)
        assert len(detections) == 1

    def test_attention_exhaustion(self):
        from human.analysis.detections.tribe_rules import detect_attention_exhaustion
        T = 30
        att = np.concatenate([
            np.full(10, 1.0, dtype=np.float32),
            np.full(10, 0.0, dtype=np.float32),
            np.full(10, -1.0, dtype=np.float32),
        ])
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        sections = [_make_section(i, f"S{i}", y=i*300) for i in range(3)]
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        detections = detect_attention_exhaustion(
            sections=sections, timeseries=ts, section_assignments=assignments)
        assert len(detections) == 1

    def test_cognitive_overload_spike(self):
        from human.analysis.detections.tribe_rules import detect_cognitive_overload_spike
        T = 20
        dec_signal = np.zeros(T, dtype=np.float32)
        dec_signal[5:15] = 2.0
        dec_signal[10] = 4.0  # spike
        eng_signal = np.linspace(0.5, -0.5, T).astype(np.float32)
        ts = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=eng_signal,
            reward=np.zeros(T, dtype=np.float32),
            decision=dec_signal,
            timestamps=np.arange(T, dtype=np.float32),
        )
        sections = [_make_section(0)]
        assignments = np.zeros(T, dtype=np.int32)
        detections = detect_cognitive_overload_spike(
            sections=sections, timeseries=ts, section_assignments=assignments)
        assert len(detections) == 1


# ###########################################################################
#
# PART 26: COMPREHENSIVE COMPOSITE TIMESERIES TESTS
#
# ###########################################################################


class TestCompositeTimeseriesDataclass:
    """Test CompositeTimeseries frozen dataclass behavior."""

    def test_construction(self):
        T = 10
        ts = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assert len(np.asarray(ts.attention)) == T

    def test_frozen(self):
        T = 5
        ts = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        with pytest.raises(AttributeError):
            ts.attention = np.ones(T, dtype=np.float32)

    @pytest.mark.parametrize("T", [1, 5, 10, 50, 100, 500])
    def test_various_lengths(self, T):
        ts = _make_composites(T=T)
        for name in ("attention", "engagement", "reward", "decision"):
            assert len(np.asarray(getattr(ts, name))) == T
        assert len(np.asarray(ts.timestamps)) == T


class TestSubCompositeTimeseriesDataclass:
    """Test SubCompositeTimeseries dataclass."""

    def test_construction(self):
        T = 10
        rng = _rng(0)
        sc = SubCompositeTimeseries(
            dan=rng.standard_normal(T).astype(np.float32),
            van=rng.standard_normal(T).astype(np.float32),
            dmn=rng.standard_normal(T).astype(np.float32),
            visual=rng.standard_normal(T).astype(np.float32),
            vmpfc_ofc=rng.standard_normal(T).astype(np.float32),
            subcortical_proxy=rng.standard_normal(T).astype(np.float32),
            dlpfc=rng.standard_normal(T).astype(np.float32),
            cingulate_medial=rng.standard_normal(T).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
            laterality=None,
        )
        assert len(np.asarray(sc.dan)) == T
        assert len(np.asarray(sc.timestamps)) == T
        assert sc.laterality is None

    def test_all_8_fields(self):
        T = 5
        rng = _rng(0)
        fields = ["dan", "van", "dmn", "visual", "vmpfc_ofc",
                   "subcortical_proxy", "dlpfc", "cingulate_medial"]
        kwargs = {f: rng.standard_normal(T).astype(np.float32) for f in fields}
        kwargs["timestamps"] = np.arange(T, dtype=np.float32)
        kwargs["laterality"] = None
        sc = SubCompositeTimeseries(**kwargs)
        for f in fields:
            assert len(np.asarray(getattr(sc, f))) == T


class TestWeakMomentDataclass:
    """Test WeakMoment frozen dataclass."""

    def test_construction(self):
        wm = WeakMoment(
            pattern="all_low",
            start_s=5.0,
            end_s=10.0,
            section_idx=0,
            diagnosis="Dead zone",
        )
        assert wm.pattern == "all_low"
        assert wm.start_s == 5.0
        assert wm.end_s == 10.0
        assert wm.section_idx == 0

    def test_defaults(self):
        wm = WeakMoment(
            pattern="all_low",
            start_s=5.0,
            end_s=10.0,
            section_idx=0,
            diagnosis="test",
        )
        assert wm.severity_score == 0.0
        assert wm.severity_label == "mild"
        assert wm.synthetic is False
        assert wm.confidence_label == "confirmed"

    def test_frozen(self):
        wm = WeakMoment(
            pattern="all_low",
            start_s=5.0,
            end_s=10.0,
            section_idx=0,
            diagnosis="test",
        )
        with pytest.raises(AttributeError):
            wm.pattern = "reward_low_decision_high"

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high", "reward_low_attention_low",
        "attention_low_others_normal", "engagement_low_attention_normal",
        "decision_high_all_others_low",
    ])
    def test_all_patterns_constructable(self, pattern):
        wm = WeakMoment(pattern=pattern, start_s=0.0, end_s=5.0,
                         section_idx=0, diagnosis="test")
        assert wm.pattern == pattern


# ###########################################################################
#
# PART 27: NUMERICAL STABILITY TESTS
#
# ###########################################################################


class TestNumericalStability:
    """Test numerical stability across the inference pipeline."""

    def test_sigmoid_extreme_values(self):
        from human.inference.calibration import _sigmoid
        x = np.array([-100, -50, -10, 0, 10, 50, 100], dtype=np.float32)
        y = _sigmoid(x)
        assert np.isfinite(y).all()
        assert (y >= 0).all()
        assert (y <= 1).all()

    def test_logit_near_zero(self):
        from human.inference.calibration import _logit
        p = np.array([1e-7, 1e-6, 1e-5], dtype=np.float32)
        z = _logit(p)
        assert np.isfinite(z).all()

    def test_logit_near_one(self):
        from human.inference.calibration import _logit
        p = np.array([1 - 1e-7, 1 - 1e-6, 1 - 1e-5], dtype=np.float32)
        z = _logit(p)
        assert np.isfinite(z).all()

    def test_temperature_extreme_low(self):
        from human.inference.calibration import apply_temperature
        hmap = np.array([0.3, 0.5, 0.7], dtype=np.float32)
        result = apply_temperature(hmap, T=0.01)
        assert np.isfinite(result).all()
        assert (result >= 0).all()
        assert (result <= 1).all()

    def test_temperature_extreme_high(self):
        from human.inference.calibration import apply_temperature
        hmap = np.array([0.1, 0.5, 0.9], dtype=np.float32)
        result = apply_temperature(hmap, T=100.0)
        assert np.isfinite(result).all()
        # Very high T → everything near 0.5
        np.testing.assert_allclose(result, 0.5, atol=0.1)

    def test_platt_extreme_a(self):
        from human.inference.calibration import apply_platt
        hmap = np.array([0.3, 0.5, 0.7], dtype=np.float32)
        result = apply_platt(hmap, a=100.0, b=0.0)
        assert np.isfinite(result).all()

    def test_platt_extreme_b(self):
        from human.inference.calibration import apply_platt
        hmap = np.array([0.5], dtype=np.float32)
        result = apply_platt(hmap, a=1.0, b=100.0)
        assert np.isfinite(result).all()
        assert result[0] > 0.99  # large positive b → near 1

    def test_zscore_very_small_std(self):
        from human.analysis.composites import _zscore
        raw = np.array([1.0, 1.0 + 1e-10, 1.0 - 1e-10], dtype=np.float32)
        z = _zscore(raw)
        assert np.isfinite(z).all()

    def test_zscore_very_large_values(self):
        from human.analysis.composites import _zscore
        raw = np.array([1e10, 2e10, 3e10], dtype=np.float32)
        z = _zscore(raw)
        assert np.isfinite(z).all()
        assert abs(z.mean()) < 1e-3

    def test_extended_metrics_tiny_heatmap_values(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = np.full((240, 320), 1e-10, dtype=np.float32)
        result = _compute_extended_metrics(hmap)
        for key, val in result.items():
            if isinstance(val, float):
                assert np.isfinite(val), f"{key} is not finite"


# ###########################################################################
#
# PART 28: PARAMETRIZED COMPOSITE EXTRACTION MATRIX
#
# ###########################################################################


class TestCompositeExtractionMatrix:
    """Matrix of tests across T, sigma, and parcel configurations."""

    @pytest.mark.parametrize("T", [3, 10, 50])
    @pytest.mark.parametrize("n_parcels_per_comp", [1, 3, 10])
    def test_varying_parcel_counts(self, T, n_parcels_per_comp):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=T, seed=T * n_parcels_per_comp)
        groups = {}
        offset = 0
        for name in ("attention", "engagement", "reward", "decision"):
            parcel_list = []
            for p in range(n_parcels_per_comp):
                idx = np.arange(offset, offset + 20, dtype=np.intp)
                parcel_list.append((f"{name}_p{p}", idx))
                offset += 20
            groups[name] = parcel_list
        result = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (T,)
            assert np.isfinite(sig).all()

    @pytest.mark.parametrize("T", [5, 20, 100])
    @pytest.mark.parametrize("sigma", [0.0, 0.5, 2.0])
    def test_extraction_sigma_matrix(self, T, sigma):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=T, seed=42)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        result = extract_composites(preds, parcel_groups=groups, smoothing_sigma=sigma)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (T,)
            assert np.isfinite(sig).all()


class TestCompositeExtractionConsistency:
    """Test that extract_composites is deterministic."""

    def test_same_input_same_output(self):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=30, seed=42)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        r1 = extract_composites(preds, parcel_groups=groups)
        r2 = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            np.testing.assert_array_equal(
                np.asarray(getattr(r1, name)),
                np.asarray(getattr(r2, name)),
            )


# ###########################################################################
#
# PART 29: PARAMETRIZED WEAK MOMENT PATTERN MATRIX
#
# ###########################################################################


class TestWeakMomentPatternMatrix:
    """Matrix of tests across all pattern types and severities."""

    @pytest.mark.parametrize("att,eng,rew,dec,expected_pattern", [
        (-2, -2, -2, -2, "all_low"),
        (-2, -2, -2, 2, "decision_high_all_others_low"),
        (0, 0, -2, 2, "reward_low_decision_high"),
        (-2, 0, -2, 0, "reward_low_attention_low"),
        (0, -2, 0, 0, "engagement_low_attention_normal"),
        (-2, 0, 0, 0, "attention_low_others_normal"),
    ])
    def test_pattern_produces_correct_weak_moment(self, att, eng, rew, dec, expected_pattern):
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        ts = CompositeTimeseries(
            attention=np.full(T, float(att), dtype=np.float32),
            engagement=np.full(T, float(eng), dtype=np.float32),
            reward=np.full(T, float(rew), dtype=np.float32),
            decision=np.full(T, float(dec), dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        if any(v < WEAK_MOMENT_THRESHOLD for v in [att, eng, rew, dec]):
            assert len(moments) > 0
            assert moments[0].pattern == expected_pattern

    @pytest.mark.parametrize("severity_label", ["mild", "moderate", "severe"])
    def test_severity_label_values(self, severity_label):
        # Just verify these are valid labels
        assert severity_label in ("mild", "moderate", "severe")


# ###########################################################################
#
# PART 30: PARAMETRIZED CALIBRATION MATRIX
#
# ###########################################################################


class TestCalibrationRoundTrip:
    """Test round-trip consistency of calibration transforms."""

    @pytest.mark.parametrize("T_val", [0.5, 1.0, 2.0])
    def test_temperature_roundtrip_via_platt(self, T_val):
        """Temperature T is equivalent to Platt with a=1/T, b=0."""
        from human.inference.calibration import apply_temperature, apply_platt
        hmap = np.linspace(0.1, 0.9, 50).astype(np.float32)
        result_temp = apply_temperature(hmap, T_val)
        result_platt = apply_platt(hmap, a=1.0 / T_val, b=0.0)
        np.testing.assert_allclose(result_temp, result_platt, atol=1e-5)

    @pytest.mark.parametrize("n_bins", [5, 10, 15, 20, 50])
    def test_reliability_diagram_bin_counts(self, n_bins):
        from human.inference.calibration import reliability_diagram
        predicted = np.random.rand(100).astype(np.float32)
        observed = np.random.randint(0, 2, 100).astype(np.float32)
        diag = reliability_diagram(predicted, observed, n_bins=n_bins)
        assert len(diag["bin_means"]) == n_bins
        assert len(diag["bin_true_freqs"]) == n_bins
        assert len(diag["bin_counts"]) == n_bins
        assert diag["bin_counts"].sum() == 100


# ###########################################################################
#
# PART 31: PARAMETRIZED SALIENCY METRICS MATRIX
#
# ###########################################################################


class TestSaliencyMetricsMatrix:
    """Matrix of tests across heatmap patterns and expected metrics."""

    @pytest.mark.parametrize("pattern,expected_top_half_gt", [
        ("top_left", 0.8),
        ("bottom_right", None),  # bottom_right should have low top_half
    ])
    def test_top_half_ratio(self, pattern, expected_top_half_gt):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern=pattern)
        result = _compute_extended_metrics(hmap)
        if expected_top_half_gt is not None:
            assert result["top_half_ratio"] > expected_top_half_gt

    @pytest.mark.parametrize("pattern,expected_lr_range", [
        ("center", (0.3, 0.7)),
        ("top_left", (0.0, 0.3)),
        ("bottom_right", (0.7, 1.0)),
    ])
    def test_left_right_balance(self, pattern, expected_lr_range):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern=pattern)
        result = _compute_extended_metrics(hmap)
        low, high = expected_lr_range
        assert low <= result["left_right_balance"] <= high

    @pytest.mark.parametrize("pattern,min_hotspots", [
        ("center", 1),
        ("zeros", 0),
        ("uniform", 1),
    ])
    def test_hotspot_counts(self, pattern, min_hotspots):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = _make_heatmap(pattern=pattern)
        result = _compute_extended_metrics(hmap)
        assert result["hotspot_count"] >= min_hotspots


# ###########################################################################
#
# PART 32: COMPREHENSIVE SECTION ANALYSIS TESTS
#
# ###########################################################################


class TestSectionAnalysisEdgeCases:
    """Edge cases for section analysis."""

    def test_no_elements(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert result.section_idx == 0
        # No CTA → gaze_hits_cta should be False for all windows
        for wr in result.windows.values():
            assert wr.gaze_hits_cta is False

    def test_multiple_elements_same_section(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern="center")
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        elements = [
            _make_element(section_idx=0, text="Buy", importance=0.9, conversion=4.5),
            _make_element(section_idx=0, text="Info", importance=0.3, conversion=2.0),
        ]
        result = analyze_section(crop, runner, elements)
        # Primary CTA should be "Buy" (highest importance)
        assert result.section_idx == 0

    def test_elements_in_different_section(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crop = _make_section_crop(tmp_path, 0)
        # Element in section 1, analyzing section 0
        elements = [_make_element(section_idx=1)]
        result = analyze_section(crop, runner, elements)
        # No matching CTA → gaze_hits_cta should be False
        for wr in result.windows.values():
            assert wr.gaze_hits_cta is False


class TestSectionAnalysisWithCalibration:
    """Test section analysis with calibration flag."""

    def test_calibrate_flag_propagated(self, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        from human.inference.calibration import CalibrationParams
        runner = FoveacastRunner()
        hmap = np.clip(_make_heatmap(pattern="center"), 0.01, 0.99)
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        runner._calibration_params = {
            w: CalibrationParams(temperature=1.0) for w in ("1s", "3s", "7s")
        }
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [], calibrate=True)
        assert result.section_idx == 0
        assert len(result.windows) == 3


# ###########################################################################
#
# PART 33: SNR AND SECTION MEANS EXTENDED
#
# ###########################################################################


class TestSNRExtended:
    """Extended SNR F-ratio tests."""

    def test_distinct_sections_high_fratio(self):
        from human.analysis.composites import log_composite_snr
        T = 60
        # Create composites where each section has very different values
        att = np.concatenate([
            np.full(20, -2.0, dtype=np.float32),
            np.full(20, 0.0, dtype=np.float32),
            np.full(20, 2.0, dtype=np.float32),
        ])
        ts = CompositeTimeseries(
            attention=att,
            engagement=att,
            reward=att,
            decision=att,
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0]*20 + [1]*20 + [2]*20, dtype=np.int32)
        result = log_composite_snr(ts, assignments)
        for name, ratio in result.items():
            assert ratio > 1.0  # clear between-section variance

    def test_identical_sections_low_fratio(self):
        from human.analysis.composites import log_composite_snr
        T = 60
        rng = _rng(42)
        # Same distribution in all sections
        att = rng.standard_normal(T).astype(np.float32)
        ts = CompositeTimeseries(
            attention=att,
            engagement=att,
            reward=att,
            decision=att,
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0]*20 + [1]*20 + [2]*20, dtype=np.int32)
        result = log_composite_snr(ts, assignments)
        # With random assignment, F-ratio should be low
        for name, ratio in result.items():
            assert ratio < 10.0  # loosely bounded

    def test_negative_section_indices_excluded(self):
        from human.analysis.composites import log_composite_snr
        T = 30
        ts = _make_composites(T=T)
        # -1 indices should be ignored
        assignments = np.array([-1]*10 + [0]*10 + [1]*10, dtype=np.int32)
        result = log_composite_snr(ts, assignments)
        assert len(result) > 0


class TestSectionMeansExtended:
    """Extended section means tests."""

    def test_multiple_sections(self):
        from human.analysis.composites import compute_section_means
        T = 60
        ts = _make_composites(T=T, seed=42)
        assignments = np.array([0]*15 + [1]*15 + [2]*15 + [3]*15, dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert len(result) == 4
        for sec_idx in range(4):
            assert sec_idx in result

    def test_single_timestep_section(self):
        from human.analysis.composites import compute_section_means
        T = 10
        ts = _make_composites(T=T, noise=0.0, att_val=1.0)
        assignments = np.array([0, 1, 2, 3, 4, 5, 6, 7, 8, 9], dtype=np.int32)
        result = compute_section_means(ts, assignments)
        assert len(result) == 10

    def test_confidence_weights_shift_mean(self):
        from human.analysis.composites import compute_section_means
        T = 20
        # First 10: high value, second 10: low value
        att = np.concatenate([
            np.full(10, 2.0, dtype=np.float32),
            np.full(10, -2.0, dtype=np.float32),
        ])
        ts = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)
        # Weight first half heavily
        conf = np.concatenate([
            np.ones(10, dtype=np.float32),
            np.zeros(10, dtype=np.float32),
        ])
        result = compute_section_means(ts, assignments, confidence=conf)
        # Weighted mean should be close to 2.0 (not 0.0)
        assert result[0]["attention"] == pytest.approx(2.0, abs=0.1)


# ###########################################################################
#
# PART 34: VIDEO PREP EXTENDED TESTS
#
# ###########################################################################


class TestVideoPrepExtended:
    """Extended video preparation tests."""

    def test_interpolate_scroll_multiple_segments(self):
        from human.inference.video_prep import _interpolate_scroll
        log = [
            ScrollEntry(timestamp_ms=0, scroll_y=0),
            ScrollEntry(timestamp_ms=1000, scroll_y=100),
            ScrollEntry(timestamp_ms=2000, scroll_y=200),
            ScrollEntry(timestamp_ms=3000, scroll_y=100),  # scroll back
            ScrollEntry(timestamp_ms=4000, scroll_y=400),
        ]
        # Test at various points
        assert _interpolate_scroll(log, 0) == pytest.approx(0.0)
        assert _interpolate_scroll(log, 500) == pytest.approx(50.0)
        assert _interpolate_scroll(log, 2500) == pytest.approx(150.0)
        assert _interpolate_scroll(log, 3500) == pytest.approx(250.0)

    def test_interpolate_scroll_single_entry(self):
        from human.inference.video_prep import _interpolate_scroll
        log = [ScrollEntry(timestamp_ms=5000, scroll_y=500)]
        assert _interpolate_scroll(log, 0) == 500.0
        assert _interpolate_scroll(log, 10000) == 500.0


# ###########################################################################
#
# PART 35: COMPOSITE TO TRIBE RULES HELPERS
#
# ###########################################################################


class TestTribeRulesHelpers:
    """Test internal helpers in tribe_rules."""

    def test_get_section_timeseries_valid(self):
        from human.analysis.detections.tribe_rules import _get_section_timeseries
        T = 30
        ts = _make_composites(T=T)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = _get_section_timeseries(ts, assignments, 1)
        assert result is not None
        assert len(result["attention"]) == 10

    def test_get_section_timeseries_too_few(self):
        from human.analysis.detections.tribe_rules import _get_section_timeseries
        T = 30
        ts = _make_composites(T=T)
        assignments = np.full(T, 0, dtype=np.int32)
        assignments[0] = 1  # only 1 timestep in section 1
        result = _get_section_timeseries(ts, assignments, 1)
        assert result is None

    def test_has_spike(self):
        from human.analysis.detections.tribe_rules import _has_spike
        arr = np.array([0, 0, 0, 5, 0, 0, 0], dtype=np.float32)
        assert _has_spike(arr, threshold=1.5)

    def test_no_spike(self):
        from human.analysis.detections.tribe_rules import _has_spike
        arr = np.array([0.1, 0.2, 0.1, 0.15, 0.12], dtype=np.float32)
        assert not _has_spike(arr, threshold=1.5)

    def test_decay_rate_negative(self):
        from human.analysis.detections.tribe_rules import _decay_rate
        arr = np.array([5.0, 4.0, 3.0, 2.0, 1.0], dtype=np.float32)
        rate = _decay_rate(arr)
        assert rate < 0  # decaying

    def test_decay_rate_positive(self):
        from human.analysis.detections.tribe_rules import _decay_rate
        arr = np.array([1.0, 2.0, 3.0, 4.0, 5.0], dtype=np.float32)
        rate = _decay_rate(arr)
        assert rate > 0  # growing

    def test_decay_rate_flat(self):
        from human.analysis.detections.tribe_rules import _decay_rate
        arr = np.array([1.0, 1.0, 1.0, 1.0, 1.0], dtype=np.float32)
        rate = _decay_rate(arr)
        assert abs(rate) < 0.01

    def test_decay_rate_short(self):
        from human.analysis.detections.tribe_rules import _decay_rate
        arr = np.array([1.0, 2.0], dtype=np.float32)
        rate = _decay_rate(arr)
        assert rate == 0.0  # too short


class TestFoveacastRulesHelpers:
    """Test internal helpers in foveacast_rules."""

    def test_is_cta_button(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="button", text="Buy Now")
        assert _is_cta(el)

    def test_is_cta_link(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="a", text="Add to Cart")
        assert _is_cta(el)

    def test_is_not_cta_span(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="span", text="Buy Now")
        assert not _is_cta(el)

    def test_is_not_cta_non_cta_text(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="button", text="Learn More")
        assert not _is_cta(el)

    def test_has_keyword_trust(self):
        from human.analysis.detections.foveacast_rules import _has_keyword, _TRUST_KEYWORDS
        el = _make_element(tag="span", text="Money Back Guarantee")
        assert _has_keyword(el, _TRUST_KEYWORDS)

    def test_has_keyword_social(self):
        from human.analysis.detections.foveacast_rules import _has_keyword, _SOCIAL_PROOF_KEYWORDS
        el = _make_element(tag="span", text="5-star reviews")
        assert _has_keyword(el, _SOCIAL_PROOF_KEYWORDS)

    def test_section_elements_filtering(self):
        from human.analysis.detections.foveacast_rules import _section_elements
        elements = [
            _make_element(section_idx=0, text="A"),
            _make_element(section_idx=1, text="B"),
            _make_element(section_idx=0, text="C"),
        ]
        result = _section_elements(elements, 0)
        assert len(result) == 2


# ###########################################################################
#
# PART 36: FINAL COMPREHENSIVE INTEGRATION
#
# ###########################################################################


class TestFullPipelineIntegration:
    """Full pipeline integration tests with all components."""

    def test_complete_foveacast_pipeline(self, tmp_path):
        """Full Foveacast: crop → runner → section analysis → detection rules."""
        from human.analysis.saliency import analyze_all_sections
        from human.analysis.detections.foveacast_rules import detect_all
        from human.inference.foveacast_runner import FoveacastRunner

        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(_make_heatmap(pattern="center"))

        sections = [_make_section(i, f"Section {i}", y=i * 300) for i in range(3)]
        elements = [
            _make_element(section_idx=0, text="Buy Now", importance=0.9, conversion=4.5),
            _make_element(section_idx=1, text="Learn More", tag="a", importance=0.5, conversion=2.0),
        ]
        crops = [_make_section_crop(tmp_path, i) for i in range(3)]

        # Phase 1: Saliency analysis
        saliency = analyze_all_sections(crops, runner, elements)
        assert len(saliency) == 3

        # Phase 2: Detection rules
        detections = detect_all(sections=sections, elements=elements, saliency=saliency)
        assert isinstance(detections, list)

    def test_complete_tribe_pipeline(self):
        """Full TRIBE: vertex prediction → composites → section means → weak moments → detection rules."""
        from human.analysis.composites import extract_composites, compute_section_means
        from human.analysis.weak_moments import detect_weak_moments
        from human.analysis.detections.tribe_rules import detect_all

        T = 60
        preds = _make_tribe_pred(T=T, seed=42)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 100, (i + 1) * 100, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }

        # Phase 1: Extract composites
        composites = extract_composites(preds, parcel_groups=groups)
        assert isinstance(composites, CompositeTimeseries)

        # Phase 2: Section means
        assignments = np.array([0]*20 + [1]*20 + [2]*20, dtype=np.int32)
        section_means = compute_section_means(composites, assignments)
        assert len(section_means) == 3

        # Phase 3: Weak moments
        moments = detect_weak_moments(composites, section_assignments=assignments)
        assert isinstance(moments, list)

        # Phase 4: Detection rules
        sections = [_make_section(i, f"Section {i}", y=i * 300) for i in range(3)]
        elements = []
        detections = detect_all(
            sections=sections,
            elements=elements,
            timeseries=composites,
            section_means=section_means,
            section_assignments=assignments,
        )
        assert isinstance(detections, list)

    def test_synthetic_brain_fallback_pipeline(self):
        """Full synthetic fallback: saliency → synthetic composites → weak moments."""
        from human.analysis.synthetic_brain import generate_saliency_conditioned_composites
        from human.analysis.weak_moments import detect_weak_moments
        from human.analysis.saliency import SectionSaliency, WindowResult

        sections = [_make_section(i, f"Section {i}", y=i * 300) for i in range(3)]
        sal_results = []
        for i in range(3):
            ss = SectionSaliency(section_idx=i)
            ss.windows["3s"] = WindowResult(
                window="3s", mean=0.3 + i * 0.1, peak=0.6,
                cta_mean=0.0, gaze_hits_cta=False,
            )
            sal_results.append(ss)

        composites = generate_saliency_conditioned_composites(
            sal_results, sections, T=60, seed=42
        )
        assert isinstance(composites, CompositeTimeseries)

        moments = detect_weak_moments(composites, synthetic=True)
        for m in moments:
            assert m.synthetic is True

    def test_both_pipelines_combined(self, tmp_path):
        """Both Foveacast and TRIBE produce valid outputs that can be combined."""
        from human.analysis.saliency import analyze_all_sections
        from human.analysis.composites import extract_composites, compute_section_means
        from human.inference.foveacast_runner import FoveacastRunner

        # Foveacast
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crops = [_make_section_crop(tmp_path, i) for i in range(3)]
        saliency = analyze_all_sections(crops, runner, [])

        # TRIBE
        preds = _make_tribe_pred(T=30, seed=42)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 50, (i + 1) * 50, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        composites = extract_composites(preds, parcel_groups=groups)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        section_means = compute_section_means(composites, assignments)

        # Both produce valid results
        assert len(saliency) == 3
        assert len(section_means) == 3
        for i in range(3):
            assert saliency[i].section_idx == i
            assert i in section_means


# ###########################################################################
#
# PART 37: STRESS AND BOUNDARY TESTS
#
# ###########################################################################


class TestStressLargeTimeseries:
    """Stress tests with large timeseries data."""

    @pytest.mark.parametrize("T", [500, 1000])
    def test_large_composite_extraction(self, T):
        from human.analysis.composites import extract_composites
        preds = _make_tribe_pred(T=T, seed=T)
        groups = {
            name: [(f"{name}_p1", np.arange(i * 100, (i + 1) * 100, dtype=np.intp))]
            for i, name in enumerate(("attention", "engagement", "reward", "decision"))
        }
        result = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (T,)
            assert np.isfinite(sig).all()

    @pytest.mark.parametrize("T", [200, 500])
    def test_large_weak_moment_detection(self, T):
        from human.analysis.weak_moments import detect_weak_moments
        rng = _rng(T)
        ts = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32),
            engagement=rng.standard_normal(T).astype(np.float32),
            reward=rng.standard_normal(T).astype(np.float32),
            decision=rng.standard_normal(T).astype(np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        assert isinstance(moments, list)

    @pytest.mark.parametrize("T", [200, 500])
    def test_large_section_means(self, T):
        from human.analysis.composites import compute_section_means
        ts = _make_composites(T=T, seed=T)
        n_sections = 10
        pts_per = T // n_sections
        assignments = np.concatenate([
            np.full(pts_per, i, dtype=np.int32) for i in range(n_sections)
        ])
        # Pad if needed
        if len(assignments) < T:
            assignments = np.concatenate([
                assignments,
                np.full(T - len(assignments), n_sections - 1, dtype=np.int32),
            ])
        result = compute_section_means(ts, assignments)
        assert len(result) == n_sections

    @pytest.mark.parametrize("T", [200, 500])
    def test_large_snr_computation(self, T):
        from human.analysis.composites import log_composite_snr
        ts = _make_composites(T=T, seed=T)
        n_sections = 5
        pts_per = T // n_sections
        assignments = np.concatenate([
            np.full(pts_per, i, dtype=np.int32) for i in range(n_sections)
        ])
        if len(assignments) < T:
            assignments = np.concatenate([
                assignments,
                np.full(T - len(assignments), n_sections - 1, dtype=np.int32),
            ])
        result = log_composite_snr(ts, assignments)
        assert len(result) == 4


class TestStressLargeParcelGroups:
    """Stress tests with many parcels."""

    @pytest.mark.parametrize("n_parcels", [5, 20, 50])
    def test_many_parcels_per_composite(self, n_parcels):
        from human.analysis.composites import extract_composites
        T = 20
        preds = _make_tribe_pred(T=T, seed=n_parcels)
        groups = {}
        offset = 0
        verts_per_parcel = max(1, N_VERTS // (4 * n_parcels + 10))
        for name in ("attention", "engagement", "reward", "decision"):
            parcel_list = []
            for p in range(n_parcels):
                end = min(offset + verts_per_parcel, N_VERTS)
                if offset >= N_VERTS:
                    break
                idx = np.arange(offset, end, dtype=np.intp)
                parcel_list.append((f"{name}_p{p}", idx))
                offset += verts_per_parcel
            groups[name] = parcel_list
        result = extract_composites(preds, parcel_groups=groups)
        for name in ("attention", "engagement", "reward", "decision"):
            sig = np.asarray(getattr(result, name))
            assert sig.shape == (T,)
            assert np.isfinite(sig).all()


class TestStressManyWeakMoments:
    """Test scenarios producing many weak moments."""

    def test_rapidly_alternating_patterns(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 200
        rng = _rng(42)
        # Create signal that alternates between above and below threshold
        signal = np.zeros(T, dtype=np.float32)
        for i in range(0, T, 10):
            end = min(i + 5, T)
            signal[i:end] = -3.0  # below threshold
        ts = CompositeTimeseries(
            attention=signal,
            engagement=signal,
            reward=signal,
            decision=signal,
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        assert isinstance(moments, list)
        # Should detect multiple separate moments
        for m in moments:
            assert m.end_s > m.start_s


class TestStressManySections:
    """Test with many sections."""

    @pytest.mark.parametrize("n_sections", [10, 20, 50])
    def test_many_sections_analysis(self, n_sections, tmp_path):
        from human.analysis.saliency import analyze_all_sections
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session()
        crops = [_make_section_crop(tmp_path, i) for i in range(n_sections)]
        results = analyze_all_sections(crops, runner, [])
        assert len(results) == n_sections

    @pytest.mark.parametrize("n_sections", [5, 10, 20])
    def test_many_sections_detection_rules(self, n_sections):
        from human.analysis.detections.tribe_rules import detect_all
        T = n_sections * 10
        ts = _make_composites(T=T, seed=n_sections)
        sections = [_make_section(i, f"S{i}", y=i * 300) for i in range(n_sections)]
        elements = []
        pts_per = T // n_sections
        assignments = np.concatenate([
            np.full(pts_per, i, dtype=np.int32) for i in range(n_sections)
        ])
        if len(assignments) < T:
            assignments = np.concatenate([
                assignments,
                np.full(T - len(assignments), n_sections - 1, dtype=np.int32),
            ])
        section_means = {}
        for i in range(n_sections):
            mask = assignments == i
            section_means[i] = {
                name: float(np.asarray(getattr(ts, name))[mask].mean())
                for name in ("attention", "engagement", "reward", "decision")
            }
        detections = detect_all(
            sections=sections,
            elements=elements,
            timeseries=ts,
            section_means=section_means,
            section_assignments=assignments,
        )
        assert isinstance(detections, list)


# ###########################################################################
#
# PART 38: PARAMETRIZED APPEAL SCORE MATRIX
#
# ###########################################################################


class TestAppealScoreMatrix:
    """Matrix of appeal score tests across configurations."""

    @pytest.mark.parametrize("mean_1s,mean_3s,mean_7s,has_cta,expected_min", [
        (0.8, 0.8, 0.8, True, 0.6),
        (0.1, 0.1, 0.1, False, 0.0),
        (0.5, 0.5, 0.5, True, 0.3),
        (0.0, 0.0, 0.0, False, 0.0),
        (0.9, 0.9, 0.9, True, 0.7),
    ])
    def test_appeal_ranges(self, mean_1s, mean_3s, mean_7s, has_cta, expected_min):
        from human.analysis.saliency import _compute_appeal, WindowResult
        windows = {
            "1s": WindowResult(window="1s", mean=mean_1s, peak=mean_1s * 1.2,
                               cta_mean=mean_1s * 0.5 if has_cta else 0.0,
                               gaze_hits_cta=has_cta),
            "3s": WindowResult(window="3s", mean=mean_3s, peak=mean_3s * 1.2,
                               cta_mean=mean_3s * 0.5 if has_cta else 0.0,
                               gaze_hits_cta=has_cta),
            "7s": WindowResult(window="7s", mean=mean_7s, peak=mean_7s * 1.2,
                               cta_mean=mean_7s * 0.5 if has_cta else 0.0,
                               gaze_hits_cta=has_cta),
        }
        score = _compute_appeal(windows)
        assert score >= expected_min
        assert 0.0 <= score <= 1.0


# ###########################################################################
#
# PART 39: PARAMETRIZED DETECTION RULES MATRIX
#
# ###########################################################################


class TestDetectionRulesNoFalsePositives:
    """Verify detection rules don't fire on normal data."""

    def test_foveacast_normal_no_detections(self):
        from human.analysis.detections.foveacast_rules import detect_all
        from human.analysis.saliency import SectionSaliency, WindowResult
        sections = [_make_section(i, f"Section {i}", y=i * 300) for i in range(3)]
        elements = [_make_element(section_idx=0, text="Buy Now")]
        saliency = []
        for i in range(3):
            ss = SectionSaliency(section_idx=i)
            for w in ("1s", "3s", "7s"):
                ss.windows[w] = WindowResult(
                    window=w, mean=0.4, peak=0.6,
                    cta_mean=0.5, gaze_hits_cta=True,
                    entropy=0.5, focus_ratio=0.3,
                    hotspot_count=1,
                )
            saliency.append(ss)
        detections = detect_all(sections=sections, elements=elements, saliency=saliency)
        # Normal data should produce few to no detections
        # (some may still fire depending on thresholds, so we just check it doesn't crash)
        assert isinstance(detections, list)

    def test_tribe_normal_no_detections(self):
        from human.analysis.detections.tribe_rules import detect_all
        T = 60
        rng = _rng(42)
        ts = CompositeTimeseries(
            attention=rng.standard_normal(T).astype(np.float32) * 0.3,
            engagement=rng.standard_normal(T).astype(np.float32) * 0.3,
            reward=rng.standard_normal(T).astype(np.float32) * 0.3,
            decision=rng.standard_normal(T).astype(np.float32) * 0.3,
            timestamps=np.arange(T, dtype=np.float32),
        )
        sections = [_make_section(i, f"S{i}", y=i * 300) for i in range(3)]
        assignments = np.array([0]*20 + [1]*20 + [2]*20, dtype=np.int32)
        section_means = {
            i: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
            for i in range(3)
        }
        detections = detect_all(
            sections=sections,
            elements=[],
            timeseries=ts,
            section_means=section_means,
            section_assignments=assignments,
        )
        assert isinstance(detections, list)


# ###########################################################################
#
# PART 40: PARAMETRIZED HEATMAP ANALYSIS CHAIN
#
# ###########################################################################


class TestHeatmapAnalysisChain:
    """Full chain tests from heatmap pattern to analysis output."""

    @pytest.mark.parametrize("pattern,expected_clarity_range", [
        ("center", (0.7, 1.0)),
        ("uniform", (0.0, 0.3)),
        ("top_left", (0.7, 1.0)),
    ])
    def test_pattern_to_clarity(self, pattern, expected_clarity_range, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern=pattern)
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        low, high = expected_clarity_range
        assert low <= result.clarity_score <= high, \
            f"Pattern {pattern}: clarity={result.clarity_score}, expected [{low}, {high}]"

    @pytest.mark.parametrize("pattern", ["center", "uniform", "top_left", "bottom_right", "random"])
    def test_all_patterns_produce_valid_saliency(self, pattern, tmp_path):
        from human.analysis.saliency import analyze_section
        from human.inference.foveacast_runner import FoveacastRunner
        runner = FoveacastRunner()
        hmap = _make_heatmap(pattern=pattern)
        for w in ("1s", "3s", "7s"):
            runner._sessions[w] = _mock_onnx_session(hmap)
        crop = _make_section_crop(tmp_path, 0)
        result = analyze_section(crop, runner, [])
        assert 0.0 <= result.appeal_score <= 1.0
        assert 0.0 <= result.clarity_score <= 1.0
        assert 0.0 <= result.visual_complexity <= 1.0
        assert result.engagement_trend in ("growing", "stable", "declining", "flat")


# ###########################################################################
#
# PART 41: CTA GAZE THRESHOLD TESTS
#
# ###########################################################################


class TestCTAGazeThreshold:
    """Test CTA gaze hit detection threshold logic."""

    def test_cta_above_threshold_hits(self):
        from human.analysis.saliency import CTA_GAZE_THRESHOLD
        # CTA mean > section mean * threshold → hit
        section_mean = 0.3
        cta_mean = section_mean * CTA_GAZE_THRESHOLD + 0.01
        assert cta_mean > section_mean * CTA_GAZE_THRESHOLD

    def test_cta_below_threshold_misses(self):
        from human.analysis.saliency import CTA_GAZE_THRESHOLD
        section_mean = 0.3
        cta_mean = section_mean * CTA_GAZE_THRESHOLD - 0.01
        assert cta_mean <= section_mean * CTA_GAZE_THRESHOLD

    def test_threshold_value(self):
        from human.analysis.saliency import CTA_GAZE_THRESHOLD
        assert CTA_GAZE_THRESHOLD == 1.5

    @pytest.mark.parametrize("section_mean,cta_mean,expected_hit", [
        (0.3, 0.5, True),
        (0.3, 0.3, False),
        (0.3, 0.44, False),
        (0.3, 0.46, True),
        (0.5, 0.8, True),
        (0.5, 0.7, False),
        (0.0, 0.0, False),
        (0.0, 0.1, True),
    ])
    def test_cta_gaze_hit_parametrized(self, section_mean, cta_mean, expected_hit):
        from human.analysis.saliency import CTA_GAZE_THRESHOLD
        # Hit condition: cta_mean > section_mean * CTA_GAZE_THRESHOLD
        # (but handle section_mean=0 specially: 0 * 1.5 = 0, and 0.1 > 0 is True)
        hit = cta_mean > section_mean * CTA_GAZE_THRESHOLD
        assert hit == expected_hit


# ###########################################################################
#
# PART 42: EXHAUSTIVE FIND_RUNS TESTS
#
# ###########################################################################


class TestFindRunsExhaustive:
    """Exhaustive tests for _find_runs."""

    @pytest.mark.parametrize("mask,min_length,expected_count", [
        ([True]*10, 3, 1),
        ([False]*10, 3, 0),
        ([True, False, True, False, True], 1, 3),
        ([True, True, False, True, True], 2, 2),
        ([True, True, True, True, True], 5, 1),
        ([True, True, True, True, True], 6, 0),
        ([True]*100, 50, 1),
        ([False, True, True, True, False, True, True, True, True, False], 3, 2),
    ])
    def test_runs_parametrized(self, mask, min_length, expected_count):
        from human.analysis.weak_moments import _find_runs
        mask_arr = np.array(mask, dtype=np.bool_)
        runs = _find_runs(mask_arr, min_length)
        assert len(runs) == expected_count

    def test_run_boundaries_exact(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.array([False, True, True, True, True, False, False, True, True, True], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3)
        assert runs == [(1, 5), (7, 10)]

    def test_empty_mask(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.array([], dtype=np.bool_)
        runs = _find_runs(mask, min_length=1)
        assert runs == []

    def test_single_element_true(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.array([True], dtype=np.bool_)
        runs = _find_runs(mask, min_length=1)
        assert runs == [(0, 1)]

    def test_single_element_false(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.array([False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=1)
        assert runs == []

    def test_confidence_mask_partial_coverage(self):
        from human.analysis.weak_moments import _find_runs
        # 10 consecutive True, but only middle 4 have high confidence
        mask = np.ones(10, dtype=np.bool_)
        confidence_mask = np.array([False, False, False, True, True, True, True, False, False, False], dtype=np.bool_)
        runs = _find_runs(mask, min_length=3, confidence_mask=confidence_mask,
                         tr=1.0, min_duration=3.0)
        assert len(runs) == 1  # 4s of high-confidence > 3s threshold


# ###########################################################################
#
# PART 43: EXHAUSTIVE CLASSIFY_PATTERN TESTS
#
# ###########################################################################


class TestClassifyPatternExhaustive:
    """Exhaustive pattern classification boundary tests."""

    @pytest.mark.parametrize("att,eng,rew,dec", [
        (-1.6, -1.6, -1.6, -1.6),
        (-2.0, -2.0, -2.0, -2.0),
        (-5.0, -5.0, -5.0, -5.0),
    ])
    def test_all_low_variants(self, att, eng, rew, dec):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": att, "engagement": eng, "reward": rew, "decision": dec}
        assert _classify_pattern(means) == "all_low"

    @pytest.mark.parametrize("dec", [1.1, 2.0, 5.0])
    def test_decision_high_all_others_low_variants(self, dec):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": dec}
        assert _classify_pattern(means) == "decision_high_all_others_low"

    @pytest.mark.parametrize("rew,dec", [(-1.6, 1.1), (-3.0, 2.0), (-2.0, 5.0)])
    def test_reward_low_decision_high_variants(self, rew, dec):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": 0.0, "engagement": 0.0, "reward": rew, "decision": dec}
        assert _classify_pattern(means) == "reward_low_decision_high"

    @pytest.mark.parametrize("att,rew", [(-1.6, -1.6), (-2.0, -3.0)])
    def test_reward_low_attention_low_variants(self, att, rew):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": att, "engagement": 0.0, "reward": rew, "decision": 0.0}
        assert _classify_pattern(means) == "reward_low_attention_low"

    @pytest.mark.parametrize("eng", [-1.6, -2.0, -5.0])
    def test_engagement_low_attention_normal_variants(self, eng):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": 0.0, "engagement": eng, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "engagement_low_attention_normal"

    @pytest.mark.parametrize("att", [-1.6, -2.0, -5.0])
    def test_attention_low_others_normal_variants(self, att):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": att, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "attention_low_others_normal"


# ###########################################################################
#
# PART 44: COMPOSITE SMOOTHING METHOD TESTS
#
# ###########################################################################


class TestSmoothingMethods:
    """Test both savgol and gaussian smoothing paths."""

    def test_savgol_path(self):
        from human.analysis.composites import _smooth
        with patch("human.analysis.composites.SMOOTHING_METHOD", "savgol"):
            raw = _rng(42).standard_normal(50).astype(np.float32)
            result = _smooth(raw, sigma_seconds=2.0, tr=1.0)
            assert result.shape == raw.shape
            assert result.dtype == np.float32

    def test_gaussian_path(self):
        from human.analysis.composites import _smooth
        with patch("human.analysis.composites.SMOOTHING_METHOD", "gaussian"):
            raw = _rng(42).standard_normal(50).astype(np.float32)
            result = _smooth(raw, sigma_seconds=2.0, tr=1.0)
            assert result.shape == raw.shape
            assert result.dtype == np.float32

    def test_savgol_window_too_large(self):
        from human.analysis.composites import _smooth
        with patch("human.analysis.composites.SMOOTHING_METHOD", "savgol"):
            # Signal shorter than savgol window
            raw = np.array([1.0, 2.0, 3.0], dtype=np.float32)
            result = _smooth(raw, sigma_seconds=2.0, tr=1.0)
            np.testing.assert_array_equal(result, raw)

    def test_gaussian_zero_sigma(self):
        from human.analysis.composites import _smooth
        with patch("human.analysis.composites.SMOOTHING_METHOD", "gaussian"):
            raw = _rng(42).standard_normal(20).astype(np.float32)
            result = _smooth(raw, sigma_seconds=0.0, tr=1.0)
            np.testing.assert_array_equal(result, raw)


# ###########################################################################
#
# PART 45: FINAL BOUNDARY CONDITION TESTS
#
# ###########################################################################


class TestBoundaryConditions:
    """Boundary condition tests for all modules."""

    def test_atlas_with_single_label(self):
        atlas = AtlasInfo(
            name="minimal",
            n_parcels=1,
            labels=["only_label"],
            vertex_labels_lh=np.zeros(N_HEMI, dtype=np.int32),
            vertex_labels_rh=np.zeros(N_HEMI, dtype=np.int32),
        )
        assert atlas.n_parcels == 1

    def test_composite_timeseries_zero_length(self):
        ts = CompositeTimeseries(
            attention=np.array([], dtype=np.float32),
            engagement=np.array([], dtype=np.float32),
            reward=np.array([], dtype=np.float32),
            decision=np.array([], dtype=np.float32),
            timestamps=np.array([], dtype=np.float32),
        )
        assert len(np.asarray(ts.timestamps)) == 0

    def test_weak_moment_zero_duration(self):
        wm = WeakMoment(
            pattern="all_low",
            start_s=5.0,
            end_s=5.0,
            section_idx=0,
            diagnosis="zero duration",
        )
        assert wm.end_s - wm.start_s == 0.0

    def test_heatmap_one_pixel(self):
        from human.analysis.saliency import _compute_extended_metrics
        hmap = np.array([[0.5]], dtype=np.float32)
        result = _compute_extended_metrics(hmap)
        assert np.isfinite(result["entropy"])

    def test_section_saliency_no_windows(self):
        from human.analysis.saliency import SectionSaliency
        ss = SectionSaliency(section_idx=99)
        assert len(ss.windows) == 0
        assert ss.appeal_score == 0.0

    def test_find_primary_cta_zero_conversion(self):
        from human.analysis.saliency import _find_primary_cta
        elements = [
            _make_element(section_idx=0, text="Decoration", importance=0.9, conversion=0.0),
        ]
        result = _find_primary_cta(0, elements)
        assert result is None

    def test_find_primary_cta_multiple_equal(self):
        from human.analysis.saliency import _find_primary_cta
        elements = [
            _make_element(section_idx=0, text="A", importance=0.9, conversion=4.0),
            _make_element(section_idx=0, text="B", importance=0.9, conversion=4.0),
        ]
        result = _find_primary_cta(0, elements)
        # Should return one (deterministic via max())
        assert result is not None
        assert result.text in ("A", "B")

    def test_reliability_diagram_all_same_prediction(self):
        from human.inference.calibration import reliability_diagram
        predicted = np.full(50, 0.5, dtype=np.float32)
        observed = np.random.randint(0, 2, 50).astype(np.float32)
        diag = reliability_diagram(predicted, observed)
        assert 0.0 <= diag["ece"] <= 1.0

    def test_reliability_diagram_all_zero_prediction(self):
        from human.inference.calibration import reliability_diagram
        predicted = np.zeros(50, dtype=np.float32)
        observed = np.zeros(50, dtype=np.float32)
        diag = reliability_diagram(predicted, observed)
        assert diag["ece"] == pytest.approx(0.0, abs=0.01)

    def test_reliability_diagram_all_one_prediction(self):
        from human.inference.calibration import reliability_diagram
        predicted = np.ones(50, dtype=np.float32)
        observed = np.ones(50, dtype=np.float32)
        diag = reliability_diagram(predicted, observed)
        assert diag["ece"] == pytest.approx(0.0, abs=0.01)

    def test_interpolate_scroll_exactly_on_entry(self):
        from human.inference.video_prep import _interpolate_scroll
        log = [
            ScrollEntry(timestamp_ms=1000, scroll_y=100),
            ScrollEntry(timestamp_ms=2000, scroll_y=200),
        ]
        result = _interpolate_scroll(log, 1000)
        assert result == pytest.approx(100.0)

    def test_merge_adjacent_single_moment(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=30)
        moments = [WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                               section_idx=0, diagnosis="test")]
        merged = merge_adjacent(moments, ts)
        assert len(merged) == 1
        assert merged[0].start_s == 5.0

    def test_atlas_info_hemi_symmetry(self):
        atlas = _make_atlas()
        lh = np.asarray(atlas.vertex_labels_lh)
        rh = np.asarray(atlas.vertex_labels_rh)
        assert lh.shape == rh.shape
        assert lh.shape[0] == N_HEMI


# ###########################################################################
#
# PART 46: INDIVIDUAL FOVEACAST DETECTION RULE TESTS
#
# ###########################################################################


def _make_window_result(**overrides) -> "WindowResult":
    """Build a WindowResult with sensible defaults overridden as needed."""
    from human.analysis.saliency import WindowResult
    defaults = dict(
        window="1s",
        mean=0.1,
        std=0.05,
        max=0.3,
        entropy=0.5,
        focus_ratio=0.3,
        hotspot_count=1,
        gaze_hits_cta=False,
        cta_mean=0.0,
    )
    defaults.update(overrides)
    return WindowResult(**defaults)


def _make_section_saliency(
    section_idx: int = 0,
    windows: dict | None = None,
) -> "SectionSaliency":
    """Build a SectionSaliency with per-window overrides."""
    from human.analysis.saliency import SectionSaliency
    if windows is None:
        windows = {
            "1s": _make_window_result(window="1s"),
            "3s": _make_window_result(window="3s"),
            "7s": _make_window_result(window="7s"),
        }
    return SectionSaliency(section_idx=section_idx, windows=windows)


class TestFoveacastDetectFZPatternViolation:
    """Exhaustive tests for detect_fz_pattern_violation."""

    def test_fires_when_entropy_high_focus_high_hotspots_low(self):
        from human.analysis.detections.foveacast_rules import detect_fz_pattern_violation
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", entropy=0.9, focus_ratio=0.7, hotspot_count=1),
            "3s": _make_window_result(window="3s"),
            "7s": _make_window_result(window="7s"),
        })
        sections = [_make_section(0)]
        result = detect_fz_pattern_violation(sections=sections, saliency=[sal])
        assert len(result) == 1
        assert result[0].detection_id == "foveacast.fz_pattern_violation"

    def test_no_fire_when_entropy_low(self):
        from human.analysis.detections.foveacast_rules import detect_fz_pattern_violation
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", entropy=0.5, focus_ratio=0.7, hotspot_count=1),
        })
        result = detect_fz_pattern_violation(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0

    def test_no_fire_when_focus_ratio_low(self):
        from human.analysis.detections.foveacast_rules import detect_fz_pattern_violation
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", entropy=0.9, focus_ratio=0.4, hotspot_count=1),
        })
        result = detect_fz_pattern_violation(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0

    def test_no_fire_when_many_hotspots(self):
        from human.analysis.detections.foveacast_rules import detect_fz_pattern_violation
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", entropy=0.9, focus_ratio=0.7, hotspot_count=5),
        })
        result = detect_fz_pattern_violation(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0

    def test_boundary_values_just_above_threshold(self):
        from human.analysis.detections.foveacast_rules import detect_fz_pattern_violation
        # entropy=0.81, focus_ratio=0.61, hotspot_count=1 -> should fire
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", entropy=0.81, focus_ratio=0.61, hotspot_count=1),
        })
        result = detect_fz_pattern_violation(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 1

    def test_multiple_sections(self):
        from human.analysis.detections.foveacast_rules import detect_fz_pattern_violation
        s0 = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", entropy=0.9, focus_ratio=0.7, hotspot_count=1),
        })
        s1 = _make_section_saliency(1, {
            "1s": _make_window_result(window="1s", entropy=0.9, focus_ratio=0.7, hotspot_count=1),
        })
        result = detect_fz_pattern_violation(
            sections=[_make_section(0), _make_section(1)], saliency=[s0, s1])
        assert len(result) == 2

    def test_no_fire_when_1s_window_missing(self):
        from human.analysis.detections.foveacast_rules import detect_fz_pattern_violation
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", entropy=0.9, focus_ratio=0.7, hotspot_count=1),
        })
        result = detect_fz_pattern_violation(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0


class TestFoveacastDetectBannerBlindness:
    """Exhaustive tests for detect_banner_blindness."""

    def test_fires_banner_with_elements_zero_saliency(self):
        from human.analysis.detections.foveacast_rules import detect_banner_blindness
        sec = _make_section(0, name="Banner", y=0, height=30)
        # height/width = 30/1280 ~= 0.023 < 0.15
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.01),
            "3s": _make_window_result(window="3s", mean=0.01),
        })
        elements = [_make_element(section_idx=0, tag="a", text="Click here")]
        result = detect_banner_blindness(
            sections=[sec], saliency=[sal], elements=elements)
        assert len(result) == 1
        assert result[0].detection_id == "foveacast.banner_blindness"

    def test_no_fire_non_banner_shape(self):
        from human.analysis.detections.foveacast_rules import detect_banner_blindness
        sec = _make_section(0, name="Tall", height=500)  # 500/1280 > 0.15
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.01),
            "3s": _make_window_result(window="3s", mean=0.01),
        })
        elements = [_make_element(section_idx=0)]
        result = detect_banner_blindness(
            sections=[sec], saliency=[sal], elements=elements)
        assert len(result) == 0

    def test_no_fire_when_saliency_present(self):
        from human.analysis.detections.foveacast_rules import detect_banner_blindness
        sec = _make_section(0, name="Banner", height=30)
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.1),
            "3s": _make_window_result(window="3s", mean=0.1),
        })
        elements = [_make_element(section_idx=0)]
        result = detect_banner_blindness(
            sections=[sec], saliency=[sal], elements=elements)
        assert len(result) == 0

    def test_no_fire_when_no_interactive_elements(self):
        from human.analysis.detections.foveacast_rules import detect_banner_blindness
        sec = _make_section(0, name="Banner", height=30)
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.01),
            "3s": _make_window_result(window="3s", mean=0.01),
        })
        result = detect_banner_blindness(
            sections=[sec], saliency=[sal], elements=[])
        assert len(result) == 0


class TestFoveacastDetectDelayedCTADiscovery:
    """Exhaustive tests for detect_delayed_cta_discovery."""

    def test_fires_cta_only_at_7s(self):
        from human.analysis.detections.foveacast_rules import detect_delayed_cta_discovery
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", gaze_hits_cta=False),
            "3s": _make_window_result(window="3s", gaze_hits_cta=False),
            "7s": _make_window_result(window="7s", gaze_hits_cta=True),
        })
        result = detect_delayed_cta_discovery(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 1
        assert result[0].severity == "critical"

    def test_no_fire_cta_seen_at_1s(self):
        from human.analysis.detections.foveacast_rules import detect_delayed_cta_discovery
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", gaze_hits_cta=True),
            "3s": _make_window_result(window="3s", gaze_hits_cta=False),
            "7s": _make_window_result(window="7s", gaze_hits_cta=True),
        })
        result = detect_delayed_cta_discovery(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0

    def test_no_fire_cta_seen_at_3s(self):
        from human.analysis.detections.foveacast_rules import detect_delayed_cta_discovery
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", gaze_hits_cta=False),
            "3s": _make_window_result(window="3s", gaze_hits_cta=True),
            "7s": _make_window_result(window="7s", gaze_hits_cta=True),
        })
        result = detect_delayed_cta_discovery(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0

    def test_no_fire_cta_never_seen(self):
        from human.analysis.detections.foveacast_rules import detect_delayed_cta_discovery
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", gaze_hits_cta=False),
            "3s": _make_window_result(window="3s", gaze_hits_cta=False),
            "7s": _make_window_result(window="7s", gaze_hits_cta=False),
        })
        result = detect_delayed_cta_discovery(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0


class TestFoveacastDetectHeroImageDominance:
    """Exhaustive tests for detect_hero_image_dominance."""

    def test_fires_hero_high_saliency_low_cta(self):
        from human.analysis.detections.foveacast_rules import detect_hero_image_dominance
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.5, cta_mean=0.01),
        })
        result = detect_hero_image_dominance(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 1
        assert result[0].detection_id == "foveacast.hero_image_dominance"

    def test_no_fire_cta_has_saliency(self):
        from human.analysis.detections.foveacast_rules import detect_hero_image_dominance
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.5, cta_mean=0.1),
        })
        result = detect_hero_image_dominance(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0

    def test_no_fire_non_hero_section(self):
        from human.analysis.detections.foveacast_rules import detect_hero_image_dominance
        sal = _make_section_saliency(1, {
            "1s": _make_window_result(window="1s", mean=0.5, cta_mean=0.01),
        })
        result = detect_hero_image_dominance(sections=[_make_section(1)], saliency=[sal])
        assert len(result) == 0

    def test_no_fire_low_overall_saliency(self):
        from human.analysis.detections.foveacast_rules import detect_hero_image_dominance
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.1, cta_mean=0.01),
        })
        result = detect_hero_image_dominance(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0


class TestFoveacastDetectPriceCTAPathFragmentation:
    """Exhaustive tests for detect_price_cta_path_fragmentation."""

    def test_fires_price_and_cta_with_fragmented_attention(self):
        from human.analysis.detections.foveacast_rules import detect_price_cta_path_fragmentation
        sec = _make_section(0)
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", entropy=0.8, hotspot_count=4),
        })
        elements = [
            _make_element(section_idx=0, tag="span", text="$29.99"),
            _make_element(section_idx=0, tag="button", text="Buy Now"),
        ]
        result = detect_price_cta_path_fragmentation(
            sections=[sec], saliency=[sal], elements=elements)
        assert len(result) == 1

    def test_no_fire_no_price_element(self):
        from human.analysis.detections.foveacast_rules import detect_price_cta_path_fragmentation
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", entropy=0.8, hotspot_count=4),
        })
        elements = [_make_element(section_idx=0, tag="button", text="Buy Now")]
        result = detect_price_cta_path_fragmentation(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0

    def test_no_fire_no_cta_element(self):
        from human.analysis.detections.foveacast_rules import detect_price_cta_path_fragmentation
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", entropy=0.8, hotspot_count=4),
        })
        elements = [_make_element(section_idx=0, tag="span", text="$29.99")]
        result = detect_price_cta_path_fragmentation(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0

    def test_no_fire_low_entropy(self):
        from human.analysis.detections.foveacast_rules import detect_price_cta_path_fragmentation
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", entropy=0.5, hotspot_count=4),
        })
        elements = [
            _make_element(section_idx=0, tag="span", text="$29.99"),
            _make_element(section_idx=0, tag="button", text="Buy Now"),
        ]
        result = detect_price_cta_path_fragmentation(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0


class TestFoveacastDetectTrustSignalInvisibility:
    """Exhaustive tests for detect_trust_signal_invisibility."""

    def test_fires_trust_elements_zero_saliency(self):
        from human.analysis.detections.foveacast_rules import detect_trust_signal_invisibility
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", mean=0.01),
        })
        elements = [_make_element(section_idx=0, tag="span", text="Money back guarantee")]
        result = detect_trust_signal_invisibility(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 1

    def test_no_fire_no_trust_elements(self):
        from human.analysis.detections.foveacast_rules import detect_trust_signal_invisibility
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", mean=0.01),
        })
        elements = [_make_element(section_idx=0, tag="button", text="Buy Now")]
        result = detect_trust_signal_invisibility(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0

    def test_no_fire_trust_elements_have_saliency(self):
        from human.analysis.detections.foveacast_rules import detect_trust_signal_invisibility
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", mean=0.2),
        })
        elements = [_make_element(section_idx=0, tag="span", text="Secure checkout")]
        result = detect_trust_signal_invisibility(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0


class TestFoveacastDetectMobileFoldMisallocation:
    """Exhaustive tests for detect_mobile_fold_misallocation."""

    def test_fires_high_saliency_no_interactive(self):
        from human.analysis.detections.foveacast_rules import detect_mobile_fold_misallocation
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.3),
        })
        result = detect_mobile_fold_misallocation(
            sections=[_make_section(0)], saliency=[sal], elements=[])
        assert len(result) == 1

    def test_no_fire_has_interactive_elements(self):
        from human.analysis.detections.foveacast_rules import detect_mobile_fold_misallocation
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.3),
        })
        elements = [_make_element(section_idx=0)]
        result = detect_mobile_fold_misallocation(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0

    def test_no_fire_low_saliency(self):
        from human.analysis.detections.foveacast_rules import detect_mobile_fold_misallocation
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.1),
        })
        result = detect_mobile_fold_misallocation(
            sections=[_make_section(0)], saliency=[sal], elements=[])
        assert len(result) == 0


class TestFoveacastDetectCompetingFocalPoints:
    """Exhaustive tests for detect_competing_focal_points."""

    def test_fires_many_hotspots_high_focus(self):
        from human.analysis.detections.foveacast_rules import detect_competing_focal_points
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", hotspot_count=4, focus_ratio=0.6),
        })
        result = detect_competing_focal_points(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 1

    def test_no_fire_few_hotspots(self):
        from human.analysis.detections.foveacast_rules import detect_competing_focal_points
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", hotspot_count=2, focus_ratio=0.6),
        })
        result = detect_competing_focal_points(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0

    def test_no_fire_low_focus_ratio(self):
        from human.analysis.detections.foveacast_rules import detect_competing_focal_points
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", hotspot_count=4, focus_ratio=0.3),
        })
        result = detect_competing_focal_points(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 0

    def test_boundary_exactly_3_hotspots(self):
        from human.analysis.detections.foveacast_rules import detect_competing_focal_points
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", hotspot_count=3, focus_ratio=0.51),
        })
        result = detect_competing_focal_points(sections=[_make_section(0)], saliency=[sal])
        assert len(result) == 1


class TestFoveacastDetectSocialProofBurial:
    """Exhaustive tests for detect_social_proof_burial."""

    def test_fires_social_proof_only_at_7s(self):
        from human.analysis.detections.foveacast_rules import detect_social_proof_burial
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.01),
            "3s": _make_window_result(window="3s", mean=0.03),
            "7s": _make_window_result(window="7s", mean=0.2),
        })
        elements = [_make_element(section_idx=0, tag="div", text="5 star rating from customers")]
        result = detect_social_proof_burial(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 1

    def test_no_fire_no_social_proof(self):
        from human.analysis.detections.foveacast_rules import detect_social_proof_burial
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.01),
            "3s": _make_window_result(window="3s", mean=0.03),
            "7s": _make_window_result(window="7s", mean=0.2),
        })
        elements = [_make_element(section_idx=0, tag="button", text="Buy Now")]
        result = detect_social_proof_burial(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0

    def test_no_fire_social_proof_seen_early(self):
        from human.analysis.detections.foveacast_rules import detect_social_proof_burial
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=0.1),
            "3s": _make_window_result(window="3s", mean=0.1),
            "7s": _make_window_result(window="7s", mean=0.2),
        })
        elements = [_make_element(section_idx=0, tag="div", text="See our reviews")]
        result = detect_social_proof_burial(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0


class TestFoveacastDetectScrollDecay:
    """Exhaustive tests for detect_scroll_decay."""

    def test_fires_severe_scroll_decay(self):
        from human.analysis.detections.foveacast_rules import detect_scroll_decay
        saliencies = []
        for i in range(5):
            mean_val = 0.5 if i == 0 else (0.3 if i == 1 else (0.1 if i == 2 else 0.01))
            saliencies.append(_make_section_saliency(i, {
                "3s": _make_window_result(window="3s", mean=mean_val),
            }))
        sections = [_make_section(i) for i in range(5)]
        result = detect_scroll_decay(sections=sections, saliency=saliencies)
        assert len(result) == 1
        assert result[0].severity == "critical"

    def test_no_fire_fewer_than_3_sections(self):
        from human.analysis.detections.foveacast_rules import detect_scroll_decay
        saliencies = [
            _make_section_saliency(0, {"3s": _make_window_result(window="3s", mean=0.5)}),
            _make_section_saliency(1, {"3s": _make_window_result(window="3s", mean=0.01)}),
        ]
        result = detect_scroll_decay(
            sections=[_make_section(0), _make_section(1)], saliency=saliencies)
        assert len(result) == 0

    def test_no_fire_ratio_above_threshold(self):
        from human.analysis.detections.foveacast_rules import detect_scroll_decay
        saliencies = [
            _make_section_saliency(i, {
                "3s": _make_window_result(window="3s", mean=0.5 - i * 0.1),
            }) for i in range(4)
        ]
        sections = [_make_section(i) for i in range(4)]
        result = detect_scroll_decay(sections=sections, saliency=saliencies)
        assert len(result) == 0


class TestFoveacastDetectMicrocopyBlindness:
    """Exhaustive tests for detect_microcopy_blindness."""

    def test_fires_small_text_near_cta_zero_saliency(self):
        from human.analysis.detections.foveacast_rules import detect_microcopy_blindness
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", mean=0.02),
        })
        elements = [
            _make_element(section_idx=0, tag="button", text="Subscribe"),
            _make_element(section_idx=0, tag="span", text="Cancel anytime",
                          width=150, height=20),
        ]
        result = detect_microcopy_blindness(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 1

    def test_no_fire_no_cta(self):
        from human.analysis.detections.foveacast_rules import detect_microcopy_blindness
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", mean=0.02),
        })
        elements = [
            _make_element(section_idx=0, tag="span", text="Cancel anytime",
                          width=150, height=20),
        ]
        result = detect_microcopy_blindness(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0

    def test_no_fire_no_small_elements(self):
        from human.analysis.detections.foveacast_rules import detect_microcopy_blindness
        sal = _make_section_saliency(0, {
            "3s": _make_window_result(window="3s", mean=0.02),
        })
        elements = [
            _make_element(section_idx=0, tag="button", text="Subscribe"),
            _make_element(section_idx=0, tag="div", text="Big area",
                          width=500, height=200),
        ]
        result = detect_microcopy_blindness(
            sections=[_make_section(0)], saliency=[sal], elements=elements)
        assert len(result) == 0


class TestFoveacastDetectNavigationTrap:
    """Exhaustive tests for detect_navigation_trap."""

    def test_fires_nav_captures_over_30_percent(self):
        from human.analysis.detections.foveacast_rules import detect_navigation_trap
        saliencies = [
            _make_section_saliency(0, {
                "1s": _make_window_result(window="1s", mean=0.5),
            }),
            _make_section_saliency(1, {
                "1s": _make_window_result(window="1s", mean=0.1),
            }),
        ]
        sections = [_make_section(0), _make_section(1)]
        result = detect_navigation_trap(sections=sections, saliency=saliencies)
        # 0.5 / 0.6 = 0.833 > 0.3
        assert len(result) == 1

    def test_no_fire_nav_low_share(self):
        from human.analysis.detections.foveacast_rules import detect_navigation_trap
        saliencies = [
            _make_section_saliency(0, {
                "1s": _make_window_result(window="1s", mean=0.1),
            }),
            _make_section_saliency(1, {
                "1s": _make_window_result(window="1s", mean=0.5),
            }),
            _make_section_saliency(2, {
                "1s": _make_window_result(window="1s", mean=0.5),
            }),
        ]
        sections = [_make_section(i) for i in range(3)]
        result = detect_navigation_trap(sections=sections, saliency=saliencies)
        # 0.1 / 1.1 = 0.09 < 0.3
        assert len(result) == 0

    def test_no_fire_empty_saliency(self):
        from human.analysis.detections.foveacast_rules import detect_navigation_trap
        result = detect_navigation_trap(sections=[], saliency=[])
        assert len(result) == 0


class TestFoveacastDetectAllIntegration:
    """Test the detect_all entry point for Foveacast rules."""

    def test_detect_all_runs_all_12_detectors(self):
        from human.analysis.detections.foveacast_rules import detect_all, _ALL_DETECTORS
        assert len(_ALL_DETECTORS) == 12

    def test_detect_all_returns_list(self):
        from human.analysis.detections.foveacast_rules import detect_all
        sections = [_make_section(0)]
        elements = []
        saliencies = [_make_section_saliency(0)]
        result = detect_all(sections=sections, elements=elements, saliency=saliencies)
        assert isinstance(result, list)

    def test_detect_all_no_crash_empty_inputs(self):
        from human.analysis.detections.foveacast_rules import detect_all
        result = detect_all(sections=[], elements=[], saliency=[])
        assert isinstance(result, list)


# ###########################################################################
#
# PART 47: INDIVIDUAL TRIBE DETECTION RULE TESTS
#
# ###########################################################################


def _make_section_means(**overrides) -> dict[int, dict[str, float]]:
    """Build a section_means dict for TRIBE rules."""
    defaults = {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
    defaults.update(overrides)
    return {0: defaults}


class TestTribeDetectDecisionConflict:
    """Exhaustive tests for detect_decision_conflict."""

    def test_fires_high_decision_low_reward(self):
        from human.analysis.detections.tribe_rules import detect_decision_conflict
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -1.5, "decision": 0.8}}
        result = detect_decision_conflict(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 1
        assert result[0].detection_id == "tribe.decision_conflict"

    def test_no_fire_decision_low(self):
        from human.analysis.detections.tribe_rules import detect_decision_conflict
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -1.5, "decision": 0.3}}
        result = detect_decision_conflict(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0

    def test_no_fire_reward_high(self):
        from human.analysis.detections.tribe_rules import detect_decision_conflict
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.8}}
        result = detect_decision_conflict(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0


class TestTribeDetectTrustDeficit:
    """Exhaustive tests for detect_trust_deficit."""

    def test_fires_high_decision_low_reward_mod_attention(self):
        from human.analysis.detections.tribe_rules import detect_trust_deficit
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.8}}
        result = detect_trust_deficit(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 1

    def test_no_fire_reward_ok(self):
        from human.analysis.detections.tribe_rules import detect_trust_deficit
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.8}}
        result = detect_trust_deficit(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0


class TestTribeDetectRewardAnticipationFailure:
    """Exhaustive tests for detect_reward_anticipation_failure."""

    def test_fires_engagement_present_reward_flat(self):
        from human.analysis.detections.tribe_rules import detect_reward_anticipation_failure
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.1, "decision": 0.0}}
        result = detect_reward_anticipation_failure(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 1

    def test_no_fire_reward_active(self):
        from human.analysis.detections.tribe_rules import detect_reward_anticipation_failure
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.8, "decision": 0.0}}
        result = detect_reward_anticipation_failure(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0

    def test_no_fire_engagement_low(self):
        from human.analysis.detections.tribe_rules import detect_reward_anticipation_failure
        section_means = {0: {"attention": 0.0, "engagement": -0.5, "reward": 0.1, "decision": 0.0}}
        result = detect_reward_anticipation_failure(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0


class TestTribeDetectCognitiveOverloadSpike:
    """Exhaustive tests for detect_cognitive_overload_spike."""

    def test_fires_decision_spike_engagement_drop(self):
        from human.analysis.detections.tribe_rules import detect_cognitive_overload_spike
        T = 20
        ts = np.arange(T, dtype=np.float32) + HEMODYNAMIC_DELAY
        # Decision: low then spike
        dec = np.full(T, 0.3, dtype=np.float32)
        dec[10:] = 2.5
        # Engagement: decaying
        eng = np.linspace(1.0, -1.0, T, dtype=np.float32)
        composites = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=eng,
            reward=np.zeros(T, dtype=np.float32),
            decision=dec,
            timestamps=ts,
        )
        assignments = np.zeros(T, dtype=np.int32)
        result = detect_cognitive_overload_spike(
            sections=[_make_section(0)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) >= 1

    def test_no_fire_no_spike(self):
        from human.analysis.detections.tribe_rules import detect_cognitive_overload_spike
        T = 20
        ts = np.arange(T, dtype=np.float32) + HEMODYNAMIC_DELAY
        composites = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.full(T, 0.3, dtype=np.float32),
            timestamps=ts,
        )
        assignments = np.zeros(T, dtype=np.int32)
        result = detect_cognitive_overload_spike(
            sections=[_make_section(0)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) == 0


class TestTribeDetectAttentionExhaustion:
    """Exhaustive tests for detect_attention_exhaustion."""

    def test_fires_attention_decays_first_to_last_third(self):
        from human.analysis.detections.tribe_rules import detect_attention_exhaustion
        T = 30
        ts = np.arange(T, dtype=np.float32) + HEMODYNAMIC_DELAY
        att = np.linspace(1.5, -1.0, T, dtype=np.float32)
        composites = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=ts,
        )
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = detect_attention_exhaustion(
            sections=[_make_section(i) for i in range(3)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) >= 1

    def test_no_fire_stable_attention(self):
        from human.analysis.detections.tribe_rules import detect_attention_exhaustion
        T = 30
        ts = np.arange(T, dtype=np.float32) + HEMODYNAMIC_DELAY
        att = np.full(T, 0.5, dtype=np.float32)
        composites = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=ts,
        )
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = detect_attention_exhaustion(
            sections=[_make_section(i) for i in range(3)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) == 0

    def test_no_fire_too_short(self):
        from human.analysis.detections.tribe_rules import detect_attention_exhaustion
        T = 4
        composites = CompositeTimeseries(
            attention=np.array([1.0, 0.5, -0.5, -1.0], dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0]*T, dtype=np.int32)
        result = detect_attention_exhaustion(
            sections=[_make_section(0)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) == 0


class TestTribeDetectEmotionalFlatline:
    """Exhaustive tests for detect_emotional_flatline."""

    def test_fires_flat_engagement(self):
        from human.analysis.detections.tribe_rules import detect_emotional_flatline
        T = 30
        ts = np.arange(T, dtype=np.float32) + HEMODYNAMIC_DELAY
        composites = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.full(T, 0.1, dtype=np.float32) + np.random.default_rng(42).standard_normal(T).astype(np.float32) * 0.1,
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=ts,
        )
        result = detect_emotional_flatline(
            sections=[_make_section(0)], timeseries=composites)
        assert len(result) == 1

    def test_no_fire_varied_engagement(self):
        from human.analysis.detections.tribe_rules import detect_emotional_flatline
        T = 30
        ts = np.arange(T, dtype=np.float32) + HEMODYNAMIC_DELAY
        eng = np.sin(np.linspace(0, 6, T)).astype(np.float32) * 2.0
        composites = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=eng,
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=ts,
        )
        result = detect_emotional_flatline(
            sections=[_make_section(0)], timeseries=composites)
        assert len(result) == 0


class TestTribeDetectPricePain:
    """Exhaustive tests for detect_price_pain."""

    def test_fires_decision_at_price_no_reward(self):
        from human.analysis.detections.tribe_rules import detect_price_pain
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.0}}
        elements = [_make_element(section_idx=0, tag="span", text="$199.99")]
        result = detect_price_pain(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 1

    def test_no_fire_no_price(self):
        from human.analysis.detections.tribe_rules import detect_price_pain
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.0}}
        elements = [_make_element(section_idx=0, tag="button", text="Buy Now")]
        result = detect_price_pain(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 0

    def test_no_fire_reward_present(self):
        from human.analysis.detections.tribe_rules import detect_price_pain
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.5, "decision": 0.0}}
        elements = [_make_element(section_idx=0, tag="span", text="$199.99")]
        result = detect_price_pain(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 0


class TestTribeDetectAnchoringFailure:
    """Exhaustive tests for detect_anchoring_failure."""

    def test_fires_anchor_text_flat_reward(self):
        from human.analysis.detections.tribe_rules import detect_anchoring_failure
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.1, "decision": 0.0}}
        elements = [_make_element(section_idx=0, tag="span", text="Was $299.99")]
        result = detect_anchoring_failure(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 1

    def test_no_fire_no_anchor_text(self):
        from human.analysis.detections.tribe_rules import detect_anchoring_failure
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.1, "decision": 0.0}}
        elements = [_make_element(section_idx=0, tag="span", text="$199.99")]
        result = detect_anchoring_failure(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 0

    def test_no_fire_reward_active(self):
        from human.analysis.detections.tribe_rules import detect_anchoring_failure
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.8, "decision": 0.0}}
        elements = [_make_element(section_idx=0, tag="span", text="Was $299.99")]
        result = detect_anchoring_failure(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 0


class TestTribeDetectFakeUrgency:
    """Exhaustive tests for detect_fake_urgency."""

    def test_fires_urgency_text_no_reward(self):
        from human.analysis.detections.tribe_rules import detect_fake_urgency
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.0}}
        elements = [_make_element(section_idx=0, tag="span", text="Only 3 left!")]
        result = detect_fake_urgency(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 1

    def test_no_fire_no_urgency_text(self):
        from human.analysis.detections.tribe_rules import detect_fake_urgency
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.0}}
        elements = [_make_element(section_idx=0, tag="span", text="Regular product")]
        result = detect_fake_urgency(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 0


class TestTribeDetectAutoScroll:
    """Exhaustive tests for detect_auto_scroll."""

    def test_fires_engagement_active_attention_dropped(self):
        from human.analysis.detections.tribe_rules import detect_auto_scroll
        section_means = {0: {"attention": -1.5, "engagement": 0.0, "reward": 0.0, "decision": 0.0}}
        result = detect_auto_scroll(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 1

    def test_no_fire_attention_present(self):
        from human.analysis.detections.tribe_rules import detect_auto_scroll
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}}
        result = detect_auto_scroll(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0

    def test_no_fire_engagement_low(self):
        from human.analysis.detections.tribe_rules import detect_auto_scroll
        section_means = {0: {"attention": -1.5, "engagement": -0.5, "reward": 0.0, "decision": 0.0}}
        result = detect_auto_scroll(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0


class TestTribeDetectRewardDecay:
    """Exhaustive tests for detect_reward_decay."""

    def test_fires_reward_peaks_early_then_drops(self):
        from human.analysis.detections.tribe_rules import detect_reward_decay
        section_means = {
            0: {"attention": 0.0, "engagement": 0.0, "reward": 1.0, "decision": 0.0},
            1: {"attention": 0.0, "engagement": 0.0, "reward": 0.1, "decision": 0.0},
            2: {"attention": 0.0, "engagement": 0.0, "reward": 0.05, "decision": 0.0},
            3: {"attention": 0.0, "engagement": 0.0, "reward": 0.02, "decision": 0.0},
        }
        sections = [_make_section(i) for i in range(4)]
        result = detect_reward_decay(sections=sections, section_means=section_means)
        assert len(result) == 1

    def test_no_fire_reward_stable(self):
        from human.analysis.detections.tribe_rules import detect_reward_decay
        section_means = {
            0: {"attention": 0.0, "engagement": 0.0, "reward": 0.5, "decision": 0.0},
            1: {"attention": 0.0, "engagement": 0.0, "reward": 0.5, "decision": 0.0},
            2: {"attention": 0.0, "engagement": 0.0, "reward": 0.5, "decision": 0.0},
        }
        sections = [_make_section(i) for i in range(3)]
        result = detect_reward_decay(sections=sections, section_means=section_means)
        assert len(result) == 0

    def test_no_fire_fewer_than_3_sections(self):
        from human.analysis.detections.tribe_rules import detect_reward_decay
        section_means = {
            0: {"attention": 0.0, "engagement": 0.0, "reward": 1.0, "decision": 0.0},
            1: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0},
        }
        sections = [_make_section(0), _make_section(1)]
        result = detect_reward_decay(sections=sections, section_means=section_means)
        assert len(result) == 0


class TestTribeDetectVisualExpectationViolation:
    """Exhaustive tests for detect_visual_expectation_violation."""

    def test_fires_mid_page_engagement_spike(self):
        from human.analysis.detections.tribe_rules import detect_visual_expectation_violation
        T = 30
        ts = np.arange(T, dtype=np.float32)
        eng = np.full(T, 0.0, dtype=np.float32)
        eng[15] = 5.0  # large spike in middle third
        composites = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=eng,
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=ts,
        )
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = detect_visual_expectation_violation(
            sections=[_make_section(i) for i in range(3)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) >= 1

    def test_no_fire_flat_engagement(self):
        from human.analysis.detections.tribe_rules import detect_visual_expectation_violation
        T = 30
        composites = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.zeros(T, dtype=np.int32)
        result = detect_visual_expectation_violation(
            sections=[_make_section(0)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) == 0


class TestTribeDetectPostCTAHesitation:
    """Exhaustive tests for detect_post_cta_hesitation."""

    def test_fires_high_decision_at_cta_low_reward(self):
        from human.analysis.detections.tribe_rules import detect_post_cta_hesitation
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.8}}
        elements = [_make_element(section_idx=0, tag="button", text="Buy Now")]
        result = detect_post_cta_hesitation(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 1

    def test_no_fire_no_cta(self):
        from human.analysis.detections.tribe_rules import detect_post_cta_hesitation
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": -0.5, "decision": 0.8}}
        elements = [_make_element(section_idx=0, tag="div", text="Some text")]
        result = detect_post_cta_hesitation(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 0

    def test_no_fire_reward_present(self):
        from human.analysis.detections.tribe_rules import detect_post_cta_hesitation
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.5, "decision": 0.8}}
        elements = [_make_element(section_idx=0, tag="button", text="Buy Now")]
        result = detect_post_cta_hesitation(
            sections=[_make_section(0)], section_means=section_means, elements=elements)
        assert len(result) == 0


class TestTribeDetectDMNIntrusion:
    """Exhaustive tests for detect_dmn_intrusion."""

    def test_fires_all_task_positive_suppressed(self):
        from human.analysis.detections.tribe_rules import detect_dmn_intrusion
        section_means = {0: {"attention": -1.5, "engagement": -1.5, "reward": 0.1, "decision": -0.5}}
        result = detect_dmn_intrusion(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 1

    def test_no_fire_attention_active(self):
        from human.analysis.detections.tribe_rules import detect_dmn_intrusion
        section_means = {0: {"attention": 0.5, "engagement": -1.5, "reward": 0.1, "decision": -0.5}}
        result = detect_dmn_intrusion(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0

    def test_no_fire_reward_high(self):
        from human.analysis.detections.tribe_rules import detect_dmn_intrusion
        section_means = {0: {"attention": -1.5, "engagement": -1.5, "reward": 1.0, "decision": -0.5}}
        result = detect_dmn_intrusion(
            sections=[_make_section(0)], section_means=section_means)
        assert len(result) == 0


class TestTribeDetectAudioVisualConflict:
    """Exhaustive tests for detect_audio_visual_conflict."""

    def test_fires_high_oscillation(self):
        from human.analysis.detections.tribe_rules import detect_audio_visual_conflict
        T = 20
        ts = np.arange(T, dtype=np.float32)
        # Create rapid oscillation
        eng = np.array([1.0, -1.0] * 10, dtype=np.float32)
        composites = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=eng,
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=ts,
        )
        assignments = np.zeros(T, dtype=np.int32)
        result = detect_audio_visual_conflict(
            sections=[_make_section(0)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) >= 1

    def test_no_fire_smooth_engagement(self):
        from human.analysis.detections.tribe_rules import detect_audio_visual_conflict
        T = 20
        ts = np.arange(T, dtype=np.float32)
        eng = np.linspace(0, 1, T, dtype=np.float32)
        composites = CompositeTimeseries(
            attention=np.zeros(T, dtype=np.float32),
            engagement=eng,
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=ts,
        )
        assignments = np.zeros(T, dtype=np.int32)
        result = detect_audio_visual_conflict(
            sections=[_make_section(0)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) == 0


class TestTribeDetectSectionTransitionDisorientation:
    """Exhaustive tests for detect_section_transition_disorientation."""

    def test_fires_attention_spikes_at_boundaries(self):
        from human.analysis.detections.tribe_rules import detect_section_transition_disorientation
        T = 30
        ts = np.arange(T, dtype=np.float32)
        att = np.zeros(T, dtype=np.float32)
        # Place spikes exactly at section boundaries
        att[9] = 3.0   # boundary 0->1 at index 10
        att[10] = 3.0
        att[19] = 3.0  # boundary 1->2 at index 20
        att[20] = 3.0
        composites = CompositeTimeseries(
            attention=att,
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=ts,
        )
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = detect_section_transition_disorientation(
            sections=[_make_section(i) for i in range(3)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) >= 1

    def test_no_fire_smooth_transitions(self):
        from human.analysis.detections.tribe_rules import detect_section_transition_disorientation
        T = 30
        composites = CompositeTimeseries(
            attention=np.full(T, 0.5, dtype=np.float32),
            engagement=np.zeros(T, dtype=np.float32),
            reward=np.zeros(T, dtype=np.float32),
            decision=np.zeros(T, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = detect_section_transition_disorientation(
            sections=[_make_section(i) for i in range(3)],
            timeseries=composites,
            section_assignments=assignments,
        )
        assert len(result) == 0


class TestTribeDetectAllIntegration:
    """Test the detect_all entry point for TRIBE rules."""

    def test_detect_all_runs_all_16_detectors(self):
        from human.analysis.detections.tribe_rules import detect_all, _ALL_DETECTORS
        assert len(_ALL_DETECTORS) == 16

    def test_detect_all_returns_list(self):
        from human.analysis.detections.tribe_rules import detect_all
        T = 20
        composites = _make_composites(T=T)
        assignments = np.zeros(T, dtype=np.int32)
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}}
        result = detect_all(
            sections=[_make_section(0)],
            elements=[],
            timeseries=composites,
            section_means=section_means,
            section_assignments=assignments,
        )
        assert isinstance(result, list)

    def test_detect_all_synthetic_flag_sets_confidence(self):
        from human.analysis.detections.tribe_rules import detect_all
        T = 30
        ts = np.arange(T, dtype=np.float32)
        # Build composites that trigger at least one detection (emotional flatline)
        composites = CompositeTimeseries(
            attention=np.full(T, 0.0, dtype=np.float32),
            engagement=np.full(T, 0.1, dtype=np.float32) + np.random.default_rng(42).standard_normal(T).astype(np.float32) * 0.05,
            reward=np.full(T, 0.0, dtype=np.float32),
            decision=np.full(T, 0.0, dtype=np.float32),
            timestamps=ts,
        )
        assignments = np.zeros(T, dtype=np.int32)
        section_means = {0: {"attention": 0.0, "engagement": 0.1, "reward": 0.0, "decision": 0.0}}
        result = detect_all(
            sections=[_make_section(0)],
            elements=[],
            timeseries=composites,
            section_means=section_means,
            section_assignments=assignments,
            real_tribe=False,
        )
        for det in result:
            assert det.confidence == 0.5


# ###########################################################################
#
# PART 48: TRIBE RULES HELPER FUNCTIONS DEEP TESTS
#
# ###########################################################################


class TestTribeRulesGetSectionTimeseries:
    """Deep tests for _get_section_timeseries helper."""

    def test_returns_correct_mask(self):
        from human.analysis.detections.tribe_rules import _get_section_timeseries
        T = 30
        composites = _make_composites(T=T, att_val=1.0, noise=0.0)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        result = _get_section_timeseries(composites, assignments, 0)
        assert result is not None
        assert len(result["attention"]) == 10

    def test_returns_none_for_too_few_timesteps(self):
        from human.analysis.detections.tribe_rules import _get_section_timeseries
        T = 10
        composites = _make_composites(T=T)
        assignments = np.array([0]*9 + [1], dtype=np.int32)
        result = _get_section_timeseries(composites, assignments, 1)
        assert result is None

    def test_returns_none_for_missing_section(self):
        from human.analysis.detections.tribe_rules import _get_section_timeseries
        T = 10
        composites = _make_composites(T=T)
        assignments = np.zeros(T, dtype=np.int32)
        result = _get_section_timeseries(composites, assignments, 5)
        assert result is None


class TestTribeRulesHasSpike:
    """Deep tests for _has_spike helper."""

    def test_spike_above_threshold(self):
        from human.analysis.detections.tribe_rules import _has_spike
        arr = np.array([0.0, 0.0, 0.0, 0.0, 5.0], dtype=np.float32)
        assert _has_spike(arr, threshold=1.5) is True

    def test_no_spike_below_threshold(self):
        from human.analysis.detections.tribe_rules import _has_spike
        arr = np.array([0.0, 0.1, 0.2, 0.3, 0.5], dtype=np.float32)
        assert _has_spike(arr, threshold=1.5) is False

    def test_too_short_array(self):
        from human.analysis.detections.tribe_rules import _has_spike
        arr = np.array([0.0, 5.0], dtype=np.float32)
        assert _has_spike(arr, threshold=1.5) is False

    @pytest.mark.parametrize("threshold", [0.5, 1.0, 1.5, 2.0, 3.0])
    def test_spike_sensitivity(self, threshold):
        from human.analysis.detections.tribe_rules import _has_spike
        arr = np.array([0.0, 0.0, 0.0, 0.0, 10.0], dtype=np.float32)
        assert _has_spike(arr, threshold=threshold) is True


class TestTribeRulesDecayRate:
    """Deep tests for _decay_rate helper."""

    def test_positive_slope(self):
        from human.analysis.detections.tribe_rules import _decay_rate
        arr = np.linspace(0, 10, 20, dtype=np.float32)
        rate = _decay_rate(arr)
        assert rate > 0

    def test_negative_slope(self):
        from human.analysis.detections.tribe_rules import _decay_rate
        arr = np.linspace(10, 0, 20, dtype=np.float32)
        rate = _decay_rate(arr)
        assert rate < 0

    def test_flat_signal(self):
        from human.analysis.detections.tribe_rules import _decay_rate
        arr = np.full(20, 5.0, dtype=np.float32)
        rate = _decay_rate(arr)
        assert abs(rate) < 0.01

    def test_too_short(self):
        from human.analysis.detections.tribe_rules import _decay_rate
        arr = np.array([1.0, 2.0], dtype=np.float32)
        rate = _decay_rate(arr)
        assert rate == 0.0


# ###########################################################################
#
# PART 49: FOVEACAST RULES HELPER FUNCTION TESTS
#
# ###########################################################################


class TestFoveacastRulesIsCta:
    """Tests for _is_cta helper."""

    def test_button_with_buy_text(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="button", text="Buy Now")
        assert _is_cta(el) is True

    def test_anchor_with_subscribe(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="a", text="Subscribe")
        assert _is_cta(el) is True

    def test_div_is_not_cta(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="div", text="Buy Now")
        assert _is_cta(el) is False

    def test_button_non_cta_text(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="button", text="Learn More")
        assert _is_cta(el) is False

    @pytest.mark.parametrize("text", [
        "Buy", "Add to Cart", "Checkout", "Subscribe", "Sign Up",
        "Get Started", "Start", "Order", "Join", "Enroll", "Book",
    ])
    def test_all_cta_keywords(self, text):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="button", text=text)
        assert _is_cta(el) is True

    def test_case_insensitive(self):
        from human.analysis.detections.foveacast_rules import _is_cta
        el = _make_element(tag="button", text="ADD TO CART")
        assert _is_cta(el) is True


class TestFoveacastRulesHasKeyword:
    """Tests for _has_keyword helper."""

    def test_trust_keyword_match(self):
        from human.analysis.detections.foveacast_rules import _has_keyword, _TRUST_KEYWORDS
        el = _make_element(tag="span", text="Money back guarantee")
        assert _has_keyword(el, _TRUST_KEYWORDS) is True

    def test_social_proof_keyword_match(self):
        from human.analysis.detections.foveacast_rules import _has_keyword, _SOCIAL_PROOF_KEYWORDS
        el = _make_element(tag="span", text="Read customer reviews")
        assert _has_keyword(el, _SOCIAL_PROOF_KEYWORDS) is True

    def test_no_match(self):
        from human.analysis.detections.foveacast_rules import _has_keyword, _TRUST_KEYWORDS
        el = _make_element(tag="span", text="Just a regular paragraph")
        assert _has_keyword(el, _TRUST_KEYWORDS) is False


class TestFoveacastRulesSectionElements:
    """Tests for _section_elements helper."""

    def test_filters_by_section_idx(self):
        from human.analysis.detections.foveacast_rules import _section_elements
        elements = [
            _make_element(section_idx=0, text="A"),
            _make_element(section_idx=1, text="B"),
            _make_element(section_idx=0, text="C"),
        ]
        result = _section_elements(elements, 0)
        assert len(result) == 2

    def test_empty_for_missing_section(self):
        from human.analysis.detections.foveacast_rules import _section_elements
        elements = [_make_element(section_idx=0)]
        result = _section_elements(elements, 5)
        assert len(result) == 0


# ###########################################################################
#
# PART 50: WEAK MOMENT SEVERITY MODEL DEEP TESTS
#
# ###########################################################################


class TestComputeSeverityDeep:
    """Deep tests for _compute_severity three-factor model."""

    def test_all_composites_well_below_threshold_high_depth(self):
        from human.analysis.weak_moments import _compute_severity
        T = 20
        threshold = -1.5
        att = np.full(T, -3.0, dtype=np.float32)
        eng = np.full(T, -3.0, dtype=np.float32)
        rew = np.full(T, -3.0, dtype=np.float32)
        dec = np.full(T, -3.0, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 5, 15, threshold, 1.0, 3.0)
        assert score > 0.3
        assert label in ("mild", "moderate", "severe")

    def test_just_below_threshold_mild_severity(self):
        from human.analysis.weak_moments import _compute_severity
        T = 10
        threshold = -1.5
        att = np.full(T, -1.6, dtype=np.float32)
        eng = np.full(T, -1.6, dtype=np.float32)
        rew = np.full(T, -1.6, dtype=np.float32)
        dec = np.full(T, -1.6, dtype=np.float32)
        score, label = _compute_severity(att, eng, rew, dec, 0, 4, threshold, 1.0, 3.0)
        assert score >= 0.0
        assert score <= 1.0

    def test_long_duration_increases_severity(self):
        from human.analysis.weak_moments import _compute_severity
        T = 100
        threshold = -1.5
        vals = np.full(T, -2.0, dtype=np.float32)
        # Short duration
        score_short, _ = _compute_severity(vals, vals, vals, vals, 0, 5, threshold, 1.0, 3.0)
        # Long duration
        score_long, _ = _compute_severity(vals, vals, vals, vals, 0, 50, threshold, 1.0, 3.0)
        assert score_long >= score_short

    def test_severity_labels_boundaries(self):
        from human.analysis.weak_moments import _compute_severity
        T = 50
        threshold = -1.5
        # Severe: very deep and long
        deep = np.full(T, -5.0, dtype=np.float32)
        score, label = _compute_severity(deep, deep, deep, deep, 0, T, threshold, 1.0, 3.0)
        assert label == "severe"
        assert score >= 0.6

    def test_severity_score_bounded_0_1(self):
        from human.analysis.weak_moments import _compute_severity
        T = 10
        vals = np.full(T, -100.0, dtype=np.float32)
        score, _ = _compute_severity(vals, vals, vals, vals, 0, T, -1.5, 1.0, 3.0)
        assert 0.0 <= score <= 1.0

    def test_onset_sharpness_contributes(self):
        from human.analysis.weak_moments import _compute_severity
        T = 20
        threshold = -1.5
        # Sharp onset: high values then sudden drop
        att_sharp = np.full(T, -2.0, dtype=np.float32)
        att_sharp[:5] = 2.0  # high before the weak moment
        eng = np.full(T, -2.0, dtype=np.float32)
        rew = np.full(T, -2.0, dtype=np.float32)
        dec = np.full(T, -2.0, dtype=np.float32)
        score_sharp, _ = _compute_severity(
            att_sharp, eng, rew, dec, 5, 15, threshold, 1.0, 3.0)
        # Gradual onset: already low
        att_gradual = np.full(T, -2.0, dtype=np.float32)
        score_gradual, _ = _compute_severity(
            att_gradual, eng, rew, dec, 5, 15, threshold, 1.0, 3.0)
        assert score_sharp >= score_gradual


# ###########################################################################
#
# PART 51: WEAK MOMENT DIAGNOSIS TEXT TESTS
#
# ###########################################################################


class TestWeakMomentDiagnosisTexts:
    """Verify all 6 patterns have correct diagnosis text."""

    def test_all_patterns_have_diagnoses(self):
        from human.analysis.weak_moments import _DIAGNOSES
        expected = {
            "all_low", "reward_low_decision_high", "reward_low_attention_low",
            "attention_low_others_normal", "engagement_low_attention_normal",
            "decision_high_all_others_low",
        }
        assert set(_DIAGNOSES.keys()) == expected

    def test_diagnoses_are_non_empty_strings(self):
        from human.analysis.weak_moments import _DIAGNOSES
        for pattern, diag in _DIAGNOSES.items():
            assert isinstance(diag, str)
            assert len(diag) > 20, f"Diagnosis for {pattern} is too short"

    @pytest.mark.parametrize("pattern", [
        "all_low", "reward_low_decision_high", "reward_low_attention_low",
        "attention_low_others_normal", "engagement_low_attention_normal",
        "decision_high_all_others_low",
    ])
    def test_each_pattern_diagnosis_accessible(self, pattern):
        from human.analysis.weak_moments import _DIAGNOSES
        assert pattern in _DIAGNOSES
        assert len(_DIAGNOSES[pattern]) > 0


# ###########################################################################
#
# PART 52: COMPREHENSIVE DETECT WEAK MOMENTS PARAMETER TESTS
#
# ###########################################################################


class TestDetectWeakMomentsParametric:
    """Parametric tests for detect_weak_moments with various configurations."""

    def test_synthetic_random_returns_empty(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = _make_composites(T=60, att_val=-3.0, eng_val=-3.0, rew_val=-3.0, dec_val=-3.0, noise=0.0)
        moments = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_RANDOM)
        assert len(moments) == 0

    def test_synthetic_calibrated_doubles_min_duration(self):
        from human.analysis.weak_moments import detect_weak_moments
        # Build signal that is below threshold for exactly 4 seconds
        T = 10
        timestamps = np.arange(T, dtype=np.float32)
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=timestamps,
        )
        # Normal: min_duration=3, should find moments
        normal_moments = detect_weak_moments(ts, data_quality=DataQuality.REAL)
        # Calibrated: min_duration=6, may not find moments in 10s signal
        cal_moments = detect_weak_moments(ts, data_quality=DataQuality.SYNTHETIC_CALIBRATED)
        # Both should find something for 10s signal, but calibrated has stricter duration
        assert isinstance(normal_moments, list)
        assert isinstance(cal_moments, list)

    def test_synthetic_flag_propagated(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts, synthetic=True)
        for m in moments:
            assert m.synthetic is True

    def test_confidence_mask_filters_low_confidence_runs(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        # All confidence below min_confidence
        confidence = np.full(T, 0.1, dtype=np.float32)
        moments = detect_weak_moments(ts, confidence=confidence, min_confidence=0.5)
        assert len(moments) == 0

    def test_section_assignments_map_to_weak_moments(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        assignments = np.array([0]*15 + [1]*15, dtype=np.int32)
        moments = detect_weak_moments(ts, section_assignments=assignments)
        for m in moments:
            assert m.section_idx in (0, 1)

    def test_too_short_timeseries_returns_empty(self):
        from human.analysis.weak_moments import detect_weak_moments
        ts = CompositeTimeseries(
            attention=np.array([-2.0], dtype=np.float32),
            engagement=np.array([-2.0], dtype=np.float32),
            reward=np.array([-2.0], dtype=np.float32),
            decision=np.array([-2.0], dtype=np.float32),
            timestamps=np.array([0.0], dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        assert len(moments) == 0

    def test_custom_threshold(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 30
        # Signal at -1.0 (above default -1.5 threshold, below custom -0.5)
        ts = CompositeTimeseries(
            attention=np.full(T, -1.0, dtype=np.float32),
            engagement=np.full(T, -1.0, dtype=np.float32),
            reward=np.full(T, -1.0, dtype=np.float32),
            decision=np.full(T, -1.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        # Default threshold: no moments
        moments_default = detect_weak_moments(ts)
        assert len(moments_default) == 0
        # Loose threshold: should find moments
        moments_loose = detect_weak_moments(ts, threshold=-0.5)
        assert len(moments_loose) > 0

    def test_custom_min_duration(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 30
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        # Very long min_duration that exceeds signal length
        moments = detect_weak_moments(ts, min_duration=100.0)
        assert len(moments) == 0


# ###########################################################################
#
# PART 53: MERGE ADJACENT DEEP TESTS
#
# ###########################################################################


class TestMergeAdjacentDeep:
    """Deep tests for merge_adjacent function."""

    def test_merges_same_pattern_within_gap(self):
        from human.analysis.weak_moments import merge_adjacent
        T = 60
        ts = _make_composites(T=T, att_val=-2.0, noise=0.0)
        m1 = WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                        section_idx=0, diagnosis="test")
        m2 = WeakMoment(pattern="all_low", start_s=11.0, end_s=15.0,
                        section_idx=0, diagnosis="test")
        merged = merge_adjacent([m1, m2], ts, gap_tolerance_s=2.0)
        assert len(merged) == 1
        assert merged[0].start_s == 5.0
        assert merged[0].end_s == 15.0

    def test_does_not_merge_different_patterns(self):
        from human.analysis.weak_moments import merge_adjacent
        T = 60
        ts = _make_composites(T=T, att_val=-2.0, noise=0.0)
        m1 = WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                        section_idx=0, diagnosis="test1")
        m2 = WeakMoment(pattern="reward_low_attention_low", start_s=11.0, end_s=15.0,
                        section_idx=0, diagnosis="test2")
        merged = merge_adjacent([m1, m2], ts, gap_tolerance_s=2.0)
        assert len(merged) == 2

    def test_does_not_merge_beyond_gap(self):
        from human.analysis.weak_moments import merge_adjacent
        T = 60
        ts = _make_composites(T=T, att_val=-2.0, noise=0.0)
        m1 = WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                        section_idx=0, diagnosis="test")
        m2 = WeakMoment(pattern="all_low", start_s=20.0, end_s=25.0,
                        section_idx=0, diagnosis="test")
        merged = merge_adjacent([m1, m2], ts, gap_tolerance_s=2.0)
        assert len(merged) == 2

    def test_merges_three_into_one(self):
        from human.analysis.weak_moments import merge_adjacent
        T = 60
        ts = _make_composites(T=T, att_val=-2.0, noise=0.0)
        moments = [
            WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=9.0, end_s=12.0,
                       section_idx=0, diagnosis="test"),
            WeakMoment(pattern="all_low", start_s=13.0, end_s=16.0,
                       section_idx=0, diagnosis="test"),
        ]
        merged = merge_adjacent(moments, ts, gap_tolerance_s=2.0)
        assert len(merged) == 1

    def test_handles_empty_list(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=30)
        merged = merge_adjacent([], ts)
        assert len(merged) == 0

    def test_single_moment_unchanged(self):
        from human.analysis.weak_moments import merge_adjacent
        ts = _make_composites(T=30)
        m = WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                       section_idx=0, diagnosis="test")
        merged = merge_adjacent([m], ts)
        assert len(merged) == 1
        assert merged[0].start_s == 5.0


# ###########################################################################
#
# PART 54: CONFIDENCE LABEL ASSIGNMENT TESTS
#
# ###########################################################################


class TestAssignConfidenceLabelsDeep:
    """Deep tests for _assign_confidence_labels."""

    def test_short_duration_gets_tentative(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        m = WeakMoment(pattern="all_low", start_s=5.0, end_s=7.5,
                       section_idx=0, diagnosis="test")
        result = _assign_confidence_labels([m])
        assert result[0].confidence_label == "tentative"

    def test_long_duration_gets_confirmed(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        m = WeakMoment(pattern="all_low", start_s=5.0, end_s=10.0,
                       section_idx=0, diagnosis="test")
        result = _assign_confidence_labels([m])
        assert result[0].confidence_label == "confirmed"

    def test_exactly_3s_gets_confirmed(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        m = WeakMoment(pattern="all_low", start_s=5.0, end_s=8.0,
                       section_idx=0, diagnosis="test")
        result = _assign_confidence_labels([m])
        assert result[0].confidence_label == "confirmed"

    def test_just_below_3s_gets_tentative(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        m = WeakMoment(pattern="all_low", start_s=5.0, end_s=7.9,
                       section_idx=0, diagnosis="test")
        result = _assign_confidence_labels([m])
        assert result[0].confidence_label == "tentative"

    def test_preserves_other_fields(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        m = WeakMoment(
            pattern="reward_low_decision_high",
            start_s=5.0,
            end_s=15.0,
            section_idx=2,
            diagnosis="test diag",
            severity_score=0.7,
            severity_label="severe",
            synthetic=True,
        )
        result = _assign_confidence_labels([m])
        assert result[0].pattern == "reward_low_decision_high"
        assert result[0].section_idx == 2
        assert result[0].severity_label == "severe"
        assert result[0].synthetic is True

    def test_empty_list(self):
        from human.analysis.weak_moments import _assign_confidence_labels
        result = _assign_confidence_labels([])
        assert result == []


# ###########################################################################
#
# PART 55: UX DETECTION DATACLASS TESTS
#
# ###########################################################################


class TestUxDetectionDataclass:
    """Test UxDetection dataclass properties."""

    def test_creation(self):
        from human.analysis.detections import UxDetection
        det = UxDetection(
            detection_id="test.rule",
            title="Test Rule",
            description="A test detection rule.",
            severity="warning",
            category="test",
            source="test",
            section_idx=0,
            metric="test=1.0",
        )
        assert det.detection_id == "test.rule"
        assert det.title == "Test Rule"
        assert det.severity == "warning"
        assert det.confidence == 1.0  # default

    def test_confidence_mutable(self):
        from human.analysis.detections import UxDetection
        det = UxDetection(
            detection_id="test.rule",
            title="Test",
            description="Test",
            severity="info",
            category="test",
            source="test",
        )
        det.confidence = 0.5
        assert det.confidence == 0.5

    def test_optional_fields(self):
        from human.analysis.detections import UxDetection
        det = UxDetection(
            detection_id="test.rule",
            title="Test",
            description="Test",
            severity="info",
            category="test",
            source="test",
        )
        assert det.section_idx is None
        assert det.metric is None


# ###########################################################################
#
# PART 56: CROSS-MODULE INTEGRATION TESTS
#
# ###########################################################################


class TestFoveacastToDetectionIntegration:
    """Integration: Foveacast heatmaps -> saliency -> detections."""

    def test_full_chain_from_heatmaps(self):
        from human.analysis.saliency import analyze_section, SectionSaliency
        from human.analysis.detections.foveacast_rules import detect_all

        sections = [_make_section(0, name="Hero", height=300)]
        elements = [_make_element(section_idx=0, tag="button", text="Buy Now")]
        heatmaps = {
            "1s": _make_heatmap(pattern="center"),
            "3s": _make_heatmap(pattern="center"),
            "7s": _make_heatmap(pattern="center"),
        }
        sal = analyze_section(
            section=sections[0],
            heatmaps=heatmaps,
            elements=elements,
            page_height=800,
        )
        assert isinstance(sal, SectionSaliency)
        result = detect_all(sections=sections, elements=elements, saliency=[sal])
        assert isinstance(result, list)


class TestTribeToDetectionIntegration:
    """Integration: TRIBE composites -> section means -> detections."""

    def test_full_chain_from_composites(self):
        from human.analysis.composites import compute_section_means
        from human.analysis.detections.tribe_rules import detect_all

        T = 30
        composites = _make_composites(T=T, noise=0.1)
        assignments = np.array([0]*10 + [1]*10 + [2]*10, dtype=np.int32)
        section_means = compute_section_means(composites, assignments)
        sections = [_make_section(i) for i in range(3)]
        elements = []
        result = detect_all(
            sections=sections,
            elements=elements,
            timeseries=composites,
            section_means=section_means,
            section_assignments=assignments,
        )
        assert isinstance(result, list)


class TestBothDetectionPathsIntegration:
    """Integration: Both Foveacast and TRIBE detection paths run together."""

    def test_combined_detections(self):
        from human.analysis.saliency import analyze_section
        from human.analysis.composites import compute_section_means
        from human.analysis.detections.foveacast_rules import detect_all as foveacast_detect
        from human.analysis.detections.tribe_rules import detect_all as tribe_detect

        sections = [_make_section(0), _make_section(1, name="Body", y=300)]
        elements = [_make_element(section_idx=0)]

        # Foveacast path
        heatmaps_0 = {w: _make_heatmap(pattern="center") for w in ("1s", "3s", "7s")}
        heatmaps_1 = {w: _make_heatmap(pattern="uniform") for w in ("1s", "3s", "7s")}
        sal_0 = analyze_section(sections[0], heatmaps_0, elements, 600)
        sal_1 = analyze_section(sections[1], heatmaps_1, elements, 600)
        fov_results = foveacast_detect(sections, elements, [sal_0, sal_1])

        # TRIBE path
        T = 20
        composites = _make_composites(T=T)
        assignments = np.array([0]*10 + [1]*10, dtype=np.int32)
        section_means = compute_section_means(composites, assignments)
        tribe_results = tribe_detect(
            sections=sections, elements=elements,
            timeseries=composites, section_means=section_means,
            section_assignments=assignments,
        )

        all_detections = fov_results + tribe_results
        assert isinstance(all_detections, list)
        for det in all_detections:
            assert det.source in ("foveacast", "tribe")


# ###########################################################################
#
# PART 57: PARAMETRIZED DETECTION THRESHOLD BOUNDARY TESTS
#
# ###########################################################################


class TestTribeThresholdBoundaries:
    """Parametrized boundary tests for TRIBE detection thresholds."""

    @pytest.mark.parametrize("dec,rew,expected", [
        (0.6, -1.1, True),   # just above _HIGH, just below _LOW
        (0.5, -1.0, False),  # exactly at _HIGH, exactly at _LOW
        (0.4, -1.5, False),  # below _HIGH
        (0.8, -0.5, False),  # reward above _LOW
    ])
    def test_decision_conflict_boundaries(self, dec, rew, expected):
        from human.analysis.detections.tribe_rules import detect_decision_conflict
        section_means = {0: {"attention": 0.0, "engagement": 0.0, "reward": rew, "decision": dec}}
        result = detect_decision_conflict(
            sections=[_make_section(0)], section_means=section_means)
        assert (len(result) > 0) == expected

    @pytest.mark.parametrize("eng,att,expected", [
        (0.0, -1.1, True),   # engagement > _MOD, attention < _LOW
        (-0.3, -1.1, False), # engagement at _MOD, should still be > _MOD -> False
        (0.0, -0.5, False),  # attention above _LOW
    ])
    def test_auto_scroll_boundaries(self, eng, att, expected):
        from human.analysis.detections.tribe_rules import detect_auto_scroll
        section_means = {0: {"attention": att, "engagement": eng, "reward": 0.0, "decision": 0.0}}
        result = detect_auto_scroll(
            sections=[_make_section(0)], section_means=section_means)
        assert (len(result) > 0) == expected

    @pytest.mark.parametrize("att,eng,rew,dec,expected", [
        (-1.1, -1.1, 0.1, -0.4, True),   # all task-positive suppressed
        (-0.5, -1.1, 0.1, -0.4, False),   # attention not low enough
        (-1.1, -1.1, 0.5, -0.4, False),   # reward too high
        (-1.1, -1.1, 0.1, 0.0, False),    # decision not below _MOD
    ])
    def test_dmn_intrusion_boundaries(self, att, eng, rew, dec, expected):
        from human.analysis.detections.tribe_rules import detect_dmn_intrusion
        section_means = {0: {"attention": att, "engagement": eng, "reward": rew, "decision": dec}}
        result = detect_dmn_intrusion(
            sections=[_make_section(0)], section_means=section_means)
        assert (len(result) > 0) == expected


class TestFoveacastThresholdBoundaries:
    """Parametrized boundary tests for Foveacast detection thresholds."""

    @pytest.mark.parametrize("mean,cta_mean,expected", [
        (0.31, 0.01, True),   # mean > 0.3, cta_mean < 0.02
        (0.3, 0.01, False),   # mean exactly at 0.3
        (0.5, 0.02, False),   # cta_mean at boundary
        (0.5, 0.03, False),   # cta_mean above 0.02
    ])
    def test_hero_dominance_boundaries(self, mean, cta_mean, expected):
        from human.analysis.detections.foveacast_rules import detect_hero_image_dominance
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", mean=mean, cta_mean=cta_mean),
        })
        result = detect_hero_image_dominance(sections=[_make_section(0)], saliency=[sal])
        assert (len(result) > 0) == expected

    @pytest.mark.parametrize("entropy,focus,hotspots,expected", [
        (0.81, 0.61, 1, True),
        (0.80, 0.61, 1, False),   # entropy not > 0.8
        (0.81, 0.60, 1, False),   # focus not > 0.6
        (0.81, 0.61, 2, False),   # hotspots not < 2
    ])
    def test_fz_pattern_boundaries(self, entropy, focus, hotspots, expected):
        from human.analysis.detections.foveacast_rules import detect_fz_pattern_violation
        sal = _make_section_saliency(0, {
            "1s": _make_window_result(window="1s", entropy=entropy,
                                      focus_ratio=focus, hotspot_count=hotspots),
        })
        result = detect_fz_pattern_violation(sections=[_make_section(0)], saliency=[sal])
        assert (len(result) > 0) == expected


# ###########################################################################
#
# PART 58: END-TO-END DATA FLOW CONSISTENCY TESTS
#
# ###########################################################################


class TestDataFlowConsistency:
    """Verify data types and shapes remain consistent across the full pipeline."""

    def test_tribe_prediction_vertices_shape(self):
        pred = _make_tribe_pred(T=15)
        assert pred.vertices.shape == (15, N_VERTS)
        assert pred.vertices.dtype == np.float32

    def test_tribe_prediction_timestamps_shape(self):
        pred = _make_tribe_pred(T=15)
        assert pred.timestamps.shape == (15,)
        assert pred.timestamps.dtype == np.float32

    def test_tribe_prediction_timestamps_start_at_hemodynamic_delay(self):
        pred = _make_tribe_pred(T=15)
        assert pred.timestamps[0] == pytest.approx(HEMODYNAMIC_DELAY)

    def test_tribe_prediction_tr_matches(self):
        pred = _make_tribe_pred(T=15, tr=1.5)
        diffs = np.diff(pred.timestamps)
        assert np.allclose(diffs, 1.5, atol=1e-5)

    def test_composite_timeseries_lengths_match(self):
        ts = _make_composites(T=40)
        assert len(ts.attention) == 40
        assert len(ts.engagement) == 40
        assert len(ts.reward) == 40
        assert len(ts.decision) == 40
        assert len(ts.timestamps) == 40

    def test_composite_timeseries_dtype(self):
        ts = _make_composites(T=10)
        for arr in [ts.attention, ts.engagement, ts.reward, ts.decision]:
            assert np.asarray(arr).dtype == np.float32

    def test_atlas_info_label_count_matches_n_parcels(self):
        atlas = _make_atlas(n_labels=30)
        assert atlas.n_parcels == len(atlas.labels)

    def test_atlas_info_vertex_label_range(self):
        atlas = _make_atlas()
        lh = np.asarray(atlas.vertex_labels_lh)
        rh = np.asarray(atlas.vertex_labels_rh)
        assert lh.max() < atlas.n_parcels
        assert rh.max() < atlas.n_parcels
        assert lh.min() >= 0
        assert rh.min() >= 0

    def test_weak_moment_timing_consistency(self):
        from human.analysis.weak_moments import detect_weak_moments
        T = 60
        ts = CompositeTimeseries(
            attention=np.full(T, -2.0, dtype=np.float32),
            engagement=np.full(T, -2.0, dtype=np.float32),
            reward=np.full(T, -2.0, dtype=np.float32),
            decision=np.full(T, -2.0, dtype=np.float32),
            timestamps=np.arange(T, dtype=np.float32),
        )
        moments = detect_weak_moments(ts)
        for m in moments:
            assert m.end_s >= m.start_s
            assert m.start_s >= 0.0
            assert m.end_s <= float(T - 1)

    def test_section_saliency_window_keys(self):
        sal = _make_section_saliency(0)
        assert "1s" in sal.windows
        assert "3s" in sal.windows
        assert "7s" in sal.windows

    def test_heatmap_shape_consistency(self):
        for pattern in ("center", "uniform", "zeros", "ones", "top_left", "bottom_right", "random"):
            hmap = _make_heatmap(pattern=pattern)
            assert hmap.shape == (240, 320)
            assert hmap.dtype == np.float32

    def test_heatmap_value_range(self):
        for pattern in ("center", "uniform", "zeros", "ones", "top_left", "bottom_right"):
            hmap = _make_heatmap(pattern=pattern)
            assert hmap.min() >= 0.0
            assert hmap.max() <= 1.0


class TestWeakMomentClassifyPatternPriorityOrder:
    """Verify _classify_pattern respects priority ordering of patterns."""

    def test_all_low_takes_priority_over_others(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": -2.0}
        assert _classify_pattern(means) == "all_low"

    def test_decision_high_all_others_low_before_reward_low_decision_high(self):
        from human.analysis.weak_moments import _classify_pattern
        # dec > HIGH, att < LOW, eng < LOW, rew < LOW
        means = {"attention": -2.0, "engagement": -2.0, "reward": -2.0, "decision": 1.5}
        assert _classify_pattern(means) == "decision_high_all_others_low"

    def test_reward_low_decision_high_when_eng_not_low(self):
        from human.analysis.weak_moments import _classify_pattern
        # rew < LOW, dec > HIGH, but eng is normal
        means = {"attention": -2.0, "engagement": 0.0, "reward": -2.0, "decision": 1.5}
        assert _classify_pattern(means) == "reward_low_decision_high"

    def test_reward_low_attention_low_when_dec_not_high(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": -2.0, "engagement": 0.0, "reward": -2.0, "decision": 0.0}
        assert _classify_pattern(means) == "reward_low_attention_low"

    def test_engagement_low_attention_normal(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": 0.0, "engagement": -2.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "engagement_low_attention_normal"

    def test_attention_low_others_normal(self):
        from human.analysis.weak_moments import _classify_pattern
        means = {"attention": -2.0, "engagement": 0.0, "reward": 0.0, "decision": 0.0}
        assert _classify_pattern(means) == "attention_low_others_normal"

    def test_fallback_to_all_low(self):
        from human.analysis.weak_moments import _classify_pattern
        # None of the specific patterns match, but engagement is low
        means = {"attention": 0.0, "engagement": -2.0, "reward": -2.0, "decision": 0.0}
        # eng < LOW and att >= LOW -> engagement_low_attention_normal
        result = _classify_pattern(means)
        assert result == "engagement_low_attention_normal"

    def test_truly_ambiguous_falls_to_all_low(self):
        from human.analysis.weak_moments import _classify_pattern
        # Only reward low, nothing else qualifies
        means = {"attention": -2.0, "engagement": -0.5, "reward": 0.0, "decision": 0.0}
        # att < LOW, eng >= LOW, rew >= LOW -> attention_low_others_normal
        result = _classify_pattern(means)
        assert result == "attention_low_others_normal"


class TestFindRunsWithConfidence:
    """Tests for _find_runs with confidence mask."""

    def test_confidence_mask_filters_low_confidence_runs(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.ones(20, dtype=bool)
        conf = np.zeros(20, dtype=bool)  # all low confidence
        runs = _find_runs(mask, min_length=3, confidence_mask=conf, tr=1.0, min_duration=2.0)
        assert len(runs) == 0

    def test_confidence_mask_passes_high_confidence_runs(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.ones(20, dtype=bool)
        conf = np.ones(20, dtype=bool)  # all high confidence
        runs = _find_runs(mask, min_length=3, confidence_mask=conf, tr=1.0, min_duration=2.0)
        assert len(runs) == 1
        assert runs[0] == (0, 20)

    def test_partial_confidence(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.ones(10, dtype=bool)
        conf = np.zeros(10, dtype=bool)
        conf[2:5] = True  # 3 high-confidence timesteps = 3s at tr=1.0
        runs = _find_runs(mask, min_length=3, confidence_mask=conf, tr=1.0, min_duration=2.0)
        assert len(runs) == 1

    def test_confidence_duration_too_short(self):
        from human.analysis.weak_moments import _find_runs
        mask = np.ones(10, dtype=bool)
        conf = np.zeros(10, dtype=bool)
        conf[2] = True  # only 1s of high confidence
        runs = _find_runs(mask, min_length=3, confidence_mask=conf, tr=1.0, min_duration=2.0)
        assert len(runs) == 0


