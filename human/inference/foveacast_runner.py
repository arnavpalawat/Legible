"""Foveacast gaze-saliency inference via ONNX Runtime.

Downloads INT8-quantised models on first use, caches them under
``~/.cache/foveacast/``, and runs CPU inference (~50 ms per crop).

Models come from https://github.com/khawkins98/foveacast-training/releases/tag/v0.2.0
"""

from __future__ import annotations

import logging
import ssl
import urllib.request
from pathlib import Path
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from PIL import Image

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

FOVEACAST_H = 240  # model input height
FOVEACAST_W = 320  # model input width

TimeWindow = Literal["1s", "3s", "7s"]
_WINDOWS: tuple[TimeWindow, ...] = ("1s", "3s", "7s")

_RELEASE_URL = (
    "https://github.com/khawkins98/foveacast-training/releases/download/v0.2.0"
)
_MODEL_FILENAMES: dict[TimeWindow, str] = {
    "1s": "foveacast-v3-1s-int8.onnx",
    "3s": "foveacast-v3-3s-int8.onnx",
    "7s": "foveacast-v3-7s-int8.onnx",
}

_CACHE_DIR = Path.home() / ".cache" / "foveacast"


def _ensure_model(window: TimeWindow) -> Path:
    """Download the ONNX file for *window* if it's not cached. Return its path."""
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    filename = _MODEL_FILENAMES[window]
    local = _CACHE_DIR / filename
    if local.exists():
        return local

    url = f"{_RELEASE_URL}/{filename}"
    logger.info("Downloading %s → %s", url, local)
    # Use certifi certs if available (macOS Python often lacks system certs).
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = None
    with urllib.request.urlopen(url, context=ctx) as resp:  # noqa: S310
        local.write_bytes(resp.read())
    logger.info("Downloaded %s (%.1f MB).", filename, local.stat().st_size / 1e6)
    return local


# ---------------------------------------------------------------------------
# Runner class
# ---------------------------------------------------------------------------

class FoveacastRunner:
    """Lazy-loading wrapper around 3 ONNX sessions (1 s / 3 s / 7 s)."""

    def __init__(self) -> None:
        self._sessions: dict[TimeWindow, object] = {}
        self._calibration_params: dict | None = None  # lazy-loaded

    def _get_session(self, window: TimeWindow) -> object:
        """Return (and cache) the ONNX InferenceSession for *window*."""
        if window not in self._sessions:
            import onnxruntime as ort  # deferred import — heavy

            path = _ensure_model(window)
            sess = ort.InferenceSession(
                str(path),
                providers=["CPUExecutionProvider"],
            )
            self._sessions[window] = sess
            logger.info("Loaded Foveacast %s model.", window)
        return self._sessions[window]

    @staticmethod
    def _preprocess(image: Image.Image) -> NDArray[np.float32]:
        """Resize + convert to (1, 3, H, W) float32 in [0, 255]."""
        img = image.convert("RGB").resize((FOVEACAST_W, FOVEACAST_H))
        arr = np.array(img, dtype=np.float32)        # (H, W, 3)
        arr = arr.transpose(2, 0, 1)                  # (3, H, W)
        return arr[np.newaxis]                         # (1, 3, H, W)

    def _get_calibration_params(self) -> dict:
        """Return (and cache) calibration parameters from JSON."""
        if self._calibration_params is None:
            from human.inference.calibration import load_params
            self._calibration_params = load_params()
        return self._calibration_params

    def predict(
        self,
        image: Image.Image,
        window: TimeWindow = "3s",
        *,
        calibrate: bool = False,
    ) -> NDArray[np.float32]:
        """Return a (H, W) saliency heatmap in [0, 1] for the given time window.

        Parameters
        ----------
        image:
            Any PIL image (will be resized to 320×240 internally).
        window:
            One of ``"1s"``, ``"3s"``, ``"7s"``.
        calibrate:
            If True, apply post-inference calibration using stored parameters.
        """
        sess = self._get_session(window)
        x = self._preprocess(image)
        # Model expects input named "input", outputs "output".
        (heatmap,) = sess.run(["output"], {"input": x})  # type: ignore[union-attr]
        result = heatmap[0, 0]  # (1, 1, H, W) → (H, W)

        if calibrate:
            from human.inference.calibration import calibrate_heatmap
            params = self._get_calibration_params().get(window)
            if params is not None:
                result = calibrate_heatmap(result, params)

        return result

    def predict_raw(
        self,
        image: Image.Image,
        window: TimeWindow = "3s",
    ) -> NDArray[np.float32]:
        """Return the raw ONNX output without normalization.

        This exposes the pre-normalized heatmap for metrics like sAUC
        where thresholding on raw logits preserves full dynamic range.

        Note: If the ONNX model itself produces [0, 1] outputs, this
        may be identical to predict().  Verify empirically by inspecting
        output ranges.
        """
        sess = self._get_session(window)
        x = self._preprocess(image)
        (heatmap,) = sess.run(["output"], {"input": x})  # type: ignore[union-attr]
        return heatmap[0, 0]  # raw values, not min-max scaled

    def _run_preprocessed(
        self,
        x: NDArray[np.float32],
        window: TimeWindow,
        *,
        calibrate: bool = False,
    ) -> NDArray[np.float32]:
        """Run inference on an already-preprocessed (1, 3, H, W) array."""
        sess = self._get_session(window)
        (heatmap,) = sess.run(["output"], {"input": x})  # type: ignore[union-attr]
        result = heatmap[0, 0]  # (1, 1, H, W) → (H, W)

        if calibrate:
            from human.inference.calibration import calibrate_heatmap
            params = self._get_calibration_params().get(window)
            if params is not None:
                result = calibrate_heatmap(result, params)

        return result

    def predict_all(
        self,
        image: Image.Image,
        *,
        calibrate: bool = False,
    ) -> dict[TimeWindow, NDArray[np.float32]]:
        """Run all 3 time windows and return ``{window: heatmap}``.

        Preprocesses the image once and reuses across all sessions.
        """
        x = self._preprocess(image)
        return {w: self._run_preprocessed(x, w, calibrate=calibrate) for w in _WINDOWS}

    @property
    def windows(self) -> tuple[TimeWindow, ...]:
        return _WINDOWS
