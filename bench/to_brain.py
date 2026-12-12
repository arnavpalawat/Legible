"""Bench -> brain adapter: turn one browser run into an agent-brain job.

Picks the decision to explain (docs/workflows/swarm-orchestration.md §7,
handoff to the agent brain):

1. the grader's ``first_wrong_step``, if set (0-based index into steps);
2. else the step that selected the plan: the decision that led to the
   checkout page the run reached (or, without one, the last decision on a
   store page).

A decision step is a click / select, or a ``browser_navigate`` to the href of
a link on the page the shopper was on (it read the link off a snapshot or
find result and opened it instead of clicking). ``bench.browser`` marks these
and captures a page snapshot for each; here a decision is a step with one.
If the picked step has no snapshot (e.g. the wrong step was a snapshot read),
the nearest earlier decision step with a snapshot is used, and the job says so.

Outputs the brain inputs: the Snapshot JSON of the page the shopper was
looking at, the brain task string (the shopper's goal, verbatim from
``task.prompt``), and the snapshot ref of the element the shopper actually
clicked, matched from ``clicked_text`` to the snapshot's clickable items.
Identical labels (four "Buy Now" buttons) are told apart by the texts of the
card around the click (``browser_steps.json``), then by order on the page.

The brain's own choice is the model's, so the job records the shopper's
click as ``shopper_ref`` for comparison, not as an input the brain needs.

CLI (does not launch Modal; prints the command)::

    python -m bench.to_brain --run <run.json> --out <dir>
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

# Tools a decision step can have (a navigate only when it opened a link on the page).
CHOICE_TOOLS = {"browser_click", "browser_select_option", "browser_navigate"}
MODAL_APP = "brain/modal_app.py"


def _short(tool: str) -> str:
    return tool.split("__", 2)[2] if tool.startswith("mcp__") and tool.count("__") >= 2 else tool


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w$%./ ]+", " ", (s or "").lower())).strip()


_STOP = {"the", "and", "for", "you", "your", "with", "our", "a", "an", "of", "to", "in", "on", "or", "at", "by"}


def _words(s: str) -> set[str]:
    return {w for w in _norm(s).split() if w not in _STOP and (len(w) > 2 or any(c.isdigit() for c in w))}


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_run(path: str | Path) -> tuple[dict, dict, list[dict]]:
    """(run dict, task dict, step metas) for a run.json written by bench.browser.

    The task comes from the run's embedded ``task``, else from bench.tasks by
    task_id. Metas come from ``browser_steps.json`` beside the run, if any."""
    path = Path(path)
    run = json.loads(path.read_text())
    task = run.get("task") or {}
    if not task.get("prompt"):
        from bench.tasks import load_tasks

        found = [t for t in load_tasks() if t.task_id == run["task_id"]]
        if not found:
            raise SystemExit(f"task {run['task_id']} not in run.json or bench.tasks")
        from dataclasses import asdict

        task = asdict(found[0])
    metas: list[dict] = []
    meta_path = path.parent / run.get("browser_steps", "browser_steps.json")
    if meta_path.is_file():
        metas = json.loads(meta_path.read_text())
    return run, task, metas


def _resolve(p: str, base: Path) -> Path:
    q = Path(p)
    return q if q.is_absolute() else (base / q)


# ---------------------------------------------------------------------------
# Picking the decision
# ---------------------------------------------------------------------------


@dataclass
class Pick:
    index: int  # 0-based index into steps
    reason: str  # first_wrong_step / plan_selection / last_decision
    note: str = ""


def _is_decision(step: dict) -> bool:
    return bool(step.get("snapshot")) and _short(step.get("tool", "")) in CHOICE_TOOLS


def _norm_url(u: str) -> str:
    """Scheme-less host + path, lowercased; query and fragment dropped (Whop
    adds tracking params such as ?_swuid=... to the checkout page)."""
    p = urlsplit((u or "").strip())
    return (p.netloc + p.path).rstrip("/").lower()


def pick_decision(run: dict) -> Pick | None:
    steps = run.get("steps") or []
    if not steps:
        return None
    fws = run.get("first_wrong_step")
    if fws is not None and 0 <= fws < len(steps):
        for i in range(fws, -1, -1):
            if _is_decision(steps[i]):
                note = "" if i == fws else (
                    f"first wrong step {fws} (step n={steps[fws].get('n')}, "
                    f"{_short(steps[fws].get('tool', ''))}) has no page snapshot; "
                    f"explaining the nearest earlier decision, index {i}")
                return Pick(i, "first_wrong_step", note)
    # the decision whose result is the checkout page the run reached
    checkout = _norm_url(run.get("checkout", ""))
    if checkout:
        for i, s in enumerate(steps):
            if _is_decision(s) and _norm_url(s.get("url", "")) == checkout:
                return Pick(i, "plan_selection")
        # else: the last decision before the first step that showed the checkout
        for j, s in enumerate(steps):
            if _norm_url(s.get("url", "")) == checkout:
                for i in range(j, -1, -1):
                    if _is_decision(steps[i]):
                        return Pick(i, "plan_selection", f"checkout first seen at index {j}")
                break
    for i in range(len(steps) - 1, -1, -1):
        if _is_decision(steps[i]):
            return Pick(i, "last_decision", "no checkout page in the run; explaining the last decision")
    return None


# ---------------------------------------------------------------------------
# Matching the click to a snapshot ref
# ---------------------------------------------------------------------------


@dataclass
class Match:
    ref: str | None
    text: str = ""
    method: str = ""  # exact / exact+context / exact+order / fuzzy / none
    candidates: list[dict] = field(default_factory=list)


def _section_texts(items: list[dict], item: dict) -> list[str]:
    sec = item.get("section_idx")
    if sec is not None:
        return [i["text"] for i in items if i.get("section_idx") == sec and i is not item]
    y = item["bbox"][1]
    return [i["text"] for i in items if i is not item and abs(i["bbox"][1] - y) < 300]


def _label_score(a: str, b: str) -> float:
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na in nb or nb in na:
        return 0.9
    return difflib.SequenceMatcher(None, na, nb).ratio()


def match_click(snapshot: dict, clicked_text: str, context: list[str] | None = None,
                element: str = "") -> Match:
    """Map what the shopper clicked to a clickable item ref in *snapshot*."""
    items = snapshot.get("items", [])
    clickable = [i for i in items if i.get("clickable")]
    label = clicked_text.split(" = ")[0] if clicked_text else element
    scored = [(i, _label_score(label, i.get("text", ""))) for i in clickable]
    exact = [i for i, s in scored if s >= 0.9]
    if not exact:
        best = max(scored, key=lambda t: t[1], default=(None, 0.0))
        if best[0] is not None and best[1] >= 0.75:
            return Match(best[0]["ref"], best[0]["text"], "fuzzy",
                         [{"ref": best[0]["ref"], "text": best[0]["text"], "score": round(best[1], 3)}])
        return Match(None, "", "none")
    if len(exact) == 1:
        return Match(exact[0]["ref"], exact[0]["text"], "exact")
    # identical labels: score each by overlap with the card around the click
    ctx = set()
    for t in context or []:
        ctx |= _words(t)
    if not ctx and element:  # no page context: fall back to the shopper's own words
        ctx = _words(element) - _words(label)
    cands = []
    for i in exact:
        near = set()
        for t in _section_texts(items, i):
            near |= _words(t)
        overlap = len(ctx & near) / max(1, len(ctx)) if ctx else 0.0
        cands.append({"ref": i["ref"], "text": i["text"], "section_idx": i.get("section_idx"),
                      "context_overlap": round(overlap, 3)})
    cands.sort(key=lambda c: -c["context_overlap"])
    if ctx and cands[0]["context_overlap"] > 0 and (
            len(cands) == 1 or cands[0]["context_overlap"] > cands[1]["context_overlap"]):
        return Match(cands[0]["ref"], cands[0]["text"], "exact+context", cands)
    return Match(None, exact[0]["text"], "ambiguous", cands)


# ---------------------------------------------------------------------------
# Job
# ---------------------------------------------------------------------------


def _quote(s: str) -> str:
    """Shell-quote, preferring double quotes for readable prompts."""
    if re.fullmatch(r"[\w./:@%+=,-]+", s):
        return s
    if not re.search(r'["$`\\!]', s):
        return f'"{s}"'
    return shlex.quote(s)


def modal_command(snapshot: str, task: str, out: str) -> str:
    return " ".join([
        "modal", "run", MODAL_APP,
        "--snapshot", _quote(snapshot),
        "--task", _quote(task),
        "--out", _quote(out),
    ])


def build_job(run_path: str | Path, out_dir: str | Path) -> dict[str, Any]:
    run_path = Path(run_path).resolve()
    run, task, metas = load_run(run_path)
    pick = pick_decision(run)
    if pick is None:
        raise SystemExit(f"{run_path}: no decision step (click, or navigate to a link on the page) "
                         f"with a page snapshot to explain")
    steps = run["steps"]
    step = steps[pick.index]
    meta = next((m for m in metas if m.get("n") == step.get("n")), {})
    snap_path = _resolve(step["snapshot"], run_path.parent).resolve()
    snapshot = json.loads(snap_path.read_text())
    m = match_click(snapshot, step.get("clicked_text", ""), meta.get("context"), meta.get("element", ""))

    out_dir = Path(out_dir)
    brain_out = out_dir / "brain"
    try:
        snap_arg = str(snap_path.relative_to(Path.cwd()))
        out_arg = str(brain_out.resolve().relative_to(Path.cwd()))
    except ValueError:
        snap_arg, out_arg = str(snap_path), str(brain_out.resolve())
    prompt = task["prompt"]
    notes = [n for n in (pick.note, meta.get("state_note", "")) if n]
    if _short(step.get("tool", "")) == "browser_navigate":
        notes.append(f"the shopper did not click: it opened this link's URL directly (browser_navigate "
                     f"{step.get('args', {}).get('url', '')}); shopper_ref is that link, matched by its text and card")
    if m.ref is None:
        notes.append(f"could not tell which snapshot item the shopper clicked ({m.method})")
    return {
        "run": str(run_path),
        "task_id": run["task_id"],
        "channel": run.get("channel"),
        "model": run.get("model"),
        "repeat": run.get("repeat"),
        "success": run.get("success"),
        "failure": run.get("failure", ""),
        "checkout": run.get("checkout", ""),
        "expected_plan": task.get("expected_plan", ""),
        "expected_price": task.get("expected_price", ""),
        "reason": pick.reason,
        "step_index": pick.index,
        "step_n": step.get("n"),
        "step_tool": _short(step.get("tool", "")),
        "page_url": meta.get("page_url") or snapshot.get("url", ""),
        "page_reproducible": meta.get("reproducible", True),
        "snapshot": str(snap_path),
        "task": prompt,
        "clicked_text": step.get("clicked_text", ""),
        "shopper_ref": m.ref,
        "match": {"method": m.method, "text": m.text, "candidates": m.candidates},
        "notes": notes,
        "brain_out": str(brain_out.resolve()),
        "modal_command": modal_command(snap_arg, prompt, out_arg),
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Make an agent-brain job from a WhopBench browser run.")
    ap.add_argument("--run", required=True, help="run.json written by bench.browser")
    ap.add_argument("--out", required=True, help="directory for brain_job.json (and later the brain output)")
    args = ap.parse_args(argv)
    job = build_job(args.run, args.out)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "brain_job.json").write_text(json.dumps(job, indent=2) + "\n")
    print(f"{out / 'brain_job.json'}: {job['task_id']} step n={job['step_n']} ({job['reason']}), "
          f"shopper clicked {job['clicked_text']!r} -> {job['shopper_ref'] or '?'} [{job['match']['method']}]")
    for n in job["notes"]:
        print(f"  note: {n}")
    print(job["modal_command"])


if __name__ == "__main__":
    main()
