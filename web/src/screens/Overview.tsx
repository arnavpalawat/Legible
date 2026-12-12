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
  const big = "text-[clamp(64px,7.4vw,104px)] font-[600] tracking-[-0.06em] text-fg";

  return (
    <div>
      <div className="grid grid-cols-2 gap-x-10 lg:gap-x-12">
        <div>
          <p className="flex items-baseline gap-3 leading-[0.8]">
            <CountUp value={mcp.median_turns} format={(n) => fmtSteps(Math.round(n * 10) / 10)} play={firstView} className={big} />
            <span className="tnum text-[clamp(22px,2.4vw,32px)] font-[500] tracking-[-0.03em] text-fg-3">
              vs {fmtSteps(browser.median_turns)}
            </span>
          </p>
          <p className="mt-4 text-ui text-fg-2">steps to checkout, store MCP vs browser</p>
        </div>
        <div>
          <p className="leading-[0.8]">
            <CountUp value={tokenX} format={(n) => fmtX(n)} play={firstView} delay={150} className={big} />
          </p>
          <p className="mt-4 text-ui text-fg-2">
            fewer tokens, {fmtK(mcp.mean_tokens)} vs {fmtK(browser.mean_tokens)}
          </p>
        </div>
      </div>
      <p className="mt-6 flex flex-wrap gap-x-5 gap-y-1 font-mono text-mono text-fg-3">
        <span>
          <span className="text-fg-2">{fmtS(mcp.median_seconds)}</span> vs {fmtS(browser.median_seconds)} median
        </span>
        <span>
          <span className="text-fg-2">{fmtUsd(mcp.cost_usd)}</span> vs {fmtUsd(browser.cost_usd)} for all {mcp.runs} runs
        </span>
        <span>
          {mcp.successes}/{mcp.runs} and {browser.successes}/{browser.runs} reached checkout
        </span>
      </p>
    </div>
  );
}

function Race({ report }: { report: Report }) {
  const race = pickRace(report.agent.runs);
  const [ref, inView] = useInView<HTMLDivElement>(0.3);
  const [key, setKey] = useState(0);
  const { browser, mcp } = report.bench;
  if (!race) return null;
  const lines = Math.max(race.browser.steps.length, race.mcp.steps.length);

  return (
    <section aria-labelledby="race-title" className="shell mt-32">
      <div className="grid gap-6 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <h2 id="race-title" className="text-h2 font-[600] text-fg">
            Same request. Two ways in.
          </h2>
          <p className="mt-4 max-w-[46ch] text-body text-fg-2">
            The AI shopper got the same task twice: once in a browser, reading your page like a person would, and
            once through your store’s MCP. Both reached checkout. One took the long way.
          </p>
        </div>
        {browser && mcp && (
          <dl className="grid grid-cols-3 gap-6 self-end lg:col-span-7 lg:pl-10">
            {[
              ["steps", fmtSteps(mcp.median_turns), fmtSteps(browser.median_turns), "median"],
              ["tokens", fmtK(mcp.mean_tokens), fmtK(browser.mean_tokens), "mean per run"],
              ["time", fmtS(mcp.median_seconds), fmtS(browser.median_seconds), "median"],
            ].map(([k, a, b, note]) => (
              <div key={k}>
                <dt className="font-mono text-mono text-fg-3">
                  {k}, {note}
                </dt>
                <dd className="mt-2 flex items-baseline gap-2">
                  <span className="tnum text-h2 font-[600] text-fg">{a}</span>
                  <span className="tnum text-ui text-fg-3">vs {b}</span>
                </dd>
              </div>
            ))}
          </dl>
        )}
      </div>

      <div ref={ref} className="mt-10 grid gap-4 lg:grid-cols-2">
        <Terminal
          run={race.browser}
          title={<>browser <span className="text-fg-3">/ {taskName(race.task).toLowerCase()}</span></>}
          play={inView}
          replayKey={key}
          minLines={lines}
        />
        <Terminal
          run={race.mcp}
          title={<>store MCP <span className="text-fg-3">/ {taskName(race.task).toLowerCase()}</span></>}
          play={inView}
          replayKey={key}
          minLines={lines}
        />
      </div>
      <div className="mt-4 flex items-baseline justify-between gap-6">
        <Caption>
          {report.store.host}, first recorded run of each. one line per step; the replay speed is not the real
          timing.
        </Caption>
        <button
          type="button"
          onClick={() => setKey((k) => k + 1)}
          className="inline-flex shrink-0 items-center gap-2 font-mono text-mono text-fg-2 transition-colors hover:text-fg"
        >
          <Icon.replay /> replay
        </button>
      </div>
    </section>
  );
}

function FixFirst({ report }: { report: Report }) {
  const { go, setFixId } = useApp();
  const fixes = rankFixes(report.fixes);
  const fix = fixes[0];
  if (!fix) return null;
  return (
    <section aria-labelledby="fix-first" className="shell mt-32">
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
            See all {fixes.length} fixes
          </button>
        </div>
      </div>
    </section>
  );
}

export default function Overview() {
  const { report, firstView, index } = useApp();
  if (!report) return null;

  return (
    <div className="pt-10 lg:pt-12">
      <section aria-labelledby="hero-title" className="shell">
        <div className="grid items-end gap-10 lg:grid-cols-12">
          <div className="lg:col-span-5">
            <h1 id="hero-title" className="text-[clamp(48px,5.6vw,76px)] leading-[0.94] font-[600] tracking-[-0.055em] text-fg">
              Two visitors.
              <br />
              One page.
            </h1>
            <p className="mt-5 max-w-[40ch] text-body text-fg-2">
              People look. AI shoppers act. Here is how both moved through{" "}
              <ExternalLink href={report.store.url} className="text-fg underline decoration-line-2 hover:decoration-fg">
                {report.store.name}
              </ExternalLink>
              .
            </p>
          </div>
          <div className="lg:col-span-7 lg:pl-6">
            <p className="mb-5 font-mono text-mono text-fg-3">production benchmark, {index.stores.length} stores, {index.bench.overall.mcp.model}</p>
            <HeroNumbers />
          </div>
        </div>
      </section>

      <section aria-label="The store page, seen by people and by an AI shopper" className="shell mt-9">
        <Stage report={report} play={firstView} />
      </section>

      <Race report={report} />
      <FixFirst report={report} />
    </div>
  );
}
