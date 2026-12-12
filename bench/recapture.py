"""Re-capture decision pages for finished browser runs, without re-running Claude.

``bench.browser`` decides which steps are decisions (a click / select, or a
``browser_navigate`` to the href of a link on the page the shopper was on) and
captures a brain ``Snapshot`` of each decision page. When that rule changes,
old runs can be brought up to date from their recorded ``stream.jsonl``: this
re-derives the steps with the current ``bench.browser.build_steps``, captures
the decision pages that have no snapshot yet (on Modal, through
``bench.browser_modal``; Chromium never runs on the Mac), and rewrites
``snapshots/stepNN.json``, ``run.json`` (each step's ``snapshot`` and
``clicked_text``; the grade and everything else is left alone) and
``browser_steps.json``.

The page is captured as it is now, by URL, not as the shopper saw it.

Playbook: docs/workflows/swarm-orchestration.md §7 (handoff to the agent
brain: captured pages per step).

CLI::

    python -m bench.recapture --run <run.json> [--run ...] [--dry-run] [--force]
"""

from __future__ import annotations

import argparse
import json
import logging
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Iterator

from bench.browser import CaptureFn, StepMeta, build_steps, calls_from_run, capture_decisions, short_tool
from bench.harness import parse_stream
from bench.schema import Step

logger = logging.getLogger(__name__)


def rebuild(run_path: Path) -> tuple[dict, list[Step], list[StepMeta]]:
    """The run.json dict, and its steps + metas re-derived from stream.jsonl."""
    run = json.loads(run_path.read_text())
    stream = run_path.parent / "stream.jsonl"
    if not stream.is_file():
        raise SystemExit(f"{run_path}: no stream.jsonl beside it")
    with stream.open() as f:
        agent = parse_stream(f)
    steps, metas = build_steps(calls_from_run(agent))
    old = [short_tool(s.get("tool", "")) for s in run.get("steps", [])]
    new = [short_tool(s.tool) for s in steps]
    if old != new:
        raise SystemExit(f"{run_path}: stream.jsonl tools {new} do not match run.json steps {old}")
    return run, steps, metas


def plan(run: dict, steps: list[Step], metas: list[StepMeta], force: bool = False) -> list[int]:
    """Indexes of decision steps to capture: those without a snapshot (all, with *force*)."""
    out = []
    for i, (st, m) in enumerate(zip(steps, metas)):
        if not (m.decision and m.page_url):
            continue
        had = run["steps"][i].get("snapshot", "")
        if had and not force:
            st.snapshot = had
            continue
        out.append(i)
    return out


def recapture_run(run_path: str | Path, capture: CaptureFn | None, force: bool = False) -> dict:
    """Bring one run up to date. ``capture`` None = dry run (nothing written).
    Returns a summary: the decision steps and what happened to each."""
    run_path = Path(run_path).resolve()
    run, steps, metas = rebuild(run_path)
    todo = plan(run, steps, metas, force)
    captured = 0
    if capture is not None:
        if todo:
            captured = capture_decisions([steps[i] for i in todo], [metas[i] for i in todo],
                                         run_path.parent, capture)
        for st, old in zip(steps, run["steps"]):
            if st.clicked_text and not old.get("clicked_text"):
                old["clicked_text"] = st.clicked_text
            if st.snapshot:
                old["snapshot"] = st.snapshot
        run.setdefault("browser_steps", "browser_steps.json")
        (run_path.parent / run["browser_steps"]).write_text(
            json.dumps([asdict(m) for m in metas], indent=2) + "\n")
        run_path.write_text(json.dumps(run, indent=2) + "\n")
    return {
        "run": str(run_path),
        "captured": captured,
        "decisions": [
            {"n": m.n, "tool": m.tool, "clicked_text": s.clicked_text, "page_url": m.page_url,
             "aria_ref": m.aria_ref, "href": m.href, "capture": i in todo,
             "snapshot": s.snapshot, "capture_error": m.capture_error}
            for i, (s, m) in enumerate(zip(steps, metas)) if m.decision
        ],
    }


@contextmanager
def modal_capture() -> Iterator[CaptureFn]:
    """``bench.browser_modal.remote_capture`` inside a running Modal app."""
    import modal

    from bench.browser_modal import app, remote_capture

    with modal.enable_output(), app.run():
        yield remote_capture


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Re-capture decision pages of finished browser runs (Modal).")
    ap.add_argument("--run", action="append", required=True, help="run.json written by bench.browser (repeatable)")
    ap.add_argument("--dry-run", action="store_true", help="list the decision steps; capture nothing")
    ap.add_argument("--force", action="store_true", help="re-capture decision pages that already have a snapshot")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    def report(s: dict) -> None:
        print(f"{s['run']}: {len(s['decisions'])} decision step(s), {s['captured']} snapshot(s) captured")
        for d in s["decisions"]:
            where = d.get("capture_error") or d.get("snapshot") or ("to capture" if d["capture"] else "kept")
            print(f"  step {d['n']} {d['tool']} {d['clicked_text']!r} [{d['aria_ref']}] on {d['page_url']} -> {where}")

    if args.dry_run:
        for r in args.run:
            report(recapture_run(r, None, args.force))
        return
    pending = [r for r in args.run if plan(*rebuild(Path(r).resolve()), args.force)]
    for r in args.run:
        if r not in pending:
            report(recapture_run(r, lambda jobs, d: {}, args.force))
    if pending:
        with modal_capture() as capture:
            for r in pending:
                report(recapture_run(r, capture, args.force))


if __name__ == "__main__":
    main()
