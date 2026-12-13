"""Relaxed modes may skip optional checks, never the hard rules or the proof before shipping."""
import pytest

from loop import __main__ as cli


def test_ship_with_skip_confirm_is_refused():
    with pytest.raises(SystemExit):
        cli.parse_args(["--url", "https://x.whop.site/", "--out", "/tmp/o", "--ship", "--skip-confirm"])


def test_guardrail_blocks_cannot_be_relaxed():
    src = open("loop/orchestrator.py").read()
    assert "ignoring" not in src or "guardrail block" not in src
    assert "guardrails_overridden" in src


def test_ship_refused_in_orchestrator_when_unconfirmed():
    src = open("loop/orchestrator.py").read()
    assert "ship refused: --skip-confirm" in src


def test_ship_with_relaxed_guardrails_is_refused():
    with pytest.raises(SystemExit):
        cli.parse_args(["--url", "https://x.whop.site/", "--out", "/tmp/o", "--ship", "--relaxed-guardrails"])


def test_relaxed_override_has_its_own_outcome_and_never_ships():
    src = open("loop/orchestrator.py").read()
    assert 'done("accepted_guardrails_overridden"' in src
    assert "a fix that failed the loop guardrails never ships" in src


def test_public_server_cannot_relax_guardrails():
    src = open("loop/modal_server.py").read()
    assert 'description="1 to relax guardrails"' not in src and "relaxed_guardrails=False" in src
