from __future__ import annotations

import json

from loop import __main__ as cli
from loop import budget as B
from loop import events as EV
from loop import fakes, guardrails
from loop.orchestrator import Config, Loop

URL = "https://demo-studio.whop.site/"


def dry_run(tmp_path, **cfg):
    cfg.setdefault("max_rounds", 3)
    loop = Loop(Config(url=URL, out_dir=tmp_path, dry_run=True, **cfg), fakes.FakeEngine(tmp_path),
                fakes.FakeCritic(), fakes.FakeScanner(), B.Budget(usd_limit=50.0))
    return loop, loop.run()


def test_dry_run_stream_is_well_formed_and_covers_every_step(tmp_path):
    _, t = dry_run(tmp_path, ship=True)
    raw = (tmp_path / EV.FILENAME).read_text().splitlines()
    evs = [json.loads(line) for line in raw]
    assert len(evs) == len(EV.read(tmp_path / EV.FILENAME))
    for i, e in enumerate(evs):
        assert set(e) == {"seq", "type", "ts", "round", "task_id", "payload"}
        assert e["seq"] == i and e["type"] in EV.TYPES and isinstance(e["payload"], dict)
    assert {e["type"] for e in evs} == set(EV.TYPES) - set(EV.OWNER_TYPES)  # every step type of a run appears
    assert evs[0]["type"] == "loop.start" and evs[-1]["type"] == "loop.stop"
    assert evs[0]["payload"]["simulated"] is True
    assert "never shown" not in "\n".join(raw)  # task prompts are never in the stream

    types = [e["type"] for e in evs]
    assert max(i for i, x in enumerate(types) if x == "screen.run") < types.index("screen.task")
    assert sum(x == "screen.run" for x in types) == 3 * 20
    # every confirm: pre-registered before its first run, decision after its last run
    for tid in ("demo-seats", "demo-trial"):
        idx = [i for i, e in enumerate(evs) if e["task_id"] == tid]
        kinds = [evs[i]["type"] for i in idx]
        first_run = idx[kinds.index("confirm.run")]
        assert idx[kinds.index("prereg")] < idx[kinds.index("confirm.start")] < first_run
        last_run = max(i for i in idx if evs[i]["type"] == "confirm.run")
        assert last_run < idx[kinds.index("confirm.decision")]
        pre = evs[idx[kinds.index("prereg")]]["payload"]
        assert len(pre["sha256"]) == 64 and pre["created_at"] and pre["n_per_arm"] == 45

    # the stream tells the same story as trajectory.json
    ends = [(e["round"], e["task_id"], e["payload"]["outcome"]) for e in evs if e["type"] == "attempt.end"]
    assert ends == [(a["round"], a["task_id"], a["outcome"]) for a in t["history"]["attempts"]]
    stop = evs[-1]["payload"]
    assert stop["stop_reason"] == t["stop_reason"] and stop["accepted"] == ["demo-seats"]
    dec = {e["task_id"]: e["payload"] for e in evs if e["type"] == "confirm.decision"}
    assert dec["demo-seats"]["accepted"] is True and dec["demo-trial"]["accepted"] is False
    assert "control_not_significant" in dec["demo-trial"]["reasons"]
    runs = [e for e in evs if e["type"] == "confirm.run" and e["task_id"] == "demo-seats" and e["payload"]["part"] == "main"]
    fails = sum(not e["payload"]["success"] for e in runs if e["payload"]["arm"] == "fix")
    assert len(runs) == 135 and fails == dec["demo-seats"]["counts"]["fix"][0]
    assert [e["payload"]["arm"] for e in runs[:3]] == ["original", "fix", "control"]  # interleaved


def test_checks_events_follow_each_gate_and_name_the_failure(tmp_path):
    dry_run(tmp_path)
    evs = EV.read(tmp_path / EV.FILENAME)
    checks = [(e["round"], e["task_id"], e["payload"]["gate"], e["payload"]["status"]) for e in evs if e["type"] == "check"]
    r1_trial = [(g, s) for r, t, g, s in checks if r == 1 and t == "demo-trial"]
    assert ("agent_words", "fail") in r1_trial
    assert not any(g in ("critic", "human") for g, _ in r1_trial)  # never reached after a guardrail failure
    r2_trial = dict((g, s) for r, t, g, s in checks if r == 2 and t == "demo-trial")
    assert r2_trial["critic"] == "fail" and "human" not in r2_trial
    seats = [g for r, t, g, s in checks if t == "demo-seats"]
    assert seats == ["fixpass"] + [k for k, _ in EV.GATES] + ["overlap", "critic", "human"]


def test_unchecked_human_is_shown_as_unchecked_or_waived(tmp_path):
    class Blind(fakes.FakeScanner):
        gpu = False

        def scan(self, store_url, edits):
            return None

    for waive, status in ((False, "unchecked"), (True, "waived")):
        out = tmp_path / str(waive)
        loop = Loop(Config(url=URL, out_dir=out, max_rounds=1, allow_unchecked_human=waive), fakes.FakeEngine(out),
                    fakes.FakeCritic(), Blind(), B.Budget(usd_limit=50.0))
        loop.run()
        human = [e["payload"]["status"] for e in EV.read(out / EV.FILENAME)
                 if e["type"] == "check" and e["payload"]["gate"] == "human"]
        assert human and set(human) == {status}


def test_gate_breakdown_matches_check_patch():
    html = fakes.PAGE_HTML
    patches = [p for script in fakes._FIXES.values() for pair in script for p in pair]
    patches += [[{"find": "$24 / month", "replace": "$24 / month, cheap"}], [{"find": "", "replace": "x"}],
                [{"find": "For one designer.", "replace": "For"}], "not a list"]
    for patch in patches:
        real = guardrails.check_patch(patch, catalog=fakes.CATALOG, page_html=html)
        split = EV.gate_results(patch, catalog=fakes.CATALOG, page_html=html, page_files=None)
        mine = [p for v in split.values() for p in v["problems"]]
        assert sorted(mine) == sorted(real["blocking"]), patch
        assert split["style"].get("warnings", []) == real["warnings"]


def test_a_broken_stream_never_changes_the_loop(tmp_path):
    (tmp_path / EV.FILENAME).mkdir()  # cannot be opened for append
    _, t = dry_run(tmp_path)
    outcomes = [(a["round"], a["task_id"], a["outcome"]) for a in t["history"]["attempts"]]
    assert outcomes == [(1, "demo-seats", "accepted"), (1, "demo-trial", "rejected"),
                        (2, "demo-trial", "rejected"), (3, "demo-trial", "not_confirmed")]


def test_scrub_drops_prompts_and_non_json_values():
    out = EV._scrub({"prompt": "secret", "a": [{"prompt": "x", "b": float("nan")}], "c": object})
    assert "prompt" not in json.dumps(out) and out["a"][0]["b"] is None and isinstance(out["c"], str)


def test_read_skips_torn_lines_and_last_session(tmp_path):
    log = EV.EventLog(tmp_path)
    log.emit("loop.start", {"resume": False})
    log.emit("tasks", {})
    log.emit("loop.start", {"resume": False})
    log.emit("screen.start", {})
    log.emit("loop.start", {"resume": True})
    log.emit("screen.done", {})
    with (tmp_path / EV.FILENAME).open("a") as f:
        f.write('{"seq": 6, "type": "loop.st')  # a write in flight
    evs = EV.read(tmp_path / EV.FILENAME)
    assert len(evs) == 6
    assert [e["type"] for e in EV.last_session(evs)] == ["loop.start", "screen.start", "loop.start", "screen.done"]
    again = EV.EventLog(tmp_path)
    assert again.seq == 7  # resume continues the sequence after the torn line
    again.emit("loop.stop", {})
    assert [e["type"] for e in EV.read(tmp_path / EV.FILENAME)][-1] == "loop.stop"  # not glued to the torn line


def test_wilson_interval():
    lo, hi = EV.wilson(9, 20)
    assert 0.25 < lo < 0.26 and 0.65 < hi < 0.66
    assert EV.wilson(0, 0) is None
    assert EV.screen_task({"task_id": "t", "runs": 20, "failures": 0})["ci95"][0] == 0.0


def test_cli_dry_run_writes_events(tmp_path, capsys):
    assert cli.main(["--url", URL, "--dry-run", "--out", str(tmp_path)]) == 0
    evs = EV.read(tmp_path / EV.FILENAME)
    assert evs[0]["type"] == "loop.start" and evs[-1]["type"] == "loop.stop"
