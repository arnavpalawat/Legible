"""Full-page saliency overlay.

Stitches per-section Foveacast heatmaps back onto the full-page screenshot,
producing a single tall image with warm-palette gaze overlay across all
sections.  Used by the report and dashboard side-by-side view.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from human.analysis.saliency import SectionSaliency
from human.capture.models import Section, SectionCrop
from human.inference.foveacast_runner import FoveacastRunner, TimeWindow
from human.visualization.heatmap import colorize_heatmap

logger = logging.getLogger(__name__)


def compose_fullpage_heatmap(
    screenshot_path: Path,
    sections: list[Section],
    crops: list[SectionCrop],
    saliency_results: list[SectionSaliency],
    runner: FoveacastRunner,
    window: TimeWindow = "3s",
    alpha: float = 0.5,
) -> Image.Image:
    """Blend per-section heatmaps onto the full-page screenshot.

    Parameters
    ----------
    screenshot_path:
        Path to the full-page PNG.
    sections:
        Page sections with bounding boxes.
    crops:
        Section crops (Foveacast-sized).
    saliency_results:
        Pre-computed saliency for each section.
    runner:
        FoveacastRunner instance (used to get raw heatmaps).
    window:
        Which time window to overlay ("1s", "3s", or "7s").
    alpha:
        Blend factor (0 = original only, 1 = heatmap only).

    Returns
    -------
    PIL.Image.Image
        Full-page image with warm-palette heatmap overlay.
    """
    base = Image.open(screenshot_path).convert("RGB")
    full_w, full_h = base.size

    # Accumulator for the full-page heatmap (float32, same size as screenshot).
    combined = np.zeros((full_h, full_w), dtype=np.float32)
    coverage = np.zeros((full_h, full_w), dtype=np.float32)

    # Index crops and saliency by section_idx.
    crop_by_idx = {c.section_idx: c for c in crops}
    sec_by_idx = {s.index: s for s in sections}

    for sal in saliency_results:
        wr = sal.windows.get(window)
        if wr is None:
            continue

        crop = crop_by_idx.get(sal.section_idx)
        sec = sec_by_idx.get(sal.section_idx)
        if crop is None or sec is None:
            continue

        # Use cached heatmap if available; fall back to re-running inference.
        if sal.heatmaps and window in sal.heatmaps:
            hmap = sal.heatmaps[window]
        else:
            img = Image.open(crop.crop_path)
            hmap = runner.predict(img, window)  # (240, 320)

        # Map heatmap back to full-page coordinates.
        bbox = sec.bbox
        x1, y1 = int(bbox.x), int(bbox.y)
        x2, y2 = int(bbox.x + bbox.width), int(bbox.y + bbox.height)

        # Clamp to screenshot bounds.
        x1 = max(0, min(x1, full_w))
        x2 = max(0, min(x2, full_w))
        y1 = max(0, min(y1, full_h))
        y2 = max(0, min(y2, full_h))

        sec_h = y2 - y1
        sec_w = x2 - x1
        if sec_h <= 0 or sec_w <= 0:
            continue

        # Resize heatmap to section's full-page dimensions.
        hmap_resized = np.array(
            Image.fromarray((hmap * 255).astype(np.uint8)).resize(
                (sec_w, sec_h), Image.Resampling.BILINEAR,
            ),
            dtype=np.float32,
        ) / 255.0

        combined[y1:y2, x1:x2] += hmap_resized
        coverage[y1:y2, x1:x2] += 1.0

    # Average overlapping regions.
    mask = coverage > 0
    combined[mask] /= coverage[mask]

    # Colorize and blend.
    coloured = colorize_heatmap(combined)
    heat_img = Image.fromarray(coloured)
    blended = Image.blend(base, heat_img, alpha)
    return blended


def save_fullpage_overlay(
    screenshot_path: Path,
    sections: list[Section],
    crops: list[SectionCrop],
    saliency_results: list[SectionSaliency],
    runner: FoveacastRunner,
    output_path: Path,
    window: TimeWindow = "3s",
    alpha: float = 0.5,
) -> Path:
    """Compose and save the full-page heatmap overlay."""
    result = compose_fullpage_heatmap(
        screenshot_path, sections, crops, saliency_results, runner, window, alpha,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result.save(output_path)
    logger.info("Saved full-page overlay to %s.", output_path)
    return output_path
