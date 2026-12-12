"""Gaze replay for the Streamlit demo: the page, sharp only where the eye has likely been.

``build_playback_html`` turns the demo's own outputs (screenshot, section crops,
Foveacast heatmaps) into one self-contained HTML document for
``st.components.v1.html``. ``landing_html`` is the full-screen opener shown
before the first scan. Both fill the same template, ``spotlight.html``.
"""

from __future__ import annotations

import base64
import html
import io
import json
from pathlib import Path
from typing import Callable

import numpy as np
from numpy.typing import NDArray
from PIL import Image

from human.capture.models import InteractiveElement, SectionCrop

VIEW_W, VIEW_H = 1280, 800  # the first screen of the capture; the replay shows only this
_W, _H = VIEW_W // 2, VIEW_H // 2  # gaze maps are smooth, so half resolution is enough
_WINDOWS = ("1s", "3s", "7s")
# When the illustrative scan path stops at each window's hottest new spots, in seconds.
_FIX_TIMES = {"1s": (0.3, 0.7), "3s": (1.3, 1.9, 2.5), "7s": (3.4, 4.3, 5.2, 6.1)}
_TEMPLATE = Path(__file__).with_name("spotlight.html")

Predict = Callable[[Image.Image, str], NDArray[np.float32]]  # FoveacastRunner.predict


def seen_maps(crops: list[SectionCrop], predict: Predict) -> dict[str, NDArray[np.float32]]:
    """Return the "seen so far" map of the first screen for each window, values 0-1.

    Each section's heatmap is stretched back over that section's place on the page.
    Maps are cumulative: what is seen by 3s includes what was seen by 1s.
    """
    seen = np.zeros((_H, _W), np.float32)
    maps = {}
    for window in _WINDOWS:
        for crop in crops:
            b = crop.original_bbox
            x0, y0 = int(b.x) // 2, int(b.y) // 2
            x1, y1 = int(b.x + b.width) // 2, int(b.y + b.height) // 2
            if x1 <= x0 or y1 <= y0 or y0 >= _H or x0 >= _W:
                continue  # empty, or below the first screen
            heat = np.clip(predict(Image.open(crop.crop_path), window), 0, 1).astype(np.float32)
            part = np.asarray(Image.fromarray(heat, "F").resize((x1 - x0, y1 - y0), Image.BICUBIC))
            ys, xs = slice(max(y0, 0), min(y1, _H)), slice(max(x0, 0), min(x1, _W))
            seen[ys, xs] = np.maximum(seen[ys, xs], part[ys.start - y0:ys.stop - y0, xs.start - x0:xs.stop - x0])
        maps[window] = np.clip(seen, 0, 1)
    return maps


def fixations(maps: dict[str, NDArray[np.float32]]) -> list[list[float]]:
    """Illustrative scan path as ``[seconds, x, y]`` in page pixels.

    Not a predicted eye movement: it visits the hottest newly seen spots of each window in turn.
    """
    yy, xx = np.ogrid[:_H, :_W]
    path, before = [], np.zeros((_H, _W), np.float32)
    for window, times in _FIX_TIMES.items():
        gain = maps[window] - before
        before = maps[window]
        for t in times:
            y, x = np.unravel_index(gain.argmax(), gain.shape)
            if gain[y, x] <= 0.02:
                break
            path.append([t, int(x) * 2, int(y) * 2])
            gain[(yy - y) ** 2 + (xx - x) ** 2 < 45 ** 2] = 0  # don't stop at the same spot twice
    return path


def _uri(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _fill(**tokens: str) -> str:
    page = _TEMPLATE.read_text(encoding="utf-8")
    for name, value in tokens.items():
        page = page.replace(f"__{name}__", value)
    return page


def _main_button(elements: list[InteractiveElement]) -> InteractiveElement | None:
    """The page's main call to action, if it is on the first screen (same rule as saliency.py)."""
    visible = [
        e for e in elements
        if e.conversion_score > 0 and e.bbox.width > 0 and e.bbox.y + e.bbox.height <= VIEW_H
    ]
    return max(visible, key=lambda e: (e.importance_prob, e.conversion_score), default=None)


def build_playback_html(
    url: str,
    screenshot_path: Path,
    crops: list[SectionCrop],
    elements: list[InteractiveElement],
    predict: Predict,
) -> str:
    """Build the gaze replay for one scan."""
    maps = seen_maps(crops, predict)
    top = max(float(maps["7s"].max()), 1e-6)
    alphas = {w: (maps[w] / top) ** 0.7 for w in _WINDOWS}  # lift faint areas so they read on screen

    masks = {}
    for w in _WINDOWS:
        rgba = np.dstack([np.full((_H, _W, 3), 255, np.uint8), (alphas[w] * 255).astype(np.uint8)])
        masks[f"MASK_{w.upper()}"] = _uri(Image.fromarray(rgba, "RGBA"))
    seen = [[0, 0.0]] + [[int(w[0]), round(float(alphas[w].mean()) * 100, 1)] for w in _WINDOWS]

    button = _main_button(elements)
    if button:
        b = button.bbox
        style = (
            f"left:{(b.x - 6) / VIEW_W:.2%};top:{(b.y - 6) / VIEW_H:.2%};"
            f"width:{(b.width + 12) / VIEW_W:.2%};height:{(b.height + 12) / VIEW_H:.2%}"
        )
    else:
        style = "display:none"

    page = Image.open(screenshot_path).convert("RGB").crop((0, 0, VIEW_W, VIEW_H))
    return _fill(
        MODE="playback",
        PAGE=_uri(page),
        FIX=json.dumps(fixations(maps)),
        SEEN=json.dumps(seen),
        CTA_STYLE=style,
        CTA_LABEL=html.escape(button.text.strip()[:28] or "Main button") if button else "",
        URL=html.escape(url.removeprefix("https://").removeprefix("http://").rstrip("/")),
        **masks,
    )


def landing_html() -> str:
    """Build the opener: the wordmark over a dot field that heats up under the cursor."""
    return _fill(
        MODE="landing", PAGE="", MASK_1S="", MASK_3S="", MASK_7S="",
        FIX="[]", SEEN="[[0, 0], [7, 0]]", CTA_STYLE="display:none", CTA_LABEL="", URL="",
    )
