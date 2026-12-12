// The hero: the store page, full width, seen two ways at once. Left of the handle: predicted gaze heat
// (Foveacast) fades in. Over the page: the AI shopper's browser path draws in, numbered steps down a rail on
// the right, landing on the elements it picked. The viewport pans with the path, then hands control back.
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { assetUrl } from "../data";
import { clickStep, pagePx, pickRace } from "../lib";
import type { Report, Run } from "../types";
import { cx, Icon, useReducedMotion } from "./ui";

type Pt = { x: number; y: number };

const STEP_WORD: Record<string, string> = {
  browser_navigate: "open page",
  browser_snapshot: "read page",
  browser_click: "click",
  browser_find: "find on page",
  browser_evaluate: "run script",
  browser_run_code_unsafe: "run code",
};

interface Geometry {
  rail: { n: number; word: string; at: Pt }[];
  targets: { n: number | null; text: string; picked: number; runs: number; box: { x: number; y: number; w: number; h: number }; at: Pt }[];
  run: Run | null;
  /** polyline per branch, in page px */
  branches: Pt[][];
  endY: number;
}

function bezier(a: Pt, b: Pt, c: Pt, d: Pt, n = 24): Pt[] {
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
    const { w: W, h: H } = pagePx(report);
    const runs = report.agent.runs;
    const clicks = report.agent.clicks.filter((c) => c.bbox && c.bbox.w > 0);
    const railX = W - 44;
    const top = 44;

    const targets = clicks.map((c) => ({
      n: clickStep(c, runs, report.store.url),
      text: c.text.trim() || "element",
      picked: c.on_success + c.on_failure || c.n_clicks,
      runs: c.runs.length,
      box: c.bbox,
      at: { x: c.bbox.x + c.bbox.w - 26, y: c.bbox.y + c.bbox.h / 2 },
    }));

    // The rail shows the steps before the pick, from the run behind the most-picked element.
    const lead = clicks[0] ? runs.find((r) => clicks[0].runs.includes(r.id)) ?? null : pickRace(runs)?.browser ?? null;
    const pickN = targets[0]?.n ?? null;
    const railSteps = (lead?.steps ?? []).filter((s) => pickN === null || s.n < pickN);

    const minTargetY = targets.length ? Math.min(...targets.map((t) => t.at.y)) : 0;
    const railEnd = targets.length
      ? Math.max(top + 60 * Math.max(railSteps.length - 1, 1), minTargetY - 220)
      : Math.min(H - 60, top + 96 * Math.max(railSteps.length - 1, 1));
    const gap = railSteps.length > 1 ? (railEnd - top) / (railSteps.length - 1) : 0;
    const rail = railSteps.map((s, i) => ({ n: s.n, word: STEP_WORD[s.tool] ?? s.label.toLowerCase(), at: { x: railX, y: top + i * gap } }));

    const railPts: Pt[] = rail.length ? [rail[0].at, rail[rail.length - 1].at] : [{ x: railX, y: top }];
    const from = railPts[railPts.length - 1];
    const branches = targets.length
      ? targets.map((t) => [
          ...railPts,
          ...bezier(from, { x: from.x, y: from.y + (t.at.y - from.y) * 0.7 }, { x: t.at.x + 120, y: t.at.y }, t.at),
        ])
      : [railPts];

    const endY = targets.length ? Math.max(...targets.map((t) => t.box.y + t.box.h)) : rail.length ? rail[rail.length - 1].at.y : 0;
    return { rail, targets, run: lead, branches, endY };
  }, [report]);
}

/** Cumulative length along a polyline, and the prefix of it up to length L. */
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

export default function Stage(props: { report: Report; play: boolean; className?: string; heightClass?: string }) {
  const { report, play, className, heightClass = "h-[clamp(380px,calc(100vh-330px),620px)]" } = props;
  const { w: W, h: H } = pagePx(report);
  const geo = useGeometry(report);
  const reduced = useReducedMotion();
  const hasGaze = !!report.images.gaze;

  const viewport = useRef<HTMLDivElement>(null);
  const [vw, setVw] = useState(0);
  const [vh, setVh] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [p, setP] = useState(play && !reduced ? 0 : 1);
  const [split, setSplit] = useState(50);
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

  // Where the viewport should sit for a given progress: follow the head of the path, then settle on the targets.
  const scrollFor = useCallback(
    (prog: number) => {
      if (!vw || !vh) return 0;
      const endCenter = geo.targets.length
        ? (Math.min(...geo.targets.map((t) => t.box.y)) + geo.endY) / 2
        : 0;
      const settle = geo.targets.length ? endCenter * scale - vh * 0.68 : 0;
      const pathP = clamp((prog - 0.12) / 0.7);
      const eased = 1 - Math.pow(1 - pathP, 3);
      const y = eased * settle;
      return clamp(y, 0, H * scale - vh);
    },
    [geo, scale, vw, vh, H],
  );

  // The one orchestrated moment.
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

  const gazeOpacity = clamp(p / 0.14);
  const pathP = clamp((p - 0.12) / 0.7);
  const lengths = geo.branches.map(lengthOf);
  const railLen = geo.rail.length > 1 ? Math.abs(geo.rail[geo.rail.length - 1].at.y - geo.rail[0].at.y) : 0;
  const maxLen = Math.max(1, ...lengths);
  const drawn = geo.branches.map((b) => prefix(b, pathP * maxLen));
  const headY = drawn.length ? Math.max(...drawn.map((d) => d[d.length - 1]?.y ?? 0)) : 0;
  const scanOn = p > 0.12 && p < 0.9 && !reduced;

  // drag the handle
  const dragging = useRef(false);
  const onPointer = (e: RPointerEvent<HTMLDivElement>) => {
    if (!dragging.current || !viewport.current) return;
    const r = viewport.current.getBoundingClientRect();
    setSplit(clamp(((e.clientX - r.left) / r.width) * 100, 4, 96));
  };

  const pct = (v: number, of: number) => `${(v / of) * 100}%`;

  return (
    <figure className={cx("relative", className)}>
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

            {/* scan line: the agent reading the page */}
            {scanOn && (
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-x-0 h-24 -translate-y-full"
                style={{
                  top: pct(headY, H),
                  background: "linear-gradient(to bottom, transparent, color-mix(in srgb, var(--agent) 14%, transparent))",
                  borderBottom: "1px solid color-mix(in srgb, var(--agent) 70%, transparent)",
                }}
              />
            )}

            <svg
              aria-hidden="true"
              className="pointer-events-none absolute inset-0 size-full"
              viewBox={`0 0 ${W} ${H}`}
              preserveAspectRatio="none"
            >
              {drawn.map((pts, i) => (
                <polyline
                  key={i}
                  points={pts.map((q) => `${q.x},${q.y}`).join(" ")}
                  fill="none"
                  stroke="var(--agent)"
                  strokeWidth={2}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  vectorEffect="non-scaling-stroke"
                  style={{ filter: "drop-shadow(0 0 6px color-mix(in srgb, var(--agent) 70%, transparent))" }}
                />
              ))}
              {geo.targets.map((t, i) => {
                const on = pathP >= 0.999 || (lengths[i] && pathP * maxLen >= lengths[i]);
                return (
                  <rect
                    key={i}
                    x={t.box.x - 6}
                    y={t.box.y - 6}
                    width={t.box.w + 12}
                    height={t.box.h + 12}
                    rx={14}
                    fill="none"
                    stroke="var(--agent)"
                    strokeWidth={2}
                    vectorEffect="non-scaling-stroke"
                    opacity={on ? 1 : 0}
                    style={{ transition: "opacity 300ms" }}
                  />
                );
              })}
            </svg>

            {/* rail dots */}
            {geo.rail.map((s, i) => {
              const frac = railLen ? (s.at.y - geo.rail[0].at.y) / maxLen : 0;
              const on = pathP >= frac - 0.0001 && (p > 0.12 || reduced || !playing);
              return (
                <Dot key={i} n={s.n} at={s.at} W={W} H={H} on={on} label={s.word} side="left" />
              );
            })}
            {geo.targets.map((t, i) => {
              const on = !!lengths[i] && pathP * maxLen >= lengths[i] - 1;
              return (
                <Dot
                  key={`t${i}`}
                  n={t.n}
                  at={t.at}
                  W={W}
                  H={H}
                  on={on || pathP >= 0.999}
                  big
                  label={`${t.text}, picked in ${t.picked} ${t.picked === 1 ? "run" : "runs"}`}
                  side="above"
                />
              );
            })}
          </div>
        </div>

        {/* fixed overlays (do not scroll with the page) */}
        {hasGaze && (
          <>
            <div
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0 w-px bg-fg/80 shadow-[0_0_0_1px_rgba(0,0,0,.25)]"
              style={{ left: `${split}%` }}
            />
            <div
              role="slider"
              tabIndex={0}
              aria-label="Split between predicted gaze and the clean page"
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={Math.round(split)}
              aria-valuetext={`Predicted gaze covers ${Math.round(split)}% of the page width`}
              onPointerDown={(e) => {
                dragging.current = true;
                (e.target as HTMLElement).setPointerCapture?.(e.pointerId);
              }}
              onPointerMove={onPointer}
              onPointerUp={() => (dragging.current = false)}
              onKeyDown={(e) => {
                if (e.key === "ArrowLeft") setSplit((s) => clamp(s - 5, 4, 96));
                if (e.key === "ArrowRight") setSplit((s) => clamp(s + 5, 4, 96));
                if (e.key === "Home") setSplit(4);
                if (e.key === "End") setSplit(96);
              }}
              className="absolute top-1/2 grid size-10 -translate-x-1/2 -translate-y-1/2 touch-none place-items-center rounded-full bg-fg text-bg shadow-[0_4px_24px_rgba(0,0,0,.45)] transition-transform hover:scale-105 active:scale-95"
              style={{ left: `${split}%` }}
            >
              <svg width="18" height="18" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M6.5 5 2.5 9l4 4M11.5 5l4 4-4 4" />
              </svg>
            </div>
          </>
        )}

        <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 bottom-0 h-20 bg-gradient-to-t from-black/45 to-transparent" />
        {hasGaze && split > 18 && (
          <SideTag side="human" style={{ right: `calc(${100 - split}% + 14px)` }} />
        )}
        {split < 82 && <SideTag side="agent" style={{ left: hasGaze ? `calc(${split}% + 14px)` : "14px" }} />}
      </div>

      <figcaption className="mt-4 flex flex-wrap items-baseline justify-between gap-x-8 gap-y-2 font-mono text-mono">
        <span className="text-fg-3">
          {hasGaze ? (
            <>
              <span className="text-human">predicted gaze (Foveacast)</span>, first {report.images.gaze_window ?? "3s"} of viewing
            </>
          ) : (
            "no gaze prediction for this page"
          )}
          <span className="mx-3 text-line-2">/</span>
          <span className="text-agent">AI shopper path</span>
          {geo.run ? `, browser run, ${geo.run.model}` : ""}
          {!geo.targets.length && geo.rail.length > 0 && ", no picked element on this capture"}
        </span>
        {!reduced && (
          <button
            type="button"
            onClick={() => {
              if (viewport.current) viewport.current.scrollTop = 0;
              userScrolled.current = false;
              setRunKey((k) => k + 1);
            }}
            className="inline-flex items-center gap-2 text-fg-2 transition-colors hover:text-fg"
          >
            <Icon.replay /> replay
          </button>
        )}
      </figcaption>
    </figure>
  );
}

function SideTag({ side, style }: { side: "human" | "agent"; style: React.CSSProperties }) {
  const human = side === "human";
  return (
    <span
      style={style}
      className="pointer-events-none absolute top-3.5 z-10 inline-flex h-8 items-center gap-2 rounded-full bg-black/75 px-3 text-cap font-[550] whitespace-nowrap text-white backdrop-blur-md"
    >
      <span className={cx("size-2 rounded-full", human ? "bg-[#ff9a3c]" : "bg-[#3be3ff]")} />
      {human ? "People, predicted" : "AI shopper, recorded"}
    </span>
  );
}

function Dot(props: { n: number | null; at: Pt; W: number; H: number; on: boolean; big?: boolean; label: string; side: "left" | "above" }) {
  const { n, at, W, H, on, big, label, side } = props;
  return (
    <div
      className="pointer-events-none absolute"
      style={{ left: `${(at.x / W) * 100}%`, top: `${(at.y / H) * 100}%`, opacity: on ? 1 : 0, transition: "opacity 200ms" }}
    >
      {on && big && (
        <span aria-hidden="true" className="absolute top-1/2 left-1/2 size-7 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-[#3be3ff] [animation:ping_1.6s_var(--ease-out)_3]" />
      )}
      <span
        className={cx(
          "absolute top-1/2 left-1/2 grid -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full bg-[#3be3ff] font-mono font-[700] text-[#041014] shadow-[0_0_0_3px_rgba(6,6,6,.85),0_0_18px_rgba(59,227,255,.7)]",
          big ? "size-7 text-[13px]" : "size-6 text-[12px]",
          on && "dot-land",
        )}
      >
        {n ?? "•"}
      </span>
      <span
        className={cx(
          "absolute rounded-md bg-black/80 px-2 py-1 font-mono text-[12px] leading-4 whitespace-nowrap text-[#3be3ff] backdrop-blur-sm",
          side === "left" ? "top-1/2 right-5 -translate-y-1/2" : "bottom-5 left-1/2 -translate-x-1/2",
        )}
      >
        {label}
      </span>
    </div>
  );
}
