import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createWhop } from "../src/whop.ts";
import { registerPromoTools, PROMO_NOT_CONFIGURED, promoStores } from "../src/promo.ts";

const KEY = "whop_promo_key_never_shown";
const variant = (id: string, account: string, price = "$10.00 / month", due = { currency: "usd", amount: price.match(/[\d.]+/)![0] }) => ({
  id, title: "Monthly", description: null, formatted_price: price, billing_type: "renewal", billing_period: 30,
  trial_period_days: null, expiration_days: null, visibility: "visible", purchase_url: `https://whop.com/checkout/${id}`,
  account: { id: account }, product: { id: "prod_1", title: "Course" }, initial_price_due: due,
});
const routes: Record<string, unknown> = {
  "/companies/acme": { id: "biz_acme", title: "Acme", route: "acme", description: null },
  "/variants/plan_o": variant("plan_o", "biz_other"),
  "/variants/plan_1": variant("plan_1", "biz_acme"),
  "/variants/plan_big": variant("plan_big", "biz_acme", "$199.00"),
  "/variants/plan_eur": variant("plan_eur", "biz_acme", "€10.00", { currency: "eur", amount: "10.00" }),
  "/variants/plan_trial": variant("plan_trial", "biz_acme", "$10.00 / month", { currency: "usd", amount: "0.00" }),
  "/companies/other": { id: "biz_other", title: "Other", route: "other", description: null },
  "/variants/plan_other": variant("plan_other", "biz_other"),
};
const whop = createWhop((async (u: string | URL) => {
  const p = new URL(String(u)).pathname.replace("/api/v1", "");
  return p in routes ? Response.json(routes[p]) : new Response("nf", { status: 404 });
}) as typeof fetch, undefined);

// Fake Whop promo endpoint: records POSTs, never creates anything.
function fakePromo(status = 200) {
  const posts: { url: string; headers: Record<string, string>; body: any }[] = [];
  const fetchImpl = (async (url: string | URL, init: RequestInit = {}) => {
    posts.push({ url: String(url), headers: init.headers as Record<string, string>, body: JSON.parse(String(init.body)) });
    return status === 200 ? Response.json({ id: "promo_1", code: "x", status: "active" })
      : Response.json({ error: { message: "missing scope promo_code:create", type: "unauthorized" } }, { status });
  }) as typeof fetch;
  return { posts, fetchImpl };
}

async function connect(slug: string, opts: Parameters<typeof registerPromoTools>[3] = {}) {
  opts = { ownCompany: "biz_acme", ...opts };
  const server = new McpServer({ name: "store", version: "0" });
  server.registerTool("noop", { description: "x" }, async () => ({ content: [] })); // a store always has tools
  registerPromoTools(server, { key: slug, company: () => whop.company(slug) }, whop, opts);
  const client = new Client({ name: "agent", version: "0" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await server.connect(a); await client.connect(b);
  return client;
}
const call = async (c: Client, args: Record<string, unknown>) => {
  const r = (await c.callTool({ name: "create_points_coupon", arguments: args })) as any;
  return { isError: r.isError === true, text: r.content[0].text as string };
};
const NOW = Date.parse("2026-12-12T00:00:00Z");

test("the tool exists only on opted-in stores", async () => {
  const off = await connect("acme", { stores: new Set(["other"]), apiKey: KEY });
  assert.ok(!(await off.listTools()).tools.some((t) => t.name === "create_points_coupon"));
  assert.deepEqual([...promoStores(" Acme, ,other ")], ["acme", "other"]);
});

test("without a key it says not configured and calls nothing", async () => {
  const promo = fakePromo();
  const c = await connect("acme", { stores: new Set(["acme"]), apiKey: undefined, fetchImpl: promo.fetchImpl });
  const r = await call(c, { plan_id: "plan_1", points: 800 });
  assert.ok(r.isError); assert.ok(r.text.startsWith(PROMO_NOT_CONFIGURED)); assert.match(r.text, /DUMMY DATA/);
  assert.equal(promo.posts.length, 0);
});

test("mints a single-use, plan-scoped flat code and returns it with the checkout link, labelled dummy", async () => {
  const promo = fakePromo();
  const c = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: promo.fetchImpl, base: "https://whop.test/api/v1", now: () => NOW });
  const r = await call(c, { plan_id: "plan_1", points: 400 }); // 400 x 1.25c = $5.00
  assert.ok(!r.isError, r.text);
  const out = JSON.parse(r.text);
  assert.match(out.coupon_code, /^BILT-[0-9A-F]{10}$/);
  assert.equal(out.discount, "$5.00 off the first payment");
  assert.equal(out.checkout_url, "https://whop.com/checkout/plan_1");
  assert.equal(out.dummy_data, true); assert.match(out.label, /DUMMY DATA/);
  assert.ok(!r.text.includes(KEY));

  const [p] = promo.posts;
  assert.equal(p.url, "https://whop.test/api/v1/promo_codes");
  assert.equal(p.headers.Authorization, `Bearer ${KEY}`);
  assert.match(p.headers["Idempotency-Key"], /^[0-9a-f-]{36}$/);
  assert.deepEqual(p.body, {
    account_id: "biz_acme", code: out.coupon_code, promo_type: "flat_amount", amount_off: 5, base_currency: "usd",
    product_id: "prod_1", variant_ids: ["plan_1"], stock: 1, unlimited_stock: false, one_per_customer: true,
    new_users_only: false, promo_duration_months: 1, expires_at: "2026-12-13T00:00:00.000Z",
  });
});

test("the discount is capped at the plan price and at $50", async () => {
  const promo = fakePromo();
  const c = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: promo.fetchImpl });
  await call(c, { plan_id: "plan_1", points: 1_000_000 });
  await call(c, { plan_id: "plan_big", points: 1_000_000 });
  assert.deepEqual(promo.posts.map((p) => p.body.amount_off), [10, 50]);
});

test("refuses other stores' plans, non-dollar plans, tiny values; surfaces Whop errors without the key", async () => {
  const promo = fakePromo();
  const c = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: promo.fetchImpl });
  assert.match((await call(c, { plan_id: "plan_other", points: 800 })).text, /No plan plan_other/);
  assert.match((await call(c, { plan_id: "plan_eur", points: 800 })).text, /US-dollar first payment/);
  assert.match((await call(c, { plan_id: "plan_trial", points: 800 })).text, /US-dollar first payment/);
  assert.match((await call(c, { plan_id: "plan_1", points: 10 })).text, /at least \$1\.00/);
  assert.equal(promo.posts.length, 0);

  const denied = fakePromo(401);
  const d = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: denied.fetchImpl });
  const r = await call(d, { plan_id: "plan_1", points: 800 });
  assert.ok(r.isError); assert.match(r.text, /\(401\): missing scope promo_code:create/);
  assert.ok(!r.text.includes(KEY));

  // Even if Whop echoed the key in its error, it is scrubbed.
  const echo = (async () => Response.json({ error: { message: `bad token Bearer ${KEY}` } }, { status: 401 })) as typeof fetch;
  const e = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: echo });
  const er = await call(e, { plan_id: "plan_1", points: 800 });
  assert.ok(!er.text.includes(KEY)); assert.match(er.text, /\[redacted\]/);
});

test("never writes to a store that isn't WHOP_COMPANY_ID, even if it is opted in", async () => {
  const promo = fakePromo();
  const c = await connect("other", { stores: new Set(["other"]), apiKey: KEY, fetchImpl: promo.fetchImpl, ownCompany: "biz_acme" });
  const r = await call(c, { plan_id: "plan_o", points: 800 });
  assert.ok(r.isError); assert.match(r.text, /NOT_OWN_STORE/);
  assert.equal(promo.posts.length, 0);
});

test("without WHOP_COMPANY_ID it is not configured", async () => {
  const promo = fakePromo();
  const server = new McpServer({ name: "store", version: "0" });
  registerPromoTools(server, { key: "acme", company: () => whop.company("acme") }, whop,
    { stores: new Set(["acme"]), backend: { apiKey: KEY, fetchImpl: promo.fetchImpl, base: "https://x" } });
  const client = new Client({ name: "agent", version: "0" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await server.connect(a); await client.connect(b);
  const r = await call(client, { plan_id: "plan_1", points: 800 });
  assert.ok(r.text.startsWith(PROMO_NOT_CONFIGURED)); assert.equal(promo.posts.length, 0);
});

test("refuses more points than the member's balance, when the agent passes it", async () => {
  const promo = fakePromo();
  const c = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: promo.fetchImpl });
  const r = await call(c, { plan_id: "plan_1", points: 800, available_points: 281 });
  assert.ok(r.isError); assert.match(r.text, /NOT_ENOUGH_POINTS.*281/); assert.match(r.text, /DUMMY DATA/);
  assert.equal(promo.posts.length, 0);
  assert.ok(!(await call(c, { plan_id: "plan_1", points: 200, available_points: 281 })).isError);
});

test("the per-process coupon cap holds across fresh servers (one per request, as handler.ts builds them)", async () => {
  const f = fakePromo();
  const results: boolean[] = [];
  for (let i = 0; i < 30; i++) {
    const c = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: f.fetchImpl, base: "https://whop.test/api/v1", now: () => NOW });
    results.push(!(await call(c, { plan_id: "plan_1", points: 400 })).isError);
  }
  assert.ok(results.filter(Boolean).length <= 25, "the cap is 25 per process");
  assert.ok(!results.at(-1), "the 30th fresh server is still capped");
});
