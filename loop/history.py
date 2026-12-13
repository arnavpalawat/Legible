"""Edit tracking, rollback and the trajectory.json checkpoint.

The page is never stored as bytes per round: it is the unedited mirror plus the ordered stack of accepted
patches, so any earlier state is ``base + accepted[:k]`` and a rollback drops a patch from the stack. Every
attempt (accepted or not, and why) is kept for the report.

Task states: ``open`` (failing on the screen, no confirmed fix yet), ``confirmed`` (a fix passed the accept rule),
``not_confirmed`` (its one pre-registered confirm did not pass; a task gets one confirm, so a second try cannot
turn a failed test into a pass by repetition), ``exhausted`` (every round's fix was rejected before confirm),
``rolled_back`` (accepted, then removed), ``confirm_error`` (the confirm raised; not retried in the same run, and
a ``--resume`` finishes that same pre-registered confirm with the same fix).

Task prompts are never written here; tasks are referred to by id and fact family only.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "loop_trajectory/1.0"
OPEN, CONFIRMED, NOT_CONFIRMED, EXHAUSTED, ROLLED_BACK = "open", "confirmed", "not_confirmed", "exhausted", "rolled_back"
CONFIRM_ERROR = "confirm_error"  # the confirm raised; only --resume may finish that same confirm
UNCONFIRMED = "unconfirmed"  # applied with --skip-confirm: no shopper run tested it ("not tested")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class History:
    def __init__(self):
        self.tasks: dict[str, dict] = {}
        self.attempts: list[dict] = []
        self.accepted: list[dict] = []
        self.rolled_back: list[dict] = []

    # --- tasks -----------------------------------------------------------------------------------------
    def add_task(self, task_id: str, screen: dict, fact_family: str | None = None) -> None:
        if task_id not in self.tasks:
            self.tasks[task_id] = {"state": OPEN, "attempts": 0, "confirmed": False, "fact_family": fact_family,
                                   "screen": screen}

    def open_tasks(self) -> list[str]:
        return [t for t, v in self.tasks.items() if v["state"] == OPEN]

    def set_state(self, task_id: str, state: str) -> None:
        self.tasks[task_id]["state"] = state

    # --- attempts ----------------------------------------------------------------------------------------
    def record(self, attempt: dict) -> dict:
        """Log one attempt (round, task_id, fix, every check's result, outcome, reasons)."""
        attempt = {"at": _now(), **attempt}
        self.attempts.append(attempt)
        t = self.tasks.get(attempt["task_id"])
        if t is not None:
            if attempt.get("outcome") != "stopped_budget":  # a budget stop is not a try; a resume redoes it
                t["attempts"] += 1
            if attempt.get("confirm") is not None:
                t["confirmed"] = True  # a pre-registered confirm has run for this task
        return attempt

    # --- accepted patches ------------------------------------------------------------------------------
    def conflicts(self, patch: list[dict]) -> list[str]:
        """A new patch may not edit text an accepted patch edits or wrote (each fix was confirmed alone)."""
        probs = []
        for acc in self.accepted:
            for old in acc["patch"]:
                for new in patch:
                    f = new.get("find", "")
                    for theirs in (old.get("find", ""), old.get("replace", "")):
                        if f and theirs and (f in theirs or theirs in f):
                            probs.append(f"overlaps the accepted fix for {acc['task_id']} ({f[:40]!r})")
                            break
        return sorted(set(probs))

    def accept(self, task_id: str, round_no: int, patch: list[dict], human_check: str = "pass",
               confirmed: bool = True, guardrails: str = "pass") -> None:
        """*human_check*: "pass", or "waived" when --allow-unchecked-human let an unchecked fix through.
        *confirmed*: False when --skip-confirm applied the patch with no shopper confirm ("not tested")."""
        self.accepted.append({"task_id": task_id, "round": round_no, "patch": patch, "human_check": human_check,
                              "confirmed": confirmed, "guardrails": guardrails, "at": _now()})
        self.set_state(task_id, CONFIRMED if confirmed else UNCONFIRMED)

    def rollback(self, task_id: str, reason: str) -> dict | None:
        """Drop *task_id*'s accepted patch from the stack; the page reverts to the state without it."""
        for i, acc in enumerate(self.accepted):
            if acc["task_id"] == task_id:
                gone = self.accepted.pop(i)
                self.rolled_back.append({**gone, "reason": reason, "rolled_back_at": _now()})
                self.set_state(task_id, ROLLED_BACK)
                return gone
        return None

    def combined_patch(self, upto: int | None = None) -> list[dict]:
        return [e for acc in self.accepted[:upto] for e in acc["patch"]]

    def page_files(self, base: dict[str, bytes], upto: int | None = None) -> dict[str, bytes]:
        """The page after the first *upto* accepted patches (all by default), via bench.static_site."""
        from bench.static_site import apply_edits  # noqa: PLC0415

        files, _ = apply_edits(base, self.combined_patch(upto))
        return files

    # --- checkpoint ------------------------------------------------------------------------------------
    def to_dict(self) -> dict:
        return {"tasks": self.tasks, "attempts": self.attempts, "accepted": self.accepted,
                "rolled_back": self.rolled_back}

    @classmethod
    def from_dict(cls, d: dict) -> History:
        h = cls()
        h.tasks = d.get("tasks") or {}
        h.attempts = d.get("attempts") or []
        h.accepted = d.get("accepted") or []
        h.rolled_back = d.get("rolled_back") or []
        return h


def save_checkpoint(path: Path, payload: dict) -> Path:
    """Write trajectory.json atomically (a crash mid-write leaves the previous checkpoint intact)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema": SCHEMA, "updated": _now(), **payload}
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".trajectory-", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(payload, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)
    return path


def load_checkpoint(path: Path) -> dict | None:
    try:
        d = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return d if d.get("schema") == SCHEMA else None
