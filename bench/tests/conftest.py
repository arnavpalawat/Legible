"""WhopBench test fixtures. Offline: the claude CLI and the store MCP are mocked."""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def fixture_text():
    def read(name: str) -> str:
        return (FIXTURES / name).read_text()

    return read


@pytest.fixture
def fake_cli(monkeypatch: pytest.MonkeyPatch, fixture_text):
    """Replace the CLI subprocess with a recorded stream-json transcript.

    Returns a list that collects each (cmd, cwd, env) the harness would have run."""
    calls: list[dict] = []

    def install(name: str, timed_out: bool = False, stderr: str = ""):
        def _spawn(cmd, cwd, env, timeout):
            calls.append({"cmd": cmd, "cwd": cwd, "env": env, "timeout": timeout})
            return fixture_text(name), stderr, timed_out

        monkeypatch.setattr("bench.harness._spawn", _spawn)
        return calls

    return install
