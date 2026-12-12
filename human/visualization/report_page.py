"""The demo's results screen: one self-contained HTML page built from a scan's outputs.

``build_report_html`` fills ``report_page.html`` with the scan result (the same data as
``scan_result.json``) and the images the gaze replay and the sections table need.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageEnhance

from human.capture.models import InteractiveElement, SectionCrop
from human.visualization.spotlight import (
    VIEW_H,
    VIEW_W,
    Predict,
    _main_button,
    _uri,
    fixations,
    seen_maps,
)

_WINDOWS = ("1s", "3s", "7s")
_TEMPLATE = Path(__file__).with_name("report_page.html")


def _lift(heat: NDArray[np.float32]) -> NDArray[np.float32]:
    """Scale a gaze map to its own peak and lift faint areas so they read on screen."""
    return (np.clip(heat, 0, None) / max(float(heat.max()), 1e-6)) ** 0.7


def _lit(img: Image.Image, heat: NDArray[np.float32]) -> Image.Image:
    """The picture in colour only where the eye has likely been; the rest grey and dark."""
    alpha = Image.fromarray((_lift(heat) * 255).astype(np.uint8)).resize(img.size, Image.BICUBIC)
    dim = ImageEnhance.Brightness(img.convert("L").convert("RGB")).enhance(0.3)
    return Image.composite(img, dim, alpha)


def build_report_html(
    scan: dict,
    screenshot_path: Path,
    crops: list[SectionCrop],
    elements: list[InteractiveElement],
    predict: Predict,
) -> str:
    """Build the results page for one scan. ``scan`` must be JSON-ready, as read back from scan_result.json."""
    heat: dict[tuple[str, str], NDArray[np.float32]] = {}

    def cached(img: Image.Image, window: str) -> NDArray[np.float32]:  # Foveacast runs once per crop and window
        key = (str(img.filename), window)
        if key not in heat:
            heat[key] = predict(img, window)
        return heat[key]

    maps = seen_maps(crops, cached)
    top = max(float(maps["7s"].max()), 1e-6)
    alphas = {w: (maps[w] / top) ** 0.7 for w in _WINDOWS}  # one scale for all three, so later is never fainter
    masks = {}
    for w in _WINDOWS:
        white = np.full((*alphas[w].shape, 3), 255, np.uint8)
        masks[w] = _uri(Image.fromarray(np.dstack([white, (alphas[w] * 255).astype(np.uint8)]), "RGBA"))
    seen = [[0, 0.0]] + [[int(w[0]), round(float(alphas[w].mean()) * 100, 1)] for w in _WINDOWS]

    shot = Image.open(screenshot_path).convert("RGB")
    thumbs = {}
    for crop in crops:
        b = crop.original_bbox
        if b.width < 1 or b.height < 1:
            continue
        part = shot.crop((int(b.x), int(b.y), int(b.x + b.width), int(b.y + b.height)))
        part.thumbnail((480, 480))
        thumbs[crop.section_idx] = {
            w: _uri(_lit(part, cached(Image.open(crop.crop_path), w)), "JPEG") for w in _WINDOWS
        }

    button = _main_button(elements)
    cta = None
    if button:
        b = button.bbox
        cta = {
            "label": button.text.strip()[:28] or "Main button",
            "section": button.section_idx,
            "style": (
                f"left:{(b.x - 6) / VIEW_W:.2%};top:{(b.y - 6) / VIEW_H:.2%};"
                f"width:{(b.width + 12) / VIEW_W:.2%};height:{(b.height + 12) / VIEW_H:.2%}"
            ),
        }

    data = {
        "scan": scan,
        "page": _uri(shot.crop((0, 0, VIEW_W, VIEW_H))),
        "masks": masks,
        "fix": fixations(maps),
        "seen": seen,
        "cta": cta,
        "thumbs": thumbs,
    }
    # "</" would end the <script> the data sits in; every page string reaches the DOM as text, never as HTML.
    return _TEMPLATE.read_text(encoding="utf-8").replace("__DATA__", json.dumps(data).replace("</", "<\\/"))
