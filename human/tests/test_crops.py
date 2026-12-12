"""Tests for screenshot capture and section cropping."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from human.capture.crops import (
    FOVEACAST_HEIGHT,
    FOVEACAST_WIDTH,
    capture_screenshot,
    generate_section_crops,
)
from human.capture.models import BoundingBox, Section


@pytest.mark.asyncio
async def test_capture_screenshot(output_dir: Path):
    """capture_screenshot calls page.screenshot and returns a path."""
    page = AsyncMock()
    page.screenshot = AsyncMock()

    path = await capture_screenshot(page, output_dir)

    assert path == output_dir / "screenshot.png"
    page.screenshot.assert_called_once()


def test_generate_section_crops(output_dir: Path):
    """Crops are generated at Foveacast resolution."""
    # Create a fake screenshot.
    img = Image.new("RGB", (1280, 2000), color=(128, 128, 128))
    screenshot_path = output_dir / "screenshot.png"
    img.save(screenshot_path)

    sections = [
        Section(name="Hero", bbox=BoundingBox(x=0, y=0, width=1280, height=400), index=0),
        Section(name="Features", bbox=BoundingBox(x=0, y=400, width=1280, height=300), index=1),
        Section(name="Pricing", bbox=BoundingBox(x=0, y=700, width=1280, height=350), index=2),
    ]

    crops_dir = output_dir / "crops"
    crops = generate_section_crops(screenshot_path, sections, crops_dir)

    assert len(crops) == 3
    for crop in crops:
        assert crop.crop_path.exists()
        img = Image.open(crop.crop_path)
        assert img.size == (FOVEACAST_WIDTH, FOVEACAST_HEIGHT)
        assert crop.scale_x > 0
        assert crop.scale_y > 0


def test_crops_skip_out_of_bounds(output_dir: Path):
    """Sections outside the image bounds are skipped."""
    img = Image.new("RGB", (1280, 500), color=(128, 128, 128))
    screenshot_path = output_dir / "screenshot.png"
    img.save(screenshot_path)

    sections = [
        Section(name="OK", bbox=BoundingBox(x=0, y=0, width=1280, height=200), index=0),
        # This section extends beyond the image.
        Section(name="OOB", bbox=BoundingBox(x=0, y=600, width=1280, height=200), index=1),
    ]

    crops_dir = output_dir / "crops"
    crops = generate_section_crops(screenshot_path, sections, crops_dir)

    # The OOB section's crop region (y=600 to y=800) is entirely outside a 500px image.
    # It should be skipped because crop_height <= 0 after clamping.
    assert len(crops) == 1
    assert crops[0].section_idx == 0


def test_crop_scale_factors(output_dir: Path):
    """Scale factors correctly map original to Foveacast dimensions."""
    img = Image.new("RGB", (1280, 1000), color=(100, 100, 100))
    screenshot_path = output_dir / "screenshot.png"
    img.save(screenshot_path)

    sections = [
        Section(name="Wide", bbox=BoundingBox(x=0, y=0, width=1280, height=400), index=0),
    ]

    crops_dir = output_dir / "crops"
    crops = generate_section_crops(screenshot_path, sections, crops_dir)

    assert len(crops) == 1
    crop = crops[0]
    assert abs(crop.scale_x - FOVEACAST_WIDTH / 1280) < 1e-6
    assert abs(crop.scale_y - FOVEACAST_HEIGHT / 400) < 1e-6
