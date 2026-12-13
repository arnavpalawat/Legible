"""Fix pass step 2: screen every task on the LIVE page (docs/fix-pass.md).

20 runs per task, browser channel, claude-sonnet-5-5. A task is kept for a fix if it
fails in >= 10% of runs (failure = wrong plan, gave up, lost, no checkout). Rates are
reported with 95% Wilson intervals.

    python -m bench.fixpass.screen --out test_output/fixpass/screen \
        --summary bench/results/fixpass-screen
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from bench.fixpass import runner, stats
from bench.fixpass import taskgen as G

REPO = G.REPO
TASK_FILE = REPO / "bench" / "tasks" / "fixpass_v1.json"
# Every registered fix-pass task file (the cart stores have their own, generated later: fixpass_cart_v1.json).
TASK_FILES = [TASK_FILE, REPO / "bench" / "tasks" / "fixpass_cart_v1.json"]
KEEP_AT = 0.10


def plan_titles() -> dict[str, list[str]]:
    """store -> every plan's display title (for plan-title grading)."""
    return {c["store"]: [G.plan_label(p) for p in c["plans"]] for c in G.load_catalogs()}


def product_titles() -> dict[str, list[str]]:
    return {c["store"]: [p["title"] for p in c["products"]] for c in G.load_catalogs()}


def regrade(rows: list[dict], tasks: list[dict]) -> list[dict]:
    """Plan-title tasks are re-graded from the stored final answers with the current grader."""
    by_id = {t["task_id"]: t for t in tasks}
    pt, prod = plan_titles(), product_titles()
    out = []
    for r in rows:
        t = by_id.get(r["task_id"]) or by_id.get(r.get("base_task", ""))
        out.append(runner.regrade_row(r, t, pt.get(t["store"], []), prod.get(t["store"], [])) if t else r)
    return out


def load_task_file(path: Path | None = None, stores: list[str] | None = None,
                   ids: list[str] | None = None) -> list[dict]:
    """Tasks of one file, or (path=None) of every registered fix-pass task file."""
    paths = [Path(path)] if path else [p for p in TASK_FILES if p.exists()]
    tasks = [t for p in paths for t in json.loads(p.read_text())["tasks"]]
    return [t for t in tasks if (not stores or t["store"] in stores) and (not ids or t["task_id"] in ids)]


def failure_label(row: dict, task: dict) -> str:
    """The grader's failure class, with 'wrong_plan (hedged)' for runs whose reported checkout was right but whose
    answer also offered another plan's checkout (bench.grader counts that as wrong_plan)."""
    f = row.get("failure", "")
    if f == "wrong_plan" and not task.get("plan_title") and any(a and a in (row.get("checkout") or "")
                                                                for a in task.get("accept", [])):
        return "wrong_plan (hedged)"
    return f


def _pick(r: dict) -> str:
    if r.get("cart_seen") is not None:  # cart store: what the cart held
        c = r["cart_seen"]
        s = " + ".join(f"{x['qty']} x {x['pack']} ({x['color']})" for x in c.get("lines", [])) or "empty cart"
        return s + (" + " + ", ".join(c["addons"]) if c.get("addons") else "")
    return r.get("plan_line") or r.get("checkout") or ""


def summarize(rows: list[dict], tasks: list[dict], keep_at: float = KEEP_AT) -> list[dict]:
    out = []
    for t in tasks:
        rs = [r for r in rows if r["task_id"] == t["task_id"]]
        n = len(rs)
        fails = [r for r in rs if not r["success"]]
        k = len(fails)
        lo, hi = stats.wilson(k, n)
        out.append({
            "task_id": t["task_id"], "store": t["store"], "fact_family": t.get("fact_family", ""),
            "source": t.get("source", ""), "expected": f"{t.get('plan_title') or t['expected_plan']} {t['expected_price']}",
            "runs": n, "failures": k, "failure_rate": round(k / n, 3) if n else None,
            "ci95": [round(lo, 3), round(hi, 3)],
            "failure_classes": dict(Counter(failure_label(r, t) for r in fails)),
            "wrong_plans": dict(Counter(_pick(r)[:60] for r in fails
                                        if r["failure"] in ("wrong_plan", "wrong_pack", "wrong_color",
                                                            "wrong_quantity", "extra_items"))),
            "median_turns": sorted(r.get("turns", 0) for r in rs)[n // 2] if n else None,
            "kept": bool(n) and k / n >= keep_at,
            "cart": bool(t.get("cart")),
        })
    return out


def write_summary(summary: list[dict], stem: Path, meta: dict) -> None:
    stem.parent.mkdir(parents=True, exist_ok=True)
    stem.with_suffix(".json").write_text(json.dumps({"meta": meta, "tasks": summary}, indent=1) + "\n")
    lines = ["# Fix pass, step 2: screen on the live pages", ""]
    lines += [f"- **{k}:** {v}" for k, v in meta.items()]
    lines += ["", "Failure = the run did not end at the checkout for the expected plan (wrong plan, gave up, lost "
                  "at the turn cap, tool error). 95% Wilson intervals. Kept for a fix if failure rate >= "
                  f"{int(KEEP_AT * 100)}%. AI shoppers only; agents never pay.", ""]
    if any(s.get("cart") for s in summary):
        lines += ["**Cart stores** (DeskTangle Supply: physical packs, the page says orders are unavailable): there is "
                  "no checkout to reach, so success = the last cart the shopper's browser showed (read from the page "
                  "snapshots in the run transcript, not from the shopper's answer) holds exactly the expected pack(s), "
                  "color and quantity, with no add-ons. Classes: wrong_pack, wrong_color, wrong_quantity, extra_items "
                  "(e.g. the tie-strap add-on), gave_up (empty cart), lost (turn cap).", ""]
    lines += [
              "| task | family | source | expected | failures | 95% CI | classes | wrong picks | median turns | kept |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for s in sorted(summary, key=lambda s: -(s["failure_rate"] or 0)):
        cls = ", ".join(f"{k} {v}" for k, v in s["failure_classes"].items()) or "—"
        wp = "; ".join(f"{k} x{v}" for k, v in s["wrong_plans"].items()) or "—"
        lines.append(f"| {s['task_id']} | {s['fact_family']} | {s['source']} | {s['expected']} | "
                     f"{s['failures']}/{s['runs']} | {100 * s['ci95'][0]:.0f}-{100 * s['ci95'][1]:.0f}% | {cls} | "
                     f"{wp.replace('|', '/')} | {s['median_turns']} | {'**yes**' if s['kept'] else 'no'} |")
    kept = [s["task_id"] for s in summary if s["kept"]]
    lines += ["", f"Kept ({len(kept)}): " + (", ".join(kept) or "none")]
    stem.with_suffix(".md").write_text("\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.fixpass.screen")
    ap.add_argument("--task-file", default="", help="default: every registered fix-pass task file")
    ap.add_argument("--stores", default="")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--repeats", type=int, default=20)
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--out", default=str(REPO / "test_output" / "fixpass" / "screen"))
    ap.add_argument("--summary", default="")
    ap.add_argument("--max-turns", type=int, default=30)
    a = ap.parse_args(argv)
    split = lambda s: [x for x in s.split(",") if x]
    tasks = load_task_file(Path(a.task_file) if a.task_file else None, split(a.stores), split(a.tasks))
    rows = runner.run_grid(tasks, repeats=a.repeats, models=[a.model], out=Path(a.out), titles=plan_titles(),
                           product_titles=product_titles(), max_turns=a.max_turns)
    rows = regrade(rows, tasks)
    summary = summarize(rows, tasks)
    meta = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "model": a.model, "channel": "browser (live pages)",
            "repeats per task": a.repeats, "max turns": a.max_turns, "task file": Path(a.task_file).name if a.task_file else ", ".join(
                sorted({p.name for p in TASK_FILES if p.exists()})),
            "runs": len(rows), "source": str(Path(a.out) / "runs.jsonl") + " (gitignored)"}
    if a.summary:
        write_summary(summary, Path(a.summary), meta)
    for s in summary:
        print(f"{s['task_id']:58s} {stats.rate(s['failures'], s['runs']):24s} {'KEEP' if s['kept'] else ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
