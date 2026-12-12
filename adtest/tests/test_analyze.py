"""analyze.py on synthetic visitors: does it find a real effect, refuse to find one in
noise, stay inconclusive at small n, and refuse tampered predictions?"""

from __future__ import annotations

import json
import random
from pathlib import Path

from adtest import analyze
from adtest.tests.helpers import event, follows_model, make_prereg, random_dwell


def _run(pred, events):
    return analyze.analyze(pred, events)


def _stepping(variant, n, rate, rng, **kw):
    return [event(variant, follows_model(variant, rng), fs_ms=rng.randint(2000, 30000) if rng.random() < rate else -1,
                  rng=rng, **kw) for _ in range(n)]


def test_model_following_visitors_match(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(1)
    evs = [event(v, follows_model(v, rng), rng=rng) for v in "ab" for _ in range(40)]
    res = _run(pred, evs)
    assert res["flow"]["included"] == {"a": 40, "b": 40}
    assert res["S2_dwell_follows_gaze"]["verdict"] == "matched"
    assert res["S2_dwell_follows_gaze"]["estimate"] > 0.7
    # here gaze order (hero, packs, middle, footer) differs from position order, and visitors follow gaze
    assert res["S2b_gaze_beats_position"]["estimate"] > 0
    assert res["S2b_gaze_beats_position"]["verdict"] == analyze.EXPLORATORY
    assert any("got more time on screen" in c and "not gaze" in c for c in res["claims"])


def test_noise_is_not_called_a_match(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(2)
    evs = [event(v, random_dwell(rng), fs_ms=rng.choice([-1, 5000]), rng=rng) for v in "ab" for _ in range(60)]
    res = _run(pred, evs)
    assert not res["S2_dwell_follows_gaze"]["verdict"].startswith("matched")
    assert not res["P1_first_step"]["verdict"].startswith("matched")


def test_small_n_is_inconclusive_even_with_a_perfect_pattern(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(3)
    evs = ([event("a", follows_model("a", rng, noise=0.0), rng=rng) for _ in range(8)]
           + [event("b", follows_model("b", rng, noise=0.0), fs_ms=3000, rng=rng) for _ in range(8)])
    res = _run(pred, evs)
    assert res["S2_dwell_follows_gaze"]["estimate"] > 0.9
    assert res["S2_dwell_follows_gaze"]["verdict"].startswith("inconclusive (n=16 below")
    assert res["P1_first_step"]["b"] == "8/8"
    assert res["P1_first_step"]["verdict"].startswith("inconclusive")
    assert res["S1_time_to_first_step"]["verdict"].startswith("inconclusive")
    assert any("No conclusion on whether B gets more first steps" in c for c in res["claims"])


def test_first_step_effect_detected_at_the_pre_registered_n(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(4)
    n = pred["predictions"]["a_vs_b"]["first_step"]["min_n_per_arm"]
    evs = _stepping("a", n, 0.08, rng) + _stepping("b", n, 0.30, rng)
    res = _run(pred, evs)
    assert res["P1_first_step"]["verdict"] == "matched"
    assert res["P1_first_step"]["fisher_p"] < 0.01
    assert res["S1_time_to_first_step"]["verdict"] == "matched"
    assert res["S1_time_to_first_step"]["p_b_sooner"] > 0.5
    assert res["S3_add_to_cart"]["verdict"].startswith("inconclusive")  # far below its min n
    assert any(c.startswith("More visitors took a first step") for c in res["claims"])


def test_effect_the_gaze_model_did_not_predict_is_credited_to_the_fix(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    pred["predictions"]["a_vs_b"]["first_step"]["model_backs_direction"] = False
    rng = random.Random(8)
    n = pred["predictions"]["a_vs_b"]["first_step"]["min_n_per_arm"]
    res = _run(pred, _stepping("a", n, 0.05, rng) + _stepping("b", n, 0.35, rng))
    assert res["P1_first_step"]["verdict"] == "matched"
    assert any("supports the fix, not the gaze model" in c for c in res["claims"])


def test_reversed_effect_is_contradicted(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(5)
    n = pred["predictions"]["a_vs_b"]["first_step"]["min_n_per_arm"]
    res = _run(pred, _stepping("a", n, 0.35, rng) + _stepping("b", n, 0.03, rng))
    assert res["P1_first_step"]["verdict"] == "contradicted"
    assert res["S1_time_to_first_step"]["verdict"] == "contradicted"


def test_time_to_first_step_rewards_speed_not_only_rate(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(11)
    n = pred["predictions"]["a_vs_b"]["time_to_first_step"]["min_n_per_arm"]
    evs = ([event("a", [1, 1, 1, 1], fs_ms=rng.randint(20000, 40000), rng=rng) for _ in range(n)]
           + [event("b", [1, 1, 1, 1], fs_ms=rng.randint(2000, 8000), rng=rng) for _ in range(n)])
    res = _run(pred, evs)
    assert res["P1_first_step"]["diff_b_minus_a"] == 0
    s1 = res["S1_time_to_first_step"]
    assert s1["p_b_sooner"] == 1.0 and s1["verdict"] == "matched"
    assert s1["median_ms_among_steppers"]["b"] < s1["median_ms_among_steppers"]["a"]


def test_funnel_and_session_analytics(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(12)
    a1 = event("a", [5000, 0, 0, 0], fi_ms=-1, rng=rng)                                   # bounced at the top
    a2 = event("a", [3000, 0, 4000, 0], fs_ms=4000, fs_kind=0, rng=rng)                    # color, no cart
    b1 = event("b", [3000, 0, 4000, 0], fs_ms=3000, fs_kind=3, fs_mask=(1 << 3) | (1 << 2),
               cta=[1], rng=rng)                                                           # hero link then cart
    b2 = event("b", [2000, 0, 1500, 0], fs_ms=9000, fs_kind=4, rng=rng)                    # compare table only
    build = pred["inputs"]["site_build_id"]
    side = [
        {"kind": "meta", "pv": a2["pv"], "build": build, "forced": False, "device": "desktop", "os": "macos",
         "browser": "safari", "bot_ua": False, "returning": True, "click_id": True, "ref_host": "l.facebook.com",
         "utm": {"source": "fb", "medium": "paid", "campaign": "c", "content": None, "term": None},
         "nav": [120, 600, 900]},
        {"kind": "meta", "pv": b1["pv"], "build": build, "forced": False, "device": "mobile", "os": "ios",
         "browser": "safari", "bot_ua": True, "returning": False, "click_id": False, "ref_host": None,
         "utm": {"source": None, "medium": None, "campaign": None, "content": None, "term": None},
         "nav": [80, -1, -1]},
        {"kind": "trace", "pv": b1["pv"], "build": build, "forced": False, "seq": 0, "units": [], "m": [], "s": [],
         "c": [[1000, 10, 10, -1, -1, "mouse", "section"], [1200, 12, 11, -1, -1, "mouse", "section"],
               [1500, 11, 12, -1, -1, "mouse", "section"], [3000, 600, 300, 0, 3, "mouse", "a:Shop kits"]],
         "h": [[2400, 3100, 0]], "vis": [[5000, 0]]},
        {"kind": "rr", "pv": b1["pv"], "build": build, "forced": False, "seq": 0},
    ]
    res = _run(pred, [a1, a2, b1, b2, *side])
    assert res["flow"]["included"] == {"a": 2, "b": 2}
    f = res["funnel"]
    assert f["stages"] == ["landed", "packs_on_screen_1s", "touched_a_pack", "add_to_cart"]
    assert [r["k"] for r in f["a"]] == [2, 1, 1, 0]
    assert [r["k"] for r in f["b"]] == [2, 2, 1, 1]
    an = res["analytics"]
    assert an["a"]["bounced_no_interaction"] == 1 and an["a"]["returning"] == 1
    assert an["a"]["utm_source"] == [("fb", 1)] and an["a"]["ad_click_id_present"] == 1
    assert an["b"]["automated_user_agent"] == 1
    assert an["b"]["visitors_with_rage_clicks"] == 1 and an["b"]["visitors_with_dead_clicks"] == 1
    assert an["b"]["hover_before_click_ms_median"] == 600
    assert an["b"]["visitors_with_replay"] == 1
    assert dict(an["b"]["first_step_kind"]) == {"hero_shop_kits": 1, "compare_table": 1}
    assert res["sensitivity"]["P1_without_automated_user_agents"]["b"] == "1/1"
    md = analyze.to_markdown(res, {"matches_posted_hash": True, "deviations": [], "predictions_sha256": "x"})
    assert "## Funnel (exploratory)" in md and "| touched_a_pack | 1/2" in md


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
            "--out", str(tmp_path / "analysis"), "--no-witness", "--report", ""]
    assert analyze.main(args + ["--expect-sha256", sha]) == 3  # offline is a deviation: refused by default
    assert analyze.main(args + ["--expect-sha256", sha, "--allow-deviation"]) == 0
    rep = json.loads((tmp_path / "analysis.json").read_text())
    assert rep["claims"][0].startswith("NOT AS PRE-REGISTERED")
    assert rep["flow"]["unparseable_lines"] == 1
    assert rep["integrity"]["matches_posted_hash"]
    assert "public witness not checked (--no-witness)" in rep["integrity"]["deviations"]
    assert analyze.main(args) == 2  # offline needs the posted hash
    # a silent edit to the predictions after posting the hash
    d = json.loads(out.read_text())
    d["predictions"]["primary_window"] = "1s"
    out.write_text(json.dumps(d, indent=2, sort_keys=True) + "\n")
    assert analyze.main(args + ["--expect-sha256", sha]) == 2
    assert "REFUSED" in capsys.readouterr().err


def test_witness_on_github_is_required_and_sets_the_start(tmp_path, monkeypatch, capsys):
    pred, out, sha = make_prereg(tmp_path)
    rng = random.Random(9)
    early = event("a", follows_model("a", rng), received="2026-12-13T09:00:00Z", rng=rng)
    late = event("b", follows_model("b", rng), received="2026-12-13T12:05:00Z", rng=rng)
    events = tmp_path / "events.jsonl"
    events.write_text(json.dumps(early) + "\n" + json.dumps(late) + "\n")
    args = ["--predictions", str(out), "--events", str(events), "--site", str(tmp_path / "site"),
            "--out", str(tmp_path / "analysis"), "--report", str(tmp_path / "report")]
    monkeypatch.setattr(analyze, "gh_comments", lambda repo, issue: [
        {"body": "unrelated", "created_at": "2026-12-12T00:00:00Z", "updated_at": "2026-12-12T00:00:00Z"}])
    assert analyze.main(args) == 2
    assert "never posted" in capsys.readouterr().err
    monkeypatch.setattr(analyze, "gh_comments", lambda repo, issue: [
        {"body": f"[krish-agent] adtest prereg sha256 {sha}", "created_at": "2026-12-13T10:00:00Z",
         "updated_at": "2026-12-13T10:00:00Z", "html_url": "u", "user": {"login": "k"}}])
    assert analyze.main(args) == 0
    rep = json.loads((tmp_path / "analysis.json").read_text())
    assert rep["integrity"]["witness"]["created_at"] == "2026-12-13T10:00:00Z"
    # traffic before the public witness doesn't count, even if after the file's own timestamp
    assert rep["flow"]["before_prereg"] == 1 and rep["flow"]["included"] == {"a": 0, "b": 1}
    assert (tmp_path / "report" / "index.html").exists()


def test_code_and_scan_changes_are_flagged(tmp_path):
    pred, out, sha = make_prereg(tmp_path)
    pred["inputs"]["code_sha256"]["stats.py"] = "0" * 64
    (tmp_path / "scans" / "a" / "scan_result.json").write_text("{}")
    rep = analyze.integrity(pred, out.read_bytes(), sha, tmp_path / "site")
    assert any("adtest/stats.py" in d for d in rep["deviations"])
    assert any("scan_a" in d for d in rep["deviations"])


def test_missing_or_changed_spec_prereg_and_scans_are_deviations(tmp_path):
    pred, out, sha = make_prereg(tmp_path)
    assert analyze.integrity(pred, out.read_bytes(), sha, tmp_path / "site")["deviations"] == []
    Path(pred["inputs"]["spec_path"]).write_text("{}")
    Path(pred["inputs"]["preregistration_md_path"]).unlink()
    Path(pred["inputs"]["scan_b"]["path"]).unlink()
    devs = analyze.integrity(pred, out.read_bytes(), sha, tmp_path / "site")["deviations"]
    assert any(d.startswith("spec changed") for d in devs)
    assert any(d.startswith("PREREGISTRATION.md missing") for d in devs)
    assert any(d.startswith("scan_b missing") for d in devs)
    assert any("site build missing" in d for d in analyze.integrity(pred, out.read_bytes(), sha, None)["deviations"])


def test_only_primary_and_secondaries_get_verdicts(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(3)
    evs = [event(v, follows_model(v, rng), rng=rng) for v in "ab" for _ in range(40)]
    res = _run(pred, evs)
    assert res["P1_first_step"]["ci_level"] == 0.95
    for k in ("S1_time_to_first_step", "S2_dwell_follows_gaze", "S3_add_to_cart"):
        assert abs(res[k]["ci_level"] - (1 - 0.05 / 3)) < 1e-6
    for r in [res["S2b_gaze_beats_position"], *res["S2c_per_variant"].values(), *res["S2d_other_windows"].values(),
              *res["sensitivity"].values(), res["E1_hero_link_clicks"], res["E2_packs_reached"],
              *res["first_step_by_kind"].values()]:
        assert r["verdict"] == analyze.EXPLORATORY


def test_busy_ip_sensitivity_drops_heavy_sources(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(4)
    evs = [event(v, follows_model(v, rng), rng=rng) for v in "ab" for _ in range(10)]
    for ev in evs:
        ev["ip_loads_10min"] = 0
    for ev in evs[:3]:
        ev["ip_loads_10min"] = 50
    evs[3]["ip_loads_10min"] = None  # unknown (collector restarted): not counted as quiet
    res = _run(pred, evs)
    assert sum(res["flow"]["busy_ip_page_views"].values()) == 3
    assert sum(res["flow"]["unknown_ip_count_page_views"].values()) == 1
    assert res["sensitivity"]["S2_without_busy_ips"]["n"] == res["S2_dwell_follows_gaze"]["n"] - 4


def test_deviations_label_every_verdict(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    rng = random.Random(5)
    evs = [event(v, follows_model(v, rng), rng=rng) for v in "ab" for _ in range(40)]
    res = analyze.analyze(pred, evs, deviations=["spec changed"])
    assert res["S2_dwell_follows_gaze"]["verdict"] == "NOT AS PRE-REGISTERED: matched"
    assert res["P1_first_step"]["verdict"].startswith("NOT AS PRE-REGISTERED: ")
    assert all(r["verdict"].startswith("NOT AS") for r in res["S2d_other_windows"].values())
    assert res["claims"][0].startswith("NOT AS PRE-REGISTERED")
    assert all(c.startswith("NOT AS PRE-REGISTERED") for c in res["claims"])


def test_edited_site_file_is_a_deviation_even_with_the_manifest_intact(tmp_path):
    pred, out, sha = make_prereg(tmp_path)
    site = tmp_path / "site"
    target = next(p for p in sorted(site.rglob("*")) if p.is_file() and p.name != "manifest.json")
    target.write_bytes(target.read_bytes() + b"<!-- edited -->")
    devs = analyze.integrity(pred, out.read_bytes(), sha, site)["deviations"]
    assert any(d.startswith("site files differ from the manifest") for d in devs)


def test_interim_is_labelled(tmp_path):
    pred, *_ = make_prereg(tmp_path)
    res = analyze.analyze(pred, [], interim=True)
    assert res["claims"][0].startswith("INTERIM")
    assert res["P1_first_step"]["a"] == "0/0" and res["P1_first_step"]["verdict"].startswith("inconclusive")
    assert res["S2_dwell_follows_gaze"]["n"] == 0
    md = analyze.to_markdown(res, {"matches_posted_hash": True, "deviations": [], "predictions_sha256": "x"})
    assert "P1 first step (primary)" in md and "S2 gaze 7s (secondary)" in md
