// The MCP App checkout card: tool _meta points at the ui:// resources, the resources serve static HTML with no
// secrets, and the tools' text output is exactly what it was before the card (clients without MCP Apps see no change).
import { test } from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { handle } from "../src/handler.ts";
import { createWhop } from "../src/whop.ts";
import { biltCheckout } from "../../assistant/src/checkout.ts";
import { createBiltStoreCheckout } from "../src/bilt-store-checkout.ts";
import { mintPromo, mockPromoBackend } from "../src/whop-promo.ts";
import { BILT_CARD_URI, CARD_MIME, CARD_RESULT_KEY, WHOP_CARD_URI } from "../src/checkout-card.ts";
import { cardHtml } from "../src/checkout-card-html.ts";

const SECRET = "bilt-client-secret-never-shown";
// Sentinels for every secret the server environment can hold: none may appear in a card or a tool result.
const ENV_SECRETS = {
  BILT_CHECKOUT_CLIENT_SECRET: "sentinel-bilt-secret-4af1",
  WHOP_API_KEY: "sentinel-whop-key-77c2",
  WHOP_PROMO_API_KEY: "sentinel-whop-promo-9d0e",
  WHOP_WEBHOOK_SECRET: "sentinel-whop-webhook-31aa",
  WHOP_CLIENT_SECRET: "sentinel-whop-oauth-58bb",
};
Object.assign(process.env, ENV_SECRETS);

const variant = (id: string, account: string) => ({
  id, title: "Monthly", description: null, formatted_price: "$10.00 / month", billing_type: "renewal",
  billing_period: 30, trial_period_days: null, expiration_days: null, visibility: "visible",
  purchase_url: `https://whop.com/checkout/${id}`, account: { id: account }, product: { id: "prod_1", title: "<img src=x onerror=alert(1)>" },
  initial_price_due: { currency: "usd", amount: "10.00", decimals: 2 },
});
const routes: Record<string, unknown> = {
  "/companies/acme": { id: "biz_acme", title: "Acme", route: "acme", description: "We teach things." },
  "/products?account_id=biz_acme": { data: [{ id: "prod_1", title: "Course", route: "c", headline: null, description: "Video",
    member_count: 0, average_review_rating: 0, published_reviews_count: 0, default_variant: { id: "plan_1" } }] },
  "/variants?product_ids=prod_1": { data: [variant("plan_1", "biz_acme")] },
  "/variants/plan_1": variant("plan_1", "biz_acme"),
};
const whop = createWhop((async (input: string | URL) => {
  const u = new URL(String(input));
  const q = [...u.searchParams].filter(([k]) => !["first", "order"].includes(k)).map(([k, v]) => `${k}=${v}`).join("&");
  const key = u.pathname.replace("/api/v1", "") + (q ? `?${q}` : "");
  return key in routes ? Response.json(routes[key]) : new Response("not found", { status: 404 });
}) as typeof fetch, undefined);

const fakeBilt = () => biltCheckout({
  clientId: "partner-bilt-hackathon", clientSecret: SECRET, merchant: "Bilt staging", items: [],
  fetchImpl: (async (url: string | URL, init: RequestInit = {}) => {
    const u = String(url);
    if (u.endsWith("/token")) return Response.json({ access_token: "tok_never_shown", expires_in: 900 });
    if (u.endsWith("/checkout-sessions") && init.method === "POST") {
      return Response.json({ data: { sessionId: "sess_1", status: "OPEN", launchCode: "lc_secret_code", expiresAt: "2099-01-01T00:00:00Z" } });
    }
    if (u.includes("/checkout-sessions/sess_1")) return Response.json({ data: { sessionId: "sess_1", status: "OPEN" } });
    return new Response("not found", { status: 404 });
  }) as typeof fetch,
});

const NOW = Date.parse("2026-12-12T12:00:00Z");
async function connect(stores: string[], promo = mockPromoBackend("biz_acme")) {
  const bilt = createBiltStoreCheckout({ stores: new Set(stores), provider: fakeBilt(), secret: SECRET, now: () => NOW, promo });
  const fetchHere = ((url: string | URL, init?: RequestInit) => handle(new Request(url, init), whop, { log: () => {}, bilt })) as typeof fetch;
  const client = new Client({ name: "agent", version: "0" });
  await client.connect(new StreamableHTTPClientTransport(new URL("http://legible.test/mcp/acme"), { fetch: fetchHere }));
  return { client, promo };
}
type Result = { content: { type: string; text: string }[]; isError?: boolean; _meta?: Record<string, any> };
const call = async (client: Client, name: string, args: Record<string, unknown>) => (await client.callTool({ name, arguments: args })) as Result;
const NO_SECRETS = [SECRET, "tok_never_shown", "lc_secret_code", "launchCode", ...Object.values(ENV_SECRETS)];

test("checkout tools point at their card in _meta (current and legacy keys)", async () => {
  const { client } = await connect(["acme"]);
  const tools = (await client.listTools()).tools;
  const meta = (name: string) => tools.find((t) => t.name === name)?._meta as Record<string, any> | undefined;
  assert.equal(meta("checkout_with_bilt")?.ui?.resourceUri, BILT_CARD_URI);
  assert.equal(meta("checkout_with_bilt")?.["ui/resourceUri"], BILT_CARD_URI);
  assert.equal(meta("create_checkout_link")?.ui?.resourceUri, WHOP_CARD_URI);
  assert.equal(meta("create_checkout_link")?.["ui/resourceUri"], WHOP_CARD_URI);
  // The card calls these; no visibility restriction means both the model and the card can.
  for (const t of ["bilt_checkout_status", "check_affordability", "search_products"]) assert.equal(meta(t)?.ui, undefined);
});

test("the card resources serve MCP App HTML with no secrets; only the Whop card frames anything", async () => {
  const { client } = await connect(["acme"]);
  const listed = (await client.listResources()).resources.map((r) => r.uri).sort();
  assert.deepEqual(listed, [BILT_CARD_URI, WHOP_CARD_URI].sort());
  for (const uri of [BILT_CARD_URI, WHOP_CARD_URI]) {
    const { contents } = await client.readResource({ uri });
    assert.equal(contents.length, 1);
    const c = contents[0] as { uri: string; mimeType: string; text: string; _meta?: Record<string, any> };
    assert.equal(c.uri, uri);
    assert.equal(c.mimeType, CARD_MIME);
    assert.match(c.text, /^<!DOCTYPE html>/);
    assert.match(c.text, /ui\/initialize/);
    for (const s of NO_SECRETS) assert.ok(!c.text.includes(s) && !JSON.stringify(c._meta ?? {}).includes(s), `${uri} leaks ${s}`);
    assert.ok(!c.text.includes("__KIND__"));
    if (uri === WHOP_CARD_URI) assert.deepEqual(c._meta?.ui?.csp?.frameDomains, ["https://cdn.whop.com"]);
    else assert.equal(c._meta?.ui?.csp, undefined); // Bilt sends X-Frame-Options: DENY: the Bilt card frames nothing
  }
});

test("stores without pay with Bilt get only the Whop card", async () => {
  const { client } = await connect([]);
  assert.deepEqual((await client.listResources()).resources.map((r) => r.uri), [WHOP_CARD_URI]);
});

test("create_checkout_link text is unchanged; the card's names ride on result _meta", async () => {
  const { client } = await connect(["acme"]);
  const r = await call(client, "create_checkout_link", { plan_id: "plan_1" });
  assert.equal(r.content.length, 1);
  assert.equal(r.content[0].text, JSON.stringify({
    checkout_url: "https://whop.com/checkout/plan_1", price: "$10.00 / month",
    note: "Give this link to the person; they complete payment themselves.",
  }, null, 2));
  assert.deepEqual(r._meta?.[CARD_RESULT_KEY], { store: "Acme", plan: "<img src=x onerror=alert(1)> - Monthly", plan_id: "plan_1" });
  assert.equal((r as { structuredContent?: unknown }).structuredContent, undefined);
});

test("checkout_with_bilt text keeps its fields and order; the card's names ride on result _meta", async () => {
  const promo = mockPromoBackend("biz_acme");
  const { client } = await connect(["acme"], promo);
  const plain = await call(client, "checkout_with_bilt", { plan_id: "plan_1" });
  assert.ok(!plain.isError);
  assert.deepEqual(Object.keys(JSON.parse(plain.content[0].text)),
    ["checkout_link", "plan_id", "line_item", "amount", "plan_price", "environment", "link_expires_at", "status", "paid", "note"]);
  assert.deepEqual(plain._meta?.[CARD_RESULT_KEY], { store: "Acme", plan: "<img src=x onerror=alert(1)> - Monthly" });
  for (const s of NO_SECRETS) assert.ok(!JSON.stringify(plain).includes(s), `result leaks ${s}`);

  const minted = await mintPromo(promo, { companyId: "biz_acme", code: "BILT-AAAA", cents: 250, plan: variant("plan_1", "biz_acme") as never,
    expiresAt: new Date(NOW + 3600_000).toISOString(), idempotencyKey: "k1" });
  assert.ok(minted.ok);
  const withCoupon = await call(client, "checkout_with_bilt", { plan_id: "plan_1", coupon_code: "BILT-AAAA" });
  assert.ok(!withCoupon.isError, withCoupon.content[0].text);
  const d = JSON.parse(withCoupon.content[0].text);
  assert.deepEqual(Object.keys(d),
    ["checkout_link", "plan_id", "line_item", "amount", "plan_price", "first_payment", "coupon", "environment", "link_expires_at", "status", "paid", "note"]);
  assert.equal(d.amount, "$7.50");
  assert.deepEqual({ kind: d.coupon.kind, points: d.coupon.points, off: d.coupon.amount_off }, { kind: "points", points: 200, off: "$2.50" });

  // Points on the Bilt side: the card reads points_applied (and renders it as text, like the rest).
  const withPoints = await call(client, "checkout_with_bilt", { plan_id: "plan_1", points: 200 });
  assert.ok(!withPoints.isError, withPoints.content[0].text);
  const p = JSON.parse(withPoints.content[0].text);
  assert.deepEqual(Object.keys(p),
    ["checkout_link", "plan_id", "line_item", "amount", "plan_price", "first_payment", "points_applied", "deducted", "environment", "link_expires_at", "status", "paid", "note"]);
  assert.equal(p.amount, "$7.50");
  assert.deepEqual({ points: p.points_applied.points, off: p.points_applied.amount_off }, { points: 200, off: "$2.50" });
  assert.match(cardHtml("bilt"), /points_applied/);
  assert.match(cardHtml("bilt"), /not actually deducted/);
});

test("the card opens only our own Bilt links and whop.com links", () => {
  // Run the card's own safeUrl (cut from the HTML) in a VM.
  const html = cardHtml("bilt");
  const src = html.slice(html.indexOf("function safeUrl"), html.indexOf("function line("));
  const hosts = /var BILT_LINK_HOSTS = (\[[^\]]*\]);/.exec(html)![1];
  const safeUrl = vm.runInNewContext(`var BILT_LINK_HOSTS = ${hosts}; ${src}; safeUrl`, { URL }) as (u: unknown, k: string) => string | null;
  const ok = (u: string, k: string) => assert.ok(safeUrl(u, k), `${u} should open`);
  const no = (u: unknown, k: string) => assert.equal(safeUrl(u, k), null, `${String(u)} must not open`);
  ok("https://legibleperi.netlify.app/mcp/momentum-labs-57cd/bilt-checkout/AbC_-9", "bilt");
  ok("http://localhost:5310/mcp/momentum-labs-57cd/bilt-checkout/AbC", "bilt");
  ok("http://127.0.0.1:5310/mcp/x/bilt-checkout/AbC/", "bilt");
  for (const u of ["https://attacker.example/bilt-checkout/token", "https://evilwhop.com/bilt-checkout/x",
    "https://evil.example\\bilt-checkout\\x", "https://legibleperi.netlify.app.evil.com/mcp/x/bilt-checkout/a",
    "http://legibleperi.netlify.app/mcp/x/bilt-checkout/a", "https://user:pw@legibleperi.netlify.app/mcp/x/bilt-checkout/a",
    "https://legibleperi.netlify.app/mcp/x/other/a", "javascript:alert(1)//bilt-checkout/a", "data:text/html,x", 42]) no(u, "bilt");
  ok("https://whop.com/checkout/plan_1", "whop");
  ok("https://sub.whop.com/checkout/plan_1", "whop");
  for (const u of ["https://evilwhop.com/checkout", "https://whop.com.evil/checkout", "http://whop.com/checkout",
    "javascript:alert(1)", "https://whop.com@evil.com/"]) no(u, "whop");
});

test("the card HTML writes data as text, opens only checked links, and never submits anything itself", () => {
  for (const kind of ["bilt", "whop"] as const) {
    const html = cardHtml(kind);
    assert.ok(html.includes(`var KIND = "${kind}"`));
    // No HTML sinks for data: product and store names are creator-controlled.
    for (const sink of ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"]) {
      assert.ok(!html.includes(sink), `card uses ${sink}`);
    }
    assert.ok(!/<form/i.test(html) && !/\.submit\(/.test(html), "card has a form or submits");
    // Links: https (http only on localhost), Bilt links must be our /bilt-checkout/ links, Whop links whop.com.
    assert.match(html, /function safeUrl/);
    assert.match(html, /\/bilt-checkout\\\/\[A-Za-z0-9_-\]\+/);
    // Labels the hard rules require.
    assert.match(html, /Bilt Checkout STAGING: test cards only/);
    assert.match(html, /demo points value/);
    assert.match(html, /the assistant never pays/);
  }
});
