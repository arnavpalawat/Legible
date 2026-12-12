"""Side-by-side WhopBench report from runs that already exist (no agent runs).

    python -m bench.compare \\
        test_output/bench/20261212-011132/runs.jsonl:browser \\
        test_output/bench/20261213-xxxxxx/runs.jsonl:mcp \\
        --summary bench/results/mcp-vs-browser-sonnet-5-5 --note "..."

Each source is a runs.jsonl, optionally suffixed :<channel> to keep only that
channel's rows. The tables come from bench.report, the same code bench.run uses.

Friction basis. By default each run keeps the shortest_turns it was graded with
when it ran (the task file as it stood at run time), so a later edit to the task
file cannot move an old result. --regrade <task file> instead re-grades every
run against that file (success, failure, first wrong step and shortest turns).
The basis used is written into the report's meta either way.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bench import grader, report
from bench.schema import RunResult
from bench.tasks import load_tasks


def load_sources(sources: list[str]) -> tuple[list[RunResult], list[str]]:
    runs: list[RunResult] = []
    used: list[str] = []
    for src in sources:
        path, _, channel = src.rpartition(":") if not Path(src).exists() else (src, "", "")
        rows = [r for r in report.load_runs(Path(path)) if not channel or r.channel == channel]
        if not rows:
            raise SystemExit(f"[compare] no {channel or 'runs'} rows in {path}")
        runs += rows
        used.append(f"{path}" + (f" ({channel}, {len(rows)} runs)" if channel else f" ({len(rows)} runs)"))
    return runs, used


def shortest_by_channel(runs: list[RunResult]) -> str:
    """'browser: a/b 3, ...' -> compact listing of the shortest_turns each task was graded with."""
    out = []
    for ch in sorted({r.channel for r in runs}):
        seen: dict[str, set[int]] = {}
        for r in runs:
            if r.channel == ch:
                seen.setdefault(r.task_id, set()).add(r.shortest_turns)
        out.append(f"{ch}: " + ", ".join(f"{t} {'/'.join(map(str, sorted(v)))}" for t, v in sorted(seen.items())))
    return "; ".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bench.compare", description=__doc__.split("\n\n")[0])
    ap.add_argument("sources", nargs="+", help="runs.jsonl paths, each optionally suffixed :<channel>")
    ap.add_argument("--summary", required=True, help="output path stem, e.g. bench/results/mcp-vs-browser")
    ap.add_argument("--task-file", default="", help="registered task file the runs used (default: v1, "
                    "bench/tasks/whop_checkout.json); names each task's expected plan in the tables")
    ap.add_argument("--regrade", default="", help="re-grade every run against this task file instead")
    ap.add_argument("--note", action="append", default=[], help="a line for the report meta (repeatable)")
    a = ap.parse_args(argv)

    runs, used = load_sources(a.sources)
    # The registered tasks name each task's expected plan in the tables; only --regrade changes any grade.
    tasks = load_tasks(Path(a.regrade or a.task_file)) if (a.regrade or a.task_file) else load_tasks()
    if a.regrade:
        by_id = {t.task_id: t for t in tasks}
        missing = sorted({r.task_id for r in runs} - set(by_id))
        if missing:
            raise SystemExit(f"[compare] {a.regrade} has no task {missing[0]}")
        for r in runs:
            grader.grade(by_id[r.task_id], r)
        basis = f"shortest turns from {a.regrade} (runs re-graded against it)"
    else:
        basis = "shortest turns each run was graded with at run time (recorded in its runs.jsonl row)"
    meta: dict = {f"note {i + 1}" if len(a.note) > 1 else "note": n for i, n in enumerate(a.note)}
    meta["sources"] = "; ".join(used)
    if a.task_file:
        meta["task_file"] = Path(a.task_file).name
    meta["friction basis"] = basis
    meta["shortest turns used"] = shortest_by_channel(runs)
    report.write_summary(report.summarize(runs, tasks), Path(a.summary), meta=meta)
    print(f"[compare] {len(runs)} runs -> {a.summary}.md", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
