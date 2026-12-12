"""Visual boundary detection from full-page screenshots.

Detects section boundaries by analyzing background color changes and
whitespace gaps in the screenshot image.  Used as a fallback when DOM
heuristics produce too few sections.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Sequence

from PIL import Image

from human.capture.models import BoundingBox, Section


# ---------------------------------------------------------------------------
# sRGB -> LAB conversion (lightweight, no external deps beyond PIL)
# ---------------------------------------------------------------------------

def _srgb_to_linear(c: float) -> float:
    """Convert an sRGB channel (0-255) to linear RGB (0-1)."""
    c /= 255.0
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def _linear_to_xyz(r: float, g: float, b: float) -> tuple[float, float, float]:
    """Convert linear RGB to CIE XYZ (D65 illuminant)."""
    x = 0.4124564 * r + 0.3575761 * g + 0.1804375 * b
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = 0.0193339 * r + 0.1191920 * g + 0.9503041 * b
    return x, y, z


def _xyz_to_lab(x: float, y: float, z: float) -> tuple[float, float, float]:
    """Convert CIE XYZ to CIELAB (D65 reference white)."""
    # D65 reference white
    xn, yn, zn = 0.95047, 1.00000, 1.08883

    def f(t: float) -> float:
        if t > 0.008856:
            return t ** (1.0 / 3.0)
        return 7.787 * t + 16.0 / 116.0

    fx = f(x / xn)
    fy = f(y / yn)
    fz = f(z / zn)

    l_star = 116.0 * fy - 16.0
    a_star = 500.0 * (fx - fy)
    b_star = 200.0 * (fy - fz)
    return l_star, a_star, b_star


def _rgb_to_lab(r: int, g: int, b: int) -> tuple[float, float, float]:
    """Convert an sRGB pixel (0-255 per channel) to CIELAB."""
    lr, lg, lb = _srgb_to_linear(r), _srgb_to_linear(g), _srgb_to_linear(b)
    x, y, z = _linear_to_xyz(lr, lg, lb)
    return _xyz_to_lab(x, y, z)


def _lab_distance(lab1: tuple[float, float, float], lab2: tuple[float, float, float]) -> float:
    """Euclidean distance in CIELAB space."""
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(lab1, lab2)))


# ---------------------------------------------------------------------------
# Boundary detection
# ---------------------------------------------------------------------------

def detect_background_boundaries(
    screenshot_path: str | Path,
    delta_threshold: float = 15.0,
    sample_step: int = 50,
) -> list[int]:
    """Detect y-positions where the background color changes significantly.

    Samples pixels at the horizontal center of the image at regular vertical
    intervals and identifies positions where consecutive LAB color distance
    exceeds *delta_threshold*.

    Returns a sorted list of y-pixel boundary positions.
    """
    img = Image.open(screenshot_path).convert("RGB")
    width, height = img.size
    center_x = width // 2

    boundaries: list[int] = []
    prev_lab: tuple[float, float, float] | None = None

    for y in range(0, height, sample_step):
        r, g, b = img.getpixel((center_x, y))
        lab = _rgb_to_lab(r, g, b)
        if prev_lab is not None:
            dist = _lab_distance(prev_lab, lab)
            if dist > delta_threshold:
                boundaries.append(y)
        prev_lab = lab

    return boundaries


def detect_whitespace_gaps(
    screenshot_path: str | Path,
    gap_threshold: int = 30,
    variance_threshold: float = 50.0,
) -> list[int]:
    """Detect large whitespace gaps in the screenshot.

    Checks each row for low pixel variance (indicating a uniform/empty row)
    and finds contiguous runs of uniform rows taller than *gap_threshold*.

    Returns the midpoint y-position of each detected gap.
    """
    img = Image.open(screenshot_path).convert("RGB")
    width, height = img.size

    # For efficiency, sample a horizontal strip of pixels per row
    sample_cols = list(range(0, width, max(1, width // 20)))

    uniform_rows: list[bool] = []
    for y in range(height):
        pixels = [img.getpixel((x, y)) for x in sample_cols]
        if len(pixels) < 2:
            uniform_rows.append(True)
            continue
        # Compute variance across sampled pixels
        mean_r = sum(p[0] for p in pixels) / len(pixels)
        mean_g = sum(p[1] for p in pixels) / len(pixels)
        mean_b = sum(p[2] for p in pixels) / len(pixels)
        var = sum(
            (p[0] - mean_r) ** 2 + (p[1] - mean_g) ** 2 + (p[2] - mean_b) ** 2
            for p in pixels
        ) / len(pixels)
        uniform_rows.append(var < variance_threshold)

    # Find contiguous runs of uniform rows
    gaps: list[int] = []
    run_start: int | None = None
    for y, is_uniform in enumerate(uniform_rows):
        if is_uniform:
            if run_start is None:
                run_start = y
        else:
            if run_start is not None:
                run_length = y - run_start
                if run_length >= gap_threshold:
                    gaps.append(run_start + run_length // 2)
                run_start = None
    # Handle trailing run
    if run_start is not None:
        run_length = height - run_start
        if run_length >= gap_threshold:
            gaps.append(run_start + run_length // 2)

    return gaps


# ---------------------------------------------------------------------------
# Convert boundaries to Section objects
# ---------------------------------------------------------------------------

def visual_sections_from_boundaries(
    boundaries: Sequence[int],
    page_height: int | float,
    page_width: float = 1280.0,
    min_height: int = 150,
    source: str = "visual_bg",
) -> list[Section]:
    """Convert boundary y-positions into Section objects spanning between them.

    Sections smaller than *min_height* are filtered out.
    """
    # Build the full list of edges: 0, boundaries..., page_height
    edges = sorted(set([0] + list(boundaries) + [int(page_height)]))

    sections: list[Section] = []
    for i in range(len(edges) - 1):
        y_start = edges[i]
        y_end = edges[i + 1]
        height = y_end - y_start
        if height < min_height:
            continue
        sections.append(
            Section(
                name=f"Visual Section {i}",
                bbox=BoundingBox(x=0, y=float(y_start), width=page_width, height=float(height)),
                index=len(sections),
                confidence=0.6,
                source=source,
            )
        )

    return sections
