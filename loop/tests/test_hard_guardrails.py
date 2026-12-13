"""Relaxed modes may skip optional checks, never the hard rules or the proof before shipping."""
import pytest

from loop import __main__ as cli


def test_ship_with_skip_confirm_is_refused():
    with pytest.raises(SystemExit):
        cli.parse_args(["--url", "https://x.whop.site/", "--out", "/tmp/o", "--ship", "--skip-confirm"])


def test_guardrail_blocks_cannot_be_relaxed():
    src = open("loop/orchestrator.py").read()
    assert "ignoring" not in src or "guardrail block" not in src
    assert 'if blocking:\n            return reject("rejected", blocking)' in src


def test_ship_refused_in_orchestrator_when_unconfirmed():
    src = open("loop/orchestrator.py").read()
    assert "ship refused: --skip-confirm" in src
