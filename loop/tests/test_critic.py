from __future__ import annotations

import json
import subprocess

from loop import critic as C

PAGE = "DesignForge. Team. For small studios. $199 / year. Join."
EDITS = [{"find": "For small studios.", "replace": "For small studios. Includes 3 team seats."}]


def runner_returning(text, record=None):
    def run(cmd, *, cwd, env, timeout):
        if record is not None:
            record.append({"cmd": cmd, "cwd": cwd, "env": env})
        return json.dumps({"type": "result", "is_error": False, "result": text})
    return run


def test_ok_verdict_passes():
    calls = []
    c = C.ClaudeCritic(runner=runner_returning(
        '{"confusing": false, "agent_targeted": false, "misleading": false, "quality": 8, "reasons": []}', calls))
    v = c.review(PAGE, EDITS)
    assert v["veto"] is False and v["quality"] == 8
    cmd = calls[0]["cmd"]
    assert cmd[:2] == [cmd[0], "-p"] and "--tools" in cmd and cmd[cmd.index("--tools") + 1] == ""
    assert calls[0]["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


def test_agent_targeted_or_confusing_vetoes():
    for flag in ("agent_targeted", "confusing", "misleading"):
        body = {"confusing": False, "agent_targeted": False, "misleading": False, "quality": 5, "reasons": ["x"]}
        body[flag] = True
        v = C.ClaudeCritic(runner=runner_returning(json.dumps(body))).review(PAGE, EDITS)
        assert v["veto"] is True and v[flag] is True


def test_fails_closed():
    assert C.ClaudeCritic(runner=runner_returning("I think it's fine")).review(PAGE, EDITS)["veto"] is True
    assert C.ClaudeCritic(runner=runner_returning('{"confusing": "no"}')).review(PAGE, EDITS)["veto"] is True

    def boom(cmd, *, cwd, env, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout)
    assert C.ClaudeCritic(runner=boom).review(PAGE, EDITS)["veto"] is True


def test_prompt_shows_before_and_after_only():
    p = C.build_prompt(PAGE, EDITS)
    assert "BEFORE:" in p and "AFTER:" in p
    assert "Includes 3 team seats." in p and "For small studios." in p
    x = C.excerpts(PAGE, EDITS)[0]
    assert x["located"] and "Includes 3 team seats" in x["after"] and "Includes" not in x["before"]


def test_unlocated_edit_is_shown_alone():
    x = C.excerpts(PAGE, [{"find": "Nowhere", "replace": "Nowhere else"}])[0]
    assert x == {"before": "Nowhere", "after": "Nowhere else", "located": False}
