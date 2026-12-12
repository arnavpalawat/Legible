// The Overview, in the order a store owner asks:
//   1. Am I losing sales, and where?   2. What exactly do I change?   3. Does the change work?
//   4. Does it help my human visitors too?   5. What else should I fix?   6. How do AI shoppers check out easily?
// Every number is read from report.json, index.json or proof.json (web/build_proof.py); none is typed in here.
import { useState, type ReactNode } from "react";
import Crop from "../components/Crop";
import { EvidenceSource, evidenceSentence, FixVisual } from "../components/FixVisual";
import GetLegible from "../components/GetLegible";
import Stage from "../components/Stage";
import { Terminal, useInView } from "../components/Terminal";
import { AffectsChip, Caption, CountUp, cx, ExternalLink, Icon, More, taskName } from "../components/ui";
import { assetUrl, useProof } from "../data";
import { actionFor, claimLabel, fmtK, fmtSteps, fmtX, pickRace, plainTitle, rankFixes } from "../lib";
import { useApp } from "../state";
import type { Fix, Proof, Report } from "../types";

/* ---------- shared bits ---------- */

function Step({ n, children }: { n: number; children: ReactNode }) {
  return (
    <p className="font-mono text-mono text-fg-3">
      <span className="tnum text-fg">{String(n).padStart(2, "0")}</span> / {children}
    </p>
  );
}

/** A row of n dots, `wrong` of them filled: one dot per run. */
function RunDots({ wrong, runs, tone }: { wrong: number; runs: number; tone: "agent" | "fg" }) {
  return (
    <span className="flex flex-wrap gap-[6px]" aria-hidden="true">
      {Array.from({ length: runs }, (_, i) => (
        <span
          key={i}
          className={cx(
            "size-3.5 rounded-full",
            i < wrong ? (tone === "agent" ? "bg-agent" : "bg-fg") : "ring-1 ring-inset ring-line-2",
          )}
        />
      ))}
    </span>
  );
}

const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;

/** What AI shoppers did in a browser on this store, from the benchmark tasks: wrong-plan runs, if any. */
function browserOutcome(report: Report) {
  const tasks = report.bench.tasks.filter((t) => t.channel === "browser");
  const runs = tasks.reduce((a, t) => a + t.outcomes.length, 0);
  const ok = tasks.reduce((a, t) => a + t.outcomes.filter((o) => o === "ok").length, 0);
  return { runs, ok, wrong: runs - ok };
}

/* ---------- 1. Am I losing sales, and where? ---------- */

function HeroProof({ report, proof }: { report: Report; proof: Proof }) {
  const { firstView } = useApp();
  const shown = report.bench.tasks.find((t) => t.task === proof.task && t.channel === "browser");
  const big = "text-[clamp(56px,6vw,88px)] leading-[0.85] font-[600] tracking-[-0.06em]";
  return (
    <div className="grid items-end gap-10 lg:grid-cols-12">
      <div className="lg:col-span-7">
        <Step n={1}>are you losing sales?</Step>
        <h1 className="mt-5 text-[clamp(40px,4.6vw,64px)] leading-[0.98] font-[600] tracking-[-0.05em] text-fg">
          The AI shopper picks the wrong plan on your page.
        </h1>
        <p className="mt-6 max-w-[56ch] text-body text-fg-2">
          Asked for the lowest-cost plan with team seats for three people for a full year, the AI shopper (Claude,
          reading{" "}
          <ExternalLink href={report.store.url} className="text-fg underline decoration-line-2 hover:decoration-fg">
            your live page
          </ExternalLink>{" "}
          in a browser) ended at the wrong plan in {proof.live.wrong} of {proof.live.runs} runs.
          {shown && (
            <>
              {" "}
              In the {n(shown.outcomes.length, "run", "runs")} recorded here it chose{" "}
              <span className="text-fg">
                {proof.picked_plan} ({proof.picked_price})
              </span>
              .
            </>
          )}{" "}
          <span className="text-fg">
            {proof.right_plan} ({proof.right_price}) already includes 3 team seats
          </span>
          , but your page only says so inside the collapsed “See all features” list.
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-8 lg:col-span-5 lg:pl-6">
        <div>
          <dt className="sr-only">wrong plan on the live page</dt>
          <dd>
            <CountUp value={proof.live.wrong} format={(x) => `${Math.round(x)}/${proof.live.runs}`} play={firstView} className={`${big} block text-fg`} />
            <p className="mt-3 text-ui text-fg-2">
              <span className="font-[550] text-fg">wrong plan</span>, live page
            </p>
          </dd>
        </div>
        <div>
          <dt className="sr-only">price picked vs price that fits</dt>
          <dd>
            <span className={`${big} tnum block text-fg`}>{proof.picked_price.replace(/\/yr$/, "")}</span>
            <p className="mt-3 text-ui text-fg-2">
              chosen{shown ? ` in the ${shown.outcomes.length} recorded runs` : ""}, vs{" "}
              <span className="font-[550] text-fg">{proof.right_price}</span> that fits
            </p>
          </dd>
        </div>
      </dl>
    </div>
  );
}

function HeroPlain({ report, fix }: { report: Report; fix: Fix | undefined }) {
  const { firstView } = useApp();
  const b = browserOutcome(report);
  const { browser, mcp } = report.bench;
  const big = "text-[clamp(56px,6vw,88px)] leading-[0.85] font-[600] tracking-[-0.06em]";
  const lost = b.wrong > 0;
  return (
    <div className="grid items-end gap-10 lg:grid-cols-12">
      <div className="lg:col-span-7">
        <Step n={1}>are you losing sales?</Step>
        <h1 className="mt-5 text-[clamp(40px,4.6vw,64px)] leading-[0.98] font-[600] tracking-[-0.05em] text-fg">
          {b.runs === 0 ? (
            <>No AI shopper runs on this store yet.</>
          ) : lost ? (
            <>AI shoppers picked the wrong plan in {b.wrong} of {b.runs} runs.</>
          ) : (
            <>
              AI shoppers reached the right checkout in all {b.runs} runs.
              {fix && <span className="block text-fg-3">Your top fix is for {fix.affects === "Humans" ? "people" : "AI shoppers"}.</span>}
            </>
          )}
        </h1>
        <p className="mt-6 max-w-[56ch] text-body text-fg-2">
          {b.runs > 0 && (
            <>
              That’s Claude reading{" "}
              <ExternalLink href={report.store.url} className="text-fg underline decoration-line-2 hover:decoration-fg">
                your live page
              </ExternalLink>{" "}
              in a browser, on {n(report.bench.tasks.filter((t) => t.channel === "browser").length, "task", "tasks")} a
              buyer might ask for.{" "}
            </>
          )}
          {browser && mcp && browser.median_turns > mcp.median_turns && (
            <>
              It took a median of <span className="text-fg">{fmtSteps(browser.median_turns)} steps</span> to get there; through a store MCP,{" "}
              {fmtSteps(mcp.median_turns)}.{" "}
            </>
          )}
          {fix && (
            <>
              The top issue we found is <span className="text-fg">{plainTitle(fix).replace(/^./, (c) => c.toLowerCase())}</span>.
            </>
          )}
        </p>
      </div>
      {b.runs > 0 && (
        <dl className="grid grid-cols-2 gap-8 lg:col-span-5 lg:pl-6">
          <div>
            <dt className="sr-only">runs that reached the right checkout</dt>
            <dd>
              <CountUp value={b.ok} format={(x) => `${Math.round(x)}/${b.runs}`} play={firstView} className={`${big} block text-fg`} />
              <p className="mt-3 text-ui text-fg-2">
                <span className="font-[550] text-fg">right checkout</span>, browser
              </p>
            </dd>
          </div>
          {browser && (
            <div>
              <dt className="sr-only">median steps in a browser</dt>
              <dd>
                <span className={`${big} tnum block text-fg`}>{fmtSteps(browser.median_turns)}</span>
                <p className="mt-3 text-ui text-fg-2">median steps, browser</p>
              </dd>
            </div>
          )}
        </dl>
      )}
    </div>
  );
}

/* ---------- 2. What exactly do I change? ---------- */

function ChangeProof({ report, proof }: { report: Report; proof: Proof }) {
  const img = (file: string, label: string, alt: string, fix?: boolean) => (
    <figure className="min-w-0">
      <figcaption className="mb-3 flex items-center gap-2 font-mono text-mono text-fg-3">
        {fix && <span aria-hidden="true" className="size-2 rounded-full bg-agent" />}
        <span className={fix ? "text-fg" : undefined}>{label}</span>
      </figcaption>
      <img
        src={assetUrl(report.store.slug, file)}
        alt={alt}
        loading="lazy"
        className={cx("block w-full rounded-[8px] ring-1", fix ? "ring-agent" : "ring-line")}
      />
    </figure>
  );
  return (
    <section aria-labelledby="change-title" className="shell mt-28">
      <div className="grid gap-10 lg:grid-cols-12">
        <div className="lg:col-span-4">
          <Step n={2}>what to change</Step>
          <h2 id="change-title" className="mt-4 text-h2 font-[600] text-fg">
            Add “{proof.fix_text}” to both Pro cards.
          </h2>
          <p className="mt-5 max-w-[44ch] text-body text-fg-2">
            One line of text in the summary each Pro card already shows. It is visible on both cards, to people and AI
            shoppers alike. Nothing is hidden, and nothing is written only for AI.
          </p>
        </div>
        <div className="grid grid-cols-2 gap-4 lg:col-span-8 lg:gap-6">
          {img(proof.images.before, "original copy", "The Pro Monthly and Pro Annual cards as they are now, with no mention of team seats in the summary")}
          {img(proof.images.after, "with the fix", `The same two cards with “${proof.fix_text}” added to each summary`, true)}
          <Caption className="col-span-2">
            the two Pro cards, from the static copies of your page used in the rerun below. only the added line differs.
          </Caption>
        </div>
      </div>
    </section>
  );
}

function ChangePlain({ report, fix, total }: { report: Report; fix: Fix; total: number }) {
  const { go, setFixId } = useApp();
  const action = actionFor(fix);
  return (
    <section aria-labelledby="change-title" className="shell mt-28">
      <div className="grid items-center gap-10 lg:grid-cols-12">
        <FixVisual fix={fix} report={report} className="lg:col-span-7" />
        <div className="lg:col-span-5">
          <Step n={2}>what to change</Step>
          <h2 id="change-title" className="mt-4 text-h2 font-[600] text-fg">
            {plainTitle(fix)}
          </h2>
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <AffectsChip affects={fix.affects} />
            <EvidenceSource fix={fix} />
          </div>
          {action && <p className="mt-5 max-w-[48ch] text-body text-fg">{action}</p>}
          <p className="mt-3 max-w-[48ch] text-body text-fg-2">{evidenceSentence(fix)}</p>
          <button
            type="button"
            onClick={() => {
              setFixId(fix.id);
              go("fixes");
            }}
            className="mt-8 inline-flex h-11 items-center rounded-full px-5 text-ui font-[550] text-fg ring-1 ring-line-2 transition-colors hover:bg-hover"
          >
            Details{total > 1 ? `, and ${n(total - 1, "more fix", "more fixes")}` : ""}
          </button>
        </div>
      </div>
    </section>
  );
}

/* ---------- 3. Does the change work? ---------- */

function ProofSection({ proof }: { proof: Proof }) {
  const p = proof.planned;
  const rows: [string, string, number, "agent" | "fg"][] = [
    ["original copy", "your page’s content, unedited", p.original, "fg"],
    ["with the fix", `“${proof.fix_text}”`, p.fix, "agent"],
    ["control", `a same-size line with no seat info, “${proof.control_text}”`, p.control, "fg"],
  ];
  const om = proof.open_model;
  return (
    <section aria-labelledby="proof-title" className="shell mt-28">
      <div className="grid gap-10 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <Step n={3}>does it work?</Step>
          <h2 id="proof-title" className="mt-4 text-h2 font-[600] text-fg">
            Wrong plans went from {p.original} in {p.runs} to {p.fix} in {p.runs}.
          </h2>
          <p className="mt-5 max-w-[46ch] text-body text-fg-2">
            We reran the same request on three static copies of your page: unedited, with the fix, and with a control
            edit of the same size. Claude, {p.runs} runs each, in the batch we planned before any run.{" "}
            <span className="text-fg">p = {p.p_fix}</span> for the fix against the original copy.
          </p>
        </div>
        <div className="lg:col-span-7 lg:pl-6">
          <ul className="space-y-6">
            {rows.map(([label, sub, wrong, tone]) => (
              <li key={label} className="grid gap-3 sm:grid-cols-[11rem_1fr] sm:items-center">
                <div>
                  <p className={cx("text-ui font-[550]", tone === "agent" ? "text-agent" : "text-fg")}>{label}</p>
                  <p className="text-cap text-fg-3">{sub}</p>
                </div>
                <div className="flex items-center gap-4">
                  <RunDots wrong={wrong} runs={p.runs} tone={tone} />
                  <span className="tnum shrink-0 text-h3 font-[600] text-fg">
                    {wrong}/{p.runs}
                  </span>
                </div>
              </li>
            ))}
          </ul>
          <Caption className="mt-5">filled dot = a run that ended at the wrong plan. {proof.model}, browser.</Caption>
          <ul className="mt-8 max-w-[64ch] space-y-3 text-ui text-fg-2">
            <li>
              The copies went wrong less often than your live page ({p.original} of {p.runs} vs {proof.live.wrong} of{" "}
              {proof.live.runs}), so compare the three copies with each other, not with the live page.
            </li>
            <li>
              The open model, whose internals we can inspect, switched to {proof.right_plan} with the fix in {om.moved} of{" "}
              {om.orders} page orders. That is below our {om.bar}-of-{om.orders} bar, so we don’t count it as proof.
            </li>
          </ul>
          <More summary="All runs, including the ones added later" className="mt-6">
            <p className="max-w-[60ch] text-ui text-fg-2">
              The control was inconclusive after the planned batch (p = {p.p_control}), so we added two more batches of{" "}
              {p.runs}. All {proof.all.runs} runs each: {proof.all.original}/{proof.all.runs} wrong on the original copy,{" "}
              {proof.all.fix}/{proof.all.runs} with the fix, {proof.all.control}/{proof.all.runs} with the control (p ={" "}
              {proof.all.p_fix.toExponential(1)} for the fix). Source: <code className="font-mono text-mono">{proof.source.split(";")[0]}</code>.
            </p>
          </More>
        </div>
      </div>
    </section>
  );
}

/* ---------- 4. Does it help my human visitors too? ---------- */

/** Two separate findings on the same pricing section, each with its own evidence. Not merged into one problem. */
function SideBySide({ report, proof }: { report: Report; proof: Proof }) {
  const { go, setFixId } = useApp();
  // the people-side finding about comparing plans, if the scan made one
  const people = report.fixes.find((f) => f.affects === "Humans" && f.id.endsWith(":plans_hard_to_compare"));
  const count = people?.evidence.human?.join(" ").match(/\((\d+) interactive elements?\)/)?.[1];
  const pricing = report.sections.find((s) => /pricing/i.test(s.name));
  const shown = report.bench.tasks.find((t) => t.task === proof.task && t.channel === "browser");
  const p = proof.planned;
  const open = (id: string) => {
    setFixId(id);
    go("fixes");
  };
  return (
    <section aria-labelledby="sides-title" className="shell mt-28">
      <div className="grid items-end gap-10 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <Step n={4}>does it help people too?</Step>
          <h2 id="sides-title" className="mt-4 text-h2 font-[600] text-fg">
            Two separate findings around your plans.
          </h2>
          <p className="mt-5 max-w-[46ch] text-body text-fg-2">
            One for people, one for AI shoppers, each with its own evidence. The seat-count fix was tested on AI
            shoppers only; we haven’t tested it with people.
          </p>
        </div>
        {pricing && report.images.gaze && (
          <figure className="lg:col-span-7">
            <Crop
              report={report}
              box={pricing.bbox}
              gaze
              tone="fg"
              label={`The pricing section of the ${report.store.name} page, with predicted gaze (Foveacast)`}
            />
            <Caption className="mt-3">
              your pricing section, with predicted gaze (Foveacast) for the first {report.images.gaze_window ?? "3s"}: a
              model prediction for an average viewer, not eye-tracking.
            </Caption>
          </figure>
        )}
      </div>

      <div className="mt-12 grid gap-10 border-t border-line pt-10 md:grid-cols-2 md:gap-12">
        {people && (
        <article aria-labelledby="side-people">
          <AffectsChip affects="Humans" />
          <h3 id="side-people" className="mt-4 text-h3 font-[600] text-fg">
            A page rule flags the part of the page with your plans as hard to compare.
          </h3>
          <p className="mt-4 max-w-[48ch] text-body text-fg-2">
            The rule counted {count ? `${count} interactive elements` : "many interactive elements"} in one section (it
            spans most of the page, the plans included); many options in one place can make plans harder to compare.
            Predicted gaze (Foveacast) over the plans is shown above for context: it predicts where the eye goes, not
            whether comparing is hard. <span className="text-fg">Neither measures your visitors.</span>
          </p>
          <p className="mt-4 font-mono text-mono text-fg-3">evidence: page structure rule; predicted gaze (Foveacast) for context</p>
          <button
            type="button"
            onClick={() => open(people.id)}
            className="mt-5 text-ui text-fg underline decoration-line-2 underline-offset-4 hover:decoration-fg"
          >
            See this fix
          </button>
        </article>
        )}

        <article aria-labelledby="side-agent">
          <AffectsChip affects="AI shoppers" />
          <h3 id="side-agent" className="mt-4 text-h3 font-[600] text-fg">
            Showing the hidden seat count cut wrong picks from {p.original}/{p.runs} to {p.fix}/{p.runs}.
          </h3>
          <p className="mt-4 max-w-[48ch] text-body text-fg-2">
            The seat count was only inside the collapsed “See all features” list.
            {shown && (
              <>
                {" "}
                In the {n(shown.outcomes.length, "recorded live run", "recorded live runs")} the wrong plan was{" "}
                {proof.picked_plan} at {proof.picked_price}.
              </>
            )}{" "}
            With the seat count shown on static copies of your page, wrong picks were{" "}
            <span className="text-fg">
              {p.fix}/{p.runs}, vs {p.original}/{p.runs}
            </span>{" "}
            on the original copy (p = {p.p_fix}); a same-size control edit got {p.control}/{p.runs}.
          </p>
          <p className="mt-4 font-mono text-mono text-fg-3">evidence: measured in reruns, {proof.model}</p>
          <button
            type="button"
            onClick={() => open(proof.fix_id)}
            className="mt-5 text-ui text-fg underline decoration-line-2 underline-offset-4 hover:decoration-fg"
          >
            See this fix
          </button>
        </article>
      </div>
    </section>
  );
}

function EvidencePlain({ fix }: { fix: Fix }) {
  return (
    <section aria-label="How strong the evidence is" className="shell mt-24 grid gap-10 md:grid-cols-2">
      <div>
        <Step n={3}>does it work?</Step>
        <p className="mt-4 max-w-[46ch] text-body text-fg-2">
          <span className="text-fg">Not tested yet.</span> We haven’t rerun AI shoppers on an edited copy of this page.
          The evidence so far: {claimLabel(fix).toLowerCase()}.
        </p>
      </div>
      <div>
        <Step n={4}>does it help people too?</Step>
        <p className="mt-4 max-w-[46ch] text-body text-fg-2">
          {fix.affects === "Humans" ? (
            <>
              <span className="text-fg">It’s for people.</span> It came from the people side of the scan (
              {claimLabel(fix).toLowerCase()}). It doesn’t measure your visitors.
            </>
          ) : fix.affects === "Both" ? (
            <>
              <span className="text-fg">Yes, both.</span> The people side of the scan flagged the same spot.
            </>
          ) : (
            <>
              <span className="text-fg">Not flagged for people.</span> This one came from what AI shoppers did.
            </>
          )}
        </p>
      </div>
    </section>
  );
}

/* ---------- 5. What else should I fix? ---------- */

function MoreFixes({ rest, offset }: { rest: Fix[]; offset: number }) {
  const { go, setFixId } = useApp();
  return (
    <section aria-labelledby="more-title" className="shell mt-28">
      <Step n={5}>what else to fix, ranked</Step>
      <h2 id="more-title" className="mt-4 text-h2 font-[600] text-fg">
        {rest.length ? `${n(rest.length, "more fix", "more fixes")} on this page.` : "Nothing else was flagged on this page."}
      </h2>
      {rest.length > 0 && (
        <ol className="mt-8">
          {rest.map((f, i) => (
            <li key={f.id}>
              <button
                type="button"
                onClick={() => {
                  setFixId(f.id);
                  go("fixes");
                }}
                className="grid w-full gap-x-6 gap-y-2 border-t border-line py-5 text-left transition-colors hover:bg-hover md:grid-cols-[3rem_1fr_auto] md:items-center"
              >
                <span className="tnum font-mono text-mono text-fg-3">{i + 1 + offset}</span>
                <span>
                  <span className="block text-ui font-[550] text-fg">{plainTitle(f)}</span>
                  <span className="mt-1 block max-w-[80ch] text-cap text-fg-2">{evidenceSentence(f)}</span>
                </span>
                <span className="flex items-center gap-3">
                  <AffectsChip affects={f.affects} />
                  <EvidenceSource fix={f} />
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
      <Caption className="mt-4">
        ranked by severity, by who it affects, and by how strong the evidence is: measured in runs beats a model
        prediction beats a page rule.{rest.length > 0 && " click one for the evidence."}
      </Caption>
    </section>
  );
}

/* ---------- 6. How do I get AI shoppers to check out easily? ---------- */

function McpNumbers() {
  const { index, firstView } = useApp();
  const { browser, mcp } = index.bench.overall;
  const tokenX = browser.mean_tokens / mcp.mean_tokens;
  const big = "text-[clamp(56px,6vw,88px)] leading-[0.85] font-[600] tracking-[-0.06em]";
  const ok = (c: typeof mcp) => (c.successes === c.runs ? `every run (${c.successes}/${c.runs})` : `${c.successes} of ${c.runs} runs`);
  return (
    <div>
      <div className="grid grid-cols-[auto_auto_1fr] items-end gap-x-8 lg:gap-x-10">
        <div>
          <CountUp value={mcp.median_turns} format={(x) => fmtSteps(Math.round(x * 10) / 10)} play={firstView} className={`${big} block text-fg`} />
          <p className="mt-3 text-ui font-[550] text-fg">store MCP</p>
        </div>
        <div>
          <span className={`${big} tnum block text-fg-3`}>{fmtSteps(browser.median_turns)}</span>
          <p className="mt-3 text-ui text-fg-2">browser</p>
        </div>
        <div className="pl-2 lg:pl-6">
          <CountUp value={tokenX} format={(x) => fmtX(x)} play={firstView} delay={150} className={`${big} block text-fg`} />
          <p className="mt-3 text-ui text-fg-2">
            <span className="font-[550] text-fg">fewer tokens</span> with the MCP
          </p>
        </div>
        <p className="col-span-2 mt-1 font-mono text-mono text-fg-3">median steps to a checkout link</p>
        <p className="mt-1 pl-2 font-mono text-mono text-fg-3 lg:pl-6">
          {fmtK(mcp.mean_tokens)} vs {fmtK(browser.mean_tokens)} per run
        </p>
      </div>
      <p className="mt-6 max-w-[60ch] text-body text-fg-2">
        Through the store MCP, <span className="text-fg">{ok(mcp)}</span> reached the right checkout. In a browser,{" "}
        {ok(browser)} did.
      </p>
      <Caption className="mt-2">
        all {index.stores.length} stores, {mcp.model}, {mcp.runs} store-MCP runs and {browser.runs} browser runs
      </Caption>
    </div>
  );
}

function Race({ report }: { report: Report }) {
  const race = pickRace(report.agent.runs);
  const [ref, inView] = useInView<HTMLDivElement>(0.3);
  const [key, setKey] = useState(0);
  if (!race) return null;
  const lines = Math.max(race.browser.steps.length, race.mcp.steps.length);
  const title = (channel: string) => (
    <>
      {channel} <span className="text-fg-3">/ {taskName(race.task).toLowerCase()}</span>
    </>
  );
  return (
    <div ref={ref} className="mt-16">
      <div className="flex items-end justify-between gap-6">
        <p className="max-w-[80ch] font-mono text-mono text-fg-2">
          <span className="text-fg-3">on {report.store.host} $ </span>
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
        the first recorded run of each, one line per step. the replay speed is not the real timing; the real seconds are on
        the last line.
      </Caption>
    </div>
  );
}

function Checkout({ report, proof }: { report: Report; proof: Proof | null }) {
  const { go } = useApp();
  return (
    <section aria-labelledby="checkout-title" className="shell mt-32">
      <div className="grid gap-10 lg:grid-cols-12">
        <div className="lg:col-span-5">
          <Step n={6}>get AI shoppers to checkout</Step>
          <h2 id="checkout-title" className="mt-4 text-h2 font-[600] text-fg">
            Give AI shoppers a direct line to your store.
          </h2>
          <p className="mt-5 max-w-[46ch] text-body text-fg-2">
            Your store’s MCP lets an AI shopper ask for your plans and get a checkout link, without reading the page. The
            buyer pays on Whop; the AI shopper never pays.
            {proof && (
              <>
                {" "}
                On {report.store.name}, the same team-seats request through the MCP got{" "}
                <span className="text-fg">
                  {proof.right_plan} in {proof.mcp.right} of {proof.mcp.runs} runs
                </span>
                .
              </>
            )}
          </p>
          <button
            type="button"
            onClick={() => go("ready")}
            className="mt-8 inline-flex h-11 items-center rounded-full px-5 text-ui font-[550] text-fg ring-1 ring-line-2 transition-colors hover:bg-hover"
          >
            Connect your store’s MCP
          </button>
        </div>
        <div className="lg:col-span-7 lg:pl-6">
          <McpNumbers />
        </div>
      </div>
      <Race report={report} />
    </section>
  );
}

/* ---------- the screen ---------- */

export default function Overview() {
  const { report, firstView } = useApp();
  const tested = !!report?.fixes.some((f) => f.verified);
  const { data: proofData } = useProof(tested && report ? report.store.slug : null);
  if (!report) return null;

  const fixes = rankFixes(report.fixes);
  const top = fixes[0];
  // the proof only leads when it is about this store's top-ranked fix
  const proof = proofData && top && proofData.fix_id === top.id && proofData.task ? proofData : null;

  return (
    <div className="pt-10 lg:pt-12">
      <section aria-label="Where you’re losing sales" className="shell">
        {proof ? <HeroProof report={report} proof={proof} /> : <HeroPlain report={report} fix={top} />}
      </section>

      <section aria-label="Your page, with predicted gaze and a recorded AI shopper run" className="shell mt-12">
        <Stage report={report} play={firstView} />
      </section>

      {proof && top ? (
        <>
          <ChangeProof report={report} proof={proof} />
          <ProofSection proof={proof} />
          <SideBySide report={report} proof={proof} />
        </>
      ) : (
        top && (
          <>
            <ChangePlain report={report} fix={top} total={fixes.length} />
            <EvidencePlain fix={top} />
          </>
        )
      )}

      <MoreFixes rest={fixes.slice(1)} offset={1} />
      <Checkout report={report} proof={proof} />
      <GetLegible key={report.store.slug} report={report} />
    </div>
  );
}
