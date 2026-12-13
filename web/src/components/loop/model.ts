// The loop's event stream (loop/events.py) folded into what the viewer draws. Nothing here computes a result:
// counts, p-values and decisions are copied from the events; the only arithmetic is tallying runs that have
// already landed (the live failure rate while a confirm's runs are revealed).

export type LoopEventType =
  | "loop.start" | "tasks" | "screen.start" | "screen.run" | "screen.task" | "screen.done" | "round.start"
  | "attempt.start" | "fix.proposed" | "check" | "prereg" | "confirm.start" | "confirm.run" | "confirm.decision"
  | "attempt.end" | "budget" | "ship.start" | "ship.result" | "loop.stop";

export interface LoopEvent {
  seq: number;
  type: LoopEventType;
  ts: string;
  round: number | null;
  task_id: string | null;
  payload: Record<string, any>;
}

export interface Replay {
  schema: string;
  name: string;
  title: string;
  label: string;
  simulated: boolean;
  url: string;
  started: string;
  complete: boolean;
  events: LoopEvent[];
  /** Plain-language notes on how the run was set up (e.g. a small-n check), from web/build_loop.py. */
  notes?: string[];
}

export interface ReplayIndex {
  replays: { name: string; title: string; label: string; simulated: boolean; url: string; started: string; complete: boolean; events: number }[];
}

export type Stage = "screen" | "fix" | "checks" | "confirm" | "ship" | "done";
export const STAGES: { id: Stage; label: string }[] = [
  { id: "screen", label: "Screen" },
  { id: "fix", label: "Fix" },
  { id: "checks", label: "Checks" },
  { id: "confirm", label: "Confirm" },
  { id: "ship", label: "Ship" },
];

export interface Edit { find: string; replace: string }
export interface Ctx { prefix: string; find: string; replace: string; suffix: string; located: boolean }

export interface Check {
  gate: string;
  label: string;
  status: "pass" | "fail" | "warn" | "unchecked" | "waived" | "not_run";
  detail: string;
  fix?: string;
  control?: string;
  group?: string;
  model?: string;
  quality?: number | null;
}

export interface Arm { ok: number; fail: number; seq: boolean[] }
export type Arms = Record<string, Arm>;

export interface Attempt {
  round: number;
  task_id: string;
  fix: { failure_class: string | null; patch: Edit[]; control: Edit[]; context: Ctx[]; control_context: Ctx[];
         where: { asset?: string; bbox?: number[]; page_width?: number } | null; bbox: number[] | null } | null;
  checks: Check[];
  prereg: Record<string, any> | null;
  plan: Record<string, any> | null; // confirm.start
  main: Arms;
  regression: Record<string, Arms>;
  model2: Arms;
  model2Name: string | null;
  runsSeen: number;
  decision: Record<string, any> | null;
  end: { outcome: string; reasons: string[]; state: string } | null;
}

export interface ScreenTask { task_id: string; runs: number; failures: number; failure_rate: number; ci95: number[] | null; kept: boolean }

export interface View {
  start: Record<string, any> | null;
  simulated: boolean;
  tasks: { task_id: string; fact_family: string | null }[];
  screen: { runsPerTask: number; runs: Record<string, boolean[]>; summary: Record<string, ScreenTask>; done: boolean; kept: string[] };
  round: number;
  attempts: Attempt[];
  states: Record<string, string>;
  budget: Record<string, any> | null;
  ship: { task_id: string; result?: Record<string, any>; error?: string; started: boolean }[];
  stop: Record<string, any> | null;
  stage: Stage;
  last: LoopEvent | null;
}

const empty = (): View => ({
  start: null, simulated: false, tasks: [], screen: { runsPerTask: 0, runs: {}, summary: {}, done: false, kept: [] },
  round: 0, attempts: [], states: {}, budget: null, ship: [], stop: null, stage: "screen", last: null,
});

const tally = (arms: Arms, arm: string, ok: boolean) => {
  const a = (arms[arm] ??= { ok: 0, fail: 0, seq: [] });
  if (ok) a.ok += 1;
  else a.fail += 1;
  a.seq.push(ok);
};

/** Fold the first `n` events into the view. */
export function fold(events: LoopEvent[], n: number): View {
  const v = empty();
  const cur = () => v.attempts[v.attempts.length - 1];
  for (let i = 0; i < Math.min(n, events.length); i++) {
    const e = events[i];
    const p = e.payload ?? {};
    v.last = e;
    switch (e.type) {
      case "loop.start":
        v.start = p;
        v.simulated = !!(p.simulated ?? p.dry_run);
        if (p.budget) v.budget = p.budget;
        v.stage = "screen";
        break;
      case "tasks":
        v.tasks = p.tasks ?? [];
        break;
      case "screen.start":
        v.screen.runsPerTask = p.runs_per_task ?? 0;
        v.stage = "screen";
        break;
      case "screen.run": {
        const t = e.task_id ?? p.task_id;
        (v.screen.runs[t] ??= []).push(p.success === true);
        break;
      }
      case "screen.task":
        v.screen.summary[p.task_id] = p as ScreenTask;
        if (p.kept) v.states[p.task_id] = "open";
        break;
      case "screen.done":
        v.screen.done = true;
        v.screen.kept = p.kept ?? [];
        break;
      case "round.start":
        v.round = e.round ?? v.round;
        v.stage = "fix";
        break;
      case "attempt.start":
        v.attempts.push({ round: e.round ?? v.round, task_id: e.task_id ?? "", fix: null, checks: [], prereg: null,
          plan: null, main: {}, regression: {}, model2: {}, model2Name: null, runsSeen: 0, decision: null, end: null });
        v.stage = "fix";
        break;
      case "fix.proposed":
        if (cur()) cur().fix = p as Attempt["fix"];
        v.stage = "fix";
        break;
      case "check":
        if (cur()) cur().checks.push(p as Check);
        v.stage = "checks";
        break;
      case "prereg":
        if (cur()) cur().prereg = p;
        v.stage = "confirm";
        break;
      case "confirm.start":
        if (cur()) cur().plan = p;
        v.stage = "confirm";
        break;
      case "confirm.run": {
        const a = cur();
        if (!a) break;
        a.runsSeen += 1;
        const ok = p.success === true;
        if (p.part === "main") tally(a.main, p.arm, ok);
        else if (p.part === "regression") tally((a.regression[p.base_task] ??= {}), p.arm, ok);
        else if (p.part === "model2") {
          tally(a.model2, p.arm, ok);
          a.model2Name = p.model ?? a.model2Name;
        }
        v.stage = "confirm";
        break;
      }
      case "confirm.decision":
        if (cur()) cur().decision = p;
        v.stage = "confirm";
        break;
      case "attempt.end":
        if (cur()) cur().end = p as Attempt["end"];
        if (e.task_id) v.states[e.task_id] = p.state;
        break;
      case "budget":
        v.budget = p;
        break;
      case "ship.start":
        v.ship.push({ task_id: e.task_id ?? "", started: true });
        v.stage = "ship";
        break;
      case "ship.result": {
        const s = v.ship.find((x) => x.task_id === e.task_id && !x.result && !x.error);
        if (s) Object.assign(s, { result: p.result, error: p.error });
        v.stage = "ship";
        break;
      }
      case "loop.stop":
        v.stop = p;
        if (p.states) Object.assign(v.states, p.states);
        v.stage = "done";
        break;
    }
  }
  return v;
}

/* ---------- pacing: how long each event holds the screen in a replay at 1x (ms) ---------- */

const QUICK_GATES = new Set(["shape", "g1", "size", "g4", "markup", "agent_words", "visible", "facts", "style", "prices", "plan_facts", "control", "loop_only"]);

export function beat(e: LoopEvent): number {
  const p = e.payload ?? {};
  switch (e.type) {
    case "loop.start": return 1800;
    case "tasks": return 900;
    case "screen.start": return 1000;
    case "screen.run": return 70;
    case "screen.task": return 450;
    case "screen.done": return 2200;
    case "round.start": return 1300;
    case "attempt.start": return 700;
    case "fix.proposed": return 4200;
    case "check": {
      const slow = !QUICK_GATES.has(p.gate);
      const bad = p.status !== "pass" && p.status !== "not_run";
      return (slow ? 1500 : 380) + (bad ? 2200 : 0);
    }
    case "prereg": return 2600;
    case "confirm.start": return 1000;
    case "confirm.run": return p.part === "main" ? 45 : 22;
    case "confirm.decision": return 6000;
    case "attempt.end": return p.outcome === "accepted" || p.outcome === "not_confirmed" ? 1200 : 2600;
    case "budget": return 0;
    case "ship.start": return 1400;
    case "ship.result": return 4500;
    case "loop.stop": return 3000;
    default: return 300;
  }
}

/** Start time (ms at 1x) of each event, and the total. */
export function timeline(events: LoopEvent[]): { at: number[]; total: number } {
  const at: number[] = [];
  let t = 0;
  for (const e of events) {
    at.push(t);
    t += beat(e);
  }
  return { at, total: t };
}

/** Number of events whose start time is <= t. */
export function countAt(at: number[], t: number): number {
  let lo = 0;
  let hi = at.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (at[mid] <= t) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/* ---------- words ---------- */

export const fmtPct = (x: number | null | undefined, digits = 0) =>
  x == null || !Number.isFinite(x) ? "–" : `${(x * 100).toFixed(digits)}%`;

export const fmtP = (p: number | null | undefined) =>
  p == null ? "–" : p < 0.0001 ? "< 0.0001" : p < 0.001 ? p.toFixed(4) : p.toFixed(3);

export const rate = (a?: Arm) => (a && a.ok + a.fail ? a.fail / (a.ok + a.fail) : null);

export const STATE_LABEL: Record<string, string> = {
  open: "open",
  confirmed: "fix confirmed",
  not_confirmed: "not confirmed",
  exhausted: "no fix passed",
  rolled_back: "rolled back",
  confirm_error: "confirm error",
  unconfirmed: "not tested",
};

export const OUTCOME_LABEL: Record<string, string> = {
  accepted: "accepted",
  unconfirmed: "not tested (confirm skipped)",
  accepted_guardrails_overridden: "failed guardrails (demo override)",
  rejected: "rejected before confirm",
  not_confirmed: "rejected by confirm",
  error: "error",
  stopped_budget: "stopped: budget",
  confirm_not_run: "confirm not run yet",
  not_run: "not run",
};

export const STOP_LABEL: Record<string, string> = {
  all_failing_tasks_confirmed_fixed: "every failing task has a confirmed fix",
  nothing_failing: "nothing was failing",
  no_open_tasks: "no task left open",
  max_rounds: "out of rounds",
  budget: "out of budget",
  end_of_record: "end of the recorded runs",
};

/** The accept rule's checks, in plain words (loop/accept.py). */
export const DECISION_CHECKS: { key: string; label: string; fail: string }[] = [
  { key: "preregistered", label: "Evidence matches the pre-registration", fail: "evidence does not match the pre-registration" },
  { key: "runs_as_planned", label: "Exactly the planned runs", fail: "runs differ from the plan" },
  { key: "fix_beats_original", label: "Fix beats the original", fail: "the fix did not beat the original (p ≥ 0.01)" },
  { key: "control_not_significant", label: "Same-size control does not", fail: "the same-size control also moved the rate" },
  { key: "no_regression", label: "No regression on other tasks", fail: "another task got worse" },
  { key: "second_model_agrees", label: "Second model agrees", fail: "the second model did worse on the fix" },
  { key: "parity_ok", label: "Copy behaves like the live page", fail: "the copy and the live page disagree" },
];

export function reasonWords(r: string): string {
  const d = DECISION_CHECKS.find((c) => c.key === r);
  if (d) return d.fail;
  if (r === "fix_pass_did_not_accept") return "the fix pass did not accept it";
  if (r === "planned_n") return "planned n is not the pre-registered n";
  return r;
}

/** The words a replace adds to its find, for highlighting. */
export function addedRanges(find: string, replace: string): [number, number][] {
  if (find && replace.includes(find)) {
    const i = replace.indexOf(find);
    const out: [number, number][] = [];
    if (i > 0) out.push([0, i]);
    if (i + find.length < replace.length) out.push([i + find.length, replace.length]);
    return out;
  }
  return [[0, replace.length]];
}
