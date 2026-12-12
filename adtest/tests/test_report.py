"""The report page: sessions mapped onto the scan screenshot, heatmaps, replays bundled."""

from __future__ import annotations

import gzip
import json
import random
from pathlib import Path

import pytest

from adtest import analyze, report
from adtest.tests.helpers import event, follows_model, make_prereg


def _data(out: Path) -> dict:
    js = (out / "data.js").read_text()
    return json.loads(js[len("window.REPORT="):-2])


def test_report_maps_traces_bundles_replays_and_refuses_foreign_folders(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(1)
    ev_a = event("a", follows_model("a", rng), fs_ms=4000, rng=rng)
    ev_b = event("b", follows_model("b", rng), rng=rng)
    build = pred["inputs"]["site_build_id"]
    # the visitor's page is twice as tall as the scan's: their y=1400 (middle of "packs", 1100..1900 in
    # the scan, 2200..3800 for them) must land at scan y 1100 + (1400*2-2200)/2 = 1400
    vunits = [[200, 1400], [1400, 2200], [2200, 3800], [3800, 4200]]
    trace = {"kind": "trace", "pv": ev_a["pv"], "build": build, "forced": False, "seq": 0, "vw": 1280, "vh": 800,
             "units": vunits, "m": [100, 640, 2800, 50, 0, 100], "s": [0, 2200], "c": [[400, 640, 2800, 2, 0,
                                                                                         "mouse", "Clip Set > select:Color"]],
             "h": [[120, 380, 1]], "vis": []}
    rr_dir = tmp_path / "data" / "rr"
    (rr_dir / ev_a["pv"]).mkdir(parents=True)
    rr_events = [{"type": 4, "timestamp": 1, "data": {"href": "https://x.modal.run/_a/?utm_source=fb"}},
                 {"type": 2, "timestamp": 2, "data": {"node": {"textContent": "</script><b>"}}}]
    (rr_dir / ev_a["pv"] / "0000.json.gz").write_bytes(gzip.compress(json.dumps(rr_events).encode()))
    events = [ev_a, ev_b, trace, {"kind": "rr", "pv": ev_a["pv"], "build": build, "forced": False, "seq": 0}]
    res = analyze.analyze(pred, events)
    groups, _ = analyze.visitors(events, pred)
    out = tmp_path / "report"
    page = report.build(pred, events, groups, res, rr_dir=rr_dir, site_dir=tmp_path / "site", out=out)
    assert page.exists() and (out / "lib" / "rrweb-player-2.4.0.min.js").exists()
    assert (out / "img" / "a_screenshot.png").exists() and (out / "img" / "b_predicted_3s.png").exists()
    d = _data(out)
    s = next(x for x in d["sessions"] if x["pv"] == ev_a["pv"])
    assert s["first_step"] == "add_to_cart" and s["rr"] is True
    assert s["pointer"][0] == [100, 640, 1400]
    assert s["pointer"][1] == [150, 640, 1450]                 # deltas decoded
    assert s["clicks"][0][:3] == [400, 640, 1400] and s["clicks"][0][4] == "pack_color"
    assert s["hovers"] == [[120, 380, "add_to_cart_1"]]
    assert s["scroll"][0][1] == 1100                         # top of their screen = top of packs
    assert d["heat"]["a"] and not d["heat"]["b"]
    assert {r["unit"] for r in d["sections"]["a"]} == {"hero", "middle", "packs", "footer"}
    rr_js = (out / "rr" / f"{ev_a['pv']}.js").read_text()
    assert "</script>" not in rr_js and not (out / "rr" / f"{ev_b['pv']}.js").exists()
    # rebuilding over our own folder works; over anything else it refuses
    report.build(pred, events, groups, res, rr_dir=rr_dir, site_dir=tmp_path / "site", out=out)
    other = tmp_path / "not_a_report"
    other.mkdir()
    (other / "keep.txt").write_text("x")
    with pytest.raises(SystemExit):
        report.build(pred, events, groups, res, rr_dir=rr_dir, site_dir=tmp_path / "site", out=other)
    assert (other / "keep.txt").exists()
