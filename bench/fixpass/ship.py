"""Fix pass step 5: ship a confirmed fix to OUR Whop store and rerun shoppers on the live page.

    python -m bench.fixpass.ship apply  <task_id>   # PATCH the fix into the live product/plan text + draft experiment
    python -m bench.fixpass.ship rerun  <task_id>   # 20 live runs of the task (+10 of each other store task) after
    python -m bench.fixpass.ship report <task_id>   # bench/results/fixpass-ship-<store>.md: before vs after

Only for the Whop-hosted store under our company (bench/fixpass/whop_ship.py guards every write).
The experiment is created as a DRAFT: activating it needs Whop's Economic Intelligence, which charges a
fee, so a person decides that in the dashboard (whop_ship.activate_experiment refuses).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from bench.fixpass import confirm, runner, screen, stats, whop_ship

OUT = confirm.OUT / "live_after"
N_AFTER, N_AFTER_OTHERS = 20, 10


def _state_path(task_id: str) -> Path:
    return confirm.RESULTS / f"fixpass-ship-{confirm.task_by_id(task_id)['store']}.json"


def apply(task_id: str) -> dict:
    task = confirm.task_by_id(task_id)
    if not confirm.is_ours(task):
        raise SystemExit("ship only applies to our own Whop store")
    decision = json.loads((confirm.RESULTS / f"fixpass-confirm-{confirm.slug(task_id)}.json").read_text())
    if not decision["accepted"]:
        raise SystemExit(f"{task_id}: the confirm did not accept the fix; not shipping")
    fx = confirm.load_fix(task_id)
    if decision.get("fix_sha256") != confirm.fix_sha(fx):
        raise SystemExit(f"{task_id}: the fix file is not the fix the confirm accepted; not shipping")
    whop = whop_ship.Whop()
    store = whop_ship._read("store.json", {})
    applied = whop_ship.apply_fix(fx["fix"], dry_run=False, whop=whop, label=task_id)
    changes = applied["changes"]
    plan_ids = {c["id"] for c in changes if c["object"] != "product"}
    on_product = any(c["object"] == "product" for c in changes)
    if len(plan_ids) == 1 and not on_product:
        # A/B on plans: the original plan is control, a hidden copy with the fix is treatment.
        # The live plan already carries the fix now, so the control arm is the duplicate WITHOUT it.
        pid = next(iter(plan_ids))
        before = [{"find": c["after"], "replace": c["before"]} for c in changes]
        dup = whop_ship.duplicate_plan_with_fix(pid, before, dry_run=False, whop=whop)
        expt = whop_ship.create_experiment(dup["plan_id"], pid, kind="experiment", dry_run=False, whop=whop,
                                           name=f"fixpass {task_id}", hypothesis=fx.get("diagnosis", "")[:500])
    else:
        # The fix is product text (or spans plans): A/B on a plan cannot carry it; before/after on the product.
        if whop.owner_of(f"/products/{store['product_id']}") != whop_ship.OUR_COMPANY:
            raise whop_ship.GuardError("product is not ours")
        body = whop_ship.experiment_body(store["product_id"], kind="beforeafter", related_object="product",
                                         name=f"fixpass {task_id}", hypothesis=fx.get("diagnosis", "")[:500])
        expt = {"body": body, "experiment": whop.write("POST", "/experiments", body), "dry_run": False}
        log = whop_ship._read("experiments.json", [])
        log.append({"id": expt["experiment"].get("id"), "flag_key": body["flag_key"], "kind": "beforeafter",
                    "status": expt["experiment"].get("status"), "product_id": store["product_id"],
                    "created_at": whop_ship._now()})
        whop_ship._write("experiments.json", log)
    rec = {"task_id": task_id, "applied_at": applied.get("applied_at"), "changes": changes,
           "experiment": {"id": expt["experiment"].get("id"), "kind": expt["body"]["kind"],
                          "status": expt["experiment"].get("status"), "body": expt["body"]}}
    _state_path(task_id).write_text(json.dumps(rec, indent=1) + "\n")
    return rec


def rerun(task_id: str) -> list[dict]:
    task = confirm.task_by_id(task_id)
    titles, ptitles = screen.plan_titles(), screen.product_titles()
    rows = runner.run_grid([task], repeats=N_AFTER, models=[confirm.MODEL], out=OUT / confirm.slug(task_id),
                           titles=titles, product_titles=ptitles)
    others = confirm.other_tasks(task)
    if others:
        rows += runner.run_grid(others, repeats=N_AFTER_OTHERS, models=[confirm.MODEL],
                                out=OUT / confirm.slug(task_id), titles=titles, product_titles=ptitles)
    return rows


def report(task_id: str) -> Path:
    task = confirm.task_by_id(task_id)
    tasks = [task] + confirm.other_tasks(task)
    after = screen.regrade(runner.load_rows(OUT / confirm.slug(task_id) / "runs.jsonl"), tasks)
    before = screen.regrade([r for r in runner.load_rows(confirm.SCREEN_LOG)
                             if r["task_id"] in {t["task_id"] for t in tasks}], tasks)
    st = json.loads(_state_path(task_id).read_text())
    lines = [f"# Fix pass, ship: {task['store']} (live Whop page)", "",
             f"Shipped {st['applied_at']} through the Whop API (bench/fixpass/ship.py), fix confirmed in "
             f"bench/results/fixpass-confirm-{confirm.slug(task_id)}.md.", "", "**Changed fields:**", ""]
    lines += [f"- {c['object']} `{c['id']}` {c['field']}: `{c['before']}` -> `{c['after']}`" for c in st["changes"]]
    e = st["experiment"]
    lines += ["", f"**Whop experiment:** `{e['id']}`, kind `{e['kind']}`, status `{e['status']}` (a DRAFT: activating "
                  "it needs Whop Economic Intelligence, a paid feature, so it serves nothing and measures nothing "
                  "until a person turns it on; and it needs real visitors to decide anything).", "",
              "**AI shoppers on the live page, before (screen) vs after the change** (claude-sonnet-5-5, browser; "
              "failure counts, 95% Wilson intervals, Fisher two-sided):", "",
              "| task | before | after | p |", "|---|---|---|---|"]
    for t in tasks:
        b = [r for r in before if r["task_id"] == t["task_id"]]
        a = [r for r in after if r["task_id"] == t["task_id"]]
        kb, ka = sum(not r["success"] for r in b), sum(not r["success"] for r in a)
        p = stats.fisher(ka, len(a), kb, len(b)) if a and b else float("nan")
        lines.append(f"| {t['task_id']}{' (fixed task)' if t is task else ''} | {stats.rate(kb, len(b))} | "
                     f"{stats.rate(ka, len(a))} | {p:.2g} |")
    lines += ["", "Before = the live screen (same page before the change). Live before/after are sequential in "
                  "time, not interleaved: anything else that changed on whop.com in between is confounded with the fix.",
              f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}."]
    p = confirm.RESULTS / f"fixpass-ship-{task['store']}.md"
    p.write_text("\n".join(lines) + "\n")
    return p


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.fixpass.ship")
    ap.add_argument("cmd", choices=["apply", "rerun", "report"])
    ap.add_argument("task_id")
    a = ap.parse_args(argv)
    if a.cmd == "apply":
        print(json.dumps(apply(a.task_id), indent=1))
    elif a.cmd == "rerun":
        rerun(a.task_id)
    else:
        print(report(a.task_id))
    return 0


if __name__ == "__main__":
    sys.exit(main())
