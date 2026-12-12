"""Synthetic scans, predictions and visitor events for the adtest unit tests."""

from __future__ import annotations

import hashlib
import json
import random
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from adtest.predict import build_predictions, write

UNITS = [{"name": "hero", "sel": "section.hero", "scan_name": None},
         {"name": "middle", "sel": "#middle", "scan_name": "middle"},
         {"name": "packs", "sel": "#packs", "scan_name": "packs"},
         {"name": "footer", "sel": "footer", "scan_name": None}]
AUX = [{"name": "hero_shop_kits", "sel": "a.shop"}]
FIRST_STEP = [{"name": n, "sel": s} for n, s in (("pack_color", ".card select.color"),
                                                 ("pack_quantity", ".card input.qty"),
                                                 ("add_to_cart", ".card button"), ("hero_shop_kits", "a.shop"),
                                                 ("compare_table", "table"))]
HOVER = [{"name": "hero_shop_kits", "sel": "a.shop"}, {"name": "add_to_cart_1", "sel": ".card button"}]
SPEC = {"url": "https://example.whop.site/", "routes": [],
        "variants": {"a": {"name": "current", "edits": []},
                     "b": {"name": "fix", "why": "test", "edits": [{"find": "x", "replace": "y", "count": 1}]}},
        "tracker": {"units": UNITS, "cta": {"sel": ".card button", "text": "Add to cart", "labels": ["one"]},
                    "checkout": {"sel": "a.co"}, "aux": AUX,
                    "first_step": FIRST_STEP, "hover": HOVER}}
# gaze 7s means per unit, the order a visitor's time should follow if the model is right
GAZE_7S = {"a": [0.30, 0.10, 0.20, 0.05], "b": [0.35, 0.08, 0.22, 0.04]}


def make_scan(variant: str, tribe_real: bool = False) -> dict:
    tops = [100, 700, 1100, 1900]
    heights = [600, 400, 800, 200]
    names = ["Section 0", "middle", "packs", "Section 4"]
    sections = [{"idx": 0, "name": "wrapper", "bbox": {"x": 0, "y": 100, "w": 1280, "h": 2000}}]
    for i, (t, h, n) in enumerate(zip(tops, heights, names)):
        sections.append({"idx": i + 1, "name": n, "bbox": {"x": 0, "y": t, "w": 1280, "h": h}})
    # two side-by-side cards inside packs: must not become bands
    sections += [{"idx": 5, "name": "card 1", "bbox": {"x": 100, "y": 1200, "w": 400, "h": 500}},
                 {"idx": 6, "name": "card 2", "bbox": {"x": 600, "y": 1200, "w": 400, "h": 500}}]
    g = GAZE_7S[variant]
    gaze = []
    for i in range(len(sections)):
        unit = i - 1 if 1 <= i <= 4 else None
        m7 = g[unit] if unit is not None else 0.01
        gaze.append({"section_idx": i, "windows": {
            w: {"mean": m7 * f, "peak": 1.0, "cta_mean": 0.0, "gaze_hits_cta": variant == "b" and i == 1}
            for w, f in (("1s", 0.5), ("3s", 0.8), ("7s", 1.0))}})
    means = {str(i): {"attention": 0.1 * i, "engagement": -0.1 * i, "reward": 0.0, "decision": 0.2}
             for i in range(1, 5)}
    return {"meta": {"url": f"http://127.0.0.1:8765/?v={variant}", "timestamp": "2026-12-12T20:00:00+00:00",
                     "tribe_real": tribe_real},
            "capture": {"sections": sections, "elements": [], "scroll_log": [{"timestamp_ms": 0, "scroll_y": 1400}]},
            "gaze": {"sections": gaze},
            "brain": {"section_means": means, "timeseries": {}},
            "scroll": {"sections": []}, "scores": {}}


def make_prereg(tmp: Path, tribe_real: bool = False, now: datetime | None = None) -> tuple[dict, Path, str]:
    """Scans, spec, a fake site build and PREREGISTRATION.md in tmp; returns (pred, path, sha)."""
    for v in ("a", "b"):
        (tmp / "scans" / v).mkdir(parents=True, exist_ok=True)
        (tmp / "scans" / v / "scan_result.json").write_text(json.dumps(make_scan(v, tribe_real)))
        for name in ("screenshot.png", "fullpage_overlay_3s.png"):
            Image.new("RGB", (1280, 2200), (240, 240, 240)).save(tmp / "scans" / v / name)
    (tmp / "spec.json").write_text(json.dumps(SPEC))
    site = tmp / "site"
    (site / "a").mkdir(parents=True, exist_ok=True)
    page = b"<!DOCTYPE html><p>a</p>"
    (site / "a" / "index.html").write_bytes(page)
    (site / "manifest.json").write_text(json.dumps({"build_id": "0123456789abcdef",
                                                    "files": {"a/index.html": hashlib.sha256(page).hexdigest()}}))
    (tmp / "PREREGISTRATION.md").write_text("# prereg\n")
    pred = build_predictions(tmp / "scans" / "a" / "scan_result.json", tmp / "scans" / "b" / "scan_result.json",
                             tmp / "spec.json", site, tmp / "PREREGISTRATION.md",
                             now=now or datetime(2026, 12, 12, 21, 0, 0, tzinfo=timezone.utc))
    out = tmp / "prereg" / "predictions.json"
    sha = write(pred, out)
    return pred, out, sha


T0 = int(datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc).timestamp())


def event(variant: str, band_ms: list[int], *, vid: str | None = None, pv: str | None = None, seq: int = 3,
          active_ms: int = 20000, hero_click: int = 0, cta: list[int] | None = None, forced: bool = False,
          build: str = "0123456789abcdef", iat: int = T0, received: str = "2026-12-13T12:05:00Z",
          vw: int = 1280, anchors_found: int = 15, fs_ms: int = -1, fs_kind: int = -1, fs_mask: int = 0,
          fi_ms: int = 1500, rng: random.Random | None = None) -> dict:
    if fs_ms >= 0 and fs_kind < 0:
        fs_kind = 2
    if fs_kind >= 0 and not fs_mask:
        fs_mask = 1 << fs_kind
    rng = rng or random.Random()
    return {"v": 1, "vid": vid or f"{rng.getrandbits(128):032x}", "pv": pv or f"{rng.getrandbits(64):016x}",
            "variant": variant, "forced": forced, "iat": iat, "build": build, "seq": seq,
            "t_ms": max(active_ms, 1), "active_ms": active_ms, "max_y": 2000, "doc_h": 2100, "vw": vw, "vh": 800,
            "band_ms": band_ms, "anchors_found": anchors_found, "cta": cta or [], "cta_first_ms": -1,
            "cta_band": -1, "checkout": 0, "aux": [hero_click], "final": True, "received": received,
            "fs_ms": fs_ms, "fs_kind": fs_kind, "fs_mask": fs_mask, "fi_ms": fi_ms,
            "order": [i for i, x in enumerate(band_ms) if x >= 1000], "exit_band": 0}


def follows_model(variant: str, rng: random.Random, noise: float = 0.15) -> list[int]:
    """Time per unit roughly proportional to predicted 7s gaze, with noise."""
    return [max(0, int(20000 * g * (1 + rng.gauss(0, noise)))) for g in GAZE_7S[variant]]


def random_dwell(rng: random.Random) -> list[int]:
    return [rng.randint(0, 8000) for _ in UNITS]
