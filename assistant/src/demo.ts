// The concierge demo's server side: one conversation, its state, and the HTTP API the React app uses.
// Runs on the member's laptop only (Bilt's OAuth redirect allows localhost). It holds every secret:
// the Checkout client secret, the member's Bilt token and each checkout launch code stay here.
//
// Safety properties (tested in test/demo.test.ts):
// - Every Bilt write and every checkout waits for an explicit approve from the app; anything else, including a timeout, is a decline.
// - The launch code (inside checkoutUrl) never goes to the browser's JS, the model, or logs: the app opens
//   /api/checkout/launch, which redirects to Bilt's hosted page.
// - "Paid" comes only from Bilt's session read (status COMPLETED). Return-URL parameters are never trusted.
// - The API answers only same-origin requests on a localhost Host header (no CSRF, no DNS rebinding).
import { createReadStream, existsSync, statSync } from "node:fs";
import { extname, join, normalize, resolve, sep } from "node:path";
import { randomUUID } from "node:crypto";
import type { IncomingMessage, ServerResponse } from "node:http";
import type Anthropic from "@anthropic-ai/sdk";
import type { WriteAttempt } from "@legible/mcp/src/bilt-replay.ts";
import { createAssistant, dollars, type CartView, type CheckoutStart, type PendingAction } from "./agent.ts";
import type { CheckoutProvider, CheckoutSession, CartLine } from "./checkout.ts";
import type { BiltLike } from "./bilt-client.ts";
import { applyToolResult, emptyEvidence, noteEvidence, type Dining, type MemberContext } from "./context.ts";
import { gapsFor } from "./gaps.ts";

export interface DemoOptions {
  anthropic: Anthropic;
  bilt: BiltLike;
  checkout: CheckoutProvider;
  mode: "live" | "replay";
  checkoutMode: "staging" | "mock";
  port: number;                 // the origin checks and Bilt's return URLs use http://localhost:<port>
  staticDir?: string;
  model?: string;
  memberRef?: string;
  confirmTimeoutMs?: number;
  preload?: boolean;            // read the member's context on start (4 Bilt reads)
  log?: (line: string) => void;
}

type ChatEvent =
  | { type: "user"; text: string }
  | { type: "text"; seg: string; delta: string }
  | { type: "tool"; id: string; name: string; label: string; phase: "start" | "end"; isError?: boolean; venueIds?: string[]; venueId?: string }
  | { type: "confirm"; id: string; kind: PendingAction["kind"]; tool: string; summary: string; live: boolean; input: unknown; details: Record<string, unknown> }
  | { type: "confirm_resolved"; id: string; approved: boolean; reason?: string }
  | { type: "mock_write"; tool: string; args: unknown }
  | { type: "checkout"; sessionId: string; mock: boolean; total: string; expiresAt: string }
  | { type: "checkout_status"; sessionId: string; status: string; paid: boolean }
  | { type: "error"; message: string }
  | { type: "turn_end" };

interface CheckoutRecord {
  sessionId: string; mock: boolean; expiresAt: string; total: string; lines: CartLine[]; order: CheckoutStart["order"];
  url: string; issuedAt: number; used: boolean;   // url holds the one-time launch code: server only
  status: string; paid: boolean; checkoutPaymentId: string | null; checkedAt?: number;
}

const LABELS: Record<string, string> = {
  get_loyalty_user: "Reading points and tier", get_bilt_cash_info: "Reading Bilt Cash", get_bilt_cards: "Reading Bilt cards",
  get_all_units: "Reading home", list_my_leases: "Reading leases", get_offers: "Reading offers", omnisearch: "Searching Bilt merchants",
  get_restaurant_by_name: "Looking up restaurant", get_reservation_availability: "Checking live availability", make_reservation: "Booking a table",
  get_latest_reservations: "Reading reservations", list_catalog: "Browsing the home shop", add_to_cart: "Adding to cart",
  remove_from_cart: "Removing from cart", view_cart: "Reviewing cart", start_checkout: "Opening Bilt checkout", checkout_status: "Checking payment status",
};
const label = (name: string) => LABELS[name] ?? name.replace(/_/g, " ");

const MIME: Record<string, string> = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2", ".json": "application/json" };
const LAUNCH_FRESH_MS = 4 * 60_000; // Bilt's launch code lasts about 5 minutes and is single use

export async function createDemo(opts: DemoOptions) {
  const log = opts.log ?? (() => {});
  const allowedHosts = new Set([`localhost:${opts.port}`, `127.0.0.1:${opts.port}`, `[::1]:${opts.port}`]);
  const allowedOrigins = new Set([...allowedHosts].map((h) => `http://${h}`));

  const member: MemberContext = {};
  const dining: Dining = { venues: [], availability: {} };
  let evidence = emptyEvidence();
  let cart: CartView = { merchant: opts.checkout.merchant, lines: [], total: dollars(0), total_cents: 0 };
  const checkouts = new Map<string, CheckoutRecord>();
  const pending = new Map<string, { action: PendingAction; resolve: (ok: boolean) => void; timer: NodeJS.Timeout; event: ChatEvent & { type: "confirm" } }>();
  let events: ChatEvent[] = [];
  const clients = new Set<ServerResponse>();
  let busy = false;
  let seg: string | undefined;
  let lastError: string | undefined;

  const snapshot = () => ({
    mode: opts.mode, checkoutMode: opts.checkoutMode, merchant: opts.checkout.merchant, model: opts.model ?? "claude-opus-5-5",
    busy, member, dining, cart, gaps: gapsFor(evidence), evidence: { biltCalls: evidence.biltCalls, mockedWrites: evidence.mockedWrites.length },
    checkouts: [...checkouts.values()].map((c) => ({ sessionId: c.sessionId, mock: c.mock, total: c.total, expiresAt: c.expiresAt, status: c.status, paid: c.paid, checkoutPaymentId: c.checkoutPaymentId,
      lines: c.lines.map((l) => ({ name: l.item.name, quantity: l.quantity, line_total: dollars(l.item.price_cents * l.quantity) })) })),
    pendingConfirm: [...pending.values()].map((p) => p.event)[0] ?? null,
  });
  const send = (res: ServerResponse, data: unknown) => res.write(`data: ${JSON.stringify(data)}\n\n`);
  const broadcast = (data: unknown) => { for (const c of clients) send(c, data); };
  const emitState = () => broadcast({ type: "state", state: snapshot() });
  const emit = (ev: ChatEvent) => {
    // Text deltas are coalesced in the log so a reconnecting tab gets whole messages.
    const last = events[events.length - 1];
    if (ev.type === "text" && last?.type === "text" && last.seg === ev.seg) last.delta += ev.delta;
    else events.push(ev.type === "text" ? { ...ev } : ev);
    broadcast({ type: "event", event: ev });
  };

  function confirmDetails(a: PendingAction): Record<string, unknown> {
    if (a.kind === "checkout") {
      const v = a.input as CartView;
      return { merchant: v.merchant, total: v.total, lines: v.lines.map((l) => ({ name: l.name, quantity: l.quantity, line_total: l.line_total })), checkoutMode: opts.checkoutMode };
    }
    const i = (a.input ?? {}) as Record<string, unknown>;
    if (a.tool === "make_reservation") {
      const venue = dining.venues.find((v) => v.id === i.merchant_catalog_id);
      return { venue: venue?.name ?? (typeof i.merchant_catalog_id === "string" ? "Unknown venue" : "No venue given"), date: i.reservation_date, time: i.reservation_time, partySize: i.party_size, platform: i.platform };
    }
    return {};
  }

  const confirm = (action: PendingAction) => new Promise<boolean>((resolveConfirm) => {
    const id = randomUUID();
    const live = opts.mode === "live" && action.kind === "bilt";
    const event = { type: "confirm" as const, id, kind: action.kind, tool: action.tool, summary: action.summary, live, input: action.input, details: confirmDetails(action) };
    const timer = setTimeout(() => settle(id, false, "timed out"), opts.confirmTimeoutMs ?? 10 * 60_000);
    pending.set(id, { action, resolve: resolveConfirm, timer, event });
    emit(event);
    emitState();
  });
  function settle(id: string, approved: boolean, reason?: string) {
    const p = pending.get(id);
    if (!p) return false;
    pending.delete(id);
    clearTimeout(p.timer);
    emit({ type: "confirm_resolved", id, approved, reason });
    log(`confirm ${p.action.tool}: ${approved ? "approved" : `declined${reason ? ` (${reason})` : ""}`}`);
    p.resolve(approved);
    emitState();
    return true;
  }

  function onToolEnd(name: string, input: unknown, text: string | undefined, isError: boolean | undefined, isBilt: boolean) {
    noteEvidence(evidence, name, input, text, isBilt);
    if (isBilt) applyToolResult(name, input, text, { member, dining });
    if (isError) log(`tool ${name}: error`);
  }

  async function biltRead(name: string, args: Record<string, unknown>) {
    const r = (await opts.bilt.callTool({ name, arguments: args })) as { content?: { type: string; text?: string }[] };
    const text = (r.content ?? []).map((c) => c.text ?? "").join("\n");
    onToolEnd(name, args, text, false, true);
  }

  let biltNames = new Set<string>();
  async function newAssistant() {
    const a = await createAssistant({
      anthropic: opts.anthropic, bilt: opts.bilt, checkout: opts.checkout, model: opts.model, memberRef: opts.memberRef,
      systemNote: opts.mode === "replay"
        ? "Bilt data in this session is a replay of reads recorded from the member's account. Write tools are mocked: nothing is sent to Bilt. If a result says mocked: true, tell the member it was a mock and nothing was booked. A result with replay_note was recorded for different arguments; mention it if the difference matters (for example a different date)."
        : "Bilt data is live from the member's account. Write tools take effect for real once the member approves them in the app.",
      confirm,
      onText: (delta) => { if (!seg) seg = randomUUID(); emit({ type: "text", seg, delta }); },
      onToolStart: (e) => { seg = undefined; emit({ type: "tool", id: e.id, name: e.name, label: label(e.name), phase: "start" }); },
      onToolEnd: (e) => {
        const isBilt = biltNames.has(e.name);
        onToolEnd(e.name, e.input, e.text, e.isError, isBilt);
        const venueId = e.name === "get_reservation_availability" ? String((e.input as Record<string, unknown>)?.merchant_catalog_id ?? "") : undefined;
        const venueIds = e.name === "omnisearch" || e.name === "get_restaurant_by_name" ? venueIdsIn(e.text) : undefined;
        emit({ type: "tool", id: e.id, name: e.name, label: label(e.name), phase: "end", isError: e.isError, venueId, venueIds });
        emitState();
      },
      onCart: (v) => { cart = v; emitState(); },
      onCheckout: (s, start) => recordCheckout(s, start),
    });
    biltNames = new Set(a.tools.filter((n) => !["list_catalog", "add_to_cart", "remove_from_cart", "view_cart", "start_checkout", "checkout_status"].includes(n)));
    return a;
  }
  let assistant = await newAssistant();

  function recordCheckout(s: CheckoutSession, start: CheckoutStart) {
    const total = dollars(start.lines.reduce((t, l) => t + l.item.price_cents * l.quantity, 0));
    checkouts.set(s.sessionId, { sessionId: s.sessionId, mock: s.mock, expiresAt: s.expiresAt, total, lines: start.lines, order: start.order,
      url: s.checkoutUrl, issuedAt: Date.now(), used: false, status: "OPEN", paid: false, checkoutPaymentId: null });
    log(`checkout session ${s.sessionId} opened${s.mock ? " (mock)" : ""}`);
    emit({ type: "checkout", sessionId: s.sessionId, mock: s.mock, total, expiresAt: s.expiresAt });
    emitState();
  }

  async function refreshStatus(rec: CheckoutRecord) {
    const st = await opts.checkout.status(rec.sessionId);
    const changed = st.status !== rec.status;
    rec.status = st.status;
    rec.paid = st.paid && st.status === "COMPLETED"; // belt and braces: paid only on COMPLETED
    rec.checkoutPaymentId = st.checkoutPaymentId;
    rec.checkedAt = Date.now();
    if (changed) emit({ type: "checkout_status", sessionId: rec.sessionId, status: rec.status, paid: rec.paid });
    emitState();
    return rec;
  }

  function friendlyError(err: unknown): string {
    const e = err as { name?: string; status?: number; message?: string };
    const msg = String(e?.message ?? err);
    if (e?.name === "CredentialsError" || /authentication method|api[_ ]?key|x-api-key/i.test(msg) || e?.status === 401)
      return "Claude credentials are missing or invalid. Add ANTHROPIC_API_KEY to .env.local at the repo root, then restart the demo.";
    if (e?.status === 429) return "Claude is rate limiting us. Try again in a moment.";
    if (e?.status) return `Claude API error ${e.status}.`;
    return msg.slice(0, 300);
  }

  async function runTurn(text: string) {
    busy = true;
    seg = undefined;
    emit({ type: "user", text });
    emitState();
    log("turn started");
    try {
      await assistant.send(text);
    } catch (err) {
      lastError = friendlyError(err);
      log(`turn failed: ${lastError}`);
      emit({ type: "error", message: lastError });
    } finally {
      busy = false;
      seg = undefined;
      emit({ type: "turn_end" });
      emitState();
    }
  }

  if (opts.preload !== false) {
    // The panel shows real context before the first message. Sequential: the live client spaces calls out anyway.
    void (async () => {
      for (const [name, args] of [["get_all_units", {}], ["get_loyalty_user", {}], ["get_bilt_cash_info", { balance_only: true }], ["get_bilt_cards", {}]] as const) {
        try { await biltRead(name, args); } catch (err) { log(`preload ${name} failed: ${(err as Error).message}`); }
      }
      emitState();
    })();
  }

  // ---------- HTTP ----------
  const json = (res: ServerResponse, status: number, body: unknown) => {
    res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
    res.end(JSON.stringify(body));
  };
  async function readJson(req: IncomingMessage): Promise<any> {
    let size = 0;
    const chunks: Buffer[] = [];
    for await (const c of req) { size += c.length; if (size > 16_384) throw new Error("body too large"); chunks.push(c); }
    return JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}");
  }

  function serveStatic(req: IncomingMessage, res: ServerResponse, path: string) {
    if (!opts.staticDir) return json(res, 404, { error: "no UI build" });
    const root = resolve(opts.staticDir);
    let file = normalize(join(root, decodeURIComponent(path)));
    if (file !== root && !file.startsWith(root + sep)) return json(res, 403, { error: "forbidden" });
    if (!existsSync(file) || statSync(file).isDirectory()) file = join(root, "index.html"); // single-page app
    if (!existsSync(file)) return json(res, 404, { error: "UI not built: run npm run demo" });
    res.writeHead(200, {
      "Content-Type": MIME[extname(file)] ?? "application/octet-stream",
      "Cache-Control": file.endsWith("index.html") ? "no-store" : "public, max-age=31536000, immutable",
      "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
    });
    createReadStream(file).pipe(res);
  }

  async function handler(req: IncomingMessage, res: ServerResponse) {
    const url = new URL(req.url ?? "/", "http://localhost");
    const path = url.pathname;
    try {
      if (!path.startsWith("/api/")) return serveStatic(req, res, path);
      // DNS rebinding: only localhost Host headers. CSRF: state-changing calls must come from our own origin as JSON.
      if (!allowedHosts.has(req.headers.host ?? "")) return json(res, 403, { error: "bad host" });
      if (req.method === "POST") {
        if (!allowedOrigins.has(String(req.headers.origin ?? ""))) return json(res, 403, { error: "bad origin" });
        if (!String(req.headers["content-type"] ?? "").startsWith("application/json")) return json(res, 415, { error: "json only" });
      }
      const site = req.headers["sec-fetch-site"];
      if (site && site !== "same-origin" && site !== "none") return json(res, 403, { error: "cross-site" });

      if (req.method === "GET" && path === "/api/events") {
        res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-store", Connection: "keep-alive" });
        send(res, { type: "hello", state: snapshot(), events });
        clients.add(res);
        const ping = setInterval(() => res.write(": ping\n\n"), 20_000);
        req.on("close", () => { clearInterval(ping); clients.delete(res); });
        return;
      }
      if (req.method === "GET" && path === "/api/state") return json(res, 200, snapshot());

      if (req.method === "POST" && path === "/api/chat") {
        const body = await readJson(req);
        const text = typeof body.text === "string" ? body.text.trim() : "";
        if (!text || text.length > 2000) return json(res, 400, { error: "text must be 1-2000 characters" });
        if (busy) return json(res, 409, { error: "busy" });
        void runTurn(text);
        return json(res, 202, { ok: true });
      }
      if (req.method === "POST" && path === "/api/confirm") {
        const body = await readJson(req);
        if (typeof body.id !== "string" || typeof body.approve !== "boolean") return json(res, 400, { error: "id and approve required" });
        // Only an explicit approve: true approves. The id must be the one pending right now.
        return settle(body.id, body.approve === true) ? json(res, 200, { ok: true }) : json(res, 404, { error: "no such pending action" });
      }
      if (req.method === "POST" && path === "/api/reset") {
        if (busy) return json(res, 409, { error: "busy" });
        for (const id of [...pending.keys()]) settle(id, false, "conversation reset");
        assistant = await newAssistant();
        events = [];
        cart = { merchant: opts.checkout.merchant, lines: [], total: dollars(0), total_cents: 0 };
        dining.venues = []; dining.availability = {};
        evidence = emptyEvidence();
        // A new conversation can't launch or re-mint an old conversation's checkout.
        checkouts.clear();
        broadcast({ type: "hello", state: snapshot(), events });
        return json(res, 200, { ok: true });
      }
      if (req.method === "GET" && path === "/api/checkout/launch") {
        // A state-changing GET: only a navigation our own page started (Fetch Metadata; every current browser sends it).
        if (req.headers["sec-fetch-site"] !== "same-origin") return json(res, 403, { error: "open checkout from the Threshold page" });
        const rec = checkouts.get(url.searchParams.get("sid") ?? "");
        if (!rec) return json(res, 404, { error: "unknown checkout session" });
        if (rec.mock) return json(res, 409, { error: "mock checkout: there is no Bilt page. Set BILT_CHECKOUT_CLIENT_SECRET for staging." });
        if (rec.status !== "OPEN") return json(res, 409, { error: `session is ${rec.status}` });
        if (rec.used || Date.now() - rec.issuedAt > LAUNCH_FRESH_MS) {
          // Same Idempotency-Key, orderId and approved lines while open = the same session the member approved,
          // with a fresh one-time launch code (Bilt docs). No new session; anything else is refused below.
          const s = await opts.checkout.createSession(rec.lines, opts.memberRef ?? "local-member", rec.order);
          if (s.sessionId !== rec.sessionId) return json(res, 409, { error: "Bilt opened a different session; start checkout again" });
          rec.url = s.checkoutUrl; rec.issuedAt = Date.now(); rec.used = false;
        }
        rec.used = true;
        log(`checkout ${rec.sessionId}: launched`);
        res.writeHead(302, { Location: rec.url, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" });
        return res.end();
      }
      if (req.method === "GET" && path === "/api/checkout/status") {
        const rec = checkouts.get(url.searchParams.get("sid") ?? "");
        if (!rec) return json(res, 404, { error: "unknown checkout session" });
        await refreshStatus(rec);
        return json(res, 200, { sessionId: rec.sessionId, status: rec.status, paid: rec.paid, checkoutPaymentId: rec.checkoutPaymentId });
      }
      return json(res, 404, { error: "not found" });
    } catch (err) {
      log(`api ${path} failed: ${(err as Error).message}`);
      if (!res.headersSent) json(res, 500, { error: (err as Error).message.slice(0, 200) });
      else res.end();
    }
  }

  return {
    handler,
    snapshot,
    mockWrite: (w: WriteAttempt) => { evidence.mockedWrites.push(w.tool); emit({ type: "mock_write", tool: w.tool, args: w.args }); emitState(); },
    close: () => { for (const id of [...pending.keys()]) settle(id, false, "server stopped"); for (const c of clients) c.end(); },
  };
}

function venueIdsIn(text: string | undefined): string[] {
  try {
    const j = JSON.parse(text ?? "");
    const list = j?.data?.merchants ?? j?.data?.restaurants ?? [];
    return Array.isArray(list) ? list.map((m: { merchant_catalog_id?: string }) => m?.merchant_catalog_id).filter((x): x is string => typeof x === "string") : [];
  } catch { return []; }
}
