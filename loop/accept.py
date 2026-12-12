"""The accept rule (docs/rl-loop.md, "Revision after adversarial review", item 1 and item 5).

The screen only picks candidates. A fix is ACCEPTED only on a confirm result that is:

1. pre-registered      - the confirm wrote its plan (results file) before any run;
2. big enough          - at least 45 runs per arm (100 if the task's live screen failure rate is under 20%);
3. a real effect       - fix fails less than the original, Fisher fix-vs-original p < 0.01;
4. not a placebo       - the same-size control is not significant against the original (p >= 0.05);
5. not a regression    - no other task of the store fails significantly more on the fix copy;
6. model-robust        - the second shopper model is not worse on the fix (fix failures <= original failures);
7. on a faithful copy  - parity: the unedited copy fails at a rate consistent with live (no parity gap).

The fix pass computes its own decision (``accepted``). The loop re-derives every condition from the raw numbers
and accepts only if BOTH agree. The fix pass alone does not require parity (it reports a gap and may accept on
the copies); the loop does, because the revision says a store's results count only when the copy matches live.
There is no numeric target score anywhere.
"""

from __future__ import annotations

from pathlib import Path

ALPHA_FIX = 0.01
ALPHA_CONTROL = 0.05
N_PER_ARM = 45
N_PER_ARM_LOW_BASELINE = 100
LOW_BASELINE = 0.20


def required_n(screen_failure_rate: float | None) -> int:
    """Runs per arm the pre-registration must use (unknown rate: the larger number)."""
    if screen_failure_rate is None or screen_failure_rate < LOW_BASELINE:
        return N_PER_ARM_LOW_BASELINE
    return N_PER_ARM


def _pair(x) -> tuple[int, int] | None:
    try:
        f, n = int(x[0]), int(x[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    return (f, n) if 0 <= f <= n and n > 0 else None


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if 0.0 <= v <= 1.0 else None


def evaluate(confirm: dict, screen_failure_rate: float | None, other_task_ids=()) -> dict:
    """Decide on one confirm result. Returns {"accepted": bool, "checks": {name: bool}, "reasons": [failed ...],
    "engine_accepted": bool, "required_n": int}. Missing or malformed numbers fail their check (fail closed).
    *other_task_ids*: the store's other tasks; the regression check must cover every one of them."""
    need = required_n(screen_failure_rate)
    before, after, control = _pair(confirm.get("before")), _pair(confirm.get("after")), _pair(confirm.get("control"))
    p, p_ctrl = _num(confirm.get("p")), _num(confirm.get("p_control"))
    results_file = confirm.get("results_file")

    m2 = confirm.get("second_model") or {}
    m2o, m2f = _pair(m2.get("original")), _pair(m2.get("fix"))

    parity = confirm.get("parity") or {}
    regression = confirm.get("regression")

    checks = {
        "preregistered": bool(results_file) and Path(str(results_file)).is_file(),
        "enough_runs": all(a is not None and a[1] >= need for a in (before, after, control)),
        "fix_beats_original": (before is not None and after is not None and p is not None
                               and after[0] / after[1] < before[0] / before[1] and p < ALPHA_FIX),
        "control_not_significant": p_ctrl is not None and p_ctrl >= ALPHA_CONTROL,
        "no_regression": isinstance(regression, list) and not any(
            not isinstance(r, dict) or r.get("regression") is not False for r in regression)
                         and set(other_task_ids) <= {r.get("task_id") for r in regression if isinstance(r, dict)},
        "second_model_agrees": m2o is not None and m2f is not None
                               and m2f[0] / m2f[1] <= m2o[0] / m2o[1],
        "parity_ok": isinstance(parity, dict) and parity.get("gap") is False,
    }
    engine_ok = confirm.get("accepted") is True
    reasons = [k for k, v in checks.items() if not v]
    if not engine_ok:
        reasons.append("fix_pass_did_not_accept")
    return {"accepted": not reasons, "checks": checks, "reasons": reasons, "engine_accepted": engine_ok,
            "required_n": need}
