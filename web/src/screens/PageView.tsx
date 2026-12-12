import { useEffect, useMemo, useRef, useState } from "react";
import TribeChart from "../components/TribeChart";
import { assetUrl } from "../data";
import { clickStep, pagePx, plainTitle, rankFixes } from "../lib";
import { useApp } from "../state";
import type { Box, Report } from "../types";
import { cx, ScreenTitle } from "../components/ui";

interface Region {
  id: string;
  kind: "fix" | "pick";
  tag: string;
  label: string;
  box: Box;
  tone: "human" | "agent" | "fg";
}

function useRegions(report: Report): Region[] {
  return useMemo(() => {
    const { w: W, h: H } = pagePx(report);
    const out: Region[] = [];
    rankFixes(report.fixes).forEach((f, i) => {
      if (!f.bbox) return;
      // a region that is most of the page would only frame the whole picture
      if (f.bbox.h > H * 0.6 && f.bbox.w > W * 0.9) return;
      out.push({
        id: `fix:${f.id}`,
        kind: "fix",
        tag: `fix ${i + 1}`,
        label: plainTitle(f),
        box: f.bbox,
        tone: f.affects === "Humans" ? "human" : f.affects === "AI shoppers" ? "agent" : "fg",
      });
    });
    report.agent.clicks.forEach((c, i) => {
      if (!c.bbox?.w) return;
      const n = clickStep(c, report.agent.runs, report.store.url);
      const picked = c.on_success + c.on_failure || c.n_clicks;
      out.push({
        id: `pick:${i}`,
        kind: "pick",
        tag: n ? `step ${n}` : "picked",
        label: `${c.text.trim() || "Element"}, picked in ${picked} ${picked === 1 ? "run" : "runs"}`,
        box: c.bbox,
        tone: "agent",
      });
    });
    return out;
  }, [report]);
}

const toneVar = { human: "var(--human)", agent: "var(--agent)", fg: "var(--fg)" } as const;

function Column(props: {
  report: Report;
  side: "human" | "agent";
  regions: Region[];
  active: string | null;
  setActive: (id: string | null) => void;
}) {
  const { report, side, regions, active, setActive } = props;
  const { w: W, h: H } = pagePx(report);
  const gaze = side === "human" && report.images.gaze;
  const src = assetUrl(report.store.slug, gaze ? report.images.gaze! : (report.images.screenshot ?? "screenshot.jpg"));

  return (
    <div className="min-w-0">
      <div className="sticky top-16 z-20 flex items-center gap-2 bg-bg/90 py-3 backdrop-blur-md">
        <span className={cx("size-2 rounded-full", side === "human" ? "bg-human" : "bg-agent")} />
        <span className="text-ui font-[550] text-fg">{side === "human" ? "People, predicted" : "AI shopper, recorded"}</span>
        <span className="font-mono text-mono text-fg-3">
          {side === "human"
            ? gaze
              ? `gaze (Foveacast), first ${report.images.gaze_window ?? "3s"}`
              : "no gaze prediction for this page"
            : (() => { const b = report.agent.runs.filter((r) => r.channel === "browser"); return `browser runs, ${b.filter((r) => r.success).length}/${b.length} reached checkout`; })()}
        </span>
      </div>
      <div className="relative overflow-hidden rounded-[8px] ring-1 ring-line" style={{ aspectRatio: `${W} / ${H}` }}>
        <img src={src} alt={side === "human" ? `${report.store.name} page with predicted gaze` : `${report.store.name} page`} className="absolute inset-0 size-full" draggable={false} />
        {regions.map((r) => {
          const on = active === r.id;
          const show = r.kind === "fix" || side === "agent" || on;
          if (!show) return null;
          return (
            <div
              key={r.id}
              data-region={r.id}
              onPointerEnter={() => setActive(r.id)}
              onPointerLeave={() => setActive(null)}
              className="absolute transition-[background-color,box-shadow] duration-150"
              style={{
                left: `${(r.box.x / W) * 100}%`,
                top: `${(r.box.y / H) * 100}%`,
                width: `${(r.box.w / W) * 100}%`,
                height: `${(r.box.h / H) * 100}%`,
                borderRadius: 6,
                boxShadow: `inset 0 0 0 ${on ? 2 : 1.5}px ${toneVar[r.tone]}`,
                outline: r.kind === "fix" && !on ? `1px dashed ${toneVar[r.tone]}` : undefined,
                outlineOffset: -1,
                background: on ? `color-mix(in srgb, ${toneVar[r.tone]} 16%, transparent)` : undefined,
              }}
            >
              <span
                className={cx(
                  "absolute -top-2.5 left-1.5 rounded-full px-2 py-0.5 font-mono text-[11px] leading-4 whitespace-nowrap transition-opacity",
                  r.tone === "agent" ? "bg-[#3be3ff] text-[#041014]" : r.tone === "human" ? "bg-[#ff9a3c] text-[#1a0d02]" : "bg-fg text-bg",
                  on || r.kind === "pick" ? "opacity-100" : "opacity-80",
                )}
              >
                {r.tag}
                {on && <span>: {r.label}</span>}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function PageView() {
  const { report, focus, setFocus, go } = useApp();
  const regions = useRegions(report!);
  const [hover, setHover] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const root = useRef<HTMLDivElement>(null);

  // arriving from "Show it on the page"
  useEffect(() => {
    if (focus?.kind !== "fix") return;
    const id = `fix:${focus.fixId}`;
    setPinned(id);
    requestAnimationFrame(() => {
      root.current?.querySelector(`[data-region="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "center" });
    });
    setFocus(null);
  }, [focus, setFocus]);

  if (!report) return null;
  const active = hover ?? pinned;
  const jump = (id: string) => {
    setPinned(id);
    root.current?.querySelector(`[data-region="${CSS.escape(id)}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  };

  return (
    <div>
      <ScreenTitle title="Your page, both ways.">
        The same page at the same scale. On the left, where people are predicted to look first. On the right, what the
        AI shopper picked. Hover a box on either side to find it on the other.
      </ScreenTitle>

      {regions.length > 0 && (
        <div className="shell mt-8 flex flex-wrap gap-2" role="group" aria-label="Regions on this page">
          {regions.map((r) => (
            <button
              key={r.id}
              type="button"
              onClick={() => jump(r.id)}
              onPointerEnter={() => setHover(r.id)}
              onPointerLeave={() => setHover(null)}
              onFocus={() => setHover(r.id)}
              onBlur={() => setHover(null)}
              aria-pressed={pinned === r.id}
              className={cx(
                "inline-flex h-9 items-center gap-2 rounded-full px-3.5 text-cap transition-colors",
                active === r.id ? "bg-fg text-bg" : "bg-hover text-fg-2 hover:text-fg",
              )}
            >
              <span className={cx("size-2 rounded-full", r.tone === "agent" ? "bg-agent" : r.tone === "human" ? "bg-human" : "bg-fg")} />
              <span className="font-mono">{r.tag}</span>
              <span className="max-w-[28ch] truncate">{r.label}</span>
            </button>
          ))}
        </div>
      )}

      {!regions.some((r) => r.kind === "pick") && report.agent.runs.length > 0 && (
        <p className="shell mt-6 text-ui text-fg-2">
          No pick from the browser runs was mapped to an element on this page.{" "}
          <button type="button" onClick={() => go("runs")} className="text-fg underline decoration-line-2 underline-offset-4 hover:decoration-fg">
            See every step in Agent runs
          </button>
          .
        </p>
      )}

      <div ref={root} className="shell mt-6 grid grid-cols-2 gap-4 lg:gap-6">
        <Column report={report} side="human" regions={regions} active={active} setActive={setHover} />
        <Column report={report} side="agent" regions={regions} active={active} setActive={setHover} />
      </div>

      {report.human.tribe && (
        <section aria-labelledby="tribe-title" className="shell mt-28 grid gap-10 lg:grid-cols-12">
          <div className="lg:col-span-4">
            <h2 id="tribe-title" className="text-h2 font-[600] text-fg">
              Predicted brain-region activity, over the scroll.
            </h2>
            <p className="mt-4 text-ui text-fg-2">
              TRIBE v2 predicts how four cortical regions of an average viewer respond as the page scrolls past. Input:{" "}
              {report.human.tribe.stimulus}.
            </p>
          </div>
          <div className="lg:col-span-8">
            <TribeChart tribe={report.human.tribe} />
          </div>
        </section>
      )}

      {report.human.quality && (
        <section aria-labelledby="sources-title" className="shell mt-16">
          <h3 id="sources-title" className="text-ui font-[600] text-fg">Where the people-side signals come from</h3>
          <dl className="mt-3 grid gap-1 text-ui text-fg-2 sm:grid-cols-[8rem_1fr]">
            <dt className="text-fg">Gaze</dt><dd>{report.human.quality.labels.gaze}</dd>
            <dt className="text-fg">Brain response</dt><dd>{report.human.quality.labels.brain}</dd>
            <dt className="text-fg">Scroll</dt><dd>{report.human.quality.labels.scroll}</dd>
          </dl>
        </section>
      )}
    </div>
  );
}
