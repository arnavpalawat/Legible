"""bench.modal_shopper: the shopper's claude -p runs on Modal by default (no network or Modal here: mocks)."""

from __future__ import annotations

import json
import sys
import time

import pytest

from bench import browser, harness, modal_shopper
from bench.fixpass import runner as R


def _stream(final="CHECKOUT: none\nPLAN: Desk Kit", tools=1):
    ev = []
    for i in range(tools):
        ev.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{i}", "name": "mcp__playwright__browser_snapshot", "input": {}}]}})
        ev.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "content": "- Page URL: http://127.0.0.1:8010/"}]}})
    ev.append({"type": "result", "subtype": "success", "result": final, "usage": {"input_tokens": 10,
                                                                                    "output_tokens": 2},
               "num_turns": tools, "total_cost_usd": 0.01})
    return "\n".join(json.dumps(e) for e in ev) + "\n"


class FakeFn:
    def __init__(self, reply=None, exc=None):
        self.calls, self.reply, self.exc = [], reply, exc

    def remote(self, cmd, timeout):
        self.calls.append((cmd, timeout))
        if self.exc:
            raise self.exc
        return self.reply


def test_backend_defaults_to_modal(monkeypatch):
    monkeypatch.delenv("SHOPPER_BACKEND", raising=False)
    assert modal_shopper.backend() == "modal"
    monkeypatch.setenv("SHOPPER_BACKEND", "local")
    assert modal_shopper.backend() == "local" and modal_shopper.max_parallel() == harness.MAX_PARALLEL
    monkeypatch.setenv("SHOPPER_BACKEND", "mac")
    with pytest.raises(ValueError):
        modal_shopper.backend()


def test_same_command_as_the_local_harness(tmp_path):
    fn = FakeFn({"stdout": _stream(tools=2), "stderr": "", "timed_out": False, "seconds": 3.0, "returncode": 0})
    shop = modal_shopper.ModalShopper(fn=fn)
    kw = dict(system_prompt=browser.SYSTEM_PROMPT, task_prompt="find clips", mcp_config={"mcpServers": {}},
              allowed_tools=browser.ALLOWED_TOOLS, model="claude-sonnet-5-5", max_turns=30, timeout=600.0,
              transcript_path=tmp_path / "s.jsonl")
    run = shop(**kw)
    cmd, timeout = fn.calls[0]
    assert cmd == harness.build_command(kw["system_prompt"], "find clips", {"mcpServers": {}},
                                        list(browser.ALLOWED_TOOLS), "claude-sonnet-5-5", 30, "claude")
    assert timeout == 600.0
    assert len(run.steps) == 2 and run.error == "" and "Desk Kit" in run.final_text and run.seconds == 3.0
    assert (tmp_path / "s.jsonl").read_text() == fn.reply["stdout"]


def test_timeout_and_modal_failure_are_errors_with_no_steps():
    t = modal_shopper.ModalShopper(fn=FakeFn({"stdout": "", "stderr": "", "timed_out": True, "seconds": 600}))
    assert t(task_prompt="x").error == "timeout"
    m = modal_shopper.ModalShopper(fn=FakeFn(exc=RuntimeError("container lost")))
    run = m(task_prompt="x")
    assert run.error.startswith("cli: modal: RuntimeError") and run.steps == []


def test_auth_failure_stops_the_grid():
    s = modal_shopper.ModalShopper(fn=FakeFn({"stdout": "", "stderr": "auth: CLAUDE_CODE_OAUTH_TOKEN is empty",
                                              "timed_out": False, "seconds": 0}))
    with pytest.raises(harness.AuthError):
        s(task_prompt="x")


def test_not_started_and_extra_env_refused():
    with pytest.raises(RuntimeError):
        modal_shopper.ModalShopper()(task_prompt="x")
    with pytest.raises(ValueError):
        modal_shopper.ModalShopper(fn=FakeFn({}))(task_prompt="x", extra_env={"A": "1"})


def test_spawn_bounded_kills_the_process_group():
    t0 = time.monotonic()
    # the child sleeps 30 s in a grandchild; the timeout must kill both and return quickly
    r = modal_shopper.spawn_bounded([sys.executable, "-c",
                                     "import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time; "
                                     "time.sleep(30)']); print('started', flush=True); import time; time.sleep(30)"],
                                    timeout=1.0)
    assert r["timed_out"] and time.monotonic() - t0 < 20 and "started" in r["stdout"]


def test_default_runner_never_runs_locally_unless_asked(monkeypatch):
    monkeypatch.delenv("SHOPPER_BACKEND", raising=False)
    used = {}

    class Shared:
        def __call__(self, **kw):
            used["modal"] = kw
            return harness.AgentRun()

    monkeypatch.setattr(modal_shopper, "shared_runner", lambda: Shared())
    monkeypatch.setattr(harness, "run_agent", lambda **kw: pytest.fail("local claude -p"))
    browser.default_runner(task_prompt="x")
    assert used["modal"]["task_prompt"] == "x"


def test_run_grid_uses_modal_by_default(monkeypatch, tmp_path):
    """run_grid without a runner asks modal_shopper.make_runner (Modal), and a zero-step Modal failure is recorded
    as an infrastructure run, the same as in every arm."""
    monkeypatch.delenv("SHOPPER_BACKEND", raising=False)
    made = {}

    def make_runner(stack):
        made["stack"] = stack
        return modal_shopper.ModalShopper(fn=FakeFn(exc=RuntimeError("boom")))

    monkeypatch.setattr(modal_shopper, "make_runner", make_runner)

    class B:
        default_runner = staticmethod(lambda **kw: pytest.fail("local runner used"))

        @staticmethod
        def run_dir(out, task, m, r):
            return browser.run_dir(out, task, m, r)

        @staticmethod
        def run_browser_task(task, m, r, out, url, capture, max_turns=30, runner=None):
            return browser.run_browser_task(task, m, r, out, url, capture, runner=runner, max_turns=max_turns)

    import bench.browser_modal as bm
    from contextlib import contextmanager

    @contextmanager
    def fake_remote(**kw):
        yield "https://x/mcp", None

    monkeypatch.setattr(bm, "remote_browser", fake_remote)
    task = {"task_id": "s/t", "store": "s", "url": "http://127.0.0.1:8010/", "prompt": "p", "expected_plan": "x",
            "expected_price": "$1", "accept": ["x"], "shortest_turns": {}}
    rows = R.run_grid([task], repeats=2, models=["m"], out=tmp_path, browser=B, pause=0)
    assert "stack" in made and len(rows) == 2
    from bench.fixpass import confirm as CF
    assert all(CF.is_infra(r) for r in rows)
