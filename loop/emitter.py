"""Callback class that converts loop stage events into Report-shaped fragments for live streaming.

The orchestrator calls emitter methods at each stage. The emitter maintains a running Report dict
matching the TypeScript Report interface (web/src/types.ts) and notifies registered listeners on
each update, so a WebSocket server can broadcast incremental changes.

Fields the loop cannot populate (images, sections, checkout_links, legible) stay as empty defaults;
the React app already handles missing data gracefully.
"""

from __future__ import annotations

import threading
from typing import Callable

Listener = Callable[[str, dict], None]  # (event_name, payload)


def _empty_report(url: str, store_slug: str) -> dict:
    """Skeleton Report matching web/src/types.ts with empty arrays/nulls."""
    host = f"{store_slug}.whop.site" if "." not in store_slug else store_slug
    return {
        "schema": "legible-web/1",
        "store": {"slug": store_slug, "name": store_slug, "url": url, "host": host, "mcp_url": ""},
        "images": {},
        "sections": [],
        "human": {
            "has_scan": False,
            "scanning": False,
            "scanned_at": None,
            "tribe": None,
            "n_findings": 0,
            "quality": None,
        },
        "agent": {
            "summary": {"succeeded": 0, "runs": 0},
            "clicks": [],
            "click_steps": 0,
            "runs": [],
            "n_findings": 0,
        },
        "bench": {"browser": None, "mcp": None, "tasks": []},
        "fixes": [],
        "shared_count": 0,
        "no_shared_text": "No shared fix was found for people and AI shoppers on this page.",
        "checkout_links": [],
        "legible": {"checkout": "", "plan_id": "", "price": ""},
        "loop": {
            "status": "running",
            "stop_reason": None,
            "round": 0,
            "budget": {"usd_used": 0, "usd_limit": 0, "agent_runs": 0, "elapsed_sec": 0},
        },
    }


def _task_to_bench_task(task_id: str, screen: dict) -> dict:
    """Convert a loop screen task summary to a BenchTask-shaped dict."""
    short = task_id.split("/", 1)[-1] if "/" in task_id else task_id
    runs = int(screen.get("runs") or 0)
    failures = int(screen.get("failures") or 0)
    return {
        "task": short,
        "channel": "browser",
        "expected": "",
        "turns": [],
        "outcomes": (["failure"] * failures + ["success"] * (runs - failures)) if runs else [],
        "shortest": 0,
    }


def _attempt_to_fix(rec: dict, task_lookup: dict) -> dict:
    """Convert a loop attempt record to a Fix-shaped dict."""
    tid = rec.get("task_id", "")
    short = tid.split("/", 1)[-1] if "/" in tid else tid
    fix_data = rec.get("fix") or {}
    failure_class = fix_data.get("failure_class") or ""

    evidence: dict[str, list[str]] = {"agent": []}

    # Guardrails evidence
    gr = rec.get("guardrails") or {}
    for side in ("fix", "control"):
        for msg in (gr.get(side) or {}).get("blocking", []):
            evidence["agent"].append(f"Guardrail ({side}): {msg}")
        for msg in (gr.get(side) or {}).get("warnings", []):
            evidence["agent"].append(f"Guardrail warning ({side}): {msg}")

    # Critic evidence
    critic = rec.get("critic") or {}
    for reason in critic.get("reasons") or []:
        evidence["agent"].append(f"Critic: {reason}")

    # Human guard evidence
    human = rec.get("human") or {}
    for v in human.get("violations") or []:
        evidence.setdefault("human", []).append(v)

    severity = ""
    if critic.get("veto") is True:
        severity = "critical"
    elif gr.get("fix", {}).get("blocking") or gr.get("control", {}).get("blocking"):
        severity = "critical"
    elif critic.get("veto") is False:
        severity = "info"

    outcome = rec.get("outcome") or ""
    verified = None
    if outcome == "unconfirmed":
        verified = "Not tested (confirm skipped)"
    if outcome == "accepted":
        decision = rec.get("decision") or {}
        counts = decision.get("counts") or {}
        verified = f"Confirmed (round {rec.get('round', '?')})"
        if counts:
            verified += f": {counts.get('fix_success', '?')}/{counts.get('fix_runs', '?')} fix vs {counts.get('control_success', '?')}/{counts.get('control_runs', '?')} control"

    patch_desc = ""
    for p in fix_data.get("patch") or []:
        find = p.get("find", "")
        replace = p.get("replace", "")
        if find and replace:
            patch_desc += f"Replace '{find[:60]}' with '{replace[:60]}'. "

    return {
        "id": tid,
        "title": failure_class or short,
        "fix": patch_desc.strip() or "Patch applied",
        "detail": f"Round {rec.get('round', '?')}: {outcome}" + (f" — {'; '.join(rec.get('reasons') or [])}" if rec.get("reasons") else ""),
        "affects": "AI shoppers" if not human.get("has_scan") else "Both",
        "severity": severity,
        "priority": rec.get("round", 0),
        "where": "",
        "where_label": "",
        "bbox": None,
        "evidence": evidence,
        "claims": [],
        "sources": [],
        "verified": verified,
    }


class LoopEmitter:
    """Callback class the orchestrator calls at each stage. Maintains a running Report dict."""

    def __init__(self, url: str, store_slug: str):
        self._listeners: list[Listener] = []
        self._report: dict = _empty_report(url, store_slug)
        self._lock = threading.Lock()
        self._task_lookup: dict[str, dict] = {}  # task_id -> task dict from generate_tasks

    def add_listener(self, fn: Listener) -> None:
        self._listeners.append(fn)

    def _emit(self, event: str, payload: dict | None = None) -> None:
        """Notify all listeners with event name and current report snapshot."""
        with self._lock:
            snap = _deep_copy(self._report)
        msg = {"report": snap, **(payload or {})}
        for fn in self._listeners:
            try:
                fn(event, msg)
            except Exception:  # noqa: BLE001 — listener errors must not break the loop
                pass

    def current_report(self) -> dict:
        with self._lock:
            return _deep_copy(self._report)

    # --- Stage callbacks ---

    def on_screen(self, tasks: dict, rows: list[dict]) -> None:
        """Called after the screen pass. tasks = history.tasks (task_id -> state dict), rows = screen rows."""
        with self._lock:
            bench_tasks = []
            succeeded = 0
            total = 0
            for tid, info in tasks.items():
                screen = info.get("screen") or {}
                bench_tasks.append(_task_to_bench_task(tid, screen))
                runs = int(screen.get("runs") or 0)
                failures = int(screen.get("failures") or 0)
                total += runs
                succeeded += runs - failures

            self._report["bench"]["tasks"] = bench_tasks
            self._report["agent"]["summary"] = {"succeeded": succeeded, "runs": total}

        self._emit("screen")

    def on_fix(self, rec: dict) -> None:
        """Called after a fix is written (before guardrails)."""
        self._update_fix(rec)
        self._emit("fix", {"task_id": rec.get("task_id"), "round": rec.get("round")})

    def on_guardrails(self, rec: dict) -> None:
        """Called after guardrails check."""
        self._update_fix(rec)
        self._emit("guardrails", {"task_id": rec.get("task_id")})

    def on_critic(self, rec: dict) -> None:
        """Called after critic review."""
        self._update_fix(rec)
        self._emit("critic", {"task_id": rec.get("task_id")})

    def on_human(self, rec: dict) -> None:
        """Called after human guardrail check."""
        human_data = rec.get("human") or {}
        with self._lock:
            if human_data.get("status") == "pass":
                self._report["human"]["has_scan"] = True
            layers = human_data.get("layers_used") or {}
            if layers:
                self._report["human"]["quality"] = {
                    "raw": {
                        "gaze": "real_model" if layers.get("gaze") else None,
                        "brain": "real_model" if layers.get("brain") else None,
                        "scroll": "real_model" if layers.get("scroll") else None,
                    },
                    "labels": {
                        "gaze": "Foveacast gaze model" if layers.get("gaze") else "not used",
                        "brain": "TRIBE v2" if layers.get("brain") else "not used",
                        "scroll": "scroll analysis" if layers.get("scroll") else "not used",
                    },
                }
            # Pass TRIBE brain timeseries through for the viz brain visualization
            tribe_ts = human_data.get("tribe_timeseries")
            if tribe_ts and isinstance(tribe_ts, dict) and tribe_ts.get("timestamps"):
                self._report["human"]["tribe"] = tribe_ts
        self._emit("human", {"task_id": rec.get("task_id")})

    def on_confirm(self, rec: dict) -> None:
        """Called after confirm completes (before accept decision). Updates the fix entry."""
        self._update_fix(rec)
        self._emit("confirm", {"task_id": rec.get("task_id")})

    def on_accept(self, rec: dict) -> None:
        """Called after the accept decision. Updates the fix entry with verified status."""
        self._update_fix(rec)
        self._emit("accept", {"task_id": rec.get("task_id"), "outcome": rec.get("outcome")})

    def on_checkpoint(self, payload: dict) -> None:
        """Called when trajectory.json is written. Updates budget from the checkpoint payload."""
        budget = payload.get("budget") or {}
        with self._lock:
            loop = self._report.get("loop") or {}
            loop["budget"] = {
                "usd_used": budget.get("usd_used", 0),
                "usd_limit": budget.get("usd_limit", 0),
                "agent_runs": budget.get("agent_runs", 0),
                "elapsed_sec": budget.get("elapsed_sec", 0),
            }
            self._report["loop"] = loop
        self._emit("budget")

    def on_stop(self, reason: str, detail: str) -> None:
        """Called when the loop stops."""
        with self._lock:
            loop = self._report.get("loop") or {}
            loop["status"] = "stopped"
            loop["stop_reason"] = reason
            self._report["loop"] = loop
        self._emit("stop", {"reason": reason, "detail": detail})

    def on_round(self, round_no: int) -> None:
        """Called at the start of each round."""
        with self._lock:
            loop = self._report.get("loop") or {}
            loop["round"] = round_no
            self._report["loop"] = loop
        self._emit("round", {"round": round_no})

    def on_human_scan_start(self) -> None:
        """Called when the human scan begins (Phase 1, Thread A)."""
        with self._lock:
            self._report["human"]["scanning"] = True
        self._emit("human_scan_start")

    def on_human_scan_done(self, scan_result: dict | None) -> None:
        """Called when the human scan completes. Populates TRIBE, quality, and human_score."""
        with self._lock:
            self._report["human"]["scanning"] = False
            self._report["human"]["has_scan"] = True
            if scan_result:
                # Populate TRIBE timeseries
                brain = (scan_result.get("brain") or {}).get("timeseries")
                if brain and isinstance(brain, dict) and brain.get("timestamps"):
                    self._report["human"]["tribe"] = {
                        k: list(brain[k])
                        for k in ("attention", "engagement", "reward", "decision", "timestamps")
                        if k in brain
                    }
                # Populate quality labels
                meta = scan_result.get("meta") or {}
                dq = meta.get("data_quality") or {}
                self._report["human"]["quality"] = {
                    "raw": dq,
                    "labels": {
                        "gaze": "Foveacast gaze model" if dq.get("gaze") == "real_model" else "not used",
                        "brain": "TRIBE v2" if meta.get("tribe_real") else "not used",
                        "scroll": "scroll analysis" if dq.get("scroll") == "real_model" else "not used",
                    },
                }
                scores = scan_result.get("scores") or {}
                if "human_score" in scores:
                    self._report["human"]["human_score"] = scores["human_score"]
        self._emit("human_scan_done")

    def on_analysis(self, n_suggestions: int) -> None:
        """Called after Phase 2 analysis merges human + agent findings into suggestions."""
        self._emit("analysis", {"n_suggestions": n_suggestions})

    # --- Internal helpers ---

    def _update_fix(self, rec: dict) -> None:
        """Create or update a Fix entry from an attempt record."""
        tid = rec.get("task_id", "")
        fix_dict = _attempt_to_fix(rec, self._task_lookup)
        with self._lock:
            fixes = self._report["fixes"]
            # Replace existing fix for this task, or append
            for i, f in enumerate(fixes):
                if f["id"] == tid:
                    fixes[i] = fix_dict
                    break
            else:
                fixes.append(fix_dict)
            # Update shared_count
            self._report["shared_count"] = sum(1 for f in fixes if f["affects"] == "Both")
            # Update agent summary with accepted count
            self._report["agent"]["n_findings"] = len(fixes)
        return


def _deep_copy(d: dict) -> dict:
    """Fast deep copy for JSON-serializable dicts (avoids import copy overhead)."""
    import json
    return json.loads(json.dumps(d))
