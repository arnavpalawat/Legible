// Pay with Bilt for PEOPLE, with no agent: a public pay page any allowlisted Whop store can link to, and the small JSON
// API behind it (also used by the Get Legible card in web/).
//
//   GET  /pay/<store>/<plan_id>           the page: plan and price, then "How do you want to pay?" Whop or Bilt
//   GET  /pay/<store>/<plan_id>/info      {store, plan, price, bilt, points, ...} for the page
//   POST /pay/<store>/<plan_id>/bilt      {points?} -> a Bilt Checkout STAGING link (create_points_coupon + checkout_with_bilt)
//   GET  /pay/<store>/<plan_id>/status?link=...   bilt_checkout_status
//
// It calls the store MCP's own tools in process (createStoreServer + an in-memory client), so it gets exactly the
// agent path's rules: BILT_CHECKOUT_STORES and WHOP_PROMO_STORES allowlists, the shared Bilt session caps, coupons only
// on WHOP_COMPANY_ID, prices from Whop. On top, because this endpoint is public:
// - points per request are capped (MAX_POINTS), and never so many that the coupon would cover the whole first payment
//   (that would leave a still-usable Whop code); the coupon is used up by checkout_with_bilt, and if anything fails
//   after it was minted, it is archived here. The code is never sent to the browser.
// - per-IP rate limits (per warm instance) on checkouts, coupons and status reads, and an instance-wide coupon cap;
// - POST needs a JSON body and, when the browser sends Origin, our own origin (no CORS headers are ever sent).
// Nothing here pays. The person opens Bilt's page and pays there (staging: test cards only, no real money).
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import type { Whop } from "./whop.ts";
import { parseStoreRef, StoreNotFound, type Resolver } from "./resolve.ts";
import { createStoreServer, loadStore } from "./store-server.ts";
import type { BiltStoreCheckout } from "./bilt-store-checkout.ts";
import type { LogSink } from "./log.ts";
import { archivePromo, findPromo, firstPaymentCents, promoBackend, type PromoBackend } from "./whop-promo.ts";
import { DUMMY_CENTS_PER_POINT, DUMMY_LABEL } from "./points-dummy.ts";
import { PAY_PAGE } from "./pay-page-html.ts";

export const PAY_PREFIX = "/pay/";
const PAY = /^\/pay\/([^/]{1,100})\/(plan_[A-Za-z0-9]{1,40})(?:\/(info|bilt|status))?\/?$/;
export const MAX_POINTS = 1000;          // $12.50 at the demo rate; points are unverified demo data, so keep it small
const MIN_LEFT_CENTS = 100;              // the coupon always leaves at least $1.00 for Bilt
const HOUR = 3600_000;
export const LIMITS = {
  info: { n: 300, ms: HOUR },            // page loads per IP per hour
  checkout: { n: 5, ms: HOUR },          // Bilt checkouts per IP per hour
  coupon: { n: 3, ms: HOUR },            // points coupons per IP per hour
  status: { n: 240, ms: HOUR },          // status reads per IP per hour (the page polls every 10 s for a while)
};
const MAX_COUPONS = 25;                  // points coupons per warm instance, whatever the IPs

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), {
  status, headers: { "content-type": "application/json", "cache-control": "no-store", "x-robots-tag": "noindex" },
});

// The page loads Whop's checkout element (cdn.whop.com, api.whop.com) and nothing else from outside.
export const PAY_CSP = [
  "default-src 'none'", "script-src 'self' 'unsafe-inline' https://cdn.whop.com https://t.whop.tw",
  "style-src 'self' 'unsafe-inline'", "img-src 'self' data: https:", "font-src 'self' data:",
  "connect-src 'self' https://api.whop.com https://t.whop.tw", "frame-src https://cdn.whop.com",
  "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
].join("; ");

export interface PayDeps {
  whop: Whop;
  resolver: Resolver;
  bilt: BiltStoreCheckout;
  log?: LogSink;
  promo?: PromoBackend;   // default promoBackend()
  now?: () => number;
}

// Per-IP sliding windows, per warm instance (Netlify functions are stateless; this bounds one instance).
type Window = Map<string, number[]>;
const windows: Record<keyof typeof LIMITS, Window> = { info: new Map(), checkout: new Map(), coupon: new Map(), status: new Map() };
let couponsMinted = 0;
/** Tests only. */
export const resetPayLimits = () => { for (const w of Object.values(windows)) w.clear(); couponsMinted = 0; };
function allow(kind: keyof typeof LIMITS, ip: string, now: number, peek = false) {
  const { n, ms } = LIMITS[kind];
  const w = windows[kind];
  const hits = (w.get(ip) ?? []).filter((t) => now - t < ms);
  if (hits.length >= n) { w.set(ip, hits); return false; }
  if (!peek) hits.push(now);
  w.set(ip, hits);
  if (w.size > 10_000) w.delete(w.keys().next().value!);
  return true;
}
const clientIp = (req: Request) =>
  req.headers.get("x-nf-client-connection-ip")?.trim() ||
  req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "local";

type ToolResult = { content: { type: string; text: string }[]; isError?: boolean };

export async function handlePay(req: Request, deps: PayDeps): Promise<Response> {
  const url = new URL(req.url);
  const m = PAY.exec(url.pathname);
  const ref = m && parseStoreRef(decodeURIComponent(m[1]));
  if (!m || !ref) return json(404, { error: "Not found. Use /pay/<store>/<plan_id>." });
  const planId = m[2];
  const action = m[3];
  const now = (deps.now ?? Date.now)();

  if (!action) {
    if (req.method !== "GET" && req.method !== "HEAD") return json(405, { error: "Use GET" });
    return new Response(req.method === "HEAD" ? null : PAY_PAGE, {
      headers: {
        "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "content-security-policy": PAY_CSP,
        "referrer-policy": "no-referrer", "x-content-type-options": "nosniff", "x-robots-tag": "noindex",
      },
    });
  }

  // Reads are limited per IP before any Whop or MCP work, so the public endpoints can't be used to flood Whop.
  const ip = clientIp(req);
  if ((action === "info" || action === "status") && !allow(action, ip, now)) {
    return json(429, { error: "Too many requests. Wait a minute." });
  }

  const base = `${url.origin}/mcp`;
  let store;
  try {
    store = await loadStore(ref, deps.whop, deps.resolver, base);
  } catch (e) {
    if (e instanceof StoreNotFound) return json(404, { error: "No such store." });
    return json(502, { error: "Couldn't load the store from Whop. Try again." });
  }
  const v = await deps.whop.variant(planId).catch(() => undefined);
  if (!v || v.account?.id !== store.company.id) return json(404, { error: "No such plan in this store." });

  // The store MCP's own tools, in process, under the same allowlists and caps as an agent's call.
  const server = createStoreServer(ref, deps.whop, { resolver: deps.resolver, base, runId: "pay-page", log: deps.log, bilt: deps.bilt });
  const [ct, st] = InMemoryTransport.createLinkedPair();
  const client = new Client({ name: "legible-pay-page", version: "1.0.0" });
  await Promise.all([server.connect(st), client.connect(ct)]);
  try {
    const tools = new Set((await client.listTools()).tools.map((t) => t.name));
    const call = async (name: string, args: Record<string, unknown>) => {
      const r = (await client.callTool({ name, arguments: args })) as ToolResult;
      const text = r.content?.[0]?.type === "text" ? r.content[0].text : "";
      let data: any;
      try { data = JSON.parse(text); } catch { data = undefined; }
      return { ok: !r.isError && data !== undefined, data, text };
    };
    const first = firstPaymentCents(v);
    const pointsCap = first === undefined ? 0
      : Math.max(0, Math.min(MAX_POINTS, Math.floor((first - MIN_LEFT_CENTS) / DUMMY_CENTS_PER_POINT)));

    if (action === "info") {
      if (req.method !== "GET") return json(405, { error: "Use GET" });
      const bilt = tools.has("checkout_with_bilt") && first !== undefined;
      return json(200, {
        store: store.company.title, plan: [v.product?.title, v.title].filter(Boolean).join(" - ") || v.id,
        plan_id: v.id, price: v.formatted_price, first_payment: first !== undefined ? usd(first) : null,
        checkout_url: v.purchase_url,
        bilt, bilt_environment: "Bilt Checkout STAGING: test cards only, no real money moves",
        points: bilt && tools.has("create_points_coupon") && pointsCap > 0,
        max_points: pointsCap, cents_per_point: DUMMY_CENTS_PER_POINT, points_label: DUMMY_LABEL,
      });
    }

    if (action === "status") {
      if (req.method !== "GET") return json(405, { error: "Use GET" });
      if (!tools.has("bilt_checkout_status")) return json(404, { error: "Pay with Bilt isn't offered by this store." });
      const link = url.searchParams.get("link") ?? "";
      if (!link || link.length > 4096) return json(400, { error: "Pass link=<the checkout link>." });
      const r = await call("bilt_checkout_status", { checkout_link: link });
      if (!r.ok) return json(400, { error: r.text.slice(0, 300) });
      return json(200, { status: r.data.status, paid: r.data.paid === true, amount: r.data.amount, environment: r.data.environment });
    }

    // action === "bilt": open a Bilt checkout for the person.
    if (req.method !== "POST") return json(405, { error: "Use POST" });
    const origin = req.headers.get("origin");
    if (origin && origin !== url.origin) return json(403, { error: "Cross-site requests aren't allowed." });
    if (!req.headers.get("content-type")?.toLowerCase().startsWith("application/json")) return json(415, { error: "Send JSON." });
    let body: { points?: unknown } = {};
    try { body = (await req.json()) ?? {}; } catch { return json(400, { error: "Send JSON." }); }
    const points = body.points === undefined || body.points === null || body.points === "" ? 0 : Number(body.points);
    if (!Number.isSafeInteger(points) || points < 0) return json(400, { error: "Points must be a whole number, 0 or more." });
    if (!tools.has("checkout_with_bilt")) return json(404, { error: "Pay with Bilt isn't offered by this store." });
    if (points > 0 && !tools.has("create_points_coupon")) return json(400, { error: "This store doesn't take Bilt points here. Leave points empty." });
    if (points > pointsCap) {
      return json(400, { error: `At most ${pointsCap.toLocaleString("en-US")} points per checkout here (demo points value).` });
    }
    if (!allow("checkout", ip, now, true)) return json(429, { error: "Too many Bilt checkouts from here. Try again later." });
    if (points > 0) {
      if (couponsMinted >= MAX_COUPONS) return json(429, { error: "Points are busy right now. Try without points, or later." });
      if (!allow("coupon", ip, now)) return json(429, { error: "Too many points checkouts from here. Try without points, or later." });
    }
    allow("checkout", ip, now);

    let code: string | undefined;
    if (points > 0) {
      couponsMinted++; // reserved before the mint, so concurrent requests can't all pass the cap
      const c = await call("create_points_coupon", { plan_id: v.id, points });
      if (!c.ok || typeof c.data?.coupon_code !== "string") {
        couponsMinted--;
        return json(400, { error: c.text.slice(0, 400) || "Couldn't apply the points." });
      }
      code = c.data.coupon_code;
    }
    const r = await call("checkout_with_bilt", { plan_id: v.id, ...(code ? { coupon_code: code } : {}) });
    if (!r.ok || typeof r.data?.checkout_link !== "string") {
      if (code) await retire(deps.promo ?? promoBackend(), store.company.id, code);
      return json(r.ok ? 400 : 502, { error: (r.ok ? "Nothing left to pay with Bilt." : r.text.slice(0, 400)) || "Bilt Checkout didn't open." });
    }
    const d = r.data;
    return json(200, {
      checkout_link: d.checkout_link, amount: d.amount, plan_price: d.plan_price, line_item: d.line_item,
      ...(d.first_payment ? { first_payment: d.first_payment } : {}),
      // Never the code itself (it's already used up; still, it stays server-side).
      ...(d.coupon ? { coupon: { kind: d.coupon.kind, points: d.coupon.points, amount_off: d.coupon.amount_off, label: d.coupon.label } } : {}),
      environment: d.environment, link_expires_at: d.link_expires_at, status: d.status, paid: false,
      note: "Open the link and pay on Bilt's own page. Nothing has been paid yet.",
    });
  } finally {
    await client.close().catch(() => {});
  }
}

// A minted coupon whose checkout didn't open: archive it, so it can't be redeemed on Whop. Best effort.
async function retire(b: PromoBackend, companyId: string, code: string) {
  try {
    const p = await findPromo(b, companyId, code);
    if (p) await archivePromo(b, companyId, p.id);
  } catch { /* the code is single-use and expires in 24 h anyway */ }
}

const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;
