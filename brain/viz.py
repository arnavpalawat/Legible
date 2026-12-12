"""Agent brain map rendering (docs/agent-brain.md §6, §10).

The default map is ``render_signed_effect_map`` (spec §6: signed): each
item's removal effect in nats is painted on its bounding box, blue where the
text supports the choice and amber where it works against it, on an absolute
scale that saturates at ``cap_nats`` (default 8), so maps from different
pages and models are comparable. Items below the noise threshold are left
uncolored, and a legend strip (hue meaning + nats scale) is appended below.

``render_effect_map`` is the older unsigned view (|effect| / page max, cool
palette: dark navy -> blue -> cyan -> near-white, mirroring the warm LUT in
``human/visualization/heatmap.py``). It is kept for side-by-side styling with
the human saliency map but is not the default: page-max normalization hides
the scale and drops the sign.

Label it "effect of each element's text on the choice, drawn at its location".
It is not "what the agent saw".
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Mapping

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageDraw, ImageFont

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


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def _blend_colour(t: float, alpha: float, floor: float, bg: tuple[int, int, int] = (255, 255, 255)) -> tuple:
    """Colour the map gives a signed, capped value t in [-1, 1] over a ``bg`` pixel."""
    lut = _DIVERGING_LUT[int(np.clip((t + 1.0) * 127.5, 0, 255))].astype(np.float32)
    a = alpha * max(abs(t), floor) if t != 0 else 0.0
    c = np.asarray(bg, dtype=np.float32) * (1 - a) + lut * a
    return tuple(int(x) for x in np.clip(c, 0, 255))


def legend_strip(
    width: int,
    cap_nats: float,
    alpha: float,
    floor: float,
    choice_label: str | None = None,
    threshold_nats: float | None = None,
    k: int | None = None,
    untested: bool = False,
) -> Image.Image:
    """A white strip: title, a -cap..+cap colour bar with tick labels in nats,
    and what each hue means. Same colours as the map (blended over white)."""
    fs = int(np.clip(width / 90, 10, 22))
    font, small = _font(fs), _font(max(9, int(fs * 0.85)))
    pad = fs // 2
    bar_h = fs
    height = pad + fs + pad + bar_h + pad // 2 + fs + pad + fs + pad + fs + pad + ((fs + pad // 2) if untested else 0)
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    y = pad
    title = "Effect of each element's text on the choice, drawn at its location (nats"
    title += f", mean of blank/placeholder removal over {k} label shuffles)" if k else ")"
    draw.text((pad, y), title, fill=(20, 20, 20), font=font)
    y += fs + pad
    x0, x1 = pad, max(pad + 10, min(width - pad, pad + int(width * 0.6)))
    for x in range(x0, x1):
        t = (x - x0) / max(1, (x1 - x0 - 1)) * 2 - 1
        draw.line([(x, y), (x, y + bar_h)], fill=_blend_colour(t, alpha, floor))
    draw.rectangle([x0, y, x1 - 1, y + bar_h], outline=(120, 120, 120))
    y_lab = y + bar_h + pad // 2
    for frac in (-1.0, -0.5, 0.0, 0.5, 1.0):
        x = x0 + (frac + 1) / 2 * (x1 - x0 - 1)
        v = frac * cap_nats
        txt = ("<= " if frac == -1 else ">= " if frac == 1 else "") + (f"{v:+g}" if v else "0")
        tw = draw.textlength(txt, font=small)
        draw.line([(x, y + bar_h), (x, y + bar_h + pad // 2)], fill=(80, 80, 80))
        draw.text((min(max(0, x - tw / 2), width - tw), y_lab), txt, fill=(40, 40, 40), font=small)
    y = y_lab + fs + pad
    who = f"'{choice_label}'" if choice_label else "the choice"
    if len(who) > 50:
        who = who[:48] + "…'"
    draw.text((pad, y), f"Blue: the text supports {who} (removing it cuts its lead).  "
              "Amber: the text works against it.", fill=(20, 20, 20), font=small)
    y += fs + pad // 2
    noise = (f"Uncolored: below noise (|effect| <= max({threshold_nats:g} nats, 2 x std err))"
             if threshold_nats is not None else "Uncolored: below noise")
    draw.text((pad, y), noise + ".  Navy box: the choice (own text not colored).  Pink box: runner-up.",
              fill=(20, 20, 20), font=small)
    if untested:
        y += fs + pad // 2
        sw = fs
        draw.rectangle([pad, y, pad + sw, y + sw], fill=_UNTESTED_GREY)
        for xx in range(-sw, sw, 6):
            draw.line([(pad + max(xx, 0), y + max(-xx, 0)), (pad + min(xx + sw, sw), y + min(sw - xx, sw))],
                      fill=(90, 90, 90))
        draw.text((pad + sw + pad, y), "Grey hatch: not tested (outside the removal map's scope; "
                  "no evidence either way). Different from uncolored = tested, below noise.",
                  fill=(20, 20, 20), font=small)
    return img


_UNTESTED_GREY = (150, 150, 150)


def _grey_untested(arr: NDArray[np.float32], boxes: list, keep: NDArray[np.bool_], alpha: float = 0.55) -> None:
    """Grey wash plus diagonal hatch over ``boxes``, except where ``keep`` (tested items)."""
    h, w = keep.shape
    m = np.zeros((h, w), dtype=bool)
    for b in boxes:
        box = _clip_box(b, w, h)
        if box is not None:
            x1, y1, x2, y2 = box
            m[y1:y2, x1:x2] = True
    m &= ~keep
    if not m.any():
        return
    yy, xx = np.nonzero(m)
    hatch = ((xx + yy) % 14) < 2
    grey = np.asarray(_UNTESTED_GREY, dtype=np.float32)
    arr[yy, xx] = arr[yy, xx] * (1 - alpha) + grey * alpha
    arr[yy[hatch], xx[hatch]] = np.asarray((90, 90, 90), dtype=np.float32)


def render_signed_effect_map(
    snapshot: Snapshot,
    effects: list[ItemEffect],
    baseline: str | None,
    out_path: str | Path,
    alpha: float = 0.65,
    chosen_ref: str | None = None,
    runner_up_ref: str | None = None,
    include_own_label: bool = True,
    cap_nats: float = 8.0,
    signal: Mapping[str, bool] | None = None,
    threshold_nats: float = 1.0,
    legend: bool = True,
    choice_label: str | None = None,
    k: int | None = None,
    floor: float = 0.2,
    untested: set[str] | None = None,
) -> str:
    """The default agent brain map: sign kept, absolute nats scale.

    Negative delta (removing the text cut the choice's lead, i.e. it supported
    the choice) is blue; positive (it worked against the choice) is amber.
    ``baseline=None`` uses the mean over baselines (the headline effect).
    Colour and opacity scale with min(|delta| / cap_nats, 1), so 8 nats looks
    the same on every page, with opacity floored at ``floor`` for items that
    are shown. Items are shown only if ``signal[ref]`` is True; without a
    ``signal`` mapping, only if |delta| > ``threshold_nats``. Everything else
    keeps the original screenshot pixels. With ``legend`` a strip explaining
    hue and scale is appended below the page (page pixels keep their
    coordinates). ``untested``: refs the removal map did not test (scoped
    map); their boxes get a grey hatch, except where a tested item's box
    overlaps, so "not tested" never looks like "tested, below noise".
    Returns the output path as a string.
    """
    if baseline is not None:
        _check_baseline(effects, baseline)
    base = _load_base(snapshot)
    w, h = snapshot.page_size
    signed = np.zeros((h, w), dtype=np.float32)
    mag = np.zeros((h, w), dtype=np.float32)
    used = [e for e in effects if include_own_label or not e.own_label]
    for e in used:
        v = effect_value(e, baseline)
        shown = signal.get(e.ref, False) if signal is not None else abs(v) > threshold_nats
        if not shown or v == 0:
            continue
        box = _clip_box(e.bbox, w, h)
        if box is None:
            continue
        x1, y1, x2, y2 = box
        t = float(np.clip(v / cap_nats, -1.0, 1.0))
        region = mag[y1:y2, x1:x2]
        stronger = abs(t) > region
        signed[y1:y2, x1:x2][stronger] = t
        region[stronger] = abs(t)
    idx = np.clip((signed + 1.0) * 127.5, 0, 255).astype(np.uint8)
    coloured = _DIVERGING_LUT[idx].astype(np.float32)
    a = np.where(mag > 0, np.maximum(mag, floor), 0.0)[..., None] * alpha
    out_arr = np.asarray(base, dtype=np.float32) * (1 - a) + coloured * a
    if untested:
        keep = np.zeros((h, w), dtype=bool)
        for e in effects:
            box = _clip_box(e.bbox, w, h)
            if box is not None:
                x1, y1, x2, y2 = box
                keep[y1:y2, x1:x2] = True
        _grey_untested(out_arr, [i.bbox for i in snapshot.items if i.ref in untested], keep)
    img = Image.fromarray(np.clip(out_arr, 0, 255).astype(np.uint8))
    # The signed map keeps the light screenshot, so outline the choice in navy.
    _outline(img, snapshot, effects, chosen_ref, runner_up_ref, chosen_colour=(16, 38, 110))
    if legend:
        strip = legend_strip(w, cap_nats, alpha, floor, choice_label, threshold_nats, k, untested=bool(untested))
        full = Image.new("RGB", (w, h + strip.height), (255, 255, 255))
        full.paste(img, (0, 0))
        full.paste(strip, (0, h))
        img = full
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    logger.info("Saved signed agent brain map to %s.", out)
    return str(out)
