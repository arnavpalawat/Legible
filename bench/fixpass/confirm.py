"""Fix pass steps 3-4: write one fix + control per kept task, pre-register, confirm (docs/fix-pass.md).

    python -m bench.fixpass.confirm write   <task_id>   # fix writer (Opus via claude -p), checks in code
    python -m bench.fixpass.confirm prereg  <task_id>   # plan -> bench/results/fixpass-confirm-<slug>.md, BEFORE runs
    python -m bench.fixpass.confirm run     <task_id>   # original / fix / control runs, regression, 2nd model
    python -m bench.fixpass.confirm analyze <task_id>   # decision + numbers appended to the results file

Protocol (fixed in code, written into the pre-registration):
- Arms: original / fix / control. whop.site stores: static copies (bench.static_site) served at
  http://127.0.0.1:<port>/ inside the Modal browser container; the port-to-arm map is shuffled per task
  and the URL never names the arm. Whop-hosted store (ours): hidden copies of the product on neutral
  random routes (bench.fixpass.whop_ship.make_variant_products), deleted afterwards.
- n per arm: 45 (100 if the live screen failure rate is < 20%), repeat-major interleaved, so the arms
  run side by side in time; reported per batch of 15.
- Accept iff Fisher (two-sided) fix vs original p < 0.01 with fewer fix failures, AND control vs original
  p >= 0.05, AND no regression, AND the second model is not worse on the fix.
- Regression: each of the store's other tasks, 10 runs on the original copy and 10 on the fix copy;
  a regression is a task that fails more often on the fix copy with Fisher p < 0.10.
- Second model: claude-haiku-5-5, 30 runs each on original and fix; "not worse" = fix failures <= original.
- Parity gate: the copy's original vs the live screen (Fisher). p < 0.05 is reported as a PARITY GAP
  (the copy does not behave like the live page); the fix may still be accepted on the copies, loudly caveated.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import random
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from bench import static_site
from bench.fixpass import checks, nrule, runner, screen, stats, writer
from bench.fixpass import taskgen as G

REPO = G.REPO
FIX_DIR = REPO / "bench" / "fixpass" / "fixes"
RESULTS = REPO / "bench" / "results"
OUT = REPO / "test_output" / "fixpass"
SCREEN_LOG = OUT / "screen" / "runs.jsonl"
MODEL, MODEL2 = "claude-sonnet-5-5", "claude-haiku-5-5"
ALPHA_FIX, ALPHA_CONTROL, ALPHA_REGRESSION, ALPHA_PARITY = 0.01, 0.05, 0.10, 0.05
N_REGRESSION, N_MODEL2, BATCH = 10, 30, 15  # standard rule; the active numbers: nrule
ARMS = ("original", "fix", "control")
# The words failure_class() writes around the family phrase (kept here so the leak guard knows them).
_FC_TEMPLATE = ("Visitors who ended at the wrong plan another did not reach a checkout failed in of visits; "
                "the plan that fits them is wrong_plan lost gave_up tool_error timeout or x")

FAMILY_WORDS = {
    "seats": "needed a plan that covers a certain number of team seats",
    "billing_period": "were comparing monthly and yearly billing for a set number of months",
    "feature": "needed a plan with one specific feature",
    "license": "needed a plan with a specific license",
    "price": "were looking for the lowest price",
    # cart stores
    "unit_count": "needed enough items for a set number of uses at the lowest price",
    "spec": "needed a pack that fits a specific size at the lowest price",
    "included_item": "needed a pack that includes one specific extra at the lowest price",
    "quantity": "needed several packs at the lowest price",
}


def slug(task_id: str) -> str:
    return task_id.replace("/", "__")


# Tasks and screen rows handed in through bench.fixpass.api (any store), on top of the registered task file.
_REG_TASKS: dict[str, dict] = {}
_REG_ROWS: dict[str, list[dict]] = {}


def register(tasks: list[dict], rows: list[dict] | None = None) -> None:
    """Make tasks (and their live screen rows) known to this module without the registered task file."""
    for t in tasks:
        _REG_TASKS[t["task_id"]] = t
    for r in rows or []:
        _REG_ROWS.setdefault(r["task_id"], []).append(r)


def all_tasks() -> list[dict]:
    known = {t["task_id"]: t for t in screen.load_task_file()}
    known.update(_REG_TASKS)
    return list(known.values())


def task_by_id(task_id: str) -> dict:
    return _REG_TASKS.get(task_id) or next(t for t in screen.load_task_file() if t["task_id"] == task_id)


def catalog_for(store: str) -> dict:
    return next(c for c in G.load_catalogs() if c["store"] == store)


def is_ours(task: dict) -> bool:
    return task["store"] == "legible-teams"


def screen_rows(task_id: str) -> list[dict]:
    rows = _REG_ROWS.get(task_id) or [r for r in runner.load_rows(SCREEN_LOG) if r["task_id"] == task_id]
    return screen.regrade(rows, [task_by_id(task_id)])


def _products(cat: dict) -> list[str]:
    return [p["title"] for p in cat["products"]]


def failure_class(task: dict, rows: list[dict], cat: dict) -> str:
    """One plain sentence about what went wrong, from the fact family and the outcomes (no task text)."""
    fails = [r for r in rows if not r["success"]]
    titles = [G.plan_label(p) for p in cat["plans"]]
    picks = Counter()
    for r in fails:
        if r.get("cart_seen") is not None:  # cart store: what the cart held
            if r["failure"] in ("wrong_pack", "wrong_color", "wrong_quantity", "extra_items"):
                picks[screen._pick(r)] += 1
            continue
        named = runner.chosen_titles(r.get("plan_line", ""), titles, _products(cat)) if r.get("plan_line") else []
        if r["failure"] == "wrong_plan":
            picks[" or ".join(named) or (writer.plan_for_url(r.get("checkout", ""), cat) or "another plan")] += 1
    other = Counter(r["failure"] for r in fails
                    if r["failure"] not in ("wrong_plan", "wrong_pack", "wrong_color", "wrong_quantity", "extra_items"))
    who = FAMILY_WORDS.get(task.get("fact_family", ""), "had a specific need")
    parts = []
    if picks:
        parts.append("ended at the wrong plan (" + ", ".join(f"{k} x{v}" for k, v in picks.most_common()) + ")")
    if other:
        parts.append("did not reach a checkout (" + ", ".join(f"{k} x{v}" for k, v in other.items()) + ")")
    if task.get("cart"):
        right = " + ".join(f"{x['qty']} x {x['pack']}" for x in task["cart"]["lines"])
        if picks:  # the color is the visitor's own choice (from the request), so the writer sees packs only
            picks = Counter({" ".join(re.sub(r" \([^)]*\)", "", k).split()): v for k, v in picks.items()})
        parts = []
        if picks:
            parts.append("ended with the wrong cart (" + ", ".join(f"{k} x{v}" for k, v in picks.most_common()) + ")")
        if other:
            parts.append("did not finish a cart (" + ", ".join(f"{k} x{v}" for k, v in other.items()) + ")")
        return (f"Visitors who {who} {' or '.join(parts) or 'failed'} in {len(fails)} of {len(rows)} visits; "
                f"the cart that fits them is {right}.")
    right = G.plan_label(next(p for p in cat["plans"] if p["plan_id"] == task["expected_plan"]))
    return (f"Visitors who {who} {' or '.join(parts) or 'failed'} in {len(fails)} of {len(rows)} visits; "
            f"the plan that fits them is {right}.")


def page_for(task: dict) -> tuple[str, dict[str, bytes]]:
    """(index html, mirrored files) of the live page the shopper starts on."""
    files = static_site.mirror(task["url"]) if not is_ours(task) else {"index.html": static_site._get(task["url"])}
    return files["index.html"].decode("utf-8", "replace"), files


def _trace_rows(rows: list[dict], cat: dict) -> list[dict]:
    titles = [G.plan_label(p) for p in cat["plans"]]
    out = []
    for r in rows:
        if r["success"]:
            continue
        r = dict(r)
        if r.get("cart_seen") is not None:  # cart store: the packs in the last cart shown (no colors, no counts asked)
            r["_plan"] = " + ".join(f"{x['qty']} x {x['pack']}" for x in r["cart_seen"]["lines"]) or "empty cart"
        elif r.get("plan_line"):  # Whop-hosted page: the plan is only in the PLAN line; pass its catalog title only
            named = runner.chosen_titles(r["plan_line"], titles, _products(cat))
            r["checkout"] = r.get("checkout", "")
            r["_plan"] = " or ".join(named)
        out.append(r)
    return out[:6]


_WORD = __import__("re").compile(r"[a-z0-9]+(?:['’][a-z]+)?")


def assert_no_prompt_words(prompt: str, shown: object, page_text: str, cat: dict) -> None:
    """Codex review: the 6-word-window guard misses a prompt spread over several fields. Every word of the task
    prompt that is NOT on the page or in the catalog could only have come from the prompt; none may appear
    anywhere in what the writer is shown (traces, failure class)."""
    fixed = " ".join(FAMILY_WORDS.values()) + " " + _FC_TEMPLATE + " whop com checkout plan"  # our own wording
    known = set(_WORD.findall((page_text + " " + checks.catalog_text(cat) + " " + fixed).lower()))
    known |= checks.FUNCTION_WORDS
    only_prompt = {w for w in _WORD.findall(prompt.lower()) if w not in known and len(w) > 2}
    seen = set(_WORD.findall(json.dumps(shown, ensure_ascii=False).lower()))
    leaked = sorted(only_prompt & seen)
    if leaked:
        raise writer.PromptLeakError(f"task-prompt-only words reach the fix writer: {leaked}")


_FIELD_WHERE = {("product", "headline"): "product headline (shown at the top of the product page)",
                ("product", "description"): "product description (shown on the product page)",
                ("plan", "title"): "plan name", ("plan", "description"): "plan description (shown only after a "
                                                                          "visitor opens that plan's details)",
                ("plan", "metadata.custom_cta"): "plan button label"}


# Words that carry each failure family's decision fact. The control may use none of them (Codex review: a control
# that adds a competing decision fact of the same kind is a second fix, not a placebo). The fix may.
FAMILY_TERMS = {
    "seats": {"seat", "seats", "team", "teams", "people", "person", "members", "users", "individual"},
    "billing_period": {"month", "monthly", "months", "year", "yearly", "years", "annual", "annually", "billed",
                       "billing", "save", "saves", "upfront"},
    "price": {"price", "priced", "cheap", "cheapest", "cost", "costs", "save", "lowest", "free"},
    "license": {"license", "licence", "commercial", "personal", "use"},
    "unit_count": {"clip", "clips", "cable", "cables", "enough", "pack", "packs"},
    "spec": {"mm", "fit", "fits", "thick", "thickness", "size", "wide", "cable", "cables"},
    "included_item": {"includes", "included", "label", "labels", "card", "plate", "plates", "box"},
    "quantity": {"clip", "clips", "pack", "packs", "set", "sets", "kit", "kits", "bulk"},
}


def _with_family_guard(task: dict, extra):
    terms = FAMILY_TERMS.get(task.get("fact_family", ""), set())

    def check(edits: list, *, role: str = "") -> list[str]:
        return extra(edits) if extra else []

    def check_control(edits: list) -> list[str]:
        added = " ".join(checks.added_text(e["find"], e["replace"]) for e in edits if isinstance(e, dict)
                         and isinstance(e.get("find"), str) and isinstance(e.get("replace"), str)).lower()
        bad = sorted(set(re.findall(r"[a-z]+", added)) & terms)
        return [f"control uses {bad}, words of the failure's own kind of fact; a control must be about something "
                "else"] if bad else []

    check.control = check_control  # type: ignore[attr-defined]
    return check


def whop_edit_rules(task: dict):
    """On our Whop-hosted page only the store's own fields can change (the fix is applied through the Whop API):
    (prompt text listing those fields, a check that every edit maps onto exactly one of them). ("", None) for
    whop.site pages, where any visible text can change."""
    if not is_ours(task):
        return "", None
    from bench.fixpass import whop_ship  # noqa: PLC0415
    prod, plans = whop_ship._live(whop_ship.Whop(), whop_ship._read("store.json", {})["product_id"])
    lines = []
    for kind, field in whop_ship.EDITABLE:
        for obj in ([prod] if kind == "product" else plans):
            v = whop_ship._field_value(obj, field)
            if v:
                who = "" if kind == "product" else f" of plan {obj.get('title')}"
                lines.append(f"- {_FIELD_WHERE[(kind, field)]}{who}: {v!r}")
    text = ("This is a product page hosted by Whop. A fix is applied by changing the store's own text fields "
            "through Whop's API, so every edit's find text must lie inside one of the fields below. Everything "
            "else on the page (Whop's buttons and menus, option counters, prices) is Whop's interface and cannot "
            "be edited.\n" + "\n".join(lines))

    def check(edits: list) -> list[str]:
        try:
            whop_ship.edits_to_fields([{k: e[k] for k in ("find", "replace") if k in e} for e in edits], prod, plans)
        except (ValueError, KeyError, TypeError) as e:
            return [f"cannot be applied through the Whop API: {e}"]
        return []

    return text, check


def write(task_id: str) -> dict:
    task, rows = task_by_id(task_id), screen_rows(task_id)
    cat = catalog_for(task["store"])
    html, files = page_for(task)
    fc = failure_class(task, rows, cat)
    raw = _trace_rows(rows, cat)
    traces = writer.strip_traces(raw, task["prompt"], cat)
    for t, r in zip(traces, raw):
        if r.get("_plan"):
            t["outcome"]["ended_at_plan"] = r["_plan"]
    outline = checks.visible_text(html)
    assert_no_prompt_words(task["prompt"], {"traces": traces, "failure_class": fc}, outline, cat)
    constraints, extra = whop_edit_rules(task)
    extra = _with_family_guard(task, extra)
    res = writer.write_fix(store=task["store"], failure_class=fc, page_outline=outline, traces=traces, catalog=cat,
                           page_html=html, forbidden_text=task["prompt"], constraints=constraints, extra_check=extra)
    for arm in ("fix", "control"):  # static_site wants the count across the HTML and its JS bundles
        for e in res[arm]:
            e["count"] = sum(d.decode("utf-8", "replace").count(e["find"]) for n, d in files.items()
                             if Path(n).suffix in static_site.TEXT_EXT)
    rec = {"task_id": task_id, "store": task["store"], "fact_family": task.get("fact_family"),
           "written": datetime.now().strftime("%Y-%m-%d %H:%M"), "writer_model": writer.DEFAULT_MODEL,
           "failure_class": fc, "writer_saw": {"failure_class": fc, "page_outline_chars": len(outline),
                                               "traces": len(traces), "task_prompt": "never shown"},
           "page_sha256": hashlib.sha256(html.encode()).hexdigest(), **res}
    rec.pop("raw", None)
    FIX_DIR.mkdir(parents=True, exist_ok=True)
    (FIX_DIR / f"{slug(task_id)}.json").write_text(json.dumps(rec, indent=1) + "\n")
    return rec


def load_fix(task_id: str) -> dict:
    return json.loads((FIX_DIR / f"{slug(task_id)}.json").read_text())


def fix_sha(fx: dict) -> str:
    """Identity of a fix + control (what a confirm run measured)."""
    return hashlib.sha256(json.dumps([fx["fix"], fx["control"]], sort_keys=True).encode()).hexdigest()


def _bind_runs(task_id: str, fx: dict, *, create: bool) -> None:
    """Codex review: confirm rows resume by (task, model, repeat), so a rewritten fix could inherit the old fix's
    runs. The run directory records the fix it measured; a different fix is refused."""
    out = OUT / "confirm" / slug(task_id)
    marker = out / "fix.sha256"
    want = fix_sha(fx)
    if marker.exists():
        if marker.read_text().strip() != want:
            raise SystemExit(f"[confirm] {out} holds runs of a different fix ({marker.read_text().strip()[:12]}); "
                             f"move it away before confirming fix {want[:12]}")
    elif create:
        out.mkdir(parents=True, exist_ok=True)
        marker.write_text(want + "\n")
    else:
        raise SystemExit(f"[confirm] {out} has no fix.sha256: these runs are not bound to a fix")


def live_rate(task_id: str) -> tuple[int, int]:
    rows = screen_rows(task_id)
    return sum(not r["success"] for r in rows), len(rows)


def n_per_arm(task_id: str) -> int:
    """Runs per arm under the active n rule (bench/fixpass/nrule.py)."""
    k, n = live_rate(task_id)
    return nrule.main_n(k / n if n else None)


def ports(task_id: str) -> dict[str, int]:
    """arm -> port, shuffled per task (seeded by the task id, so the pre-registration can state it)."""
    p = [8001, 8002, 8003]
    random.Random(task_id).shuffle(p)
    return dict(zip(ARMS, p))


def other_tasks(task: dict) -> list[dict]:
    return [t for t in all_tasks() if t["store"] == task["store"] and t["task_id"] != task["task_id"]]


def results_path(task_id: str) -> Path:
    return RESULTS / f"fixpass-confirm-{slug(task_id)}.md"


def prereg(task_id: str) -> Path:
    task, fx = task_by_id(task_id), load_fix(task_id)
    k, n = live_rate(task_id)
    npa = n_per_arm(task_id)
    lines = [f"# Fix pass confirm: {task_id}", "",
             f"## Pre-registration (written {datetime.now().strftime('%Y-%m-%d %H:%M')}, before any confirm run)", "",
             f"- **Task:** {task['prompt']}",
             f"- **Expected:** {task.get('plan_title') or task['expected_plan']} {task['expected_price']} "
             f"(fact family: {task.get('fact_family')})",
             f"- **Live screen:** {stats.rate(k, n)} failed (claude-sonnet-5-5, browser).",
             f"- **Failure class given to the fix writer:** {fx['failure_class']}",
             f"- **Fix writer:** {fx['writer_model']} via claude -p; saw the failure class, the page's visible text, "
             f"{fx['writer_saw']['traces']} stripped failed traces and the catalog; never the task prompt. "
             f"Accepted by the code checks: {fx['accepted']} (attempt {fx['attempts']}).",
             f"- **Writer's diagnosis:** {fx.get('diagnosis', '')}", "",
             "**Fix** (find -> replace):", ""]
    lines += [f"- `{e['find']}` -> `{e['replace']}`" for e in fx["fix"]]
    lines += ["", "**Control** (same size, same spots, a fact unrelated to the failure):", ""]
    lines += [f"- `{e['find']}` -> `{e['replace']}`" for e in fx["control"]]
    where = ("hidden copies of the Whop product on neutral random routes (whop_ship.make_variant_products)"
             if is_ours(task) else f"static copies, ports {ports(task_id)} (URL shows only the port)")
    lines += ["", "**Plan:**", "",
              f"- Arms: original / fix / control, {where}.",
              f"- n rule: {nrule.LABEL[nrule.name()]}.",
              f"- {npa} runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved "
              f"(batches of {BATCH}).",
              f"- Accept iff Fisher fix vs original p < {ALPHA_FIX} (fix fails less), control vs original "
              f"p >= {ALPHA_CONTROL}, no regression, second model not worse.",
              f"- Regression: the store's other tasks ({len(other_tasks(task))}), {nrule.regression_n()} runs each on the "
              f"original and fix copies; regression = fix fails more with Fisher p < {ALPHA_REGRESSION}.",
              f"- Second model: {MODEL2}, {nrule.model2_n()} runs each on original and fix; not worse = fix failures <= "
              f"original failures.",
              f"- Parity gate: copy original vs live screen, Fisher p < {ALPHA_PARITY} = PARITY GAP, reported.", ""]
    p = results_path(task_id)
    p.write_text("\n".join(lines) + "\n")
    return p


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------

def _arm_tasks(task: dict, urls: dict[str, str], sha: str = "") -> tuple[list[dict], dict]:
    """Arm copies of *task*. Every row records its arm ("arm" and "variant") and the sha256 of the pre-registered
    fix + control the confirm ran ("fix_sha256"), so a counted run can be bound to the pre-registration (loop/)."""
    tasks, extra = [], {}
    for arm, url in urls.items():
        t = dict(task, task_id=f"{task['task_id']}~{arm}", url=url)
        tasks.append(t)
        extra[t["task_id"]] = {"arm": arm, "variant": arm, "base_task": task["task_id"], "fix_sha256": sha}
    return tasks, extra


INFRA_ERRORS = ("no_browser_steps", "cli:")


def is_infra(row: dict) -> bool:
    """A run that measured nothing about the page: no browser step at all, or the CLI itself crashed."""
    e = row.get("error") or ""
    return row.get("turns") == 0 or any(e.startswith(x) for x in INFRA_ERRORS)


def requeue_infra(task_id: str) -> int:
    """Rule added after the 18:00 Modal outage (Dec 12), applied the same way to every arm and every task, not
    pre-registered: infrastructure runs (is_infra) are moved to infra_excluded.jsonl and run again, so each arm
    still gets its pre-registered n. analyze reports how many were excluded per part and arm."""
    out = OUT / "confirm" / slug(task_id)
    moved = 0
    for part in ("main", "regression", "model2"):
        log = out / part / "runs.jsonl"
        if not log.exists():
            continue
        rows = runner.load_rows(log)
        bad = [r for r in rows if is_infra(r)]
        if not bad:
            continue
        with (out / part / "infra_excluded.jsonl").open("a") as f:
            for r in bad:
                f.write(json.dumps(r) + "\n")
        tmp = log.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(json.dumps(r) + "\n" for r in rows if not is_infra(r)))
        tmp.replace(log)
        moved += len(bad)
    return moved


def infra_excluded(task_id: str) -> dict[str, dict[str, int]]:
    out = OUT / "confirm" / slug(task_id)
    res: dict[str, dict[str, int]] = {}
    for part in ("main", "regression", "model2"):
        f = out / part / "infra_excluded.jsonl"
        if f.exists():
            res[part] = dict(Counter(r.get("arm", "?") for r in runner.load_rows(f)))
    return res


def stamp_rows(task_id: str) -> int:
    """Backfill variant / fix_sha256 / ts on confirm rows written before rows carried them (run dirs are bound to
    one fix by fix.sha256, checked before this). ts comes from the run's run.json mtime ("ts_source"). Returns the
    number of rows changed."""
    out = OUT / "confirm" / slug(task_id)
    marker = out / "fix.sha256"
    if not marker.exists():
        return 0
    sha = marker.read_text().strip()
    changed = 0
    for part in ("main", "regression", "model2"):
        log = out / part / "runs.jsonl"
        if not log.exists():
            continue
        rows = runner.load_rows(log)
        for r in rows:
            add = {}
            if "variant" not in r and r.get("arm"):
                add["variant"] = r["arm"]
            if not r.get("fix_sha256"):
                add["fix_sha256"] = sha
            if not r.get("ts"):
                rj = out / part / r["task_id"].replace("/", "__") / "browser" / r["model"] / f"r{r['repeat']}" / "run.json"
                if rj.exists():
                    add["ts"] = datetime.fromtimestamp(rj.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
                    add["ts_source"] = "run.json mtime"
            if add:
                r.update(add)
                changed += 1
        if changed:
            tmp = log.with_suffix(".jsonl.tmp")
            tmp.write_text("".join(json.dumps(r) + "\n" for r in rows))
            tmp.replace(log)
    return changed


def _site(task: dict, fx: dict) -> tuple[dict[str, str], dict[str, bytes] | None, Path | None]:
    """arm -> URL the shopper starts on, plus the static files (whop.site) to serve."""
    if is_ours(task):
        from bench.fixpass import whop_ship  # noqa: PLC0415
        reg = whop_ship._read("variants.json", {})
        live = {a: reg[a] for a in ARMS if a in reg and not reg[a].get("deleted_at")}
        key = {"task_id": task["task_id"], "fix_sha256": hashlib.sha256(
            json.dumps([fx["fix"], fx["control"]], sort_keys=True).encode()).hexdigest()}
        if live and whop_ship._read("variants_task.json", {}) != key:  # variants of another task's fix
            whop_ship.delete_variant_products(list(live))
            live = {}
        if len(live) < 3:
            base = whop_ship._read("store.json", {})["product_id"]
            whop_ship.make_variant_products(base, {"original": [], "fix": fx["fix"], "control": fx["control"]})
            whop_ship._write("variants_task.json", key)
            reg = whop_ship._read("variants.json", {})
        return {a: reg[a]["url"] for a in ARMS}, None, None
    pm = ports(task["task_id"])
    spec = {"url": task["url"], "variants": {str(pm[a]): {"name": a, "edits": fx[a] if a != "original" else []}
                                              for a in ARMS}}
    site = OUT / "confirm" / slug(task["task_id"]) / "site"
    static_site.build(spec, site)
    return {a: f"http://127.0.0.1:{pm[a]}/" for a in ARMS}, static_site.load_site(site), site


def run(task_id: str, parts: str = "main,regression,model2") -> None:
    task, fx = task_by_id(task_id), load_fix(task_id)
    if not fx["accepted"]:
        raise SystemExit(f"[confirm] the fix for {task_id} did not pass the code checks; nothing to confirm")
    _bind_runs(task_id, fx, create=True)
    n = requeue_infra(task_id)
    if n:
        print(f"[confirm] {n} infrastructure runs excluded and queued again (infra_excluded.jsonl)")
    urls, files, _ = _site(task, fx)
    out = OUT / "confirm" / slug(task_id)
    titles, ptitles = screen.plan_titles(), screen.product_titles()
    arms, extra = _arm_tasks(task, urls, fix_sha(fx))
    want = parts.split(",")
    jobs = []
    if "main" in want:
        jobs.append(lambda: runner.run_grid(arms, repeats=n_per_arm(task_id), models=[MODEL], out=out / "main",
                                            site_files=files, titles=titles, product_titles=ptitles, extra=extra))
    if "regression" in want:
        reg_tasks, reg_extra = [], {}
        for t in other_tasks(task):
            ts, ex = _arm_tasks(t, {a: urls[a] for a in ("original", "fix")}, fix_sha(fx))
            reg_tasks += ts
            reg_extra.update(ex)
        if reg_tasks:
            jobs.append(lambda: runner.run_grid(reg_tasks, repeats=nrule.regression_n(), models=[MODEL],
                                                out=out / "regression", site_files=files, titles=titles,
                                                product_titles=ptitles, extra=reg_extra))
    if "model2" in want:
        jobs.append(lambda: runner.run_grid([a for a in arms if a["task_id"].endswith(("~original", "~fix"))],
                                            repeats=nrule.model2_n(), models=[MODEL2], out=out / "model2", site_files=files,
                                            titles=titles, product_titles=ptitles, extra=extra))
    # The three parts run at the same time (each grid is interleaved repeat-major within itself); on Modal they
    # share one process-wide cap on concurrent shopper containers (bench.modal_shopper).
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

    with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as pool:
        for f in [pool.submit(j) for j in jobs]:
            f.result()


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def _fails(rows: list[dict], arm: str, task_id: str | None = None) -> tuple[int, int]:
    rs = [r for r in rows if r.get("arm") == arm and (task_id is None or r.get("base_task") == task_id)]
    return sum(not r["success"] for r in rs), len(rs)


def decide(main: list[dict], regression: list[dict], model2: list[dict], live: tuple[int, int],
           others: list[str]) -> dict:
    o, f, c = (_fails(main, a) for a in ARMS)
    p_fix = stats.fisher(f[0], f[1], o[0], o[1]) if o[1] and f[1] else 1.0
    p_ctrl = stats.fisher(c[0], c[1], o[0], o[1]) if o[1] and c[1] else 1.0
    regs = []
    for tid in others:
        ro, rf = _fails(regression, "original", tid), _fails(regression, "fix", tid)
        if not ro[1] or not rf[1]:
            continue
        p = stats.fisher(rf[0], rf[1], ro[0], ro[1])
        regs.append({"task_id": tid, "original": ro, "fix": rf, "p": p,
                     "regression": rf[0] > ro[0] and p < ALPHA_REGRESSION})
    m2o, m2f = _fails(model2, "original"), _fails(model2, "fix")
    p_m2 = stats.fisher(m2f[0], m2f[1], m2o[0], m2o[1]) if m2o[1] and m2f[1] else 1.0
    p_par = stats.fisher(o[0], o[1], live[0], live[1]) if o[1] and live[1] else 1.0
    batches = {}
    for arm in ARMS:
        rs = sorted((r for r in main if r.get("arm") == arm), key=lambda r: r["repeat"])
        for b in range(0, len(rs), BATCH):
            chunk = rs[b:b + BATCH]
            batches.setdefault(arm, []).append(f"{sum(not r['success'] for r in chunk)}/{len(chunk)}")
    checks_ = {
        "fix_beats_original": f[0] < o[0] and p_fix < ALPHA_FIX,
        "control_not_significant": p_ctrl >= ALPHA_CONTROL,
        "no_regression": not any(r["regression"] for r in regs),
        "model2_not_worse": bool(m2f[1]) and m2f[0] <= m2o[0],
    }
    return {"original": o, "fix": f, "control": c, "p_fix": p_fix, "p_control": p_ctrl, "batches": batches,
            "regression": regs, "model2": {"original": m2o, "fix": m2f, "p": p_m2},
            "live": live, "p_parity": p_par, "parity_gap": p_par < ALPHA_PARITY,
            "checks": checks_, "accepted": all(checks_.values())}


def planned_n_short(task: dict, rows: dict[str, list[dict]]) -> list[str]:
    """Arms below their pre-registered n: main n_per_arm each, regression nrule.regression_n() per (task, arm), model2
    nrule.model2_n() per arm."""
    short = []
    n = n_per_arm(task["task_id"])
    have = Counter(r.get("arm") for r in rows["main"])
    short += [f"main {a}: {have[a]}/{n}" for a in ARMS if have[a] < n]
    reg = Counter((r.get("base_task"), r.get("arm")) for r in rows["regression"])
    for t in other_tasks(task):
        short += [f"regression {t['task_id']} {a}: {reg[(t['task_id'], a)]}/{nrule.regression_n()}"
                  for a in ("original", "fix") if reg[(t["task_id"], a)] < nrule.regression_n()]
    m2 = Counter(r.get("arm") for r in rows["model2"])
    short += [f"model2 {a}: {m2[a]}/{nrule.model2_n()}" for a in ("original", "fix") if m2[a] < nrule.model2_n()]
    return short


def analyze(task_id: str) -> dict:
    task = task_by_id(task_id)
    _bind_runs(task_id, load_fix(task_id), create=False)
    stamp_rows(task_id)
    out = OUT / "confirm" / slug(task_id)
    rows = {k: screen.regrade(runner.load_rows(out / k / "runs.jsonl"), all_tasks())
            for k in ("main", "regression", "model2")}
    d = decide(rows["main"], rows["regression"], rows["model2"], live_rate(task_id),
               [t["task_id"] for t in other_tasks(task)])
    d["task_id"] = task_id
    d["fix_sha256"] = fix_sha(load_fix(task_id))
    d["infra_excluded"] = infra_excluded(task_id)
    left = sum(is_infra(r) for v in rows.values() for r in v)
    if left:
        raise SystemExit(f"[confirm] {left} infrastructure runs still counted; run `confirm run {task_id}` again")
    # Every arm must reach its planned n with counted (non-infrastructure) runs, or the confirm does not count.
    short = planned_n_short(task, rows)
    d["planned_n_short"] = short
    d["checks"]["planned_n_reached"] = not short
    d["accepted"] = all(d["checks"].values())
    d["status"] = "incomplete" if short else ("accepted" if d["accepted"] else "rejected")
    wrong = Counter((r.get("arm"), (r.get("plan_line") or r.get("checkout") or "")[:50]) for r in rows["main"]
                    if not r["success"])
    r = lambda kn: stats.rate(*kn)
    lines = ["", f"## Results (analyzed {datetime.now().strftime('%Y-%m-%d %H:%M')})", "",
             (f"**Decision: INCOMPLETE — not counted.** {len(short)} arm(s) short of the planned n (listed below); "
              "the numbers in this section are partial and support no conclusion." if short else
              f"**Decision: {'ACCEPTED' if d['accepted'] else 'NOT ACCEPTED'}** "
              f"({', '.join(k for k, v in d['checks'].items() if not v) or 'all checks pass'}"
              f"{' failed' if not d['accepted'] else ''})"), "",
             "| arm | failures (95% CI) | per batch of 15 | Fisher vs original |", "|---|---|---|---|",
             f"| original | {r(d['original'])} | {', '.join(d['batches'].get('original', []))} | — |",
             f"| fix | {r(d['fix'])} | {', '.join(d['batches'].get('fix', []))} | p = {d['p_fix']:.2g} |",
             f"| control | {r(d['control'])} | {', '.join(d['batches'].get('control', []))} | "
             f"p = {d['p_control']:.2g} |", "",
             f"- **Parity (copy original vs live screen):** copy {r(d['original'])} vs live {r(d['live'])}, "
             f"p = {d['p_parity']:.2g}" + (" — **PARITY GAP: the copy does not fail like the live page.**"
                                            if d["parity_gap"] else " (consistent)."),
             "- **Infrastructure runs** (rule added after the Dec 12 18:00 Modal outage, applied identically to every "
             "arm and model, not pre-registered): a run with zero browser steps or a crashed CLI measured nothing about "
             "the page, so it is excluded and replaced by a fresh run until every arm reaches its planned n. "
             "Excluded: " + (", ".join(f"{part} " + "/".join(f"{a} {k}" for a, k in sorted(v.items()))
                                       for part, v in d["infra_excluded"].items()) or "none") + "."
             + (f" **Arms short of planned n: {'; '.join(d['planned_n_short'])} — the confirm does not count.**"
                if d["planned_n_short"] else " Every arm reached its planned n."),
             f"- **Second model ({MODEL2}):** original {r(d['model2']['original'])}, fix {r(d['model2']['fix'])}, "
             f"p = {d['model2']['p']:.2g}.",
             "- **Regression (store's other tasks, original copy vs fix copy):** " + ("; ".join(
                 f"{x['task_id'].split('/', 1)[1]} {x['original'][0]}/{x['original'][1]} -> {x['fix'][0]}/{x['fix'][1]}"
                 f"{' **REGRESSION**' if x['regression'] else ''}" for x in d["regression"]) or "none run"),
             "- **Failed runs' picks (arm, plan line / checkout):** " + ("; ".join(
                 f"{a}: {p or '(none)'} x{n}" for (a, p), n in wrong.most_common()) or "none"), ""]
    p = results_path(task_id)
    text = p.read_text()
    prereg_part, _, old = text.partition("\n## Results")
    if old:  # re-analysis replaces the earlier results section (git history keeps it); the pre-registration stays
        lines.insert(2, "_Re-analyzed; this replaces an earlier results section (see git history)._")
        lines.insert(3, "")
    p.write_text(prereg_part.rstrip("\n") + "\n" + "\n".join(lines) + "\n")
    (RESULTS / f"fixpass-confirm-{slug(task_id)}.json").write_text(json.dumps(d, indent=1) + "\n")
    return d


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.fixpass.confirm")
    ap.add_argument("cmd", choices=["write", "prereg", "run", "analyze"])
    ap.add_argument("task_id")
    ap.add_argument("--parts", default="main,regression,model2")
    a = ap.parse_args(argv)
    if a.cmd == "write":
        rec = write(a.task_id)
        print(json.dumps({k: rec[k] for k in ("accepted", "attempts", "fix", "control", "checks", "diagnosis")},
                         indent=1))
    elif a.cmd == "prereg":
        print(prereg(a.task_id))
    elif a.cmd == "run":
        run(a.task_id, a.parts)
    else:
        d = analyze(a.task_id)
        print(json.dumps({k: d[k] for k in ("accepted", "checks", "original", "fix", "control", "p_fix",
                                            "p_control", "p_parity")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
