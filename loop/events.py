"""The loop's event stream: OUT/events.jsonl, one JSON object per step, append-only.

Written for the live viewer (``python -m loop.viewer``) and the website replays (``web/build_loop.py``). Every line is

    {"seq": int, "type": str, "ts": "UTC ISO time", "round": int | null, "task_id": str | null, "payload": {...}}

It is a view of what the loop did, never an input to it: the orchestrator calls ``EventLog.emit`` after each step,
and a failure to write an event is printed and ignored, so the stream can never change a decision.

Event types, in the loop's order (docs/rl-loop.md, "Revision after adversarial review"):

    loop.start        url, dry_run, resume, config, where (what the runs are on)
    tasks             task ids and fact families (never the task prompt)
    screen.start      planned runs per task
    screen.run        one AI-shopper run of the screen: task_id, success (sent after the batch returns)
    screen.task       per-task failures/runs, failure rate, 95% interval, kept
    screen.done       kept task ids
    round.start       round number
    attempt.start     round, task_id
    fix.proposed      failure class, patch, control, page context of each edit, bbox if the fix pass gave one
    check             one gate: gate, label, status (pass | fail | warn | unchecked | waived), detail
    prereg            pre-registration: created_at, sha256, planned n per arm (before any confirm run)
    confirm.start     arms, planned n per arm, other tasks, second model
    confirm.run       one confirm run: part (main | regression | model2), arm, base_task, model, success
    confirm.decision  accept.evaluate's result: accepted, checks, reasons, counts and p-values
    attempt.end       outcome, reasons
    budget            usage snapshot (claude -p runs and calls, Modal $ estimate, limits)
    ship.start / ship.result
                      for a whop.site store (target "whopsite"): status (draft | live | refused | error), build_id
                      (the DRAFT build on Whop), before_build_id, app_id, base_url, patch_path (OUT/site_patch.json)
    site.accept / site.undo / site.revert
                      the store owner's actions after the run (loop/site_ship.py): status, build_id, before_build_id
    loop.stop         stop reason, task states, accepted task ids

Task prompts are never written: payloads are built from ids, fact families, failure classes and edits only, and
``_scrub`` drops any "prompt" key that reaches it.
"""

from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

from loop import guardrails as G

SCHEMA = "loop_events/1.0"
FILENAME = "events.jsonl"

TYPES = ("loop.start", "tasks", "screen.start", "screen.run", "screen.task", "screen.done", "round.start",
         "attempt.start", "fix.proposed", "check", "prereg", "confirm.start", "confirm.run", "confirm.decision",
         "attempt.end", "budget", "ship.start", "ship.result", "loop.stop",
         "site.accept", "site.undo", "site.revert")
OWNER_TYPES = ("site.accept", "site.undo", "site.revert")  # after the run, by the store owner (loop/site_ship.py)

# The code guardrails as the viewer shows them, in order. Each runs the same functions loop/guardrails.check_patch
# runs (tests assert the union of their blocking problems equals check_patch's), split so each gate can be shown.
GATES = (
    ("shape", "Well-formed edit"),
    ("g1", "G1 content preserved"),
    ("size", "Size cap: 12 words, 100 characters"),
    ("g4", "G4 protected zones (prices, legal, checkout)"),
    ("markup", "No markup or odd characters"),
    ("agent_words", "No words addressed to AI shoppers"),
    ("visible", "Visible to people"),
    ("facts", "No new facts"),
    ("style", "G5 not style-only"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _scrub(obj):
    """Drop any 'prompt' field (task prompts never go into the stream) and make the value JSON-safe."""
    if isinstance(obj, dict):
        return {str(k): _scrub(v) for k, v in obj.items() if k != "prompt"}
    if isinstance(obj, (list, tuple, set)):
        return [_scrub(v) for v in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    return str(obj)


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    """95% Wilson interval for k failures in n runs."""
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, c - h), 4), round(min(1.0, c + h), 4)]


class EventLog:
    """Appends events to OUT/events.jsonl. Never raises: a broken stream must not stop the loop."""

    def __init__(self, out_dir: Path | str | None):
        self.path = Path(out_dir) / FILENAME if out_dir is not None else None
        self.seq = 0
        self.failed = False
        self.torn = False
        if self.path is not None and self.path.is_file():
            try:  # resume: continue the sequence; a line torn by a crash gets closed before the next event
                data = self.path.read_bytes()
                self.seq = data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)
                self.torn = bool(data) and not data.endswith(b"\n")
            except OSError:
                pass

    def emit(self, type_: str, payload: dict | None = None, *, round_no: int | None = None,
             task_id: str | None = None) -> dict | None:
        if self.path is None:
            return None
        try:
            ev = {"seq": self.seq, "type": type_, "ts": _now(), "round": round_no, "task_id": task_id,
                  "payload": _scrub(payload or {})}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(("\n" if self.torn else "") + json.dumps(ev, ensure_ascii=False) + "\n")
            self.torn = False
            self.seq += 1
        except Exception as e:  # display-only: never let the stream break the loop
            if not self.failed:
                print(f"warning: could not write loop event ({type(e).__name__}: {e}); the loop continues",
                      file=sys.stderr)
            self.failed = True
            return None
        return ev


def read(path: Path | str) -> list[dict]:
    """Every well-formed event in an events.jsonl (a torn last line from a live write is skipped)."""
    out = []
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") in TYPES:
            out.append(ev)
    return out


def last_session(events: list[dict]) -> list[dict]:
    """The events of the latest run: from the last fresh (non --resume) loop.start onward."""
    start = 0
    for i, ev in enumerate(events):
        if ev.get("type") == "loop.start" and not (ev.get("payload") or {}).get("resume"):
            start = i
    return events[start:]


# --- payload helpers (pure; used by the orchestrator hooks) ---------------------------------------------------

def gate_results(edits, *, catalog: dict | None, page_html: str | None,
                 page_files: dict[str, bytes] | None) -> dict[str, dict]:
    """Per-gate problems for one patch, running the same checks as guardrails.check_patch, grouped as GATES."""
    out: dict[str, list[str]] = {k: [] for k, _ in GATES}
    out["shape"] = G.check_shape(edits)
    if not isinstance(edits, list):
        return {k: {"problems": v} for k, v in out.items()}
    page_text = G.visible_text(page_html) if page_html is not None else None
    if page_files is None and page_html is not None:
        page_files = {"index.html": page_html.encode()}
    fp = G._fixpass_checks()
    out["g1"] = G.check_content_preservation(edits)
    out["size"] = G.check_added_size(edits) + (fp.check_size(edits) if fp else G._local_size(edits))
    out["g4"] = G.check_protected_zones(edits)
    out["markup"] = G.check_markup(edits) + G.check_characters(edits, page_text or "")
    out["agent_words"] = G.check_agent_words_normalized(edits)
    out["visible"] = G.check_visible_occurrences(edits, page_files)
    if fp:
        out["agent_words"] += fp.check_agent_words(edits, catalog=catalog)
    if catalog is None or page_text is None:
        out["facts"].append("no catalog or page HTML: new facts cannot be verified")
    else:
        out["facts"] += (fp.check_new_facts(edits, catalog=catalog, page_text=page_text) if fp
                         else G._local_new_facts(edits, catalog, page_text))
        out["facts"] += (fp.check_plan_facts(edits, catalog=catalog, page_text=page_text) if fp
                         else G._local_plan_facts(edits, catalog, page_text))
        if fp:
            out["g4"] += fp.check_prices(edits, catalog=catalog)
    if page_html is None:
        out["visible"].append("no page HTML: visibility cannot be verified")
    else:
        out["visible"] += (fp.check_visible(edits, page_html=page_html, page_text=page_text, catalog=catalog) if fp
                           else G._local_visible(edits, page_html))
    res = {k: {"problems": v} for k, v in out.items()}
    res["style"] = {"problems": [], "warnings": G.check_style_only(edits)}
    return res


def gate_events(fix_gates: dict, control_gates: dict) -> list[dict]:
    """One 'check' payload per code gate, fix and control side by side."""
    evs = []
    for key, label in GATES:
        f, c = fix_gates.get(key) or {}, control_gates.get(key) or {}
        fp, cp = f.get("problems") or [], c.get("problems") or []
        warn = f.get("warnings") or []
        status = "fail" if (fp or cp) else ("warn" if warn else "pass")
        detail = "; ".join([f"fix: {p}" for p in fp] + [f"control: {p}" for p in cp] + warn)[:400]
        evs.append({"gate": key, "label": label, "status": status, "detail": detail,
                    "fix": "fail" if fp else ("warn" if warn else "pass"), "control": "fail" if cp else "pass",
                    "group": "guardrails"})
    return evs


def edit_context(page_text: str, edits: list[dict], radius: int = 90) -> list[dict]:
    """Where each edit sits in the page's visible text: {prefix, find, replace, suffix, located} per edit."""
    norm = lambda s: " ".join(str(s or "").split())  # noqa: E731
    text = norm(page_text)
    out = []
    for e in edits or []:
        if not isinstance(e, dict):
            continue
        find, repl = norm(G.strip_tags(e.get("find", ""))), norm(G.strip_tags(e.get("replace", "")))
        i = text.find(find) if find else -1
        if i < 0:
            out.append({"prefix": "", "find": find, "replace": repl, "suffix": "", "located": False})
            continue
        lo, hi = max(0, i - radius), min(len(text), i + len(find) + radius)
        out.append({"prefix": ("…" if lo else "") + text[lo:i], "find": find, "replace": repl,
                    "suffix": text[i + len(find):hi] + ("…" if hi < len(text) else ""), "located": True})
    return out


def screen_task(summary: dict) -> dict:
    s = {k: summary.get(k) for k in ("task_id", "runs", "failures", "failure_rate", "ci95", "kept",
                                      "failure_classes")}
    if not s.get("ci95") and isinstance(s.get("runs"), int) and isinstance(s.get("failures"), int):
        s["ci95"] = wilson(s["failures"], s["runs"])
        s["ci95_method"] = "wilson (computed by loop/events.py)"
    return s


def run_row(r: dict) -> dict:
    """The fields of a run row the viewer needs (no transcript, no prompt)."""
    return {k: r.get(k) for k in ("task_id", "arm", "base_task", "model", "repeat", "success") if k in r}


ARM_ORDER = {"original": 0, "fix": 1, "control": 2}


def interleave(rows: list[dict]) -> list[dict]:
    """Confirm rows in the order the fix pass interleaves arms (repeat-major), stable otherwise."""
    return sorted(rows, key=lambda r: (r.get("repeat") if isinstance(r.get("repeat"), int) else 0,
                                       str(r.get("base_task")), ARM_ORDER.get(r.get("arm"), 9)))
