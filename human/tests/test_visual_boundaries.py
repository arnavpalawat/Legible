"""Tests for visual boundary detection."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from human.capture.visual_boundaries import (
    detect_background_boundaries,
    detect_whitespace_gaps,
    visual_sections_from_boundaries,
    _rgb_to_lab,
    _lab_distance,
)


@pytest.fixture
def tmp_screenshot_dir(tmp_path: Path) -> Path:
    """Provide a temp directory for synthetic screenshots."""
    d = tmp_path / "screenshots"
    d.mkdir()
    return d


def _make_banded_image(
    path: Path,
    width: int = 200,
    bands: list[tuple[tuple[int, int, int], int]] | None = None,
) -> Path:
    """Create a PNG with horizontal color bands.

    *bands* is a list of (rgb_color, height_px) tuples.
    """
    if bands is None:
        bands = [
            ((255, 255, 255), 300),  # white
            ((30, 60, 150), 300),    # blue
            ((255, 255, 255), 300),  # white
        ]

    total_height = sum(h for _, h in bands)
    img = Image.new("RGB", (width, total_height))

    y = 0
    for color, height in bands:
        for row in range(y, y + height):
            for x in range(width):
                img.putpixel((x, row), color)
        y += height

    img.save(path)
    return path


def test_alternating_bands_produce_boundaries(tmp_screenshot_dir):
    """Alternating white and blue bands should produce boundaries at transitions."""
    path = _make_banded_image(tmp_screenshot_dir / "bands.png")
    boundaries = detect_background_boundaries(path, delta_threshold=10.0, sample_step=50)
    # Should find boundaries near y=300 and y=600
    assert len(boundaries) >= 2
    # Check that boundaries are roughly at the transitions
    assert any(250 <= b <= 350 for b in boundaries)
    assert any(550 <= b <= 650 for b in boundaries)


def test_uniform_image_no_boundaries(tmp_screenshot_dir):
    """A solid-color image should produce no boundaries."""
    path = tmp_screenshot_dir / "uniform.png"
    img = Image.new("RGB", (200, 900), color=(128, 128, 128))
    img.save(path)
    boundaries = detect_background_boundaries(path, delta_threshold=10.0, sample_step=50)
    assert boundaries == []


def test_subtle_color_change_below_threshold(tmp_screenshot_dir):
    """Very similar colors should not trigger a boundary."""
    path = _make_banded_image(
        tmp_screenshot_dir / "subtle.png",
        bands=[
            ((200, 200, 200), 300),
            ((195, 195, 195), 300),  # very subtle change
        ],
    )
    boundaries = detect_background_boundaries(path, delta_threshold=15.0, sample_step=50)
    assert boundaries == []


def test_whitespace_gap_detection(tmp_screenshot_dir):
    """Whitespace gaps between content regions should be detected."""
    # Create image: colorful band, white gap, colorful band
    path = _make_banded_image(
        tmp_screenshot_dir / "gaps.png",
        width=100,
        bands=[
            ((100, 50, 50), 200),    # content
            ((255, 255, 255), 60),   # whitespace gap (> 30px threshold)
            ((50, 100, 50), 200),    # content
        ],
    )
    gaps = detect_whitespace_gaps(path, gap_threshold=30, variance_threshold=50.0)
    # Should find at least one gap in the white region
    assert len(gaps) >= 1
    # Gap midpoint should be around y=230 (200 + 60/2)
    assert any(200 <= g <= 260 for g in gaps)


def test_no_whitespace_gaps_in_varied_image(tmp_screenshot_dir):
    """An image with high variance rows should produce no whitespace gaps."""
    path = tmp_screenshot_dir / "noisy.png"
    img = Image.new("RGB", (100, 200))
    # Fill with alternating colors per pixel
    for y in range(200):
        for x in range(100):
            if (x + y) % 2 == 0:
                img.putpixel((x, y), (255, 0, 0))
            else:
                img.putpixel((x, y), (0, 0, 255))
    img.save(path)
    gaps = detect_whitespace_gaps(path, gap_threshold=30, variance_threshold=50.0)
    assert gaps == []


def test_visual_sections_from_boundaries():
    """Boundaries are converted into Section objects with correct spans."""
    boundaries = [300, 600]
    sections = visual_sections_from_boundaries(boundaries, page_height=900, min_height=150)
    # Should produce 3 sections: 0-300, 300-600, 600-900
    assert len(sections) == 3
    assert sections[0].bbox.y == 0
    assert sections[0].bbox.height == 300
    assert sections[1].bbox.y == 300
    assert sections[1].bbox.height == 300
    assert sections[2].bbox.y == 600
    assert sections[2].bbox.height == 300
    # All tagged as visual
    for s in sections:
        assert s.source == "visual_bg"
        assert s.confidence == 0.6


def test_visual_sections_filters_small():
    """Sections below min_height are filtered out."""
    boundaries = [100, 200, 600]  # creates 100px, 100px, 400px spans (+ 0-100)
    sections = visual_sections_from_boundaries(boundaries, page_height=1000, min_height=150)
    for s in sections:
        assert s.bbox.height >= 150


def test_rgb_to_lab_black():
    """Black should be near L=0."""
    l, a, b = _rgb_to_lab(0, 0, 0)
    assert l == pytest.approx(0.0, abs=1.0)


def test_rgb_to_lab_white():
    """White should be near L=100."""
    l, a, b = _rgb_to_lab(255, 255, 255)
    assert l == pytest.approx(100.0, abs=1.0)


def test_lab_distance_same_color():
    """Same color should have zero distance."""
    lab = _rgb_to_lab(128, 64, 200)
    assert _lab_distance(lab, lab) == pytest.approx(0.0)


def test_lab_distance_different_colors():
    """Very different colors should have large distance."""
    white = _rgb_to_lab(255, 255, 255)
    black = _rgb_to_lab(0, 0, 0)
    dist = _lab_distance(white, black)
    assert dist > 50.0  # Black and white are far apart in LAB
