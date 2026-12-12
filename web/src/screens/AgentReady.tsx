import { useState } from "react";
import CheckoutModal from "../components/CheckoutModal";
import {
  CopyButton,
  Disclosure,
  Empty,
  ExternalLink,
  ScreenHeader,
  storeTaskName,
} from "../components/ui";
import { useApp } from "../state";
import type { CheckoutLink, Report, Run } from "../types";

const TOOL_DESCRIPTIONS = new Map<string, string>([
  ["search_products", "Returns the store overview: products, plans and prices."],
  ["create_checkout_link", "Returns a Whop checkout link for a plan. It never pays."],
  ["list_plans", "Lists a product's plans."],
  ["get_policies", "Returns the store's policies."],
]);

function recordedMcpTools(runs: Run[]): string[] {
  const tools = new Set<string>();

  for (const run of runs) {
    if (run.channel !== "mcp") continue;

    for (const step of run.steps) {
      if (step.tool.trim()) tools.add(step.tool);
    }
  }

  return Array.from(tools);
}

function McpEndpoint({ url, runs }: { url: string; runs: Run[] }) {
  const tools = recordedMcpTools(runs);

  return (
    <section
      aria-labelledby="mcp-endpoint-title"
      className="min-w-0 rounded-surface border border-line bg-surface p-5 sm:p-6 lg:col-span-8"
    >
      <h2
        id="mcp-endpoint-title"
        className="text-section font-[650] text-ink"
      >
        Your store's MCP URL
      </h2>

      {url.trim() ? (
        <>
          <p className="mt-2 max-w-[72ch] text-body text-ink-2">
            Connect any MCP-compatible AI shopper to this endpoint. It can read
            your catalog, plans and policies, and returns a checkout link for the
            buyer.
          </p>

          <div className="mt-5 flex min-w-0 flex-col items-start gap-3 rounded-control border border-line bg-canvas p-3 sm:flex-row sm:items-center sm:gap-4 sm:pl-4">
            <code
              dir="ltr"
              className="min-w-0 flex-1 select-all font-mono text-tech text-ink [overflow-wrap:anywhere]"
            >
              {url}
            </code>

            <CopyButton
              text={url}
              label="Copy MCP URL"
              className="min-h-10 shrink-0 whitespace-nowrap"
            />
          </div>
        </>
      ) : (
        <Empty
          title="An MCP URL isn’t available for this store."
          className="mt-4"
        />
      )}

      {tools.length > 0 && (
        <ul
          aria-label="Tools observed in this store's MCP runs"
          className="mt-5 space-y-3 border-t border-line pt-5"
        >
          {tools.map((tool) => {
            const description = TOOL_DESCRIPTIONS.get(tool);

            return (
              <li
                key={tool}
                className="grid min-w-0 gap-1 sm:grid-cols-[12rem_minmax(0,1fr)] sm:items-baseline sm:gap-4"
              >
                <code className="min-w-0 font-mono text-tech text-shopper [overflow-wrap:anywhere]">
                  {tool}
                </code>

                {description && (
                  <span className="text-data text-ink-2">
                    {description}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function PurchasePanel({
  legible,
  theme,
}: {
  legible: Report["legible"];
  theme: "dark" | "light";
}) {
  const [checkoutOpen, setCheckoutOpen] = useState(false);

  // Preserve the supplied amount and currency; only abbreviate the billing period.
  const compactPrice = legible.price
    .trim()
    .replace(/\s*\/\s*(?:month|mo)$/i, "/mo");

  return (
    <aside
      aria-labelledby="get-legible-title"
      className="flex min-w-0 flex-col rounded-surface border border-line bg-surface p-5 sm:p-6 lg:col-span-4"
    >
      <h2
        id="get-legible-title"
        className="text-section font-[650] text-ink"
      >
        Get Legible
      </h2>

      <p className="mt-2 max-w-[48ch] text-body text-ink-2">
        Weekly scans of your store for people and AI shoppers, and your store's
        MCP.
      </p>

      <p className="mt-5 text-value font-[650] text-ink tabular-nums">
        {legible.price}
      </p>

      <div className="mt-auto pt-6">
        <button
          type="button"
          aria-haspopup="dialog"
          aria-expanded={checkoutOpen}
          onClick={(event) => {
            // Pointer activation does not focus buttons in every browser.
            event.currentTarget.focus({ preventScroll: true });
            setCheckoutOpen(true);
          }}
          className="inline-flex min-h-11 w-full cursor-pointer items-center justify-center rounded-control bg-accent px-4 py-3 text-control font-[600] text-on-accent tabular-nums transition-colors duration-150 hover:bg-accent/90 focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent motion-reduce:transition-none"
        >
          Get Legible, {compactPrice}
        </button>

        <div className="mt-2 flex justify-center">
          <ExternalLink
            href={legible.checkout}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-control px-2 text-control font-[600] text-accent hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Open checkout on Whop
          </ExternalLink>
        </div>

        <p className="mt-1 text-center text-annot font-[450] text-ink-3">
          Checkout by Whop.
        </p>
      </div>

      <CheckoutModal
        open={checkoutOpen}
        onClose={() => setCheckoutOpen(false)}
        planId={legible.plan_id}
        fallbackUrl={legible.checkout}
        price={legible.price}
        theme={theme}
      />
    </aside>
  );
}

function CheckoutLinkRow({ entry }: { entry: CheckoutLink }) {
  return (
    <li className="min-w-0 px-5 py-5 sm:px-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <h3 className="min-w-0 text-pane font-[600] text-ink [overflow-wrap:anywhere]">
          {storeTaskName(entry.task)}
        </h3>

        <p className="shrink-0 text-data font-[500] text-ink-2 tabular-nums">
          {entry.successes} of {entry.runs} runs succeeded
        </p>
      </div>

      <div className="mt-2 flex min-w-0 flex-col items-start gap-3 md:flex-row md:items-center md:gap-6">
        <code
          dir="ltr"
          className="min-w-0 flex-1 select-all font-mono text-tech text-ink-2 [overflow-wrap:anywhere]"
        >
          {entry.link}
        </code>

        <div className="flex shrink-0 flex-wrap items-center gap-3">
          <CopyButton
            text={entry.link}
            label="Copy checkout link"
            className="min-h-10 whitespace-nowrap"
          />

          <ExternalLink
            href={entry.link}
            className="inline-flex min-h-10 items-center gap-1.5 rounded-control px-2 text-control font-[600] text-accent hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            Open
          </ExternalLink>
        </div>
      </div>

      <div className="mt-2">
        <Disclosure summary="Show task prompt">
          <blockquote className="mt-2 max-w-[80ch] border-l-2 border-line py-1 pl-4 text-body whitespace-pre-wrap text-ink-2 [overflow-wrap:anywhere]">
            “{entry.prompt}”
          </blockquote>
        </Disclosure>
      </div>
    </li>
  );
}

function RecordedCheckoutLinks({ links }: { links: CheckoutLink[] }) {
  return (
    <section
      aria-labelledby="recorded-checkout-links-title"
      className="min-w-0"
    >
      <h2
        id="recorded-checkout-links-title"
        className="text-section font-[650] text-ink"
      >
        Checkout links AI shoppers received
      </h2>

      <p className="mt-1 text-body text-ink-2">
        Returned by your store MCP's{" "}
        <code className="font-mono text-tech text-ink [overflow-wrap:anywhere]">
          create_checkout_link
        </code>{" "}
        in the benchmark.
      </p>

      <div className="mt-4 min-w-0 rounded-surface border border-line bg-surface">
        {links.length > 0 ? (
          <ul className="divide-y divide-line">
            {links.map((entry, index) => (
              <CheckoutLinkRow
                key={`${entry.task}:${entry.link}:${index}`}
                entry={entry}
              />
            ))}
          </ul>
        ) : (
          <Empty
            title="No MCP checkout links were recorded for this store."
            className="p-6"
          />
        )}
      </div>

      <p className="mt-4 text-annot font-[450] text-ink-3">
        AI shoppers never pay. They receive checkout links only.
      </p>
    </section>
  );
}

export default function AgentReady() {
  const { report, theme } = useApp();

  if (!report) return null;

  return (
    <div className="shell space-y-8 pt-8 pb-12">
      <ScreenHeader
        title="Make your store agent-ready"
        subtitle="Give AI shoppers a way to find your products and get checkout links. They never pay."
      />

      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-12 xl:gap-6">
        <McpEndpoint
          url={report.store.mcp_url}
          runs={report.agent.runs}
        />

        <PurchasePanel
          key={report.store.slug}
          legible={report.legible}
          theme={theme}
        />
      </div>

      <RecordedCheckoutLinks
        key={report.store.slug}
        links={report.checkout_links}
      />
    </div>
  );
}
