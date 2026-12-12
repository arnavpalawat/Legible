"""Page screenshot overlay with engagement heatmap."""

from __future__ import annotations

import logging
from pathlib import Path

from ..config import FIGURE_DPI
from ..utils import PageReport

logger = logging.getLogger(__name__)


def create_overlay(
    screenshot_path: str | Path,
    report: PageReport,
    output_path: str | Path | None = None,
    alpha: float = 0.35,
):
    """Overlay engagement scores on a full-page screenshot.

    Draws colored bands (green=high, red=low) over each section
    of the page screenshot.

    Args:
        screenshot_path: Path to full-page screenshot PNG.
        report: PageReport with section scores.
        output_path: If provided, save the overlay image.
        alpha: Overlay transparency (0=invisible, 1=opaque).

    Returns:
        PIL Image with the overlay.
    """
    from PIL import Image, ImageDraw, ImageFont

    screenshot = Image.open(screenshot_path).convert("RGBA")
    overlay = Image.new("RGBA", screenshot.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Try to load a font; fall back to default
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 16)
    except (OSError, IOError):
        font = ImageFont.load_default()

    for ss in report.section_scores:
        # Map score to color: 0=red, 50=yellow, 100=green
        score_frac = ss.score / 100.0
        if score_frac < 0.5:
            # Red → Yellow
            r = 255
            g = int(255 * score_frac * 2)
        else:
            # Yellow → Green
            r = int(255 * (1 - score_frac) * 2)
            g = 255
        b = 0
        alpha_int = int(255 * alpha)

        top = int(ss.section.top_px)
        bottom = int(ss.section.bottom_px)

        # Clamp to image bounds
        top = max(0, min(top, screenshot.height - 1))
        bottom = max(top + 1, min(bottom, screenshot.height))

        # Draw colored band
        draw.rectangle(
            [0, top, screenshot.width, bottom],
            fill=(r, g, b, alpha_int),
        )

        # Score label on the left margin
        label = f"{ss.score:.0f}"
        label_y = top + 5
        # White background for readability
        draw.rectangle(
            [5, label_y, 55, label_y + 22],
            fill=(255, 255, 255, 200),
        )
        draw.text((10, label_y + 2), label, fill=(0, 0, 0, 255), font=font)

        # Section name
        name_label = ss.section.name[:30]
        draw.rectangle(
            [60, label_y, 60 + len(name_label) * 9, label_y + 22],
            fill=(255, 255, 255, 180),
        )
        draw.text((65, label_y + 2), name_label, fill=(0, 0, 0, 220), font=font)

        # Weak indicator
        if ss.is_weak:
            draw.text(
                (screenshot.width - 80, label_y + 2),
                "WEAK",
                fill=(255, 50, 50, 255),
                font=font,
            )

    result = Image.alpha_composite(screenshot, overlay)

    if output_path:
        result.save(output_path)
        logger.info("Page overlay saved to %s", output_path)

    return result
