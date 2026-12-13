"""The loop: screen -> (per failing task) fix -> guardrails -> critic -> human guardrail -> confirm -> accept.

docs/rl-loop.md, "Revision after adversarial review":

- The screen (the fix pass's live-page screen) only picks candidates: the tasks it keeps as failing.
- Per round, every still-open task gets one fix from the fix pass's writer (which never sees the task prompt).
  The fix and its same-size control must pass the loop's code guardrails (loop/guardrails.py) and must not
  overlap an already accepted fix; the fix must pass the critic (G6) and the human-side guardrail (real models
  only). Only then does it get its one pre-registered confirm round, and it is ACCEPTED only if loop/accept.py
  says so (and the fix pass agrees).
- A task gets ONE confirm. A rejection before the confirm (guardrail, critic, human side, overlap) leaves the task
  open for the next round; a failed confirm closes it as not_confirmed.
- No target score. Stop when every failing task is confirmed fixed, nothing is failing, no task is left open,
  the rounds run out, or the budget runs out.
- Shipping (the fix pass's ship step: our own Whop store only) runs only with ship=True, after the loop.

trajectory.json is rewritten after every attempt, so a crash loses at most the attempt in flight.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

import hashlib
import sys
import threading
from contextlib import contextmanager

from loop import accept, budget as B, events as EV, guardrails, human_guard, prereg
from loop.engine import Engine, EngineUnavailable
from loop.history import (CONFIRM_ERROR, CONFIRMED, EXHAUSTED, NOT_CONFIRMED, OPEN, History, load_checkpoint,
                          save_checkpoint)

STOP_ALL_FIXED = "all_failing_tasks_confirmed_fixed"
STOP_NOTHING_FAILING = "nothing_failing"
STOP_NO_OPEN = "no_open_tasks"
STOP_MAX_ROUNDS = "max_rounds"
STOP_BUDGET = "budget"


@dataclass
class Config:
    url: str
    out_dir: Path
    max_rounds: int = 3
    screen_runs: int = 20
    screen_total: int | None = None  # when set, the screen makes exactly this many runs (all at once), not per task
    ship: bool = False
    ship_promote: bool = False  # whop.site only: promote the shipped build (live check, auto-rollback); default draft
    dry_run: bool = False
    resume: bool = False
    allow_unchecked_human: bool = False  # explicit, recorded waiver while no real-model scanner is wired in
    relaxed_guardrails: bool = False  # DEMO ONLY: guardrail-failing fixes continue, labelled, and never ship
    only_tasks: list = field(default_factory=list)  # pre-registered: fix only these tasks (others: regression)
    n_rule: str = "standard"  # bench/fixpass/nrule.py; "small-n" = small-n check for large planted effects
    parallel_attempts: bool = False  # run a round's attempts (and so their confirms) at the same time
    skip_confirm: bool = False  # auto-accept patches that pass checks (no shopper confirm runs)
    extra: dict = field(default_factory=dict)


class _Stop(Exception):
    def __init__(self, reason: str, detail: str = ""):
        super().__init__(reason)
        self.reason, self.detail = reason, detail



def evidence_run_count(evidence: dict | None) -> int:
    """Shopper runs the confirm actually made (raw rows of main + regression + second model)."""
    rows = (evidence or {}).get("rows") or {}
    return sum(len(rows.get(k) or []) for k in ("main", "regression", "model2"))


def scan_sha256(scan: dict | None) -> str | None:
    return hashlib.sha256(prereg.canonical(scan)).hexdigest() if scan else None


WAIVER_WARNING = ("WARNING: --allow-unchecked-human is on. Fixes can be accepted WITHOUT the human guardrail "
                  "(no real-model check that attention on the key information and buy button did not drop). "
                  "Every such fix is marked 'human check waived' in trajectory.json and the summary.")


class Loop:
    def __init__(self, cfg: Config, engine: Engine, critic, scanner=None, budget: B.Budget | None = None,
                 emitter=None, site_client=None, site_log=None):
        self.cfg, self.engine, self.critic = cfg, engine, critic
        # whop.site shipping (loop/site_ship.py): a WhopSite client and ships log (defaults: the real ones;
        # tests inject the in-memory Whop). A dry run ships to a whop.site only with an injected client.
        self.site_client, self.site_log = site_client, site_log
        self.catalog: dict | None = None
        self.scanner = scanner or human_guard.NullScanner()
        self.budget = budget or B.Budget(usd_limit=0.0)
        self.emitter = emitter  # optional LoopEmitter for live streaming
        self.history = History()
        self.path = Path(cfg.out_dir) / "trajectory.json"
        self.stop_reason: str | None = None
        self.stop_detail = ""
        self.screen_rows_charged = 0
        self.baseline_scan: dict | None = None
        self.shipped: list[dict] = []
        self.by_id: dict[str, dict] = {}
        self._lock = threading.Lock()  # one attempt mutates history/events at a time (see _unlocked)
        self.events = EV.EventLog(cfg.out_dir)  # display only: OUT/events.jsonl for the viewer and replays

    # --- events (additive: a view of each step, never read back by the loop) --------------------------------
    def _emit(self, type_: str, payload: dict | None = None, round_no: int | None = None,
              task_id: str | None = None) -> None:
        try:
            self.events.emit(type_, payload, round_no=round_no, task_id=task_id)
        except Exception as e:  # noqa: BLE001 - the stream must never change what the loop does
            print(f"warning: loop event {type_} not written: {type(e).__name__}: {e}", file=sys.stderr)

    def _emit_check(self, rec: dict, gate: str, label: str, status: str, detail: str = "", **extra) -> None:
        self._emit("check", {"gate": gate, "label": label, "status": status, "detail": (detail or "")[:400],
                             **extra}, rec.get("round"), rec.get("task_id"))

    def _seeded_info(self) -> dict | None:
        """A seeded copy (loop/seeded): what was planted, for the trajectory and the replay. None for a real page."""
        from loop import seeded  # noqa: PLC0415

        s = seeded.lookup(self.cfg.url)
        if s is None:
            return None
        return {"id": s["id"], "label": s["label"], "base_url": s["base_url"], "disclosure": s["disclosure"],
                "planted": [{k: p[k] for k in ("id", "what", "why_realistic", "kind", "breaks_tasks")}
                            for p in s["planted"]]}

    def _screen_where(self) -> str:
        return "seeded copy A (static, on Modal)" if self._seeded_info() else "live page"

    # --- checkpoint ------------------------------------------------------------------------------------
    def checkpoint(self, status: str = "running") -> Path:
        cfg = {k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(self.cfg).items()}
        path = save_checkpoint(self.path, {
            "url": self.cfg.url, "status": status, "stop_reason": self.stop_reason, "stop_detail": self.stop_detail,
            "config": cfg, "budget": self.budget.to_dict(), "screen_rows_charged": self.screen_rows_charged,
            "history": self.history.to_dict(), "combined_patch": self.history.combined_patch(),
            "shipped": self.shipped,
            "human_check_waived": [a["task_id"] for a in self.history.accepted if a.get("human_check") == "waived"],
            "human_score": {"value": None, "note": "#55 hook (loop/human_guard.human_score_hook): not used yet"},
            "human_scanner": {"type": type(self.scanner).__name__, "scans": getattr(self.scanner, "records", None)},
        })
        self._emit("budget", self.budget.to_dict())
        if self.emitter:
            self.emitter.on_checkpoint({"status": status, "budget": self.budget.to_dict()})
        return path

    def _restore(self) -> None:
        d = load_checkpoint(self.path)
        if not d:
            return
        if d.get("url") != self.cfg.url:
            raise ValueError(f"{self.path} is a trajectory for {d.get('url')!r}, not {self.cfg.url!r}")
        self.history = History.from_dict(d.get("history") or {})
        for v in self.history.tasks.values():  # finish an interrupted confirm (same fix, same pre-registration)
            if v["state"] == CONFIRM_ERROR and v.get("confirm_started"):
                v["state"] = OPEN
        self.budget.restore(d.get("budget") or {})
        self.screen_rows_charged = int(d.get("screen_rows_charged") or 0)
        self.shipped = d.get("shipped") or []

    # --- main --------------------------------------------------------------------------------------------
    def run(self) -> dict:
        if self.cfg.allow_unchecked_human:
            print(WAIVER_WARNING, file=sys.stderr)
        if self.cfg.resume:
            self._restore()
        self._emit("loop.start", {
            "url": self.cfg.url, "dry_run": self.cfg.dry_run, "simulated": self.cfg.dry_run, "resume": self.cfg.resume,
            "ship": self.cfg.ship, "max_rounds": self.cfg.max_rounds, "screen_runs": self.cfg.screen_runs, "screen_total": self.cfg.screen_total,
            "allow_unchecked_human": self.cfg.allow_unchecked_human,
            "where": {"screen": self._screen_where(), "confirm": "copies of the page (original, fix, same-size control)"},
            "seeded": self._seeded_info(),
            "budget": self.budget.to_dict()})
        try:
            self._run()
        except _Stop as s:
            self.stop_reason, self.stop_detail = s.reason, s.detail
        for tid in self.history.open_tasks():  # rounds or budget ran out with these still open
            if self.stop_reason == STOP_MAX_ROUNDS:
                self.history.set_state(tid, EXHAUSTED)
        if self.cfg.ship and self.history.accepted:
            if self.cfg.skip_confirm:  # never ship a fix no shopper run has confirmed
                print("  ship refused: --skip-confirm accepts unconfirmed fixes", file=sys.stderr)
            elif self.cfg.relaxed_guardrails or any(a.get("guardrails") == "overridden" for a in self.history.accepted):
                print("  ship refused: a fix that failed the loop guardrails never ships", file=sys.stderr)
            else:
                self._ship()
        self.checkpoint("stopped")
        self._emit("loop.stop", {"stop_reason": self.stop_reason, "stop_detail": self.stop_detail,
                                 "states": {t: v["state"] for t, v in self.history.tasks.items()},
                                 "accepted": [a["task_id"] for a in self.history.accepted],
                                 "human_check_waived": [a["task_id"] for a in self.history.accepted
                                                        if a.get("human_check") == "waived"]})
        if self.emitter:
            self.emitter.on_stop(self.stop_reason or "unknown", self.stop_detail)
        return load_checkpoint(self.path)

    def _parallel_collect(self, url: str, tasks: list[dict], patches: list[dict]) -> tuple:
        """Phase 1: Run human scan + agent screen in parallel. Returns (scan_result, screened)."""
        from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

        if self.emitter:
            self.emitter.on_human_scan_start()

        self._emit("screen.start", {"runs_per_task": self.cfg.screen_runs, "total_runs": self.cfg.screen_total,
                                    "task_ids": [t["task_id"] for t in tasks],
                                    "where": self._screen_where()})

        with ThreadPoolExecutor(max_workers=2) as pool:
            scan_fut = pool.submit(self.scanner.scan, url, patches)
            kw = {"total": self.cfg.screen_total} if self.cfg.screen_total else {}
            screen_fut = pool.submit(self.engine.screen, url, tasks, runs=self.cfg.screen_runs, **kw)

        scan_result = scan_fut.result()
        screened = screen_fut.result()

        if self.emitter:
            self.emitter.on_human_scan_done(scan_result)

        return scan_result, screened

    def _run(self) -> None:
        import os  # noqa: PLC0415

        os.environ["FIXPASS_N_RULE"] = self.cfg.n_rule  # the fix pass and accept.py read the same rule
        url = self.cfg.url
        tasks = self.engine.generate_tasks(url)
        by_id = self.by_id = {t["task_id"]: t for t in tasks}
        self._emit("tasks", {"tasks": [{"task_id": t["task_id"], "fact_family": t.get("fact_family")}
                                       for t in tasks]})
        need = self.cfg.screen_total or len(tasks) * self.cfg.screen_runs
        ok, why = self.budget.can_afford(agent_runs=max(0, need - self.screen_rows_charged))
        if not ok:
            raise _Stop(STOP_BUDGET, f"before the screen: {why}")

        # Phase 1: parallel human scan + agent screen
        scan_result, screened = self._parallel_collect(url, tasks, self.history.combined_patch())

        rows = screened.get("rows") or []
        for r in rows:  # the batch has returned: every run below already happened
            if isinstance(r, dict):
                self._emit("screen.run", EV.run_row(r), task_id=r.get("task_id"))
        for s in screened.get("tasks") or []:
            self._emit("screen.task", EV.screen_task(s), task_id=s.get("task_id"))
        self._emit("screen.done", {"kept": [s.get("task_id") for s in screened.get("tasks") or [] if s.get("kept")]})
        self.budget.charge(agent_runs=max(0, len(rows) - self.screen_rows_charged))
        self.screen_rows_charged = max(self.screen_rows_charged, len(rows))

        for s in screened.get("tasks") or []:
            if self.cfg.only_tasks and s.get("task_id") not in self.cfg.only_tasks:
                continue  # pre-registered scope: only the tasks the planted problems target are fixed
            if (s.get("kept") or self.cfg.only_tasks) and s.get("task_id") in by_id:
                summary = {k: s.get(k) for k in ("runs", "failures", "failure_rate", "ci95", "failure_classes")}
                self.history.add_task(s["task_id"], summary, by_id[s["task_id"]].get("fact_family"))
        if self.emitter:
            self.emitter.on_screen(self.history.tasks, rows)
        self.checkpoint()
        if not self.history.tasks:
            raise _Stop(STOP_NOTHING_FAILING)

        catalog = self.catalog = self.engine.catalog(url)
        page_files = self.engine.page_files(url)
        page_html = page_files["index.html"].decode("utf-8", "replace")
        page_text = guardrails.visible_text(page_html)

        # Round r = every open task's r-th fix attempt. Counted per task from the history, so a resumed run
        # continues where it stopped instead of granting fresh rounds.
        last_round = None
        while True:
            # A task with an interrupted confirm (resume) is finished first, whatever its attempt count; a confirm
            # error in this run closes the task (CONFIRM_ERROR), so this cannot loop.
            tk = self.history.tasks
            todo = [t for t in self.history.open_tasks()
                    if tk[t]["attempts"] < self.cfg.max_rounds or tk[t].get("confirm_started")]
            if not todo:
                break
            round_no = min(tk[t]["attempts"] for t in todo) + 1
            if round_no != last_round:
                self._emit("round.start", {"open": todo}, round_no)
                if self.emitter:
                    self.emitter.on_round(round_no)
                last_round = round_no
            def one(tid: str) -> None:
                with self._lock:  # released only while a fix is written or a confirm runs (_unlocked)
                    n_before = len([a for a in self.history.attempts if a.get("task_id") == tid])
                    self._emit("attempt.start", {"fact_family": by_id[tid].get("fact_family")}, round_no, tid)
                    try:
                        self._attempt(round_no, by_id[tid], tasks, rows, catalog, page_files, page_text)
                    finally:
                        mine = [a for a in self.history.attempts if a.get("task_id") == tid]
                        if len(mine) > n_before:
                            a = mine[-1]
                            self._emit("attempt.end", {"outcome": a.get("outcome"), "reasons": a.get("reasons"),
                                                       "state": tk[tid]["state"]}, round_no, tid)
                    self.checkpoint()

            due = [t for t in todo if tk[t]["attempts"] + 1 == round_no or tk[t].get("confirm_started")]
            if self.cfg.parallel_attempts and len(due) > 1:
                from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

                with ThreadPoolExecutor(max_workers=len(due)) as pool:
                    futs = [pool.submit(one, t) for t in due]
                    errs = [f.exception() for f in futs if f.exception() is not None]
                if errs:
                    raise errs[0]
            else:
                for tid in due:
                    one(tid)
        states = [v["state"] for v in self.history.tasks.values()]
        if all(s == CONFIRMED for s in states):
            raise _Stop(STOP_ALL_FIXED)
        if not self.history.open_tasks():
            raise _Stop(STOP_NO_OPEN)
        raise _Stop(STOP_MAX_ROUNDS)

    @contextmanager
    def _unlocked(self):
        """Let other attempts run while this one waits on the network (fix writer, confirm runs)."""
        self._lock.release()
        try:
            yield
        finally:
            self._lock.acquire()

    # --- one attempt -------------------------------------------------------------------------------------
    def _attempt(self, round_no: int, task: dict, tasks: list[dict], rows: list[dict], catalog: dict,
                 page_files: dict[str, bytes], page_text: str) -> dict:
        tid = task["task_id"]
        rec: dict = {"round": round_no, "task_id": tid, "fix": None, "guardrails": None, "conflicts": None,
                     "critic": None, "human": None, "confirm": None, "decision": None, "outcome": None,
                     "reasons": []}

        def done(outcome: str, reasons: list[str]) -> dict:
            rec["outcome"], rec["reasons"] = outcome, reasons
            return self.history.record(rec)

        others = [t for t in tasks if t["task_id"] != tid]
        rate = (self.history.tasks[tid].get("screen") or {}).get("failure_rate")
        confirm_cost = B.confirm_runs(accept.required_n(rate), len(others))
        scans = 2 if getattr(self.scanner, "gpu", False) else 0
        ok, why = self.budget.can_afford(agent_runs=confirm_cost, scans=scans)
        if not ok:  # do not start an attempt whose confirm and scans could not be paid for
            done("stopped_budget", [why])
            raise _Stop(STOP_BUDGET, why)

        started = self.history.tasks[tid].get("confirm_started")
        if started:  # resumed after a crash mid-confirm: finish THAT pre-registered confirm, never a new fix
            fx = {"patch": started["patch"], "control": started["control"]}
            rec["fix"] = {**fx, "resumed_confirm": True}
            human_waived = bool(started.get("human_waived"))
        else:
            prior = self.engine.prior_confirm(task)
            if prior:  # always on: never re-fix a task whose pre-registered confirm already ran
                self.history.set_state(tid, NOT_CONFIRMED)
                return done("not_confirmed", [f"a pre-registered confirm already exists for this task ({prior}); "
                                              "one confirm per task"])
            try:
                fx = self._fix_and_checks(rec, task, rows, catalog, page_files, page_text)
            except _Stop as s:
                done("stopped_budget", [s.detail])
                raise
            if fx is None:
                return self.history.record(rec)
            human_waived = bool((rec.get("human") or {}).get("waived"))

            # skip_confirm: apply the patch WITHOUT shopper confirm runs. Its own outcome, "unconfirmed"
            # ("not tested"), so nothing downstream can mistake it for a confirmed accept.
            if self.cfg.skip_confirm:
                patch = fx.get("patch") or []
                self.history.accept(tid, round_no, patch,
                                    human_check="waived" if human_waived else "pass", confirmed=False,
                                    guardrails="overridden" if rec.get("guardrails_overridden") else "pass")
                if self.emitter:
                    self.emitter.on_accept(rec)
                return done("unconfirmed", ["not tested: confirm skipped (--skip-confirm)"]
                            + (["human check waived"] if human_waived else []))
            evidence_dir = self.engine.evidence_dir(task)
            # The loop's own pre-registration, hashed into trajectory.json BEFORE the confirm starts. A resume
            # finishes this confirm with this fix and this plan; accept.evaluate checks the evidence against it.
            scr = self.history.tasks[tid].get("screen") or {}
            plan = prereg.write(
                Path(self.cfg.out_dir), task_id=tid, store_url=self.cfg.url, patch=fx["patch"],
                control=fx["control"], n_per_arm=accept.required_n(rate), n_regression_per_arm=accept.n_regression(),
                n_model2_per_arm=accept.n_model2(), other_task_ids=[t["task_id"] for t in others],
                live=[int(scr.get("failures") or 0), int(scr.get("runs") or 0)], alphas=accept.ALPHAS,
                evidence_dir=evidence_dir, evidence_dir_absent=not Path(evidence_dir).exists())
            self.history.tasks[tid]["prereg"] = {"path": plan["path"], "sha256": plan["sha256"]}
            self._emit("prereg", {**plan["plan"], "sha256": plan["sha256"], "file": Path(plan["path"]).name},
                       round_no, tid)
            self.history.tasks[tid]["confirm_started"] = {"round": round_no, "patch": fx["patch"],
                                                          "control": fx["control"], "human_waived": human_waived}
            self.checkpoint()

        pr = self.history.tasks[tid].get("prereg") or {}
        if started:  # the pre-registration was written before the crash; show it again before the runs
            self._emit("prereg", {**(prereg.load_verified(pr) or {}), "sha256": pr.get("sha256"), "resumed": True},
                       round_no, tid)
        self._emit("confirm.start", {
            "arms": list(accept.ARMS), "n_per_arm": accept.required_n(rate),
            "n_regression_per_arm": accept.n_regression(), "n_model2_per_arm": accept.n_model2(),
            "other_task_ids": [t["task_id"] for t in others], "planned_runs": confirm_cost,
            "where": "copies of the page", "prereg_sha256": pr.get("sha256")}, round_no, tid)
        try:
            with self._unlocked():
                res = self.engine.confirm(task, fx, rows, others)
        except EngineUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - one task's failure must not lose the run
            # Not retried in this run (no second experiment); --resume finishes this same confirm.
            self.history.set_state(tid, CONFIRM_ERROR)
            return done("error", [f"confirm failed: {type(e).__name__}: {str(e)[:200]}; "
                                  "rerun with --resume to finish the same pre-registered confirm"])
        try:
            evidence = self.engine.confirm_evidence(task)
        except EngineUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - no evidence, no accept
            evidence = None
            rec["evidence_error"] = f"{type(e).__name__}: {str(e)[:200]}"
        ev_rows = ((evidence or {}).get("rows") or {}) if isinstance(evidence, dict) else {}
        ev_rows = ev_rows if isinstance(ev_rows, dict) else {}
        for part in ("main", "regression", "model2"):  # the confirm has returned: these runs already happened
            for r in EV.interleave([x for x in (ev_rows.get(part) or []) if isinstance(x, dict)]):
                self._emit("confirm.run", {"part": part, **EV.run_row(r)}, round_no, tid)
        self.budget.charge(agent_runs=evidence_run_count(evidence) or confirm_cost)
        self.history.tasks[tid].pop("confirm_started", None)
        # The fix pass's own counts and p-values are not used; the decision's counts come from the raw rows.
        rec["confirm"] = {k: v for k, v in (res or {}).items() if k in ("accepted", "results_file", "checks")}
        if self.emitter:
            self.emitter.on_confirm(rec)
        decision = accept.evaluate(self.history.tasks[tid].get("prereg"), evidence, task_id=tid, patch=fx["patch"],
                                   control=fx["control"], engine_accepted=(res or {}).get("accepted") is True)
        rec["decision"] = decision
        rec["prereg"] = self.history.tasks[tid].get("prereg")
        self._emit("confirm.decision", {
            **{k: decision.get(k) for k in ("accepted", "checks", "reasons", "engine_accepted", "required_n", "counts",
                                            "evidence_sha256")},
            "alphas": accept.ALPHAS,
            "models": {p: sorted({str(r.get("model")) for r in ev_rows.get(p) or [] if isinstance(r, dict)})
                       for p in ("main", "model2")}}, round_no, tid)
        overlap = self.history.conflicts(fx["patch"]) if decision["accepted"] else []
        if overlap:  # parallel round: another task's overlapping fix was accepted first; each was confirmed alone
            self.history.set_state(tid, NOT_CONFIRMED)
            return done("not_confirmed", ["confirmed alone, but " + "; ".join(overlap)
                                          + " (accepted first in this parallel round)"])
        if decision["accepted"]:
            overridden = bool(rec.get("guardrails_overridden"))
            self.history.accept(tid, round_no, fx["patch"], human_check="waived" if human_waived else "pass",
                                guardrails="overridden" if overridden else "pass")
            if self.emitter:
                self.emitter.on_accept(rec)
            if overridden:  # its own outcome: confirmed by shoppers, but it FAILED the hard-rule guardrails
                return done("accepted_guardrails_overridden",
                            ["FAILED loop guardrails (--relaxed-guardrails demo override); never ships"]
                            + (["human check waived"] if human_waived else []))
            return done("accepted", ["human check waived"] if human_waived else [])
        self.history.set_state(tid, NOT_CONFIRMED)
        if self.emitter:
            self.emitter.on_accept(rec)
        return done("not_confirmed", decision["reasons"])

    def _fix_and_checks(self, rec: dict, task: dict, rows: list[dict], catalog: dict,
                        page_files: dict[str, bytes], page_text: str) -> dict | None:
        """Write one fix and run every check that comes before the confirm. Returns the fix, or None after
        setting rec["outcome"] and rec["reasons"] on a rejection (the task stays open for the next round)."""

        def reject(outcome: str, reasons: list[str]) -> None:
            rec["outcome"], rec["reasons"] = outcome, reasons

        try:
            with self._unlocked():
                fx = self.engine.write_fix(task, rows)
        except EngineUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - e.g. the writer's prompt-leak guard; the task stays open
            self.budget.charge(writer_calls=1)
            self._emit_check(rec, "writer", "Fix writer", "fail", f"{type(e).__name__}: {str(e)[:200]}")
            return reject("error", [f"write_fix failed: {type(e).__name__}: {str(e)[:200]}"])
        self.budget.charge(writer_calls=1)
        patch, control = fx.get("patch") or [], fx.get("control") or []
        rec["fix"] = {"patch": patch, "control": control, "failure_class": fx.get("failure_class"),
                      "fixpass_checks": fx.get("checks"), "fixpass_accepted": fx.get("accepted")}
        self._emit("fix.proposed", {
            "failure_class": fx.get("failure_class"), "patch": patch, "control": control,
            "context": EV.edit_context(page_text, patch if isinstance(patch, list) else []),
            "control_context": EV.edit_context(page_text, control if isinstance(control, list) else []),
            "where": fx.get("where") if isinstance(fx.get("where"), dict) else None,
            "bbox": fx.get("bbox")}, rec["round"], rec["task_id"])
        fp_ok = fx.get("accepted") is True
        if not fp_ok and self.cfg.relaxed_guardrails:
            self._emit_check(rec, "fixpass", "Fix pass's own checks", "warn",
                             "fix pass checks failed but relaxed_guardrails is on; continuing")
        else:
            self._emit_check(rec, "fixpass", "Fix pass's own checks", "pass" if fp_ok else "fail",
                             "" if fp_ok else "the fix pass's own code checks rejected the patch")
        if self.emitter:
            self.emitter.on_fix(rec)
        if fx.get("accepted") is not True and not self.cfg.relaxed_guardrails:
            return reject("rejected", ["the fix pass's own code checks rejected the patch"])

        page_html = page_files["index.html"].decode("utf-8", "replace")
        g_fix = guardrails.check_patch(patch, catalog=catalog, page_html=page_html, page_files=page_files)
        g_ctrl = guardrails.check_patch(control, catalog=catalog, page_html=page_html, page_files=page_files)
        rec["guardrails"] = {"fix": g_fix, "control": g_ctrl}
        if self.emitter:
            self.emitter.on_guardrails(rec)
        blocking = [f"fix: {p}" for p in g_fix["blocking"]] + [f"control: {p}" for p in g_ctrl["blocking"]]
        self._emit_gates(rec, patch, control, catalog, page_html, page_files, blocking)
        if blocking and not self.cfg.relaxed_guardrails:
            return reject("rejected", blocking)
        elif blocking:  # demo-only override: recorded, labelled, never shipped (see _ship and the CLI)
            rec["guardrails_overridden"] = blocking
            self._emit_check(rec, "guardrails", "Loop guardrails", "warn",
                             f"guardrails failed but relaxed: {'; '.join(blocking)[:200]}")

        rec["conflicts"] = self.history.conflicts(patch)
        self._emit_check(rec, "overlap", "No overlap with an accepted fix", "fail" if rec["conflicts"] else "pass",
                         "; ".join(rec["conflicts"]))
        if rec["conflicts"]:
            return reject("rejected", rec["conflicts"])

        verdict = self.critic.review(page_text, patch)
        self.budget.charge(critic_calls=1)
        rec["critic"] = verdict
        ok = verdict.get("veto") is False
        self._emit_check(rec, "critic", "Critic (G6)", "pass" if ok else "fail",
                         "; ".join(verdict.get("reasons") or []) or ("no concerns" if ok else "(no reason)"),
                         model=verdict.get("model"), quality=verdict.get("quality"),
                         flags={k: verdict.get(k) for k in ("confusing", "agent_targeted", "misleading")})
        if self.emitter:
            self.emitter.on_critic(rec)
        if verdict.get("veto") is not False:
            return reject("rejected", ["critic veto: " + "; ".join(verdict.get("reasons") or ["(no reason)"])])

        rec["human"] = self._human_check(patch)
        if self.emitter:
            self.emitter.on_human(rec)
        status = rec["human"]["status"]
        hx = {"layers_used": rec["human"].get("layers_used"), "warnings": rec["human"].get("warnings", [])}
        label = "Human guardrail (real models only)"
        if status == "violation":
            self._emit_check(rec, "human", label, "fail", "; ".join(rec["human"]["violations"]), **hx)
            return reject("rejected", rec["human"]["violations"])
        if status != "pass":
            if not self.cfg.allow_unchecked_human:
                self._emit_check(rec, "human", label, "unchecked",
                                 "no real-model scan of the key information and buy button: blocked", **hx)
                return reject("rejected", ["human guardrail unchecked (no real-model scan of the key information "
                                           "and buy button); blocked unless --allow-unchecked-human"]
                              + rec["human"].get("warnings", []))
            rec["human"]["waived"] = "human check waived (--allow-unchecked-human)"
            self._emit_check(rec, "human", label, "waived",
                             "not checked by a real model; waived with --allow-unchecked-human", **hx)
            print(f"WARNING: human check waived for {task['task_id']}", file=sys.stderr)
        else:
            self._emit_check(rec, "human", label, "pass",
                             "predicted attention on the edited text and the buy button did not drop", **hx)
        return fx

    def _emit_gates(self, rec: dict, patch, control, catalog, page_html, page_files, blocking: list[str]) -> None:
        """One 'check' event per code guardrail (display only: the decision above is check_patch's)."""
        try:
            evs = EV.gate_events(EV.gate_results(patch, catalog=catalog, page_html=page_html, page_files=page_files),
                                 EV.gate_results(control, catalog=catalog, page_html=page_html,
                                                 page_files=page_files))
        except Exception as e:  # noqa: BLE001 - display only
            evs = [{"gate": "guardrails", "label": "Code guardrails", "status": "fail" if blocking else "pass",
                    "detail": "; ".join(blocking) or f"(per-gate breakdown unavailable: {type(e).__name__})"}]
        if blocking and not any(e["status"] == "fail" for e in evs):  # never show a pass the loop did not give
            evs.append({"gate": "guardrails", "label": "Code guardrails", "status": "fail", "detail": "; ".join(blocking)})
        for e in evs:
            self._emit_check(rec, **e)

    def _human_check(self, patch: list[dict]) -> dict:
        gpu = getattr(self.scanner, "gpu", False)
        if gpu:
            ok, why = self.budget.can_afford(scans=1 + (self.baseline_scan is None))
            if not ok:
                raise _Stop(STOP_BUDGET, f"before the human scan: {why}")
        # A scanner that counts the GPU scans it actually starts (gpu_calls: loop.modal_scanner) is charged by that
        # count, failed scans included and cache hits excluded; otherwise one scan per result.
        counted = getattr(self.scanner, "gpu_calls", None)

        def charge(result) -> None:
            if gpu and counted is None and result is not None:
                self.budget.charge(scans=1)

        if self.baseline_scan is None:
            self.baseline_scan = self.scanner.scan(self.cfg.url, [])
            charge(self.baseline_scan)
        after = self.scanner.scan(self.cfg.url, patch)
        charge(after)
        if gpu and counted is not None:
            self.budget.charge(scans=max(0, int(self.scanner.gpu_calls) - int(counted)))
        result = human_guard.check(self.baseline_scan, after, patch)
        result["scan_sha256"] = {"before": scan_sha256(self.baseline_scan), "after": scan_sha256(after)}
        # Pass TRIBE timeseries through for the viz brain model (only from real scans)
        ts = ((after or {}).get("brain") or {}).get("timeseries") if human_guard._tribe_ok(after or {}) else None
        if ts and isinstance(ts, dict) and ts.get("timestamps"):
            result["tribe_timeseries"] = {k: list(ts[k]) for k in ("attention", "engagement", "reward", "decision", "timestamps") if k in ts}
        return result

    # --- ship --------------------------------------------------------------------------------------------
    def _ship_site(self) -> None:
        """whop.site: ship every accepted fix as ONE build of the site's code (loop/site_ship.py). A DRAFT unless
        ship_promote; the owner's patch goes to OUT/site_patch.json + site_patch.diff."""
        from loop import site_ship  # noqa: PLC0415

        tids = [a["task_id"] for a in self.history.accepted]
        if any(s.get("kind") == "whopsite" and s.get("task_ids") == tids and (s.get("result") or {}).get("draft_build_id")
               for s in self.shipped):
            return  # resumed: this exact set of fixes already has its build
        combined = self.history.combined_patch()
        self._emit("ship.start", {"target": "whopsite", "patch": combined, "task_ids": tids,
                                  "promote": self.cfg.ship_promote, "simulated": self.cfg.dry_run})
        try:
            catalog = self.catalog if self.catalog is not None else self.engine.catalog(self.cfg.url)
            res = site_ship.ship(self.cfg.url, site_ship.fixes_from_history(self.history), catalog=catalog,
                                 out_dir=Path(self.cfg.out_dir), promote=self.cfg.ship_promote,
                                 client=self.site_client, log_path=self.site_log)
            rec = {"kind": "whopsite", "task_ids": tids, "result": res}
        except EngineUnavailable:
            raise
        except Exception as e:  # noqa: BLE001 - recorded; the confirmed fixes stay accepted
            rec = {"kind": "whopsite", "task_ids": tids, "error": f"{type(e).__name__}: {str(e)[:200]}"}
        self.shipped.append(rec)
        self._emit("ship.result", {**site_ship.result_event(rec, Path(self.cfg.out_dir)), "simulated": self.cfg.dry_run})
        self.checkpoint()

    def _ship(self) -> None:
        """Opt-in (ship=True). A live *.whop.site store: the fixes ship into the site's code as a draft build
        (``_ship_site``). Anything else: the fix pass's ship step (our own Whop store only; it refuses anything
        else) for each accepted fix not shipped yet."""
        from loop import site_ship  # noqa: PLC0415

        if site_ship.applies(self.cfg.url) and (not self.cfg.dry_run or self.site_client is not None):
            return self._ship_site()
        done = {s["task_id"] for s in self.shipped if "result" in s}
        for acc in list(self.history.accepted):
            tid = acc["task_id"]
            if tid in done or tid not in self.by_id:
                continue
            fx = next((a["fix"] for a in reversed(self.history.attempts)
                       if a["task_id"] == tid and a["outcome"] == "accepted"), None) or {}
            fix = {"patch": fx.get("patch", acc["patch"]), "control": fx.get("control", [])}
            self._emit("ship.start", {"patch": fix["patch"], "simulated": self.cfg.dry_run}, task_id=tid)
            try:
                self.shipped.append({"task_id": tid, "result": self.engine.ship(self.by_id[tid], fix)})
            except EngineUnavailable:
                raise
            except Exception as e:  # noqa: BLE001 - recorded; the confirmed fix stays accepted
                self.shipped.append({"task_id": tid, "error": f"{type(e).__name__}: {str(e)[:200]}"})
            self._emit("ship.result", {**self.shipped[-1], "simulated": self.cfg.dry_run}, task_id=tid)
            self.checkpoint()
