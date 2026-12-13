"""The accept rule (docs/rl-loop.md, "Revision after adversarial review", item 1 and item 5).

The screen only picks candidates. A fix is ACCEPTED only on evidence bound to the loop's own pre-registration
(loop/prereg.py), which was written and hashed into trajectory.json before the confirm started:

1. pre-registered      - the plan file still hashes to the recorded sha256; its patch/control hashes equal the
                         patch the loop vetted AND the fix file the fix pass actually ran; the fix pass's run
                         directory did not exist when the plan was written;
2. exactly as planned  - counts are computed here from the fix pass's raw run rows (not from its summary dict):
                         every arm has exactly the planned n (45, or 100 under a 20% baseline), every other task
                         exactly 10 per arm on the original and fix copies, the second model exactly 30 per arm,
                         on a model different from the main one;
3. a real effect       - fix fails less than the original, Fisher fix-vs-original p < 0.01;
4. not a placebo       - the same-size control is not significant against the original (p >= 0.05);
5. not a regression    - no other task fails more on the fix copy with Fisher p < 0.10;
6. model-robust        - the second shopper model is not worse on the fix (fix failure rate <= original);
7. on a faithful copy  - parity: the copy's original arm vs the live screen counts in the plan, Fisher p >= 0.05.

The fix pass's own decision (``accepted``) must also be true; the loop is stricter (it requires parity, and it
never reads the fix pass's counts or p-values). There is no numeric target score anywhere.
"""

from __future__ import annotations

import hashlib
from math import comb

from bench.fixpass import nrule
from loop import prereg as P

ALPHA_FIX = 0.01
ALPHA_CONTROL = 0.05
ALPHA_REGRESSION = 0.10
ALPHA_PARITY = 0.05
ALPHAS = {"fix": ALPHA_FIX, "control": ALPHA_CONTROL, "regression": ALPHA_REGRESSION, "parity": ALPHA_PARITY}
N_PER_ARM = 45
N_PER_ARM_LOW_BASELINE = 100
LOW_BASELINE = 0.20
N_REGRESSION = 10
N_MODEL2 = 30
ARMS = ("original", "fix", "control")


def required_n(screen_failure_rate: float | None) -> int:
    """Runs per arm the pre-registration must use under the active n rule (bench/fixpass/nrule.py; standard:
    45, or 100 under a 20% baseline or an unknown rate)."""
    return nrule.main_n(screen_failure_rate)


def n_regression() -> int:
    return nrule.regression_n()


def n_model2() -> int:
    return nrule.model2_n()


def fisher(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-sided Fisher exact test on [[k1, n1-k1], [k2, n2-k2]] (same definition as bench/fixpass/stats.py)."""
    k = k1 + k2
    total = comb(n1 + n2, k)

    def h(x: int) -> float:
        return comb(n1, x) * comb(n2, k - x) / total

    lo, hi = max(0, k - n2), min(k, n1)
    p_obs = h(k1)
    return min(1.0, sum(q for x in range(lo, hi + 1) if (q := h(x)) <= p_obs * (1 + 1e-7)))


def _count(rows: list[dict], arm: str, base_task: str | None = None) -> tuple[int, int]:
    rs = [r for r in rows if r.get("arm") == arm and (base_task is None or r.get("base_task") == base_task)]
    return sum(r.get("success") is not True for r in rs), len(rs)


def _rate(p: tuple[int, int]) -> float:
    return p[0] / p[1] if p[1] else 1.0


def evidence_sha256(evidence: dict) -> str:
    return hashlib.sha256(P.canonical(evidence)).hexdigest()


def evaluate(prereg_record: dict | None, evidence: dict | None, *, task_id: str, patch: list[dict],
             control: list[dict], engine_accepted: bool) -> dict:
    """Decide on one confirm. *evidence* = {"fix_file": {"fix": [...], "control": [...]},
    "rows": {"main": [...], "regression": [...], "model2": [...]}} as read from the fix pass's files.
    Returns {"accepted", "checks", "reasons", "engine_accepted", "counts", "evidence_sha256"}. Fails closed."""
    plan = P.load_verified(prereg_record)
    ev = evidence if isinstance(evidence, dict) else {}
    rows = ev.get("rows") if isinstance(ev.get("rows"), dict) else {}
    main, reg, m2 = (rows.get(k) or [] for k in ("main", "regression", "model2"))
    ff = ev.get("fix_file") if isinstance(ev.get("fix_file"), dict) else {}

    bound = bool(plan) and plan.get("task_id") == task_id and plan.get("evidence_dir_absent") is True and (
        plan.get("patch_sha256") == P.edits_sha256(patch) == P.edits_sha256(ff.get("fix") or [])
        and plan.get("control_sha256") == P.edits_sha256(control) == P.edits_sha256(ff.get("control") or []))
    plan = plan or {}
    live = plan.get("live") or [0, 0]
    need = required_n(live[0] / live[1] if live and live[1] else None)

    o, f, c = (_count(main, a, task_id) for a in ARMS)
    foreign = [r for r in main if r.get("base_task") != task_id or r.get("arm") not in ARMS]
    # Every row is a distinct run: (part, arm, base task, model, repeat) is unique and repeat is an int, so a
    # replayed or duplicated row cannot count twice.
    keys = [(part, r.get("arm"), r.get("base_task"), r.get("model"), r.get("repeat"))
            for part, rs in (("main", main), ("regression", reg), ("model2", m2)) for r in rs]
    try:
        distinct = len(keys) == len(set(keys)) and all(type(k[4]) is int for k in keys)
    except TypeError:  # unhashable field values: not a well-formed run row
        distinct = False
    main_models = {r.get("model") for r in main}
    m2_models = {r.get("model") for r in m2}
    m2o, m2f = _count(m2, "original", task_id), _count(m2, "fix", task_id)

    p_fix = fisher(f[0], f[1], o[0], o[1]) if o[1] and f[1] else None
    p_ctrl = fisher(c[0], c[1], o[0], o[1]) if o[1] and c[1] else None
    p_par = fisher(o[0], o[1], int(live[0]), int(live[1])) if o[1] and live and live[1] else None

    others = plan.get("other_task_ids") or []
    regs, reg_n_ok, reg_ok = [], True, True
    for tid in others:
        ro, rf = _count(reg, "original", tid), _count(reg, "fix", tid)
        if ro[1] != plan.get("n_regression_per_arm") or rf[1] != plan.get("n_regression_per_arm"):
            reg_n_ok = False
        p = fisher(rf[0], rf[1], ro[0], ro[1]) if ro[1] and rf[1] else None
        bad = p is None or (_rate(rf) > _rate(ro) and p < ALPHA_REGRESSION)
        reg_ok = reg_ok and not bad
        regs.append({"task_id": tid, "original": list(ro), "fix": list(rf), "p": p, "regression": bad})

    checks = {
        "preregistered": bound,
        "planned_n": (plan.get("n_per_arm") == need and plan.get("n_regression_per_arm") == n_regression()
                      and plan.get("n_model2_per_arm") == n_model2()
                      and plan.get("n_rule", "standard") == nrule.name()),
        "runs_as_planned": (bool(plan) and distinct and all(a[1] == plan.get("n_per_arm") for a in (o, f, c)) and not foreign
                            and reg_n_ok and m2o[1] == m2f[1] == plan.get("n_model2_per_arm")
                            and len(main_models) == 1 and len(m2_models) == 1 and main_models != m2_models),
        "fix_beats_original": p_fix is not None and _rate(f) < _rate(o) and p_fix < ALPHA_FIX,
        "control_not_significant": p_ctrl is not None and p_ctrl >= ALPHA_CONTROL,
        "no_regression": reg_ok,
        "second_model_agrees": m2o[1] > 0 and m2f[1] > 0 and _rate(m2f) <= _rate(m2o),
        "parity_ok": p_par is not None and p_par >= ALPHA_PARITY,
    }
    reasons = [k for k, v in checks.items() if not v]
    if engine_accepted is not True:
        reasons.append("fix_pass_did_not_accept")
    return {"accepted": not reasons, "checks": checks, "reasons": reasons, "engine_accepted": engine_accepted,
            "required_n": need,
            "counts": {"original": list(o), "fix": list(f), "control": list(c), "live": list(live),
                       "p_fix": p_fix, "p_control": p_ctrl, "p_parity": p_par, "regression": regs,
                       "second_model": {"original": list(m2o), "fix": list(m2f)}},
            "evidence_sha256": evidence_sha256(ev)}
