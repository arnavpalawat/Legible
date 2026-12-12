import { useEffect, useRef, useState } from "react";
import { api, useDemo } from "./api";
import { Chat } from "./components/Chat";
import { ContextPanel, Tag } from "./components/ContextPanel";
import { SidePanel } from "./components/SidePanel";

function Logo() {
  return (
    <svg viewBox="0 0 32 32" className="h-8 w-8" aria-hidden>
      <rect width="32" height="32" rx="8" className="fill-accent" />
      <path d="M10 24V9h12v15M8 24h16" className="stroke-accent-ink" strokeWidth="2.2" fill="none" strokeLinecap="round" />
      <circle cx="19" cy="17" r="1.2" className="fill-accent-ink" />
    </svg>
  );
}

export default function App() {
  const { state, events, connected } = useDemo();
  const [returnNote, setReturnNote] = useState<string>();
  const handledReturn = useRef(false);

  // Back from Bilt's hosted page: the URL only tells us to look. Whether it was paid comes from Bilt's session read.
  useEffect(() => {
    if (!state || handledReturn.current) return;
    const q = new URLSearchParams(window.location.search);
    const kind = q.get("checkout");
    if (!kind) return;
    handledReturn.current = true;
    window.history.replaceState(null, "", "/");
    setReturnNote(kind === "return" ? "Back from Bilt checkout. Checking the session with Bilt…" : kind === "cancel" ? "Checkout was cancelled on Bilt's page." : "The Bilt checkout session expired.");
    for (const c of state.checkouts) if (!c.mock && c.status === "OPEN") void api.status(c.sessionId).catch(() => {});
  }, [state]);

  // While a real session is open, ask Bilt for its status every few seconds when this tab is visible.
  const openIds = state?.checkouts.filter((c) => !c.mock && c.status === "OPEN").map((c) => c.sessionId).join(",") ?? "";
  useEffect(() => {
    if (!openIds) return;
    const t = setInterval(() => {
      if (document.visibilityState !== "visible") return;
      for (const sid of openIds.split(",")) void api.status(sid).catch(() => {});
    }, 5000);
    return () => clearInterval(t);
  }, [openIds]);

  if (!state) {
    return <div className="flex h-full items-center justify-center text-sm text-muted">{connected ? "Loading…" : "Connecting to the local demo server…"}</div>;
  }

  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between gap-4 border-b border-line px-6 py-3">
        <div className="flex items-center gap-3">
          <Logo />
          <div>
            <p className="font-display text-lg leading-tight text-ink">Threshold</p>
            <p className="text-[11px] leading-tight text-muted">Home concierge · a concept for the Bilt hackathon track, not a Bilt product</p>
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          {state.mode === "live" ? <Tag tone="live">● Live Bilt account · writes need your OK</Tag> : <Tag>Replay · Bilt writes mocked</Tag>}
          {state.checkoutMode === "staging" ? <Tag tone="accent">Checkout: Bilt staging</Tag> : <Tag>Checkout: mock</Tag>}
          {!connected && <Tag tone="amber">Reconnecting…</Tag>}
          <button onClick={() => api.reset().catch(() => {})} disabled={state.busy}
            className="rounded-lg border border-line px-3 py-1.5 text-xs text-ink transition hover:bg-card disabled:opacity-40">
            New conversation
          </button>
        </div>
      </header>

      {returnNote && (
        <div className="flex items-center justify-between gap-3 border-b border-line bg-accent-soft px-6 py-2 text-sm text-accent">
          <span>{returnNote}</span>
          <button className="text-xs underline" onClick={() => setReturnNote(undefined)}>Dismiss</button>
        </div>
      )}

      <main className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[280px_minmax(0,1fr)_340px] xl:grid-cols-[300px_minmax(0,1fr)_380px]">
        <aside className="scroll-thin hidden overflow-y-auto border-r border-line px-6 py-5 lg:block">
          <ContextPanel member={state.member} mode={state.mode} />
        </aside>
        <section className="min-h-0">
          <Chat state={state} events={events} onSend={async (t) => { await api.chat(t); }} />
        </section>
        <aside className="scroll-thin hidden overflow-y-auto border-l border-line px-6 py-5 lg:block">
          <SidePanel state={state} />
        </aside>
      </main>

      <footer className="border-t border-line px-6 py-2 text-[11px] text-faint">
        Built for the Bilt hackathon track. Member data via the Bilt Member MCP ({state.evidence.biltCalls} calls this session); payments on Bilt Checkout's hosted page. The assistant never pays: you approve, then pay on Bilt. Payment status comes from Bilt's checkout session (the checkout card), not from the assistant's text.
      </footer>
    </div>
  );
}
