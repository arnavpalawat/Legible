import json

import pytest

from bench import mcp_channel, run


@pytest.fixture(autouse=True)
def _offline_preflight(monkeypatch):
    mcp_channel.preflight.cache_clear()
    monkeypatch.setattr(mcp_channel, "_rpc", lambda *a, **k: {
        "result": {"content": [{"type": "text", "text": '{"total_matches":2,"products":[{},{}]}'}]}})
    yield
    mcp_channel.preflight.cache_clear()


def test_cli_end_to_end_offline(fake_cli, tmp_path):
    calls = fake_cli("glowup_cheapest_success.jsonl")
    out = tmp_path / "out"
    code = run.main(["--channels", "mcp", "--tasks", "glowup-fitness/cheapest-program",
                     "--repeats", "2", "--pause", "0", "--out", str(out), "--summary", str(tmp_path / "res" / "s")])
    assert code == 0 and len(calls) == 2
    rows = [json.loads(l) for l in (out / "runs.jsonl").read_text().splitlines()]
    assert [r["success"] for r in rows] == [True, True] and rows[0]["friction"] == 1.0
    assert (out / "report.md").exists() and (tmp_path / "res" / "s.md").exists()
    assert len(list((out / "raw").glob("*.jsonl"))) == 2


def test_auth_failure_stops_the_batch(fake_cli, tmp_path):
    calls = fake_cli("auth_error.jsonl")
    code = run.main(["--channels", "mcp", "--stores", "glowup-fitness", "--repeats", "2", "--pause", "0",
                     "--out", str(tmp_path)])
    assert code == 2 and len(calls) == 1


def test_grid_cap_and_dry_run(capsys, tmp_path):
    assert run.main(["--repeats", "5", "--max-runs", "30", "--out", str(tmp_path)]) == 1
    assert run.main(["--repeats", "2", "--dry-run"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 22


def test_missing_browser_channel_is_skipped_with_message(monkeypatch, capsys):
    import importlib

    real = importlib.import_module

    def fake(name, *a, **k):
        if name == "bench.browser":
            raise ImportError("No module named 'bench.browser'")
        return real(name, *a, **k)

    monkeypatch.setattr(importlib, "import_module", fake)
    assert run.load_channel("browser") is None
    assert "not available yet" in capsys.readouterr().err


def test_browser_run_task_adapter_opens_remote_once(monkeypatch, tmp_path):
    import contextlib
    import types

    from bench.schema import RunResult

    opened = []

    @contextlib.contextmanager
    def remote_browser():
        opened.append(1)
        yield ("https://modal.example/mcp", lambda *a, **k: None)

    def run_browser_task(task, model, repeat, out_root, mcp_url, capture, max_turns=30):
        assert mcp_url == "https://modal.example/mcp"
        return RunResult(task_id=task.task_id, channel="browser", model=model, repeat=repeat, success=False,
                         final_answer="", checkout="https://whop.com/codementor-elite/plan-b-17", turns=3)

    import sys
    monkeypatch.setitem(sys.modules, "bench.browser", types.SimpleNamespace(run_browser_task=run_browser_task))
    monkeypatch.setitem(sys.modules, "bench.browser_modal", types.SimpleNamespace(remote_browser=remote_browser))
    code = run.main(["--channels", "browser", "--tasks", "codementor-elite/four-sessions", "--repeats", "2",
                     "--pause", "0", "--out", str(tmp_path)])
    assert code == 0 and opened == [1]
    rows = [json.loads(l) for l in (tmp_path / "runs.jsonl").read_text().splitlines()]
    assert all(r["success"] and r["friction"] == 1.0 for r in rows)


def test_mcp_base_points_the_mcp_channel_elsewhere(fake_cli, tmp_path, monkeypatch):
    monkeypatch.delenv("WHOPBENCH_MCP_BASE", raising=False)
    calls = fake_cli("glowup_cheapest_success.jsonl")
    out = tmp_path / "out"
    code = run.main(["--channels", "mcp", "--tasks", "glowup-fitness/cheapest-program", "--repeats", "1",
                     "--pause", "0", "--out", str(out), "--mcp-base", "http://localhost:8787/mcp/"])
    monkeypatch.delenv("WHOPBENCH_MCP_BASE", raising=False)
    assert code == 0 and len(calls) == 1
    assert "http://localhost:8787/mcp/glowup-fitness-319b" in json.dumps(calls[0])
    assert json.loads((out / "report.json").read_text())["meta"]["mcp_base"] == "http://localhost:8787/mcp/"
