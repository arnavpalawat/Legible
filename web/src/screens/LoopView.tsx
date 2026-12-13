// The optimization loop, as it runs: screen -> fix -> checks -> confirm -> ship, one task and round at a time.
//   #/loop                 the first replay in data/loop/index.json
//   #/loop/<name>          a replay built by web/build_loop.py (play, pause, 1x/2x/4x, scrubber)
//   #/loop/live            a running loop, from python -m loop.viewer (polls /events)
// Optional ?speed=4&autoplay=0 after the route, for screen recording.
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { cx, Icon, useReducedMotion } from "../components/ui";
import { ChecksPanel, ConfirmPanel, DonePanel, FixPanel, ScreenPanel, ShipPanel } from "../components/loop/panels";
import { Trajectory, Usage } from "../components/loop/rail";
import { fold, STAGES, type LoopEvent, type Replay, type ReplayIndex, type Stage } from "../components/loop/model";
import { SPEEDS, usePlayer, type Speed } from "../components/loop/player";

const base = import.meta.env.BASE_URL;

export function parseLoopHash(hash: string): { name: string | null; params: URLSearchParams } | null {
  const m = hash.match(/^#\/loop(?:\/([^?]*))?(?:\?(.*))?$/);
  if (!m) return null;
  return { name: m[1] ? decodeURIComponent(m[1]) : null, params: new URLSearchParams(m[2] ?? "") };
}

/* ---------- data ---------- */

function useReplayData(name: string | null, enabled: boolean) {
  const [index, setIndex] = useState<ReplayIndex | null>(null);
  const [replay, setReplay] = useState<Replay | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    fetch(`${base}data/loop/index.json`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d: ReplayIndex) => live && setIndex(d))
      .catch(() => live && setIndex({ replays: [] }));
    return () => { live = false; };
  }, [enabled]);
  const pick = enabled ? (name ?? index?.replays[0]?.name ?? null) : null;
  useEffect(() => {
    if (!pick) return;
    let live = true;
    setReplay(null);
    setError(null);
    fetch(`${base}data/loop/${encodeURIComponent(pick)}.json`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d: Replay) => live && setReplay(d))
      .catch((e: Error) => live && setError(`Replay “${pick}” didn’t load (${e.message}).`));
    return () => { live = false; };
  }, [pick]);
  const noneYet = index !== null && !index.replays.length && !name;
  return { index, replay, error: noneYet ? "No replays yet. Build one with web/build_loop.py." : error };
}

/** ?feed=http://127.0.0.1:5300 points the Vite dev server at a running viewer; only local addresses. */
function feedBase(params: URLSearchParams): string {
  const f = params.get("feed");
  return f && /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(f) ? f : "";
}

function useLiveEvents(enabled: boolean, feed: string) {
  const [events, setEvents] = useState<LoopEvent[]>([]);
  const [session, setSession] = useState(-1);
  const [error, setError] = useState<string | null>(null);
  const ref = useRef({ session: -1, after: -1 });
  useEffect(() => {
    if (!enabled) return;
    let stop = false;
    let timer = 0;
    const poll = async () => {
      try {
        const { session: s, after } = ref.current;
        const r = await fetch(`${feed}/events?session=${s}&after=${after}`, { cache: "no-store" });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const d: { session: number; reset: boolean; events: LoopEvent[] } = await r.json();
        if (stop) return;
        setError(null);
        if (d.reset) {
          ref.current = { session: d.session, after: d.events.at(-1)?.seq ?? -1 };
          setSession(d.session);
          setEvents(d.events);
        } else if (d.events.length) {
          ref.current.after = d.events[d.events.length - 1].seq;
          setEvents((xs) => [...xs, ...d.events]);
        }
      } catch (e) {
        if (!stop) setError((e as Error).message);
      }
      if (!stop) timer = window.setTimeout(poll, 600);
    };
    poll();
    return () => { stop = true; window.clearTimeout(timer); };
  }, [enabled, feed]);
  return { events, session, error };
}

/* ---------- chrome ---------- */

function Chip({ children, tone }: { children: ReactNode; tone: "fg" | "human" | "agent" | "line" }) {
  return (
    <span className={cx("inline-flex h-8 shrink-0 items-center gap-2 rounded-full px-3.5 text-cap font-[600] whitespace-nowrap",
      tone === "fg" && "bg-fg text-bg", tone === "human" && "bg-human-soft text-human",
      tone === "agent" && "bg-agent-soft text-agent", tone === "line" && "text-fg-2 ring-1 ring-line-2")}>
      {children}
    </span>
  );
}

function Pipeline({ stage, shown, onPick, shipOn, done }: {
  stage: Stage; shown: Stage; onPick: (s: Stage) => void; shipOn: boolean; done: boolean;
}) {
  const idx = STAGES.findIndex((s) => s.id === stage);
  return (
    <ol aria-label="Loop stages" className="flex min-w-0 items-center gap-1.5 overflow-x-auto no-scrollbar">
      {STAGES.map((s, i) => {
        const past = done || i < idx;
        const now = s.id === stage && !done;
        const off = s.id === "ship" && !shipOn;
        return (
          <li key={s.id} className="flex shrink-0 items-center gap-1.5">
            {i > 0 && <span aria-hidden="true" className={cx("h-px w-5 lg:w-8", past || now ? "bg-fg-2" : "bg-line-2")} />}
            <button
              type="button"
              onClick={() => onPick(s.id)}
              aria-current={now ? "step" : undefined}
              aria-pressed={shown === s.id}
              className={cx(
                "inline-flex h-9 items-center gap-2 rounded-full px-3.5 text-ui font-[550] transition-colors",
                now ? "bg-fg text-bg" : shown === s.id ? "bg-hover text-fg ring-1 ring-line-2" : past ? "text-fg hover:bg-hover" : "text-fg-3 hover:bg-hover",
              )}
            >
              <span className="tnum font-mono text-[12px] opacity-70">{i + 1}</span>
              {s.label}
              {off && <span className="text-[12px] font-[450] opacity-70">(off)</span>}
            </button>
          </li>
        );
      })}
    </ol>
  );
}

const mmss = (ms: number) => {
  const s = Math.max(0, Math.round(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

function Transport({ p, events, live }: { p: ReturnType<typeof usePlayer>; events: LoopEvent[]; live: boolean }) {
  const marks = useMemo(() => events.map((e, i) => ({ e, at: p.at[i] }))
    .filter(({ e }) => e.type === "confirm.decision" || e.type === "round.start" || (e.type === "attempt.end" && e.payload?.outcome === "rejected") || e.type === "ship.result"),
  [events, p.at]);
  const pct = (ms: number) => (p.end ? (ms / p.end) * 100 : 0);
  return (
    <div className="flex items-center gap-3 lg:gap-5">
      <button type="button" onClick={p.toggle} aria-label={p.playing ? "Pause" : "Play"}
        className="grid size-10 shrink-0 place-items-center rounded-full bg-fg text-bg">
        {p.playing ? (
          <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true"><rect x="2.5" y="2" width="3" height="10" rx="1" fill="currentColor" /><rect x="8.5" y="2" width="3" height="10" rx="1" fill="currentColor" /></svg>
        ) : <Icon.play />}
      </button>
      <div role="group" aria-label="Replay speed" className="flex shrink-0 rounded-full p-0.5 ring-1 ring-line-2">
        {SPEEDS.map((s) => (
          <button key={s} type="button" aria-pressed={p.speed === s} onClick={() => p.setSpeed(s)}
            className={cx("h-8 rounded-full px-2.5 font-mono text-mono", p.speed === s ? "bg-fg text-bg" : "text-fg-2 hover:text-fg")}>
            {s}x
          </button>
        ))}
      </div>
      <div className="relative h-10 min-w-0 flex-1">
        <span aria-hidden="true" className="absolute top-1/2 h-1 w-full -translate-y-1/2 rounded-full bg-line" />
        <span aria-hidden="true" className="absolute top-1/2 h-1 -translate-y-1/2 rounded-full bg-fg-2" style={{ width: `${pct(p.t)}%` }} />
        {marks.map(({ e, at }, i) => (
          <span key={i} aria-hidden="true" title={e.type}
            className={cx("absolute top-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full",
              e.type === "round.start" ? "h-4 w-px bg-fg-3"
                : e.type === "confirm.decision" ? cx("size-2.5 ring-2 ring-bg", e.payload?.accepted ? "bg-agent" : "bg-fg")
                  : e.type === "ship.result" ? "size-2.5 bg-agent ring-2 ring-bg" : "size-1.5 bg-fg-3")}
            style={{ left: `${pct(at)}%` }} />
        ))}
        <span aria-hidden="true" className="pointer-events-none absolute top-1/2 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-fg ring-4 ring-bg" style={{ left: `${pct(p.t)}%` }} />
        <input type="range" min={0} max={Math.max(1, Math.round(p.end))} step={10} value={Math.round(p.t)}
          onChange={(e) => p.seek(Number(e.target.value))} aria-label="Replay position"
          aria-valuetext={`${mmss(p.t)} of ${mmss(p.end)}`}
          className="absolute inset-0 h-full w-full cursor-pointer opacity-0" />
      </div>
      <span className="tnum shrink-0 font-mono text-mono text-fg-2">
        {mmss(p.t)} <span className="text-fg-3">/ {mmss(p.end)}{live ? " so far" : ""}</span>
      </span>
    </div>
  );
}

/* ---------- the view ---------- */

/** On a big screen (a 1080p recording, a projector) draw the 1280x720 layout scaled up, so it reads the same at
 *  every size instead of floating small in the middle. */
function useStageZoom(): number {
  const get = () => {
    const w = window.innerWidth;
    const h = window.innerHeight;
    return w >= 1500 && h >= 860 ? Math.min(w / 1280, h / 720) : 1;
  };
  const [z, setZ] = useState(get);
  useEffect(() => {
    const on = () => setZ(get());
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, []);
  return z;
}

function ReplayPicker({ index, current }: { index: ReplayIndex; current: string }) {
  return (
    <label className="flex items-center gap-2 text-cap text-fg-3">
      <span className="sr-only">Replay</span>
      <select value={current} onChange={(e) => { window.location.hash = `#/loop/${e.target.value}`; }}
        className="h-8 max-w-[15rem] truncate rounded-full bg-transparent px-3 text-cap text-fg-2 ring-1 ring-line-2 focus-visible:outline-2 focus-visible:outline-fg">
        {index.replays.map((r) => (
          <option key={r.name} value={r.name}>{r.title}{r.simulated ? " (simulated)" : ""}</option>
        ))}
      </select>
    </label>
  );
}

function Loop({ events, live, title, label, simulated, params, header, picker, notes }: {
  events: LoopEvent[]; live: boolean; title: string; label: string; simulated: boolean; params: URLSearchParams;
  header: ReactNode; picker?: ReactNode; notes?: string[];
}) {
  const reduced = useReducedMotion();
  const zoom = useStageZoom();
  const speed0 = Number(params.get("speed"));
  const p = usePlayer(events, {
    live, reduced, autoplay: params.get("autoplay") !== "0",
    speed: (SPEEDS as readonly number[]).includes(speed0) ? (speed0 as Speed) : 1,
  });
  const v = useMemo(() => fold(events, p.shown), [events, p.shown]);
  const [pinned, setPinned] = useState<{ view: Stage; at: Stage } | null>(null);
  useEffect(() => { if (pinned && pinned.at !== v.stage) setPinned(null); }, [v.stage, pinned]);
  const shown: Stage = pinned?.view ?? v.stage;
  const current = v.attempts[v.attempts.length - 1] ?? null;
  const liveRuns = Object.values(v.screen.runs).reduce((n, r) => n + r.length, 0) + v.attempts.reduce((n, a) => n + a.runsSeen, 0);
  const isSim = v.start ? v.simulated : simulated;

  const onKey = useCallback((e: KeyboardEvent) => {
    const tag = (e.target as HTMLElement | null)?.tagName;
    if (tag === "INPUT" && (e.target as HTMLInputElement).type !== "range") return;
    if (tag === "SELECT" || tag === "TEXTAREA") return;
    if (e.key === " " || e.key === "k") { e.preventDefault(); p.toggle(); }
    else if (e.key === "ArrowRight" || e.key === "l") { e.preventDefault(); p.step(1); }
    else if (e.key === "ArrowLeft" || e.key === "j") { e.preventDefault(); p.step(-1); }
    else if (e.key === "1" || e.key === "2" || e.key === "4") p.setSpeed(Number(e.key) as Speed);
  }, [p]);
  useEffect(() => {
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onKey]);

  let panel: ReactNode;
  if (shown === "screen") panel = <ScreenPanel v={v} />;
  else if (shown === "done") panel = <DonePanel v={v} />;
  else if (shown === "ship") panel = <ShipPanel v={v} />;
  else if (!current) panel = <p className="text-ui text-fg-3">No fix attempt yet.</p>;
  else if (shown === "fix") panel = <FixPanel a={current} />;
  else if (shown === "checks") panel = <ChecksPanel a={current} />;
  else panel = <ConfirmPanel a={current} v={v} />;

  return (
    <div className="flex min-h-dvh flex-col lg:h-dvh lg:overflow-hidden"
      style={zoom > 1 ? { zoom, height: `calc(100dvh / ${zoom})`, minHeight: 0 } : undefined}>
      <header className="shell flex min-h-14 flex-wrap items-center gap-x-5 gap-y-2 py-2">
        {header}
        <span aria-hidden="true" className="h-5 w-px shrink-0 bg-line-2" />
        <h1 className="min-w-0 text-ui font-[600] text-fg">
          Optimization loop <span className="font-[450] text-fg-3">{title}</span>
        </h1>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {picker}
          {live && <Chip tone="line"><span aria-hidden="true" className="relative inline-flex size-2"><span className="ping absolute inset-0 rounded-full bg-agent" /><span className="size-2 rounded-full bg-agent" /></span>Live</Chip>}
          {isSim ? <Chip tone="fg">{label || "Dry run with simulated data"}</Chip> : <Chip tone="line">{label || "AI-shopper benchmark runs"}</Chip>}
        </div>
      </header>
      <div className="shell flex flex-wrap items-center justify-between gap-x-6 gap-y-2 border-y border-line py-2">
        <Pipeline stage={v.stage === "done" ? "ship" : v.stage} shown={shown} done={v.stage === "done"}
          shipOn={!!v.start?.ship} onPick={(s) => setPinned({ view: s, at: v.stage })} />
        <p className="font-mono text-mono text-fg-2">
          {v.stage === "done" ? "finished" : v.stage === "ship" ? "shipping confirmed fixes" : current && v.stage !== "screen" ? <>round <span className="text-fg">{current.round}</span> of {v.start?.max_rounds ?? "–"}, task <span className="text-fg">{current.task_id}</span></> : "before round 1"}
        </p>
      </div>
      <main id="main" className="shell grid min-h-0 flex-1 gap-x-12 gap-y-10 py-5 lg:grid-cols-[minmax(0,1fr)_minmax(19rem,23rem)]">
        <div key={`${shown}-${current?.task_id}-${current?.round}`} className="fade-in flex min-h-0 min-w-0 flex-col">{panel}</div>
        <aside className="flex min-h-0 flex-col gap-8 overflow-auto lg:border-l lg:border-line lg:pl-10">
          <Trajectory v={v} current={current} />
          <Usage v={v} liveRuns={liveRuns} />
          <p className="mt-auto text-[12px] leading-[17px] text-fg-3">
            {isSim
              ? "Dry run: every run, verdict and number here is simulated by the loop’s test fakes. No AI shopper, critic or scan ran."
              : (v.start as { seeded?: unknown } | undefined)?.seeded
                ? "Real AI-shopper runs on a seeded copy of the store: problems were planted on a static copy (A) and the loop tried to fix them; the live store was never changed. Agents never pay."
              : v.start?.source === "fixpass"
                ? "Real AI-shopper runs from the fix pass: Claude shopping the live page (screen) and local copies of it (confirm). Every count is recomputed from the run rows; steps the fix pass did not run are shown as not run. Agents never pay."
                : "AI-shopper benchmark runs: Claude shopping the live page (screen) or copies of it (confirm). Agents never pay; the store returns checkout links."}
            {" "}Replay pacing is not run time.
          </p>
          {notes?.map((n) => <p key={n} className="text-[12px] leading-[17px] text-fg-2">{n}</p>)}
        </aside>
      </main>
      <footer className="shell border-t border-line py-2">
        <Transport p={p} events={events} live={live} />
      </footer>
    </div>
  );
}

export default function LoopView({ name, params, header }: { name: string | null; params: URLSearchParams; header: ReactNode }) {
  const live = name === "live";
  const { index, replay, error } = useReplayData(name, !live);
  const feed = useLiveEvents(live, feedBase(params));

  if (live) {
    if (!feed.events.length) {
      return (
        <Shell header={header}>
          <h1 className="text-h2 font-[600] tracking-[-0.035em] text-fg">Waiting for a loop run</h1>
          <p className="mt-3 max-w-[64ch] text-ui text-fg-2">
            {feed.error
              ? <>No live feed here ({feed.error}). Open this page from the loop viewer: <code className="font-mono text-fg">python -m loop.viewer --out DIR</code>.</>
              : <>Connected. Start the loop with the same <code className="font-mono text-fg">--out DIR</code> and it appears here step by step.</>}
          </p>
        </Shell>
      );
    }
    return <Loop key={feed.session} events={feed.events} live title="" label="" simulated={false} params={params} header={header} />;
  }
  if (error) return <Shell header={header}><p className="text-h3 text-fg">{error}</p></Shell>;
  if (!replay) return <Shell header={header}><p className="font-mono text-mono text-fg-3">loading…</p></Shell>;
  return (
    <Loop key={replay.name} events={replay.events} live={false} title={replay.title} label={replay.label}
      simulated={replay.simulated} params={params} header={header} notes={replay.notes}
      picker={index && index.replays.length > 1 ? <ReplayPicker index={index} current={replay.name} /> : undefined} />
  );
}

function Shell({ header, children }: { header: ReactNode; children: ReactNode }) {
  return (
    <div className="min-h-dvh">
      <header className="shell flex h-16 items-center gap-5">{header}</header>
      <main id="main" className="shell pt-16">{children}</main>
    </div>
  );
}
