import json

from bench.scan_result import build_agent_scan_result, load_runs, main

URL = "https://glowup-fitness.whop.site/"
SNAP = {
    "snapshot_id": "glow", "url": URL, "screenshot_path": "s.png", "page_size": [1280, 2200],
    "sections": [{"idx": 0, "name": "header", "bbox": [0, 0, 1280, 80], "parent": None},
                 {"idx": 7, "name": "starter", "bbox": [120, 1400, 500, 420], "parent": 6},
                 {"idx": 8, "name": "premium", "bbox": [660, 1400, 500, 420], "parent": 6}],
    "items": [
        {"ref": "el:0", "kind": "element", "role": "link", "text": "GlowUp Fitness", "bbox": [104, 26, 138, 28],
         "section_idx": 0, "clickable": True},
        {"ref": "text:7:0", "kind": "text", "role": "text", "text": "Starter Plan", "bbox": [145, 1420, 300, 30],
         "section_idx": 7, "clickable": False},
        {"ref": "el:3", "kind": "element", "role": "button", "text": "Buy Now", "bbox": [145, 1746, 442, 56],
         "section_idx": 7, "clickable": True},
        {"ref": "text:8:0", "kind": "text", "role": "text", "text": "Premium Transformation",
         "bbox": [690, 1420, 300, 30], "section_idx": 8, "clickable": False},
        {"ref": "el:4", "kind": "element", "role": "button", "text": "Buy Now", "bbox": [692, 1747, 444, 56],
         "section_idx": 8, "clickable": True},
    ],
}
HUMAN = {"meta": {"url": URL}, "capture": {"sections": [
    {"idx": 0, "name": "Nav", "tag": "nav", "bbox": {"x": 0, "y": 0, "w": 1280, "h": 82}},
    {"idx": 3, "name": "Programs", "tag": "section", "bbox": {"x": 0, "y": 1300, "w": 1280, "h": 600}},
    {"idx": 4, "name": "Starter card", "tag": "div", "bbox": {"x": 118, "y": 1398, "w": 504, "h": 424}},
]}}


def _run(tmp, task, repeat, dest, success=True, failure="", channel="browser", turns=3):
    snap_path = tmp / f"{task.replace('/', '_')}_{channel}_{repeat}.json"
    snap_path.write_text(json.dumps(SNAP))
    steps = [{"n": 1, "tool": "browser_navigate", "args": {"url": URL}, "url": URL},
             {"n": 3, "tool": "browser_navigate", "args": {"url": dest}, "url": dest + "/",
              "clicked_text": "Buy Now", "snapshot": str(snap_path)}] if channel == "browser" else []
    return {"task_id": task, "channel": channel, "model": "sonnet", "repeat": repeat, "success": success,
            "failure": failure, "turns": turns, "shortest_turns": 3, "steps": steps, "checkout": dest,
            "input_tokens": 100, "output_tokens": 10, "cost_usd": 0.01, "seconds": 2.5,
            "first_wrong_step": 1 if failure == "wrong_plan" else None}


TASK_URLS = {"glow/cheap": URL, "glow/prog": URL, "other/x": "https://other.whop.site/"}


def test_clicks_land_on_the_right_identical_button_via_destination_url(tmp_path):
    runs = [_run(tmp_path, "glow/cheap", 0, "https://whop.com/glowup-fitness-319b/starter-plan-cb-baf1"),
            _run(tmp_path, "glow/prog", 0, "https://whop.com/glowup-fitness-319b/premium-transformation-x1"),
            _run(tmp_path, "glow/cheap", 1, "https://whop.com/glowup-fitness-319b/premium-transformation-x1",
                 success=False, failure="wrong_plan")]
    res = build_agent_scan_result(runs, URL, task_urls=TASK_URLS)
    by_ref = {c["ref"]: c for c in res["clicks"]}
    assert by_ref["el:3"]["n_clicks"] == 1 and by_ref["el:3"]["n_on_successful_runs"] == 1
    assert by_ref["el:4"]["n_clicks"] == 2 and by_ref["el:4"]["n_first_wrong_click"] == 1
    assert by_ref["el:4"]["bbox"] == {"x": 692, "y": 1747, "w": 444, "h": 56}


def test_runs_filtered_to_page_and_playbook_fields(tmp_path):
    runs = [_run(tmp_path, "glow/cheap", 0, "https://whop.com/g/starter-plan"),
            _run(tmp_path, "glow/cheap", 1, "", channel="mcp", turns=6),
            _run(tmp_path, "other/x", 0, "", channel="mcp")]
    res = build_agent_scan_result(runs, URL, task_urls=TASK_URLS)
    assert [r["task_id"] for r in res["runs"]] == ["glow/cheap", "glow/cheap"]
    mcp = next(r for r in res["runs"] if r["channel"] == "mcp")
    assert mcp["efficiency"] == 0.5 and mcp["total_tokens"] == 110 and mcp["total_wall_ms"] == 2500
    assert res["meta"]["side"] == "agent" and res["meta"]["n_runs_acting_on_page"] == 1
    sc = res["scores"]
    assert sc["agent_score_from"] == "mcp:sonnet"  # playbook: MCP channel, best model
    assert sc["agent_score"] == round((0.7 * 1 + 0.3 * 0.5) * 100, 1)


def test_matches_up_with_the_human_scan(tmp_path):
    runs = [_run(tmp_path, "glow/cheap", 0, "https://whop.com/g/starter-plan-cb")]
    res = build_agent_scan_result(runs, URL, task_urls=TASK_URLS, human_scan=HUMAN)
    secs = {s["idx"]: s["human_section_idx"] for s in res["capture"]["sections"]}
    assert secs == {0: 0, 7: 4, 8: 3}  # smallest human section holding the center
    assert res["match"]["agent_section_to_human"] == {"0": 0, "7": 4}
    assert res["match"]["unmatched_agent_sections"] == [8]
    [click] = res["clicks"]
    assert click["ref"] == "el:3" and click["human_section_idx"] == 4
    assert res["meta"]["human_scan_url"] == URL
    per = {p["section_idx"]: p for p in res["scores"]["per_section"]}
    assert per[7]["n_clicks"] == 1 and per[7]["human_section_idx"] == 4


def test_brain_block_and_shape_mirrors_human_keys(tmp_path):
    brain = {"snapshot_id": "glow", "model": "Qwen2.5-32B", "task": "cheapest", "choice": "C",
             "elements": [{"ref": "text:7:0", "kind": "text", "section_idx": 7, "bbox": [145, 1420, 300, 30],
                           "delta_margin": {"blank": 2.0, "placeholder": 1.0}, "own_label": False, "rank": 1,
                           "signal": True, "std_err": 0.2}],
             "hero": None}
    res = build_agent_scan_result([_run(tmp_path, "glow/cheap", 0, "https://whop.com/g/starter-plan")], URL,
                                  task_urls=TASK_URLS, brain=brain, brain_snapshot=SNAP, human_scan=HUMAN)
    assert set(res) == {"meta", "capture", "runs", "clicks", "brain", "scores", "match"}
    assert res["brain"]["elements"][0]["bbox"] == {"x": 145, "y": 1420, "w": 300, "h": 30}
    assert res["brain"]["elements"][0]["human_section_idx"] == 4
    per = {p["section_idx"]: p for p in res["scores"]["per_section"]}
    assert per[7]["brain_effect_nats"] == 1.5
    json.dumps(res)  # serializable


def test_cli_reads_bench_dir(tmp_path):
    run_dir = tmp_path / "bench" / "glowup-fitness__cheapest-program" / "browser" / "sonnet" / "r0"
    run_dir.mkdir(parents=True)
    r = _run(tmp_path, "glowup-fitness/cheapest-program", 0, "https://whop.com/g/starter-plan-cb")
    (run_dir / "run.json").write_text(json.dumps(r))
    assert len(load_runs(tmp_path / "bench")) == 1
    out = tmp_path / "agent_scan.json"
    main(["--bench-dir", str(tmp_path / "bench"), "--page", URL, "--out", str(out)])
    d = json.loads(out.read_text())
    assert d["runs"][0]["task_id"] == "glowup-fitness/cheapest-program" and d["clicks"][0]["ref"] == "el:3"


def test_null_bboxes_and_layout_shift_still_pick_the_right_button(tmp_path):
    shifted = json.loads(json.dumps(SNAP))
    for it in shifted["items"]:
        if it["bbox"]:
            it["bbox"] = [it["bbox"][0], it["bbox"][1] + 900, it["bbox"][2], it["bbox"][3]]  # run saw a taller page
    canon = json.loads(json.dumps(SNAP))
    canon["items"].append({"ref": "el:9", "kind": "element", "role": "link", "text": "x", "bbox": None,
                           "section_idx": None, "clickable": True})
    r = _run(tmp_path, "glow/prog", 0, "https://whop.com/g/premium-transformation-x1")
    r["steps"][1]["snapshot"] = str(tmp_path / "shifted.json")
    (tmp_path / "shifted.json").write_text(json.dumps(shifted))
    res = build_agent_scan_result([r], URL, task_urls=TASK_URLS, brain_snapshot=canon)
    assert [c["ref"] for c in res["clicks"]] == ["el:4"]  # Premium's button, not the first "Buy Now"


def test_section_match_is_one_to_one(tmp_path):
    human = {"meta": {"url": URL}, "capture": {"sections": [
        {"idx": 1, "name": "Starter", "bbox": {"x": 120, "y": 1400, "w": 500, "h": 420}}]}}
    snap = json.loads(json.dumps(SNAP))
    snap["sections"].append({"idx": 9, "name": "starter-inner", "bbox": [125, 1405, 490, 410], "parent": 7})
    res = build_agent_scan_result([], URL, task_urls=TASK_URLS, brain_snapshot=snap, human_scan=human)
    assert list(res["match"]["agent_section_to_human"].values()) == [1]
