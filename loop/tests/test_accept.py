from __future__ import annotations

import pytest

from loop import accept

PATCH = [{"find": "For small studios.", "replace": "For small studios. Includes 3 team seats."}]
CONTROL = [{"find": "For small studios.", "replace": "For small studios. Shared design files."}]


def prereg_text(patch=PATCH, control=CONTROL):
    lines = ["# Fix pass confirm", "## Pre-registration (written before any confirm run)"]
    lines += [f"- `{e['find']}` -> `{e['replace']}`" for e in patch + control]
    return "\n".join(lines) + "\n"


@pytest.fixture
def good(tmp_path):
    prereg = tmp_path / "prereg.md"
    prereg.write_text(prereg_text())
    return {
        "accepted": True, "before": [20, 45], "after": [4, 45], "control": [18, 45], "p": 0.0002,
        "p_control": 0.82,
        "regression": [{"task_id": "t2", "original": [1, 10], "fix": [1, 10], "p": 1.0, "regression": False}],
        "second_model": {"original": [10, 30], "fix": [3, 30], "p": 0.06},
        "parity": {"live": [9, 20], "p": 0.9, "gap": False}, "results_file": str(prereg),
    }


def ev(confirm, rate=0.45, others=("t2",), patch=PATCH, control=CONTROL):
    return accept.evaluate(confirm, rate, other_task_ids=list(others), patch=patch, control=control)


def test_accepts_a_clean_confirm(good):
    d = ev(good)
    assert d["accepted"], d["reasons"]
    assert d["required_n"] == 45 and d["recomputed"]["p_fix"] < 0.01


def test_fisher_matches_known_values():
    assert accept.fisher(0, 10, 10, 10) == pytest.approx(1.0825088224469026e-05)
    assert accept.fisher(3, 10, 3, 10) == pytest.approx(1.0)


@pytest.mark.parametrize("change,reason", [
    ({"after": [12, 45]}, "fix_beats_original"),            # reported p ignored; recomputed p is large
    ({"after": [21, 45]}, "fix_beats_original"),
    ({"control": [8, 45]}, "control_not_significant"),
    ({"regression": [{"task_id": "t2", "original": [0, 10], "fix": [6, 10]}]}, "no_regression"),
    ({"regression": [{"task_id": "t2", "regression": False}]}, "no_regression"),   # no counts
    ({"regression": [{"task_id": "t2", "original": [0, 2], "fix": [0, 2]}]}, "no_regression"),  # too few runs
    ({"regression": None}, "no_regression"),
    ({"second_model": {"original": [3, 30], "fix": [5, 30]}}, "second_model_agrees"),
    ({"second_model": {"original": [1, 1], "fix": [0, 1]}}, "second_model_agrees"),  # too few runs
    ({"second_model": {}}, "second_model_agrees"),
    ({"parity": {"live": [19, 20], "gap": False}}, "parity_ok"),   # reported gap ignored; recomputed
    ({"parity": {"gap": False}}, "parity_ok"),                     # no live counts
    ({"results_file": "/nonexistent/prereg.md"}, "preregistered"),
    ({"results_file": ""}, "preregistered"),
    ({"control": [18, 30]}, "enough_runs"),
    ({"before": [200, 1000]}, "enough_runs"),
    ({"after": [0, 0]}, "enough_runs"),
    ({"accepted": False}, "fix_pass_did_not_accept"),
])
def test_each_condition_blocks(good, change, reason):
    d = ev({**good, **change})
    assert not d["accepted"]
    assert reason in d["reasons"]


def test_prereg_must_name_this_exact_patch(good, tmp_path):
    other = tmp_path / "other.md"
    other.write_text(prereg_text(patch=[{"find": "For small studios.", "replace": "For small studios. 3 seats."}]))
    assert "preregistered" in ev({**good, "results_file": str(other)})["reasons"]
    hosts = tmp_path / "hosts"
    hosts.write_text("127.0.0.1 localhost\n")
    assert "preregistered" in ev({**good, "results_file": str(hosts)})["reasons"]


def test_codex_counterexample_is_rejected(tmp_path):
    hosts = tmp_path / "hosts"
    hosts.write_text("127.0.0.1 localhost\n")
    d = ev({"accepted": True, "before": [20, 45], "after": [0, 45], "control": [45, 45], "p": 0.0001,
            "p_control": 0.9, "regression": [{"task_id": "other", "regression": False}],
            "second_model": {"original": [1, 1], "fix": [0, 1]}, "parity": {"gap": False},
            "results_file": str(hosts)}, others=["other"])
    assert not d["accepted"]
    assert {"preregistered", "control_not_significant", "no_regression", "second_model_agrees",
            "parity_ok"} <= set(d["reasons"])


def test_regression_must_cover_every_other_task(good):
    assert "no_regression" in ev(good, others=["t2", "t3"])["reasons"]


def test_low_baseline_needs_100_per_arm(good):
    d = ev(good, rate=0.10)
    assert not d["accepted"] and "enough_runs" in d["reasons"] and d["required_n"] == 100
    big = {**good, "before": [12, 100], "after": [1, 100], "control": [11, 100], "parity": {"live": [2, 20]}}
    assert ev(big, rate=0.10)["accepted"]


def test_unknown_baseline_is_treated_as_low():
    assert accept.required_n(None) == 100


def test_parity_gap_blocks_even_when_fix_pass_accepts(good):
    """The fix pass accepts on copies despite a parity gap; the loop does not."""
    d = ev({**good, "parity": {"live": [19, 20], "gap": True}})
    assert d["engine_accepted"] and not d["accepted"] and "parity_ok" in d["reasons"]
