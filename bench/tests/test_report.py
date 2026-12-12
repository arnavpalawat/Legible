from bench import report
from bench.schema import RunResult, Step
from bench.tasks import load_tasks


def _r(task_id, success, turns, shortest, failure="", channel="mcp", fws=None, steps=None, tokens=100, secs=10.0):
    return RunResult(task_id=task_id, channel=channel, model="m", repeat=0, success=success, final_answer="",
                     checkout="", turns=turns, steps=steps or [], input_tokens=tokens, output_tokens=0,
                     cost_usd=0.01, seconds=secs, failure=failure, first_wrong_step=fws, shortest_turns=shortest)


def test_summary_success_first_and_friction_over_successes():
    runs = [
        _r("a/x", True, 3, 3),
        _r("a/x", True, 6, 3, steps=[Step(n=i + 1, tool="mcp__store__get_policies", args={}) for i in range(6)], fws=2),
        _r("a/y", False, 9, 3, failure="lost"),
        _r("b/z", False, 0, 3, failure="not_exposed", tokens=0, secs=0.0),
    ]
    s = report.summarize(runs)
    over = s["overall"][0]
    assert over["runs"] == 4 and over["successes"] == 2 and over["success_rate"] == 0.5
    assert over["median_friction"] == 1.5  # (1.0, 2.0); the failed 9-turn run does not count
    assert over["median_turns"] == 6  # not_exposed runs never reached an agent
    assert over["failures"] == {"lost": 1, "not_exposed": 1}
    stores = {r["store"]: r for r in s["by_store"]}
    assert stores["b"]["median_turns"] is None and stores["b"]["success_rate"] == 0.0
    x = next(r for r in s["by_task"] if r["task_id"] == "a/x")
    assert x["first_wrong_steps"] == ["#2 get_policies"] and x["outcomes"] == ["ok", "ok"]


def test_write_report_and_summary(tmp_path):
    tasks = load_tasks()
    runs = [_r(tasks[0].task_id, True, 5, 5)]
    s = report.write_report(runs, tasks, tmp_path / "out", meta={"model": "m"})
    md = (tmp_path / "out" / "report.md").read_text()
    assert "| mcp | m | 1 | 100% |" in md and "plan_HklmsWo7bM4fR $99/mo" in md
    report.write_summary(s, tmp_path / "results" / "mcp", meta={"model": "m"})
    assert (tmp_path / "results" / "mcp.json").exists() and (tmp_path / "results" / "mcp.md").exists()


def test_load_runs_roundtrip(tmp_path):
    r = _r("a/x", True, 4, 2, steps=[Step(n=1, tool="t", args={"a": 1})])
    p = tmp_path / "runs.jsonl"
    p.write_text(__import__("json").dumps(r.to_dict()) + "\n")
    back = report.load_runs(p)[0]
    assert back.friction == 2.0 and back.steps[0].args == {"a": 1}
