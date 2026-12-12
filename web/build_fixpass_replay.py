"""Turn the fix pass's real runs for one store into a replay the website plays (same format as web/build_loop.py).

    python web/build_fixpass_replay.py FIXPASS_ROOT --store designforge-pro --name designforge-fixpass \\
        --rev fixpass/diagnose-fix-confirm

FIXPASS_ROOT is a checkout of the fix-pass branch with its gitignored run output on disk:

- test_output/fixpass/screen/runs.jsonl            live-page screen rows (one per AI-shopper run)
- bench/fixpass/fixes/<store>__<task>.json          the fix and its same-size control, the failure class, the
                                                    fix pass's own code-check results
- bench/results/fixpass-confirm-<store>__<task>.md  the pre-registration (its first commit is the time it was
                                                    registered); the plan's n and alphas are read from it
- test_output/fixpass/confirm/<store>__<task>/      fix.sha256, site/manifest.json, and main/, regression/,
                                                    model2/runs.jsonl confirm rows

Every count, rate and p-value is recomputed here from the raw run rows; the fix pass's results JSON is only used
to cross-check, and a disagreement is an error. A step the fix pass did not run is emitted as "not run", never
filled in: the loop's G1/G4/G5 gates, the overlap check, the critic and the human guardrail are not part of the
fix pass, and nothing was shipped. Task prompts, transcripts and final answers never reach the replay.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
WEB = Path(__file__).resolve().parent
if str(WEB) not in sys.path:
    sys.path.insert(0, str(WEB))

import build_loop as BL  # noqa: E402

from loop import events as EV  # noqa: E402
from loop.accept import fisher  # noqa: E402

KEEP_RATE = 0.10
ALPHAS = {"fix": 0.01, "control": 0.05, "regression": 0.1, "parity": 0.05}
# The fix pass's code checks (bench/fixpass/checks.py check_patch), in its order; "control" runs on the control only.
FIXPASS_CHECKS = [
    ("shape", "Well-formed edit"),
    ("visible", "Visible to people"),
    ("agent_words", "No words addressed to AI shoppers"),
    ("facts", "No new facts"),
    ("prices", "Prices and numbers unchanged"),
    ("plan_facts", "Seat and price claims true of their plan"),
    ("size", "Size cap: 12 added words"),
    ("control", "Control: same spots and size, no fact"),
]
NOT_RUN = "not part of the fix pass"
RULE = ("fix_beats_original", "control_not_significant", "no_regression", "second_model_agrees")


def _jsonl(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def _utc(iso: str | None) -> str | None:
    if not iso:
        return None
    return datetime.fromisoformat(iso).astimezone(timezone.utc).isoformat(timespec="seconds")


def _failed(r: dict) -> bool:
    return r.get("success") is not True  # any error counts as a failure, as in the fix pass


def _count(rows: list[dict]) -> list[int]:
    return [sum(_failed(r) for r in rows), len(rows)]


def _slug(task_id: str) -> str:
    return task_id.replace("/", "__")


def screen_rows(root: Path, store: str) -> list[dict]:
    """The store's live-page screen rows, each with a ts (the row's own, else its run.json's mtime)."""
    base = root / "test_output" / "fixpass" / "screen"
    rows = [r for r in _jsonl(base / "runs.jsonl") if str(r.get("task_id", "")).startswith(f"{store}/")]
    for r in rows:
        if not r.get("ts"):
            run = base / _slug(r["task_id"]) / str(r.get("channel", "browser")) / str(r.get("model", "")) / \
                f"r{r.get('repeat')}" / "run.json"
            if run.is_file():
                r["ts"], r["ts_source"] = _iso(run.stat().st_mtime), "run.json mtime"
    return rows


def git_first_commit(repo: Path, rel: str, rev: str | None) -> dict | None:
    """The commit that first added *rel*: its sha, committer time, and the file's text and sha256 at that commit.
    A commit time is what git records, not a trusted timestamp; the replay labels it as such."""
    try:
        cmd = ["git", "-C", str(repo), "log", "--diff-filter=A", "--format=%H%x09%cI"] + ([rev] if rev else []) + \
            ["--", rel]
        out = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=30).stdout.strip()
        if not out:
            return None
        sha, when = out.splitlines()[-1].split("\t")
        blob = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:{rel}"], capture_output=True, check=True,
                              timeout=30).stdout
        return {"commit": sha, "at": _utc(when), "sha256": hashlib.sha256(blob).hexdigest(),
                "text": blob.decode("utf-8", "replace")}
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def parse_plan(md: str) -> dict:
    """The pre-registered plan's numbers (never the task prompt)."""
    plan: dict = {"alphas": dict(ALPHAS)}
    if m := re.search(r"(\d+) runs per arm", md):
        plan["n_per_arm"] = int(m.group(1))
    if m := re.search(r"Regression:.*?(\d+) runs each", md):
        plan["n_regression_per_arm"] = int(m.group(1))
    if m := re.search(r"Second model:\s*([\w.\-]+),\s*(\d+) runs each", md):
        plan["model2"], plan["n_model2_per_arm"] = m.group(1), int(m.group(2))
    if m := re.search(r"Fisher fix vs original p < (\d+(?:\.\d+)?)", md):
        plan["alphas"]["fix"] = float(m.group(1))
    if m := re.search(r"control vs original p >= (\d+(?:\.\d+)?)", md):
        plan["alphas"]["control"] = float(m.group(1))
    if m := re.search(r"regression = fix fails more with Fisher p < (\d+(?:\.\d+)?)", md):
        plan["alphas"]["regression"] = float(m.group(1))
    if m := re.search(r"Parity gate:.*?Fisher p < (\d+(?:\.\d+)?)", md):
        plan["alphas"]["parity"] = float(m.group(1))
    return plan


def decide(main: list[dict], reg: list[dict], m2: list[dict], live: list[int], plan: dict,
           prereg_ok: bool) -> dict:
    """The fix pass's accept rule, recomputed from the rows."""
    a = plan["alphas"]
    arm = lambda rows, name, base=None: _count([r for r in rows if r.get("arm") == name  # noqa: E731
                                                and (base is None or r.get("base_task") == base)])
    o, f, c = arm(main, "original"), arm(main, "fix"), arm(main, "control")
    p_fix, p_control = fisher(f[0], f[1], o[0], o[1]), fisher(c[0], c[1], o[0], o[1])
    regression = []
    for t in sorted({r.get("base_task") for r in reg}, key=str):
        ro, rf = arm(reg, "original", t), arm(reg, "fix", t)
        p = fisher(rf[0], rf[1], ro[0], ro[1])
        worse = rf[0] > ro[0]  # as in bench/fixpass/confirm.py decide()
        regression.append({"task_id": t, "original": ro, "fix": rf, "p": p, "regression": bool(worse and p < a["regression"])})
    mo, mf = arm(m2, "original"), arm(m2, "fix")
    p_parity = fisher(o[0], o[1], live[0], live[1]) if live[1] else None
    n, nr, nm = plan.get("n_per_arm"), plan.get("n_regression_per_arm"), plan.get("n_model2_per_arm")
    # bench/fixpass/confirm.py planned_n_short: an arm below its pre-registered n fails; more runs do not.
    planned = (n is None or min(o[1], f[1], c[1]) >= n) and \
        (nr is None or all(min(x["original"][1], x["fix"][1]) >= nr for x in regression)) and \
        (nm is None or min(mo[1], mf[1]) >= nm)
    checks = {
        "preregistered": prereg_ok,
        "runs_as_planned": bool(planned),
        "fix_beats_original": f[0] < o[0] and p_fix < a["fix"],
        "control_not_significant": p_control >= a["control"],
        "no_regression": not any(x["regression"] for x in regression),
        "second_model_agrees": bool(mf[1]) and mf[0] <= mo[0],
        "parity_ok": p_parity is None or p_parity >= a["parity"],
    }
    rule = RULE + ("runs_as_planned",)  # the fix pass's accept rule (planned_n_reached = runs_as_planned)
    return {
        "accepted": all(checks[k] for k in rule), "checks": checks,
        "reasons": [k for k in rule if not checks[k]], "reported": ["parity_ok", "preregistered"],
        "rule": "fix pass: " + ", ".join(rule), "alphas": a,
        "counts": {"original": o, "fix": f, "control": c, "live": live, "p_fix": p_fix, "p_control": p_control,
                   "p_parity": p_parity, "regression": regression,
                   "second_model": {"original": mo, "fix": mf} if m2 else None},
        "computed_from": "run rows (web/build_fixpass_replay.py)",
    }


def _cross_check(task_id: str, d: dict, result: dict | None) -> None:
    if not result:
        return
    c = d["counts"]
    for k in ("original", "fix", "control"):
        if result.get(k) and list(result[k]) != c[k]:
            raise ValueError(f"{task_id}: {k} recomputed {c[k]} but the fix pass reported {result[k]}")
    if "accepted" in result and bool(result["accepted"]) != d["accepted"]:
        raise ValueError(f"{task_id}: recomputed decision {d['accepted']} but the fix pass reported "
                         f"{result['accepted']} (reasons {d['reasons']})")


class _Stream:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.ts: str | None = None

    def emit(self, type_: str, payload: dict, *, ts: str | None = None, round_no: int | None = None,
             task_id: str | None = None) -> None:
        if ts:
            self.ts = ts
        self.events.append({"seq": len(self.events), "type": type_, "ts": self.ts, "round": round_no,
                            "task_id": task_id, "payload": payload})


def _edits(xs) -> list[dict]:
    return [{"find": e["find"], "replace": e["replace"]} for e in xs or [] if isinstance(e, dict)
            and isinstance(e.get("find"), str) and isinstance(e.get("replace"), str)]


def _budget(used: dict) -> dict:
    return {"limits": {"usd": None, "sec": None, "agent_runs": None}, "used": dict(used), "modal_usd_estimate": None,
            "note": "AI-shopper runs and fix-writer calls counted from the fix pass's records; dollars not tracked"}


def events_for(root: Path, store: str, *, repo: Path = ROOT, rev: str | None = None) -> tuple[list[dict], dict]:
    root = Path(root)
    screen = screen_rows(root, store)
    if not screen:
        raise ValueError(f"no screen rows for {store} in {root / 'test_output/fixpass/screen/runs.jsonl'}")
    fixes = {}
    for p in sorted((root / "bench" / "fixpass" / "fixes").glob(f"{store}__*.json")):
        fx = json.loads(p.read_text())
        fixes[fx.get("task_id")] = (fx, p)
    confirm_root = root / "test_output" / "fixpass" / "confirm"
    results = root / "bench" / "results"

    task_ids = list(dict.fromkeys(r["task_id"] for r in screen))
    family = {t: next((r.get("fact_family") for r in screen if r["task_id"] == t), None) for t in task_ids}
    url = None
    for t in task_ids:
        man = confirm_root / _slug(t) / "site" / "manifest.json"
        if man.is_file():
            url = json.loads(man.read_text()).get("source_url")
            break
    url = url or f"https://{store}.whop.site/"

    summary = {}
    for t in task_ids:
        rs = [r for r in screen if r["task_id"] == t]
        k, n = _count(rs)
        classes: dict[str, int] = {}
        for r in rs:
            if _failed(r):
                key = r.get("failure") or "failed"
                classes[key] = classes.get(key, 0) + 1
        summary[t] = EV.screen_task({"task_id": t, "runs": n, "failures": k, "failure_rate": k / n if n else None,
                                     "kept": bool(n) and k / n >= KEEP_RATE, "failure_classes": classes})
    kept = [t for t in sorted(task_ids, key=lambda t: -summary[t]["failure_rate"]) if summary[t]["kept"]]
    runs_per_task = max(summary[t]["runs"] for t in task_ids)

    # Attempt order: by when each task's confirm started (a task with no confirm on disk goes last).
    def confirm_rows(t: str, part: str) -> list[dict]:
        return _jsonl(confirm_root / _slug(t) / part / "runs.jsonl")

    first = {t: min((r["ts"] for p in ("main", "regression", "model2") for r in confirm_rows(t, p) if r.get("ts")),
                    default="~") for t in kept}
    order = sorted(kept, key=lambda t: first[t])

    s = _Stream()
    t0 = min((r["ts"] for r in screen if r.get("ts")), default=None)
    used = {"agent_runs": 0, "writer_calls": 0, "critic_calls": 0, "scans": 0}
    s.emit("loop.start", {
        "url": url, "store": store, "source": "fixpass", "dry_run": False, "simulated": False, "resume": False,
        "ship": False, "max_rounds": 1, "screen_runs": runs_per_task,
        "where": {"screen": "live page", "confirm": "copies of the page (original, fix, same-size control)"},
        "budget": _budget(used),
    }, ts=t0)
    s.emit("tasks", {"tasks": [{"task_id": t, "fact_family": family[t]} for t in task_ids]})
    s.emit("screen.start", {"runs_per_task": runs_per_task, "task_ids": task_ids, "where": "live page"})
    for r in sorted(screen, key=lambda r: (r.get("ts") or "~", r["task_id"], r.get("repeat") or 0)):
        s.emit("screen.run", {"task_id": r["task_id"], "success": r.get("success") is True, "model": r.get("model"),
                              "repeat": r.get("repeat")}, ts=r.get("ts"), task_id=r["task_id"])
    for t in task_ids:
        s.emit("screen.task", summary[t], task_id=t)
    s.emit("screen.done", {"kept": kept, "rule": f"kept when at least {KEEP_RATE:.0%} of runs fail"})
    used["agent_runs"] += len(screen)
    s.emit("budget", _budget(used))
    s.emit("round.start", {"open": kept}, round_no=1)

    states: dict[str, str] = {}
    notes: list[str] = []
    for t in order:
        fx_entry = fixes.get(t)
        s.emit("attempt.start", {"fact_family": family[t]}, round_no=1, task_id=t)
        if not fx_entry:
            notes.append(f"{t}: no fix on disk")
            s.emit("attempt.end", {"outcome": "not_run", "reasons": ["no fix on disk"], "state": "open"},
                   round_no=1, task_id=t)
            states[t] = "open"
            continue
        fx, fx_path = fx_entry
        rel_fix = str(fx_path.relative_to(root))
        written = git_first_commit(repo, rel_fix, rev)
        patch, control = _edits(fx.get("fix")), _edits(fx.get("control"))
        s.emit("fix.proposed", {
            "failure_class": fx.get("failure_class"), "patch": patch, "control": control,
            "context": EV.edit_context("", patch), "control_context": EV.edit_context("", control),
            "where": None, "bbox": None, "writer_model": fx.get("writer_model"),
            "writer_saw": "the failure class, the page's visible text, stripped failed traces and the catalog; "
                          "never the task prompt",
        }, ts=written["at"] if written else None, round_no=1, task_id=t)
        used["writer_calls"] += int(fx.get("attempts") or 1)
        s.emit("budget", _budget(used))

        probs = fx.get("checks") or {}
        fprobs, cprobs = list(probs.get("fix") or []), list(probs.get("control") or [])
        if fprobs or cprobs:
            # The fix pass keeps one problem list per patch, not per check: show it as one result.
            s.emit("check", {"gate": "fixpass", "label": "Fix pass's code checks", "status": "fail",
                             "group": "guardrails", "source": "bench/fixpass/checks.py",
                             "detail": "; ".join([f"fix: {p}" for p in fprobs] + [f"control: {p}" for p in cprobs])[:400],
                             "fix": "fail" if fprobs else "pass", "control": "fail" if cprobs else "pass"},
                   round_no=1, task_id=t)
        for gate, label in ([] if fprobs or cprobs else FIXPASS_CHECKS):
            on_fix = gate != "control"
            # The fix pass records problems as one list per patch; a problem is attributed to every check here.
            bad_fix, bad_ctl = (fprobs if on_fix else []), cprobs
            status = "fail" if (bad_fix or bad_ctl) else "pass"
            s.emit("check", {"gate": gate, "label": label, "status": status, "group": "guardrails",
                             "detail": "; ".join([f"fix: {p}" for p in bad_fix] + [f"control: {p}" for p in bad_ctl])[:400],
                             "fix": ("fail" if bad_fix else "pass") if on_fix else "n/a",
                             "control": "fail" if bad_ctl else "pass", "source": "bench/fixpass/checks.py"},
                   round_no=1, task_id=t)
        s.emit("check", {"gate": "loop_only", "label": "G1, G4, G5 (loop-only gates)", "status": "not_run",
                         "detail": NOT_RUN, "group": "guardrails"}, round_no=1, task_id=t)
        for gate, label in (("overlap", "No overlap with an accepted fix"), ("critic", "Critic (G6)"),
                            ("human", "Human guardrail (real models only)")):
            s.emit("check", {"gate": gate, "label": label, "status": "not_run", "detail": NOT_RUN},
                   round_no=1, task_id=t)
        if fprobs or cprobs or fx.get("accepted") is False:
            s.emit("attempt.end", {"outcome": "rejected", "reasons": ["fix pass checks"], "state": "open"},
                   round_no=1, task_id=t)
            states[t] = "open"
            continue

        rel_md = f"bench/results/fixpass-confirm-{_slug(t)}.md"
        md_path = results / f"fixpass-confirm-{_slug(t)}.md"
        md = md_path.read_text() if md_path.is_file() else ""
        plan = parse_plan(md)
        reg_commit = git_first_commit(repo, rel_md, rev) if md else None
        if reg_commit:
            plan = parse_plan(reg_commit["text"])
            if parse_plan(md) != plan:
                notes.append(f"{t}: the plan in the current write-up differs from the registered one; used the registered one")
        main, reg, m2 = (confirm_rows(t, p) for p in ("main", "regression", "model2"))
        all_rows = main + reg + m2
        first_run = min((r["ts"] for r in all_rows if r.get("ts")), default=None)
        before = bool(reg_commit and first_run and reg_commit["at"] < first_run)
        if md:
            s.emit("prereg", {
                "schema": "fixpass_prereg", "task_id": t, "store_url": url, "created_at": reg_commit and reg_commit["at"],
                "commit": reg_commit and reg_commit["commit"], "sha256": reg_commit and reg_commit["sha256"],
                "file": md_path.name, "before_first_run": before, "first_run_finished": first_run,
                "time_source": "git commit time of the first commit adding the write-up (not a trusted timestamp)",
                "n_per_arm": plan.get("n_per_arm"), "n_regression_per_arm": plan.get("n_regression_per_arm"),
                "n_model2_per_arm": plan.get("n_model2_per_arm"), "alphas": plan["alphas"],
            }, ts=reg_commit["at"] if reg_commit else None, round_no=1, task_id=t)
        if not all_rows:
            notes.append(f"{t}: confirm not run (no confirm rows on disk)")
            s.emit("attempt.end", {"outcome": "confirm_not_run", "reasons": [], "state": "open"}, round_no=1, task_id=t)
            states[t] = "open"
            continue

        sha_file = confirm_root / _slug(t) / "fix.sha256"
        bound = sha_file.read_text().split()[0] if sha_file.is_file() else None
        shas = {r.get("fix_sha256") for r in all_rows}
        bound_ok = bound is not None and shas == {bound}
        others = sorted({r.get("base_task") for r in reg}, key=str)
        n = plan.get("n_per_arm") or max(_count([r for r in main if r.get("arm") == "original"])[1], 1)
        s.emit("confirm.start", {
            "arms": ["original", "fix", "control"], "n_per_arm": n,
            "n_regression_per_arm": plan.get("n_regression_per_arm"), "n_model2_per_arm": plan.get("n_model2_per_arm"),
            "other_task_ids": others, "where": "copies of the page", "model2": plan.get("model2"),
            "planned_runs": n * 3 + (plan.get("n_regression_per_arm") or 0) * 2 * len(others)
            + (plan.get("n_model2_per_arm") or 0) * 2,
            "fix_sha256": bound, "rows_bound_to_fix": bound_ok,
        }, round_no=1, task_id=t)
        tagged = [(r, "main") for r in main] + [(r, "regression") for r in reg] + [(r, "model2") for r in m2]
        tagged.sort(key=lambda x: (x[0].get("ts") or "~", {"main": 0, "regression": 1, "model2": 2}[x[1]],
                                   x[0].get("repeat") or 0, EV.ARM_ORDER.get(x[0].get("arm"), 9)))
        for r, part in tagged:
            s.emit("confirm.run", {"part": part, "arm": r.get("arm"), "base_task": r.get("base_task"),
                                   "model": r.get("model"), "repeat": r.get("repeat"),
                                   "success": r.get("success") is True}, ts=r.get("ts"), round_no=1, task_id=t)
        live = _count([r for r in screen if r["task_id"] == t])
        d = decide(main, reg, m2, live, plan, prereg_ok=bool(before and bound_ok and reg_commit))
        result_path = results / f"fixpass-confirm-{_slug(t)}.json"
        result = json.loads(result_path.read_text()) if result_path.is_file() else None
        _cross_check(t, d, result)
        missing = [p for p, rows in (("regression", reg), ("second model", m2)) if not rows]
        if missing:
            notes.append(f"{t}: {', '.join(missing)} not run")
        s.emit("confirm.decision", d, round_no=1, task_id=t)
        state = "confirmed" if d["accepted"] else "not_confirmed"
        s.emit("attempt.end", {"outcome": "accepted" if d["accepted"] else "not_confirmed", "reasons": d["reasons"],
                               "state": state}, round_no=1, task_id=t)
        states[t] = state
        used["agent_runs"] += len(all_rows)
        s.emit("budget", _budget(used))

    s.emit("loop.stop", {"stop_reason": "end_of_record", "stop_detail": "", "states": states,
                         "accepted": [t for t, st in states.items() if st == "confirmed"], "human_check_waived": [],
                         "not_run": ["ship"] + [n_ for n_ in notes]})
    return s.events, {"url": url, "notes": notes}


def build(root: Path, store: str, name: str, title: str | None = None, dest: Path = BL.OUT,
          repo: Path = ROOT, rev: str | None = None) -> Path:
    if not BL.NAME_RE.match(name):
        raise ValueError(f"--name must be lowercase letters, digits and dashes: {name!r}")
    events, meta = events_for(root, store, repo=repo, rev=rev)
    tss = [e["ts"] for e in events if e.get("ts")]
    day = datetime.fromisoformat(tss[0]).strftime("%-d %b %Y") if tss else ""
    stop = events[-1]
    replay = {
        "schema": BL.SCHEMA, "name": name,
        "title": title or f"{store}, fix pass",
        "label": f"Real AI-shopper runs on {title.split(',')[0] if title else store}, {day}".strip(", "),
        "simulated": False, "source": "fixpass", "url": meta["url"],
        "started": tss[0] if tss else None, "finished": stop.get("ts"), "complete": True,
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "notes": meta["notes"],
        "events": BL.sanitize(events),
    }
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"{name}.json"
    path.write_text(json.dumps(replay, ensure_ascii=False, separators=(",", ":")) + "\n")
    BL.write_index(dest)
    return path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", type=Path, help="a fix-pass checkout with test_output/fixpass on disk")
    p.add_argument("--store", required=True, help="store slug, e.g. designforge-pro")
    p.add_argument("--name", required=True, help="replay name: lowercase letters, digits, dashes")
    p.add_argument("--title", help='title shown on the page, e.g. "DesignForge, fix pass"')
    p.add_argument("--rev", help="git rev holding the fix pass's commits (pre-registration times), read in this repo")
    p.add_argument("--repo", type=Path, default=ROOT, help="git repo to read --rev from (default: this repo)")
    p.add_argument("--dest", type=Path, default=BL.OUT)
    a = p.parse_args(argv)
    try:
        path = build(a.root, a.store, a.name, a.title, a.dest, a.repo, a.rev)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"wrote {path} (open #/loop/{a.name})")
    for n in json.loads(path.read_text()).get("notes") or []:
        print(f"note: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
