import inspect
import json
from pathlib import Path

from PIL import Image

from ui import report_lib as rl

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "glowup"
URL = "https://x.whop.site/"


def _f(fid, side, claim, source="bench", did=None, title="t", runs=None, **ev):
    ev = {**ev, **({"detection_id": did} if did else {}), **({"runs": runs} if runs else {})}
    return {"finding_id": fid, "side": side, "issue": "other", "title": title, "detail": "", "severity": "warning",
            "claim": claim, "source": source, "anchor": {"page_url": URL}, "evidence": ev,
            "summary": f"{title} summary"}


def _report():
    """Findings of every kind; suggestions referring to them."""
    fs = [_f("h:gaze", "human", "prediction", "foveacast", "foveacast.banner_blindness", "Banner blindness"),
          _f("h:d1", "human", "heuristic", "d1_rule", "d1_rule.pricing_confusion", "Pricing confusion"),
          _f("h:wide", "human", "heuristic", "d1_rule", "d1_rule.typography_readability", "Excessive Line Length"),
          _f("h:tribe", "human", "prediction", "tribe", "tribe.emotional_flatline", "Emotional Flatline",
             metric="engagement_mean=0.01σ"),
          _f("a:run", "agent", "behavior", runs=4, title="AI shoppers picked another plan"),
          _f("a:edit", "agent", "intervention", "brain", title="Removing a line changed the choice")]
    sugg = [{"suggestion_id": "s0", "title": "Plans are hard to tell apart", "affects": ["human", "agent"],
             "priority": 70, "finding_ids": ["h:gaze", "h:d1", "a:run", "a:edit"]},
            {"suggestion_id": "s1", "title": "Excessive Line Length", "affects": ["human"], "priority": 20,
             "finding_ids": ["h:wide"]},
            {"suggestion_id": "s2", "title": "Emotional Flatline", "affects": ["human"], "priority": 60,
             "finding_ids": ["h:tribe"]},
            {"suggestion_id": "s3", "title": "Mixed", "affects": ["human", "agent"], "priority": 50,
             "finding_ids": ["h:tribe", "a:run"]},
            {"suggestion_id": "s4", "title": "Emotional Flatline", "affects": ["human"], "priority": 10,
             "finding_ids": ["gone"], "why": {"human": ["Price Pain Response"]}},
            {"suggestion_id": "s5", "title": "No ids", "affects": ["human", "agent"], "priority": 90,
             "finding_ids": [], "why": {"human": ["invented"]}},
            {"suggestion_id": "s6", "title": "Excessive Line Length", "affects": ["human"], "priority": 40,
             "finding_ids": ["h:wide", "h:gaze"]}]
    return {"page_url": URL, "suggestions": sugg, "findings": fs}


def test_load_glowup_fixture():
    p = rl.load_page(FIX)
    assert p.agent and p.url == "https://glowup-fitness.whop.site/"
    assert p.screenshot and p.screenshot.name == "screenshot.png"
    assert len(p.heatmaps) == 1 and p.human["capture"]["sections"] and rl.tribe_real(p.human)


def test_no_sample_data_anywhere():
    assert not list(FIX.parent.rglob("*sample*"))
    assert "sample" not in inspect.signature(rl.load_page).parameters
    assert not hasattr(rl.PageInputs, "suggestions_are_sample")


def test_missing_files_are_fine(tmp_path):
    p = rl.load_page(tmp_path)
    assert p.human is None and p.agent is None and p.suggestions is None and p.screenshot is None
    assert rl.agent_summary(None)["runs"] == 0 and rl.runs_table(None) == []
    assert not hasattr(rl, "human_score")


def test_tribe_real_only_when_scan_says_so():
    assert rl.tribe_real({"meta": {"tribe_real": True}})
    for h in (None, {}, {"meta": None}, {"meta": {"tribe_real": False}}, {"meta": {"tribe_real": "yes"}}):
        assert not rl.tribe_real(h)


def test_clean_report_without_real_tribe():
    rep = rl.clean_report(_report(), tribe_real=False)
    ids = [f["finding_id"] for f in rep["findings"]]
    assert "h:tribe" not in ids and "h:wide" not in ids  # TRIBE (synthetic) and LOW_SIGNAL dropped
    by_id = {s["suggestion_id"]: s for s in rep["suggestions"]}
    assert set(by_id) == {"s0", "s3", "s6"}  # s1, s2 had nothing left; s4, s5 can't be checked against findings
    assert by_id["s6"]["title"] == "Banner blindness" and by_id["s6"]["finding_ids"] == ["h:gaze"]
    assert by_id["s3"]["affects"] == ["agent"] and by_id["s3"]["finding_ids"] == ["a:run"]
    assert "flatline" not in json.dumps(rep).lower()


def test_clean_report_with_real_tribe_rewords_it():
    rep = rl.clean_report(_report(), tribe_real=True)
    [t] = [f for f in rep["findings"] if f["finding_id"] == "h:tribe"]
    assert t["title"].startswith("Predicted activity: ") and "visual cortex" in t["title"]
    s2 = next(s for s in rep["suggestions"] if s["suggestion_id"] == "s2")
    assert s2["title"] == t["title"]
    shown = " ".join(str(x.get(k, "")) for x in rep["findings"] + rep["suggestions"]
                     for k in ("title", "detail", "summary")).lower()  # ids in `evidence` are never shown
    assert "flatline" not in shown and "excessive line length" not in shown
    assert rl.clean_report(None, tribe_real=True) is None


def test_tribe_fixes_are_to_test_info_and_ranked_last():
    rep = _report()
    rep["findings"][3]["fix"] = "Put reviews, guarantees or refund terms next to the buy button."  # h:tribe
    for s in rep["suggestions"]:
        s["severity"] = "critical" if s["suggestion_id"] in ("s2", "s3") else "warning"
        s["fix"] = rep["findings"][3]["fix"] if s["suggestion_id"] in ("s2", "s3") else "x"
    s3 = next(s for s in rep["suggestions"] if s["suggestion_id"] == "s3")
    s3["issue"] = "cta_unclear"
    clean = rl.clean_report(rep, tribe_real=True)
    by_id = {s["suggestion_id"]: s for s in clean["suggestions"]}
    [t] = [f for f in clean["findings"] if f["finding_id"] == "h:tribe"]
    assert t["fix"] == "To test: Put reviews, guarantees or refund terms next to the buy button."
    s2 = by_id["s2"]  # TRIBE only
    assert s2["to_test"] and s2["severity"] == "info" and s2["priority"] <= 10
    assert s2["fix"] == "To test: Put reviews, guarantees or refund terms next to the buy button."
    s3 = by_id["s3"]  # TRIBE + an agent run: the fix, sides and severity come from the run
    assert not s3["to_test"] and s3["affects"] == ["agent"] and s3["severity"] == "warning"
    assert not s3["fix"].startswith("To test") and "reviews" not in s3["fix"]
    ranked = rl.sorted_suggestions(clean)
    assert ranked[-1]["suggestion_id"] == "s2" and not any(s.get("to_test") for s in ranked[:-1])
    assert rl.clean_report(rl.clean_report(rep, tribe_real=True), tribe_real=True)["suggestions"] == clean["suggestions"]
    assert not any(s.get("to_test") for s in rl.clean_report(rep, tribe_real=False)["suggestions"])


def test_tribe_series_only_when_real():
    human = {"meta": {"tribe_real": False, "tribe_stimulus": "video only"},
             "brain": {"timeseries": {"attention": [0.1, 0.2], "engagement": [0.0, 1.0], "reward": [1, 2],
                                      "decision": [3, 4], "timestamps": [5.0, 6.0]}}}
    assert rl.tribe_series(human) is None
    human["meta"]["tribe_real"] = True
    s = rl.tribe_series(human)
    assert s["seconds"] == [5.0, 6.0] and "visual cortex (V1-V4, MT)" in s and len(s) == 5
    assert not [k for k in s if k in ("attention", "engagement", "reward", "decision")]
    assert rl.tribe_stimulus(human) == "video only" and rl.tribe_series({"meta": {"tribe_real": True}}) is None


def test_shared_suggestions():
    rep = rl.clean_report(_report(), tribe_real=False)
    assert [s["suggestion_id"] for s in rl.shared_suggestions(rep["suggestions"])] == ["s0"]
    assert rl.shared_suggestions([{"affects": ["human"]}, {"affects": ["agent"]}]) == []


def test_human_sections_have_no_weak_marking():
    human = {"capture": {"sections": [{"idx": 0, "name": "hero", "bbox": {"x": 0, "y": 0, "w": 10, "h": 10}}]},
             "scores": {"human_score": 22.5, "per_section": [{"section_idx": 0, "is_weak": True}]}}
    assert {b["color"] for b in rl.human_section_boxes(human)} == {rl.BLUE}


def test_heatmaps_found_by_name(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "fullpage_overlay_0-2s.png")
    assert [label for label, _ in rl.find_heatmaps(tmp_path, {})] == ["window 0-2s"]


def test_draw_boxes_scales_page_px_to_image():
    img = Image.new("RGB", (200, 200), "white")  # a 2x screenshot of a 100px-wide page
    out = rl.draw_boxes(img, [{"bbox": {"x": 10, "y": 10, "w": 20, "h": 20}, "color": rl.RED}],
                        page_width=100, width=1)
    assert out.getpixel((20, 20)) == rl.RED and out.getpixel((60, 60)) == rl.RED  # corners at 2x
    assert out.getpixel((40, 40)) == (255, 255, 255)  # inside stays clear
    assert img.getpixel((20, 20)) == (255, 255, 255)  # original untouched


def test_draw_boxes_skips_empty():
    img = Image.new("RGB", (10, 10), "white")
    out = rl.draw_boxes(img, [{"bbox": None}, {"bbox": {"x": 1, "y": 1, "w": 0, "h": 5}}], page_width=10)
    assert out.tobytes() == img.tobytes()


def test_click_colors():
    assert rl.click_color({"n_on_successful_runs": 2, "n_on_failed_runs": 0}) == rl.GREEN
    assert rl.click_color({"n_on_successful_runs": 0, "n_on_failed_runs": 1}) == rl.RED
    assert rl.click_color({"n_on_successful_runs": 1, "n_on_failed_runs": 1}) == rl.AMBER


def test_wording_by_claim():
    assert rl.claim_phrase("prediction") == "predicted"
    assert rl.claim_phrase("behavior", 10) == "observed in 10 runs"
    assert rl.claim_phrase("intervention") == "tested by editing the page"
    assert rl.claim_phrase("heuristic") == "page structure check"


def test_evidence_by_side_uses_findings_claims():
    rep = _report()
    ev = rl.evidence_by_side(rep["suggestions"][0], rep["findings"])
    assert list(ev) == ["human", "agent"]
    assert ev["human"][0].startswith("Predicted: ") and ev["human"][1].startswith("Page structure check: ")
    assert ev["agent"][0].startswith("Observed in 4 runs: ")
    assert ev["agent"][1].startswith("Tested by editing the page: ")
    # without findings, fall back to the suggestion's own `why`
    assert rl.evidence_by_side(rep["suggestions"][4], []) == {"human": ["Price Pain Response"]}


def test_affects_and_verified():
    assert rl.affects_label(["human", "agent"]) == "Both"
    assert rl.affects_label(["agent"]) == "AI shoppers" and rl.affects_label(["human"]) == "Humans"
    v = rl.verified_line({"metric": "wrong-plan rate", "before": 0.6, "after": 0.1, "control": 0.6, "n": 10})
    assert v == "wrong-plan rate: 60% before, 10% after the fix, 60% with a same-size control edit (10 runs each)"
    assert "SAMPLE" not in rl.badges({"affects": ["human"], "severity": "info", "priority": 1})


def test_header_numbers_and_runs_table():
    p = rl.load_page(FIX)
    a = rl.agent_summary(p.agent)
    assert (a["succeeded"], a["runs"]) == (8, 8) and a["agent_score"] == 88.4
    rows = rl.runs_table(p.agent)
    assert {r["Channel"] for r in rows} == {"Browser", "MCP"} and len(rows) == 4
    assert rl.sorted_suggestions(p.suggestions)[0]["title"]


def test_mcp_url():
    assert rl.mcp_url("https://glowup-fitness.whop.site/") == \
        "https://legibleperi.netlify.app/mcp/glowup-fitness.whop.site"


def test_null_blocks_are_fine(tmp_path):
    (tmp_path / "agent_scan_result.json").write_text(json.dumps(
        {"meta": None, "capture": None, "runs": None, "clicks": None, "scores": None, "brain": None}))
    (tmp_path / "scan_result.json").write_text(json.dumps({"meta": None, "capture": {"sections": None}}))
    p = rl.load_page(tmp_path)
    assert p.url == "" and rl.agent_summary(p.agent)["runs"] == 0 and rl.click_boxes(p.agent) == []
    assert rl.brain_boxes(p.agent) == [] and rl.runs_table(p.agent) == []
    assert rl.human_section_boxes(p.human) == [] and not rl.tribe_real(p.human)
