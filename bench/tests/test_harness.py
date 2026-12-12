import json

import pytest

from bench import harness


def test_parse_success_counts_every_tool_call(fixture_text):
    run = harness.parse_stream(fixture_text("glowup_cheapest_success.jsonl").splitlines())
    assert [s.tool for s in run.steps] == [
        "mcp__store__search_products",
        "mcp__store__list_plans",
        "mcp__store__list_plans",
        "mcp__store__create_checkout_link",
    ]
    assert [s.n for s in run.steps] == [1, 2, 3, 4]
    assert run.steps[3].args == {"plan_id": "plan_sB4o2dIUETeHb"}
    assert all(s.result_chars > 0 for s in run.steps)
    assert "plan_sB4o2dIUETeHb" in run.results[3]
    assert run.usage["input_tokens"] == 1200 + 3000 + 8000
    assert run.usage["output_tokens"] == 450
    assert run.usage["cost_usd"] == pytest.approx(0.0412)
    assert run.final_text.startswith("The cheapest program")
    assert run.error == ""


def test_tuple_unpacking_matches_contract(fixture_text):
    steps, final_text, usage, seconds, error = harness.parse_stream(
        fixture_text("glowup_cheapest_success.jsonl").splitlines()
    )
    assert len(steps) == 4 and usage["output_tokens"] == 450 and error == ""


def test_max_turns_and_tool_error(fixture_text):
    run = harness.parse_stream(fixture_text("max_turns.jsonl").splitlines())
    assert run.error == "max_turns"
    assert run.result_errors == [True, False]


def test_missing_result_event_is_cli_error():
    run = harness.parse_stream(['{"type":"system","subtype":"init"}', "not json"])
    assert run.error.startswith("cli:")


def test_run_agent_command_locks_tools_down(fake_cli):
    calls = fake_cli("glowup_cheapest_success.jsonl")
    cfg = harness.mcp_server_config("store", "https://example.test/mcp/x")
    tools = harness.mcp_tool_names("store", ["search_products", "list_plans"])
    run = harness.run_agent("SYS", "TASK", cfg, tools, model="claude-sonnet-5-5", max_turns=7, timeout=9)
    assert len(run.steps) == 4
    cmd = calls[0]["cmd"]
    flag = lambda f: cmd[cmd.index(f) + 1]
    assert flag("--tools") == ""
    assert flag("--allowedTools") == "mcp__store__search_products,mcp__store__list_plans"
    assert "--strict-mcp-config" in cmd
    assert flag("--permission-mode") == "dontAsk"
    assert flag("--max-turns") == "7"
    assert flag("--system-prompt") == "SYS"
    assert json.loads(flag("--mcp-config"))["mcpServers"]["store"] == {"type": "http", "url": "https://example.test/mcp/x"}
    assert calls[0]["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    assert "whopbench-" in calls[0]["cwd"]


def test_remote_sse_config_passes_through(fake_cli):
    calls = fake_cli("glowup_cheapest_success.jsonl")
    cfg = harness.mcp_server_config("browser", "https://modal.example/sse", transport="sse", headers={"X-K": "v"})
    harness.run_agent("S", "T", cfg, ["mcp__browser__navigate"])
    sent = json.loads(calls[0]["cmd"][calls[0]["cmd"].index("--mcp-config") + 1])
    assert sent["mcpServers"]["browser"] == {"type": "sse", "url": "https://modal.example/sse", "headers": {"X-K": "v"}}


def test_timeout_keeps_partial_steps(fake_cli):
    fake_cli("max_turns.jsonl", timed_out=True)
    run = harness.run_agent("S", "T", {}, [], timeout=1)
    assert run.error == "timeout" and len(run.steps) == 2


def test_auth_failure_raises(fake_cli):
    fake_cli("auth_error.jsonl")
    with pytest.raises(harness.AuthError):
        harness.run_agent("S", "T", {}, [])


def test_transcript_written(fake_cli, tmp_path):
    fake_cli("glowup_cheapest_success.jsonl")
    p = tmp_path / "raw" / "a.jsonl"
    harness.run_agent("S", "T", {}, [], transcript_path=p)
    assert p.read_text().count("\n") >= 5


def test_short_tool_name():
    assert harness.short_tool_name("mcp__store__list_plans") == "list_plans"
    assert harness.short_tool_name("browser_click") == "browser_click"


def test_browser_style_keyword_call(fake_cli, tmp_path):
    """bench/browser.py calls run_agent(prompt=, mcp_config=<file path>, cwd=, transcript=) and reads flat fields."""
    calls = fake_cli("glowup_cheapest_success.jsonl")
    cfg = tmp_path / "mcp.json"
    cfg.write_text("{}")
    run = harness.run_agent(prompt="TASK", system_prompt="S", mcp_config=str(cfg), allowed_tools=["a"],
                            model="m", max_turns=3, cwd=str(tmp_path), transcript=str(tmp_path / "s.jsonl"))
    cmd = calls[0]["cmd"]
    assert cmd[cmd.index("-p") + 1] == "TASK" and cmd[cmd.index("--mcp-config") + 1] == str(cfg)
    assert calls[0]["cwd"] == str(tmp_path) and tmp_path.exists()
    assert (tmp_path / "s.jsonl").exists()
    assert run.final_answer.startswith("The cheapest") and run.input_tokens == 12200 and run.output_tokens == 450
    assert run.cost_usd > 0 and run.events[0]["type"] == "system" and run.events[-1]["type"] == "result"
