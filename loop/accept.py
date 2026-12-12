"""The accept rule (docs/rl-loop.md, "Revision after adversarial review", item 1 and item 5).

The screen only picks candidates. A fix is ACCEPTED only on a confirm result that is:

1. pre-registered      - the confirm's results file exists, is a fix-pass pre-registration, and names this exact
                         patch and control (every find and replace string appears in it);
2. big enough          - 45 runs per arm (100 if the task's live screen failure rate is under 20%), at most twice
                         that; 10 runs per arm for every other task's regression check; 30 per arm for the
                         second model;
3. a real effect       - fix fails less than the original, Fisher fix-vs-original p < 0.01;
4. not a placebo       - the same-size control is not significant against the original (p >= 0.05);
5. not a regression    - every other task of the store was tested, and none fails more on the fix copy with
                         Fisher p < 0.10;
6. model-robust        - the second shopper model is not worse on the fix (fix failure rate <= original);
7. on a faithful copy  - parity: the unedited copy's failures vs the live screen, Fisher p >= 0.05.

Every p-value is RECOMPUTED here from the raw counts (the reported p-values are ignored), so a confirm result
cannot pass on numbers that do not follow from its own counts. The fix pass computes its own decision
(``accepted``); the loop accepts only if BOTH agree. The fix pass does not require parity (it reports a gap and
may accept on the copies); the loop does, because the revision says a store's results count only when the copy
matches live. There is no numeric target score anywhere.
"""

from __future__ import annotations

from math import comb
from pathlib import Path

ALPHA_FIX = 0.01
ALPHA_CONTROL = 0.05
ALPHA_REGRESSION = 0.10
ALPHA_PARITY = 0.05
N_PER_ARM = 45
N_PER_ARM_LOW_BASELINE = 100
LOW_BASELINE = 0.20
N_REGRESSION = 10
N_MODEL2 = 30
PREREG_MARKER = "Pre-registration"


def required_n(screen_failure_rate: float | None) -> int:
    """Runs per arm the pre-registration must use (unknown rate: the larger number)."""
    if screen_failure_rate is None or screen_failure_rate < LOW_BASELINE:
        return N_PER_ARM_LOW_BASELINE
    return N_PER_ARM


def fisher(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-sided Fisher exact test on [[k1, n1-k1], [k2, n2-k2]] (same definition as bench/fixpass/stats.py)."""
    k = k1 + k2
    total = comb(n1 + n2, k)

    def h(x: int) -> float:
        return comb(n1, x) * comb(n2, k - x) / total

    lo, hi = max(0, k - n2), min(k, n1)
    p_obs = h(k1)
    return min(1.0, sum(q for x in range(lo, hi + 1) if (q := h(x)) <= p_obs * (1 + 1e-7)))


def _pair(x) -> tuple[int, int] | None:
    try:
        f, n = int(x[0]), int(x[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    return (f, n) if 0 <= f <= n and n > 0 else None


def _rate(p: tuple[int, int]) -> float:
    return p[0] / p[1]


def _prereg_ok(results_file, patch: list[dict] | None, control: list[dict] | None) -> bool:
    if not results_file:
        return False
    try:
        text = Path(str(results_file)).read_text(errors="replace")
    except OSError:
        return False
    edits = list(patch or []) + list(control or [])
    if PREREG_MARKER not in text or not edits:
        return False
    return all(isinstance(e, dict) and e.get("find", "") in text and e.get("replace", "") in text for e in edits)


def evaluate(confirm: dict, screen_failure_rate: float | None, other_task_ids=(), patch: list[dict] | None = None,
             control: list[dict] | None = None) -> dict:
    """Decide on one confirm result for *patch* / *control*. Returns {"accepted": bool, "checks": {name: bool},
    "reasons": [failed ...], "engine_accepted": bool, "required_n": int, "recomputed": {...}}.
    Missing or malformed numbers fail their check (fail closed)."""
    need = required_n(screen_failure_rate)
    o, f, c = (_pair(confirm.get(k)) for k in ("before", "after", "control"))
    m2 = confirm.get("second_model") or {}
    m2o, m2f = (_pair(m2.get("original")), _pair(m2.get("fix"))) if isinstance(m2, dict) else (None, None)
    parity = confirm.get("parity") or {}
    live = _pair(parity.get("live")) if isinstance(parity, dict) else None
    regression = confirm.get("regression")

    p_fix = fisher(f[0], f[1], o[0], o[1]) if o and f else None
    p_ctrl = fisher(c[0], c[1], o[0], o[1]) if o and c else None
    p_par = fisher(o[0], o[1], live[0], live[1]) if o and live else None

    reg_ok, tested = isinstance(regression, list), set()
    for r in regression if isinstance(regression, list) else []:
        ro, rf = (_pair(r.get("original")), _pair(r.get("fix"))) if isinstance(r, dict) else (None, None)
        if not ro or not rf or ro[1] < N_REGRESSION or rf[1] < N_REGRESSION:
            reg_ok = False
            continue
        tested.add(r.get("task_id"))
        if _rate(rf) > _rate(ro) and fisher(rf[0], rf[1], ro[0], ro[1]) < ALPHA_REGRESSION:
            reg_ok = False

    checks = {
        "preregistered": _prereg_ok(confirm.get("results_file"), patch, control),
        "enough_runs": all(a is not None and need <= a[1] <= 2 * need for a in (o, f, c)),
        "fix_beats_original": p_fix is not None and _rate(f) < _rate(o) and p_fix < ALPHA_FIX,
        "control_not_significant": p_ctrl is not None and p_ctrl >= ALPHA_CONTROL,
        "no_regression": reg_ok and set(other_task_ids) <= tested,
        "second_model_agrees": (m2o is not None and m2f is not None and min(m2o[1], m2f[1]) >= N_MODEL2
                                and _rate(m2f) <= _rate(m2o)),
        "parity_ok": p_par is not None and p_par >= ALPHA_PARITY,
    }
    engine_ok = confirm.get("accepted") is True
    reasons = [k for k, v in checks.items() if not v]
    if not engine_ok:
        reasons.append("fix_pass_did_not_accept")
    return {"accepted": not reasons, "checks": checks, "reasons": reasons, "engine_accepted": engine_ok,
            "required_n": need, "recomputed": {"p_fix": p_fix, "p_control": p_ctrl, "p_parity": p_par}}
