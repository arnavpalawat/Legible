// The web demo's server, end to end over real HTTP: scripted Claude, the Bilt replay server and a fake Bilt Checkout API.
// All member data here is synthetic.
import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import type Anthropic from "@anthropic-ai/sdk";
import { callKey, type WriteAttempt, type Cassette } from "@legible/mcp/src/bilt-replay.ts";
import { createDemo } from "../src/demo.ts";
import { replayBilt, nearestRecording } from "../src/bilt-client.ts";
import { biltCheckout, mockCheckout } from "../src/checkout.ts";
import { applyToolResult, emptyEvidence, noteEvidence, type Dining, type MemberContext } from "../src/context.ts";

type Block = { type: "text"; text: string } | { type: "tool_use"; id: string; name: string; input: unknown };
function fakeClaude(turns: { stop: string; content: Block[] }[]) {
  const anthropic = { beta: { messages: { stream: () => {
    const t = turns.shift();
    if (!t) throw new Error("script ran out");
    const handlers: ((d: string) => void)[] = [];
    return {
      on: (_: string, cb: (d: string) => void) => { handlers.push(cb); },
      finalMessage: async () => {
        for (const b of t.content) if (b.type === "text") handlers.forEach((h) => h(b.text));
        return { content: t.content, stop_reason: t.stop };
      },
    };
  } } } } as unknown as Anthropic;
  return anthropic;
}
const use = (id: string, name: string, input: unknown = {}): Block => ({ type: "tool_use", id, name, input });
const say = (text: string) => ({ stop: "end_turn", content: [{ type: "text" as const, text }] });

const VENUE = "11111111-2222-3333-4444-555555555555";
const txt = (v: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(v) }] });
function cassette(): Cassette {
  const ro = { readOnlyHint: true };
  return {
    tools: [
      { name: "get_all_units", inputSchema: { type: "object" }, annotations: ro },
      { name: "get_loyalty_user", inputSchema: { type: "object" }, annotations: ro },
      { name: "get_bilt_cash_info", inputSchema: { type: "object" }, annotations: ro },
      { name: "get_bilt_cards", inputSchema: { type: "object" }, annotations: ro },
      { name: "omnisearch", inputSchema: { type: "object" }, annotations: ro },
      { name: "get_reservation_availability", inputSchema: { type: "object" }, annotations: ro },
      { name: "make_reservation", inputSchema: { type: "object" } },
    ],
    calls: {
      [callKey("get_all_units", {})]: txt({ success: true, data: { currentlySelectedUnit: { address: "1 Test St", city: "Testville", state: "ZZ", inNetworkUnit: false, isMortgage: false, autopayEnabled: false } } }),
      [callKey("get_loyalty_user", {})]: txt({ success: true, data: { currentTierName: "Blue Tier", nextTierName: "Silver Tier", availablePoints: 1234, biltCashCents: 2500 }, model_guidance: ["x".repeat(500)] }),
      [callKey("get_bilt_cash_info", { balance_only: true })]: txt({ success: true, data: { biltCashBalanceCents: 2500, expiringByMonth: [{ expires: "Jan 31, 2027", amount: "$5.00" }] } }),
      [callKey("get_bilt_cards", {})]: txt({ success: true, data: { content: [{ cardProduct: "Bilt Blue", cardStatus: "ACTIVE", cardType: "VIRTUAL", cardNumberLast4: "0000" }] } }),
      [callKey("omnisearch", { query: "dinner", location_name: "Testville, ZZ", categories: ["DINING"] })]: txt({ success: true, data: { merchants: [
        { name: "Test Bistro", merchant_catalog_id: VENUE, category: "DINING", address: { city: "Testville" }, offers: [{ value_type: "EARN_POINTS", total_value: "4X", components: [] }], ranking: { why: ["1.0 mi away"] } },
      ] } }),
      [callKey("get_reservation_availability", { merchant_catalog_id: VENUE, party_size: 5, start_time: "2026-12-19T17:00:00", end_time: "2026-12-19T21:00:00" })]: txt({ success: true, data: {
        available_reservations: [{ time: "7:00 PM", raw_time: "19:00:00", raw_date: "2026-12-19", platform: "open_table", type_id: "1", booking_url: "https://example.com/slot" }],
        platform_info: { open_table: { booking_method: "redirect" } }, reservation_platform: "OpenTable" } }),
    },
  };
}

// Fake Bilt Checkout staging. Each create returns a new launch code; status is whatever the test sets.
function fakeCheckoutApi() {
  const state = { status: "OPEN", creates: 0, bodies: [] as any[], keys: [] as string[] };
  const fetchImpl = (async (url: string | URL, init: RequestInit = {}) => {
    const u = String(url);
    if (u.endsWith("/token")) return Response.json({ access_token: "tok_test", expires_in: 900 });
    if (u.endsWith("/checkout-sessions") && init.method === "POST") {
      state.creates++;
      state.bodies.push(JSON.parse(String(init.body)));
      state.keys.push((init.headers as Record<string, string>)["Idempotency-Key"]);
      return Response.json({ data: { sessionId: "sess_1", status: "OPEN", launchCode: `lc_secret_${state.creates}`, expiresAt: "2026-12-12T23:00:00Z" } });
    }
    if (u.endsWith("/checkout-sessions/sess_1")) return Response.json({ data: { sessionId: "sess_1", status: state.status, checkoutPaymentId: state.status === "OPEN" ? null : "pay_1" } });
    return new Response("{}", { status: 404 });
  }) as typeof fetch;
  return { state, fetchImpl };
}

const items = [{ id: "napkins", name: "Napkins (6)", price_cents: 2400 }, { id: "candles", name: "Candles (3)", price_cents: 1600 }];

async function startDemo(turns: { stop: string; content: Block[] }[], opts: { checkout?: "fake" | "mock"; confirmTimeoutMs?: number } = {}) {
  const writes: WriteAttempt[] = [];
  let demo: Awaited<ReturnType<typeof createDemo>> | undefined;
  const bilt = await replayBilt(cassette(), (w) => { writes.push(w); demo?.mockWrite(w); });
  const api = fakeCheckoutApi();
  const checkout = opts.checkout === "mock" ? mockCheckout("Test Shop", items)
    : biltCheckout({ clientId: "c", clientSecret: "s", merchant: "Test Shop", items, fetchImpl: api.fetchImpl });
  const server: Server = createServer((req, res) => demo!.handler(req, res));
  await new Promise<void>((ok) => server.listen(0, "127.0.0.1", ok));
  const port = (server.address() as AddressInfo).port;
  demo = await createDemo({ anthropic: fakeClaude(turns), bilt, checkout, mode: "replay", checkoutMode: opts.checkout === "mock" ? "mock" : "staging",
    port, preload: true, confirmTimeoutMs: opts.confirmTimeoutMs });
  const base = `http://127.0.0.1:${port}`;
  const origin = `http://localhost:${port}`;
  const post = (path: string, body: unknown, headers: Record<string, string> = {}) =>
    fetch(`${base}${path}`, { method: "POST", headers: { "Content-Type": "application/json", Origin: origin, ...headers }, body: JSON.stringify(body) });
  const state = async () => (await fetch(`${base}/api/state`)).json() as Promise<any>;
  const until = async <T>(fn: () => Promise<T | undefined | null | false>, ms = 3000): Promise<T> => {
    const end = Date.now() + ms;
    for (;;) { const v = await fn(); if (v) return v; if (Date.now() > end) throw new Error("timed out"); await new Promise((r) => setTimeout(r, 15)); }
  };
  // Everything the browser could ever see over the event stream.
  let streamed = "";
  const ac = new AbortController();
  void fetch(`${base}/api/events`, { signal: ac.signal }).then(async (r) => {
    const reader = r.body!.getReader();
    for (;;) { const { value, done } = await reader.read(); if (done) break; streamed += new TextDecoder().decode(value); }
  }).catch(() => {});
  const close = () => { ac.abort(); demo!.close(); server.close(); };
  return { base, origin, post, state, until, writes, api, close, streamed: () => streamed };
}

test("full concierge turn: context, dining, a mocked booking and a checkout, each only after an approve", async () => {
  const d = await startDemo([
    { stop: "tool_use", content: [use("a", "get_all_units"), use("b", "omnisearch", { query: "dinner", location_name: "Testville, ZZ", categories: ["DINING"] })] },
    { stop: "tool_use", content: [use("c", "get_reservation_availability", { merchant_catalog_id: VENUE, party_size: 5, start_time: "2026-12-19T17:00:00", end_time: "2026-12-19T21:00:00" })] },
    { stop: "tool_use", content: [use("d", "make_reservation", { platform: "open_table", party_size: 5, reservation_date: "2026-12-19", reservation_time: "19:00:00", merchant_catalog_id: VENUE, type_id: "1" })] },
    { stop: "tool_use", content: [use("e", "add_to_cart", { item_id: "napkins", quantity: 1 }), use("f", "add_to_cart", { item_id: "candles", quantity: 2 }), use("g", "start_checkout")] },
    say("Table requested and checkout is ready."),
  ]);
  try {
    const st0 = await d.until(async () => { const s = await d.state(); return s.member.biltCash && s.member.cards ? s : null; });
    assert.equal(st0.member.home.city, "Testville");
    assert.equal(JSON.stringify(st0).includes("1 Test St"), false, "the street address never reaches the UI");
    assert.equal(JSON.stringify(st0).includes("0000"), false, "card numbers never reach the UI");
    assert.deepEqual(st0.member.biltCash.expiring, [{ expires: "Jan 31, 2027", amount: "$5.00" }]);

    assert.equal((await d.post("/api/chat", { text: "Hosting 4 friends Saturday" })).status, 202);
    assert.equal((await d.post("/api/chat", { text: "again" })).status, 409, "one turn at a time");

    // The reservation waits for the member, with the venue name resolved for the card.
    const c1 = await d.until(async () => (await d.state()).pendingConfirm);
    assert.equal(c1.tool, "make_reservation");
    assert.equal(c1.kind, "bilt");
    assert.equal(c1.live, false);
    assert.equal(c1.details.venue, "Test Bistro");
    assert.equal(c1.details.partySize, 5);
    assert.equal(d.writes.length, 0, "nothing reaches Bilt before the approve");
    assert.equal((await d.post("/api/confirm", { id: c1.id, approve: "yes" })).status, 400, "only a boolean approve counts");
    assert.equal((await d.post("/api/confirm", { id: "not-the-id", approve: true })).status, 404);
    assert.equal((await d.post("/api/confirm", { id: c1.id, approve: true })).status, 200);
    assert.equal((await d.post("/api/confirm", { id: c1.id, approve: true })).status, 404, "an approve is used once");

    const c2 = await d.until(async () => { const p = (await d.state()).pendingConfirm; return p?.tool === "start_checkout" ? p : null; });
    assert.equal(d.writes.length, 1);
    assert.equal(d.writes[0].tool, "make_reservation");
    assert.equal(c2.details.total, "$56.00");
    assert.equal(d.api.state.creates, 0, "no Checkout session before the approve");
    await d.post("/api/confirm", { id: c2.id, approve: true });

    const done = await d.until(async () => { const s = await d.state(); return !s.busy && s.checkouts.length ? s : null; });
    assert.equal(done.checkouts[0].sessionId, "sess_1");
    assert.equal(done.checkouts[0].paid, false);
    assert.equal(done.cart.total, "$56.00");
    assert.equal(done.dining.venues[0].bestOffer, "4X");
    assert.equal(done.dining.availability[VENUE].bookingMethod, "redirect");
    assert.ok(done.gaps.find((g: any) => g.id === "write-hold").seen);
    assert.deepEqual(d.api.state.bodies[0].lineItems.map((l: any) => [l.integratorSkuId, l.quantity, l.amountCents]), [["napkins", 1, 2400], ["candles", 2, 3200]]);
    assert.equal(d.api.state.bodies[0].redirectOverrides, undefined);

    // Launch: a redirect to Bilt's page; the second launch re-mints the one-time code for the same session and order.
    const launch = (site?: string) => fetch(`${d.base}/api/checkout/launch?sid=sess_1`, { redirect: "manual", headers: site ? { "Sec-Fetch-Site": site } : {} });
    const l1 = await launch("same-origin");
    assert.equal(l1.status, 302);
    assert.equal(l1.headers.get("location"), "https://staging.biltrewards.com/checkout/sess_1#launchCode=lc_secret_1");
    const l2 = await launch("same-origin");
    assert.match(l2.headers.get("location")!, /lc_secret_2$/);
    assert.equal(d.api.state.keys[0], d.api.state.keys[1], "same Idempotency-Key");
    assert.equal(d.api.state.bodies[0].orderId, d.api.state.bodies[1].orderId, "same orderId");
    assert.deepEqual(d.api.state.bodies[0].lineItems, d.api.state.bodies[1].lineItems, "the approved lines");
    // Only a navigation started by our own page may launch: not cross-site, and not without Fetch Metadata.
    assert.equal((await launch("cross-site")).status, 403);
    assert.equal((await launch("same-site")).status, 403);
    assert.equal((await launch()).status, 403);
    assert.equal(d.api.state.creates, 2);

    // Paid only when Bilt's session read says COMPLETED.
    for (const [status, paid] of [["OPEN", false], ["CAPTURED", false], ["PROCESSING", false], ["COMPLETED", true]] as const) {
      d.api.state.status = status;
      const s = await (await fetch(`${d.base}/api/checkout/status?sid=sess_1`)).json() as any;
      assert.equal(s.paid, paid, status);
    }
    await new Promise((r) => setTimeout(r, 50));
    assert.doesNotMatch(d.streamed(), /lc_secret/, "launch codes never reach the browser's event stream");
    assert.doesNotMatch(JSON.stringify(await d.state()), /lc_secret|tok_test/);
    assert.match(d.streamed(), /"paid":true/);

    // A new conversation drops old checkouts: they can't be launched or re-minted from it.
    assert.equal((await d.post("/api/reset", {})).status, 200);
    assert.equal((await d.state()).checkouts.length, 0);
    assert.equal((await launch("same-origin")).status, 404);
  } finally { d.close(); }
});

test("a declined or timed-out write never reaches Bilt", async () => {
  const d = await startDemo([
    { stop: "tool_use", content: [use("w1", "make_reservation", { platform: "open_table", party_size: 2, reservation_date: "2026-12-19", reservation_time: "19:00:00" })] },
    say("OK, not booked."),
    { stop: "tool_use", content: [use("w2", "make_reservation", { platform: "open_table", party_size: 2, reservation_date: "2026-12-19", reservation_time: "19:00:00" })] },
    say("Timed out."),
  ], { confirmTimeoutMs: 200 });
  try {
    await d.post("/api/chat", { text: "book it" });
    const c = await d.until(async () => (await d.state()).pendingConfirm);
    await d.post("/api/confirm", { id: c.id, approve: false });
    await d.until(async () => !(await d.state()).busy);
    await d.post("/api/chat", { text: "book it again" });
    await d.until(async () => { const s = await d.state(); return !s.busy && d.streamed().includes("timed out") ? s : null; });
    assert.equal(d.writes.length, 0);
  } finally { d.close(); }
});

test("the API refuses cross-origin, non-JSON and foreign-Host requests", async () => {
  const d = await startDemo([]);
  try {
    assert.equal((await d.post("/api/chat", { text: "hi" }, { Origin: "https://evil.example" })).status, 403);
    const noOrigin = await fetch(`${d.base}/api/chat`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    assert.equal(noOrigin.status, 403);
    assert.equal((await d.post("/api/chat", { text: "hi" }, { "Content-Type": "text/plain" })).status, 415);
    // fetch won't let us forge Host, so use a raw request.
    const { request } = await import("node:http");
    const status = await new Promise<number>((ok) => {
      const u = new URL(d.base);
      request({ host: u.hostname, port: u.port, path: "/api/state", headers: { Host: "rebind.example:80" } }, (r) => { r.resume(); ok(r.statusCode!); }).end();
    });
    assert.equal(status, 403);
    assert.equal((await d.post("/api/chat", { text: "x".repeat(2001) })).status, 400);
  } finally { d.close(); }
});

test("mock checkout can't be launched and never reads as paid", async () => {
  const d = await startDemo([
    { stop: "tool_use", content: [use("e", "add_to_cart", { item_id: "napkins", quantity: 1 }), use("g", "start_checkout")] },
    say("Mock checkout opened."),
  ], { checkout: "mock" });
  try {
    await d.post("/api/chat", { text: "buy napkins" });
    const c = await d.until(async () => (await d.state()).pendingConfirm);
    await d.post("/api/confirm", { id: c.id, approve: true });
    const s = await d.until(async () => { const s = await d.state(); return s.checkouts.length && !s.busy ? s : null; });
    const sid = s.checkouts[0].sessionId;
    assert.equal((await fetch(`${d.base}/api/checkout/launch?sid=${sid}`, { redirect: "manual", headers: { "Sec-Fetch-Site": "same-origin" } })).status, 409);
    const st = await (await fetch(`${d.base}/api/checkout/status?sid=${sid}`)).json() as any;
    assert.equal(st.paid, false);
  } finally { d.close(); }
});

test("replay serves the nearest recording for other arguments and says so", async () => {
  const c = cassette();
  const near = nearestRecording(c, "get_reservation_availability", { merchant_catalog_id: VENUE, party_size: 4, start_time: "2026-12-12T18:00:00", end_time: "2026-12-12T21:00:00" });
  assert.ok(near);
  const bilt = await replayBilt(c, () => {});
  const r = await bilt.callTool({ name: "get_reservation_availability", arguments: { merchant_catalog_id: VENUE, party_size: 4, start_time: "2026-12-12T18:00:00", end_time: "2026-12-12T21:00:00" } }) as any;
  const j = JSON.parse(r.content[0].text);
  assert.match(j.replay_note, /no recording for these exact arguments/);
  assert.equal(j.success, true);
  // Another venue's recording never stands in: a different merchant id is simply not recorded.
  const other = await bilt.callTool({ name: "get_reservation_availability", arguments: { merchant_catalog_id: "someone-else", party_size: 5, start_time: "2026-12-19T17:00:00", end_time: "2026-12-19T21:00:00" } }) as any;
  assert.equal(other.isError, true);
  assert.match(other.content[0].text, /NOT_RECORDED/);
  // A write is still mocked, never "nearest".
  const w = await bilt.callTool({ name: "make_reservation", arguments: { party_size: 2 } }) as any;
  assert.match(w.content[0].text, /mocked/);
});

test("context parsing handles both omnisearch offer shapes and failed availability", () => {
  const state: { member: MemberContext; dining: Dining } = { member: {}, dining: { venues: [], availability: {} } };
  applyToolResult("omnisearch", {}, JSON.stringify({ success: true, data: { merchants: [
    { name: "A", merchant_catalog_id: "a", category: "DINING", offers: [{ value_type: "EARN_POINTS", value: "1X" }, { value_type: "BENEFIT_ACCESS" }] },
    { name: "B", merchant_catalog_id: "b", category: "DINING", offers: [{ value_type: "EARN_POINTS", total_value: "4X", components: [{ value: "3X" }] }] },
  ] } }), state);
  assert.deepEqual(state.dining.venues.map((v) => [v.id, v.bestOffer]), [["a", "1X"], ["b", "4X"]]);
  applyToolResult("get_reservation_availability", { merchant_catalog_id: "b" }, JSON.stringify({ success: false, error_code: "UNSUPPORTED_PLATFORM", error: "not through Bilt" }), state);
  assert.equal(state.dining.availability.b.status, "unsupported");
  applyToolResult("list_my_leases", {}, JSON.stringify({ leases: [] }), state);
  assert.equal(state.member.leases?.count, 0);
  assert.equal(applyToolResult("get_loyalty_user", {}, "not json", state), false);
  const ev = emptyEvidence();
  noteEvidence(ev, "get_reservation_availability", { merchant_catalog_id: "b" }, JSON.stringify({ success: false, error_code: "UNSUPPORTED_PLATFORM", model_guidance: ["g".repeat(100)] }), true);
  assert.deepEqual(ev.unsupportedVenues, ["b"]);
  assert.ok(ev.guidanceBytes > 100);
});
