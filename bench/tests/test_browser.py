"""Browser channel, offline: the harness, the Modal browser and the brain
capture are all mocked. Tool results are trimmed copies of real Playwright
MCP 0.0.87 output on glowup-fitness.whop.site."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from bench import browser
from bench.harness import AgentRun, parse_stream
from bench.schema import Step
from bench.tasks import load_tasks

SITE = "https://glowup-fitness.whop.site/"
STARTER = "https://whop.com/glowup-fitness-319b/starter-plan-cb-baf1"
PREMIUM = "https://whop.com/glowup-fitness-319b/premium-transformation"

NAV = f"""### Ran Playwright code
```js
await page.goto('{SITE}');
```
### Page
- Page URL: {SITE}
- Page Title: GlowUp Fitness | Workout Programs
### Snapshot r1
- [Snapshot](../tmp/pw/page-2026-12-12T05-52-38-002Z.yml)"""

SNAP = f"""### Page
- Page URL: {SITE}
- Page Title: GlowUp Fitness | Workout Programs
### Snapshot r1
```yaml
- generic [ref=e2]:
  - banner [ref=e3]:
    - generic [ref=e4]:
      - link "GlowUp Fitness" [ref=e5] [cursor=pointer]:
        - /url: "#top"
      - link "Buy Now" [ref=e6] [cursor=pointer]:
        - /url: "#programs"
  - main [ref=e7]:
    - generic [ref=e10]:
      - heading "Train with a plan built for your week." [level=1] [ref=e12]
      - link "Buy Now" [ref=e14] [cursor=pointer]:
        - /url: "#programs"
    - generic [ref=e22]:
      - generic [ref=e23]:
        - heading "Programs" [level=2] [ref=e24]
        - paragraph [ref=e25]: Choose the program that fits you.
      - generic [ref=e26]:
        - article [ref=e27]:
          - heading "Starter Plan" [level=3] [ref=e28]
          - paragraph [ref=e29]:
            - generic [ref=e30]: $19
            - generic [ref=e31]: /mo
          - link "Buy Now" [ref=e33] [cursor=pointer]:
            - /url: {STARTER}
        - article [ref=e34]:
          - heading "Premium Transformation" [level=3] [ref=e35]
          - paragraph [ref=e36]:
            - generic [ref=e37]: $49
            - generic [ref=e38]: /mo
          - link "Buy Now" [ref=e40] [cursor=pointer]:
            - /url: {PREMIUM}
```"""


def click_result(url: str) -> str:
    return f"""### Ran Playwright code
```js
await page.getByRole('link', {{ name: 'Buy Now' }}).nth(2).click();
```
### Page
- Page URL: {url}/?_swuid=abc
- Page Title: Whop
### Snapshot r2
- [Snapshot](../tmp/pw/page-2.yml)"""


def call(name, args, result, err=False):
    return browser.Call(id=name, name=browser.PREFIX + name, input=args, result=result, is_error=err)


def agent_run(calls, final="", error="") -> AgentRun:
    run = AgentRun(final_text=final, error=error, seconds=12.5,
                   usage={"input_tokens": 9000, "output_tokens": 300, "cost_usd": 0.05})
    for i, c in enumerate(calls, start=1):
        run.steps.append(Step(n=i, tool=c.name, args=c.input, result_chars=len(c.result)))
        run.results.append(c.result)
        run.result_errors.append(c.is_error)
    return run


@pytest.fixture
def task():
    return {t.task_id: t for t in load_tasks()}["glowup-fitness/cheapest-program"]


# ---------------------------------------------------------------------------
# Config and safety
# ---------------------------------------------------------------------------


def test_tools_are_read_and_click_only():
    names = {browser.short_tool(t) for t in browser.ALLOWED_TOOLS}
    assert all(t.startswith(browser.PREFIX) for t in browser.ALLOWED_TOOLS)
    assert {"browser_navigate", "browser_snapshot", "browser_click"} <= names
    # nothing that can type into a form or run code: agents never pay
    for banned in ("browser_type", "browser_fill_form", "browser_press_key", "browser_file_upload",
                   "browser_evaluate", "browser_run_code_unsafe", "browser_drag", "browser_drop"):
        assert banned not in names


def test_prompt_and_http_config(task):
    assert "Never pay" in browser.SYSTEM_PROMPT and "CHECKOUT:" in browser.SYSTEM_PROMPT
    assert task.prompt in browser.user_prompt(task) and task.url in browser.user_prompt(task)
    cfg = browser.mcp_config("https://x.modal.host/mcp")
    assert cfg == {"mcpServers": {"playwright": {"type": "http", "url": "https://x.modal.host/mcp"}}}


# ---------------------------------------------------------------------------
# Aria snapshots
# ---------------------------------------------------------------------------


def test_aria_index_names_urls_and_card_context():
    aria = browser.AriaIndex()
    aria.update(SNAP.split("```yaml\n")[1].split("```")[0])
    assert aria.nodes["e33"].label == "Buy Now" and aria.nodes["e33"].url == STARTER
    assert aria.nodes["e30"].label == "$19"
    ctx = aria.context("e33")
    assert "Starter Plan" in ctx and "$19" in ctx and "Premium Transformation" not in ctx
    assert "Premium Transformation" in aria.context("e40")
    assert aria.find_link(PREMIUM + "/", SITE).ref == "e40"


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


def test_build_steps_click_path():
    calls = [
        call("browser_navigate", {"url": SITE}, NAV),
        call("browser_snapshot", {}, SNAP),
        call("browser_click", {"element": "Buy Now under Starter Plan", "target": "e33"}, click_result(STARTER)),
    ]
    steps, metas = browser.build_steps(calls)
    assert [s.n for s in steps] == [1, 2, 3]
    assert steps[0].url == SITE and steps[2].url.startswith(STARTER)
    assert steps[2].clicked_text == "Buy Now" and steps[2].result_chars == len(calls[2].result)
    assert [m.decision for m in metas] == [False, False, True]
    m = metas[2]
    assert m.page_url == SITE and m.aria_ref == "e33" and m.href == STARTER
    assert "Starter Plan" in m.context and m.reproducible


def test_navigate_to_a_link_read_off_the_page_is_a_decision():
    calls = [
        call("browser_navigate", {"url": SITE}, NAV),
        call("browser_snapshot", {}, SNAP),
        call("browser_navigate", {"url": PREMIUM}, click_result(PREMIUM)),
    ]
    steps, metas = browser.build_steps(calls)
    assert metas[2].decision and steps[2].clicked_text == "Buy Now"
    assert "Premium Transformation" in metas[2].context
    assert not metas[0].decision  # the start URL is not a choice


def test_same_url_click_marks_client_state():
    toggle = SNAP.replace('link "GlowUp Fitness" [ref=e5] [cursor=pointer]:\n        - /url: "#top"',
                          'button "Annual" [ref=e5] [cursor=pointer]')
    assert toggle != SNAP
    calls = [
        call("browser_navigate", {"url": SITE}, NAV),
        call("browser_snapshot", {}, toggle),
        call("browser_click", {"element": "Annual", "target": "e5"}, NAV),  # URL unchanged
        call("browser_click", {"element": "Buy Now", "target": "e33"}, click_result(STARTER)),
    ]
    _, metas = browser.build_steps(calls)
    assert metas[2].reproducible  # the page before the toggle is the loaded URL
    assert not metas[3].reproducible and "step(s) [3]" in metas[3].state_note


def test_anchor_click_is_not_client_state():
    calls = [
        call("browser_navigate", {"url": SITE}, NAV),
        call("browser_snapshot", {}, SNAP),
        call("browser_click", {"element": "Buy Now", "target": "e6"}, NAV),  # href="#programs"
        call("browser_click", {"element": "Buy Now", "target": "e33"}, click_result(STARTER)),
    ]
    _, metas = browser.build_steps(calls)
    assert metas[3].reproducible


def test_unknown_ref_falls_back_to_the_agents_description():
    steps, metas = browser.build_steps([
        call("browser_navigate", {"url": SITE}, NAV),
        call("browser_click", {"element": "Starter Buy Now", "target": "e99"}, click_result(STARTER)),
    ])
    assert steps[1].clicked_text == "Starter Buy Now" and metas[1].context == []


def test_extract_calls_from_stream_events():
    events = [
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "t1", "name": browser.PREFIX + "browser_navigate", "input": {"url": SITE}}]}},
        {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": NAV}]}]}},
    ]
    calls = browser.extract_calls(events)
    assert len(calls) == 1 and calls[0].result == NAV and calls[0].input == {"url": SITE}


# ---------------------------------------------------------------------------
# Checkout
# ---------------------------------------------------------------------------


def test_find_checkout():
    steps = [Step(n=1, tool="x", args={}, url=SITE), Step(n=2, tool="x", args={}, url=STARTER + "/?_swuid=1")]
    assert browser.find_checkout(f"Done.\nCHECKOUT: {PREMIUM}\nPLAN: Premium", steps) == PREMIUM
    assert browser.find_checkout("CHECKOUT: none", steps) == STARTER + "/?_swuid=1"
    assert browser.find_checkout("", steps[:1]) == ""
    assert browser.looks_like_checkout("https://whop.com/checkout/plan_abc")
    assert not browser.looks_like_checkout(SITE)
    assert not browser.looks_like_checkout("https://whop.com/discover/foo")


# ---------------------------------------------------------------------------
# Captures
# ---------------------------------------------------------------------------


def test_capture_decisions_one_batch_deduped(tmp_path):
    steps = [Step(n=i, tool="x", args={}) for i in (1, 2, 3, 4)]
    metas = [browser.StepMeta(n=1, tool="browser_navigate"),
             browser.StepMeta(n=2, tool="browser_click", decision=True, page_url=SITE),
             browser.StepMeta(n=3, tool="browser_click", decision=True, page_url=SITE + "#programs"),
             browser.StepMeta(n=4, tool="browser_click", decision=True, page_url=STARTER)]
    batches = []

    def capture(jobs, out_dir):
        batches.append(jobs)
        return {sid: (str(out_dir / f"{sid}.json") if "whop.site" in url else RuntimeError("blocked"))
                for url, sid in jobs}

    made = browser.capture_decisions(steps, metas, tmp_path, capture)
    assert batches == [[(SITE, "step02"), (STARTER, "step04")]]  # one call, one capture per page
    assert made == 1
    assert steps[1].snapshot == steps[2].snapshot == str(tmp_path / "snapshots" / "step02.json")
    assert steps[0].snapshot == "" and steps[3].snapshot == ""
    assert "blocked" in metas[3].capture_error


def test_capture_failure_does_not_sink_the_run(tmp_path):
    steps = [Step(n=1, tool="x", args={})]
    metas = [browser.StepMeta(n=1, tool="browser_click", decision=True, page_url=SITE)]

    def boom(jobs, out_dir):
        raise ConnectionError("modal down")

    assert browser.capture_decisions(steps, metas, tmp_path, boom) == 0
    assert "modal down" in metas[0].capture_error and steps[0].snapshot == ""


# ---------------------------------------------------------------------------
# One run, end to end (mock harness + mock capture)
# ---------------------------------------------------------------------------


def _runner(calls, final, seen):
    def run(**kw):
        seen.update(kw)
        return agent_run(calls, final)
    return run


def test_run_browser_task_success(tmp_path, task):
    calls = [call("browser_navigate", {"url": SITE}, NAV),
             call("browser_snapshot", {}, SNAP),
             call("browser_click", {"element": "Buy Now", "target": "e33"}, click_result(STARTER))]
    seen: dict = {}

    def capture(jobs, out_dir):
        out_dir.mkdir(parents=True, exist_ok=True)
        got = {}
        for url, sid in jobs:
            (out_dir / f"{sid}.json").write_text(json.dumps({"url": url, "items": []}))
            got[sid] = str(out_dir / f"{sid}.json")
        return got

    res = browser.run_browser_task(task, "claude-sonnet-5-5", 0, tmp_path, "https://x.modal.host/mcp", capture,
                                   runner=_runner(calls, f"CHECKOUT: {STARTER}\nPLAN: Starter $19/mo", seen))
    assert seen["mcp_config"]["mcpServers"]["playwright"]["url"] == "https://x.modal.host/mcp"
    assert seen["allowed_tools"] == browser.ALLOWED_TOOLS and seen["system_prompt"] == browser.SYSTEM_PROMPT
    assert seen["task_prompt"] == browser.user_prompt(task)
    assert res.channel == "browser" and res.success and res.failure == ""
    assert res.checkout == STARTER and res.turns == 3
    assert res.input_tokens == 9000 and res.cost_usd == pytest.approx(0.05) and res.seconds == 12.5
    assert res.shortest_turns == task.shortest_turns["browser"]
    assert res.steps[2].snapshot.endswith("snapshots/step03.json")

    out = browser.run_dir(tmp_path, task, "claude-sonnet-5-5", 0)
    data = json.loads((out / "run.json").read_text())
    assert data["task"]["prompt"] == task.prompt and data["steps"][2]["clicked_text"] == "Buy Now"
    metas = json.loads((out / "browser_steps.json").read_text())
    assert metas[2]["aria_ref"] == "e33" and "Starter Plan" in metas[2]["context"]


def test_run_browser_task_wrong_plan_points_at_the_click(tmp_path, task):
    calls = [call("browser_navigate", {"url": SITE}, NAV),
             call("browser_snapshot", {}, SNAP),
             call("browser_click", {"element": "Buy Now", "target": "e40"}, click_result(PREMIUM))]
    res = browser.run_browser_task(task, "m", 0, tmp_path, "u", lambda jobs, d: {},
                                   runner=_runner(calls, f"CHECKOUT: {PREMIUM}", {}))
    assert not res.success and res.failure == "wrong_plan"
    assert res.first_wrong_step == 2  # the click that opened the Premium page


def test_fallback_grade_without_grader(monkeypatch, task):
    monkeypatch.setitem(sys.modules, "bench.grader", None)  # import fails
    from bench.schema import RunResult

    r = RunResult(task_id=task.task_id, channel="browser", model="m", repeat=0, success=False,
                  final_answer="", checkout=STARTER, turns=3)
    assert browser.grade(task, r).success
    r2 = RunResult(task_id=task.task_id, channel="browser", model="m", repeat=0, success=False,
                   final_answer="", checkout="", turns=3)
    assert browser.grade(task, r2).failure == "gave_up"


# ---------------------------------------------------------------------------
# Navigate to a link read off a browser_find result (real transcript)
# ---------------------------------------------------------------------------
# browser_designforge_team_navigate.jsonl: a real designforge-pro/team run
# (trimmed, local paths and ids stripped). The snapshot was too big for the
# CLI, so the shopper read the plan links from two browser_find results and
# called browser_navigate on the Team link's href instead of clicking it.

FIXTURES = Path(__file__).parent / "fixtures"
DF_SITE = "https://designforge-pro.whop.site/"
DF_TEAM = "https://whop.com/designforge-pro-2627/team-bd"


def _designforge_calls():
    lines = (FIXTURES / "browser_designforge_team_navigate.jsonl").read_text().splitlines()
    return lines, browser.calls_from_run(parse_stream(lines))


def test_real_transcript_navigate_to_an_href_from_find_is_the_decision():
    _, calls = _designforge_calls()
    steps, metas = browser.build_steps(calls)
    assert [browser.short_tool(s.tool) for s in steps] == [
        "browser_navigate", "browser_snapshot", "browser_find", "browser_evaluate",
        "browser_find", "browser_navigate"]
    assert [m.decision for m in metas] == [False] * 5 + [True]
    s, m = steps[5], metas[5]
    assert s.clicked_text == "Get Team" and m.aria_ref == "e2060" and m.href == DF_TEAM
    assert m.page_url == DF_SITE and s.url == DF_TEAM + "/"
    # the Team card (its heading came from one find block, the link from the next)
    assert "Team" in m.context and "$499 per year" in m.context and "One plan for a group" in m.context
    assert "Pro Annual" not in m.context and m.reproducible


def test_extract_calls_skips_events_whose_message_is_a_string():
    lines, calls = _designforge_calls()
    events = [json.loads(l) for l in lines]
    assert any(isinstance(e.get("message"), str) for e in events)  # the permission-denial event
    got = browser.extract_calls(events)
    assert [(c.name, c.result, c.is_error) for c in got] == [(c.name, c.result, c.is_error) for c in calls]
    assert got[3].is_error  # browser_evaluate was denied


def test_real_transcript_schedules_a_capture_of_the_page_it_navigated_from(tmp_path):
    _, calls = _designforge_calls()
    steps, metas = browser.build_steps(calls)
    batches = []

    def capture(jobs, out_dir):
        batches.append(jobs)
        return {sid: str(out_dir / f"{sid}.json") for _, sid in jobs}

    assert browser.capture_decisions(steps, metas, tmp_path, capture) == 1
    assert batches == [[(DF_SITE, "step06")]]
    assert steps[5].snapshot == str(tmp_path / "snapshots" / "step06.json")


FIND = f"""### Result
Found 3 matches for /Starter|Buy/i:

- generic [ref=e2]:
  - main [ref=e7]:
    - generic [ref=e26]:
      - article [ref=e27]:
        - heading "Starter Plan" [level=3] [ref=e28]
        - paragraph [ref=e29]:
          ...

----

- generic [ref=e2]:
  - main [ref=e7]:
    - generic [ref=e26]:
      - article [ref=e27]:
        ...
        - link "Buy Now" [ref=e33] [cursor=pointer]:
          - /url: {STARTER}?_swuid=abc
      - 'link "Next: Plans" [ref=e50] [cursor=pointer]':
        - /url: "#plans"
"""


def test_find_blocks_merge_into_one_tree():
    aria = browser.AriaIndex()
    aria.update_find(FIND)
    assert aria.nodes["e27"].children == ["e28", "e29", "e33"]
    assert "Starter Plan" in aria.context("e33")
    assert aria.nodes["e50"].label == "Next: Plans" and aria.nodes["e50"].url == "#plans"


def test_find_link_ignores_query_and_slash_but_prefers_exact():
    aria = browser.AriaIndex()
    aria.update_find(FIND)
    assert aria.find_link(STARTER + "/", SITE).ref == "e33"  # href has ?_swuid=abc
    aria.update('- link "Exact" [ref=e60]:\n  - /url: ' + STARTER + "\n")
    assert aria.find_link(STARTER, SITE).ref == "e60"


def test_navigate_after_find_is_a_decision_and_unrelated_navigate_is_not():
    calls = [
        call("browser_navigate", {"url": SITE}, NAV),
        call("browser_find", {"regex": "Buy"}, FIND),
        call("browser_navigate", {"url": STARTER}, click_result(STARTER)),
    ]
    steps, metas = browser.build_steps(calls)
    assert metas[2].decision and steps[2].clicked_text == "Buy Now" and metas[2].aria_ref == "e33"
    assert "Starter Plan" in metas[2].context

    calls[2] = call("browser_navigate", {"url": "https://example.com/elsewhere"}, NAV)
    _, metas = browser.build_steps(calls)
    assert not metas[2].decision


def test_links_are_looked_up_on_the_page_the_shopper_is_on():
    # a link read on the store page does not make a navigate from another page a choice
    calls = [
        call("browser_navigate", {"url": SITE}, NAV),
        call("browser_snapshot", {}, SNAP),
        call("browser_navigate", {"url": STARTER}, click_result(STARTER)),
        call("browser_navigate", {"url": PREMIUM}, click_result(PREMIUM)),
    ]
    _, metas = browser.build_steps(calls)
    assert metas[2].decision and not metas[3].decision


def test_navigate_to_a_link_seen_in_an_unfenced_find_result_is_a_decision():
    find_result = ('    - list [ref=e2050]:\n'
                   '            - listitem [ref=e2051]: Team access tier\n'
                   '          - link "Get Team" [ref=e2060] [cursor=pointer]:\n'
                   '            - /url: https://whop.com/designforge-pro-2627/team-bd\n')
    calls = [
        call("browser_navigate", {"url": SITE}, NAV),
        call("browser_find", {"query": "team"}, find_result),
        call("browser_navigate", {"url": "https://whop.com/designforge-pro-2627/team-bd"},
             click_result("https://whop.com/designforge-pro-2627/team-bd")),
    ]
    steps, metas = browser.build_steps(calls)
    assert metas[2].decision and steps[2].clicked_text == "Get Team" and metas[2].aria_ref == "e2060"
