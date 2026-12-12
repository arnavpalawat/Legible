from __future__ import annotations

import json
from pathlib import Path

import pytest

from loop import accept, prereg as P

TID = "t1"
PATCH = [{"find": "For small studios.", "replace": "For small studios. Includes 3 team seats."}]
CONTROL = [{"find": "For small studios.", "replace": "For small studios. Shared design files."}]
M1, M2 = "claude-sonnet-5-5", "claude-haiku-5-5"


def rows(arm, base, fails, n, model=M1):
    return [{"arm": arm, "base_task": base, "model": model, "repeat": i, "success": i >= fails} for i in range(n)]


def make_evidence(o=20, f=4, c=18, n=45, reg=(("t2", 1, 1),), m2=(10, 3), patch=PATCH, control=CONTROL):
    main = rows("original", TID, o, n) + rows("fix", TID, f, n) + rows("control", TID, c, n)
    rg = [r for tid, ko, kf in reg for r in rows("original", tid, ko, 10) + rows("fix", tid, kf, 10)]
    mm = rows("original", TID, m2[0], 30, M2) + rows("fix", TID, m2[1], 30, M2)
    return {"fix_file": {"fix": patch, "control": control}, "rows": {"main": main, "regression": rg, "model2": mm}}


def make_prereg(tmp_path, *, n=45, others=("t2",), live=(9, 20), patch=PATCH, control=CONTROL, absent=True):
    w = P.write(tmp_path, task_id=TID, store_url="https://x.whop.site", patch=patch, control=control,
                n_per_arm=n, n_regression_per_arm=10, n_model2_per_arm=30, other_task_ids=list(others),
                live=list(live), alphas=accept.ALPHAS, evidence_dir=str(tmp_path / "ev"),
                evidence_dir_absent=absent)
    return {"path": w["path"], "sha256": w["sha256"]}


def ev(rec, evidence, engine_accepted=True, patch=PATCH, control=CONTROL):
    return accept.evaluate(rec, evidence, task_id=TID, patch=patch, control=control, engine_accepted=engine_accepted)


def test_accepts_a_clean_confirm(tmp_path):
    d = ev(make_prereg(tmp_path), make_evidence())
    assert d["accepted"], d["reasons"]
    assert d["required_n"] == 45 and d["counts"]["p_fix"] < 0.01 and d["evidence_sha256"]


def test_fisher_matches_known_values():
    assert accept.fisher(0, 10, 10, 10) == pytest.approx(1.0825088224469026e-05)
    assert accept.fisher(3, 10, 3, 10) == pytest.approx(1.0)


@pytest.mark.parametrize("kw,reason", [
    ({"f": 12}, "fix_beats_original"),
    ({"f": 21}, "fix_beats_original"),
    ({"c": 8}, "control_not_significant"),
    ({"reg": (("t2", 0, 6),)}, "no_regression"),
    ({"reg": ()}, "no_regression"),
    ({"m2": (3, 5)}, "second_model_agrees"),
    ({"n": 44}, "runs_as_planned"),
    ({"n": 90}, "runs_as_planned"),
])
def test_each_condition_blocks(tmp_path, kw, reason):
    d = ev(make_prereg(tmp_path), make_evidence(**kw))
    assert not d["accepted"] and reason in d["reasons"], d["reasons"]


def test_counts_come_from_rows_not_a_summary(tmp_path):
    """There is no summary input at all: a reported p-value or count cannot be passed in."""
    e = make_evidence(f=12)
    d = ev(make_prereg(tmp_path), e)
    assert d["counts"]["fix"] == [12, 45] and "fix_beats_original" in d["reasons"]


def test_no_prereg_record_rejects(tmp_path):
    assert "preregistered" in ev(None, make_evidence())["reasons"]
    assert "preregistered" in ev({"path": str(tmp_path / "missing.json"), "sha256": "0" * 64},
                                 make_evidence())["reasons"]


def test_edited_prereg_file_rejects(tmp_path):
    rec = make_prereg(tmp_path)
    plan = json.loads(Path(rec["path"]).read_text())
    plan["n_per_arm"] = 44
    Path(rec["path"]).write_text(json.dumps(plan))
    d = ev(rec, make_evidence())
    assert not d["accepted"] and "preregistered" in d["reasons"]


def test_prereg_for_a_different_patch_rejects(tmp_path):
    other = [{"find": "For small studios.", "replace": "For small studios. 3 seats."}]
    d = ev(make_prereg(tmp_path, patch=other), make_evidence())
    assert "preregistered" in d["reasons"]


def test_fix_file_differs_from_vetted_patch_rejects(tmp_path):
    """The fix pass actually ran a different fix than the one the loop vetted and pre-registered."""
    ran = [{"find": "For small studios.", "replace": "For small studios. 9 seats."}]
    d = ev(make_prereg(tmp_path), make_evidence(patch=ran))
    assert "preregistered" in d["reasons"]


def test_evidence_dir_existing_before_prereg_rejects(tmp_path):
    assert "preregistered" in ev(make_prereg(tmp_path, absent=False), make_evidence())["reasons"]


def test_foreign_rows_reject(tmp_path):
    e = make_evidence()
    e["rows"]["main"] += rows("original", "t9", 0, 1)
    assert "runs_as_planned" in ev(make_prereg(tmp_path), e)["reasons"]


def test_same_model_for_second_model_rejects(tmp_path):
    e = make_evidence()
    for r in e["rows"]["model2"]:
        r["model"] = M1
    assert "runs_as_planned" in ev(make_prereg(tmp_path), e)["reasons"]


def test_regression_must_cover_every_planned_other_task(tmp_path):
    d = ev(make_prereg(tmp_path, others=("t2", "t3")), make_evidence())
    assert {"no_regression", "runs_as_planned"} <= set(d["reasons"])


def test_low_baseline_needs_100_per_arm(tmp_path):
    d = ev(make_prereg(tmp_path, n=45, live=(2, 20)), make_evidence(o=12, f=1, c=11, n=45))
    assert not d["accepted"] and "planned_n" in d["reasons"] and d["required_n"] == 100
    ok = ev(make_prereg(tmp_path, n=100, live=(2, 20)), make_evidence(o=12, f=1, c=11, n=100))
    assert ok["accepted"], ok["reasons"]


def test_unknown_baseline_is_treated_as_low():
    assert accept.required_n(None) == 100


def test_parity_gap_blocks_even_when_fix_pass_accepts(tmp_path):
    d = ev(make_prereg(tmp_path, live=(19, 20)), make_evidence())
    assert d["engine_accepted"] and not d["accepted"] and "parity_ok" in d["reasons"]


def test_fix_pass_rejection_blocks(tmp_path):
    assert "fix_pass_did_not_accept" in ev(make_prereg(tmp_path), make_evidence(), engine_accepted=False)["reasons"]


def test_no_evidence_rejects(tmp_path):
    d = ev(make_prereg(tmp_path), None)
    assert not d["accepted"] and "runs_as_planned" in d["reasons"]


def test_duplicated_rows_do_not_count_as_runs(tmp_path):
    """Codex: replaying one run 45 times must not pass as 45 runs."""
    e = make_evidence()
    for r in e["rows"]["main"]:
        r["repeat"] = 0
    assert "runs_as_planned" in ev(make_prereg(tmp_path), e)["reasons"]
    e = make_evidence()
    e["rows"]["model2"][1]["repeat"] = "1"
    assert "runs_as_planned" in ev(make_prereg(tmp_path), e)["reasons"]
