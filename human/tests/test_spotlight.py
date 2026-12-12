"""Tests for the gaze replay data and the report page builder (no model, no browser)."""

from __future__ import annotations

import json

import numpy as np
from PIL import Image

from human.capture.models import BoundingBox, InteractiveElement, SectionCrop
from human.visualization.report_page import build_report_html
from human.visualization.spotlight import (
    VIEW_H,
    VIEW_W,
    fixations,
    landing_html,
    seen_maps,
)


def _predict(image, window):
    """Fake Foveacast: one hot spot that moves right as the window grows."""
    heat = np.zeros((240, 320), np.float32)
    x = {"1s": 40, "3s": 160, "7s": 280}[window]
    heat[100:140, x - 20:x + 20] = 1.0
    return heat


def _crop(tmp_path, bbox):
    path = tmp_path / "crop.png"
    Image.new("RGB", (320, 240)).save(path)
    return SectionCrop(crop_path=path, section_idx=0, original_bbox=bbox, scale_x=1, scale_y=1)


def test_maps_are_cumulative_and_stay_inside_the_section(tmp_path):
    crop = _crop(tmp_path, BoundingBox(x=400, y=100, width=640, height=240))
    maps = seen_maps([crop], _predict)

    assert (maps["3s"] >= maps["1s"]).all() and (maps["7s"] >= maps["3s"]).all()
    assert maps["1s"].max() > 0.9
    outside = maps["7s"].copy()
    outside[50:170, 200:520] = 0  # the section, in half-resolution map pixels
    assert outside.max() == 0


def test_sections_below_the_first_screen_are_ignored(tmp_path):
    crop = _crop(tmp_path, BoundingBox(x=0, y=VIEW_H + 50, width=VIEW_W, height=400))
    assert seen_maps([crop], _predict)["7s"].max() == 0


def test_scan_path_follows_the_windows_in_order(tmp_path):
    crop = _crop(tmp_path, BoundingBox(x=0, y=0, width=VIEW_W, height=VIEW_H))
    path = fixations(seen_maps([crop], _predict))

    assert [t for t, _, _ in path] == sorted(t for t, _, _ in path)
    xs = [x for _, x, _ in path]
    assert xs[0] < VIEW_W / 3 and xs[-1] > VIEW_W * 2 / 3  # left spot first, right spot last
    assert all(0 <= x < VIEW_W and 0 <= y < VIEW_H for _, x, y in path)


def test_report_page_is_filled_in_and_cannot_be_broken_by_page_text(tmp_path):
    shot = tmp_path / "shot.png"
    Image.new("RGB", (VIEW_W, 2000), "white").save(shot)
    crop = _crop(tmp_path, BoundingBox(x=0, y=0, width=VIEW_W, height=VIEW_H))
    button = InteractiveElement(
        tag="button", text="Join </script><b>now", href=None,
        bbox=BoundingBox(x=1000, y=300, width=80, height=40), section_idx=0, conversion_score=5,
    )
    scan = {"meta": {"url": "https://whop.com/tjr/"}, "capture": {"elements": [{"text": button.text}]}}

    page = build_report_html(scan, shot, [crop], [button], _predict)

    assert "__DATA__" not in page
    assert page.count("</script>") == 1  # page text cannot close the script the data sits in
    data = json.loads(page.split("const D = ", 1)[1].split(";  // filled in", 1)[0])
    assert data["cta"]["label"] == "Join </script><b>now" and data["cta"]["section"] == 0
    assert set(data["masks"]) == {"1s", "3s", "7s"} and set(data["thumbs"]["0"]) == {"1s", "3s", "7s"}
    assert data["seen"][-1][0] == 7 and data["scan"] == scan
    assert "Legible" in landing_html()
