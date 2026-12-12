"""bench.recapture, offline: a real designforge-pro/team transcript whose
run.json predates the navigate-is-a-decision rule; Modal is mocked."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from bench import browser, recapture
from bench.harness import parse_stream
from bench.schema import RunResult
from bench.tasks import load_tasks

FIXTURE = Path(__file__).parent / "fixtures" / "browser_designforge_team_navigate.jsonl"
SITE = "https://designforge-pro.whop.site/"


def old_run(tmp_path: Path) -> Path:
    """A run dir as the old bench.browser wrote it: no decision, no snapshot."""
    out = tmp_path / "r0"
    out.mkdir()
    shutil.copy(FIXTURE, out / "stream.jsonl")
    agent = parse_stream(FIXTURE.read_text().splitlines())
    steps, metas = browser.build_steps(browser.calls_from_run(agent))
    for s in steps:
        s.clicked_text = ""
    for m in metas:
        m.decision, m.aria_ref, m.context = False, "", []
    task = {t.task_id: t for t in load_tasks()}["designforge-pro/team"]
    res = RunResult(task_id=task.task_id, channel="browser", model="m", repeat=0, success=True,
                    final_answer=agent.final_text, checkout="https://whop.com/designforge-pro-2627/team-bd",
                    turns=len(steps), steps=steps, shortest_turns=3)
    return browser.save_run(res, task, metas, out)


def fake_capture(calls):
    def capture(jobs, snap_dir):
        calls.append(jobs)
        snap_dir.mkdir(parents=True, exist_ok=True)
        got = {}
        for url, sid in jobs:
            (snap_dir / f"{sid}.json").write_text(json.dumps({"url": url, "items": []}))
            got[sid] = str(snap_dir / f"{sid}.json")
        return got
    return capture


def test_dry_run_lists_the_navigate_decision_and_writes_nothing(tmp_path):
    path = old_run(tmp_path)
    before = path.read_text()
    s = recapture.recapture_run(path, None)
    assert [(d["n"], d["tool"], d["clicked_text"], d["capture"]) for d in s["decisions"]] == [
        (6, "browser_navigate", "Get Team", True)]
    assert path.read_text() == before and not (path.parent / "snapshots").exists()


def test_recapture_writes_snapshot_run_and_metas(tmp_path):
    path = old_run(tmp_path)
    calls = []
    s = recapture.recapture_run(path, fake_capture(calls))
    assert calls == [[(SITE, "step06")]] and s["captured"] == 1
    run = json.loads(path.read_text())
    assert run["steps"][5]["clicked_text"] == "Get Team"
    assert run["steps"][5]["snapshot"] == str(path.parent / "snapshots" / "step06.json")
    assert run["success"] is True and run["friction"] == 2.0  # grade untouched (6 turns / 3)
    metas = json.loads((path.parent / "browser_steps.json").read_text())
    assert metas[5]["decision"] and metas[5]["aria_ref"] == "e2060" and "$499 per year" in metas[5]["context"]

    # second pass: nothing left to capture; --force re-captures
    calls.clear()
    assert recapture.recapture_run(path, fake_capture(calls))["captured"] == 0 and calls == []
    assert recapture.recapture_run(path, fake_capture(calls), force=True)["captured"] == 1


def test_tool_mismatch_is_refused(tmp_path):
    path = old_run(tmp_path)
    run = json.loads(path.read_text())
    run["steps"].pop()
    path.write_text(json.dumps(run))
    with pytest.raises(SystemExit, match="do not match"):
        recapture.recapture_run(path, None)


def test_cli_dry_run_never_touches_modal(tmp_path, capsys, monkeypatch):
    path = old_run(tmp_path)
    monkeypatch.setattr(recapture, "modal_capture", lambda: pytest.fail("modal used in a dry run"))
    recapture.main(["--run", str(path), "--dry-run"])
    out = capsys.readouterr().out
    assert "step 6 browser_navigate 'Get Team' [e2060]" in out and "to capture" in out
