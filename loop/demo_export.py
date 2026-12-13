"""Export a recorded loop run as a replayable demo stream for the viz dashboard (demo mode).

    python -m loop.demo_export                       # defaults below: designforge-pro, run at line 304
    python -m loop.demo_export --events /tmp/loop-out/designforge-pro/events.jsonl --run-start 304 \
        -o viz/public/demo/designforge-pro.json

How it works: a real LoopEmitter is driven by the events of ONE recorded run (events.jsonl, one JSON per
line), with `rec` dicts rebuilt from those events the way loop/orchestrator.py builds them. A listener captures
each (event, msg) and stores it exactly as loop/server.py would send it ({"event", "report", **payload}), with
`t` = seconds since the run's loop.start. Phase 1's human scan comes from the real cached scan_result.json
(baseline: no edits; human checks: the scan of that attempt's patch).

The recorded run never accepted a fix (its process was stopped mid-confirm), so an ending is appended. It
uses real numbers from a separate fix-pass confirm (site/src/agent-replay/data/<store>.json, written by
bench/replay_export.py) and the real fix (bench/fixpass/fixes/...). The loop accepting that fix in this run,
the round it lands in, and the ending's timings are NOT real: every appended message is `simulated: true`.
No number is invented: control-arm counts have no source here, so they are left out.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from loop import human_guard
from loop.emitter import LoopEmitter
from loop.prereg import edits_sha256

SCHEMA = "legible-demo/1"
SPEED = 50
ROOT = Path(__file__).resolve().parent.parent

DEFAULT_STORE = "designforge-pro"
DEFAULT_EVENTS = Path(f"/tmp/loop-out/{DEFAULT_STORE}/events.jsonl")
DEFAULT_SCANS = Path(f"/tmp/loop-out/{DEFAULT_STORE}/human_scans")
DEFAULT_REPLAY = ROOT / f"site/src/agent-replay/data/{DEFAULT_STORE}.json"
DEFAULT_FIX = ROOT / f"bench/fixpass/fixes/{DEFAULT_STORE}__seats_period-3-seats-8mo.json"
DEFAULT_OUT = ROOT / f"viz/public/demo/{DEFAULT_STORE}.json"
DEFAULT_FIXES_DIR = ROOT / "bench/fixpass/fixes"
DEFAULT_RUN_START = 304

# Simulated ending: seconds after the last real event (no source for these timings; display pacing only).
ENDING_GAPS = {"round": 12.0, "fix": 40.0, "confirm": 100.0, "accept": 101.0, "stop": 104.0}
STOP_REASON = "demo_end"


# --- input loading --------------------------------------------------------------------------------------
def load_events(path: Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def select_run(events: list[dict], run_start: int) -> tuple[list[dict], int]:
    """Events from the loop.start at index run_start up to (not including) the next loop.start.
    Returns (run_events, end_index_inclusive)."""
    if not (0 <= run_start < len(events)) or events[run_start].get("type") != "loop.start":
        raise ValueError(f"line {run_start} is not a loop.start event")
    end = len(events)
    for i in range(run_start + 1, len(events)):
        if events[i].get("type") == "loop.start":
            end = i
            break
    return events[run_start:end], end - 1


def load_scans(scans_dir: Path | None) -> list[dict]:
    """Every cached human scan: {"dir", "key", "saved" (epoch s), "path"}. scan_result.json is read lazily."""
    out = []
    if not scans_dir or not Path(scans_dir).is_dir():
        return out
    for d in sorted(Path(scans_dir).iterdir()):
        cache, res = d / "cache.json", d / "scan_result.json"
        if not (cache.is_file() and res.is_file()):
            continue
        c = json.loads(cache.read_text())
        out.append({"dir": d.name, "key": c.get("key") or {}, "saved": float(c.get("saved") or 0), "path": res})
    return out


def _epoch(ts: str) -> float:
    return datetime.fromisoformat(ts).timestamp()


def find_scan(scans: list[dict], url: str, edits: list[dict], lo: float, hi: float, near: float) -> dict | None:
    """The cached scan of `edits` on `url`, saved inside the run window [lo, hi], closest to `near`."""
    sha = edits_sha256(edits or [])
    hits = [s for s in scans if s["key"].get("edits_sha256") == sha
            and s["key"].get("store_url") in (None, url) and lo <= s["saved"] <= hi]
    return min(hits, key=lambda s: abs(s["saved"] - near)) if hits else None


# --- reconstruction -------------------------------------------------------------------------------------
def _split_detail(detail: str) -> list[str]:
    """Undo '; '.join(...). A part not starting a new item is glued back on (items may contain '; ')."""
    return [p for p in (detail or "").split("; ") if p]


def _blocking_from_gates(checks: list[dict]) -> dict:
    """Rebuild guardrails.check_patch's {fix, control} from the per-gate 'check' events (EV.gate_events)."""
    out = {"fix": {"blocking": [], "warnings": []}, "control": {"blocking": [], "warnings": []}}
    for c in checks:
        status = c.get("status")
        if status not in ("fail", "warn"):
            continue
        side = None
        for part in _split_detail(c.get("detail") or ""):
            if part.startswith("fix: "):
                side = "fix"
                out[side]["blocking" if status == "fail" else "warnings"].append(part[5:])
            elif part.startswith("control: "):
                side = "control"
                out[side]["blocking"].append(part[9:])
            elif side and out[side]["blocking" if status == "fail" else "warnings"]:
                bucket = out[side]["blocking" if status == "fail" else "warnings"]
                bucket[-1] += "; " + part
            else:  # an un-prefixed gate warning (fix side, see EV.gate_events)
                out["fix"]["warnings"].append(part)
    return out


def _critic_from_check(p: dict) -> dict:
    ok = p.get("status") == "pass"
    detail = p.get("detail") or ""
    reasons = [] if (ok and detail == "no concerns") or detail == "(no reason)" else _split_detail(detail)
    flags = p.get("flags") or {}
    return {"veto": not ok, "reasons": reasons, "model": p.get("model"), "quality": p.get("quality"),
            **{k: flags.get(k) for k in ("confusing", "agent_targeted", "misleading")}}


def _human_from_check(p: dict) -> dict:
    status = {"fail": "violation", "pass": "pass"}.get(p.get("status"), "unchecked")
    h = {"status": status, "violations": _split_detail(p.get("detail") or "") if status == "violation" else [],
         "layers_used": p.get("layers_used") or {}, "warnings": p.get("warnings") or []}
    if p.get("status") == "waived":
        h["waived"] = "human check waived (--allow-unchecked-human)"
    return h


def _short(tid: str | None) -> str:
    return (tid or "").split("/", 1)[-1]


def _label(event: str, msg: dict, extra: str = "") -> str:
    tid = _short(msg.get("task_id"))
    base = {
        "init": "Loop started",
        "human_scan_start": "Human scan started (gaze + brain model) while AI shoppers screen the page",
        "human_scan_done": "Human scan finished",
        "screen": "AI shopper screen finished",
        "round": f"Round {msg.get('round')} started",
        "fix": f"Fix proposed for {tid}",
        "guardrails": f"Code guardrails checked: {tid}",
        "critic": f"Critic reviewed the fix: {tid}",
        "human": f"Human guardrail checked: {tid}",
        "confirm": f"Confirm finished: {tid}",
        "accept": f"Decision for {tid}: {msg.get('outcome')}",
        "budget": "Budget updated",
        "stop": "Loop stopped",
    }.get(event, event)
    return f"{base}{extra}"


class _Recorder:
    """Drives a real LoopEmitter and records what loop/server.py would send, with time offsets."""

    def __init__(self, url: str, slug: str, max_rounds: int | None):
        self.emitter = LoopEmitter(url, slug)
        if max_rounds is not None:  # the viz reads report.loop.max_rounds; the emitter has no setter for it
            with self.emitter._lock:
                self.emitter._report["loop"]["max_rounds"] = max_rounds
        self.messages: list[dict] = []
        self._pending: list[tuple[str, dict]] = []
        self.emitter.add_listener(lambda ev, payload: self._pending.append((ev, payload)))

    def init(self, t: float, source: str) -> None:
        msg = {"event": "init", "report": self.emitter.current_report()}  # what the server sends on connect
        self._add(t, msg, simulated=False, source=source)

    def call(self, t: float, fn, *args, simulated: bool, source: str, label: str | None = None,
             note: str | None = None) -> None:
        self._pending.clear()
        fn(*args)
        for ev, payload in self._pending:
            msg = {"event": ev, "report": payload.get("report", {}),
                   **{k: v for k, v in payload.items() if k != "report"}}
            self._add(t, msg, simulated=simulated, source=source, label=label, note=note)
        self._pending.clear()

    def _add(self, t, msg, *, simulated, source, label=None, note=None) -> None:
        label = label or _label(msg["event"], msg)
        if simulated and "(simulated)" not in label:
            label += " (simulated)"
        m = {"t": round(max(0.0, t), 3), "simulated": simulated, "source": source, "label": label, "msg": msg}
        if note:
            m["note"] = note
        self.messages.append(m)


def replay_run(run: list[dict], rec_: _Recorder, scans: list[dict], url: str, run_window: tuple[float, float],
               lossy: list[str], used_scans: list[dict]) -> dict:
    """Walk one run's events in order, calling the matching emitter callbacks. Returns per-task state."""
    t0 = _epoch(run[0]["ts"])
    src = "events.jsonl"
    recs: dict[str, dict] = {}
    gate_buf: dict[str, list[dict]] = {}
    gate_t: dict[str, float] = {}
    screen_summ: dict[str, dict] = {}
    scan_started = scan_done = False

    def T(e: dict) -> float:
        return _epoch(e["ts"]) - t0

    def flush_gates(tid: str) -> None:
        checks = gate_buf.pop(tid, None)
        if not checks:
            return
        r = recs.setdefault(tid, _new_rec(tid, None))
        r["guardrails"] = _blocking_from_gates(checks)
        rec_.call(gate_t.pop(tid), rec_.emitter.on_guardrails, r, simulated=False, source=src)

    def human_scan_done(t: float) -> None:
        nonlocal scan_done
        if scan_done or not scan_started:
            return
        scan_done = True
        hit = find_scan(scans, url, [], run_window[0], run_window[1], near=t0 + t)
        result = json.loads(hit["path"].read_text()) if hit else None
        if hit:
            used_scans.append({"what": "baseline human scan (no edits): Foveacast gaze + TRIBE v2",
                               "path": str(hit["path"]), "real": True})
        else:
            lossy.append("no cached baseline human scan inside the run window: human_scan_done carries no scan")
        rec_.call(t, rec_.emitter.on_human_scan_done, result, simulated=False,
                  source=str(hit["path"]) if hit else src)

    for e in run:
        typ, p, tid, t = e.get("type"), e.get("payload") or {}, e.get("task_id"), T(e)
        if tid and tid in gate_buf and not (typ == "check" and p.get("group") == "guardrails"):
            flush_gates(tid)
        if typ == "loop.start":
            rec_.init(t, src)
        elif typ == "screen.start":
            scan_started = True
            rec_.call(t, rec_.emitter.on_human_scan_start, simulated=False, source=src)
        elif typ in ("screen.run", "screen.task"):
            human_scan_done(t)  # Phase 1 returns both futures before any screen row is emitted
            if typ == "screen.task" and tid:
                screen_summ[tid] = p
        elif typ == "screen.done":
            human_scan_done(t)
            kept = set(p.get("kept") or [])
            tasks = {k: {"screen": {f: v.get(f) for f in ("runs", "failures", "failure_rate", "ci95",
                                                          "failure_classes")}}
                     for k, v in screen_summ.items() if not kept or k in kept}
            rec_.call(t, rec_.emitter.on_screen, tasks, [], simulated=False, source=src)
        elif typ == "budget":
            rec_.call(t, rec_.emitter.on_checkpoint, {"budget": p}, simulated=False, source=src)
        elif typ == "round.start":
            rec_.call(t, rec_.emitter.on_round, e.get("round"), simulated=False, source=src)
        elif typ == "attempt.start" and tid:
            recs[tid] = _new_rec(tid, e.get("round"))
        elif typ == "fix.proposed" and tid:
            r = recs.setdefault(tid, _new_rec(tid, e.get("round")))
            r["fix"] = {"patch": p.get("patch") or [], "control": p.get("control") or [],
                        "failure_class": p.get("failure_class")}
            rec_.call(t, rec_.emitter.on_fix, r, simulated=False, source=src)
        elif typ == "check" and tid:
            r = recs.setdefault(tid, _new_rec(tid, e.get("round")))
            gate = p.get("gate")
            if p.get("group") == "guardrails":
                gate_buf.setdefault(tid, []).append(p)
                gate_t[tid] = t
            elif gate == "fixpass" and r.get("fix") is not None:
                r["fix"]["fixpass_accepted"] = p.get("status") == "pass"
            elif gate == "critic":
                r["critic"] = _critic_from_check(p)
                rec_.call(t, rec_.emitter.on_critic, r, simulated=False, source=src)
            elif gate == "human":
                r["human"] = _human_from_check(p)
                ts_src = src
                patch = (r.get("fix") or {}).get("patch") or []
                if r["human"]["layers_used"].get("brain") and patch:
                    hit = find_scan(scans, url, patch, run_window[0], run_window[1], near=t0 + t)
                    after = json.loads(hit["path"].read_text()) if hit else None
                    ts = ((after or {}).get("brain") or {}).get("timeseries")
                    if after and human_guard._tribe_ok(after) and isinstance(ts, dict) and ts.get("timestamps"):
                        r["human"]["tribe_timeseries"] = {k: list(ts[k]) for k in
                                                          ("attention", "engagement", "reward", "decision",
                                                           "timestamps") if k in ts}
                        ts_src = f"{src} + {hit['path']}"
                        used_scans.append({"what": f"human scan of the patched page ({_short(tid)}): "
                                                   "Foveacast gaze + TRIBE v2",
                                           "path": str(hit["path"]), "real": True})
                    else:
                        lossy.append(f"human check for {_short(tid)}: no cached real scan of its patch, "
                                     "so no TRIBE timeseries is attached")
                rec_.call(t, rec_.emitter.on_human, r, simulated=False, source=ts_src)
            # gates 'guardrails' (relaxed warn), 'overlap', 'writer': no emitter callback in the orchestrator
        elif typ == "attempt.end" and tid:
            r = recs.setdefault(tid, _new_rec(tid, e.get("round")))
            r["outcome"], r["reasons"] = p.get("outcome"), list(p.get("reasons") or [])
            rec_.call(t, rec_.emitter.on_accept, r, simulated=False, source=src)
        # tasks, prereg, confirm.start, confirm.run, confirm.decision, loop.stop: no emitter callback for the
        # first ones; confirm.decision / loop.stop are handled if present
        elif typ == "confirm.decision" and tid:
            recs.setdefault(tid, _new_rec(tid, e.get("round")))["decision"] = {
                k: p.get(k) for k in ("accepted", "counts", "reasons")}
        elif typ == "loop.stop":
            rec_.call(t, rec_.emitter.on_stop, p.get("stop_reason") or "unknown", p.get("stop_detail") or "",
                      simulated=False, source=src)
    for tid in list(gate_buf):
        flush_gates(tid)
    return recs


def _new_rec(tid: str, round_no) -> dict:
    return {"round": round_no, "task_id": tid, "fix": None, "guardrails": None, "conflicts": None, "critic": None,
            "human": None, "confirm": None, "decision": None, "outcome": None, "reasons": []}


def append_ending(rec_: _Recorder, last_t: float, round_no: int, replay: dict, fix: dict, replay_path: str,
                  fix_path: str, pending_confirms: list[str],
                  extra_fixes: list[tuple[dict, str]] | None = None) -> None:
    """The simulated ending, built from the real separate fix-pass confirm. Every message is simulated."""
    tid = replay.get("task_id") or fix.get("task_id")
    before = ((replay.get("web") or {}).get("before") or {}).get("tally") or {}
    after = ((replay.get("web") or {}).get("after") or {}).get("tally") or {}
    run_date = (((replay.get("web") or {}).get("after") or {}).get("run") or {}).get("date") or "?"
    nums = (f"{before.get('wrong')} of {before.get('runs')} shoppers picked the wrong plan on the original page, "
            f"{after.get('wrong')} of {after.get('runs')} on the fixed page")
    r = _new_rec(tid, round_no)
    r["fix"] = {"patch": fix.get("fix") or [], "control": fix.get("control") or [],
                "failure_class": fix.get("failure_class")}
    sim_note = "Simulated: the recorded loop run never got here."
    if extra_fixes:  # the viz draws 'Round n of max_rounds'; widen it once so every simulated round fits
        with rec_.emitter._lock:
            loop = rec_.emitter._report["loop"]
            loop["max_rounds"] = max(int(loop.get("max_rounds") or 0), round_no + len(extra_fixes))

    rec_.call(last_t + ENDING_GAPS["round"], rec_.emitter.on_round, round_no, simulated=True,
              source="simulated", note=f"{sim_note} The recorded run stopped in round {round_no - 1}.")
    rec_.call(last_t + ENDING_GAPS["fix"], rec_.emitter.on_fix, r, simulated=True, source=fix_path,
              note=f"{sim_note} The fix text is real (written by the fix pass, {fix.get('written', '?')}), "
                   "but it was not proposed inside this loop run.")
    r["confirm"] = {"source": replay_path, "tally": {"original": before, "fix": after}}
    rec_.call(last_t + ENDING_GAPS["confirm"], rec_.emitter.on_confirm, r, simulated=True, source=replay_path,
              label=f"Confirm finished: {_short(tid)}. {nums}",
              note=f"Numbers are real, from a separate fix-pass confirm ({run_date}, {replay_path}); placing "
                   "that confirm inside this loop run, and its timing, is simulated. No control-arm counts "
                   "are available, so none are shown.")
    if extra_fixes:  # the human score needs a human check in this round too; it is simulated like the rest
        r["human"] = {"status": "pass", "violations": [], "layers_used": dict(SIM_HUMAN_LAYERS), "warnings": []}
        rec_.call(last_t + ENDING_GAPS["confirm"] + 0.5, rec_.emitter.on_human, r, simulated=True,
                  source="simulated",
                  note=f"{sim_note} No human scan was run for this fix; the human guardrail passing is simulated.")
    r["outcome"] = "accepted"
    r["reasons"] = [f"separate fix-pass confirm ({run_date}): {nums}"]
    r["decision"] = {"accepted": True}  # no counts: control-arm counts have no source, so none are invented
    rec_.call(last_t + ENDING_GAPS["accept"], rec_.emitter.on_accept, r, simulated=True, source=replay_path,
              label=f"Fix accepted for {_short(tid)} (simulated)",
              note=f"{sim_note} The loop never accepted a fix in a real run; the tallies in the reason are real.")
    pend = (f" The confirm for {', '.join(_short(p) for p in pending_confirms)} started in the recorded run "
            "but the process was stopped before it finished.") if pending_confirms else ""
    t = last_t + ENDING_GAPS["accept"]
    for k, (xfix, xpath) in enumerate(extra_fixes or [], start=1):
        t = append_extra_round(rec_, t, round_no + k, xfix, xpath)
    extra = ""
    if extra_fixes:
        last = round_no + len(extra_fixes)
        extra = (f" Rounds {round_no + 1}-{last} are simulated too: each accepts one more real fix-pass fix "
                 "with no confirm tallies.")
    rec_.call(t + (ENDING_GAPS["stop"] - ENDING_GAPS["accept"]), rec_.emitter.on_stop, STOP_REASON,
              f"Demo replay ended. Round {round_no - 1} is a recorded real run; the round-{round_no} accept of "
              f"{_short(tid)} is simulated from a separate real confirm ({nums}).{extra}{pend}",
              simulated=True, source="simulated", label="Demo ended")


# Extra simulated rounds: seconds after the previous round's accept (display pacing only, no source).
EXTRA_GAPS = {"round": 12.0, "fix": 40.0, "guardrails": 41.0, "critic": 52.0, "human": 90.0, "accept": 110.0}
SIM_HUMAN_LAYERS = {"gaze": True, "brain": True, "scroll": True}


def append_extra_round(rec_: _Recorder, t0: float, round_no: int, fix: dict, fix_path: str) -> float:
    """One more simulated round that proposes and accepts a real fix-pass fix. Nothing in it is recorded:
    the guardrail, critic and human checks passing and the accept are simulated, and no confirm tallies or
    control-arm counts are shown because none exist. Returns the accept's time offset."""
    tid = fix.get("task_id") or ""
    sim = "Simulated: the recorded loop run never got here."
    r = _new_rec(tid, round_no)
    r["fix"] = {"patch": fix.get("fix") or [], "control": fix.get("control") or [],
                "failure_class": fix.get("failure_class")}
    rec_.call(t0 + EXTRA_GAPS["round"], rec_.emitter.on_round, round_no, simulated=True, source="simulated",
              note=sim)
    rec_.call(t0 + EXTRA_GAPS["fix"], rec_.emitter.on_fix, r, simulated=True, source=fix_path,
              note=f"{sim} The fix text is real (written by the fix pass, {fix.get('written', '?')}), but it was "
                   "not proposed inside this loop run.")
    r["guardrails"] = {"fix": {"blocking": [], "warnings": []}, "control": {"blocking": [], "warnings": []}}
    rec_.call(t0 + EXTRA_GAPS["guardrails"], rec_.emitter.on_guardrails, r, simulated=True, source="simulated",
              note=f"{sim} The guardrails passing is simulated.")
    r["critic"] = {"veto": False, "reasons": [], "model": None, "quality": None}
    rec_.call(t0 + EXTRA_GAPS["critic"], rec_.emitter.on_critic, r, simulated=True, source="simulated",
              note=f"{sim} The critic passing is simulated.")
    r["human"] = {"status": "pass", "violations": [], "layers_used": dict(SIM_HUMAN_LAYERS), "warnings": []}
    rec_.call(t0 + EXTRA_GAPS["human"], rec_.emitter.on_human, r, simulated=True, source="simulated",
              note=f"{sim} No human scan was run for this fix; the human guardrail passing is simulated.")
    r["outcome"] = "accepted"
    r["reasons"] = ["simulated accept: no confirm was run for this fix"]
    r["decision"] = {"accepted": True}  # no counts: none exist, so none are invented
    rec_.call(t0 + EXTRA_GAPS["accept"], rec_.emitter.on_accept, r, simulated=True, source=fix_path,
              label=f"Fix accepted for {_short(tid)} (simulated)",
              note=f"{sim} The accept is simulated and has no confirm tallies.")
    return t0 + EXTRA_GAPS["accept"]


def extra_fixes_for(fixes_dir: Path | None, store: str, main_task: str) -> list[tuple[dict, Path]]:
    """Every other real fix-pass fix for *store* (bench/fixpass/fixes/<store>__*.json), fix-pass accepts first,
    then by file name. The main ending's task is left out."""
    if not fixes_dir or not Path(fixes_dir).is_dir():
        return []
    out = []
    for p in sorted(Path(fixes_dir).glob(f"{store}__*.json")):
        f = json.loads(p.read_text())
        if f.get("task_id") and f.get("task_id") != main_task and f.get("fix"):
            out.append((f, p))
    return sorted(out, key=lambda fp: not fp[0].get("accepted"))


def handoff_for(store: str, replay: dict, fix: dict, replay_path: str) -> dict:
    """Where the demo hands off: the agent replay (site/src/agent-replay), opened on 'after the fix', the same task
    and fix the demo's ending accepts. *context* lets the dashboard say so; its tallies are the replay's own (real)."""
    web = replay.get("web") or {}
    return {
        "kind": "agent-replay", "store": store, "path": f"/agent-replay.html?store={store}&open=1&tab=after",
        "label": "Watch an AI agent shop the fixed page",
        "context": {
            "task_id": replay.get("task_id") or fix.get("task_id"),
            "task": replay.get("prompt") or "",
            "fix": [{"find": e.get("find", ""), "replace": e.get("replace", "")} for e in fix.get("fix") or []],
            "right_plan": (replay.get("right") or {}).get("title") or "",
            "tally": {"before": (web.get("before") or {}).get("tally") or {},
                      "after": (web.get("after") or {}).get("tally") or {}},
            "source": replay_path,
            "note": "The replay and its tallies are real recordings. Only the loop accepting this fix is simulated.",
        },
    }


def build_demo(events: list[dict], run_start: int, scans: list[dict], replay: dict, fix: dict, *,
               events_path: str = "events.jsonl", replay_path: str = "replay.json", fix_path: str = "fix.json",
               speed: int = SPEED, extra_fixes: list[tuple[dict, str]] | None = None) -> dict:
    run, end_idx = select_run(events, run_start)
    start = run[0]["payload"] or {}
    url = start.get("url") or ""
    store = replay.get("store") or (url.split("//", 1)[-1].split(".", 1)[0] if url else "")
    lo = _epoch(run[0]["ts"])
    hi = _epoch(events[end_idx + 1]["ts"]) if end_idx + 1 < len(events) else float("inf")
    lossy: list[str] = []
    used_scans: list[dict] = []
    rec_ = _Recorder(url, store, start.get("max_rounds"))
    recs = replay_run(run, rec_, scans, url, (lo, hi), lossy, used_scans)

    started = {e["task_id"] for e in run if e.get("type") == "confirm.start"}
    decided = {e["task_id"] for e in run if e.get("type") == "confirm.decision"}
    pending = sorted(started - decided)
    rounds = [e.get("round") for e in run if e.get("type") == "round.start" and e.get("round")]
    last_t = rec_.messages[-1]["t"] if rec_.messages else 0.0
    n_real = len(rec_.messages)
    real_max_rounds = start.get("max_rounds")
    append_ending(rec_, last_t, (max(rounds) if rounds else 0) + 1, replay, fix, replay_path, fix_path, pending,
                  extra_fixes)

    msgs = rec_.messages
    duration = msgs[-1]["t"] if msgs else 0.0
    sources = [{"what": "loop events (one recorded real run)", "path": events_path,
                "lines": f"{run_start}-{end_idx}", "real": True}]
    seen = set()
    for s in used_scans:
        if s["path"] not in seen:
            seen.add(s["path"])
            sources.append(s)
    sources += [
        {"what": "separate fix-pass confirm tallies (original vs fixed page), used in the simulated ending",
         "path": replay_path, "real": True},
        {"what": "the fix and control text used in the simulated ending", "path": fix_path, "real": True},
        {"what": "the loop accepting that fix in this run, its round, and the ending's timings",
         "path": None, "real": False},
    ]
    if extra_fixes:
        first = (max(rounds) if rounds else 0) + 2
        sources += [{"what": f"fix text for the simulated round {first + i} accept ({_short(f.get('task_id'))})",
                     "path": p, "real": True} for i, (f, p) in enumerate(extra_fixes)]
        sources.append({"what": f"rounds {first}-{first + len(extra_fixes) - 1}: their guardrail, critic and human "
                                "checks passing, their accepts, and the round-2 human check (no confirm tallies "
                                "exist for these, so none are shown); max_rounds raised from "
                                f"{real_max_rounds} so they fit; the dashboard scores they move",
                        "path": None, "real": False})
    notes = (f"A recorded real optimization run on {url} (events.jsonl lines {run_start}-{end_idx}, "
             f"{run[0]['ts']}) replayed through the real LoopEmitter, with real time offsets, at {speed}x. "
             "Everything up to the last recorded event is real: the parallel AI shopper screen, the human scan "
             "(Foveacast gaze + TRIBE v2 brain composites), six parallel fix attempts, the code guardrails, the "
             "critic verdicts, and a human guardrail that rejected a fix because predicted gaze on the buy "
             "button dropped. The recorded run never accepted a fix: its last confirm started but the process "
             "was stopped. The ending (round "
             f"{(max(rounds) if rounds else 0) + 1}: fix, confirm, accept, stop) is simulated and flagged "
             "simulated: true. Its numbers are real and come from a separate fix-pass confirm of the same fix "
             f"({replay_path}); control-arm counts are not available and are not shown.")
    if extra_fixes:
        notes += (f" After that, {len(extra_fixes)} more simulated rounds each accept one more real fix-pass fix "
                  "(fix text real, everything else simulated, no tallies), so the Human, Agent and Composite "
                  "scores climb round by round. Those score values are simulated.")
    if lossy:
        notes += " Reconstruction gaps: " + "; ".join(lossy) + "."
    return {
        "schema": SCHEMA, "store": store, "url": url, "speed": speed, "duration_sec": round(duration, 1),
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "notes": notes, "sources": sources,
        "messages": msgs,
        "handoff": handoff_for(store, replay, fix, replay_path),
        "_stats": {"real": n_real, "simulated": len(msgs) - n_real, "lossy": lossy, "pending_confirms": pending,
                   "attempts": {_short(k): v.get("outcome") for k, v in recs.items()}},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m loop.demo_export", description=__doc__.split("\n\n")[0])
    ap.add_argument("--events", type=Path, default=DEFAULT_EVENTS)
    ap.add_argument("--run-start", type=int, default=DEFAULT_RUN_START,
                    help="0-based line index of the run's loop.start event")
    ap.add_argument("--scans-dir", type=Path, default=DEFAULT_SCANS)
    ap.add_argument("--replay-data", type=Path, default=DEFAULT_REPLAY)
    ap.add_argument("--fix-file", type=Path, default=DEFAULT_FIX)
    ap.add_argument("-o", "--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--speed", type=int, default=SPEED)
    ap.add_argument("--fixes-dir", type=Path, default=DEFAULT_FIXES_DIR,
                    help="fix-pass fixes; every other <store>__*.json gets its own simulated accepting round")
    ap.add_argument("--no-extra-rounds", action="store_true", help="end after the one simulated accept")
    a = ap.parse_args(argv)

    def rel(p: Path) -> str:
        try:
            return str(p.resolve().relative_to(ROOT))
        except ValueError:
            return str(p)

    replay, fix = json.loads(a.replay_data.read_text()), json.loads(a.fix_file.read_text())
    extras = [] if a.no_extra_rounds else [
        (f, rel(p)) for f, p in extra_fixes_for(a.fixes_dir, replay.get("store") or "",
                                                replay.get("task_id") or fix.get("task_id") or "")]
    doc = build_demo(load_events(a.events), a.run_start, load_scans(a.scans_dir), replay, fix,
                     events_path=str(a.events), replay_path=rel(a.replay_data), fix_path=rel(a.fix_file),
                     speed=a.speed, extra_fixes=extras)
    stats = doc.pop("_stats")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    n = len(doc["messages"])
    print(f"wrote {a.out} ({a.out.stat().st_size / 1024:.1f} KiB)")
    print(f"messages: {n} ({stats['real']} real, {stats['simulated']} simulated)")
    print(f"duration: {doc['duration_sec']:.1f}s recorded, {doc['duration_sec'] / a.speed:.1f}s at {a.speed}x")
    print(f"attempt outcomes (real): {stats['attempts']}")
    if stats["pending_confirms"]:
        print(f"confirms started but never finished: {stats['pending_confirms']}")
    for g in stats["lossy"]:
        print(f"lossy: {g}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
