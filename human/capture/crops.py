"""Screenshot capture and per-section cropping for Foveacast.

Produces a full-page PNG and 320x240 crops for each section.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image

from playwright.async_api import Page

from human.capture.models import BoundingBox, Section, SectionCrop

logger = logging.getLogger(__name__)

FOVEACAST_WIDTH = 320
FOVEACAST_HEIGHT = 240


async def capture_screenshot(page: Page, output_dir: Path) -> Path:
    """Take a full-page screenshot and return the file path."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "screenshot.png"
    await page.screenshot(path=str(path), full_page=True)
    logger.info("Full-page screenshot saved to %s.", path)
    return path


def generate_section_crops(
    screenshot_path: Path,
    sections: list[Section],
    output_dir: Path,
) -> list[SectionCrop]:
    """Crop each section from the screenshot and resize to 240x320.

    Returns a ``SectionCrop`` per section with the crop path and scale factors.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    img = Image.open(screenshot_path)
    img_width, img_height = img.size

    crops: list[SectionCrop] = []
    for sec in sections:
        bb = sec.bbox
        # Clamp to image bounds.
        x1 = max(0, int(bb.x))
        y1 = max(0, int(bb.y))
        x2 = min(img_width, int(bb.x2))
        y2 = min(img_height, int(bb.y2))

        crop_width = x2 - x1
        crop_height = y2 - y1
        if crop_width <= 0 or crop_height <= 0:
            logger.warning("Section '%s' has zero-area crop; skipping.", sec.name)
            continue

        cropped = img.crop((x1, y1, x2, y2))
        resized = cropped.resize(
            (FOVEACAST_WIDTH, FOVEACAST_HEIGHT),
            Image.Resampling.LANCZOS,
        )

        crop_path = output_dir / f"crop_{sec.index:03d}.png"
        resized.save(crop_path)

        crops.append(
            SectionCrop(
                crop_path=crop_path,
                section_idx=sec.index,
                original_bbox=BoundingBox(
                    x=float(x1),
                    y=float(y1),
                    width=float(crop_width),
                    height=float(crop_height),
                ),
                scale_x=FOVEACAST_WIDTH / crop_width,
                scale_y=FOVEACAST_HEIGHT / crop_height,
            )
        )

    logger.info("Generated %d section crops.", len(crops))
    return crops
