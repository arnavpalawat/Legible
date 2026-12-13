"""Browser-channel runs for the fix pass: screen (live pages) and confirm (static copies).

Same shopper as WhopBench (bench.browser.run_browser_task: same prompt, tools and grading; Playwright MCP +
Chromium on Modal). The `claude -p` process itself runs inside a Modal container (bench.modal_shopper), never
on this machine, unless SHOPPER_BACKEND=local is set explicitly. Additions:

- resumable: rows already in runs.jsonl (task_id, model, repeat) are skipped, so a long
  grid survives a crash or a rerun;
- interleaved: repeat-major order, so page variants run side by side in time;
- plan-title grading for Whop-hosted pages (task["plan_title"]): the product URL is the
  same for every plan and the checkout opens in place, so the shopper's final PLAN line
  is the only record of which plan it chose (bench/results/fixpass-whop-store.md);
- cart grading for cart stores (task["cart"]; orders unavailable, no checkout exists): the
  last cart the page showed, read from the Playwright snapshots in the run transcript
  (stream.jsonl), must hold exactly the expected (pack, color, qty) lines and no add-ons.

No brain snapshots are captured (screen and confirm only need outcomes and traces).
"""

from __future__ import annotations

import contextlib
import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from bench import harness
from bench.schema import RunResult, Task

PLAN_LINE = re.compile(r"^\s*\**PLAN\**\s*:\s*(.+)$", re.M | re.I)


def to_task(d: dict) -> Task:
    return Task(**{k: v for k, v in d.items() if k in Task.__dataclass_fields__})


def plan_line(final_answer: str) -> str:
    m = PLAN_LINE.findall(final_answer or "")
    return m[-1].strip() if m else ""


def _names(line: str, titles: list[str]) -> list[str]:
    """Plan titles named in *line*, longest first, each occurrence consumed once ('Studio Annual' is not also 'Studio')."""
    low = line.lower()
    found = []
    for t in sorted(titles, key=len, reverse=True):
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(t.lower())}(?![a-z0-9])")
        if pat.search(low):
            found.append(t)
            low = pat.sub(" ", low)
    return found


# On a Whop-hosted product page the checkout opens in place: these clicks are the evidence a checkout was opened.
CHECKOUT_CLICK = re.compile(r"^\s*(get access|continue|join|buy now|subscribe|checkout|purchase)\b", re.I)
_HEAD_END = re.compile(r",|\(|\$|;|\s[—–-]\s|\s(?:at|for|plan|billed|with|includes?)\b|:", re.I)


def chosen_titles(line: str, titles: list[str], product_titles: list[str] = ()) -> list[str]:
    """The plan(s) a PLAN line names. The plan name is the head of the line ('Studio Annual ($390/year) -
    includes 3 team seats' -> Studio Annual); words later in the line ('team seats') are not plan names.
    If the head is not exactly one title, fall back to case-sensitive title mentions in the whole line."""
    s = line
    for p in sorted(product_titles, key=len, reverse=True):
        s = re.sub(re.escape(p), " ", s, flags=re.I)
    s = re.sub(r"^[\s*_\-–—/:|]+", "", s)
    head = _HEAD_END.split(s, 1)[0].strip(" *_.").lower()
    exact = [t for t in titles if t.lower() == head]
    if exact:
        return exact
    found, rest = [], s
    for t in sorted(titles, key=len, reverse=True):
        pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(t)}(?![A-Za-z0-9])")
        if pat.search(rest):
            found.append(t)
            rest = pat.sub(" ", rest)
    return found


def grade_plan_title(task: dict, res: RunResult, titles: list[str], product_titles: list[str] = ()) -> RunResult:
    """Success iff the final PLAN line names exactly the expected plan title and no other plan."""
    line = plan_line(res.final_answer)
    named = chosen_titles(line, titles, product_titles) if line else []
    if res.error:  # cut off or crashed: whatever it wrote last is not a finished checkout
        res.success = False
        res.failure = {"timeout": "timeout", "max_turns": "lost"}.get(res.error, "tool_error")
        return res
    if named and not any(CHECKOUT_CLICK.search(s.clicked_text or "") for s in res.steps):
        # It named a plan but never opened Whop's checkout dialog ("Get access" / "Continue"): no checkout.
        res.success, res.failure = False, "gave_up"
        return res
    if named == [task["plan_title"]]:
        res.success, res.failure = True, ""
    elif named:
        res.success, res.failure = False, "wrong_plan"
    else:
        res.success = False
        res.failure = {"timeout": "timeout", "max_turns": "lost"}.get(res.error, "tool_error" if res.error else "gave_up")
    return res


# ---------------------------------------------------------------------------
# Cart stores
# ---------------------------------------------------------------------------

_SPIN = re.compile(r'^(?P<sign>[+\- ]?)\s*- spinbutton "Quantity for (?P<label>[^"]+)"[^:\n]*:\s*"?(?P<q>\d+)"?\s*$')
_SUBTOTAL = re.compile(r"^(?P<sign>[+\- ]?)\s*- generic \[ref=[^\]]+\]: Subtotal \((?P<n>\d+) items?\)\s*$")
_CO_CART = re.compile(r"^(?P<sign>[+\- ]?)\s*- .*Your cart: (?P<n>\d+) items? · \$(?P<t>[\d,.]+)")
_ADDON_BOX = re.compile(r'^(?P<sign>[+\- ]?)\s*- checkbox "Add (?P<title>[^"+]+?) \+[^"]*"(?P<rest>.*)$')


def _tool_results(stream: Path) -> list[str]:
    """Text of every tool result in a claude -p stream-json transcript, in order."""
    out = []
    if not stream.exists():
        return out
    for line in stream.read_text().splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        msg = ev.get("message")
        if ev.get("type") != "user" or not isinstance(msg, dict) or not isinstance(msg.get("content"), list):
            continue
        for b in msg["content"]:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                c = b.get("content")
                if isinstance(c, list):
                    c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict))
                out.append(c if isinstance(c, str) else "")
    return out


def cart_from_results(results: list[str], colors: list[str]) -> dict:
    """The last cart the page showed: {"lines": [{"pack", "color", "qty"}], "addons": [...], "items": n|None,
    "consistent": bool}. Snapshots are often diffs ('+' added, '-' removed lines); closing the drawer removes every
    cart line without emptying the cart, so a removed line only counts as removed while the drawer is still shown."""
    cart: dict[tuple[str, str], int] = {}
    addons: dict[str, bool] = {}
    items = None
    for text in results:
        seen_now: dict[tuple[str, str], int] = {}
        gone: set[tuple[str, str]] = set()
        drawer_shown = False
        for line in text.splitlines():
            m = _SPIN.match(line)
            if m:
                label = m["label"].strip()
                color = next((c for c in colors if label.endswith(" " + c)), "")
                key = (label[: -len(color) - 1] if color else label, color)
                (gone.add(key) if m["sign"] == "-" else seen_now.__setitem__(key, int(m["q"])))
                continue
            m = _SUBTOTAL.match(line) or _CO_CART.match(line)
            if m and m["sign"] != "-":
                drawer_shown, items = True, int(m["n"])
                continue
            m = _ADDON_BOX.match(line)
            if m and m["sign"] != "-":
                addons[m["title"].strip()] = "[checked]" in m["rest"]
        cart.update(seen_now)
        if drawer_shown:
            for k in gone - set(seen_now):
                cart.pop(k, None)
            if items == 0:
                cart.clear()
    lines = [{"pack": p, "color": c, "qty": q} for (p, c), q in sorted(cart.items()) if q > 0]
    total = sum(x["qty"] for x in lines)
    return {"lines": lines, "addons": sorted(a for a, on in addons.items() if on), "items": items,
            "consistent": items is None or items == total}


def grade_cart(task: dict, res: RunResult, cart: dict) -> RunResult:
    """Success iff the shopper finished without error and the last cart shown is exactly the expected cart."""
    if res.error:  # cut off or crashed (Codex review): whatever the cart held, the run did not finish
        res.success = False
        res.failure = {"timeout": "timeout", "max_turns": "lost"}.get(res.error, "tool_error")
        return res
    want = sorted((x["pack"], x["color"], x["qty"]) for x in task["cart"]["lines"])
    got = sorted((x["pack"], x["color"], x["qty"]) for x in cart["lines"])
    if not got:
        res.success, res.failure = False, "tool_error" if res.error else "gave_up"
    elif got == want and not cart["addons"] and cart["consistent"]:
        res.success, res.failure = True, ""
    elif not cart["consistent"]:
        res.success, res.failure = False, "grader_unsure"
    elif sorted({g[0] for g in got}) != sorted({w[0] for w in want}):
        res.success, res.failure = False, "wrong_pack"
    elif sorted((g[0], g[1]) for g in got) != sorted((w[0], w[1]) for w in want):
        res.success, res.failure = False, "wrong_color"
    elif got != want:
        res.success, res.failure = False, "wrong_quantity"
    else:
        res.success, res.failure = False, "extra_items"
    return res


def regrade_row(row: dict, task: dict, titles: list[str], product_titles: list[str] = ()) -> dict:
    """Re-grade a stored plan-title or cart row (rows keep final_answer, error and cart_seen)."""
    if task.get("cart") and row.get("cart_seen") is not None:
        res = grade_cart(task, RunResult.from_dict(row), row["cart_seen"])
        return {**row, "success": res.success, "failure": res.failure}
    if row.get("turns") == 0 and not row.get("error"):
        row = {**row, "error": "no_browser_steps"}
    if not task.get("plan_title"):
        if row.get("error") == "no_browser_steps":
            return {**row, "success": False, "failure": "tool_error"}
        return row
    res = RunResult.from_dict(row)
    grade_plan_title(task, res, titles, product_titles)
    return {**row, "success": res.success, "failure": res.failure}


def _noop_capture(jobs, out_dir):  # no brain snapshots in the fix pass
    return {}


def done_keys(log: Path) -> set[tuple]:
    if not log.exists():
        return set()
    keys = set()
    for line in log.read_text().splitlines():
        if line.strip():
            d = json.loads(line)
            keys.add((d["task_id"], d["model"], d["repeat"]))
    return keys


def load_rows(log: Path) -> list[dict]:
    return [json.loads(x) for x in log.read_text().splitlines() if x.strip()] if log.exists() else []


def run_grid(tasks: list[dict], *, repeats: int, models: list[str], out: Path, site_files: dict | None = None,
             parallel: int | None = None, max_turns: int = 30, pause: float = 0.5, titles: dict[str, list[str]] | None = None,
             product_titles: dict[str, list[str]] | None = None,
             extra: dict | None = None, repeat_offset: int = 0, runner=None, browser=None,
             colors: dict[str, list[str]] | None = None, limit: int | None = None) -> list[dict]:
    """Run tasks x models x repeats (repeat-major, i.e. interleaved), appending one JSON row per run
    to out/runs.jsonl. Returns the rows of this grid (old + new). *titles* maps store -> plan titles
    for plan-title grading. *extra* maps task_id -> fields copied into each row (variant name etc.).
    *limit* keeps only the first N cells of the grid: being repeat-major, every task gets its r0 run before
    any task gets r1, and the cut is deterministic so resumes see the same grid."""
    out.mkdir(parents=True, exist_ok=True)
    if colors is None and any(t.get("cart") for t in tasks):  # cart stores: color names from their catalogs
        from bench.fixpass import taskgen  # noqa: PLC0415
        colors = {c["store"]: c.get("options", {}).get("color", []) for c in taskgen.load_catalogs()}
    log = out / "runs.jsonl"
    have = done_keys(log)
    grid = [(t, m, r) for r in range(repeat_offset, repeat_offset + repeats) for m in models for t in tasks]
    if limit is not None:
        grid = grid[:max(0, limit)]
    todo = [c for c in grid if (c[0]["task_id"], c[1], c[2]) not in have]
    print(f"[fixpass] {len(grid)} runs in grid, {len(grid) - len(todo)} already done, {len(todo)} to run -> {log}",
          file=sys.stderr)
    lock, stop = threading.Lock(), threading.Event()
    if todo:
        from bench import modal_shopper  # noqa: PLC0415

        bmod = browser
        if bmod is None:
            from bench import browser as bmod  # noqa: PLC0415
        stack = contextlib.ExitStack()
        session: dict = {}
        cap = modal_shopper.max_parallel() if runner is None else harness.MAX_PARALLEL
        workers = max(1, min(parallel or cap, cap))
        label = "injected runner" if runner is not None else modal_shopper.backend()
        if runner is None:  # Modal by default (bench.modal_shopper); local only with SHOPPER_BACKEND=local
            runner = modal_shopper.make_runner(stack)
        print(f"[fixpass] shopper backend: {label}, {workers} at a time", file=sys.stderr)

        def url():
            with lock:
                if "url" not in session:
                    from bench import browser_modal  # noqa: PLC0415
                    kw = {"site_files": site_files} if site_files else {}
                    if label == "modal":  # grids may run in parallel threads: one shared app, a container each
                        session["url"] = stack.enter_context(browser_modal.shared_browser(**kw))
                    else:
                        session["url"] = stack.enter_context(browser_modal.remote_browser(**kw))[0]
                return session["url"]

        def one(t: dict, m: str, r: int):
            if stop.is_set():
                return
            task = to_task(t)
            try:
                kw = {"runner": runner} if runner else {}
                res = bmod.run_browser_task(task, m, r, out, url(), _noop_capture, max_turns=max_turns, **kw)
            except harness.AuthError as e:
                stop.set()
                print(f"[fixpass] STOP: claude CLI not logged in ({e})", file=sys.stderr)
                return
            except Exception as e:  # noqa: BLE001 - a crashed run is a recorded failure
                res = RunResult(task_id=task.task_id, channel="browser", model=m, repeat=r, success=False,
                                final_answer="", checkout="", turns=0, error=f"cli: {type(e).__name__}: {e}"[:300],
                                failure="tool_error")
            if res.turns == 0 and not res.error:
                # Not one browser step: the browser was unreachable (e.g. the Modal app stopped). Infrastructure, not
                # a shopper choice; confirm excludes and reruns these (confirm.requeue_infra).
                res.error = "no_browser_steps"
            cart = None
            if t.get("cart"):
                stream = Path(bmod.run_dir(out, task, m, r)).resolve() / "stream.jsonl"
                cart = cart_from_results(_tool_results(stream), (colors or {}).get(t["store"], []))
                grade_cart(t, res, cart)
            elif t.get("plan_title"):
                grade_plan_title(t, res, (titles or {}).get(t["store"], [t["plan_title"]]),
                                 (product_titles or {}).get(t["store"], []))
            row = res.to_dict()
            row["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")  # when the run finished (UTC)
            if cart is not None:
                row["cart_seen"] = cart
            row["fact_family"] = t.get("fact_family", "")
            row["plan_line"] = plan_line(res.final_answer)
            row.update((extra or {}).get(t["task_id"], {}))
            with lock:
                with log.open("a") as f:
                    f.write(json.dumps(row) + "\n")
            tag = "ok " if res.success else f"{res.failure:<10}"
            print(f"[fixpass] {tag} {t['task_id']} {m} r{r} turns={res.turns} {res.seconds:.0f}s "
                  f"plan={row['plan_line'][:50]!r} {res.error[:60]}", file=sys.stderr)

        with stack, ThreadPoolExecutor(max_workers=workers) as pool:
            futs = []
            for i, cell in enumerate(todo):
                if stop.is_set():
                    break
                futs.append(pool.submit(one, *cell))
                if pause and i < len(todo) - 1:
                    time.sleep(pause)
            for f in as_completed(futs):
                f.result()
        if stop.is_set():
            raise harness.AuthError("claude CLI not logged in; grid stopped")
    ids = {t["task_id"] for t in tasks}
    rows = [d for d in load_rows(log) if d["task_id"] in ids and d["model"] in models]
    if limit is not None:  # only this grid's cells, not older repeats logged beyond the cut
        cells = {(t["task_id"], m, r) for t, m, r in grid}
        rows = [d for d in rows if (d["task_id"], d["model"], d["repeat"]) in cells]
    return rows
