import { useState } from "react";
import type { Gap, Snapshot } from "../types";
import { CheckoutCard } from "./Cards";
import { Tag } from "./ContextPanel";

export function SidePanel({ state }: { state: Snapshot }) {
  const { cart } = state;
  const latest = state.checkouts[state.checkouts.length - 1];
  return (
    <div className="space-y-6">
      <section>
        <div className="mb-3 flex items-baseline justify-between">
          <h2 className="font-display text-xl text-ink">Cart</h2>
          <span className="truncate pl-3 text-xs text-muted">{cart.merchant}</span>
        </div>
        {cart.lines.length === 0 ? (
          <div className="rounded-xl border border-dashed border-line px-4 py-6 text-center text-sm text-faint">
            The concierge adds items from the home shop here.
          </div>
        ) : (
          <div className="rounded-xl border border-line bg-card">
            <ul className="divide-y divide-line">
              {cart.lines.map((l) => (
                <li key={l.item_id} className="rise flex items-start justify-between gap-3 px-4 py-2.5">
                  <div className="min-w-0">
                    <p className="text-sm text-ink">{l.name}</p>
                    <p className="text-[11px] text-faint">{l.quantity} × {l.unit_price}{l.category ? ` · ${l.category}` : ""}</p>
                  </div>
                  <span className="shrink-0 text-sm tabular-nums text-ink">{l.line_total}</span>
                </li>
              ))}
            </ul>
            <div className="flex items-baseline justify-between border-t border-line px-4 py-3">
              <span className="text-sm font-medium text-ink">Total</span>
              <span className="font-display text-xl tabular-nums text-ink">{cart.total}</span>
            </div>
          </div>
        )}
      </section>

      {latest && (
        <section>
          <h2 className="mb-3 font-display text-xl text-ink">Checkout</h2>
          <CheckoutCard c={latest} />
          {state.checkouts.length > 1 && <p className="mt-2 text-[11px] text-faint">{state.checkouts.length - 1} earlier session{state.checkouts.length > 2 ? "s" : ""} in this conversation</p>}
        </section>
      )}

      <Gaps gaps={state.gaps} />
    </div>
  );
}

function Gaps({ gaps }: { gaps: Gap[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section>
      <h2 className="font-display text-xl text-ink">What Bilt could add</h2>
      <p className="mb-3 mt-0.5 text-xs text-muted">What we hit building this on the Member MCP and Checkout. Full write-up: docs/bilt-gaps.md</p>
      <ul className="divide-y divide-line overflow-hidden rounded-xl border border-line bg-card">
        {gaps.map((g) => {
          const isOpen = open === g.id;
          return (
            <li key={g.id}>
              <button className="flex w-full items-start justify-between gap-3 px-4 py-2.5 text-left transition hover:bg-paper/60" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : g.id)}>
                <span className="text-sm text-ink">{g.title}</span>
                <span className="flex shrink-0 items-center gap-1.5">
                  {g.seen && <Tag tone="amber">seen now</Tag>}
                  <span className={`text-faint transition ${isOpen ? "rotate-90" : ""}`} aria-hidden>›</span>
                </span>
              </button>
              {isOpen && (
                <div className="space-y-2 px-4 pb-3 text-xs leading-relaxed">
                  {g.seen && <p className="font-medium text-amber">{g.seen}</p>}
                  <p className="text-muted"><span className="font-semibold text-ink-soft">Observed. </span>{g.observed}</p>
                  <p className="text-muted"><span className="font-semibold text-accent">Ask. </span>{g.ask}</p>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
