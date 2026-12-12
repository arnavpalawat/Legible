import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  CopyButton,
  Disclosure,
  Empty,
  ExternalLink,
  Icon,
  Odometer,
  ScreenHeader,
  cx,
  storeTaskName,
} from "../components/ui";
import { fmtSeconds, fmtTokens, fmtTurns, ratio } from "../data";
import { useApp } from "../state";
import type { ChannelTotals, Run, Step } from "../types";

type Channel = Run["channel"];
type ChannelFilter = "all" | Channel;

const channels = [
  { value: "all", label: "All" },
  { value: "browser", label: "Browser" },
  { value: "mcp", label: "MCP" },
] as const;

const numberFormat = new Intl.NumberFormat("en-US", {
  maximumFractionDigits: 2,
});

const fmtCost = (value: number) => `$${value.toFixed(4)}`;

const focusRing =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

type Metric = {
  key: "median_turns" | "mean_tokens" | "median_seconds" | "cost_usd";
  label: string;
  format: (value: number) => string;
};

function Comparison({
  browser,
  mcp,
  scope,
}: {
  browser: ChannelTotals | null;
  mcp: ChannelTotals | null;
  scope: string;
}) {
  const { firstView } = useApp();

  if (!browser || !mcp) {
    return <Empty title="A channel comparison isn't available for this store." />;
  }

  const equalRuns = browser.runs === mcp.runs;
  const metrics: Metric[] = [
    { key: "median_turns", label: "Median turns", format: (n) => n.toFixed(1) },
    { key: "mean_tokens", label: "Mean tokens per run", format: (n) => numberFormat.format(n) },
    { key: "median_seconds", label: "Median time", format: (n) => `${n.toFixed(2)}s` },
    {
      key: "cost_usd",
      label: equalRuns ? `Total cost (${browser.runs} runs)` : "Total cost",
      format: fmtCost,
    },
  ];

  const columns = [
    { channel: "browser", label: "Browser", data: browser },
    { channel: "mcp", label: "MCP", data: mcp },
  ] as const;

  return (
    <div className="overflow-hidden rounded-surface border border-line bg-surface">
      <table className="w-full table-fixed border-collapse text-left text-data tabular-nums">
        <caption className="sr-only">
          {scope}: browser and MCP benchmark comparison. Each bar is scaled from zero
          to the larger value in its row.
        </caption>
        <colgroup>
          <col className="w-[34%] sm:w-[28%] lg:w-1/4" />
          <col />
          <col />
        </colgroup>
        <thead>
          <tr className="border-b border-line">
            <th
              scope="col"
              className="px-3 py-4 font-[600] text-ink-2 [overflow-wrap:anywhere] sm:px-5 lg:px-6"
            >
              {scope}
            </th>
            {columns.map(({ channel, label }) => (
              <th
                key={channel}
                scope="col"
                className={cx(
                  "border-l border-line px-3 py-4 text-body font-[650] sm:px-5 lg:px-6",
                  channel === "mcp" ? "text-shopper" : "text-ink",
                )}
              >
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {metrics.map(({ key, label, format }) => {
            const max = Math.max(browser[key], mcp[key]);
            return (
              <tr key={key} className="border-b border-line">
                <th
                  scope="row"
                  className="px-3 py-3.5 font-[500] text-ink-2 sm:px-5 lg:px-6"
                >
                  {label}
                </th>
                {columns.map(({ channel, data }) => (
                  <td
                    key={channel}
                    className="border-l border-line px-3 py-3.5 sm:px-5 lg:px-6"
                  >
                    <div className="grid min-w-0 gap-2 sm:grid-cols-[5.5rem_minmax(0,1fr)] sm:items-center lg:grid-cols-[6rem_minmax(0,1fr)] lg:gap-5">
                      <Odometer
                        value={format(data[key])}
                        animate={firstView}
                        className="text-body font-[600] text-ink tabular-nums"
                      />
                      <div aria-hidden="true" className="h-1.5 w-full rounded-full bg-hover">
                        <div
                          className={cx(
                            "h-full rounded-full",
                            channel === "mcp" ? "bg-shopper" : "bg-ink-3",
                          )}
                          style={{ width: `${ratio(data[key], max) * 100}%` }}
                        />
                      </div>
                    </div>
                    {key === "cost_usd" && !equalRuns && (
                      <span className="mt-1 block text-annot text-ink-2">
                        ({data.runs} runs)
                      </span>
                    )}
                  </td>
                ))}
              </tr>
            );
          })}
          <tr>
            <th scope="row" className="px-3 py-4 font-[500] text-ink-2 sm:px-5 lg:px-6">
              Successful runs
            </th>
            {columns.map(({ channel, data }) => (
              <td key={channel} className="border-l border-line px-3 py-4 sm:px-5 lg:px-6">
                <Odometer
                  value={`${data.successes} of ${data.runs}`}
                  animate={firstView}
                  className="text-body font-[600] text-ink tabular-nums"
                />
              </td>
            ))}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function ChannelTag({ channel }: { channel: Channel }) {
  return (
    <span
      className={cx(
        "inline-flex shrink-0 items-center rounded-badge px-2 py-0.5 text-compact font-[600]",
        channel === "mcp" ? "bg-shopper-tint text-shopper" : "bg-hover text-ink-2",
      )}
    >
      {channel === "mcp" ? "MCP" : "Browser"}
    </span>
  );
}

function Outcome({ run }: { run: Run }) {
  return (
    <span
      className={cx(
        "text-annot font-[550] [overflow-wrap:anywhere]",
        run.success ? "text-success" : "text-failure",
      )}
    >
      {run.success ? "Reached checkout" : run.failure ? `Failed: ${run.failure}` : "Failed"}
    </span>
  );
}

function RunStep({ step }: { step: Step }) {
  const isMcp = step.channel === "mcp";
  const sameToolLabel = step.label === step.tool;

  return (
    <li
      value={step.n}
      className="py-3 pl-2 text-data marker:font-[600] marker:text-ink-3"
    >
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {sameToolLabel ? (
          <code className="font-mono text-tech font-[500] text-ink">{step.tool}</code>
        ) : (
          <span className="text-body font-[600] text-ink">{step.label}</span>
        )}
        {isMcp && (
          <span className="rounded-badge bg-shopper-tint px-2 py-0.5 text-compact font-[600] text-shopper">
            Store MCP
          </span>
        )}
      </div>
      {!sameToolLabel && (
        <code className="mt-0.5 block font-mono text-tech text-ink-2">{step.tool}</code>
      )}
      {step.clicked?.trim() && (
        <p className="mt-1 whitespace-pre-wrap text-data text-ink">
          Clicked “{step.clicked}”
        </p>
      )}
      {step.url_after?.trim() && (
        <p className="mt-1 font-mono text-tech text-ink-2 [overflow-wrap:anywhere]">
          {step.url_after}
        </p>
      )}
    </li>
  );
}

function RunInspector({ run }: { run: Run }) {
  const stats = [
    { label: "Turns", value: fmtTurns(run.turns) },
    { label: "Tokens", value: numberFormat.format(run.tokens) },
    { label: "Time", value: fmtSeconds(run.seconds) },
    { label: "Cost", value: fmtCost(run.cost_usd) },
  ];

  return (
    <article
      id="run-inspector"
      aria-labelledby="run-inspector-title"
      className="min-w-0 p-4 [overflow-wrap:anywhere] motion-safe:transition-opacity motion-safe:duration-100 motion-safe:ease-out motion-safe:starting:opacity-0 sm:p-6 md:min-h-[30rem]"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 id="run-inspector-title" className="text-pane font-[650] text-ink">
          {storeTaskName(run.task)}
        </h3>
        <ChannelTag channel={run.channel} />
      </div>

      <blockquote className="mt-4 max-w-[72ch] whitespace-pre-wrap text-body text-ink">
        “{run.prompt}”
      </blockquote>

      <div className="mt-4">
        <Outcome run={run} />
        <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
          {stats.map(({ label, value }) => (
            <div key={label}>
              <dt className="text-annot text-ink-2">{label}</dt>
              <dd className="mt-0.5 text-body font-[600] text-ink tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
      </div>

      <div className="mt-5 border-y border-line py-4">
        {run.checkout?.trim() ? (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="text-control font-[600] text-ink">Checkout link</h4>
              <CopyButton text={run.checkout} label="Copy checkout link" />
            </div>
            <ExternalLink
              href={run.checkout}
              className={cx(
                "mt-2 inline-flex max-w-full items-start gap-1.5 rounded-badge text-accent hover:underline",
                focusRing,
              )}
            >
              <span className="min-w-0 font-mono text-tech [overflow-wrap:anywhere]">
                {run.checkout}
              </span>
            </ExternalLink>
          </>
        ) : (
          <p className="text-data text-ink-2">No checkout link was recorded for this run.</p>
        )}
      </div>

      <h4 className="mt-5 text-body font-[600] text-ink">Steps</h4>
      {run.steps.length > 0 ? (
        <ol
          aria-label="Recorded steps"
          tabIndex={0}
          className={cx(
            "mt-1 max-h-[min(44vh,26rem)] list-outside list-decimal divide-y divide-line overflow-y-auto rounded-badge pr-3 pl-7 tabular-nums",
            focusRing,
          )}
        >
          {run.steps.map((step) => (
            <RunStep key={step.n} step={step} />
          ))}
        </ol>
      ) : (
        <p className="mt-2 text-data text-ink-2">No steps were saved for this run.</p>
      )}

      {run.channel === "mcp" && (
        <p className="mt-4 border-t border-line pt-4 text-data text-ink-2">
          AI shoppers never pay. The store's MCP returns a checkout link; the person completes payment.
        </p>
      )}
    </article>
  );
}

function RunHistory({ runs }: { runs: Run[] }) {
  const { runIds, setRunIds } = useApp();
  const [channel, setChannel] = useState<ChannelFilter>("all");
  const [task, setTask] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const selectedRef = useRef<HTMLLabelElement>(null);

  const tasks = Array.from(new Set(runs.map((run) => run.task)));
  const matchingIds = runIds === null ? null : new Set(runIds);
  const visible = runs.filter(
    (run) =>
      (!matchingIds || matchingIds.has(run.id)) &&
      (channel === "all" || run.channel === channel) &&
      (!task || run.task === task),
  );
  const selected = visible.find((run) => run.id === selectedId) ?? visible[0];

  useEffect(() => {
    if (runIds === null) return;
    headingRef.current?.focus({ preventScroll: true });
    headingRef.current?.scrollIntoView({ block: "start" });
  }, [runIds]);

  // Keep the selection in view without moving the surrounding document.
  useLayoutEffect(() => {
    const list = listRef.current;
    const row = selectedRef.current;
    if (!list || !row) return;
    const top = row.offsetTop;
    const bottom = top + row.offsetHeight;
    if (top < list.scrollTop) list.scrollTop = top;
    else if (bottom > list.scrollTop + list.clientHeight) {
      list.scrollTop = bottom - list.clientHeight;
    }
  }, [selected?.id, channel, task, runIds]);

  return (
    <section aria-labelledby="run-history-title" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h2
          id="run-history-title"
          ref={headingRef}
          tabIndex={-1}
          className="scroll-mt-24 text-section font-[650] text-ink outline-none"
        >
          Run history
        </h2>
        {runs.length > 0 && (
          <div className="flex max-w-full flex-wrap items-center gap-3">
            <div
              role="radiogroup"
              aria-label="Channel"
              className="inline-flex rounded-control border border-line bg-surface p-1"
            >
              {channels.map(({ value, label }) => (
                <label key={value} className="relative cursor-pointer">
                  <input
                    type="radio"
                    name="run-channel"
                    value={value}
                    checked={channel === value}
                    onChange={() => setChannel(value)}
                    className="peer sr-only"
                  />
                  <span className="block rounded-badge px-3 py-1.5 text-control font-[600] text-ink-2 hover:bg-hover peer-checked:bg-accent-tint peer-checked:text-accent peer-focus-visible:outline-2 peer-focus-visible:outline-accent">
                    {label}
                  </span>
                </label>
              ))}
            </div>
            <select
              aria-label="Task"
              value={task}
              onChange={(event) => setTask(event.target.value)}
              className={cx(
                "h-10 max-w-full min-w-0 cursor-pointer rounded-control border border-line bg-surface px-3 text-control font-[600] text-ink hover:border-ink-3",
                focusRing,
              )}
            >
              <option value="">All tasks</option>
              {tasks.map((name) => (
                <option key={name} value={name}>{storeTaskName(name)}</option>
              ))}
            </select>
          </div>
        )}
      </div>

      {runIds !== null && (
        <button
          type="button"
          onClick={() => {
            if (selected) setSelectedId(selected.id);
            setRunIds(null);
            headingRef.current?.focus({ preventScroll: true });
          }}
          className={cx(
            "inline-flex max-w-full items-center gap-3 rounded-control bg-accent-tint px-3 py-2 text-left text-control font-[550] text-accent",
            focusRing,
          )}
        >
          <span>
            Showing {visible.length} {visible.length === 1 ? "run" : "runs"} that clicked this element
          </span>
          <span className="sr-only">Clear element filter</span>
          <Icon.close className="shrink-0" />
        </button>
      )}

      {!selected ? (
        <div role="status" className="rounded-surface border border-line bg-surface">
          <Empty
            title={
              runs.length === 0
                ? "No AI shopper runs were recorded for this store."
                : "No runs match these filters."
            }
          />
        </div>
      ) : (
        <div className="grid min-w-0 overflow-hidden rounded-surface border border-line bg-surface md:grid-cols-[minmax(17rem,2fr)_minmax(0,3fr)]">
          <div className="relative min-w-0 border-b border-line md:border-r md:border-b-0">
            <div
              ref={listRef}
              role="radiogroup"
              aria-label="Recorded runs"
              className="relative max-h-80 divide-y divide-line overflow-y-auto md:absolute md:inset-0 md:max-h-none"
            >
              {visible.map((run) => {
                const active = run.id === selected.id;
                return (
                  <label
                    key={run.id}
                    ref={active ? selectedRef : undefined}
                    className="relative block cursor-pointer"
                  >
                    <input
                      type="radio"
                      name="selected-run"
                      value={run.id}
                      checked={active}
                      onChange={() => setSelectedId(run.id)}
                      aria-controls="run-inspector"
                      className="peer sr-only"
                    />
                    <span className="block border-l-[3px] border-transparent px-4 py-4 hover:bg-hover peer-checked:border-accent peer-checked:bg-accent-tint peer-focus-visible:outline-2 peer-focus-visible:-outline-offset-2 peer-focus-visible:outline-accent lg:px-5">
                      <span className="flex items-start justify-between gap-3">
                        <span className="min-w-0 text-body font-[600] text-ink [overflow-wrap:anywhere]">
                          {storeTaskName(run.task)}
                        </span>
                        <ChannelTag channel={run.channel} />
                      </span>
                      <span className="mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-data text-ink-2 tabular-nums">
                        <span className="text-ink-3">r{run.repeat + 1}</span>
                        <span>{fmtTurns(run.turns)} {run.turns === 1 ? "turn" : "turns"}</span>
                        <span>{fmtTokens(run.tokens)} tokens</span>
                      </span>
                      <span className="mt-1 block"><Outcome run={run} /></span>
                    </span>
                  </label>
                );
              })}
            </div>
          </div>
          <RunInspector key={selected.id} run={selected} />
        </div>
      )}
    </section>
  );
}

export default function Runs() {
  const { report, index } = useApp();
  if (!report) return null;

  const { browser, mcp } = report.bench;
  const model = browser?.model;

  return (
    <div className="space-y-8 pb-12">
      <ScreenHeader
        title="How AI shoppers reached checkout"
        subtitle="Compare browser and MCP runs, then inspect the steps behind each result."
      />

      <section aria-label="Channel comparison" className="space-y-1">
        <div className="pb-3">
        <Comparison browser={browser} mcp={mcp} scope={report.store.name} />
        </div>
        <Disclosure summary="Across all stores">
          <Comparison
            browser={index.bench.overall.browser}
            mcp={index.bench.overall.mcp}
            scope="All stores"
          />
        </Disclosure>
        <Disclosure summary="Benchmark details">
          <div className="max-w-[85ch] space-y-4 text-body text-ink-2 [overflow-wrap:anywhere]">
            {model && (
              <p>
                <span className="font-[600] text-ink">Model:</span>{" "}
                <span className="font-mono text-tech">{model}</span>, the same for browser and MCP runs.
              </p>
            )}
            <ul className="list-disc space-y-2 pl-5 marker:text-ink-3">
              {index.bench.notes.map((note, i) => (
                <li key={i} className="whitespace-pre-wrap">{note}</li>
              ))}
            </ul>
            <p><span className="font-[600] text-ink">Source:</span> {index.bench.source}</p>
          </div>
        </Disclosure>
      </section>

      <RunHistory key={report.store.slug} runs={report.agent.runs} />
    </div>
  );
}
