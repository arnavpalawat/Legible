// The hero: the store page, full width, as two independent layers.
//   - Predicted gaze (Foveacast), revealed left of a draggable handle.
//   - One recorded browser run of the AI shopper: its steps down a rail, then a line to the element it picked.
//     Other elements picked in other runs are outlined, without a path or step number (frequency, not sequence).
//   - If no pick could be placed on this capture, the run's steps play in a panel instead, and it says so.
// The viewport pans with the path once, then hands control back. Reduced motion shows the end state.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent as RPointerEvent, type ReactNode } from "react";
import { assetUrl } from "../data";
import { clickStep, pagePx, pickRace } from "../lib";
import type { Box, Report, Run } from "../types";
import { cx, Icon, taskName, useReducedMotion } from "./ui";

type Pt = { x: number; y: number };

export const STEP_WORD: Record<string, string> = {
  browser_navigate: "open page",
  browser_snapshot: "read page",
  browser_click: "click",
  browser_find: "find on page",
  browser_evaluate: "run script",
  browser_run_code_unsafe: "run code",
};

const stepWord = (s: Run["steps"][number]) =>
  (STEP_WORD[s.tool] ?? s.label.toLowerCase()) + (s.tool === "browser_click" && s.clicked ? ` "${s.clicked}"` : "");

interface Pick {
  text: string;
  picked: number;
  box: Box;
  at: Pt;
}

interface Geometry {
  run: Run | null;
  lead: (Pick & { n: number | null }) | null;
  others: Pick[];
  rail: { n: number; word: string; at: Pt }[];
  path: Pt[];
  endY: number;
}

function bezier(a: Pt, b: Pt, c: Pt, d: Pt, n = 28): Pt[] {
  const out: Pt[] = [];
  for (let i = 1; i <= n; i++) {
    const t = i / n;
    const u = 1 - t;
    out.push({
      x: u * u * u * a.x + 3 * u * u * t * b.x + 3 * u * t * t * c.x + t * t * t * d.x,
      y: u * u * u * a.y + 3 * u * u * t * b.y + 3 * u * t * t * c.y + t * t * t * d.y,
    });
  }
  return out;
}

function useGeometry(report: Report): Geometry {
  return useMemo(() => {
    const { w: W } = pagePx(report);
    const runs = report.agent.runs;
    const picks = report.agent.clicks
      .filter((c) => c.bbox && c.bbox.w > 0)
      .map((c) => ({
        click: c,
        text: c.text.trim() || "element",
        picked: c.on_success + c.on_failure || c.n_clicks,
        box: c.bbox,
        at: { x: c.bbox.x + c.bbox.w - 26, y: c.bbox.y + c.bbox.h / 2 },
      }))
      // most-picked first; ties go to the one furthest right, which keeps the path off the gaze side
      .sort((a, b) => b.picked - a.picked || b.box.x - a.box.x);

    if (!picks.length) {
      const run = pickRace(runs)?.browser ?? runs.find((r) => r.channel === "browser") ?? null;
      return { run, lead: null, others: [], rail: (run?.steps ?? []).map((s) => ({ n: s.n, word: stepWord(s), at: { x: 0, y: 0 } })), path: [], endY: 0 };
    }

    const [first, ...rest] = picks;
    const run = runs.filter((r) => first.click.runs.includes(r.id)).sort((a, b) => a.repeat - b.repeat)[0] ?? null;
    const n = clickStep(first.click, runs, report.store.url);
    const before = (run?.steps ?? []).filter((s) => n === null || s.n < n);
    const railX = W - 44;
    const top = 44;
    const railEnd = Math.max(top + 64 * Math.max(before.length - 1, 1), first.at.y - 260);
    const gap = before.length > 1 ? (railEnd - top) / (before.length - 1) : 0;
    const rail = before.map((s, i) => ({ n: s.n, word: stepWord(s), at: { x: railX, y: top + i * gap } }));
    const from = rail.length ? rail[rail.length - 1].at : { x: railX, y: top };
    const path = [
      ...(rail.length ? [rail[0].at, from] : [from]),
      ...bezier(from, { x: from.x, y: from.y + (first.at.y - from.y) * 0.75 }, { x: first.at.x + 140, y: first.at.y }, first.at),
    ];
    const endY = Math.max(...picks.map((p) => p.box.y + p.box.h));
    return {
      run,
      lead: { text: first.text, picked: first.picked, box: first.box, at: first.at, n },
      others: rest.map(({ text, picked, box, at }) => ({ text, picked, box, at })),
      rail,
      path,
      endY,
    };
  }, [report]);
}

function lengthOf(pts: Pt[]): number {
  let L = 0;
  for (let i = 1; i < pts.length; i++) L += Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
  return L;
}
function prefix(pts: Pt[], L: number): Pt[] {
  if (!pts.length) return pts;
  const out = [pts[0]];
  let left = L;
  for (let i = 1; i < pts.length; i++) {
    const seg = Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
    if (seg >= left) {
      const t = seg ? left / seg : 0;
      out.push({ x: pts[i - 1].x + (pts[i].x - pts[i - 1].x) * t, y: pts[i - 1].y + (pts[i].y - pts[i - 1].y) * t });
      return out;
    }
    out.push(pts[i]);
    left -= seg;
  }
  return out;
}

const clamp = (v: number, a = 0, b = 1) => Math.min(b, Math.max(a, v));
const DURATION = 5200;
const CYAN = "#3be3ff";

export default function Stage(props: { report: Report; play: boolean; className?: string; heightClass?: string }) {
  const { report, play, className, heightClass = "h-[clamp(380px,calc(100vh-372px),620px)]" } = props;
  const { w: W, h: H } = pagePx(report);
  const geo = useGeometry(report);
  const reduced = useReducedMotion();
  const hasGaze = !!report.images.gaze;

  const viewport = useRef<HTMLDivElement>(null);
  const shot = useRef<HTMLImageElement>(null);
  // a cached image can finish loading before React sees the load event
  useLayoutEffect(() => {
    if (shot.current?.complete && shot.current.naturalWidth) setLoaded(true);
  }, []);
  const [vw, setVw] = useState(0);
  const [vh, setVh] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [p, setP] = useState(play && !reduced ? 0 : 1);
  const [split, setSplit] = useState(50);
  const [touched, setTouched] = useState(false);
  const [hint, setHint] = useState(true); // "drag to compare" shows for a few seconds, then gets out of the way
  useEffect(() => {
    const t = window.setTimeout(() => setHint(false), 4000);
    return () => window.clearTimeout(t);
  }, []);
  const userScrolled = useRef(false);
  const [runKey, setRunKey] = useState(0);
  const playing = play || runKey > 0;
  const scale = vw / W;

  useLayoutEffect(() => {
    const el = viewport.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      setVw(el.clientWidth);
      setVh(el.clientHeight);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const scrollFor = useCallback(
    (prog: number) => {
      if (!vw || !vh || !geo.lead) return 0;
      const settle = ((Math.min(geo.lead.box.y, ...geo.others.map((o) => o.box.y)) + geo.endY) / 2) * scale - vh * 0.64;
      const t = clamp((prog - 0.12) / 0.7);
      return clamp((1 - Math.pow(1 - t, 3)) * settle, 0, H * scale - vh);
    },
    [geo, scale, vw, vh, H],
  );

  // The one orchestrated moment: gaze fades in, the run draws and the stage pans to what it picked.
  useEffect(() => {
    if (!loaded || !vw) return;
    if (!playing || reduced) {
      setP(1);
      if (viewport.current && !userScrolled.current) viewport.current.scrollTop = scrollFor(1);
      return;
    }
    userScrolled.current = false;
    let raf = 0;
    const start = performance.now() + 250;
    const tick = (now: number) => {
      const prog = clamp((now - start) / DURATION);
      setP(prog);
      if (viewport.current && !userScrolled.current) viewport.current.scrollTop = scrollFor(prog);
      if (prog < 1) raf = requestAnimationFrame(tick);
    };
    setP(0);
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, vw > 0, playing, reduced, runKey]);

  // Once the run has landed, nudge the handle to show it moves. Once, and never after the user touches it.
  useEffect(() => {
    if (p < 1 || touched || reduced || !hasGaze || runKey > 0 || !play) return;
    let raf = 0;
    const start = performance.now() + 300;
    const tick = (now: number) => {
      const t = clamp((now - start) / 900);
      setSplit(50 + Math.sin(t * Math.PI) * 7);
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [p >= 1, touched, reduced, hasGaze, runKey, play]); // eslint-disable-line react-hooks/exhaustive-deps

  const gazeOpacity = clamp(p / 0.14);
  const pathP = clamp((p - 0.12) / 0.7);
  const total = Math.max(1, lengthOf(geo.path));
  const drawn = prefix(geo.path, pathP * total);
  const head = drawn[drawn.length - 1];
  const railY0 = geo.rail[0]?.at.y ?? 0;
  const landed = pathP >= 0.999;
  const scanOn = !!geo.lead && p > 0.12 && p < 0.86 && !reduced;

  const dragging = useRef(false);
  const onPointer = (e: RPointerEvent<HTMLElement>) => {
    if (!dragging.current || !viewport.current) return;
    const r = viewport.current.getBoundingClientRect();
    setSplit(clamp(((e.clientX - r.left) / r.width) * 100, 3, 97));
  };
  const pct = (v: number, of: number) => `${(v / of) * 100}%`;

  return (
    <figure className={cx("relative", className)}>
      {/* what the two layers are, above the picture rather than on it */}
      <figcaption className="mb-3 flex flex-wrap items-center gap-x-7 gap-y-2">
        <span className="inline-flex items-center gap-2 text-ui">
          <span className="size-2 rounded-full bg-human" />
          <span className="font-[550] text-fg">People</span>
          <span className="font-mono text-mono text-fg-3">
            {hasGaze ? `predicted gaze (Foveacast), first ${report.images.gaze_window ?? "3s"}` : "no gaze prediction for this page"}
          </span>
        </span>
        <span className="inline-flex items-center gap-2 text-ui">
          <span className="size-2 rounded-full bg-agent" />
          <span className="font-[550] text-fg">AI shopper</span>
          <span className="font-mono text-mono text-fg-3">
            {geo.run ? `one recorded browser run, ${taskName(geo.run.task).toLowerCase()}` : "no browser runs for this store"}
          </span>
        </span>
        {!reduced && (
          <button
            type="button"
            onClick={() => {
              if (viewport.current) viewport.current.scrollTop = 0;
              userScrolled.current = false;
              setRunKey((k) => k + 1);
            }}
            className="ml-auto inline-flex h-8 items-center gap-2 rounded-full px-3 font-mono text-mono text-fg-2 ring-1 ring-line-2 transition-colors hover:bg-hover hover:text-fg"
          >
            <Icon.replay /> replay
          </button>
        )}
      </figcaption>

      <div
        className={cx("relative overflow-hidden rounded-[10px] bg-raise ring-1 ring-line", heightClass)}
        onPointerMove={onPointer}
        onPointerUp={() => (dragging.current = false)}
        onPointerLeave={() => (dragging.current = false)}
      >
        <div
          ref={viewport}
          className="no-scrollbar absolute inset-0 overflow-y-auto overscroll-contain"
          onWheel={() => (userScrolled.current = true)}
          onTouchStart={() => (userScrolled.current = true)}
          tabIndex={0}
          aria-label={`${report.store.host}, the full page. Scroll to move through it.`}
        >
          <div className="relative w-full" style={{ aspectRatio: `${W} / ${H}` }}>
            <img
              src={assetUrl(report.store.slug, report.images.screenshot ?? "screenshot.jpg")}
              alt={`The ${report.store.name} store page`}
              ref={shot}
              onLoad={() => setLoaded(true)}
              className="absolute inset-0 size-full select-none"
              draggable={false}
            />
            {hasGaze && (
              <img
                src={assetUrl(report.store.slug, report.images.gaze!)}
                alt=""
                aria-hidden="true"
                className="absolute inset-0 size-full select-none"
                draggable={false}
                style={{ clipPath: `inset(0 ${100 - split}% 0 0)`, opacity: gazeOpacity }}
              />
            )}

            {scanOn && head && (
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-x-0 h-24 -translate-y-full"
                style={{
                  top: pct(head.y, H),
                  background: `linear-gradient(to bottom, transparent, color-mix(in srgb, ${CYAN} 12%, transparent))`,
                  borderBottom: `1px solid color-mix(in srgb, ${CYAN} 60%, transparent)`,
                }}
              />
            )}

            {geo.lead && (
              <svg aria-hidden="true" className="pointer-events-none absolute inset-0 size-full" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none">
                <polyline
                  points={drawn.map((q) => `${q.x},${q.y}`).join(" ")}
                  fill="none"
                  stroke={CYAN}
                  strokeWidth={2}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  vectorEffect="non-scaling-stroke"
                  style={{ filter: `drop-shadow(0 0 6px ${CYAN}aa)` }}
                />
                {[{ box: geo.lead.box, on: landed, solid: true }, ...geo.others.map((o) => ({ box: o.box, on: p > 0.86, solid: false }))].map((t, i) => (
                  <rect
                    key={i}
                    x={t.box.x - 6}
                    y={t.box.y - 6}
                    width={t.box.w + 12}
                    height={t.box.h + 12}
                    rx={14}
                    fill="none"
                    stroke={CYAN}
                    strokeWidth={t.solid ? 2 : 1.5}
                    strokeDasharray={t.solid ? undefined : "6 5"}
                    vectorEffect="non-scaling-stroke"
                    opacity={t.on ? 1 : 0}
                    style={{ transition: "opacity 300ms" }}
                  />
                ))}
              </svg>
            )}

            {geo.lead &&
              geo.rail.map((s, i) => (
                <Dot key={i} n={s.n} at={s.at} W={W} H={H} on={pathP * total >= s.at.y - railY0 - 1 && p > 0.12} label={s.word} side="left" />
              ))}
            {geo.lead && (
              <Dot
                n={geo.lead.n}
                at={geo.lead.at}
                W={W}
                H={H}
                on={landed}
                big
                label={`${geo.lead.text}, picked in ${geo.lead.picked} ${geo.lead.picked === 1 ? "run" : "runs"}`}
                side="above"
              />
            )}
            {geo.others.map((o, i) => (
              <Tag key={i} at={{ x: o.box.x + o.box.w / 2, y: o.box.y - 6 }} W={W} H={H} on={p > 0.86}>
                {o.text}, picked in {o.picked} {o.picked === 1 ? "run" : "runs"}
              </Tag>
            ))}
          </div>
        </div>

        {!geo.lead && geo.rail.length > 0 && <StepPanel steps={geo.rail} p={p} />}

        {hasGaze && (
          <>
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 w-px bg-white shadow-[0_0_0_1px_rgba(0,0,0,.35)]"
              style={{ left: `${split}%` }}
            />
            <div
              role="slider"
              tabIndex={0}
              aria-label="Reveal predicted gaze"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(split)}
              aria-valuetext={`Predicted gaze shown on the left ${Math.round(split)}% of the page`}
              onPointerDown={(e) => {
                dragging.current = true;
                setTouched(true);
                e.currentTarget.setPointerCapture?.(e.pointerId);
              }}
              onPointerMove={onPointer}
              onPointerUp={() => (dragging.current = false)}
              onKeyDown={(e) => {
                const step = { ArrowLeft: -5, ArrowRight: 5, Home: -100, End: 100 }[e.key];
                if (step === undefined) return;
                e.preventDefault();
                setTouched(true);
                setSplit((s) => clamp(s + step, 3, 97));
              }}
              className="group absolute top-1/2 grid size-14 -translate-x-1/2 -translate-y-1/2 touch-none place-items-center"
              style={{ left: `${split}%` }}
            >
              <span className="grid size-11 place-items-center rounded-full bg-white text-[#060606] shadow-[0_0_0_1px_rgba(0,0,0,.2),0_6px_24px_rgba(0,0,0,.45)] transition-transform group-hover:scale-105 group-active:scale-95">
                <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M7 6 3 10l4 4M13 6l4 4-4 4" />
                </svg>
              </span>
              {!touched && hint && (
                <span className="pointer-events-none absolute bottom-full mb-1.5 rounded-full bg-black/80 px-2.5 py-1 font-mono text-[11px] whitespace-nowrap text-white">
                  drag to compare
                </span>
              )}
            </div>
          </>
        )}
      </div>
    </figure>
  );
}

/** Steps of a run whose picks couldn't be placed on this capture: a list, honest about it. */
function StepPanel({ steps, p }: { steps: Geometry["rail"]; p: number }) {
  const shown = Math.min(steps.length, Math.ceil(clamp((p - 0.1) / 0.8) * steps.length));
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [shown]);
  return (
    <div className="absolute top-4 right-4 flex max-h-[min(calc(100%-2rem),420px)] w-[248px] flex-col rounded-[12px] bg-[#060606]/88 p-4 text-white ring-1 ring-white/10 backdrop-blur-md">
      <p className="flex items-center gap-2 text-cap font-[550]">
        <span className="size-2 rounded-full" style={{ background: CYAN }} />
        Browser run, {steps.length} steps
      </p>
      <ol ref={list} className="no-scrollbar mt-3 flex-1 space-y-1.5 overflow-y-auto">
        {steps.slice(0, shown).map((s) => (
          <li key={s.n} className="line-in flex items-center gap-2.5 font-mono text-[12px] leading-5">
            <span className="grid size-5 shrink-0 place-items-center rounded-full text-[10px] font-[700] text-[#041014]" style={{ background: CYAN }}>
              {s.n}
            </span>
            <span className="truncate text-white/85">{s.word}</span>
          </li>
        ))}
      </ol>
      <p className="mt-3 border-t border-white/10 pt-3 text-[12px] leading-[17px] text-white/60">
        No pick from these runs was mapped to an element on this page.
      </p>
    </div>
  );
}

function Tag({ at, W, H, on, children }: { at: Pt; W: number; H: number; on: boolean; children: ReactNode }) {
  return (
    <span
      className="pointer-events-none absolute -translate-x-1/2 -translate-y-full rounded-md bg-black/80 px-2 py-1 font-mono text-[12px] leading-4 whitespace-nowrap backdrop-blur-sm"
      style={{ left: `${(at.x / W) * 100}%`, top: `${(at.y / H) * 100}%`, color: CYAN, opacity: on ? 1 : 0, transition: "opacity 300ms" }}
    >
      {children}
    </span>
  );
}

function Dot(props: { n: number | null; at: Pt; W: number; H: number; on: boolean; big?: boolean; label: string; side: "left" | "above" }) {
  const { n, at, W, H, on, big, label, side } = props;
  const style: CSSProperties = { left: `${(at.x / W) * 100}%`, top: `${(at.y / H) * 100}%`, opacity: on ? 1 : 0, transition: "opacity 200ms" };
  return (
    <div className="pointer-events-none absolute" style={style}>
      {on && big && (
        <span aria-hidden="true" className="absolute top-1/2 left-1/2 size-7 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 [animation:ping_1.6s_var(--ease-out)_3]" style={{ borderColor: CYAN }} />
      )}
      <span
        className={cx(
          "absolute top-1/2 left-1/2 grid -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full font-mono font-[700] text-[#041014] shadow-[0_0_0_3px_rgba(6,6,6,.85),0_0_18px_rgba(59,227,255,.7)]",
          big ? "size-7 text-[13px]" : "size-6 text-[12px]",
          on && "dot-land",
        )}
        style={{ background: CYAN }}
      >
        {n ?? "•"}
      </span>
      <span
        className={cx(
          "absolute rounded-md bg-black/80 px-2 py-1 font-mono text-[12px] leading-4 whitespace-nowrap backdrop-blur-sm",
          side === "left" ? "top-1/2 right-5 -translate-y-1/2" : "bottom-5 left-1/2 -translate-x-1/2",
        )}
        style={{ color: CYAN }}
      >
        {label}
      </span>
    </div>
  );
}
