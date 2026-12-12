import json
from types import SimpleNamespace

from bench.fixpass import runner, screen, stats
from bench.schema import RunResult, Step

TITLES = ["Solo", "Studio", "Team", "Studio Annual"]
TASK = {"task_id": "legible-teams/x", "store": "legible-teams", "url": "https://whop.com/a/b", "prompt": "p",
        "expected_plan": "plan_S", "expected_price": "$39/mo", "accept": ["plan_S"], "plan_title": "Studio",
        "fact_family": "seats"}


def _res(answer, error="", opened=True):
    steps = [Step(n=1, tool="browser_click", args={}, clicked_text="Get access")] if opened else []
    return RunResult(task_id="legible-teams/x", channel="browser", model="m", repeat=0, success=False,
                     final_answer=answer, checkout="https://whop.com/a/b", turns=5, error=error, steps=steps)


def test_plan_title_grading():
    ok = runner.grade_plan_title(TASK, _res("Done.\nCHECKOUT: https://whop.com/a/b\nPLAN: Studio, $39.00/month"), TITLES)
    assert ok.success
    annual = runner.grade_plan_title(TASK, _res("PLAN: Studio Annual, $390/year"), TITLES)
    assert not annual.success and annual.failure == "wrong_plan"
    hedge = runner.grade_plan_title(TASK, _res("PLAN: Studio or Team"), TITLES)
    assert not hedge.success and hedge.failure == "wrong_plan"
    bold = runner.grade_plan_title(TASK, _res("**PLAN:** Studio ($39/mo)"), TITLES)
    assert bold.success
    lost = runner.grade_plan_title(TASK, _res("I ran out of steps", error="max_turns"), TITLES)
    assert lost.failure == "lost"
    cut = runner.grade_plan_title(TASK, _res("PLAN: Studio", error="max_turns"), TITLES)
    assert not cut.success and cut.failure == "lost"  # cut off at the turn cap is not a finished checkout
    unopened = runner.grade_plan_title(TASK, _res("PLAN: Studio", opened=False), TITLES)
    assert not unopened.success and unopened.failure == "gave_up"  # never opened Whop's checkout dialog


def test_plan_title_head_not_later_words():
    prods = ["Legible for Teams"]
    pick = lambda line: runner.chosen_titles(line, TITLES, prods)
    assert pick("Studio Annual ($390/year) — includes 3 team seats") == ["Studio Annual"]
    assert pick("Legible for Teams — Studio, $39/month, includes 3 team seats") == ["Studio"]
    assert pick("Legible for Teams / Team plan, $99/month") == ["Team"]
    assert pick("**Studio** at $39 per month") == ["Studio"]
    assert sorted(pick("Either Studio or Team")) == ["Studio", "Team"]
    ok = runner.grade_plan_title(dict(TASK, plan_title="Studio Annual"),
                                 _res("PLAN: Studio Annual ($390/year) - includes 3 team seats"), TITLES, prods)
    assert ok.success


def test_stats_match_hero_protocol():
    # bench/results/transfer-designforge-team-seats-v2.md: fix 0/45 vs original 19/45 p=3.4e-7; control 15/45 p=0.51
    assert abs(stats.fisher(0, 45, 19, 45) - 3.4e-7) < 0.1e-7
    assert abs(stats.fisher(15, 45, 19, 45) - 0.51) < 0.01
    lo, hi = stats.wilson(0, 20)
    assert lo == 0 and 0.16 < hi < 0.17


def test_run_grid_resumes_and_interleaves(tmp_path):
    calls = []

    def fake_run_browser_task(task, model, repeat, out, url, capture, max_turns=30, **kw):
        calls.append((task.task_id, repeat))
        return RunResult(task_id=task.task_id, channel="browser", model=model, repeat=repeat, success=True,
                         final_answer="PLAN: Studio", checkout="x", turns=3,
                         steps=[Step(n=1, tool="browser_click", args={}, clicked_text="Get access")])

    fake = SimpleNamespace(run_browser_task=fake_run_browser_task)
    t2 = dict(TASK, task_id="legible-teams/y")
    (tmp_path / "runs.jsonl").write_text(json.dumps({"task_id": "legible-teams/x", "model": "m", "repeat": 0,
                                                    "success": True}) + "\n")
    import bench.browser_modal as bm  # noqa: F401  (modal import only; remote_browser is patched below)
    runner_url = runner.run_grid.__globals__
    orig = bm.remote_browser
    from contextlib import contextmanager

    @contextmanager
    def fake_remote(**kw):
        yield ("http://x/mcp", None)

    bm.remote_browser = fake_remote
    try:
        rows = runner.run_grid([TASK, t2], repeats=2, models=["m"], out=tmp_path, pause=0, parallel=1,
                               browser=fake, titles={"legible-teams": TITLES})
    finally:
        bm.remote_browser = orig
    assert ("legible-teams/x", 0) not in calls  # resumed
    assert calls == [("legible-teams/y", 0), ("legible-teams/x", 1), ("legible-teams/y", 1)]  # repeat-major
    assert len(rows) == 4
    summ = screen.summarize(rows, [TASK, t2])
    assert all(s["runs"] == 2 and not s["kept"] for s in summ)
    assert runner_url  # keep linters quiet
