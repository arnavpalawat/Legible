import GetLegible from "../components/GetLegible";
import { Terminal, useInView } from "../components/Terminal";
import { CopyButton, Empty, ExternalLink, ScreenTitle, taskName } from "../components/ui";
import { fmtTokens, fmtUsd, useBilt } from "../data";
import { useApp } from "../state";
import type { Bilt, Report, Run } from "../types";

// What each tool returned in the runs, in plain words. Agents never pay: the last call returns a link.
const TOOL_WORDS: Record<string, string> = {
  search_products: "Returns the store overview: products, plans and prices.",
  create_checkout_link: "Returns a Whop checkout link for the chosen plan. It never pays.",
  list_plans: "Lists a product’s plans.",
  get_policies: "Returns the store’s published policy text, if any.",
};

// Pay with Bilt (mcp/src/bilt-store-checkout.ts), and the Bilt Member MCP tools the benchmark's shoppers used.
const BILT_WORDS: Record<string, string> = {
  search_products: "Returns the store overview: products, plans and prices.",
  checkout_with_bilt: "Opens a Bilt Checkout session for the plan’s first payment, priced from the store’s Whop data, and returns a link. It never pays.",
  bilt_checkout_status: "Reads the session back from Bilt. Paid only when Bilt says COMPLETED.",
  get_bilt_cash_info: "From Bilt’s own MCP: the member’s Bilt Cash, and when it expires.",
  get_loyalty_user: "From Bilt’s own MCP: the member’s points balance.",
};
const BILT_MEMBER_MCP = "claude mcp add --transport http --client-id hackathon-connector --callback-port 45454 bilt https://mcp.bilt.com/mcp";

function toolsCalled(runs: Run[]): string[] {
  const seen: string[] = [];
  for (const r of runs) if (r.channel === "mcp") for (const s of r.steps) if (s.tool && !seen.includes(s.tool)) seen.push(s.tool);
  return seen;
}

function McpUrl({ report }: { report: Report }) {
  const url = report.store.mcp_url.trim();
  if (!url) return <Empty title="This store doesn’t have an MCP URL yet." />;
  const name = report.store.slug;
  const command = `claude mcp add --transport http ${name} ${url}`;

  return (
    <section aria-labelledby="mcp-url" className="shell mt-14">
      <h2 id="mcp-url" className="font-mono text-mono text-fg-3">
        {report.store.name}’s MCP URL
      </h2>
      <div className="mt-4 flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
        <p className="min-w-0 font-mono tracking-[-0.03em] [overflow-wrap:anywhere]">
          <span className="block text-[clamp(16px,1.6vw,22px)] text-fg-3">{url.replace(/[^/]+$/, "")}</span>
          <span className="mt-1 block text-[clamp(28px,4.2vw,56px)] leading-[1.1] text-fg">{url.split("/").pop()}</span>
        </p>
        <CopyButton
          text={url}
          label="Copy the MCP URL"
          className="h-12 shrink-0 justify-center rounded-full bg-fg px-6 text-bg! hover:opacity-85"
        >
          copy URL
        </CopyButton>
      </div>

      <div className="mt-8 flex min-w-0 items-center gap-4 rounded-[10px] bg-raise px-5 py-4 ring-1 ring-line">
        <code className="min-w-0 flex-1 truncate font-mono text-[13.5px] text-fg-2" title={command}>
          <span className="text-fg-3">$ </span>
          <span className="text-fg">claude mcp add</span> --transport http {name} {url}
        </code>
        <CopyButton text={command} label="Copy the Claude Code command" className="shrink-0 text-fg-3 hover:text-fg" />
      </div>
      <p className="mt-3 font-mono text-mono text-fg-3">adds it to Claude Code. any MCP client that speaks streamable HTTP can use the URL.</p>
    </section>
  );
}

function Flow({ report }: { report: Report }) {
  const tools = toolsCalled(report.agent.runs);
  const run = report.agent.runs.find((r) => r.channel === "mcp" && r.success);
  const [ref, inView] = useInView<HTMLDivElement>(0.4);
  if (!tools.length) return null;

  return (
    <section aria-labelledby="flow-title" className="shell mt-32 grid gap-10 lg:grid-cols-12">
      <div className="lg:col-span-5">
        <h2 id="flow-title" className="text-h2 font-[600] text-fg">
          {tools.length === 2 ? "Two calls to checkout." : `${tools.length} tools, called in the runs.`}
        </h2>
        <ol className="mt-8 space-y-6">
          {tools.map((t, i) => (
            <li key={t} className="grid grid-cols-[2rem_1fr] gap-3">
              <span className="grid size-7 place-items-center rounded-full bg-agent font-mono text-[12px] font-[700] text-bg">{i + 1}</span>
              <div>
                <code className="font-mono text-ui text-fg">{t}</code>
                {TOOL_WORDS[t] && <p className="mt-1 text-ui text-fg-2">{TOOL_WORDS[t]}</p>}
              </div>
            </li>
          ))}
          <li className="grid grid-cols-[2rem_1fr] gap-3">
            <span aria-hidden="true" className="grid size-7 place-items-center rounded-full ring-1 ring-line-2" />
            <p className="text-ui text-fg-2">
              <span className="text-fg">The buyer pays on Whop.</span> The AI shopper hands over the link and stops there.
            </p>
          </li>
        </ol>
      </div>
      <div ref={ref} className="lg:col-span-7">
        {run && (
          <Terminal
            run={run}
            title={
              <>
                store MCP <span className="text-fg-3">/ {taskName(run.task).toLowerCase()}</span>
              </>
            }
            play={inView}
            beat={700}
          />
        )}
      </div>
    </section>
  );
}

function Links({ report }: { report: Report }) {
  const links = report.checkout_links;
  return (
    <section aria-labelledby="links-title" className="shell mt-32">
      <h2 id="links-title" className="text-h2 font-[600] text-fg">
        Links AI shoppers handed back.
      </h2>
      <p className="mt-4 max-w-[60ch] text-body text-fg-2">
        Returned by <code className="font-mono text-[0.9em] text-fg">create_checkout_link</code> in the benchmark, one per
        task.
      </p>
      {links.length === 0 ? (
        <Empty title="No checkout links were recorded for this store." />
      ) : (
        <ul className="mt-8">
          {links.map((l, i) => (
            <li key={`${l.task}${i}`} className="grid gap-x-8 gap-y-2 border-t border-line py-5 md:grid-cols-[14rem_1fr_auto] md:items-center">
              <div>
                <p className="text-ui font-[550] text-fg">{taskName(l.task)}</p>
                <p className="font-mono text-mono text-fg-3">
                  {l.successes}/{l.runs} runs
                </p>
              </div>
              <p className="min-w-0 truncate font-mono text-mono text-fg-2" title={l.prompt}>
                {l.link.replace(/^https?:\/\//, "")}
              </p>
              <div className="flex items-center gap-5">
                <CopyButton text={l.link} label={`Copy the ${taskName(l.task)} link`} className="text-fg-3 hover:text-fg" />
                <ExternalLink href={l.link} className="font-mono text-mono text-fg-3 no-underline hover:text-fg">
                  open
                </ExternalLink>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function PayWithBilt({ report, bilt }: { report: Report; bilt: Bilt }) {
  const o = bilt.overall;
  const here = bilt.stores[report.store.slug]?.[0];
  const tools = here?.tools ?? ["search_products", "checkout_with_bilt", "bilt_checkout_status"];
  return (
    <section aria-labelledby="bilt-title" className="shell mt-32 grid gap-10 lg:grid-cols-12">
      <div className="lg:col-span-5">
        <h2 id="bilt-title" className="text-h2 font-[600] text-fg">
          Pay with Bilt, through the same MCP.
        </h2>
        <p className="mt-4 max-w-[52ch] text-body text-fg-2">
          A store that turns it on adds <code className="font-mono text-[0.9em] text-fg">checkout_with_bilt</code> to its
          MCP. The member pays on Bilt’s own checkout page; the AI shopper hands over the link and never pays. Bilt
          Checkout staging for now: test cards only, no real money.
        </p>
        <ol className="mt-8 space-y-6">
          {tools.map((t, i) => (
            <li key={t} className="grid grid-cols-[2rem_1fr] gap-3">
              <span className="grid size-7 place-items-center rounded-full bg-agent font-mono text-[12px] font-[700] text-bg">{i + 1}</span>
              <div>
                <code className="font-mono text-ui text-fg">{t}</code>
                {BILT_WORDS[t] && <p className="mt-1 text-ui text-fg-2">{BILT_WORDS[t]}</p>}
              </div>
            </li>
          ))}
          <li className="grid grid-cols-[2rem_1fr] gap-3">
            <span aria-hidden="true" className="grid size-7 place-items-center rounded-full ring-1 ring-line-2" />
            <p className="text-ui text-fg-2">
              <span className="text-fg">The member pays on Bilt.</span> The checkout doesn’t apply Bilt Cash or points.
            </p>
          </li>
        </ol>
      </div>

      <div className="lg:col-span-7">
        <div className="rounded-[14px] bg-raise p-8 ring-1 ring-line">
          <p className="font-mono text-mono text-fg-3">pay-with-Bilt benchmark / {bilt.model}</p>
          <dl className="mt-6 grid grid-cols-2 gap-x-8 gap-y-6 md:grid-cols-4">
            <div>
              <dt className="text-ui text-fg-3" title="Right plan, a Bilt checkout link and the right answer from Bilt">runs succeeded</dt>
              <dd className="tnum mt-1 text-[40px] leading-none font-[600] tracking-[-0.04em] text-fg">{o.successes}/{o.runs}</dd>
            </div>
            <div>
              <dt className="text-ui text-fg-3">tool calls, median</dt>
              <dd className="tnum mt-1 text-[40px] leading-none font-[600] tracking-[-0.04em] text-fg">{o.median_turns}</dd>
            </div>
            <div>
              <dt className="text-ui text-fg-3">tokens per run</dt>
              <dd className="tnum mt-1 text-[40px] leading-none font-[600] tracking-[-0.04em] text-fg">{fmtTokens(o.mean_tokens)}</dd>
            </div>
            <div>
              <dt className="text-ui text-fg-3">all {o.runs} runs</dt>
              <dd className="tnum mt-1 text-[40px] leading-none font-[600] tracking-[-0.04em] text-fg">{fmtUsd(o.cost_usd)}</dd>
            </div>
          </dl>
          {here && (
            <div className="mt-8 border-t border-line pt-6">
              <p className="text-ui text-fg-3">At {report.store.name}</p>
              <p className="mt-2 text-body text-fg">“{here.prompt}”</p>
              <p className="mt-2 font-mono text-mono text-fg-2">
                {here.successes}/{here.runs} runs, {here.turns.join(", ")} tool calls (shortest {here.shortest})
              </p>
            </div>
          )}
          <p className="mt-8 text-ui text-fg-3">
            A run succeeded when the shopper picked the right plan, handed over its Bilt checkout link and answered the
            Bilt question correctly. Most of the tokens are Bilt’s own tool list (71 tools), sent on every call. The shopper reached the member’s
            Bilt data through Bilt’s Member MCP, connected next to the store’s; in the benchmark it was a replay of
            recorded reads. Each checkout was a real Bilt staging session. What Bilt would need to make this a real
            purchase is in <code className="font-mono text-[0.9em]">{bilt.gaps}</code>.
          </p>
        </div>

        <div className="mt-6 flex min-w-0 items-center gap-4 rounded-[10px] bg-raise px-5 py-4 ring-1 ring-line">
          <code className="min-w-0 flex-1 truncate font-mono text-[13.5px] text-fg-2" title={BILT_MEMBER_MCP}>
            <span className="text-fg-3">$ </span>
            <span className="text-fg">claude mcp add</span> {BILT_MEMBER_MCP.slice("claude mcp add ".length)}
          </code>
          <CopyButton text={BILT_MEMBER_MCP} label="Copy the Bilt Member MCP command" className="shrink-0 text-fg-3 hover:text-fg" />
        </div>
        <p className="mt-3 font-mono text-mono text-fg-3">adds Bilt’s Member MCP next to the store’s, so the shopper sees the member’s points and Bilt Cash.</p>
      </div>
    </section>
  );
}

export default function AgentReady() {
  const { report } = useApp();
  const bilt = useBilt();
  if (!report) return null;
  return (
    <div>
      <ScreenTitle title="Agent-ready.">
        Give AI shoppers a direct line to {report.store.name}. They find the right plan and hand the buyer a checkout
        link. The buyer pays on Whop.
      </ScreenTitle>
      <McpUrl report={report} />
      <Flow report={report} />
      <Links report={report} />
      {bilt.data && <PayWithBilt report={report} bilt={bilt.data} />}
      <GetLegible key={report.store.slug} report={report} />
    </div>
  );
}
