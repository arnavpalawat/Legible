import pytest

from bench import grader, harness, mcp_channel
from bench.schema import RunResult, Step
from bench.tasks import load_tasks


@pytest.fixture
def tasks():
    return {t.task_id: t for t in load_tasks()}


@pytest.fixture(autouse=True)
def _offline_preflight(monkeypatch):
    mcp_channel.preflight.cache_clear()
    monkeypatch.setattr(mcp_channel, "_rpc", lambda url, m, p, timeout=30: {
        "result": {"content": [{"type": "text", "text": '{"total_matches":2,"products":[{},{}]}'}]}})
    yield
    mcp_channel.preflight.cache_clear()


def test_registered_tasks_are_complete(tasks):
    assert len(tasks) == 11
    for t in tasks.values():
        assert t.expected_plan.startswith("plan_") and t.expected_plan in t.accept
        assert t.shortest_turns["mcp"] == len(t.shortest_path["mcp"]) and t.shortest_turns["browser"] > 0
        assert t.mcp_slug and t.url.endswith(".whop.site/")
        assert t.shortest_path["mcp"][-1] == {"tool": "create_checkout_link", "args": {"plan_id": t.expected_plan}}


def test_mcp_success_end_to_end(fake_cli, tasks):
    fake_cli("glowup_cheapest_success.jsonl")
    t = tasks["glowup-fitness/cheapest-program"]
    r = grader.grade(t, mcp_channel.run(t, repeat=1))
    assert r.success and r.failure == ""
    assert r.checkout == "https://whop.com/checkout/plan_sB4o2dIUETeHb"
    assert r.turns == 4 and r.shortest_turns == 4 and r.friction == 1.0
    assert r.first_wrong_step is None
    assert r.input_tokens == 12200 and r.cost_usd == pytest.approx(0.0412)


def test_mcp_wrong_plan_points_at_selecting_step(fake_cli, tasks):
    fake_cli("glowup_cheapest_wrong_plan.jsonl")
    t = tasks["glowup-fitness/cheapest-program"]
    r = grader.grade(t, mcp_channel.run(t))
    assert not r.success and r.failure == "wrong_plan"
    assert r.first_wrong_step == 3  # create_checkout_link(premium)
    assert r.friction is None


def test_same_transcript_on_the_right_task_succeeds_off_path(fake_cli, tasks):
    fake_cli("glowup_cheapest_wrong_plan.jsonl")
    t = tasks["glowup-fitness/progressive-program"]
    r = grader.grade(t, mcp_channel.run(t))
    assert r.success and r.turns == 4 and r.friction == pytest.approx(4 / 3)
    assert r.first_wrong_step == 1  # get_policies is a detour


def test_max_turns_is_lost(fake_cli, tasks):
    fake_cli("max_turns.jsonl")
    t = tasks["glowup-fitness/cheapest-program"]
    r = grader.grade(t, mcp_channel.run(t))
    assert r.failure == "lost" and r.first_wrong_step == 0


def test_not_exposed_is_recorded_without_a_model_call(monkeypatch, tasks):
    mcp_channel.preflight.cache_clear()
    monkeypatch.setattr(mcp_channel, "_rpc", lambda *a, **k: {
        "result": {"content": [{"type": "text", "text": '{"total_matches":0,"products":[]}'}]}})
    monkeypatch.setattr(harness, "_spawn", lambda *a: pytest.fail("no agent should run"))
    t = tasks["cryptovault-signals/delta-edge"]
    r = grader.grade(t, mcp_channel.run(t))
    assert r.failure == "not_exposed" and "store not exposed via MCP" in r.error and r.turns == 0


def test_preflight_http_error_is_not_exposed(monkeypatch):
    mcp_channel.preflight.cache_clear()

    def boom(*a, **k):
        raise OSError("404")

    monkeypatch.setattr(mcp_channel, "_rpc", boom)
    assert mcp_channel.preflight("https://x.test/mcp/nope").startswith("store not exposed via MCP")


def _rr(**kw):
    base = dict(task_id="t", channel="mcp", model="m", repeat=0, success=False, final_answer="", checkout="", turns=1)
    base.update(kw)
    return RunResult(**base)


def test_hedged_answer_with_two_checkouts_fails(tasks):
    t = tasks["codementor-elite/four-sessions"]
    r = grader.grade(t, _rr(final_answer="Either https://whop.com/checkout/plan_64jDLeWPKlQjk or https://whop.com/checkout/plan_IMh233hkFgpQP"))
    assert r.failure == "wrong_plan"


def test_failure_classes(tasks):
    t = tasks["codementor-elite/four-sessions"]
    assert grader.grade(t, _rr(error="timeout")).failure == "timeout"
    assert grader.grade(t, _rr(error="cli: boom")).failure == "tool_error"
    assert grader.grade(t, _rr(error="tool_error: 404")).failure == "tool_error"
    assert grader.grade(t, _rr(final_answer="Sorry, I could not find it.")).failure == "gave_up"


def test_browser_product_page_counts_and_wrong_page_is_located(tasks):
    t = tasks["codementor-elite/four-sessions"]
    ok = _rr(channel="browser", checkout="https://whop.com/codementor-elite/plan-b-17/", turns=2)
    assert grader.grade(t, ok).success and ok.shortest_turns == 2
    steps = [Step(n=1, tool="browser_navigate", args={}, url=t.url),
             Step(n=2, tool="browser_click", args={}, url="https://whop.com/codementor-elite/plan-c-22/")]
    bad = grader.grade(t, _rr(channel="browser", checkout=steps[1].url, steps=steps, turns=2))
    assert bad.failure == "wrong_plan" and bad.first_wrong_step == 1


def test_checkout_prefers_final_answer_link():
    run = harness.AgentRun(
        steps=[Step(n=1, tool="mcp__store__create_checkout_link", args={"plan_id": "plan_A"})],
        results=['{"checkout_url": "https://whop.com/checkout/plan_A"}'],
        final_text="Use https://whop.com/checkout/plan_B.",
    )
    assert mcp_channel.checkout_from_run(run) == "https://whop.com/checkout/plan_B"
    run.final_text = "done"
    assert mcp_channel.checkout_from_run(run) == "https://whop.com/checkout/plan_A"
