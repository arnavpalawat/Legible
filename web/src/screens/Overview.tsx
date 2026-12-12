import { useLayoutEffect, useRef, useState } from "react";
import { assetUrl, fmtTurns } from "../data";
import { useApp } from "../state";
import type { Click, Report, StoreChannel } from "../types";
import { TribeChart } from "../components/TribeChart";
import {
  AudienceBadge,
  Disclosure,
  Empty,
  EvidenceLine,
  Icon,
  Odometer,
  ScreenHeader,
  SideLabel,
  Skeleton,
  cx,
} from "../components/ui";

const PREVIEW_HEIGHT = 300;
const channels = ["browser", "mcp"] as const;
const channelNames = { browser: "Browser", mcp: "MCP" };
const tokenFormat = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const timeFormat = new Intl.NumberFormat("en-US", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 2,
});

const focusRing = "focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent";
const textButton = cx(
  "inline-flex min-h-10 items-center rounded-control text-control font-[600] text-accent",
  "hover:underline underline-offset-4",
  focusRing,
);

const outcomes = {
  success: { label: "Successful runs", color: "text-success", border: "border-2 border-solid" },
  failure: { label: "Failed runs", color: "text-failure", border: "border-2 border-dashed" },
  mixed: { label: "Both", color: "text-mixed", border: "border-4 border-double" },
} as const;

function Metric({ value, className }: { value: number | string; className?: string }) {
  const { firstView } = useApp();
  return (
    <Odometer
      value={String(value)}
      animate={firstView}
      className={cx("tabular-nums", className)}
    />
  );
}

function openedPlanDirectly(report: Report): boolean {
  const runs = report.agent.runs.filter((run) => run.channel === "browser");
  const host = report.store.host.toLowerCase();

  return runs.length > 0 && runs.every(({ steps }) => {
    const clicked = steps.some((step) =>
      /^click\b/i.test(step.label.trim()) ||
      /(?:^|[._-])click(?:$|[._-])/i.test(step.tool) ||
      Boolean(step.clicked?.trim()),
    );
    if (clicked) return false;

    return steps.some(({ url_after }) => {
      if (!url_after) return false;
      try {
        const url = new URL(url_after);
        return (url.protocol === "https:" || url.protocol === "http:") &&
          url.host.toLowerCase() !== host;
      } catch {
        return false;
      }
    });
  });
}

function OutcomeMark({ outcome }: { outcome: Click["outcome"] }) {
  if (outcome === "success") return <Icon.check className="size-3.5" />;
  if (outcome === "failure") return <Icon.close className="size-3.5" />;
  return (
    <svg aria-hidden="true" viewBox="0 0 16 16" className="size-3.5" fill="currentColor">
      <circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M8 2.5a5.5 5.5 0 0 0 0 11Z" />
    </svg>
  );
}

function ClickBox({ click, scale, cropY }: { click: Click; scale: number; cropY: number }) {
  const { bbox, outcome } = click;
  const style = outcomes[outcome];
  const top = (bbox.y - cropY) * scale;
  const height = bbox.h * scale;
  if (top >= PREVIEW_HEIGHT || top + height <= 0) return null;

  return (
    <div
      className={cx(
        "pointer-events-none absolute rounded-[3px] border-current",
        "shadow-[0_0_0_1px_var(--color-surface),inset_0_0_0_1px_var(--color-surface)]",
        style.color,
        style.border,
      )}
      style={{ left: bbox.x * scale, top, width: bbox.w * scale, height }}
    >
      <span className="sr-only">{click.text}: {style.label}</span>
      <span
        aria-hidden="true"
        className="absolute right-0 grid size-5 translate-x-1/3 place-items-center rounded-full bg-surface"
        style={{ top: Math.max(-10, -top) }}
      >
        <OutcomeMark outcome={outcome} />
      </span>
    </div>
  );
}

interface PreviewProps {
  report: Report;
  side: "human" | "agent";
  scale: number;
  cropY: number;
  clicks: Click[];
}

function Preview({ report, side, scale, cropY, clicks }: PreviewProps) {
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const [attempt, setAttempt] = useState(0);
  const human = side === "human";
  const { images, store } = report;
  const file = human ? images.gaze : images.screenshot;
  const usable = file && images.width && images.height && (!human || report.human.has_scan);

  const unavailable = human
    ? !report.human.has_scan
      ? "No human prediction is available for this store."
      : "Predicted gaze (Foveacast) is unavailable for this page."
    : "The store screenshot couldn’t be loaded.";

  return (
    <div
      className="relative isolate overflow-hidden rounded-control bg-canvas ring-1 ring-inset ring-line"
      style={{ height: PREVIEW_HEIGHT }}
    >
      {!usable || !file || status === "error" ? (
        <div className="grid h-full place-items-center px-5 text-center">
          <Empty
            title={status === "error" && human ? "The prediction image couldn’t be loaded." : unavailable}
            action={status === "error" ? (
              <button
                type="button"
                className={textButton}
                onClick={() => {
                  setStatus("loading");
                  setAttempt((value) => value + 1);
                }}
              >
                Try again
              </button>
            ) : undefined}
          />
        </div>
      ) : (
        <>
          {(status === "loading" || scale === 0) && (
            <div role="status" className="absolute inset-0">
              <Skeleton className="h-full w-full" />
              <span className="sr-only">
                {human ? "Loading predicted gaze (Foveacast)…" : "Loading the store page…"}
              </span>
            </div>
          )}
          <img
            key={attempt}
            src={assetUrl(store.slug, file)}
            alt={human
              ? `Predicted gaze (Foveacast) on ${store.name}’s page`
              : `${store.name}’s store page`}
            decoding="async"
            draggable={false}
            onLoad={() => setStatus("ready")}
            onError={() => setStatus("error")}
            className={cx(
              "absolute inset-x-0 top-0 block w-full max-w-none select-none",
              (status !== "ready" || scale === 0) && "invisible",
            )}
            style={{
              height: (images.height ?? 0) * scale,
              transform: `translateY(${-cropY * scale}px)`,
            }}
          />
          {!human && status === "ready" && scale > 0 && clicks.map((click, i) => (
            <ClickBox key={i} click={click} scale={scale} cropY={cropY} />
          ))}
        </>
      )}
    </div>
  );
}

function ClickSummary({ report }: { report: Report }) {
  const { go, setRunIds } = useApp();
  const { clicks, click_steps } = report.agent;

  if (!clicks.length) {
    return (
      <div className="text-annot text-ink-2">
        {click_steps > 0 ? (
          <>
            <p>AI shoppers clicked, but the page positions weren't saved.</p>
            <button
              type="button"
              className={textButton}
              onClick={() => { setRunIds(null); go("runs"); }}
            >
              View the recorded steps
            </button>
          </>
        ) : (
          <>
            <p>AI shoppers didn't click on this page.</p>
            {openedPlanDirectly(report) && (
              <p className="mt-1">They opened the plan page directly without clicking on this page.</p>
            )}
          </>
        )}
      </div>
    );
  }

  const present = new Set(clicks.map((click) => click.outcome));
  return (
    <div className="flex flex-wrap gap-x-3 gap-y-1 text-annot text-ink-2">
      {(["success", "failure", "mixed"] as const).filter((key) => present.has(key)).map((key) => (
        <span key={key} className="inline-flex items-center gap-1">
          <span className={outcomes[key].color}><OutcomeMark outcome={key} /></span>
          {outcomes[key].label}
        </span>
      ))}
    </div>
  );
}

function StoreComparison({ bench }: { bench: Report["bench"] }) {
  const available = channels.flatMap((channel) => {
    const data = bench[channel];
    return data ? [{ channel, data }] : [];
  });

  return (
    <div className="mt-4 border-t border-line pt-4">
      {available.length < 2 && (
        <p className="mb-3 text-annot text-ink-2">A channel comparison isn’t available for this store.</p>
      )}
      {available.length > 0 && (
        <div className="grid grid-cols-2 gap-x-4 gap-y-2">
          {available.map(({ channel, data }) => (
            <div key={channel}>
              <h3 className="text-data font-[600] text-ink">{channelNames[channel]}</h3>
              <p className="text-annot text-ink-2">
                <Metric value={data.successes} /> of <Metric value={data.runs} />{" "}
                {data.runs === 1 ? "run" : "runs"} succeeded
              </p>
            </div>
          ))}
          <p className="col-span-full mt-1 text-annot font-[550] text-ink-2">Mean tokens per run</p>
          {available.map(({ channel, data }) => (
            <ChannelValues key={channel} label={channelNames[channel]} data={data} />
          ))}
        </div>
      )}
    </div>
  );
}

function ChannelValues({ label, data }: { label: string; data: StoreChannel }) {
  return (
    <div className="min-w-0">
      <span className="sr-only">{label}, mean tokens per run: </span>
      <Metric value={tokenFormat.format(data.mean_tokens)} className="text-lead font-[650] text-ink" />
      <p className="mt-2 flex flex-wrap gap-x-1 text-annot text-ink-2">
        <span>Median: <Metric value={fmtTurns(data.median_turns)} /> turns</span>
        <span aria-hidden="true">·</span>
        <span><span className="sr-only">Median time: </span><Metric value={`${timeFormat.format(data.median_seconds)}s`} /></span>
      </p>
    </div>
  );
}

function PairedSurface({ report }: { report: Report }) {
  const measure = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const { human, images, agent } = report;
  const pageWidth = images.width ?? 0;
  const pageHeight = images.height ?? 0;

  useLayoutEffect(() => {
    const node = measure.current;
    if (!node) return;
    const update = () => setWidth(node.getBoundingClientRect().width);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  const scale = pageWidth > 0 ? width / pageWidth : 0;
  const placeable = agent.clicks.filter(({ bbox: b }) =>
    [b.x, b.y, b.w, b.h].every(Number.isFinite) &&
    b.w > 0 && b.h > 0 && b.x < pageWidth && b.y < pageHeight &&
    b.x + b.w > 0 && b.y + b.h > 0,
  );
  const first = placeable.reduce<Click | undefined>(
    (best, click) => !best || click.bbox.y < best.bbox.y ? click : best,
    undefined,
  );
  const visibleHeight = scale > 0 ? PREVIEW_HEIGHT / scale : 0;
  const cropY = first && scale > 0
    ? Math.max(0, Math.min(
        first.bbox.y + first.bbox.h / 2 - visibleHeight / 2,
        pageHeight - visibleHeight,
      ))
    : 0;
  const preview = { report, scale, cropY, clicks: placeable };

  return (
    <section aria-label="Visitor comparison" className="min-w-0 rounded-surface border border-line bg-surface">
      <div className="p-4 sm:p-5">
        <div className="relative grid gap-6 md:grid-cols-2 md:gap-8">
          <div aria-hidden="true" className="absolute inset-y-0 left-1/2 hidden w-px bg-line md:block" />
          <section ref={measure} className="min-w-0">
            <h2 className="mb-4 text-pane font-[650]"><SideLabel side="human" /></h2>
            <Preview {...preview} side="human" />
            <h3 className="mt-4 text-body font-[600] text-human">Predicted gaze (Foveacast)</h3>
            {human.has_scan && (
              <>
                <p className="mt-1 max-w-[36ch] text-body text-ink-2">
                  A prediction for an average viewer, not a measurement of your visitors.
                </p>
                <PeopleFixes report={report} />
              </>
            )}
          </section>
          <section className="min-w-0 border-t border-line pt-5 md:border-0 md:pt-0">
            <h2 className="mb-4 text-pane font-[650]"><SideLabel side="agent" /></h2>
            <Preview {...preview} side="agent" />
            <h3 className="mt-4 mb-1 text-body font-[600] text-shopper">Browser clicks</h3>
            <ClickSummary report={report} />
            <StoreComparison bench={report.bench} />
          </section>
        </div>
      </div>
    </section>
  );
}

/** Fixes for people, split by how each was found: a page structure check is not a gaze prediction. */
function PeopleFixes({ report }: { report: Report }) {
  const { go } = useApp();
  const people = report.fixes.filter((fix) => fix.affects === "Humans" || fix.affects === "Both");
  const gaze = people.filter((fix) => fix.sources.includes("foveacast")).length;
  const rules = people.filter((fix) => fix.sources.includes("d1_rule")).length;
  const parts = [
    gaze ? `${gaze} from predicted gaze` : "",
    rules ? `${rules} from page structure ${rules === 1 ? "check" : "checks"}` : "",
  ].filter(Boolean);

  return (
    <div className="mt-4 border-t border-line pt-4">
      <p className="text-data font-[600] text-ink">
        <Metric value={people.length} /> {people.length === 1 ? "fix" : "fixes"} for people
      </p>
      {parts.length > 0 && <p className="mt-0.5 text-annot text-ink-2">{parts.join(", ")}</p>}
      {people.length > 0 && (
        <button
          type="button"
          className={cx("mt-2 rounded-badge text-control font-[600] text-accent hover:underline", focusRing)}
          onClick={() => go("fixes")}
        >
          See the fixes for people
        </button>
      )}
    </div>
  );
}

function FirstFix({ report }: { report: Report }) {
  const { go, setFixId } = useApp();
  const { fixes, shared_count, no_shared_text } = report;
  const first = fixes[0];
  const hasAction = Boolean(first?.fix.trim());
  const hasEvidence = first && (first.evidence.human?.length || first.evidence.agent?.length);

  return (
    <aside aria-labelledby="first-fix-title" className="min-w-0 rounded-surface border border-line bg-surface p-5 sm:p-6">
      <h2 id="first-fix-title" className="text-pane font-[650]">Fix this first</h2>
      {!first ? (
        <p className="mt-4 text-body text-ink-2">No fixes were reported for this store.</p>
      ) : (
        <>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <AudienceBadge affects={first.affects} />
          </div>
          <h3 className="mt-3 text-section font-[650] [overflow-wrap:anywhere]">{first.title}</h3>
          <dl className="mt-5 space-y-4 [overflow-wrap:anywhere]">
            <div>
              <dt className="text-data font-[600]">{hasAction ? "What to change" : "What the check says"}</dt>
              <dd className="mt-1 whitespace-pre-line text-body text-ink-2">{hasAction ? first.fix : first.detail}</dd>
            </div>
            {hasAction && first.detail && (
              <div>
                <dt className="text-data font-[600]">Why</dt>
                <dd className="mt-1 whitespace-pre-line text-body text-ink-2">{first.detail}</dd>
              </div>
            )}
          </dl>
          {Boolean(hasEvidence) && (
            <div className="mt-5 space-y-2 border-t border-line pt-4 [overflow-wrap:anywhere]">
              <h4 className="text-data font-[600]">Evidence</h4>
              {(["human", "agent"] as const).map((side) =>
                first.evidence[side]?.map((text, index) => (
                  <EvidenceLine key={`${side}-${index}`} side={side} text={text} />
                )),
              )}
            </div>
          )}
          <button
            type="button"
            className={cx(
              "mt-6 min-h-11 w-full rounded-control bg-accent px-4 py-2",
              "text-control font-[600] text-on-accent hover:brightness-105",
              focusRing,
            )}
            onClick={() => { setFixId(first.id); go("fixes"); }}
          >
            Review all fixes (<Metric value={fixes.length} />)
          </button>
        </>
      )}
      {shared_count === 0 && no_shared_text && (
        <p className="mt-4 text-annot text-ink-2">{no_shared_text}</p>
      )}
    </aside>
  );
}

function OverallBench() {
  const { index } = useApp();
  return (
    <section aria-labelledby="overall-heading" className="border-y border-line py-5">
      <h2 id="overall-heading" className="text-pane font-[600]">Across all four stores</h2>
      <div className="mt-4 divide-y divide-line">
        {channels.map((channel) => {
          const data = index.bench.overall[channel];
          const metrics = [
            { label: "Mean tokens per run", value: tokenFormat.format(data.mean_tokens) },
            { label: "Median time", value: `${timeFormat.format(data.median_seconds)}s` },
            { label: <>Total cost (<Metric value={data.runs} /> {data.runs === 1 ? "run" : "runs"})</>, value: `$${data.cost_usd.toFixed(4)}` },
            { label: "Median turns", value: fmtTurns(data.median_turns) },
          ];
          return (
            <div key={channel} className="grid items-center gap-4 py-4 first:pt-0 last:pb-0 lg:grid-cols-[minmax(220px,1.3fr)_4fr]">
              <div>
                <h3 className="text-data font-[600]">{channelNames[channel]}</h3>
                <p className="font-mono text-tech text-ink-2 [overflow-wrap:anywhere]">{data.model}</p>
              </div>
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                {metrics.map(({ label, value }, i) => (
                  <div key={i}>
                    <dt className="text-annot text-ink-2">{label}</dt>
                    <dd className="mt-1 text-lead font-[600]"><Metric value={value} /></dd>
                  </div>
                ))}
              </dl>
            </div>
          );
        })}
      </div>
    </section>
  );
}

function CompareAction({ report }: { report: Report }) {
  const { go, setFocus } = useApp();
  const first = report.agent.clicks[0];
  return (
    <button
      type="button"
      className={cx(
        "inline-flex min-h-11 shrink-0 items-center justify-center gap-2 rounded-control border border-accent/50 px-4",
        "text-control font-[600] text-accent hover:bg-accent-tint",
        focusRing,
      )}
      onClick={() => {
        setFocus(first ? { kind: "click", index: 0 } : null);
        go("page");
      }}
    >
      <Icon.target />
      Compare the page side by side
    </button>
  );
}

export default function Overview() {
  const { report } = useApp();
  if (!report) return null;

  return (
    <div className="space-y-8 text-ink">
      <ScreenHeader
        title="Your store has two kinds of visitors: people and AI shoppers"
        subtitle="Here is how each sees your page, and one ranked list of fixes for both."
        aside={<CompareAction report={report} />}
      />
      <div className="grid items-start gap-4 xl:grid-cols-12 xl:gap-6">
        <div className="min-w-0 xl:col-span-8">
          <PairedSurface key={report.store.slug} report={report} />
        </div>
        <div className="min-w-0 xl:col-span-4">
          <FirstFix report={report} />
        </div>
      </div>
      {report.human.tribe !== null && (
        <section aria-label="Predicted brain-region activity" className="rounded-surface border border-line bg-surface px-5 py-4 sm:px-6">
          <Disclosure summary="Predicted brain-region activity (TRIBE v2): a model prediction, not a brain measurement">
            <TribeChart tribe={report.human.tribe} />
          </Disclosure>
        </section>
      )}
      <OverallBench />
    </div>
  );
}
