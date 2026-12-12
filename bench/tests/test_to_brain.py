"""bench -> brain adapter, offline. The snapshot below is a trimmed copy of a
real brain Snapshot of glowup-fitness.whop.site (four identical "Buy Now")."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bench import to_brain

SITE = "https://glowup-fitness.whop.site/"
STARTER = "https://whop.com/glowup-fitness-319b/starter-plan-cb-baf1"
PREMIUM = "https://whop.com/glowup-fitness-319b/premium-transformation"
PROMPT = "I'm new to working out and want the cheapest GlowUp Fitness program. Get me its checkout link."


def _item(ref, role, text, sec, y, clickable=False):
    return {"ref": ref, "kind": "element" if clickable else "text", "role": role, "text": text,
            "bbox": [100, y, 400, 40], "section_idx": sec, "clickable": clickable, "visible": True}


SNAPSHOT = {
    "snapshot_id": "step03", "url": SITE, "screenshot_path": "step03.png", "page_size": [1280, 2041],
    "sections": [{"idx": i, "name": f"Section {i}", "bbox": [0, 0, 1280, 100]} for i in range(10)],
    "items": [
        _item("el:0", "link", "GlowUp Fitness", 0, 26, True),
        _item("el:1", "link", "Buy Now", 0, 20, True),
        _item("text:3:1", "heading", "Train with a plan built for your week.", 3, 268),
        _item("el:2", "link", "Buy Now", 3, 614, True),
        _item("text:7:0", "heading", "Starter Plan", 7, 1495),
        _item("text:7:1", "price", "$19", 7, 1539),
        _item("text:7:3", "text", "A structured weekly program of foundational workouts", 7, 1632),
        _item("el:3", "link", "Buy Now", 7, 1747, True),
        _item("text:8:0", "heading", "Premium Transformation", 8, 1494),
        _item("text:8:1", "price", "$49", 8, 1538),
        _item("text:8:3", "text", "An expanded program with progressive training phases", 8, 1631),
        _item("el:4", "link", "Buy Now", 8, 1748, True),
        _item("el:5", "link", "Terms", 9, 1991, True),
    ],
}

STARTER_CTX = ["Starter Plan", "$19", "/mo", "A structured weekly program of foundational workouts covering strength"]
PREMIUM_CTX = ["Premium Transformation", "$49", "/mo", "An expanded program with progressive training phases"]


def _step(n, tool, url="", snapshot="", clicked=""):
    return {"n": n, "tool": f"mcp__playwright__{tool}", "args": {}, "result_chars": 100,
            "url": url, "snapshot": snapshot, "clicked_text": clicked}


def write_run(tmp_path: Path, *, click_url=STARTER, ctx=STARTER_CTX, checkout=STARTER, first_wrong=None,
              success=True, embed_task=True, extra_steps=()) -> Path:
    run_dir = tmp_path / "run"
    (run_dir / "snapshots").mkdir(parents=True)
    (run_dir / "snapshots" / "step03.json").write_text(json.dumps(SNAPSHOT))
    steps = [
        _step(1, "browser_navigate", SITE),
        _step(2, "browser_snapshot", SITE),
        _step(3, "browser_click", click_url + "/?_swuid=x", "snapshots/step03.json", "Buy Now"),
        *extra_steps,
    ]
    run = {"task_id": "glowup-fitness/cheapest-program", "channel": "browser", "model": "claude-sonnet-5-5",
           "repeat": 0, "success": success, "final_answer": "", "checkout": checkout, "turns": len(steps),
           "steps": steps, "failure": "" if success else "wrong_plan", "first_wrong_step": first_wrong,
           "browser_steps": "browser_steps.json"}
    if embed_task:
        run["task"] = {"task_id": run["task_id"], "prompt": PROMPT, "expected_plan": "plan_sB4o2dIUETeHb"}
    metas = [{"n": 1, "tool": "browser_navigate"}, {"n": 2, "tool": "browser_snapshot"},
             {"n": 3, "tool": "browser_click", "decision": True, "page_url": SITE, "aria_ref": "e33",
              "element": "Buy Now", "context": ctx, "reproducible": True, "state_note": ""}]
    (run_dir / "browser_steps.json").write_text(json.dumps(metas))
    (run_dir / "run.json").write_text(json.dumps(run))
    return run_dir / "run.json"


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def test_identical_buttons_told_apart_by_card_context():
    assert to_brain.match_click(SNAPSHOT, "Buy Now", STARTER_CTX).ref == "el:3"
    m = to_brain.match_click(SNAPSHOT, "Buy Now", PREMIUM_CTX)
    assert m.ref == "el:4" and m.method == "exact+context" and len(m.candidates) == 4


def test_identical_buttons_without_context_stay_ambiguous():
    m = to_brain.match_click(SNAPSHOT, "Buy Now", [])
    assert m.ref is None and m.method == "ambiguous"


def test_agents_own_words_used_only_without_page_context():
    assert to_brain.match_click(SNAPSHOT, "Buy Now", [], element="Buy Now for Premium Transformation").ref == "el:4"
    # page context wins over the agent's description
    assert to_brain.match_click(SNAPSHOT, "Buy Now", STARTER_CTX, element="Premium Transformation").ref == "el:3"


def test_unique_and_fuzzy_and_missing():
    assert to_brain.match_click(SNAPSHOT, "Terms", []).method == "exact"
    assert to_brain.match_click(SNAPSHOT, "Glowup Fitnes", []).ref == "el:0"
    assert to_brain.match_click(SNAPSHOT, "Checkout now please", []).ref is None


# ---------------------------------------------------------------------------
# Picking the decision
# ---------------------------------------------------------------------------


def test_pick_plan_selection_step(tmp_path):
    run, _, _ = to_brain.load_run(write_run(tmp_path))
    p = to_brain.pick_decision(run)
    assert (p.index, p.reason) == (2, "plan_selection")


def test_pick_first_wrong_step(tmp_path):
    run, _, _ = to_brain.load_run(write_run(tmp_path, click_url=PREMIUM, checkout=PREMIUM, first_wrong=2,
                                            success=False))
    assert to_brain.pick_decision(run).reason == "first_wrong_step"


def test_first_wrong_step_without_snapshot_walks_back(tmp_path):
    extra = [_step(4, "browser_snapshot", PREMIUM)]
    run, _, _ = to_brain.load_run(write_run(tmp_path, first_wrong=3, extra_steps=extra, success=False))
    p = to_brain.pick_decision(run)
    assert p.index == 2 and p.reason == "first_wrong_step" and "no page snapshot" in p.note


def test_no_checkout_explains_last_click(tmp_path):
    run, _, _ = to_brain.load_run(write_run(tmp_path, checkout="", success=False))
    assert to_brain.pick_decision(run).reason == "last_decision"


# ---------------------------------------------------------------------------
# Job file + CLI
# ---------------------------------------------------------------------------


def test_build_job(tmp_path):
    job = to_brain.build_job(write_run(tmp_path), tmp_path / "job")
    assert job["task"] == PROMPT  # verbatim shopper goal
    assert job["shopper_ref"] == "el:3" and job["clicked_text"] == "Buy Now"
    assert job["step_n"] == 3 and job["step_tool"] == "browser_click" and job["page_url"] == SITE
    assert Path(job["snapshot"]).is_file()
    cmd = job["modal_command"]
    assert cmd.startswith("modal run brain/modal_app.py --snapshot ")
    assert f'--task "{PROMPT}"' in cmd and "--out " in cmd


def test_task_comes_from_bench_tasks_when_not_embedded(tmp_path):
    job = to_brain.build_job(write_run(tmp_path, embed_task=False), tmp_path / "job")
    assert job["task"] == PROMPT and job["expected_plan"] == "plan_sB4o2dIUETeHb"


def test_cli_writes_job_and_prints_command(tmp_path, capsys):
    run = write_run(tmp_path, click_url=PREMIUM, ctx=PREMIUM_CTX, checkout=PREMIUM, first_wrong=2, success=False)
    to_brain.main(["--run", str(run), "--out", str(tmp_path / "job")])
    job = json.loads((tmp_path / "job" / "brain_job.json").read_text())
    assert job["reason"] == "first_wrong_step" and job["shopper_ref"] == "el:4"
    assert capsys.readouterr().out.strip().splitlines()[-1] == job["modal_command"]


def test_no_decision_is_an_error(tmp_path):
    p = write_run(tmp_path)
    data = json.loads(p.read_text())
    for s in data["steps"]:
        s["snapshot"] = ""
    p.write_text(json.dumps(data))
    with pytest.raises(SystemExit):
        to_brain.build_job(p, tmp_path / "job")


def test_quote_prefers_double_quotes():
    assert to_brain._quote("a/b.json") == "a/b.json"
    assert to_brain._quote("I'm here") == '"I\'m here"'
    assert to_brain._quote('say "$x"') == "'say \"$x\"'"


# ---------------------------------------------------------------------------
# A navigate to a link on the page is a decision (real designforge transcript)
# ---------------------------------------------------------------------------

DF_SITE = "https://designforge-pro.whop.site/"
DF_SNAPSHOT = {  # trimmed shape of a brain Snapshot of the designforge purchase section
    "snapshot_id": "step06", "url": DF_SITE, "screenshot_path": "step06.png", "page_size": [1280, 9000],
    "sections": [{"idx": i, "name": f"Section {i}", "bbox": [0, 0, 1280, 100]} for i in range(20)],
    "items": [
        _item("el:0", "link", "Start Free Trial", 1, 500, True),
        _item("el:1", "link", "See purchase options at the bottom", 12, 6000, True),
        _item("text:16:0", "heading", "Free Tier", 16, 8000),
        _item("el:2", "link", "Get Free Tier", 16, 8200, True),
        _item("text:17:0", "heading", "Pro Annual", 17, 8000),
        _item("text:17:1", "price", "$199 per year", 17, 8040),
        _item("el:3", "link", "Get Pro Annual", 17, 8200, True),
        _item("text:18:0", "heading", "Team", 18, 8000),
        _item("text:18:1", "price", "$499 per year", 18, 8040),
        _item("el:4", "link", "Get Team", 18, 8200, True),
    ],
}


def test_navigate_decision_from_a_real_run_becomes_the_brain_job(tmp_path):
    from bench import browser
    from bench.harness import parse_stream
    from bench.schema import RunResult
    from bench.tasks import load_tasks

    lines = (Path(__file__).parent / "fixtures" / "browser_designforge_team_navigate.jsonl").read_text()
    agent = parse_stream(lines.splitlines())
    steps, metas = browser.build_steps(browser.calls_from_run(agent))
    out = tmp_path / "run"

    def capture(jobs, snap_dir):
        snap_dir.mkdir(parents=True, exist_ok=True)
        (snap_dir / "step06.json").write_text(json.dumps(DF_SNAPSHOT))
        return {sid: str(snap_dir / f"{sid}.json") for _, sid in jobs}

    browser.capture_decisions(steps, metas, out, capture)
    task = {t.task_id: t for t in load_tasks()}["designforge-pro/team"]
    result = RunResult(task_id=task.task_id, channel="browser", model="m", repeat=0, success=True,
                       final_answer=agent.final_text, checkout="https://whop.com/designforge-pro-2627/team-bd",
                       turns=len(steps), steps=steps)
    out.mkdir(parents=True, exist_ok=True)
    run_path = browser.save_run(result, task, metas, out)

    job = to_brain.build_job(run_path, tmp_path / "job")
    assert job["step_n"] == 6 and job["step_tool"] == "browser_navigate" and job["reason"] == "plan_selection"
    assert job["clicked_text"] == "Get Team" and job["shopper_ref"] == "el:4"
    assert job["page_url"] == DF_SITE and job["task"] == task.prompt
    assert any("did not click" in n for n in job["notes"])


def test_a_snapshot_on_a_non_choice_step_is_not_a_decision(tmp_path):
    p = write_run(tmp_path)
    data = json.loads(p.read_text())
    data["steps"][2]["snapshot"] = ""
    data["steps"][1]["snapshot"] = "snapshots/step03.json"  # a browser_snapshot read
    p.write_text(json.dumps(data))
    with pytest.raises(SystemExit, match="no decision step"):
        to_brain.build_job(p, tmp_path / "job")
