"""Agent brain map rendering (docs/agent-brain.md §6, §10).

Paints each item's removal effect (|mean delta_margin| for one baseline) onto
its bounding box over the snapshot screenshot. The **cool** palette (dark navy
-> blue -> cyan -> near-white) mirrors the warm LUT in
``human/visualization/heatmap.py`` and uses the same full-image alpha blend,
so the agent brain map and the human saliency map read as a pair.

Label it "effect of each element's text on the choice, drawn at its location".
It is not "what the agent saw".
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw

from brain.schema import ItemEffect, SectionEffect, Snapshot

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Cool colour LUT (256 entries, RGB)
# Dark navy -> blue -> cyan -> near-white
# ---------------------------------------------------------------------------


def _build_cool_lut() -> NDArray[np.uint8]:
    """Create a 256x3 cool-palette lookup table (same structure as the warm one)."""
    lut = np.zeros((256, 3), dtype=np.uint8)
    for i in range(256):
        t = i / 255.0
        if t < 0.25:
            # Near-black navy -> dark navy
            s = t / 0.25
            r = int(4 + s * 12)
            g = int(8 + s * 30)
            b = int(28 + s * 82)
        elif t < 0.5:
            # Dark navy -> blue
            s = (t - 0.25) / 0.25
            r = int(16 + s * 24)
            g = int(38 + s * 82)
            b = int(110 + s * 125)
        elif t < 0.75:
            # Blue -> cyan
            s = (t - 0.5) / 0.25
            r = int(40 + s * 20)
            g = int(120 + s * 100)
            b = int(235 + s * 10)
        else:
            # Cyan -> near-white
            s = (t - 0.75) / 0.25
            r = int(60 + s * 175)
            g = int(220 + s * 30)
            b = int(245 + s * 10)
        lut[i] = (r, g, b)
    return lut


_COOL_LUT = _build_cool_lut()


def _build_diverging_lut() -> NDArray[np.uint8]:
    """256x3 diverging LUT: index 0 = strong negative (cyan-blue), 128 = neutral, 255 = strong positive (amber)."""
    lut = np.zeros((256, 3), dtype=np.uint8)
    neg = np.array([40, 170, 245], dtype=np.float32)
    mid = np.array([235, 235, 240], dtype=np.float32)
    pos = np.array([245, 150, 30], dtype=np.float32)
    for i in range(256):
        t = (i - 127.5) / 127.5  # -1 .. 1
        c = mid + (neg - mid) * (-t) if t < 0 else mid + (pos - mid) * t
        lut[i] = np.clip(c, 0, 255).astype(np.uint8)
    return lut


_DIVERGING_LUT = _build_diverging_lut()


def colorize_effect(heatmap: NDArray[np.float32]) -> NDArray[np.uint8]:
    """Convert a [0, 1] map to RGB via the cool palette. Returns (H, W, 3)."""
    idx = np.clip(heatmap * 255, 0, 255).astype(np.uint8)
    return _COOL_LUT[idx]


# ---------------------------------------------------------------------------
# Effect values
# ---------------------------------------------------------------------------


def effect_value(effect: ItemEffect, baseline: str | None = None) -> float:
    """Signed mean delta_margin for *baseline*; if None, the mean over baselines.

    Missing baseline -> 0.0.
    """
    if baseline is not None:
        return float(effect.delta_margin.get(baseline, 0.0))
    if not effect.delta_margin:
        return 0.0
    return float(np.mean(list(effect.delta_margin.values())))


def _abs_value(effect: ItemEffect, baseline: str | None) -> float:
    if baseline is not None:
        return abs(effect_value(effect, baseline))
    if not effect.delta_margin:
        return 0.0
    return float(np.mean([abs(v) for v in effect.delta_margin.values()]))


def section_effects(
    snapshot: Snapshot,
    effects: list[ItemEffect],
    baseline: str | None = None,
) -> list[SectionEffect]:
    """Sum of |effect| per section, one entry per snapshot section (sorted by idx).

    With ``baseline=None`` each item's |effect| is the mean of |delta| over the
    baselines it has. Items with ``section_idx=None`` are not counted.
    """
    totals = {s.idx: 0.0 for s in snapshot.sections}
    names = {s.idx: s.name for s in snapshot.sections}
    for e in effects:
        if e.section_idx is None:
            continue
        if e.section_idx not in totals:
            totals[e.section_idx] = 0.0
            names[e.section_idx] = f"Section {e.section_idx}"
        totals[e.section_idx] += _abs_value(e, baseline)
    return [
        SectionEffect(section_idx=i, section_name=names[i], effect=totals[i])
        for i in sorted(totals)
    ]


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _clip_box(
    bbox: tuple[float, float, float, float], w: int, h: int
) -> tuple[int, int, int, int] | None:
    x, y, bw, bh = bbox
    x1, y1 = max(0, int(np.floor(x))), max(0, int(np.floor(y)))
    x2, y2 = min(w, int(np.ceil(x + bw))), min(h, int(np.ceil(y + bh)))
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


def _check_baseline(effects: list[ItemEffect], baseline: str) -> None:
    if effects and not any(baseline in e.delta_margin for e in effects):
        have = sorted({k for e in effects for k in e.delta_margin})
        raise ValueError(f"baseline {baseline!r} not in effects (have {have})")


def _outline(
    img: Image.Image,
    snapshot: Snapshot,
    effects: list[ItemEffect],
    chosen_ref: str | None,
    runner_up_ref: str | None,
    chosen_colour: tuple[int, int, int] = (255, 255, 255),
) -> None:
    boxes = {i.ref: i.bbox for i in snapshot.items}
    boxes.update({e.ref: e.bbox for e in effects})
    draw = ImageDraw.Draw(img)
    w, h = img.size
    for ref, colour, width in (
        (runner_up_ref, (255, 120, 200), 3),  # runner-up: pink
        (chosen_ref, chosen_colour, 4),  # choice, drawn last
    ):
        if ref is None or ref not in boxes:
            continue
        box = _clip_box(boxes[ref], w, h)
        if box is None:
            continue
        x1, y1, x2, y2 = box
        pad = width
        draw.rectangle(
            (max(0, x1 - pad), max(0, y1 - pad), min(w - 1, x2 + pad), min(h - 1, y2 + pad)),
            outline=colour,
            width=width,
        )


def effect_heatmap(
    snapshot: Snapshot,
    effects: list[ItemEffect],
    baseline: str,
    include_own_label: bool = True,
) -> NDArray[np.float32]:
    """(H, W) map in [0, 1]: each item's |effect| / max |effect|, painted on its bbox.

    Overlapping boxes keep the larger value. ``include_own_label=False`` leaves
    the chosen element's own label out (it often dominates and washes out the
    context items, which are the interesting fix targets).
    """
    w, h = snapshot.page_size
    heat = np.zeros((h, w), dtype=np.float32)
    used = [e for e in effects if include_own_label or not e.own_label]
    vals = [_abs_value(e, baseline) for e in used]
    vmax = max(vals, default=0.0)
    if vmax <= 0:
        return heat
    for e, v in zip(used, vals):
        box = _clip_box(e.bbox, w, h)
        if box is None or v <= 0:
            continue
        x1, y1, x2, y2 = box
        np.maximum(heat[y1:y2, x1:x2], v / vmax, out=heat[y1:y2, x1:x2])
    return heat


def _load_base(snapshot: Snapshot) -> Image.Image:
    base = Image.open(snapshot.screenshot_path).convert("RGB")
    if base.size != tuple(snapshot.page_size):
        logger.warning(
            "Screenshot size %s != snapshot page_size %s; resizing.", base.size, snapshot.page_size
        )
        base = base.resize(tuple(snapshot.page_size), Image.Resampling.BILINEAR)
    return base


def render_effect_map(
    snapshot: Snapshot,
    effects: list[ItemEffect],
    baseline: str,
    out_path: str | Path,
    alpha: float = 0.5,
    chosen_ref: str | None = None,
    runner_up_ref: str | None = None,
    include_own_label: bool = True,
) -> str:
    """Render the agent brain map (unsigned, cool palette) and save it as PNG.

    Same blend as ``human.visualization.heatmap.overlay_heatmap``: the whole
    colourized map is alpha-blended over the screenshot, so items with no
    effect sit under dark navy and strong effects glow cyan to white.
    Optionally outlines the chosen (white) and runner-up (pink) elements.
    Returns the output path as a string.
    """
    _check_baseline(effects, baseline)
    base = _load_base(snapshot)
    heat = effect_heatmap(snapshot, effects, baseline, include_own_label)
    coloured = Image.fromarray(colorize_effect(heat))
    blended = Image.blend(base, coloured, alpha)
    _outline(blended, snapshot, effects, chosen_ref, runner_up_ref)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    blended.save(out)
    logger.info("Saved agent brain map to %s.", out)
    return str(out)


def render_signed_effect_map(
    snapshot: Snapshot,
    effects: list[ItemEffect],
    baseline: str,
    out_path: str | Path,
    alpha: float = 0.65,
    chosen_ref: str | None = None,
    runner_up_ref: str | None = None,
    include_own_label: bool = True,
) -> str:
    """Diverging variant: sign kept. Negative delta (removing the text cut the
    choice's lead, i.e. it supported the choice) is blue; positive is amber.

    Per-pixel alpha scales with |effect|, so untouched areas show the original
    screenshot. Returns the output path as a string.
    """
    _check_baseline(effects, baseline)
    base = _load_base(snapshot)
    w, h = snapshot.page_size
    signed = np.zeros((h, w), dtype=np.float32)
    used = [e for e in effects if include_own_label or not e.own_label]
    vals = [effect_value(e, baseline) for e in used]
    vmax = max((abs(v) for v in vals), default=0.0)
    if vmax > 0:
        mag = np.zeros((h, w), dtype=np.float32)
        for e, v in zip(used, vals):
            box = _clip_box(e.bbox, w, h)
            if box is None or v == 0:
                continue
            x1, y1, x2, y2 = box
            region = mag[y1:y2, x1:x2]
            stronger = abs(v) / vmax > region
            region[stronger] = abs(v) / vmax
            signed[y1:y2, x1:x2][stronger] = v / vmax
            mag[y1:y2, x1:x2] = region
    idx = np.clip((signed + 1.0) * 127.5, 0, 255).astype(np.uint8)
    coloured = _DIVERGING_LUT[idx].astype(np.float32)
    a = (np.abs(signed) * alpha)[..., None]
    out_arr = np.asarray(base, dtype=np.float32) * (1 - a) + coloured * a
    img = Image.fromarray(np.clip(out_arr, 0, 255).astype(np.uint8))
    # The signed map keeps the light screenshot, so outline the choice in navy.
    _outline(img, snapshot, effects, chosen_ref, runner_up_ref, chosen_colour=(16, 38, 110))
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    logger.info("Saved signed agent brain map to %s.", out)
    return str(out)
