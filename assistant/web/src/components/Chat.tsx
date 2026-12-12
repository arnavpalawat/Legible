import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { ChatEvent, ConfirmEvent, Snapshot } from "../types";
import { Markdown } from "./Markdown";
import { AvailabilityCard, CheckoutCard, ConfirmCard, VenueList } from "./Cards";

type Step = { id: string; name: string; label: string; done: boolean; isError?: boolean };
type Item =
  | { kind: "user"; text: string }
  | { kind: "text"; text: string }
  | { kind: "steps"; steps: Step[] }
  | { kind: "venues"; ids: string[] }
  | { kind: "availability"; venueId: string }
  | { kind: "confirm"; ev: ConfirmEvent }
  | { kind: "note"; tone: "plain" | "accent" | "live"; text: string }
  | { kind: "checkout"; sessionId: string };

const LOCAL = new Set(["list_catalog", "add_to_cart", "remove_from_cart", "view_cart", "start_checkout", "checkout_status"]);

function toItems(events: ChatEvent[]): { items: Item[]; resolved: Map<string, { approved: boolean; reason?: string }> } {
  const items: Item[] = [];
  const resolved = new Map<string, { approved: boolean; reason?: string }>();
  const steps = new Map<string, Step>();
  for (const ev of events) {
    switch (ev.type) {
      case "user": items.push({ kind: "user", text: ev.text }); break;
      case "text": items.push({ kind: "text", text: ev.delta }); break;
      case "tool": {
        if (ev.phase === "start") {
          const step = { id: ev.id, name: ev.name, label: ev.label, done: false };
          steps.set(ev.id, step);
          const last = items[items.length - 1];
          if (last?.kind === "steps") last.steps.push(step); else items.push({ kind: "steps", steps: [step] });
        } else {
          const s = steps.get(ev.id);
          if (s) { s.done = true; s.isError = ev.isError; }
          if (ev.venueIds?.length) items.push({ kind: "venues", ids: ev.venueIds });
          if (ev.venueId) items.push({ kind: "availability", venueId: ev.venueId });
        }
        break;
      }
      case "confirm": items.push({ kind: "confirm", ev }); break;
      case "confirm_resolved": resolved.set(ev.id, { approved: ev.approved, reason: ev.reason }); break;
      case "mock_write": items.push({ kind: "note", tone: "plain", text: `Mocked: ${ev.tool} was not sent to Bilt (replay mode).` }); break;
      case "checkout": items.push({ kind: "checkout", sessionId: ev.sessionId }); break;
      case "checkout_status":
        items.push(ev.paid && ev.status === "COMPLETED"
          ? { kind: "note", tone: "accent", text: "Bilt confirms the payment: the checkout session reads COMPLETED." }
          : { kind: "note", tone: "plain", text: `Bilt checkout session is now ${ev.status}.` });
        break;
      case "error": items.push({ kind: "note", tone: "live", text: ev.message }); break;
    }
  }
  return { items, resolved };
}

const SUGGESTIONS = [
  "I'm hosting four friends Saturday. Book dinner near home and get the house ready, under $150.",
  "What Bilt Cash expires soonest, and what could I do with it?",
  "Find dinner near home with the best Bilt points offer for Saturday at 7.",
];

export function Chat({ state, events, onSend }: { state: Snapshot; events: ChatEvent[]; onSend: (text: string) => Promise<void> }) {
  const [draft, setDraft] = useState("");
  const [sendError, setSendError] = useState<string>();
  const bottom = useRef<HTMLDivElement>(null);
  const { items, resolved } = useMemo(() => toItems(events), [events]);
  const venues = useMemo(() => new Map(state.dining.venues.map((v) => [v.id, v])), [state.dining.venues]);
  const activeStep = [...items].reverse().find((i): i is Extract<Item, { kind: "steps" }> => i.kind === "steps")?.steps.find((s) => !s.done);

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [items.length, events]);

  const submit = async (text: string) => {
    const t = text.trim();
    if (!t || state.busy) return;
    setSendError(undefined);
    try { await onSend(t); setDraft(""); } catch (e) { setSendError((e as Error).message); }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="scroll-thin min-h-0 flex-1 overflow-y-auto px-6 pb-6 pt-2 lg:px-10">
        {items.length === 0 ? (
          <div className="mx-auto flex h-full max-w-xl flex-col justify-center py-10">
            <p className="font-display text-[34px] leading-tight text-ink">Plan the evening.<br /><span className="text-muted">Book the table, ready the house.</span></p>
            <p className="mt-3 text-[15px] leading-relaxed text-muted">
              Threshold reads your Bilt account (home, points, Bilt Cash, cards), finds Bilt dining partners near home, and builds a cart you pay for on Bilt Checkout. Nothing is booked or bought until you approve it.
            </p>
            <div className="mt-6 space-y-2">
              {SUGGESTIONS.map((s) => (
                <button key={s} onClick={() => submit(s)} disabled={state.busy}
                  className="block w-full rounded-xl border border-line bg-card px-4 py-3 text-left text-sm text-ink-soft transition hover:border-ink/30 hover:text-ink disabled:opacity-50">
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="mx-auto max-w-2xl space-y-4">
            {items.map((it, i) => <Row key={i}>{renderItem(it, i)}</Row>)}
            {state.busy && !state.pendingConfirm && (
              <div className="flex items-center gap-2 text-sm text-muted">
                <span className="pulse-dot inline-block h-1.5 w-1.5 rounded-full bg-accent" />
                {activeStep ? activeStep.label : "Thinking"}…
              </div>
            )}
          </div>
        )}
        <div ref={bottom} />
      </div>

      <form className="border-t border-line bg-paper/80 px-6 py-4 backdrop-blur lg:px-10" onSubmit={(e) => { e.preventDefault(); void submit(draft); }}>
        <div className="mx-auto flex max-w-2xl items-end gap-2">
          <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={1} maxLength={2000}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void submit(draft); } }}
            placeholder={state.pendingConfirm ? "Approve or decline the card above to continue" : "Ask Threshold…"}
            aria-label="Message"
            className="max-h-40 min-h-[44px] flex-1 resize-none rounded-xl border border-line bg-card px-4 py-2.5 text-[15px] text-ink placeholder:text-faint focus:border-ink/40 focus:outline-none" />
          <button type="submit" disabled={state.busy || !draft.trim()}
            className="h-[44px] rounded-xl bg-ink px-5 text-sm font-medium text-paper transition hover:bg-ink-soft disabled:cursor-not-allowed disabled:opacity-40">
            Send
          </button>
        </div>
        {sendError && <p className="mx-auto mt-2 max-w-2xl text-xs text-live">{sendError}</p>}
      </form>
    </div>
  );

  function renderItem(it: Item, i: number): ReactNode {
    switch (it.kind) {
      case "user":
        return <div className="flex justify-end"><div className="max-w-[85%] rounded-2xl rounded-br-md bg-ink px-4 py-2.5 text-[15px] leading-relaxed text-paper">{it.text}</div></div>;
      case "text":
        return <Markdown text={it.text} />;
      case "steps":
        return (
          <div className="flex flex-wrap gap-1.5">
            {it.steps.map((s) => (
              <span key={s.id} className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] ${s.isError ? "border-amber/30 bg-amber-soft text-amber" : "border-line bg-card text-muted"}`}>
                {!s.done ? <span className="pulse-dot h-1.5 w-1.5 rounded-full bg-accent" /> : <span aria-hidden>{s.isError ? "!" : "✓"}</span>}
                {s.label}
                <span className="font-mono text-[9px] uppercase tracking-wide text-faint">{LOCAL.has(s.name) ? "shop" : "bilt"}</span>
              </span>
            ))}
          </div>
        );
      case "venues":
        return <VenueList venues={it.ids.map((id) => venues.get(id)).filter((v) => !!v)} availability={state.dining.availability} onPick={submit} />;
      case "availability":
        return <AvailabilityCard venue={venues.get(it.venueId)} av={state.dining.availability[it.venueId]} busy={state.busy} onPick={submit} />;
      case "confirm":
        return <ConfirmCard ev={it.ev} resolved={resolved.get(it.ev.id)} pending={state.pendingConfirm?.id === it.ev.id} />;
      case "checkout": {
        const c = state.checkouts.find((x) => x.sessionId === it.sessionId);
        return c ? <CheckoutCard c={c} /> : null;
      }
      case "note": {
        const cls = { plain: "text-muted", accent: "text-accent font-medium", live: "text-live" }[it.tone];
        return <p key={i} className={`text-sm ${cls}`}>{it.text}</p>;
      }
    }
  }
}

const Row = ({ children }: { children: ReactNode }) => <div>{children}</div>;
