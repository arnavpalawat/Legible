"""Saliency heatmap overlay on screenshots.

Produces a warm-palette (black → red → yellow → white) overlay blended onto
the original image.  Pure numpy colour lookup — no matplotlib needed.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Warm colour LUT (256 entries, RGB)
# Black → deep red → orange → yellow → white
# ---------------------------------------------------------------------------


def _build_warm_lut() -> NDArray[np.uint8]:
    """Create a 256×3 warm-palette lookup table."""
    lut = np.zeros((256, 3), dtype=np.uint8)
    for i in range(256):
        t = i / 255.0
        if t < 0.25:
            # Black → dark red
            r = int(t / 0.25 * 180)
            g, b = 0, 0
        elif t < 0.5:
            # Dark red → orange
            s = (t - 0.25) / 0.25
            r = 180 + int(s * 75)
            g = int(s * 140)
            b = 0
        elif t < 0.75:
            # Orange → yellow
            s = (t - 0.5) / 0.25
            r = 255
            g = 140 + int(s * 115)
            b = int(s * 30)
        else:
            # Yellow → white
            s = (t - 0.75) / 0.25
            r = 255
            g = 255
            b = 30 + int(s * 225)
        lut[i] = (r, g, b)
    return lut


_WARM_LUT = _build_warm_lut()


def colorize_heatmap(
    heatmap: NDArray[np.float32],
) -> NDArray[np.uint8]:
    """Convert a [0, 1] heatmap to an RGB image via the warm palette.

    Parameters
    ----------
    heatmap:
        2-D array with values in [0, 1].

    Returns
    -------
    NDArray[np.uint8]
        (H, W, 3) RGB array.
    """
    idx = np.clip(heatmap * 255, 0, 255).astype(np.uint8)
    return _WARM_LUT[idx]  # fancy indexing → (H, W, 3)


def overlay_heatmap(
    base_image: Image.Image,
    heatmap: NDArray[np.float32],
    alpha: float = 0.5,
) -> Image.Image:
    """Blend a saliency heatmap onto *base_image*.

    The heatmap is resized to match the base image dimensions before blending.

    Parameters
    ----------
    base_image:
        Original screenshot or crop (any size).
    heatmap:
        (H, W) saliency values in [0, 1].
    alpha:
        Blend factor (0 = original only, 1 = heatmap only).

    Returns
    -------
    PIL.Image.Image
        Blended RGB image at base_image dimensions.
    """
    base = base_image.convert("RGB")
    w, h = base.size

    # Colorize and resize heatmap to match base.
    coloured = colorize_heatmap(heatmap)
    heat_img = Image.fromarray(coloured).resize((w, h), Image.Resampling.BILINEAR)

    blended = Image.blend(base, heat_img, alpha)
    return blended


def save_overlay(
    base_path: Path,
    heatmap: NDArray[np.float32],
    output_path: Path,
    alpha: float = 0.5,
) -> Path:
    """Load an image, overlay the heatmap, and save the result."""
    base = Image.open(base_path)
    result = overlay_heatmap(base, heatmap, alpha)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.save(output_path)
    logger.info("Saved heatmap overlay to %s.", output_path)
    return output_path
