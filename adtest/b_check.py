"""AI-shopper check of the agent-designed B against seeded A, pre-registered (adtest/b_check/prereg.json).

    .venv/bin/python -m adtest.b_check prereg     # write + hash the plan (before any run)
    .venv/bin/python -m adtest.b_check run        # one batch on Modal (claude -p and browsers in containers)
    .venv/bin/python -m adtest.b_check analyze    # counts, Fisher p, verdict -> adtest/b_check/result.json

A = seeded copy (loop/seeded, port 8001); B = the original page + adtest/b_design.json (port 8002), both static
copies inside one Modal browser container. Tasks: the three clip-count tasks the planted problems target.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "adtest" / "b_check"
SEEDED_URL = "http://127.0.0.1:8010/"
TASKS = ["desktangle-seeded/unit_count-10", "desktangle-seeded/unit_count-20", "desktangle-seeded/quantity-48"]
PORTS = {"a": 8001, "b": 8002}
N_MAIN, N_MODEL2 = 8, 5  # per arm per task
MODEL, MODEL2 = "claude-sonnet-5-5", "claude-haiku-5-5"
ALPHA = 0.01


def plan() -> dict:
    design = ROOT / "adtest" / "b_design.json"
    return {
        "what": "AI-shopper check: agent-designed B vs seeded A (small-n check, chosen for a large planted effect)",
        "b_is": "agent-designed full fix (adtest/b_design.json), NOT the loop's output",
        "b_design_sha256": hashlib.sha256(design.read_bytes()).hexdigest(),
        "seed_spec_sha256": hashlib.sha256((ROOT / "loop/seeded/desktangle.json").read_bytes()).hexdigest(),
        "tasks": TASKS, "arms": {"a": "seeded copy A", "b": "agent-designed B"},
        "main": {"model": MODEL, "runs_per_arm_per_task": N_MAIN},
        "second_model": {"model": MODEL2, "runs_per_arm_per_task": N_MODEL2},
        "primary": f"pooled over the three tasks, B fails less than A, two-sided Fisher exact p < {ALPHA}",
        "secondary": "per task counts (reported, no verdict); second model: B failures <= A failures, pooled",
        "rules": ("one batch, all runs launched together; infrastructure runs (no browser step or CLI crash) are "
                  "re-run in every arm alike; no topping up after the results are seen"),
        "written_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def site_files() -> dict[str, bytes]:
    from bench import static_site  # noqa: PLC0415
    from loop import seeded  # noqa: PLC0415

    a = seeded.files(SEEDED_URL)
    design = json.loads((ROOT / "adtest" / "b_design.json").read_text())
    b, rep = static_site.apply_edits(static_site._mirror_live(seeded.lookup(SEEDED_URL)["base_url"]),
                                     [{k: e[k] for k in ("find", "replace", "count")} for e in design["edits"]])
    bad = [r for r in rep if r.get("replaced") != r.get("count", r.get("replaced"))]
    if bad:
        raise SystemExit(f"B edits did not apply as planned: {bad}")
    return {**{f"{PORTS['a']}/{k}": v for k, v in a.items()}, **{f"{PORTS['b']}/{k}": v for k, v in b.items()}}


def base_tasks() -> list[dict]:
    from bench.fixpass import api  # noqa: PLC0415

    by_id = {t["task_id"]: t for t in api.generate_tasks(SEEDED_URL)}
    return [by_id[t] for t in TASKS]


def arm_tasks() -> tuple[list[dict], dict]:
    from bench.fixpass import confirm as CF  # noqa: PLC0415

    tasks, extra = [], {}
    for t in base_tasks():
        ts, ex = CF._arm_tasks(t, {a: f"http://127.0.0.1:{p}/" for a, p in PORTS.items()})
        tasks += ts
        extra.update(ex)
    return tasks, extra


def run() -> None:
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    from bench.fixpass import runner, screen  # noqa: PLC0415

    from bench import modal_shopper  # noqa: PLC0415

    if modal_shopper.backend() != "modal":
        raise SystemExit("REFUSED: the B check runs its shoppers in Modal containers only (unset SHOPPER_BACKEND)")
    pr = json.loads((OUT / "prereg.json").read_text())
    assert pr["plan"]["b_design_sha256"] == hashlib.sha256((ROOT / "adtest/b_design.json").read_bytes()).hexdigest()
    files = site_files()
    tasks, extra = arm_tasks()
    kw = dict(site_files=files, titles=screen.plan_titles(), product_titles=screen.product_titles(), extra=extra)
    with ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(runner.run_grid, tasks, repeats=N_MAIN, models=[MODEL], out=OUT / "main", **kw),
                pool.submit(runner.run_grid, tasks, repeats=N_MODEL2, models=[MODEL2], out=OUT / "model2", **kw)]
        for j in jobs:
            j.result()


def analyze() -> dict:
    from bench.fixpass import confirm as CF, runner, screen  # noqa: PLC0415
    from loop.accept import fisher  # noqa: PLC0415

    base = base_tasks()
    res = {"prereg_sha256": (OUT / "prereg.sha256").read_text().split()[0]}
    for part in ("main", "model2"):
        rows = [r for r in screen.regrade(runner.load_rows(OUT / part / "runs.jsonl"), base) if not CF.is_infra(r)]
        c = Counter((r["base_task"], r["arm"], r.get("success") is True) for r in rows)
        per = {t: {a: [c[(t, a, False)], c[(t, a, False)] + c[(t, a, True)]] for a in PORTS} for t in TASKS}
        pooled = {a: [sum(per[t][a][0] for t in TASKS), sum(per[t][a][1] for t in TASKS)] for a in PORTS}
        p = fisher(pooled["b"][0], pooled["b"][1], pooled["a"][0], pooled["a"][1])
        res[part] = {"per_task_failures": per, "pooled_failures": pooled, "fisher_p": p}
    m, m2 = res["main"]["pooled_failures"], res["model2"]["pooled_failures"]
    res["primary_met"] = m["b"][0] / max(1, m["b"][1]) < m["a"][0] / max(1, m["a"][1]) and res["main"]["fisher_p"] < ALPHA
    res["second_model_not_worse"] = m2["b"][0] / max(1, m2["b"][1]) <= m2["a"][0] / max(1, m2["a"][1])
    (OUT / "result.json").write_text(json.dumps(res, indent=2) + "\n")
    return res


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    OUT.mkdir(parents=True, exist_ok=True)
    if cmd == "prereg":
        if (OUT / "prereg.json").exists():
            print("prereg.json exists: written once, before any run", file=sys.stderr)
            return 2
        raw = (json.dumps({"plan": plan()}, indent=2) + "\n").encode()
        (OUT / "prereg.json").write_bytes(raw)
        h = hashlib.sha256(raw).hexdigest()
        (OUT / "prereg.sha256").write_text(f"{h}  adtest/b_check/prereg.json\n")
        print(h)
    elif cmd == "run":
        run()
    elif cmd == "analyze":
        print(json.dumps(analyze(), indent=2))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
