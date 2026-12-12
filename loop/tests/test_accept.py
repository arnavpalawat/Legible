from __future__ import annotations

import pytest

from loop import accept


@pytest.fixture
def good(tmp_path):
    prereg = tmp_path / "prereg.md"
    prereg.write_text("plan\n")
    return {
        "accepted": True, "before": [20, 45], "after": [4, 45], "control": [18, 45], "p": 0.0002,
        "p_control": 0.82, "regression": [{"task_id": "t2", "regression": False}],
        "second_model": {"original": [10, 30], "fix": [3, 30], "p": 0.06},
        "parity": {"live": [9, 20], "p": 0.9, "gap": False}, "results_file": str(prereg),
    }


def test_accepts_a_clean_confirm(good):
    d = accept.evaluate(good, 0.45, other_task_ids=["t2"])
    assert d["accepted"], d["reasons"]
    assert d["required_n"] == 45


@pytest.mark.parametrize("change,reason", [
    ({"p": 0.02}, "fix_beats_original"),
    ({"after": [21, 45]}, "fix_beats_original"),
    ({"p_control": 0.03}, "control_not_significant"),
    ({"regression": [{"task_id": "t2", "regression": True}]}, "no_regression"),
    ({"regression": [{"task_id": "t2"}]}, "no_regression"),
    ({"regression": None}, "no_regression"),
    ({"second_model": {"original": [3, 30], "fix": [5, 30]}}, "second_model_agrees"),
    ({"second_model": {}}, "second_model_agrees"),
    ({"parity": {"live": [1, 20], "p": 0.001, "gap": True}}, "parity_ok"),
    ({"parity": {}}, "parity_ok"),
    ({"results_file": "/nonexistent/prereg.md"}, "preregistered"),
    ({"results_file": ""}, "preregistered"),
    ({"control": [18, 30]}, "enough_runs"),
    ({"after": [0, 0]}, "enough_runs"),
    ({"accepted": False}, "fix_pass_did_not_accept"),
])
def test_each_condition_blocks(good, change, reason):
    d = accept.evaluate({**good, **change}, 0.45, other_task_ids=["t2"])
    assert not d["accepted"]
    assert reason in d["reasons"]


def test_regression_must_cover_every_other_task(good):
    d = accept.evaluate(good, 0.45, other_task_ids=["t2", "t3"])
    assert "no_regression" in d["reasons"]


def test_low_baseline_needs_100_per_arm(good):
    d = accept.evaluate(good, 0.10, other_task_ids=["t2"])
    assert not d["accepted"] and "enough_runs" in d["reasons"] and d["required_n"] == 100
    big = {**good, "before": [12, 100], "after": [1, 100], "control": [11, 100]}
    assert accept.evaluate(big, 0.10, other_task_ids=["t2"])["accepted"]


def test_unknown_baseline_is_treated_as_low(good):
    assert accept.required_n(None) == 100


def test_parity_gap_blocks_even_when_fix_pass_accepts(good):
    """The fix pass accepts on copies despite a parity gap; the loop does not."""
    d = accept.evaluate({**good, "parity": {"gap": True}}, 0.45, other_task_ids=["t2"])
    assert d["engine_accepted"] and not d["accepted"]
