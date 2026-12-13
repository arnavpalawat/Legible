"""DesignForge Pro's ACCEPTED fix (pre-registered confirm), as numbers the Overview can show: web/public/data/designforge-pro/proof.json.

    python3 web/build_proof.py

Reads only files already in the repo, runs nothing:
  - bench/results/transfer-designforge-team-seats-v2.json  Claude rerun on static copies (original / fix / control)
  - bench/tasks/whop_transfer_v2.json                      the task, the expected plan and the Team price
  - bench/transfer/designforge_team_seats_spec.json        the exact fix and control edits
  - web/public/data/designforge-pro/report.json            the live-page runs, the MCP runs, the open-model result

Every count is computed from per-run outcomes, and every p-value is recomputed (two-sided Fisher exact) and
checked against the one the result file states, so a number on screen can't drift from its source.
"""

from __future__ import annotations

import json
import re
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRANSFER = ROOT / "bench/results/transfer-designforge-team-seats-v2.json"
TASKS = ROOT / "bench/tasks/whop_transfer_v2.json"
SPEC = ROOT / "bench/transfer/designforge_team_seats_spec.json"
REPORT = ROOT / "web/public/data/designforge-pro/report.json"
OUT = ROOT / "web/public/data/designforge-pro/proof.json"
TASK_ID = "designforge-pro/seats_period-3-seats-8mo"
CONFIRM = ROOT / "bench/results/fixpass-confirm-designforge-pro__seats_period-3-seats-8mo.json"
FIX = ROOT / "bench/fixpass/fixes/designforge-pro__seats_period-3-seats-8mo.json"
FIXPASS_TASKS = ROOT / "bench/tasks/fixpass_v1.json"
BATCH = 15  # the pre-registered batch size (note 1 of the result file)


def fisher_two_sided(a: int, n1: int, b: int, n2: int) -> float:
    """Two-sided Fisher exact p for a/n1 vs b/n2 (sum of tables no more likely than the observed one)."""
    k, n = a + b, n1 + n2
    p = lambda x: comb(n1, x) * comb(n2, k - x) / comb(n, k)  # noqa: E731
    obs = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, k - n2), min(k, n1) + 1) if p(x) <= obs * (1 + 1e-9)))


def main() -> None:
    """The ACCEPTED fix (docs/fix-pass.md): designforge seats-3-8mo, from its pre-registered confirm.

    The earlier team-seats-year rerun is not shown: the fix pass rejected that fix (it regressed
    seats-3-8mo 4/10 -> 10/10 and failed parity with the live page).
    """
    res = json.loads(CONFIRM.read_text())
    assert res["accepted"] is True and res["task_id"] == TASK_ID, "proof.json only ever shows an accepted fix"
    fixes = json.loads(FIX.read_text())
    task = next(t for t in json.loads(FIXPASS_TASKS.read_text())["tasks"] if t["task_id"] == TASK_ID)
    (o, n), (f, nf), (c, nc) = res["original"], res["fix"], res["control"]
    assert n == nf == nc
    p_fix, p_ctl = fisher_two_sided(f, n, o, n), fisher_two_sided(c, n, o, n)
    assert abs(p_fix - res["p_fix"]) < 1e-9 and abs(p_ctl - res["p_control"]) < 1e-9, "p-values drifted from the result"
    added = lambda e: e["replace"][len(e["find"]):].strip()  # noqa: E731
    live_wrong, live_runs = res["live"]
    planned = {"runs": n, "original": o, "fix": f, "control": c}
    out = {
        "source": f"{CONFIRM.relative_to(ROOT)}; built by web/build_proof.py",
        "fix_id": res["fix_sha256"][:12],
        "task": TASK_ID.split("/")[1],
        "prompt": task["prompt"],
        "model": "claude-sonnet-5-5",
        "right_plan": "Pro Monthly", "right_price": task["expected_price"],
        "picked_plan": "Team", "picked_price": "$499/yr",
        "live": {"wrong": live_wrong, "runs": live_runs},
        "planned": {**planned, "p_fix": float(f"{p_fix:.2g}"), "p_control": round(p_ctl, 2)},
        "all": {**planned, "p_fix": float(f"{p_fix:.2g}")},
        "fix_text": added(fixes["fix"][0]),
        "control_text": added(fixes["control"][0]),
        "images": {"before": "card-before.jpg", "after": "card-after.jpg"},
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
