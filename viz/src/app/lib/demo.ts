"use client";

// Demo replay player: plays a recorded loop run (`/demo/<store>.json`,
// schema "legible-demo/1") through the same mapReportToState used for live
// WebSocket runs. All data comes from the file; nothing is synthesized here.

import { useCallback, useEffect, useMemo, useState } from "react";
import type { LoopState } from "./mock-data";
import { mapReportToState } from "./report-state";
import { effectiveSpeed, replayGapMs, replayProgress } from "./demo-timing";

export { replayGapMs, replayProgress, effectiveSpeed } from "./demo-timing";

export interface DemoSource {
  what: string;
  path: string; // "" when the file has none (e.g. a simulated part)
  lines?: string;
  real: boolean;
}

export interface DemoMessage {
  t: number;
  simulated: boolean;
  source: string;
  label: string;
  msg: Record<string, unknown>;
}

export interface HandoffTally {
  runs: number;
  wrong: number;
}

/** Ties the demo's ending to the replay: same task, same fix, and the replay's own (real) tallies. */
export interface HandoffContext {
  task_id: string;
  task: string;
  fix: { find: string; replace: string }[];
  right_plan: string;
  tally: { before?: HandoffTally; after?: HandoffTally };
  source: string;
  note: string;
}

export interface DemoHandoff {
  kind: string;
  store: string;
  path: string;
  label: string;
  context?: HandoffContext;
}

const str = (v: unknown) => (typeof v === "string" ? v : "");
const tally = (v: unknown): HandoffTally | undefined => {
  const t = v as Record<string, unknown> | undefined;
  return t && typeof t.runs === "number" && typeof t.wrong === "number" ? { runs: t.runs, wrong: t.wrong } : undefined;
};

function parseContext(v: unknown): HandoffContext | undefined {
  const c = v as Record<string, unknown> | undefined;
  if (!c || typeof c !== "object") return undefined;
  const t = (c.tally as Record<string, unknown>) || {};
  return {
    task_id: str(c.task_id),
    task: str(c.task),
    fix: Array.isArray(c.fix)
      ? c.fix.map((e) => ({ find: str((e as Record<string, unknown>)?.find), replace: str((e as Record<string, unknown>)?.replace) }))
      : [],
    right_plan: str(c.right_plan),
    tally: { before: tally(t.before), after: tally(t.after) },
    source: str(c.source),
    note: str(c.note),
  };
}

export interface DemoFile {
  schema: string;
  store: string;
  url: string;
  speed: number;
  duration_sec?: number;
  generated?: string;
  notes?: string;
  sources: DemoSource[];
  messages: DemoMessage[];
  handoff?: DemoHandoff;
}

export interface DemoCurrent {
  label: string;
  simulated: boolean;
  source: string;
}

export interface DemoReplay {
  state: LoopState | null;
  connected: true;
  error: string | null;
  loading: boolean;
  current: DemoCurrent | null;
  progress: number;
  done: boolean;
  speed: number;
  file: DemoFile | null;
  restart: () => void;
}

const STORE_SLUG = /^[a-z0-9][a-z0-9-]{0,80}$/;

/** Validate the parsed JSON against the parts of the contract we rely on. Throws with a readable reason. */
export function parseDemoFile(raw: unknown): DemoFile {
  if (!raw || typeof raw !== "object") throw new Error("demo file is not a JSON object");
  const f = raw as Record<string, unknown>;
  if (typeof f.schema !== "string" || !f.schema.startsWith("legible-demo/")) {
    throw new Error(`unexpected schema ${JSON.stringify(f.schema)} (want legible-demo/1)`);
  }
  if (!Array.isArray(f.messages) || f.messages.length === 0) throw new Error("demo file has no messages");
  const messages: DemoMessage[] = [];
  for (const [i, m] of (f.messages as unknown[]).entries()) {
    const r = (m || {}) as Record<string, unknown>;
    if (typeof r.t !== "number" || !r.msg || typeof r.msg !== "object") {
      throw new Error(`message ${i} is missing a numeric "t" or a "msg" object`);
    }
    messages.push({
      t: r.t,
      simulated: r.simulated === true,
      source: typeof r.source === "string" ? r.source : "",
      label: typeof r.label === "string" ? r.label : "",
      msg: r.msg as Record<string, unknown>,
    });
  }
  const sources = Array.isArray(f.sources)
    ? (f.sources as Record<string, unknown>[]).map((s) => ({
        what: typeof s?.what === "string" ? s.what : "",
        path: typeof s?.path === "string" ? s.path : "",
        lines: typeof s?.lines === "string" ? s.lines : undefined,
        real: s?.real === true,
      }))
    : [];
  const h = f.handoff as Record<string, unknown> | undefined;
  const handoff =
    h && typeof h.path === "string" && typeof h.label === "string"
      ? { kind: String(h.kind ?? ""), store: String(h.store ?? ""), path: h.path, label: h.label, context: parseContext(h.context) }
      : undefined;
  return {
    schema: f.schema,
    store: typeof f.store === "string" ? f.store : "",
    url: typeof f.url === "string" ? f.url : "",
    speed: effectiveSpeed(f.speed),
    duration_sec: typeof f.duration_sec === "number" ? f.duration_sec : undefined,
    generated: typeof f.generated === "string" ? f.generated : undefined,
    notes: typeof f.notes === "string" ? f.notes : undefined,
    sources,
    messages,
    handoff,
  };
}

export function useDemoReplay(store: string | null): DemoReplay {
  // Results are tagged with what produced them so a stale result (previous
  // store, previous run) is ignored at render time instead of being reset
  // synchronously inside an effect.
  const [loaded, setLoaded] = useState<{ store: string; file: DemoFile | null; error: string | null } | null>(null);
  const [played, setPlayed] = useState<{ file: DemoFile; run: number; index: number } | null>(null);
  const [run, setRun] = useState(0); // bumped by restart()

  // Leaving and re-entering demo mode must start from a fresh fetch, not
  // resume a cached recording (React's "adjust state on prop change" pattern).
  const [prevStore, setPrevStore] = useState(store);
  if (prevStore !== store) {
    setPrevStore(store);
    setLoaded(null);
    setPlayed(null);
  }

  const validStore = store != null && STORE_SLUG.test(store);

  // Load the recording.
  useEffect(() => {
    if (!store || !STORE_SLUG.test(store)) return;
    const ctrl = new AbortController();
    fetch(`${process.env.NEXT_PUBLIC_BASE_PATH ?? ""}/demo/${store}.json`, { cache: "no-store", signal: ctrl.signal })
      .then(async (res) => {
        if (!res.ok) throw new Error(`/demo/${store}.json returned HTTP ${res.status}`);
        return parseDemoFile(await res.json());
      })
      .then((file) => setLoaded({ store, file, error: null }))
      .catch((e: unknown) => {
        if (ctrl.signal.aborted) return;
        const reason = e instanceof Error ? e.message : String(e);
        setLoaded({ store, file: null, error: `Could not load demo recording: ${reason}` });
      });
    return () => ctrl.abort();
  }, [store]);

  const current = store && loaded?.store === store ? loaded : null;
  const file = current?.file ?? null;
  const error = store && !validStore ? `Invalid demo name "${store}"` : (current?.error ?? null);

  // Play messages in order. Message 0 plays on the next tick; each later one
  // waits replayGapMs after the previous. Timers are cleared on unmount/restart.
  useEffect(() => {
    if (!file) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const msgs = file.messages;
    const step = (i: number) => {
      if (cancelled) return;
      setPlayed({ file, run, index: i });
      if (i + 1 < msgs.length) {
        timer = setTimeout(() => step(i + 1), replayGapMs(msgs[i].t, msgs[i + 1].t, file.speed));
      }
    };
    timer = setTimeout(() => step(0), 0);
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [file, run]);

  const index = played && played.file === file && played.run === run ? played.index : -1;

  // Derive LoopState from the latest message carrying a report (messages
  // without one, like pongs on the live socket, leave state unchanged).
  const state = useMemo<LoopState | null>(() => {
    if (!file || index < 0) return null;
    for (let i = index; i >= 0; i--) {
      const msg = file.messages[i].msg;
      const report = msg.report as Record<string, unknown> | undefined;
      if (!report) continue;
      const s = mapReportToState(report, String(msg.event ?? ""), msg);
      return s.url ? s : { ...s, url: file.url };
    }
    return null;
  }, [file, index]);

  const times = useMemo(() => (file ? file.messages.map((m) => m.t) : []), [file]);
  const cur = file && index >= 0 ? file.messages[index] : null;

  const restart = useCallback(() => setRun((r) => r + 1), []);

  return {
    state,
    connected: true,
    error,
    loading: !!store && !error && (!file || index < 0),
    current: cur ? { label: cur.label, simulated: cur.simulated, source: cur.source } : null,
    progress: replayProgress(times, index),
    done: !!file && index === file.messages.length - 1,
    speed: file?.speed ?? 0,
    file,
    restart,
  };
}
