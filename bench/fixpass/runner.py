"""Browser-channel runs for the fix pass: screen (live pages) and confirm (static copies).

Same shopper as WhopBench (bench.browser.run_browser_task: claude -p locally on Krish's
Claude Code login, Playwright MCP + Chromium on Modal), with three additions:

- resumable: rows already in runs.jsonl (task_id, model, repeat) are skipped, so a long
  grid survives a crash or a rerun;
- interleaved: repeat-major order, so page variants run side by side in time;
- plan-title grading for Whop-hosted pages (task["plan_title"]): the product URL is the
  same for every plan and the checkout opens in place, so the shopper's final PLAN line
  is the only record of which plan it chose (bench/results/fixpass-whop-store.md).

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
    if res.error in ("timeout", "max_turns"):  # cut off: whatever it wrote last is not a finished checkout
        res.success, res.failure = False, {"timeout": "timeout", "max_turns": "lost"}[res.error]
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


def regrade_row(row: dict, task: dict, titles: list[str], product_titles: list[str] = ()) -> dict:
    """Re-grade a stored plan-title row from its final answer (rows keep final_answer and error)."""
    if not task.get("plan_title"):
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
             parallel: int = 3, max_turns: int = 30, pause: float = 2.0, titles: dict[str, list[str]] | None = None,
             product_titles: dict[str, list[str]] | None = None,
             extra: dict | None = None, repeat_offset: int = 0, runner=None, browser=None) -> list[dict]:
    """Run tasks x models x repeats (repeat-major, i.e. interleaved), appending one JSON row per run
    to out/runs.jsonl. Returns the rows of this grid (old + new). *titles* maps store -> plan titles
    for plan-title grading. *extra* maps task_id -> fields copied into each row (variant name etc.)."""
    out.mkdir(parents=True, exist_ok=True)
    log = out / "runs.jsonl"
    have = done_keys(log)
    grid = [(t, m, r) for r in range(repeat_offset, repeat_offset + repeats) for m in models for t in tasks]
    todo = [c for c in grid if (c[0]["task_id"], c[1], c[2]) not in have]
    print(f"[fixpass] {len(grid)} runs in grid, {len(grid) - len(todo)} already done, {len(todo)} to run -> {log}",
          file=sys.stderr)
    lock, stop = threading.Lock(), threading.Event()
    if todo:
        bmod = browser
        if bmod is None:
            from bench import browser as bmod  # noqa: PLC0415
        stack = contextlib.ExitStack()
        session: dict = {}

        def url():
            with lock:
                if "url" not in session:
                    from bench.browser_modal import remote_browser  # noqa: PLC0415
                    kw = {"site_files": site_files} if site_files else {}
                    session["url"] = stack.enter_context(remote_browser(**kw))[0]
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
            if t.get("plan_title"):
                grade_plan_title(t, res, (titles or {}).get(t["store"], [t["plan_title"]]),
                                 (product_titles or {}).get(t["store"], []))
            row = res.to_dict()
            row["fact_family"] = t.get("fact_family", "")
            row["plan_line"] = plan_line(res.final_answer)
            row.update((extra or {}).get(t["task_id"], {}))
            with lock:
                with log.open("a") as f:
                    f.write(json.dumps(row) + "\n")
            tag = "ok " if res.success else f"{res.failure:<10}"
            print(f"[fixpass] {tag} {t['task_id']} {m} r{r} turns={res.turns} {res.seconds:.0f}s "
                  f"plan={row['plan_line'][:50]!r} {res.error[:60]}", file=sys.stderr)

        with stack, ThreadPoolExecutor(max_workers=max(1, min(parallel, harness.MAX_PARALLEL))) as pool:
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
    return [d for d in load_rows(log) if d["task_id"] in ids and d["model"] in models]
