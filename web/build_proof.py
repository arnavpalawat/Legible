"""DesignForge Pro's tested fix, as numbers the Overview can show: web/public/data/designforge-pro/proof.json.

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
BATCH = 15  # the pre-registered batch size (note 1 of the result file)


def fisher_two_sided(a: int, n1: int, b: int, n2: int) -> float:
    """Two-sided Fisher exact p for a/n1 vs b/n2 (sum of tables no more likely than the observed one)."""
    k, n = a + b, n1 + n2
    p = lambda x: comb(n1, x) * comb(n2, k - x) / comb(n, k)  # noqa: E731
    obs = p(a)
    return min(1.0, sum(p(x) for x in range(max(0, k - n2), min(k, n1) + 1) if p(x) <= obs * (1 + 1e-9)))


def main() -> None:
    t = json.loads(TRANSFER.read_text())
    report = json.loads(REPORT.read_text())
    spec = json.loads(SPEC.read_text())
    by = {r["task_id"].split("~")[1]: r for r in t["by_task"]}
    wrong = lambda v, n=None: sum(o != "ok" for o in by[v]["outcomes"][:n])  # noqa: E731
    total = len(by["original"]["outcomes"])

    planned = {v: wrong(v, BATCH) for v in ("original", "fix", "control")}
    allruns = {v: wrong(v) for v in ("original", "fix", "control")}
    p_fix = fisher_two_sided(planned["fix"], BATCH, planned["original"], BATCH)
    p_ctl = fisher_two_sided(planned["control"], BATCH, planned["original"], BATCH)
    p_fix_all = fisher_two_sided(allruns["fix"], total, allruns["original"], total)
    # the result file's own statement must agree
    note = t["meta"]["note 1"]
    assert f"batch 1 {planned['original']}/15, {planned['fix']}/15, {planned['control']}/15" in note, note
    assert f"fix {allruns['fix']}/{total} vs original {allruns['original']}/{total} p=3.4e-7" in t["meta"]["note 2"]
    assert round(p_fix, 3) == 0.002 and round(p_fix_all * 1e7, 1) == 3.4, (p_fix, p_fix_all)

    live = re.search(r"On the live page the same task was wrong in (\d+)/(\d+) runs", note)
    live_wrong, live_runs = int(live[1]), int(live[2])
    # the 5 live runs in report.json are part of that 15
    year = [x for x in report["bench"]["tasks"] if x["task"] == "team-seats-year"]
    live_in_report = next(x for x in year if x["channel"] == "browser")
    mcp = next(x for x in year if x["channel"] == "mcp")
    assert all(o == "wrong_plan" for o in live_in_report["outcomes"]) and len(live_in_report["outcomes"]) <= live_runs

    task = next(x for x in json.loads(TASKS.read_text())["tasks"] if x["task_id"].endswith("~original"))
    team_price = re.search(r"Team is \$(\d+)/year", task["reasoning"])[1]
    expected_price = by["original"]["expected"].split()[-1]  # "$199/yr"

    fix = next(f for f in report["fixes"] if f["id"] == "s0:key_info_hidden")
    om = re.search(r"from 'Choose plan' \((\w[\w ]*)\) to 'Choose plan' \((\w[\w ]*)\) in (\d+) of (\d+) page orders "
                   r"\(below our (\d+)-in-(\d+) bar", fix["detail"])
    picked, right = om[1], om[2]

    edit = lambda name: spec["variants"][next(k for k, v in spec["variants"].items() if v["name"] == name)]["edits"][0]  # noqa: E731
    added = lambda e: e["replace"][len(e["find"]):].strip()  # noqa: E731

    out = {
        "source": "bench/results/transfer-designforge-team-seats-v2.json; built by web/build_proof.py",
        "fix_id": fix["id"],
        "task": "team-seats-year",
        "prompt": task["prompt"],
        "model": by["original"]["model"],
        "right_plan": right, "right_price": expected_price,
        "picked_plan": picked, "picked_price": f"${team_price}/yr",
        "live": {"wrong": live_wrong, "runs": live_runs},
        "planned": {"runs": BATCH, **planned, "p_fix": round(p_fix, 3), "p_control": round(p_ctl, 2)},
        "all": {"runs": total, **allruns, "p_fix": float(f"{p_fix_all:.1e}")},
        "fix_text": added(edit("fix")),
        "control_text": added(edit("control")),
        "open_model": {"moved": int(om[3]), "orders": int(om[4]), "bar": int(om[5])},
        "mcp": {"right": sum(o == "ok" for o in mcp["outcomes"]), "runs": len(mcp["outcomes"])},
        "images": {"before": "card-before.jpg", "after": "card-after.jpg"},
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
