"""Runs per confirm arm: one rule, read by the fix pass (bench/fixpass/confirm.py) and the loop's accept rule
(loop/accept.py), so the pre-registration, the runs and the decision always use the same numbers.

- ``standard`` (default): 45 runs per arm (100 when the screened failure rate is under 20%), 10 per other task
  per arm for regression, 30 per arm for the second model.
- ``small-n``: a SMALL-N CHECK chosen for large planted effects on a seeded copy (loop/seeded): 12 per arm,
  5 per other task per arm, 10 per arm for the second model. The accept bar is unchanged (Fisher p < 0.01,
  control not significant, no regression, second model not worse); an arm that misses it at this n is rejected,
  with no topping up after the results are seen. Selected with env ``FIXPASS_N_RULE=small-n`` (loop --n-rule).
"""

from __future__ import annotations

import os

RULES = {
    "standard": {"main": 45, "main_low_baseline": 100, "low_baseline": 0.20, "regression": 10, "model2": 30},
    "small-n": {"main": 12, "main_low_baseline": 12, "low_baseline": 0.0, "regression": 5, "model2": 10},
}
LABEL = {"standard": "standard n", "small-n": "small-n check (chosen for large planted effects, pre-registered "
                                              "before any confirm run)"}


def name() -> str:
    n = os.environ.get("FIXPASS_N_RULE", "standard")
    if n not in RULES:
        raise ValueError(f"FIXPASS_N_RULE={n!r}: choose one of {sorted(RULES)}")
    return n


def rule() -> dict:
    return RULES[name()]


def main_n(failure_rate: float | None) -> int:
    r = rule()
    if failure_rate is None or failure_rate < r["low_baseline"]:
        return r["main_low_baseline"]
    return r["main"]


def regression_n() -> int:
    return rule()["regression"]


def model2_n() -> int:
    return rule()["model2"]
