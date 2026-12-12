"""analyze.py on synthetic visitors: does it find a real effect, refuse to find one in
noise, stay inconclusive at small n, and refuse tampered predictions?"""

from __future__ import annotations

import json
import random

from adtest import analyze
from adtest.tests.helpers import event, follows_model, make_prereg, random_dwell


def _run(pred, events):
    return analyze.analyze(pred, events)


def test_model_following_visitors_match(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(1)
    evs = [event(v, follows_model(v, rng), rng=rng) for v in "ab" for _ in range(40)]
    res = _run(pred, evs)
    assert res["flow"]["included"] == {"a": 40, "b": 40}
    assert res["H1_primary"]["verdict"] == "matched"
    assert res["H1_primary"]["estimate"] > 0.7
    # here gaze order (hero, packs, middle, footer) differs from position order, and visitors follow gaze
    assert res["H1b_beats_position"]["verdict"] == "matched"
    assert any("more time on the sections Foveacast predicted" in c for c in res["claims"])


def test_noise_is_not_called_a_match(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(2)
    evs = [event(v, random_dwell(rng), rng=rng) for v in "ab" for _ in range(60)]
    res = _run(pred, evs)
    assert not res["H1_primary"]["verdict"].startswith("matched")


def test_small_n_is_inconclusive_even_with_a_perfect_pattern(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(3)
    evs = [event(v, follows_model(v, rng, noise=0.0), rng=rng) for v in "ab" for _ in range(8)]
    res = _run(pred, evs)
    assert res["H1_primary"]["estimate"] > 0.9
    assert res["H1_primary"]["verdict"].startswith("inconclusive (n=16 below")
    assert res["H4_hero_shop_click"]["verdict"].startswith("inconclusive")
    assert any("No conclusion" in c for c in res["claims"])


def test_ab_proportion_effect_detected_at_large_n(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(4)
    n = pred["predictions"]["a_vs_b"]["hero_shop_click"]["min_n_per_arm"]
    evs = ([event("a", follows_model("a", rng), hero_click=int(rng.random() < 0.05), rng=rng) for _ in range(n)]
           + [event("b", follows_model("b", rng), hero_click=int(rng.random() < 0.25), rng=rng) for _ in range(n)])
    res = _run(pred, evs)
    assert res["H4_hero_shop_click"]["verdict"] == "matched"
    assert res["H4_hero_shop_click"]["fisher_p"] < 0.01
    assert res["H6_add_to_cart"]["verdict"].startswith("descriptive")


def test_effect_the_gaze_model_did_not_predict_is_reported_against_it(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    assert pred["predictions"]["a_vs_b"]["hero_shop_click"]["model_backs_direction"] is True
    pred["predictions"]["a_vs_b"]["hero_shop_click"]["model_backs_direction"] = False
    rng = random.Random(8)
    n = pred["predictions"]["a_vs_b"]["hero_shop_click"]["min_n_per_arm"]
    evs = ([event("a", [1, 1, 1, 1], hero_click=int(rng.random() < 0.05), rng=rng) for _ in range(n)]
           + [event("b", [1, 1, 1, 1], hero_click=int(rng.random() < 0.3), rng=rng) for _ in range(n)])
    res = _run(pred, evs)
    assert res["H4_hero_shop_click"]["verdict"] == "matched"
    assert any("counts against its call-to-action prediction" in c for c in res["claims"])


def test_reversed_effect_is_contradicted(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(5)
    n = pred["predictions"]["a_vs_b"]["hero_shop_click"]["min_n_per_arm"]
    evs = ([event("a", [1, 1, 1, 1], hero_click=int(rng.random() < 0.3), rng=rng) for _ in range(n)]
           + [event("b", [1, 1, 1, 1], hero_click=int(rng.random() < 0.02), rng=rng) for _ in range(n)])
    assert _run(pred, evs)["H4_hero_shop_click"]["verdict"] == "contradicted"


def test_inclusion_rules(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(6)
    good = event("a", [5, 1, 3, 0], rng=rng)
    later_snapshot = {**good, "seq": 9, "band_ms": [9, 1, 3, 0]}
    second_page_view = event("a", [0, 0, 0, 9], vid=good["vid"], iat=good["iat"] + 100, rng=rng)
    evs = [good, later_snapshot, second_page_view,
           event("b", [1, 2, 3, 4], forced=True, rng=rng),
           event("b", [1, 2, 3, 4], build="ffffffffffffffff", rng=rng),
           event("b", [1, 2, 3, 4], received="2026-12-12T20:59:59Z", rng=rng),   # before the prereg
           event("b", [1, 2, 3, 4], iat=0, rng=rng),                              # page served before prereg
           event("b", [1, 2, 3, 4], anchors_found=7, rng=rng),
           event("b", [1, 2, 3, 4], active_ms=500, rng=rng)]                      # bounce: kept, no dwell
    groups, flow = analyze.visitors(evs, pred)
    assert flow["forced"] == 1 and flow["wrong_build"] == 1 and flow["before_prereg"] == 2
    assert flow["sections_not_found"] == 1
    assert [ev["band_ms"] for ev in groups["a"]] == [[9, 1, 3, 0]]  # last snapshot of the first page view
    assert len(groups["b"]) == 1
    res = _run(pred, evs)
    assert res["flow"]["bounced_under_min_active"] == {"a": 0, "b": 1}


def test_cli_refuses_tampered_predictions(tmp_path, capsys):
    pred, out, sha = make_prereg(tmp_path)
    events = tmp_path / "events.jsonl"
    rng = random.Random(7)
    events.write_text("\n".join(json.dumps(event("a", follows_model("a", rng), rng=rng)) for _ in range(5)) + "\nnot json\n")
    args = ["--predictions", str(out), "--events", str(events), "--site", str(tmp_path / "site"),
            "--out", str(tmp_path / "analysis")]
    assert analyze.main(args + ["--expect-sha256", sha]) == 0
    rep = json.loads((tmp_path / "analysis.json").read_text())
    assert rep["flow"]["unparseable_lines"] == 1
    assert rep["integrity"]["matches_posted_hash"]
    # a silent edit to the predictions after posting the hash
    d = json.loads(out.read_text())
    d["predictions"]["primary_window"] = "1s"
    out.write_text(json.dumps(d, indent=2, sort_keys=True) + "\n")
    assert analyze.main(args + ["--expect-sha256", sha]) == 2
    assert "REFUSED" in capsys.readouterr().err


def test_code_and_scan_changes_are_flagged(tmp_path):
    pred, out, sha = make_prereg(tmp_path)
    pred["inputs"]["code_sha256"]["stats.py"] = "0" * 64
    (tmp_path / "scans" / "a" / "scan_result.json").write_text("{}")
    rep = analyze.integrity(pred, out.read_bytes(), sha, tmp_path / "site")
    assert any("adtest/stats.py" in d for d in rep["deviations"])
    assert any("scan_a" in d for d in rep["deviations"])


def test_interim_is_labelled(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    res = analyze.analyze(pred, [], interim=True)
    assert res["claims"][0].startswith("INTERIM")
    assert res["H1_primary"]["n"] == 0 and res["H1_primary"]["verdict"].startswith("inconclusive")
    md = analyze.to_markdown(res, {"matches_posted_hash": True, "deviations": [], "predictions_sha256": "x"})
    assert "H1 gaze 7s (primary)" in md
