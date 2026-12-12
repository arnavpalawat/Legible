import { useMemo, useState } from "react";
import { StepDots } from "../components/Crop";
import { Terminal } from "../components/Terminal";
import { cx, Empty, ScreenTitle, taskName } from "../components/ui";
import { fmtK, fmtS, fmtSteps, fmtUsd } from "../lib";
import { useApp } from "../state";
import type { Run, StoreChannel } from "../types";

const CHANNELS = [
  { id: "browser", label: "browser", blurb: "reads the page, like a person would" },
  { id: "mcp", label: "store MCP", blurb: "asks the store directly" },
] as const;

function Lane(props: {
  label: string;
  blurb: string;
  stats: StoreChannel | null;
  runs: Run[];
  selected: string | null;
  onPick: (r: Run) => void;
}) {
  const { label, blurb, stats, runs, selected, onPick } = props;
  return (
    <section aria-label={`${label} runs`} className="min-w-0">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
        <div>
          <h2 className="text-h3 font-[600] text-fg">{label}</h2>
          <p className="mt-1 text-ui text-fg-3">{blurb}</p>
        </div>
        {stats && (
          <p className="flex items-center gap-3">
            <StepDots n={stats.median_turns} size={14} gap={6} />
            <span className="tnum text-h3 font-[600] text-fg">{fmtSteps(stats.median_turns)}</span>
            <span className="text-ui text-fg-3">median steps</span>
          </p>
        )}
      </div>
      <ul className="mt-5">
        {runs.map((r) => {
          const on = r.id === selected;
          return (
            <li key={r.id}>
              <button
                type="button"
                aria-pressed={on}
                onClick={() => onPick(r)}
                className={cx(
                  "group grid w-full grid-cols-[minmax(9rem,13rem)_1fr_auto] items-center gap-4 rounded-[8px] px-3 py-2.5 text-left transition-colors",
                  on ? "bg-hover" : "hover:bg-hover/60",
                )}
              >
                <span className="truncate font-mono text-mono text-fg-2">
                  {r.task}
                  <span className="text-fg-3"> #{r.repeat + 1}</span>
                </span>
                <StepDots n={r.steps.length || r.turns} size={12} gap={6} className={cx("transition-opacity", !on && selected && "opacity-60 group-hover:opacity-100")} />
                <span className="tnum flex items-center gap-3 font-mono text-mono">
                  <span className="text-fg">{r.steps.length || r.turns}</span>
                  <span className={r.success ? "text-agent" : "text-fg"}>{r.success ? "✓" : "✕"}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export default function Runs() {
  const { report, runIds, setRunIds } = useApp();
  const runs = useMemo(() => {
    const all = report?.agent.runs ?? [];
    const shown = runIds ? all.filter((r) => runIds.includes(r.id)) : all;
    // same task order in both lanes, so rows compare across
    return [...shown].sort((a, b) => a.task.localeCompare(b.task) || a.repeat - b.repeat);
  }, [report, runIds]);
  const [picked, setPicked] = useState<string | null>(null);
  const [replays, setReplays] = useState(0);
  if (!report) return null;

  const current = runs.find((r) => r.id === picked) ?? runs.find((r) => r.channel === "browser") ?? runs[0] ?? null;
  const { browser, mcp } = report.bench;

  return (
    <div>
      <ScreenTitle title="Agent runs.">
        {runIds ? "The benchmark runs that clicked this element" : "Every benchmark run"} on {report.store.name}. Each dot is one step the AI shopper took to get a checkout link.
        Pick a run to replay it.
      </ScreenTitle>

      {browser && mcp && (
        <dl className="shell mt-12 grid grid-cols-2 gap-x-8 gap-y-8 md:grid-cols-4">
          {[
            ["steps, median", fmtSteps(mcp.median_turns), fmtSteps(browser.median_turns)],
            ["tokens, mean", fmtK(mcp.mean_tokens), fmtK(browser.mean_tokens)],
            ["time, median", fmtS(mcp.median_seconds), fmtS(browser.median_seconds)],
            [`cost, all ${mcp.runs} runs`, fmtUsd(mcp.cost_usd), fmtUsd(browser.cost_usd)],
          ].map(([k, a, b]) => (
            <div key={k}>
              <dt className="font-mono text-mono text-fg-3">{k}</dt>
              <dd className="mt-2 flex items-baseline gap-2">
                <span className="tnum text-[40px] leading-none font-[600] tracking-[-0.04em] text-fg">{a}</span>
                <span className="tnum text-ui text-fg-3">vs {b}</span>
              </dd>
              <dd className="mt-1 text-cap text-fg-3">store MCP vs browser</dd>
            </div>
          ))}
        </dl>
      )}

      {runIds && (
        <p className="shell mt-8 text-ui text-fg-2">
          Showing {runs.length} matching {runs.length === 1 ? "run" : "runs"}.{" "}
          <button type="button" onClick={() => setRunIds(null)} className="text-fg underline decoration-line-2 underline-offset-4 hover:decoration-fg">
            Show all runs
          </button>
        </p>
      )}

      {runs.length === 0 ? (
        <div className="shell">
          <Empty title="No AI shopper runs were recorded for this store." />
        </div>
      ) : (
        <div className="shell mt-16 grid gap-12 lg:grid-cols-12 lg:gap-10">
          <div className="space-y-14 lg:col-span-7">
            {CHANNELS.map((c) => (
              <Lane
                key={c.id}
                label={c.label}
                blurb={c.blurb}
                stats={report.bench[c.id]}
                runs={runs.filter((r) => r.channel === c.id)}
                selected={current?.id ?? null}
                onPick={(r) => {
                  setPicked(r.id);
                  setReplays((n) => n + 1);
                }}
              />
            ))}
          </div>
          <div className="lg:col-span-5">
            {current && (
              <div className="lg:sticky lg:top-24">
                <Terminal
                  key={current.id}
                  run={current}
                  title={
                    <>
                      {current.channel === "mcp" ? "store MCP" : "browser"}{" "}
                      <span className="text-fg-3">/ {taskName(current.task).toLowerCase()} #{current.repeat + 1}</span>
                    </>
                  }
                  play={replays > 0}
                  beat={320}
                  delay={120}
                  replayKey={replays}
                />
                <p className="mt-3 font-mono text-mono text-fg-3">
                  {fmtUsd(current.cost_usd)} for this run
                </p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
