import { useState } from "react";
import { useApp } from "../state";
import type { Report } from "../types";
import CheckoutModal from "./CheckoutModal";
import { ExternalLink } from "./ui";

/** Legible itself, with the embedded Whop checkout. Used on Overview and Agent-ready. */
export default function GetLegible({ report }: { report: Report }) {
  const { theme } = useApp();
  const [open, setOpen] = useState(false);
  const { legible } = report;
  const short = legible.price.trim().replace(/\s*\/\s*(?:month|mo)$/i, "/mo");
  const [amount, per] = legible.price.split("/").map((x) => x.trim());

  return (
    <section aria-labelledby="get-legible" className="shell mt-32">
      <div className="grid gap-10 rounded-[14px] bg-raise p-8 ring-1 ring-line md:p-12 lg:grid-cols-12">
        <div className="lg:col-span-7">
          <h2 id="get-legible" className="text-[clamp(36px,4.4vw,56px)] leading-[1] font-[600] tracking-[-0.05em] text-fg">
            Get Legible for your store.
          </h2>
          <p className="mt-5 max-w-[46ch] text-body text-fg-2">
            Scans of your store for people and AI shoppers, one ranked list of fixes, and your store’s MCP.
          </p>
        </div>
        <div className="flex flex-col justify-end lg:col-span-5 lg:items-end">
          <p className="flex items-baseline gap-2">
            <span className="tnum text-[64px] leading-none font-[600] tracking-[-0.05em] text-fg">{amount}</span>
            {per && <span className="text-ui text-fg-3">/ {per}</span>}
          </p>
          <button
            type="button"
            aria-haspopup="dialog"
            onClick={(e) => {
              e.currentTarget.focus({ preventScroll: true });
              setOpen(true);
            }}
            className="mt-6 inline-flex h-12 items-center justify-center rounded-full bg-fg px-7 text-ui font-[600] text-bg transition-opacity hover:opacity-85"
          >
            Get Legible, {short}
          </button>
          <ExternalLink href={legible.checkout} className="mt-3 font-mono text-mono text-fg-3 no-underline hover:text-fg">
            or open the checkout on Whop
          </ExternalLink>
        </div>
      </div>
      <CheckoutModal
        open={open}
        onClose={() => setOpen(false)}
        planId={legible.plan_id}
        fallbackUrl={legible.checkout}
        price={legible.price}
        theme={theme}
      />
    </section>
  );
}
