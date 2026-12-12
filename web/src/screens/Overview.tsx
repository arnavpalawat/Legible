import { useState } from "react";
import Stage from "../components/Stage";
import { Terminal, useInView } from "../components/Terminal";
import { EvidenceSource, evidenceSentence, FixVisual } from "../components/FixVisual";
import { AffectsChip, Caption, CountUp, ExternalLink, Icon, taskName } from "../components/ui";
import { actionFor, fmtK, fmtS, fmtSteps, fmtUsd, fmtX, pickRace, rankFixes } from "../lib";
import { useApp } from "../state";
import type { Report } from "../types";

function HeroNumbers() {
  const { index, firstView } = useApp();
  const { browser, mcp } = index.bench.overall;
  const tokenX = browser.mean_tokens / mcp.mean_tokens;
  const big = "text-[clamp(60px,6.6vw,96px)] leading-[0.82] font-[600] tracking-[-0.06em]";
  const allOk = mcp.successes === mcp.runs && browser.successes === browser.runs;

  return (
    <div>
      <p className="font-mono text-mono text-fg-2">
        AI shoppers, store MCP vs browser <span className="text-fg-3">/ production benchmark, {index.stores.length} stores</span>
      </p>
      <div className="mt-6 grid grid-cols-[auto_auto_1fr] items-end gap-x-8 lg:gap-x-10">
        <div>
          <CountUp value={mcp.median_turns} format={(n) => fmtSteps(Math.round(n * 10) / 10)} play={firstView} className={`${big} block text-fg`} />
          <p className="mt-3 text-ui font-[550] text-fg">store MCP</p>
        </div>
        <div>
          <span className={`${big} tnum block text-fg-3`}>{fmtSteps(browser.median_turns)}</span>
          <p className="mt-3 text-ui text-fg-2">browser</p>
        </div>
        <div className="pl-2 lg:pl-6">
          <CountUp value={tokenX} format={(n) => fmtX(n)} play={firstView} delay={150} className={`${big} block text-fg`} />
          <p className="mt-3 text-ui text-fg-2">
            <span className="font-[550] text-fg">fewer tokens</span> with the store MCP
          </p>
        </div>
        <p className="col-span-2 mt-1 font-mono text-mono text-fg-3">median steps to a checkout link</p>
        <p className="mt-1 pl-2 font-mono text-mono text-fg-3 lg:pl-6">
          {fmtK(mcp.mean_tokens)} vs {fmtK(browser.mean_tokens)} per run
        </p>
      </div>
      <p className="mt-5 flex flex-wrap gap-x-5 gap-y-1 font-mono text-mono text-fg-3">
        <span>
          {fmtS(mcp.median_seconds)} vs {fmtS(browser.median_seconds)} median
        </span>
        <span>
          {fmtUsd(mcp.cost_usd)} vs {fmtUsd(browser.cost_usd)} for {mcp.runs} runs each
        </span>
        <span>{allOk ? "every run reached checkout" : `${mcp.successes}/${mcp.runs} vs ${browser.successes}/${browser.runs} reached checkout`}</span>
      </p>
    </div>
  );
}

function FixFirst({ report }: { report: Report }) {
  const { go, setFixId } = useApp();
  const fixes = rankFixes(report.fixes);
  const fix = fixes[0];
  if (!fix) return null;
  return (
    <section aria-labelledby="fix-first" className="shell mt-24">
      <div className="grid items-center gap-10 lg:grid-cols-12">
        <FixVisual fix={fix} report={report} className="lg:col-span-7" />
        <div className="lg:col-span-5">
          <p className="font-mono text-mono text-fg-3">fix this first, 1 of {fixes.length}</p>
          <h2 id="fix-first" className="mt-4 text-h2 font-[600] text-fg">
            {fix.title}
          </h2>
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <AffectsChip affects={fix.affects} />
            <EvidenceSource fix={fix} />
          </div>
          <p className="mt-5 max-w-[48ch] text-body text-fg-2">{evidenceSentence(fix)}</p>
          {actionFor(fix) && <p className="mt-3 max-w-[48ch] text-body text-fg">{actionFor(fix)}</p>}
          <button
            type="button"
            onClick={() => {
              setFixId(fix.id);
              go("fixes");
            }}
            className="mt-8 inline-flex h-11 items-center rounded-full bg-fg px-5 text-ui font-[550] text-bg transition-opacity hover:opacity-85"
          >
            See all {fixes.length} {fixes.length === 1 ? "fix" : "fixes"}
          </button>
        </div>
      </div>
    </section>
  );
}

function Race({ report }: { report: Report }) {
  const race = pickRace(report.agent.runs);
  const [ref, inView] = useInView<HTMLDivElement>(0.3);
  const [key, setKey] = useState(0);
  const { browser, mcp } = report.bench;
  if (!race) return null;
  const lines = Math.max(race.browser.steps.length, race.mcp.steps.length);
  const title = (channel: string) => (
    <>
      {channel} <span className="text-fg-3">/ {taskName(race.task).toLowerCase()}</span>
    </>
  );

  return (
    <section aria-labelledby="race-title" className="shell mt-32">
      <div className="grid gap-8 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <h2 id="race-title" className="text-h2 font-[600] text-fg">
            Same request. Two ways in.
          </h2>
          <p className="mt-4 max-w-[46ch] text-body text-fg-2">
            Recorded runs on {report.store.name}. The AI shopper asked the store’s MCP directly, and separately read the
            page in a browser, like a person would.
          </p>
        </div>
        {browser && mcp && (
          <dl className="grid grid-cols-3 gap-6 self-end lg:col-span-7 lg:pl-10">
            {[
              ["steps, median", fmtSteps(mcp.median_turns), fmtSteps(browser.median_turns)],
              ["tokens, mean", fmtK(mcp.mean_tokens), fmtK(browser.mean_tokens)],
              ["time, median", fmtS(mcp.median_seconds), fmtS(browser.median_seconds)],
            ].map(([k, a, b]) => (
              <div key={k}>
                <dt className="font-mono text-mono text-fg-3">{k}</dt>
                <dd className="mt-2 flex items-baseline gap-2">
                  <span className="tnum text-h2 font-[600] text-fg">{a}</span>
                  <span className="tnum text-ui text-fg-3">vs {b}</span>
                </dd>
              </div>
            ))}
            <Caption className="col-span-3 -mt-2">this store, store MCP vs browser, all runs</Caption>
          </dl>
        )}
      </div>

      <div ref={ref} className="mt-12">
        <div className="flex items-end justify-between gap-6">
          <p className="max-w-[80ch] font-mono text-mono text-fg-2">
            <span className="text-fg-3">$ </span>
            {race.mcp.prompt}
          </p>
          <button
            type="button"
            onClick={() => setKey((k) => k + 1)}
            className="inline-flex h-8 shrink-0 items-center gap-2 rounded-full px-3 font-mono text-mono text-fg-2 ring-1 ring-line-2 transition-colors hover:bg-hover hover:text-fg"
          >
            <Icon.replay /> replay
          </button>
        </div>
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          <Terminal run={race.mcp} title={title("store MCP")} play={inView} replayKey={key} minLines={lines} hidePrompt />
          <Terminal run={race.browser} title={title("browser")} play={inView} replayKey={key} minLines={lines} hidePrompt />
        </div>
        <Caption className="mt-4">
          the first recorded run of each, one line per step. the replay speed is not the real timing; the real seconds are
          on the last line.
        </Caption>
      </div>
    </section>
  );
}

export default function Overview() {
  const { report, firstView } = useApp();
  if (!report) return null;

  return (
    <div className="pt-10 lg:pt-12">
      <section aria-labelledby="hero-title" className="shell">
        <div className="grid items-end gap-10 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <h1 id="hero-title" className="text-[clamp(48px,5.2vw,72px)] leading-[0.94] font-[600] tracking-[-0.055em] text-fg">
              Two visitors.
              <br />
              One page.
            </h1>
            <p className="mt-5 max-w-[40ch] text-body text-fg-2">
              Where people are predicted to look on{" "}
              <ExternalLink href={report.store.url} className="text-fg underline decoration-line-2 hover:decoration-fg">
                {report.store.name}
              </ExternalLink>
              , and what AI shoppers actually did there.
            </p>
          </div>
          <div className="lg:col-span-7 lg:pl-6">
            <HeroNumbers />
          </div>
        </div>
      </section>

      <section aria-label="The store page, with predicted gaze and a recorded AI shopper run" className="shell mt-10">
        <Stage report={report} play={firstView} />
      </section>

      <FixFirst report={report} />
      <Race report={report} />
    </div>
  );
}
