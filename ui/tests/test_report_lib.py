import json
from pathlib import Path

from PIL import Image

from ui import report_lib as rl

FIX = Path(__file__).resolve().parents[1] / "fixtures" / "glowup"


def test_load_glowup_fixture():
    p = rl.load_page(FIX)
    assert p.agent and p.url == "https://glowup-fitness.whop.site/"
    assert p.screenshot and p.screenshot.name == "screenshot.png"
    assert not p.suggestions_are_sample  # real suggestions.json has one suggestion
    assert p.heatmaps == [] and (p.human is None or p.human.get("capture"))


def test_sample_is_used_only_when_no_real_suggestions(tmp_path):
    (tmp_path / "agent_scan_result.json").write_text(json.dumps({"meta": {"url": "https://x.whop.site/"}}))
    (tmp_path / "suggestions.json").write_text(json.dumps({"page_url": "https://x.whop.site/", "suggestions": []}))
    (tmp_path / "suggestions.sample.json").write_text(json.dumps({"suggestions": [{"title": "s", "priority": 1}]}))
    p = rl.load_page(tmp_path)
    assert p.suggestions_are_sample and p.suggestions["suggestions"][0]["title"] == "s"
    assert not rl.load_page(tmp_path, sample=False).suggestions_are_sample


def test_missing_files_are_fine(tmp_path):
    p = rl.load_page(tmp_path)
    assert p.human is None and p.agent is None and p.suggestions is None and p.screenshot is None
    assert rl.agent_summary(None)["runs"] == 0 and rl.human_score(None) is None and rl.runs_table(None) == []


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
    rep = json.loads((FIX / "suggestions.sample.json").read_text())
    ev = rl.evidence_by_side(rep["suggestions"][0], rep["findings"])
    assert list(ev) == ["human", "agent"]
    assert ev["human"][0].startswith("Predicted: ") and ev["human"][1].startswith("Page structure check: ")
    assert ev["agent"][0].startswith("Observed in 10 runs: ")
    assert ev["agent"][1].startswith("Tested by editing the page: ")
    # without findings, fall back to the suggestion's own `why`
    assert rl.evidence_by_side(rep["suggestions"][1], []) == {"human": rep["suggestions"][1]["why"]["human"]}


def test_affects_and_verified():
    assert rl.affects_label(["human", "agent"]) == "Both"
    assert rl.affects_label(["agent"]) == "AI shoppers" and rl.affects_label(["human"]) == "Humans"
    v = rl.verified_line({"metric": "wrong-plan rate", "before": 0.6, "after": 0.1, "control": 0.6, "n": 10})
    assert v == "wrong-plan rate: 60% before, 10% after the fix, 60% with a same-size control edit (10 runs each)"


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
    p = rl.load_page(tmp_path)
    assert p.url == "" and rl.agent_summary(p.agent)["runs"] == 0 and rl.click_boxes(p.agent) == []
    assert rl.brain_boxes(p.agent) == [] and rl.runs_table(p.agent) == []
