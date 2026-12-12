"""WhopBench CLI: the same checkout tasks through two channels (MCP, browser).

    python -m bench.run --channels mcp --repeats 2 --model claude-sonnet-5-5 \
        --summary bench/results/mcp-sonnet-5-5

Full run log (runs.jsonl with steps), raw transcripts and report.{md,json} go to
--out (default test_output/bench/<timestamp>, gitignored). --summary writes the
small committed aggregate. Grid: tasks x channels x models x repeats
(docs/workflows/swarm-orchestration.md §1, scaled down).

Channel modules expose
    run(task, *, model, repeat, max_turns, timeout, out_dir) -> RunResult
filling raw fields only; bench.grader.grade sets success/failure the same way
for every channel. The browser channel (bench/browser.py) is imported lazily and
skipped with a message if it is not there yet. If it has no run() but has
run_browser_task(task, model, repeat, out_root, mcp_url, capture, max_turns=),
the remote browser (bench.browser_modal.remote_browser, on Modal) is opened once,
on the first browser run, and shared by the batch.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from bench import grader, harness, report
from bench.schema import RunResult, Task
from bench.tasks import DEFAULT_FILE, DEFAULT_MCP_BASE, load_tasks

REPO = Path(__file__).resolve().parent.parent


class _BrowserTaskAdapter:
    """run() over bench.browser.run_browser_task; opens the remote browser lazily, once."""

    def __init__(self, mod, stack: contextlib.ExitStack, site_files: dict | None = None):
        self.mod, self.stack, self.lock, self.session = mod, stack, threading.Lock(), None
        self.site_files = site_files

    def run(self, task, *, model, repeat, max_turns, timeout, out_dir):
        with self.lock:
            if self.session is None:
                remote = importlib.import_module("bench.browser_modal").remote_browser
                kw = {"site_files": self.site_files} if self.site_files else {}
                self.session = self.stack.enter_context(remote(**kw))  # (mcp_url, capture)
        mcp_url, capture = self.session
        return self.mod.run_browser_task(task, model, repeat, out_dir, mcp_url, capture, max_turns=max_turns)


def load_channel(name: str, stack: contextlib.ExitStack | None = None, site_files: dict | None = None):
    """The channel module (or an adapter with .run), or None with a printed reason."""
    mod_name = {"mcp": "bench.mcp_channel", "browser": "bench.browser", "bilt": "bench.bilt_channel"}.get(name)
    if not mod_name:
        print(f"[bench] unknown channel {name!r}: skipping", file=sys.stderr)
        return None
    try:
        mod = importlib.import_module(mod_name)
    except ImportError as e:
        print(f"[bench] channel {name!r} not available yet ({mod_name}: {e}); skipping it", file=sys.stderr)
        return None
    if callable(getattr(mod, "run", None)):
        return mod
    if callable(getattr(mod, "run_browser_task", None)) and stack is not None:
        return _BrowserTaskAdapter(mod, stack, site_files)
    print(f"[bench] {mod_name} has no run(task, *, model, repeat, max_turns, timeout, out_dir); skipping", file=sys.stderr)
    return None


def _crash(task: Task, channel: str, model: str, repeat: int, e: Exception) -> RunResult:
    return RunResult(task_id=task.task_id, channel=channel, model=model, repeat=repeat, success=False,
                     final_answer="", checkout="", turns=0, error=f"cli: {type(e).__name__}: {e}"[:300])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.run", description=__doc__.split("\n\n")[0])
    ap.add_argument("--channels", default="mcp", help="comma list: mcp,browser,bilt")
    ap.add_argument("--stores", default="", help="comma list of whop.site slugs (default all)")
    ap.add_argument("--tasks", default="", help="comma list of task ids (default all)")
    ap.add_argument("--task-file", default=str(DEFAULT_FILE))
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--model", default=harness.DEFAULT_MODEL, help="comma list of models")
    ap.add_argument("--max-turns", type=int, default=20)
    ap.add_argument("--timeout", type=float, default=harness.DEFAULT_TIMEOUT, help="seconds per run")
    ap.add_argument("--parallel", type=int, default=1, help=f"concurrent runs (capped at {harness.MAX_PARALLEL})")
    ap.add_argument("--pause", type=float, default=2.0, help="seconds between run launches (rate limits)")
    ap.add_argument("--max-runs", type=int, default=30, help="refuse grids larger than this")
    ap.add_argument("--out", default="", help="output dir (default test_output/bench/<timestamp>)")
    ap.add_argument("--summary", default="", help="committed summary path stem, e.g. bench/results/mcp-sonnet")
    ap.add_argument("--mcp-base", default="", help="store MCP base URL for the mcp channel, e.g. "
                    "http://localhost:8787/mcp/ (default: $WHOPBENCH_MCP_BASE or the Netlify deployment)")
    ap.add_argument("--static-dir", default="", help="browser channel: serve each <port>/ dir under this "
                    "(bench.static_site output) at http://127.0.0.1:<port>/ inside the Modal browser container")
    ap.add_argument("--interleave", action="store_true", help="run repeat 0 of every task, then repeat 1, ... "
                    "(for page-variant comparisons)")
    ap.add_argument("--dry-run", action="store_true", help="print the grid and exit")
    a = ap.parse_args(argv)

    if a.mcp_base:
        os.environ["WHOPBENCH_MCP_BASE"] = a.mcp_base
    split = lambda s: [x.strip() for x in s.split(",") if x.strip()]
    tasks = load_tasks(Path(a.task_file), stores=split(a.stores) or None, task_ids=split(a.tasks) or None)
    models = split(a.model)
    stack = contextlib.ExitStack()
    channels = {}
    site_files = None
    if a.static_dir:
        from bench.static_site import load_site

        site_files = load_site(a.static_dir)
    for c in split(a.channels):
        mod = load_channel(c, stack, site_files)
        if mod:
            channels[c] = mod
    grid = [(t, c, m, r) for c in channels for m in models for t in tasks for r in range(a.repeats)]
    if a.interleave:  # repeat-major: r0 of every task, then r1, ... (A/B variants run side by side in time)
        grid.sort(key=lambda cell: cell[3])
    print(f"[bench] {len(tasks)} tasks x {len(channels)} channels {list(channels)} x {len(models)} models "
          f"x {a.repeats} repeats = {len(grid)} runs", file=sys.stderr)
    if not grid:
        return 1
    if len(grid) > a.max_runs:
        print(f"[bench] grid of {len(grid)} runs exceeds --max-runs {a.max_runs}; narrow it or raise the cap", file=sys.stderr)
        return 1
    if a.dry_run:
        for t, c, m, r in grid:
            print(f"{t.task_id}\t{c}\t{m}\tr{r}\tshortest={t.shortest_turns.get(c)}")
        return 0

    out = Path(a.out) if a.out else REPO / "test_output" / "bench" / (
        datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + "-".join(channels))
    out.mkdir(parents=True, exist_ok=True)
    log = out / "runs.jsonl"
    lock = threading.Lock()
    stop = threading.Event()
    results: list[RunResult] = []

    def one(t: Task, c: str, m: str, r: int) -> RunResult | None:
        if stop.is_set():
            return None
        try:
            res = channels[c].run(t, model=m, repeat=r, max_turns=a.max_turns, timeout=a.timeout, out_dir=out)
        except harness.AuthError as e:
            stop.set()
            print(f"[bench] STOP: the claude CLI is not logged in ({e}). Run `claude auth login`, then rerun.",
                  file=sys.stderr)
            return None
        except Exception as e:  # a crashed run is a recorded failure, not a silent gap
            res = _crash(t, c, m, r, e)
        getattr(channels[c], "grade", grader.grade)(t, res)  # a channel may grade its own way (bilt)
        with lock:
            results.append(res)
            with log.open("a") as f:
                f.write(json.dumps(res.to_dict()) + "\n")
        tag = "ok " if res.success else f"{res.failure:<11}"
        print(f"[bench] {tag} {t.task_id} {c} {m} r{r} turns={res.turns}/{res.shortest_turns} "
              f"{res.seconds:.0f}s ${res.cost_usd:.3f} {res.error[:80]}", file=sys.stderr)
        return res

    workers = max(1, min(a.parallel, harness.MAX_PARALLEL))
    with stack, ThreadPoolExecutor(max_workers=workers) as pool:
        futs = []
        for i, cell in enumerate(grid):
            if stop.is_set():
                break
            futs.append(pool.submit(one, *cell))
            if a.pause and i < len(grid) - 1:
                time.sleep(a.pause)
        for f in as_completed(futs):
            f.result()

    meta = {
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "task_file": Path(a.task_file).name,
        "models": ", ".join(models),
        "channels": ", ".join(channels),
        "repeats": a.repeats,
        "max_turns": a.max_turns,
        "runs": f"{len(results)} of {len(grid)} planned" + (" (stopped: CLI not logged in)" if stop.is_set() else ""),
    }
    if a.static_dir:
        meta["static_dir"] = a.static_dir
    if "mcp" in channels or "bilt" in channels:
        meta["mcp_base"] = os.environ.get("WHOPBENCH_MCP_BASE") or DEFAULT_MCP_BASE
    if "bilt" in channels:
        meta["bilt_member_mcp"] = "record-and-replay stand-in (recorded reads only, never live; the six writes mocked)"
    summary = report.write_report(results, tasks, out, meta=meta)
    print(f"[bench] report: {out / 'report.md'}", file=sys.stderr)
    if a.summary and results:
        report.write_summary(summary, Path(a.summary), meta=meta)
        print(f"[bench] summary: {a.summary}.md", file=sys.stderr)
    return 2 if stop.is_set() else 0


if __name__ == "__main__":
    sys.exit(main())
