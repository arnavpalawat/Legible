"""Tests for brain.viz with small synthetic snapshots. No browser, no model."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from brain.schema import Item, ItemEffect, SectionEffect, Snapshot, SnapshotSection
from brain.viz import (
    _COOL_LUT,
    colorize_effect,
    effect_heatmap,
    render_effect_map,
    render_signed_effect_map,
    section_effects,
)

W, H = 200, 120


@pytest.fixture
def snap(tmp_path: Path) -> Snapshot:
    shot = tmp_path / "shot.png"
    Image.new("RGB", (W, H), (200, 200, 200)).save(shot)
    items = [
        Item("el:0", "element", "button", "Monthly", (10, 10, 40, 20), 0, True),
        Item("el:1", "element", "button", "Annual", (60, 10, 40, 20), 0, True),
        Item("text:1:0", "text", "text", "Students save 50%", (10, 70, 80, 20), 1, False),
        Item("text:x:0", "text", "text", "orphan", (150, 90, 30, 20), None, False),
    ]
    sections = [
        SnapshotSection(0, "Pricing", (0, 0, W, 60)),
        SnapshotSection(1, "Notes", (0, 60, W, 60)),
        SnapshotSection(2, "Empty", (0, 100, W, 20)),
    ]
    return Snapshot("synthetic", "fixture://synthetic", str(shot), (W, H), sections, items)


def _eff(item: Item, blank: float, placeholder: float, own: bool = False) -> ItemEffect:
    return ItemEffect(
        ref=item.ref,
        kind=item.kind,
        section_idx=item.section_idx,
        bbox=item.bbox,
        delta_margin={"blank": blank, "placeholder": placeholder},
        own_label=own,
    )


@pytest.fixture
def effects(snap: Snapshot) -> list[ItemEffect]:
    a, b, note, orphan = snap.items
    return [
        _eff(a, -0.2, -0.1, own=True),
        _eff(b, 0.1, 0.3),
        _eff(note, -0.9, -0.7),
        _eff(orphan, 0.05, 0.05),
    ]


# --- palette -----------------------------------------------------------------


def test_cool_lut_shape_and_endpoints() -> None:
    assert _COOL_LUT.shape == (256, 3) and _COOL_LUT.dtype == np.uint8
    lo, hi = _COOL_LUT[0].astype(int), _COOL_LUT[255].astype(int)
    assert lo.sum() < 60 and lo[2] > lo[0]  # dark navy: blue-dominant, near black
    assert hi.min() > 220  # near-white
    mid = _COOL_LUT[150].astype(int)
    assert mid[2] > mid[0] and mid[1] > mid[0]  # blue/cyan, never warm
    brightness = _COOL_LUT.astype(int).sum(axis=1)
    assert np.all(np.diff(brightness) >= 0)  # monotone


def test_colorize_effect_shape() -> None:
    out = colorize_effect(np.array([[0.0, 1.0]], dtype=np.float32))
    assert out.shape == (1, 2, 3)
    assert tuple(out[0, 1]) == tuple(_COOL_LUT[255])


# --- section sums ----------------------------------------------------------------


def test_section_effects_sum_abs(snap: Snapshot, effects: list[ItemEffect]) -> None:
    out = section_effects(snap, effects, baseline="blank")
    assert [s.section_idx for s in out] == [0, 1, 2]
    assert all(isinstance(s, SectionEffect) for s in out)
    assert out[0].section_name == "Pricing"
    assert out[0].effect == pytest.approx(0.2 + 0.1)
    assert out[1].effect == pytest.approx(0.9)
    assert out[2].effect == 0.0  # empty section still listed; orphan not counted


def test_section_effects_mean_over_baselines(snap: Snapshot, effects: list[ItemEffect]) -> None:
    out = section_effects(snap, effects)
    assert out[0].effect == pytest.approx(0.15 + 0.2)
    assert out[1].effect == pytest.approx(0.8)


# --- heatmap --------------------------------------------------------------------


def test_effect_heatmap_normalized(snap: Snapshot, effects: list[ItemEffect]) -> None:
    heat = effect_heatmap(snap, effects, "blank")
    assert heat.shape == (H, W)
    assert heat.max() == pytest.approx(1.0)
    assert heat[80, 50] == pytest.approx(1.0)  # the note, largest |effect|
    assert heat[20, 30] == pytest.approx(0.2 / 0.9)
    assert heat[50, 150] == 0.0  # empty area


def test_effect_heatmap_without_own_label(snap: Snapshot, effects: list[ItemEffect]) -> None:
    heat = effect_heatmap(snap, effects, "blank", include_own_label=False)
    assert heat[20, 30] == 0.0
    assert heat[80, 50] == pytest.approx(1.0)


def test_effect_heatmap_all_zero(snap: Snapshot) -> None:
    effs = [_eff(i, 0.0, 0.0) for i in snap.items]
    assert effect_heatmap(snap, effs, "blank").max() == 0.0


def test_render_effect_map(snap: Snapshot, effects: list[ItemEffect], tmp_path: Path) -> None:
    out = render_effect_map(
        snap, effects, "blank", tmp_path / "map.png", chosen_ref="el:0", runner_up_ref="el:1"
    )
    assert isinstance(out, str)
    img = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert img.shape == (H, W, 3)
    hot, cold = img[80, 50], img[50, 150]
    assert hot.sum() > cold.sum()  # strongest effect is brightest
    assert cold[2] > cold[0]  # unaffected area is tinted navy, not warm
    # Chosen element outlined in white just outside its box.
    assert tuple(img[10 - 3, 30]) == (255, 255, 255)


def test_render_effect_map_bad_baseline(snap: Snapshot, effects: list[ItemEffect], tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="baseline"):
        render_effect_map(snap, effects, "nope", tmp_path / "x.png")


def test_render_clips_out_of_bounds_boxes(snap: Snapshot, tmp_path: Path) -> None:
    eff = ItemEffect("el:9", "element", 0, (W - 10, H - 10, 500, 500), {"blank": 1.0}, False)
    gone = ItemEffect("el:8", "element", 0, (W + 50, 0, 10, 10), {"blank": 2.0}, False)
    out = render_effect_map(snap, [eff, gone], "blank", tmp_path / "clip.png")
    assert Image.open(out).size == (W, H)


def test_render_signed_effect_map(snap: Snapshot, effects: list[ItemEffect], tmp_path: Path) -> None:
    signal = {"text:1:0": True, "el:1": False}
    out = render_signed_effect_map(snap, effects, "blank", tmp_path / "signed.png", signal=signal, legend=False)
    img = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert img.shape == (H, W, 3)
    neg = img[80, 50]  # note: delta -0.9, signal -> blue
    assert neg[2] > neg[0]
    assert tuple(img[20, 80]) == (200, 200, 200)  # annual: not signal -> uncolored
    assert tuple(img[50, 150]) == (200, 200, 200)  # untouched pixels unchanged


def test_signed_map_positive_is_amber(snap: Snapshot, tmp_path: Path) -> None:
    eff = [_eff(snap.items[1], 3.0, 3.0)]
    out = render_signed_effect_map(snap, eff, None, tmp_path / "pos.png", legend=False)
    px = np.asarray(Image.open(out).convert("RGB")).astype(int)[20, 80]
    assert px[0] > px[2]


def test_signed_map_absolute_scale(snap: Snapshot, tmp_path: Path) -> None:
    """A -4 nat item looks the same whatever else is on the page (no page-max normalization)."""
    a, b, note, _ = snap.items
    alone = [_eff(note, -4.0, -4.0)]
    with_big = alone + [_eff(a, -20.0, -20.0)]
    p1 = render_signed_effect_map(snap, alone, None, tmp_path / "1.png", legend=False, cap_nats=8)
    p2 = render_signed_effect_map(snap, with_big, None, tmp_path / "2.png", legend=False, cap_nats=8)
    i1 = np.asarray(Image.open(p1).convert("RGB")).astype(int)
    i2 = np.asarray(Image.open(p2).convert("RGB")).astype(int)
    assert tuple(i1[80, 50]) == tuple(i2[80, 50])
    # saturation: -20 and -8 paint the same colour
    p3 = render_signed_effect_map(snap, [_eff(a, -8.0, -8.0)], None, tmp_path / "3.png", legend=False)
    i3 = np.asarray(Image.open(p3).convert("RGB")).astype(int)
    assert tuple(i2[20, 30]) == tuple(i3[20, 30])
    assert tuple(i1[80, 50]) != (200, 200, 200)


def test_signed_map_threshold_without_signal(snap: Snapshot, tmp_path: Path) -> None:
    eff = [_eff(snap.items[2], -0.9, -0.9), _eff(snap.items[1], -1.5, -1.5)]
    out = render_signed_effect_map(snap, eff, None, tmp_path / "t.png", legend=False, threshold_nats=1.0)
    img = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert tuple(img[80, 50]) == (200, 200, 200)  # |-0.9| <= 1 nat: uncolored
    assert tuple(img[20, 80]) != (200, 200, 200)


def test_signed_map_mean_over_baselines(snap: Snapshot, tmp_path: Path) -> None:
    eff = [_eff(snap.items[2], -3.0, 1.0)]  # mean -1.0 -> not above 1 nat
    out = render_signed_effect_map(snap, eff, None, tmp_path / "m.png", legend=False, threshold_nats=1.0)
    assert tuple(np.asarray(Image.open(out).convert("RGB")).astype(int)[80, 50]) == (200, 200, 200)
    out = render_signed_effect_map(snap, eff, "blank", tmp_path / "b.png", legend=False, threshold_nats=1.0)
    px = np.asarray(Image.open(out).convert("RGB")).astype(int)[80, 50]
    assert px[2] > px[0]  # blank baseline alone (-3) is shown, blue


def test_signed_map_legend_strip(snap: Snapshot, effects: list[ItemEffect], tmp_path: Path) -> None:
    out = render_signed_effect_map(snap, effects, None, tmp_path / "l.png", choice_label="Monthly", k=5)
    img = Image.open(out)
    assert img.size[0] == W and img.size[1] > H  # strip appended below; page pixels keep coordinates
    strip = np.asarray(img.convert("RGB")).astype(int)[H:]
    assert (strip.sum(axis=2) < 300).any()  # text drawn
    blue = (strip[..., 2] - strip[..., 0] > 60).any()
    amber = (strip[..., 0] - strip[..., 2] > 60).any()
    assert blue and amber  # the colour bar shows both hues
