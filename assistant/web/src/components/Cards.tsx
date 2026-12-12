import { useState } from "react";
import type { Availability, CheckoutInfo, ConfirmEvent, Snapshot, Venue } from "../types";
import { api } from "../api";
import { Tag } from "./ContextPanel";

export function VenueList({ venues, availability, onPick }: { venues: Venue[]; availability: Snapshot["dining"]["availability"]; onPick: (text: string) => void }) {
  if (!venues.length) return null;
  return (
    <div className="rise overflow-hidden rounded-xl border border-line bg-card">
      <div className="border-b border-line px-4 py-2.5 text-[11px] font-semibold uppercase tracking-[0.12em] text-muted">Dining near home · Bilt partners</div>
      <ul className="divide-y divide-line">
        {venues.map((v) => {
          const av = availability[v.id];
          return (
            <li key={v.id} className="flex items-start gap-3 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-ink">{v.name}</p>
                <p className="truncate text-xs text-muted">{[v.description, v.city].filter(Boolean).join(" · ")}</p>
                {v.why[0] && <p className="mt-0.5 truncate text-[11px] text-faint">{v.why[0]}</p>}
              </div>
              <div className="flex shrink-0 flex-col items-end gap-1">
                {v.bestOffer && <Tag tone="accent">{v.bestOffer} points</Tag>}
                {av && <AvailabilityTag av={av} />}
                {!av && <button className="text-[11px] text-accent hover:underline" onClick={() => onPick(`Check availability at ${v.name}.`)}>Check tables</button>}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function AvailabilityTag({ av }: { av: Availability }) {
  if (av.status === "available") return <Tag tone="accent">{av.slots.length} tables open</Tag>;
  if (av.status === "unsupported") return <Tag tone="amber">Not bookable via Bilt</Tag>;
  if (av.status === "none") return <Tag>No tables</Tag>;
  return <Tag tone="amber">Couldn't check</Tag>;
}

const fmtDate = (d: string) => {
  const t = new Date(`${d}T12:00:00`);
  return Number.isNaN(t.getTime()) ? d : t.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
};

// "19:00:00" -> "7:00 PM (19:00:00)": readable, with the exact value that will be sent.
const fmtTime = (t: unknown) => {
  if (typeof t !== "string") return "—";
  const m = /^(\d{1,2}):(\d{2})/.exec(t);
  if (!m) return t;
  const h = Number(m[1]);
  return `${((h + 11) % 12) + 1}:${m[2]} ${h < 12 ? "AM" : "PM"} (${t})`;
};

export function AvailabilityCard({ venue, av, busy, onPick }: { venue?: Venue; av?: Availability; busy: boolean; onPick: (text: string) => void }) {
  if (!av) return null;
  const name = venue?.name ?? "This restaurant";
  return (
    <div className="rise rounded-xl border border-line bg-card px-4 py-3">
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-sm font-medium text-ink">{name}</p>
        <span className="text-[11px] text-faint">
          {av.partySize ? `Party of ${av.partySize}` : ""}{av.slots[0]?.date ? ` · ${fmtDate(av.slots[0].date)}` : av.window ? ` · ${fmtDate(av.window.start.slice(0, 10))}` : ""}
        </span>
      </div>
      {av.status === "available" && (
        <>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {av.slots.slice(0, 12).map((s) => (
              <button key={`${s.date}-${s.rawTime}`} disabled={busy}
                onClick={() => onPick(`Book the ${s.time} table at ${name}${av.partySize ? ` for ${av.partySize}` : ""}.`)}
                className="rounded-full border border-line px-2.5 py-1 text-xs tabular-nums text-ink transition hover:border-accent hover:bg-accent-soft hover:text-accent disabled:opacity-50">
                {s.time}
              </button>
            ))}
          </div>
          <p className="mt-2 text-[11px] text-faint">
            {av.platform ? `Via ${av.platform}` : ""}{av.bookingMethod === "redirect" ? " · Bilt reports this platform books by redirect link" : ""}
          </p>
        </>
      )}
      {av.status === "unsupported" && <p className="mt-1.5 text-xs text-amber">Bilt says reservations here aren't available through Bilt ({av.errorCode}).</p>}
      {av.status === "none" && <p className="mt-1.5 text-xs text-muted">No open tables in this window.</p>}
      {av.status === "error" && <p className="mt-1.5 text-xs text-amber">{av.error ?? "Availability check failed."}{av.errorCode ? ` (${av.errorCode})` : ""}</p>}
    </div>
  );
}

export function ConfirmCard({ ev, resolved, pending }: { ev: ConfirmEvent; resolved?: { approved: boolean; reason?: string }; pending: boolean }) {
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string>();
  const [showRaw, setShowRaw] = useState(false);
  const answer = async (approve: boolean) => {
    setSending(true); setError(undefined);
    try { await api.confirm(ev.id, approve); } catch (e) { setError((e as Error).message); setSending(false); }
  };
  const d = ev.details;
  const isCheckout = ev.kind === "checkout";
  const title = isCheckout ? "Open Bilt checkout?" : ev.tool === "make_reservation" ? "Book this table?" : `Run ${ev.tool}?`;
  const banner = isCheckout
    ? d.checkoutMode === "staging" ? { tone: "accent", text: "Bilt Checkout staging · you pay on Bilt's page with a test card" } : { tone: "plain", text: "Mock checkout · no Bilt page opens" }
    : ev.live ? { tone: "live", text: "Live · this runs on your real Bilt account" } : { tone: "plain", text: "Replay · mocked, nothing is sent to Bilt" };
  const bannerCls = { live: "bg-live-soft text-live", accent: "bg-accent-soft text-accent", plain: "bg-paper text-muted" }[banner.tone as "live" | "accent" | "plain"];

  return (
    <div className={`rise overflow-hidden rounded-xl border bg-card shadow-[0_1px_0_rgba(0,0,0,0.02),0_8px_24px_-12px_rgba(20,20,20,0.18)] ${pending && !resolved ? "border-ink/25" : "border-line"}`}>
      <div className={`px-4 py-1.5 text-[11px] font-medium ${bannerCls}`}>{banner.text}</div>
      <div className="px-4 pb-4 pt-3">
        <p className="font-display text-lg text-ink">{title}</p>
        {ev.tool === "make_reservation" && (
          <dl className="mt-2 grid grid-cols-[88px_1fr] gap-y-1 text-sm">
            <dt className="text-muted">Restaurant</dt><dd className="text-ink">{String(d.venue ?? "—")}</dd>
            <dt className="text-muted">Date</dt><dd className="text-ink">{d.date ? fmtDate(String(d.date)) : "—"}</dd>
            <dt className="text-muted">Time</dt><dd className="tabular-nums text-ink">{fmtTime(d.time)}</dd>
            <dt className="text-muted">Party</dt><dd className="text-ink">{d.partySize ? `${d.partySize} people` : "—"}</dd>
            <dt className="text-muted">Platform</dt><dd className="text-ink">{String(d.platform ?? "—")}</dd>
          </dl>
        )}
        {isCheckout && (
          <div className="mt-2">
            <p className="text-xs text-muted">{d.merchant}</p>
            <ul className="mt-1.5 space-y-1 text-sm">
              {(d.lines as { name: string; quantity: number; line_total: string }[]).map((l, i) => (
                <li key={i} className="flex justify-between gap-3"><span className="text-ink-soft">{l.quantity} × {l.name}</span><span className="tabular-nums text-ink">{l.line_total}</span></li>
              ))}
            </ul>
            <div className="mt-2 flex justify-between border-t border-line pt-2 text-sm font-semibold"><span>Total</span><span className="tabular-nums">{d.total}</span></div>
            <p className="mt-2 text-xs text-muted">Nothing is charged here. You review and pay on Bilt's hosted checkout page.</p>
          </div>
        )}
        {!isCheckout && ev.tool !== "make_reservation" && <p className="mt-1 text-sm text-muted">{ev.summary}</p>}

        <button className="mt-3 text-[11px] text-faint hover:text-muted" onClick={() => setShowRaw((s) => !s)}>
          {showRaw ? "Hide" : "Show"} the exact request
        </button>
        {showRaw && <pre className="scroll-thin mt-1.5 max-h-48 overflow-auto rounded-lg bg-paper p-2.5 font-mono text-[11px] leading-snug text-ink-soft">{ev.tool}({JSON.stringify(ev.input, null, 2)})</pre>}

        {resolved ? (
          <p className={`mt-3 text-sm font-medium ${resolved.approved ? "text-accent" : "text-muted"}`}>
            {resolved.approved ? "Approved" : `Declined${resolved.reason ? ` (${resolved.reason})` : ""}`}
          </p>
        ) : pending ? (
          <div className="mt-3 flex gap-2">
            <button disabled={sending} onClick={() => answer(true)}
              className="rounded-lg bg-ink px-4 py-2 text-sm font-medium text-paper transition hover:bg-ink-soft disabled:opacity-50">
              {isCheckout ? "Open checkout" : ev.live ? "Approve and book" : "Approve"}
            </button>
            <button disabled={sending} onClick={() => answer(false)}
              className="rounded-lg border border-line px-4 py-2 text-sm text-ink transition hover:bg-paper disabled:opacity-50">Decline</button>
          </div>
        ) : <p className="mt-3 text-sm text-muted">No longer pending</p>}
        {error && <p className="mt-2 text-xs text-live">{error}</p>}
      </div>
    </div>
  );
}

export function statusView(c: CheckoutInfo) {
  if (c.mock) return { label: "Mock · not payable", tone: "plain" as const };
  if (c.status === "COMPLETED" && c.paid) return { label: "Paid · confirmed by Bilt", tone: "accent" as const };
  if (c.status === "OPEN") return { label: "Awaiting payment on Bilt", tone: "amber" as const };
  return { label: c.status.charAt(0) + c.status.slice(1).toLowerCase(), tone: "plain" as const };
}

export function CheckoutCard({ c }: { c: CheckoutInfo }) {
  const [checking, setChecking] = useState(false);
  const [err, setErr] = useState<string>();
  const sv = statusView(c);
  const check = async () => {
    setChecking(true); setErr(undefined);
    try { await api.status(c.sessionId); } catch (e) { setErr((e as Error).message); } finally { setChecking(false); }
  };
  const paid = c.status === "COMPLETED" && c.paid;
  return (
    <div className={`rise overflow-hidden rounded-xl border bg-card ${paid ? "border-accent/40" : "border-line"}`}>
      <div className="flex items-center justify-between gap-3 px-4 pt-3">
        <p className="font-display text-lg text-ink">{paid ? "Paid on Bilt" : "Bilt checkout"}</p>
        <Tag tone={sv.tone}>{sv.label}</Tag>
      </div>
      <div className="px-4 pb-4 pt-1">
        <p className="text-sm text-muted">{c.lines.length} item{c.lines.length === 1 ? "" : "s"} · <span className="font-medium text-ink">{c.total}</span></p>
        <p className="mt-0.5 truncate font-mono text-[10px] text-faint" title="Bilt checkout session id">session {c.sessionId}</p>
        {paid && c.checkoutPaymentId && <p className="truncate font-mono text-[10px] text-faint">payment {c.checkoutPaymentId}</p>}
        {!c.mock && c.status === "OPEN" && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button onClick={() => api.launch(c.sessionId)} className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-accent-ink transition hover:opacity-90">Pay on Bilt ↗</button>
            <button onClick={check} disabled={checking} className="rounded-lg border border-line px-3 py-2 text-sm text-ink transition hover:bg-paper disabled:opacity-50">{checking ? "Checking…" : "Check status"}</button>
          </div>
        )}
        {!c.mock && c.status === "OPEN" && <p className="mt-2 text-[11px] text-faint">Staging takes Adyen test cards only. "Paid" shows only when Bilt's session reads COMPLETED.</p>}
        {c.mock && <p className="mt-2 text-[11px] text-faint">Set BILT_CHECKOUT_CLIENT_SECRET in .env.local to open a real Bilt staging session.</p>}
        {err && <p className="mt-2 text-xs text-live">{err}</p>}
      </div>
    </div>
  );
}
