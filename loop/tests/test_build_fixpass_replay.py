"""web/build_fixpass_replay.py: the fix pass's on-disk runs -> a loop replay, every number recomputed from rows."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "build_fixpass_replay", Path(__file__).resolve().parents[2] / "web" / "build_fixpass_replay.py")
FP = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(FP)

STORE = "shop"
TASK = f"{STORE}/three-seats"
OTHER = f"{STORE}/one-seat"
SHA = "f" * 64
MD = """# Fix pass confirm: shop/three-seats

## Pre-registration (written 2026-01-01 00:00, before any confirm run)

- **Task:** SECRET TASK PROMPT, never on the site.

**Plan:**

- 4 runs per arm, claude-sonnet-5-5, browser channel.
- Accept iff Fisher fix vs original p < 0.5 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (1), 2 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 2 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.
"""


def _row(task, ok, i, **kw):
    return {"task_id": task, "success": ok, "repeat": i, "model": "claude-sonnet-5-5", "channel": "browser",
            "final_answer": "SECRET ANSWER", "steps": "[...]", "fact_family": "seats", **kw}


def _write(p: Path, rows) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))


def make_root(tmp: Path, *, md_date="2026-01-01T00:00:00+00:00", confirm=True, accepted=True) -> Path:
    root = tmp / "fp"
    screen = [_row(TASK, i >= 3, i, ts=f"2026-01-01T00:0{i}:00+00:00") for i in range(4)] + \
        [_row(OTHER, True, i, ts=f"2026-01-01T00:0{i}:30+00:00") for i in range(4)]
    _write(root / "test_output/fixpass/screen/runs.jsonl", screen)
    fx = {"task_id": TASK, "failure_class": "ended at the wrong plan", "writer_model": "opus",
          "writer_saw": {"task_prompt": "never shown"}, "attempts": 1, "checks": {"fix": [], "control": []},
          "accepted": True,
          "fix": [{"find": "Pro.", "replace": "Pro. Includes 3 seats.", "count": 1}],
          "control": [{"find": "Pro.", "replace": "Pro. Monthly updates.", "count": 1}]}
    (root / "bench/fixpass/fixes").mkdir(parents=True)
    (root / f"bench/fixpass/fixes/{STORE}__three-seats.json").write_text(json.dumps(fx))
    (root / "bench/results").mkdir(parents=True)
    (root / f"bench/results/fixpass-confirm-{STORE}__three-seats.md").write_text(MD)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    env = {**os.environ, "GIT_AUTHOR_DATE": md_date, "GIT_COMMITTER_DATE": md_date, "GIT_AUTHOR_NAME": "t",
           "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", str(root), "add", "bench"], check=True, env=env)
    subprocess.run(["git", "-C", str(root), "commit", "-q", "-m", "prereg"], check=True, env=env)
    if confirm:
        c = root / f"test_output/fixpass/confirm/{STORE}__three-seats"
        c.mkdir(parents=True)
        (c / "fix.sha256").write_text(SHA + "\n")
        ts = lambda k: f"2026-01-02T00:00:{k:02d}+00:00"  # noqa: E731
        main = []
        for i in range(4):
            main += [_row(f"{TASK}~original", i >= 3, i, arm="original", base_task=TASK, fix_sha256=SHA, ts=ts(3 * i)),
                     _row(f"{TASK}~fix", True, i, arm="fix", base_task=TASK, fix_sha256=SHA, ts=ts(3 * i + 1)),
                     _row(f"{TASK}~control", i >= 3, i, arm="control", base_task=TASK, fix_sha256=SHA, ts=ts(3 * i + 2))]
        _write(c / "main/runs.jsonl", main)
        reg = [_row(f"{OTHER}~{a}", True, i, arm=a, base_task=OTHER, fix_sha256=SHA, ts=ts(20 + i))
               for i in range(2) for a in ("original", "fix")]
        _write(c / "regression/runs.jsonl", reg)
        m2 = [_row(f"{TASK}~{a}", a == "fix" or i == 1, i, arm=a, base_task=TASK, fix_sha256=SHA, model="claude-haiku-5-5",
                   ts=ts(30 + i)) for i in range(2) for a in ("original", "fix")]
        _write(c / "model2/runs.jsonl", m2)
        (c / "site").mkdir()
        (c / "site/manifest.json").write_text(json.dumps({"source_url": "https://shop.whop.site/"}))
        (root / f"bench/results/fixpass-confirm-{STORE}__three-seats.json").write_text(json.dumps(
            {"original": [3, 4], "fix": [0, 4], "control": [3, 4], "accepted": accepted}))
    return root


def by_type(events, t):
    return [e for e in events if e["type"] == t]


def test_real_replay_recomputes_from_rows(tmp_path):
    root = make_root(tmp_path)
    path = FP.build(root, STORE, "shop-fixpass", "Shop, fix pass", dest=tmp_path / "site", repo=root)
    r = json.loads(path.read_text())
    assert r["simulated"] is False and r["label"] == "Real AI-shopper runs on Shop, 1 Jan 2026"
    assert r["url"] == "https://shop.whop.site/"
    text = path.read_text()
    assert "SECRET" not in text and "final_answer" not in text and str(tmp_path) not in text
    ev = r["events"]
    st = {e["task_id"]: e["payload"] for e in by_type(ev, "screen.task")}
    assert st[TASK]["failures"] == 3 and st[TASK]["kept"] and not st[OTHER]["kept"]
    assert len(by_type(ev, "screen.run")) == 8
    checks = {e["payload"]["gate"]: e["payload"]["status"] for e in by_type(ev, "check")}
    assert checks["visible"] == "pass" and checks["control"] == "pass"
    assert {checks[g] for g in ("loop_only", "overlap", "critic", "human")} == {"not_run"}
    pre = by_type(ev, "prereg")[0]["payload"]
    assert pre["before_first_run"] is True and pre["n_per_arm"] == 4 and pre["alphas"]["fix"] == 0.5
    assert pre["created_at"] == "2026-01-01T00:00:00+00:00" and len(pre["commit"]) == 40
    runs = by_type(ev, "confirm.run")
    assert len(runs) == 12 + 4 + 4 and [e["ts"] for e in runs] == sorted(e["ts"] for e in runs)
    d = by_type(ev, "confirm.decision")[0]["payload"]
    assert d["counts"]["original"] == [3, 4] and d["counts"]["fix"] == [0, 4] and d["counts"]["control"] == [3, 4]
    assert d["counts"]["second_model"] == {"original": [1, 2], "fix": [0, 2]}
    assert d["accepted"] is True and d["reasons"] == [] and d["reported"] == ["parity_ok", "preregistered"]
    assert by_type(ev, "attempt.end")[0]["payload"]["state"] == "confirmed"
    stop = ev[-1]["payload"]
    assert ev[-1]["type"] == "loop.stop" and stop["not_run"] == ["ship"] and not by_type(ev, "ship.start")
    idx = json.loads((tmp_path / "site" / "index.json").read_text())
    assert idx["replays"][0]["name"] == "shop-fixpass"


def test_disagreement_with_the_fix_pass_is_an_error(tmp_path):
    root = make_root(tmp_path, accepted=False)
    with pytest.raises(ValueError, match="recomputed decision"):
        FP.build(root, STORE, "shop-fixpass", dest=tmp_path / "site", repo=root)


def test_prereg_after_the_first_run_is_reported_not_hidden(tmp_path):
    # The fix pass's rule does not include the pre-registration time, so the decision stands, but the replay
    # carries the failed check and the page shows it.
    root = make_root(tmp_path, md_date="2026-01-03T00:00:00+00:00")
    ev, _ = FP.events_for(root, STORE, repo=root)
    pre = by_type(ev, "prereg")[0]["payload"]
    d = by_type(ev, "confirm.decision")[0]["payload"]
    assert pre["before_first_run"] is False and d["checks"]["preregistered"] is False
    assert d["accepted"] is True and "preregistered" in d["reported"]


def test_plan_comes_from_the_registered_text(tmp_path):
    root = make_root(tmp_path)
    md = root / f"bench/results/fixpass-confirm-{STORE}__three-seats.md"
    md.write_text(MD.replace("4 runs per arm", "3 runs per arm"))  # edited after registration
    ev, meta = FP.events_for(root, STORE, repo=root)
    assert by_type(ev, "prereg")[0]["payload"]["n_per_arm"] == 4
    assert any("differs from the registered one" in n for n in meta["notes"])


def test_short_arm_fails_the_planned_n(tmp_path):
    root = make_root(tmp_path, accepted=False)
    c = root / f"test_output/fixpass/confirm/{STORE}__three-seats/main/runs.jsonl"
    rows = [json.loads(x) for x in c.read_text().splitlines()]
    c.write_text("".join(json.dumps(r) + "\n" for r in rows if not (r["arm"] == "control" and r["repeat"] == 0)))
    (root / f"bench/results/fixpass-confirm-{STORE}__three-seats.json").write_text(
        json.dumps({"original": [3, 4], "fix": [0, 4], "control": [2, 3], "accepted": False}))
    ev, _ = FP.events_for(root, STORE, repo=root)
    d = by_type(ev, "confirm.decision")[0]["payload"]
    assert d["checks"]["runs_as_planned"] is False and d["accepted"] is False and d["reasons"] == ["runs_as_planned"]


def test_fixpass_problems_are_one_aggregate_check(tmp_path):
    root = make_root(tmp_path, confirm=False)
    p = root / f"bench/fixpass/fixes/{STORE}__three-seats.json"
    fx = json.loads(p.read_text())
    fx["checks"] = {"fix": ["adds a number not in the catalog"], "control": []}
    p.write_text(json.dumps(fx))
    ev, _ = FP.events_for(root, STORE, repo=root)
    code = [e["payload"] for e in by_type(ev, "check") if e["payload"].get("group") == "guardrails"]
    assert [c["gate"] for c in code] == ["fixpass", "loop_only"] and code[0]["status"] == "fail"
    assert by_type(ev, "attempt.end")[0]["payload"]["outcome"] == "rejected"


def test_confirm_not_on_disk_is_shown_as_not_run(tmp_path):
    root = make_root(tmp_path, confirm=False)
    ev, meta = FP.events_for(root, STORE, repo=root)
    assert not by_type(ev, "confirm.run") and not by_type(ev, "confirm.decision")
    assert by_type(ev, "attempt.end")[0]["payload"] == {"outcome": "confirm_not_run", "reasons": [], "state": "open"}
    assert any("confirm not run" in n for n in meta["notes"])


def test_parse_plan():
    plan = FP.parse_plan(MD)
    assert plan["n_per_arm"] == 4 and plan["n_regression_per_arm"] == 2 and plan["n_model2_per_arm"] == 2
    assert plan["model2"] == "claude-haiku-5-5"
    assert plan["alphas"] == {"fix": 0.5, "control": 0.05, "regression": 0.1, "parity": 0.05}
    assert FP.parse_plan("") == {"alphas": FP.ALPHAS}


def test_no_screen_rows(tmp_path):
    with pytest.raises(ValueError, match="no screen rows"):
        FP.build(tmp_path, STORE, "x", dest=tmp_path / "site")
