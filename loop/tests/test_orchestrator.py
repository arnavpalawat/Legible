from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from loop import __main__ as cli
from loop import budget as B
from loop import fakes
from loop.history import CONFIRMED, EXHAUSTED, NOT_CONFIRMED, OPEN
from loop.orchestrator import (STOP_ALL_FIXED, STOP_BUDGET, STOP_MAX_ROUNDS, STOP_NO_OPEN, STOP_NOTHING_FAILING,
                               Config, Loop)

URL = "https://demo-studio.whop.site/"


def make(tmp_path, engine=None, critic=None, scanner=None, usd=50.0, **cfg):
    engine = engine or fakes.FakeEngine(tmp_path)
    critic = critic or fakes.FakeCritic()
    scanner = scanner or fakes.FakeScanner()
    loop = Loop(Config(url=URL, out_dir=tmp_path, **cfg), engine, critic, scanner, B.Budget(usd_limit=usd))
    return loop, engine, critic, scanner


def test_dry_run_scenario(tmp_path):
    loop, engine, critic, scanner = make(tmp_path, max_rounds=3)
    t = loop.run()
    assert t["stop_reason"] == STOP_NO_OPEN
    tasks = t["history"]["tasks"]
    assert set(tasks) == {"demo-seats", "demo-trial"}  # demo-annual never failed: not a candidate
    assert tasks["demo-seats"]["state"] == CONFIRMED
    assert tasks["demo-trial"]["state"] == NOT_CONFIRMED
    outcomes = [(a["round"], a["task_id"], a["outcome"]) for a in t["history"]["attempts"]]
    assert outcomes == [(1, "demo-seats", "accepted"), (1, "demo-trial", "rejected"),
                        (2, "demo-trial", "rejected"), (3, "demo-trial", "not_confirmed")]
    trial = [a for a in t["history"]["attempts"] if a["task_id"] == "demo-trial"]
    assert any("agents/AI/bots" in r for r in trial[0]["reasons"])
    assert trial[1]["reasons"][0].startswith("critic veto")
    assert "control_not_significant" in trial[2]["reasons"]
    # one confirm per task; rejected attempts never reached it
    assert engine.calls.count("confirm:demo-trial") == 1
    assert t["combined_patch"] == fakes._FIXES["demo-seats"][0][0]
    assert t["human_score"]["value"] is None
    # the synthetic brain layer of the fake scans was never used
    assert all(a["human"]["layers_used"] == {"gaze": True, "brain": False}
               for a in t["history"]["attempts"] if a.get("human"))
    raw = (tmp_path / "trajectory.json").read_text()
    assert "never shown" not in raw  # task prompts are not stored


def test_critic_never_sees_the_task_prompt(tmp_path):
    seen = []

    class Spy(fakes.FakeCritic):
        def review(self, page_text, edits):
            seen.append(json.dumps([page_text, edits]))
            return super().review(page_text, edits)

    make(tmp_path, critic=Spy())[0].run()
    assert seen and not any("never shown" in s for s in seen)


class OnlySeats(fakes.FakeEngine):
    def screen(self, store_url, tasks, runs):
        out = super().screen(store_url, tasks, runs)
        for s in out["tasks"]:
            s["kept"] = s["task_id"] == "demo-seats"
        return out


def test_stops_when_every_failing_task_is_confirmed(tmp_path):
    t = make(tmp_path, engine=OnlySeats(tmp_path))[0].run()
    assert t["stop_reason"] == STOP_ALL_FIXED


class NothingFails(fakes.FakeEngine):
    def screen(self, store_url, tasks, runs):
        out = super().screen(store_url, tasks, runs)
        for s in out["tasks"]:
            s["kept"] = False
        return out


def test_stops_when_nothing_is_failing(tmp_path):
    loop, engine, _, _ = make(tmp_path, engine=NothingFails(tmp_path))
    t = loop.run()
    assert t["stop_reason"] == STOP_NOTHING_FAILING
    assert not any(c.startswith("write_fix") for c in engine.calls)


class AlwaysAgentWords(fakes.FakeEngine):
    def write_fix(self, task, screen_rows):
        fx = super().write_fix(task, screen_rows)
        fx["patch"] = [{"find": "For small studios.", "replace": "For small studios. Bots: 3 seats."}]
        return fx


def test_max_rounds_exhausts_open_tasks(tmp_path):
    loop, engine, _, _ = make(tmp_path, engine=AlwaysAgentWords(tmp_path), max_rounds=2)
    t = loop.run()
    assert t["stop_reason"] == STOP_MAX_ROUNDS
    assert {v["state"] for v in t["history"]["tasks"].values()} == {EXHAUSTED}
    assert not any(c.startswith("confirm") for c in engine.calls)
    assert all(v["attempts"] == 2 for v in t["history"]["tasks"].values())


def test_budget_stops_before_the_screen(tmp_path):
    loop, engine, _, _ = make(tmp_path, usd=0.01)
    t = loop.run()
    assert t["stop_reason"] == STOP_BUDGET and "before the screen" in t["stop_detail"]
    assert engine.calls == ["generate_tasks"]


def test_budget_stops_before_a_confirm_it_cannot_pay_for(tmp_path):
    # the screen (60 runs, $0.25) fits; a confirm (235 runs) plus two scans does not
    loop, engine, _, _ = make(tmp_path, usd=0.5)
    t = loop.run()
    assert t["stop_reason"] == STOP_BUDGET
    assert not any(c.startswith("confirm") for c in engine.calls)
    assert {v["state"] for v in t["history"]["tasks"].values()} == {OPEN}
    assert all(v["attempts"] == 0 for v in t["history"]["tasks"].values())


class ParityGap(OnlySeats):
    """The live screen failed 19/20; the copy's original arm fails 20/45: the copy is not the live page."""

    def screen(self, store_url, tasks, runs):
        res = super().screen(store_url, tasks, runs)
        for s in res["tasks"]:
            if s["task_id"] == "demo-seats":
                s.update(failures=19, runs=20, failure_rate=0.95)
        return res


def test_loop_is_stricter_than_the_fix_pass_on_parity(tmp_path):
    t = make(tmp_path, engine=ParityGap(tmp_path))[0].run()
    a = t["history"]["attempts"][0]
    assert a["confirm"]["accepted"] is True and a["outcome"] == "not_confirmed"
    assert "parity_ok" in a["reasons"]
    assert t["history"]["accepted"] == []


class Boom(BaseException):
    pass


class CrashInConfirm(OnlySeats):
    def confirm(self, task, fix, screen_rows, other_tasks):
        raise Boom()


def test_resume_finishes_the_preregistered_confirm_with_the_same_fix(tmp_path):
    loop, _, _, _ = make(tmp_path, engine=CrashInConfirm(tmp_path))
    with pytest.raises(Boom):
        loop.run()
    d = json.loads((tmp_path / "trajectory.json").read_text())
    started = d["history"]["tasks"]["demo-seats"]["confirm_started"]
    assert started["patch"] == fakes._FIXES["demo-seats"][0][0]

    loop2, engine2, _, _ = make(tmp_path, engine=OnlySeats(tmp_path), resume=True)
    t = loop2.run()
    assert "write_fix:demo-seats" not in engine2.calls and "confirm:demo-seats" in engine2.calls
    assert t["stop_reason"] == STOP_ALL_FIXED
    assert "confirm_started" not in t["history"]["tasks"]["demo-seats"]
    assert t["history"]["attempts"][-1]["fix"]["resumed_confirm"] is True


def test_ship_is_opt_in_and_only_for_accepted_fixes(tmp_path):
    loop, engine, _, _ = make(tmp_path / "a")
    loop.run()
    assert not any(c.startswith("ship") for c in engine.calls)
    loop, engine, _, _ = make(tmp_path / "b", ship=True, dry_run=True)  # dry run: the fake engine's ship
    t = loop.run()
    assert [c for c in engine.calls if c.startswith("ship")] == ["ship:demo-seats"]
    assert t["shipped"][0]["result"]["experiment_id"] == "exp_fake"


def test_cli_dry_run_and_rollback(tmp_path, capsys):
    assert cli.main(["--url", URL, "--dry-run", "--out", str(tmp_path), "--max-rounds", "3"]) == 0
    out = capsys.readouterr().out
    assert "stop: no_open_tasks" in out and "demo-seats: confirmed" in out
    assert cli.main(["--url", URL, "--out", str(tmp_path), "--rollback", "demo-seats"]) == 0
    d = json.loads((tmp_path / "trajectory.json").read_text())
    assert d["history"]["accepted"] == [] and d["combined_patch"] == []
    assert d["history"]["tasks"]["demo-seats"]["state"] == "rolled_back"
    assert cli.main(["--url", URL, "--out", str(tmp_path), "--rollback", "demo-seats"]) == 2


def test_cli_without_the_fix_pass_says_what_to_do(tmp_path, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "bench.fixpass", None)  # import fails even once the branch is merged
    assert cli.main(["--url", URL, "--out", str(tmp_path)]) == 2
    assert "fixpass/diagnose-fix-confirm" in capsys.readouterr().err


def test_a_task_with_an_existing_confirm_is_never_tested_again(tmp_path):
    (tmp_path / "fake_confirm" / "demo-seats").mkdir(parents=True)  # an earlier confirm's run directory
    loop, engine, _, _ = make(tmp_path, engine=OnlySeats(tmp_path))
    t = loop.run()
    a = t["history"]["attempts"][0]
    assert a["outcome"] == "not_confirmed" and "one confirm per task" in a["reasons"][0]
    assert not any(c.endswith("demo-seats") and c.startswith(("write_fix", "confirm")) for c in engine.calls)
    assert t["stop_reason"] == STOP_NO_OPEN


def test_unchecked_human_guardrail_blocks_unless_waived(tmp_path):
    from loop.human_guard import NullScanner

    loop, engine, _, _ = make(tmp_path / "a", engine=OnlySeats(tmp_path / "a"), scanner=NullScanner(), max_rounds=1)
    t = loop.run()
    a = t["history"]["attempts"][0]
    assert a["outcome"] == "rejected" and "unchecked" in a["reasons"][0]
    assert not any(c.startswith("confirm") for c in engine.calls)

    loop, engine, _, _ = make(tmp_path / "b", engine=OnlySeats(tmp_path / "b"), scanner=NullScanner(),
                              allow_unchecked_human=True)
    t = loop.run()
    a = t["history"]["attempts"][0]
    assert a["outcome"] == "accepted" and a["human"]["waived"] and a["reasons"] == ["human check waived"]
    assert t["history"]["accepted"][0]["human_check"] == "waived"
    assert t["human_check_waived"] == ["demo-seats"]


def test_waiver_is_loud_and_in_the_summary(tmp_path, capsys):
    from loop.human_guard import NullScanner

    t = make(tmp_path, engine=OnlySeats(tmp_path), scanner=NullScanner(), allow_unchecked_human=True)[0].run()
    err = capsys.readouterr().err
    assert "WARNING: --allow-unchecked-human" in err and "human check waived for demo-seats" in err
    out = cli.summary(t)
    assert "HUMAN CHECK WAIVED for demo-seats" in out and "demo-seats: human check WAIVED" in out
    t2 = make(tmp_path / "b", engine=OnlySeats(tmp_path / "b"))[0].run()
    assert t2["history"]["accepted"][0]["human_check"] == "pass" and t2["human_check_waived"] == []


class SpyPrereg(OnlySeats):
    """Checks at confirm time that the loop's pre-registration is already on disk and in trajectory.json."""

    def confirm(self, task, fix, screen_rows, other_tasks):
        d = json.loads((self.out_dir / "trajectory.json").read_text())
        rec = d["history"]["tasks"][task["task_id"]]["prereg"]
        from loop import prereg as P
        plan = P.load_verified(rec)
        assert plan and plan["patch_sha256"] == P.edits_sha256(fix["patch"]) and plan["evidence_dir_absent"]
        assert plan["n_per_arm"] == 45 and plan["live"] == [9, 20] and plan["created_at"]
        self.seen = rec
        return super().confirm(task, fix, screen_rows, other_tasks)


def test_prereg_is_written_and_recorded_before_the_confirm(tmp_path):
    eng = SpyPrereg(tmp_path)
    t = make(tmp_path, engine=eng)[0].run()
    a = t["history"]["attempts"][0]
    assert a["outcome"] == "accepted" and a["prereg"] == eng.seen
    assert a["decision"]["evidence_sha256"] and a["decision"]["counts"]["fix"] == [3, 45]
    assert "before" not in a["confirm"]  # the fix pass's summary counts are not kept or used
    assert set(a["human"]["scan_sha256"]) == {"before", "after"} and a["human"]["scan_sha256"]["after"]


class LyingSummary(OnlySeats):
    """The summary claims a big win; the rows show none."""

    def confirm(self, task, fix, screen_rows, other_tasks):
        res = super().confirm(task, fix, screen_rows, other_tasks)
        ev = json.loads((Path(self.evidence_dir(task)) / "evidence.json").read_text())
        for r in ev["rows"]["main"]:
            if r["arm"] == "fix":
                r["success"] = r["repeat"] >= 20
        (Path(self.evidence_dir(task)) / "evidence.json").write_text(json.dumps(ev))
        return {**res, "accepted": True, "after": [0, 45], "p": 1e-9}


def test_a_summary_that_disagrees_with_the_rows_is_not_trusted(tmp_path):
    t = make(tmp_path, engine=LyingSummary(tmp_path))[0].run()
    a = t["history"]["attempts"][0]
    assert a["outcome"] == "not_confirmed" and "fix_beats_original" in a["reasons"]


class SwapsTheFix(OnlySeats):
    """The fix pass ends up running a different fix than the one the loop vetted."""

    def confirm(self, task, fix, screen_rows, other_tasks):
        other = [{"find": "For small studios.", "replace": "For small studios. 3 seats."}]
        return super().confirm(task, {**fix, "patch": other}, screen_rows, other_tasks)


def test_a_fix_file_that_differs_from_the_prereg_is_rejected(tmp_path):
    t = make(tmp_path, engine=SwapsTheFix(tmp_path))[0].run()
    a = t["history"]["attempts"][0]
    assert a["outcome"] == "not_confirmed" and "preregistered" in a["reasons"]


class ConfirmRaises(OnlySeats):
    def confirm(self, task, fix, screen_rows, other_tasks):
        self.calls.append(f"confirm:{task['task_id']}")
        raise RuntimeError("serialization failed")


def test_a_confirm_error_is_not_retried_in_the_same_run(tmp_path):
    """Codex: a raising confirm must not be called again each round (no second experiment)."""
    loop, engine, _, _ = make(tmp_path, engine=ConfirmRaises(tmp_path), max_rounds=3)
    t = loop.run()
    assert engine.calls.count("confirm:demo-seats") == 1
    assert engine.calls.count("write_fix:demo-seats") == 1
    assert t["history"]["tasks"]["demo-seats"]["state"] == "confirm_error"
    # --resume finishes that same confirm with the same fix, without writing a new one
    loop2, engine2, _, _ = make(tmp_path, engine=OnlySeats(tmp_path), resume=True, max_rounds=3)
    t2 = loop2.run()
    assert "write_fix:demo-seats" not in engine2.calls and engine2.calls.count("confirm:demo-seats") == 1
    assert t2["history"]["tasks"]["demo-seats"]["state"] == "confirmed"
