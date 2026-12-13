"""The fix pass as plain functions, for callers such as Arnav's `loop/` orchestrator (docs/rl-loop.md,
"Revision after adversarial review"). Inputs and outputs are JSON-serializable dicts/lists; the CLIs in
taskgen / screen / confirm / ship sit on the same code.

    from bench.fixpass import api
    tasks = api.generate_tasks("https://designforge-pro.whop.site/")
    screened = api.screen("https://designforge-pro.whop.site/", tasks, runs=20)
    kept = [s for s in screened["tasks"] if s["kept"]]
    fx = api.write_fix(task, screened["rows"])
    result = api.confirm(task, fx, screened["rows"])
    shipped = api.ship(task, fx)   # our own Whop store only

Heavy work runs where the bench runs it: `claude -p` on the local Claude Code login, browsers on Modal.
Every call that runs shoppers is resumable (rows already on disk are reused).
"""

from __future__ import annotations

import json
from urllib.parse import urlsplit

from bench.fixpass import catalog as C
from bench.fixpass import confirm as CF
from bench.fixpass import runner, screen as SC, taskgen as G

OUT = CF.OUT


def store_for_url(store_url: str) -> dict:
    """The catalog for a store URL: a <slug>.whop.site page (company route from TEST_STORES, else the slug), or
    our own Whop-hosted product (whop.com/momentum-labs-57cd/...). Read-only; the catalog is saved for reuse."""
    from loop import seeded  # noqa: PLC0415

    sd = seeded.lookup(store_url)
    if sd is not None:  # a seeded copy (loop/seeded): the live store's facts, saved under the seeded store's id
        return C.load(sd["id"])
    host = urlsplit(store_url).netloc.lower()
    if host.endswith(".whop.site"):
        slug = host[: -len(".whop.site")]
        path = C.CATALOG_DIR / f"{slug}.json"
        if not path.exists():
            if slug in C.CART_STORES:
                C.save(C.from_cart_page(slug, store_url))
            else:
                try:
                    C.save(C.from_whop(slug, C.TEST_STORES.get(slug, slug), store_url))
                except Exception:  # noqa: BLE001 - not a Whop company: a cart store reads its own page bundle
                    C.save(C.from_cart_page(slug, store_url))
        return C.load(slug)
    ours = G.REPO / "bench" / "fixpass" / "ours" / "catalog.json"
    if ours.exists():
        cat = json.loads(ours.read_text())
        if store_url.rstrip("/") == cat["site_url"].rstrip("/"):
            return cat
    raise ValueError(f"unsupported store URL {store_url!r}: a *.whop.site page or our own Whop test store")


def generate_tasks(store_url: str, max_per_store: int = G.MAX_PER_STORE) -> list[dict]:
    """Tasks for one store: its v2 tasks (answers re-checked against the catalog) + generated ones.
    Each task has task_id, prompt, url, expected_plan, accept, fact_family (and plan_title on Whop-hosted pages)."""
    cat = store_for_url(store_url)
    v2 = [t for t in G.v2_tasks() if t["store"] == cat["store"]]
    G.validate_v2(v2, [cat])
    tasks = v2 + G.generate(cat, max_per_store, existing=v2)
    CF.register(tasks)
    return tasks


def screen(store_url: str, tasks: list[dict], runs: int = 20, model: str = CF.MODEL,
           total: int | None = None) -> dict:
    """Live-page screen. Returns {"tasks": [per-task summary: runs, failures, failure_rate, ci95, failure_classes,
    kept, ...], "rows": [one dict per run], "runs_path": str}.
    *runs* is per task. *total*, when given, replaces it: exactly *total* runs spread round-robin over the tasks
    (every task once before any twice), all submitted at once with no stagger."""
    from loop import seeded  # noqa: PLC0415

    cat = store_for_url(store_url)
    out = OUT / "api" / cat["store"] / "screen"
    # A seeded copy has no live page: it is screened as served at its own port inside the browser container.
    files = seeded.site_files(store_url) if seeded.is_seeded(store_url) else None
    grid_kw: dict = {}
    if total is not None and tasks:
        total = max(1, total)
        runs = -(-total // len(tasks))  # ceil: enough repeats to cover the cut
        grid_kw = {"limit": total, "parallel": total, "pause": 0}
    rows = runner.run_grid(tasks, repeats=runs, models=[model], out=out, titles=SC.plan_titles(),
                           product_titles=SC.product_titles(), site_files=files, **grid_kw)
    rows = SC.regrade(rows, tasks)
    CF.register(tasks, rows)
    return {"tasks": SC.summarize(rows, tasks), "rows": rows, "runs_path": str(out / "runs.jsonl")}


def write_fix(task: dict, screen_rows: list[dict] | None = None) -> dict:
    """One fix + same-size control for a failing task (the writer never sees the task prompt).
    Returns {"patch": [edits], "control": [edits], "checks": {"fix": [...], "control": [...]}, "accepted": bool,
    "diagnosis": str, "failure_class": str}. Edits are {"find", "replace", "count"} (bench/static_site.py)."""
    CF.register([task], screen_rows)
    rec = CF.write(task["task_id"])
    return {"patch": rec["fix"], "control": rec["control"], "checks": rec["checks"], "accepted": rec["accepted"],
            "diagnosis": rec.get("diagnosis", ""), "failure_class": rec["failure_class"],
            "fix_file": str(CF.FIX_DIR / f"{CF.slug(task['task_id'])}.json")}


def confirm(task: dict, fix: dict | None = None, screen_rows: list[dict] | None = None,
            other_tasks: list[dict] | None = None, parts: str = "main,regression,model2") -> dict:
    """Pre-register, run and decide. Returns {"accepted", "before": [fails, n] (original copy), "after": [fails, n]
    (fix copy), "control": [fails, n], "p": fix-vs-original Fisher p, "p_control", "regression": [...],
    "second_model": {...}, "parity": {"live": [fails, n], "p": ..., "gap": bool}, "checks": {...},
    "results_file": path}. *fix* defaults to the fix file written by write_fix."""
    CF.register([task] + list(other_tasks or []), screen_rows)
    if fix is not None and "patch" in fix:  # an api.write_fix result: make sure its fix file is the one used
        on_disk = CF.load_fix(task["task_id"])
        if on_disk["fix"] != fix["patch"] or on_disk["control"] != fix["control"]:
            raise ValueError("the fix passed in differs from the fix file write_fix saved; rerun write_fix")
    path = CF.results_path(task["task_id"])
    if not path.exists():
        CF.prereg(task["task_id"])
    CF.run(task["task_id"], parts)
    d = CF.analyze(task["task_id"])
    return {"accepted": d["accepted"], "before": list(d["original"]), "after": list(d["fix"]),
            "control": list(d["control"]), "p": d["p_fix"], "p_control": d["p_control"],
            "regression": d["regression"], "second_model": d["model2"],
            "parity": {"live": list(d["live"]), "p": d["p_parity"], "gap": d["parity_gap"]},
            "checks": d["checks"], "results_file": str(path)}


def ship(task: dict, fix: dict | None = None) -> dict:
    """Our own Whop store only: apply the confirmed fix through the Whop API, create a DRAFT Whop experiment, rerun
    shoppers on the live page. Returns {"whop_changes": [...], "experiment_id": str, "experiment_kind": str,
    "live_rerun": {"task": [fails, n], "others": {...}}, "report": path}."""
    from bench.fixpass import ship as S  # noqa: PLC0415 (imports the Whop client only when shipping)

    CF.register([task])
    if fix is not None and "patch" in fix:  # Codex review: never ship something other than what was confirmed
        on_disk = CF.load_fix(task["task_id"])
        if on_disk["fix"] != fix["patch"] or on_disk["control"] != fix["control"]:
            raise ValueError("the fix passed in differs from the confirmed fix file; not shipping")
    state = S.apply(task["task_id"])
    rows = SC.regrade(S.rerun(task["task_id"]), [task] + CF.other_tasks(task))
    report = S.report(task["task_id"])
    by: dict[str, list[int]] = {}
    for r in rows:
        k = by.setdefault(r["task_id"], [0, 0])
        k[0] += not r["success"]
        k[1] += 1
    return {"whop_changes": state["changes"], "experiment_id": state["experiment"]["id"],
            "experiment_kind": state["experiment"]["kind"],
            "live_rerun": {"task": by.get(task["task_id"], [0, 0]),
                           "others": {t: v for t, v in by.items() if t != task["task_id"]}},
            "report": str(report)}


__all__ = ["generate_tasks", "screen", "write_fix", "confirm", "ship", "store_for_url"]
