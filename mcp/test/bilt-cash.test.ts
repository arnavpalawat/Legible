import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createWhop } from "../src/whop.ts";
import { BILT_CASH_LABEL, biltCashStores, registerBiltCashTools } from "../src/bilt-cash.ts";
import { PROMO_NOT_CONFIGURED } from "../src/whop-promo.ts";

const KEY = "whop_promo_key_never_shown";
const variant = (id: string, account: string, amount = "10.00", currency = "usd") => ({
  id, title: "Monthly", description: null, formatted_price: `$${amount} / month`, billing_type: "renewal", billing_period: 30,
  trial_period_days: null, expiration_days: null, visibility: "visible", purchase_url: `https://whop.com/checkout/${id}`,
  account: { id: account }, product: { id: "prod_1", title: "Course" }, initial_price_due: { currency, amount },
});
const routes: Record<string, unknown> = {
  "/companies/acme": { id: "biz_acme", title: "Acme", route: "acme", description: null },
  "/companies/other": { id: "biz_other", title: "Other", route: "other", description: null },
  "/variants/plan_1": variant("plan_1", "biz_acme"),
  "/variants/plan_big": variant("plan_big", "biz_acme", "199.00"),
  "/variants/plan_free": variant("plan_free", "biz_acme", "0.00"),
  "/variants/plan_o": variant("plan_o", "biz_other"),
};
const whop = createWhop((async (u: string | URL) => {
  const p = new URL(String(u)).pathname.replace("/api/v1", "");
  return p in routes ? Response.json(routes[p]) : new Response("nf", { status: 404 });
}) as typeof fetch, undefined);

function fakePromo() {
  const posts: { url: string; body: any }[] = [];
  const fetchImpl = (async (url: string | URL, init: RequestInit = {}) => {
    posts.push({ url: String(url), body: JSON.parse(String(init.body)) });
    return Response.json({ id: "promo_1" });
  }) as typeof fetch;
  return { posts, fetchImpl };
}
async function connect(slug: string, opts: Parameters<typeof registerBiltCashTools>[3]) {
  const server = new McpServer({ name: "store", version: "0" });
  server.registerTool("noop", { description: "x" }, async () => ({ content: [] }));
  registerBiltCashTools(server, { key: slug, company: () => whop.company(slug) }, whop, { ownCompany: "biz_acme", ...opts });
  const client = new Client({ name: "agent", version: "0" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await server.connect(a); await client.connect(b);
  return client;
}
const call = async (c: Client, args: Record<string, unknown>) => {
  const r = (await c.callTool({ name: "apply_bilt_cash", arguments: args })) as any;
  return { isError: r.isError === true, text: r.content[0].text as string };
};

test("opt-in per store; the description says it is a demo that spends no Bilt Cash", async () => {
  const off = await connect("acme", { stores: new Set(["other"]), apiKey: KEY });
  assert.ok(!(await off.listTools()).tools.some((t) => t.name === "apply_bilt_cash"));
  assert.deepEqual([...biltCashStores(" Acme ,x")], ["acme", "x"]);
  const on = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY });
  const tool = (await on.listTools()).tools.find((t) => t.name === "apply_bilt_cash")!;
  assert.match(tool.description!, /DEMO/); assert.match(tool.description!, /no API to spend Bilt Cash outside Bilt/);
  assert.match(tool.description!, /biltCashBalanceCents/);
});

test("mints a single-use code for the asked dollars, labelled DEMO in plain words", async () => {
  const promo = fakePromo();
  const c = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: promo.fetchImpl, base: "https://whop.test/api/v1", now: () => Date.parse("2026-12-12T00:00:00Z") });
  const r = await call(c, { plan_id: "plan_1", amount_usd: 4.5 });
  assert.ok(!r.isError, r.text);
  const out = JSON.parse(r.text);
  assert.match(out.coupon_code, /^BILTCASH-[0-9A-F]{10}$/);
  assert.equal(out.discount, "$4.50 off the first payment"); assert.equal(out.left_to_pay, "$5.50");
  assert.equal(out.demo, true); assert.equal(out.label, BILT_CASH_LABEL);
  assert.equal(out.label, "DEMO: no Bilt Cash was checked or spent; Bilt has no API to spend Bilt Cash outside Bilt yet.");
  assert.ok(!r.text.includes(KEY));
  assert.deepEqual(promo.posts[0].body, {
    account_id: "biz_acme", code: out.coupon_code, promo_type: "flat_amount", amount_off: 4.5, base_currency: "usd",
    product_id: "prod_1", variant_ids: ["plan_1"], stock: 1, unlimited_stock: false, one_per_customer: true,
    new_users_only: false, promo_duration_months: 1, expires_at: "2026-12-13T00:00:00.000Z",
  });
});

test("capped at the first payment and $50; the schema bounds the amount", async () => {
  const promo = fakePromo();
  const c = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: promo.fetchImpl });
  const small = JSON.parse((await call(c, { plan_id: "plan_1", amount_usd: 40 })).text);
  assert.match(small.capped, /capped at \$10\.00/);
  await call(c, { plan_id: "plan_big", amount_usd: 50 });
  assert.deepEqual(promo.posts.map((p) => p.body.amount_off), [10, 50]);
  assert.ok((await call(c, { plan_id: "plan_big", amount_usd: 500 })).isError, "over $50 is rejected by the schema");
  assert.ok((await call(c, { plan_id: "plan_big", amount_usd: 1.234 })).isError, "sub-cent amounts are refused");
  assert.equal(promo.posts.length, 2);
});

test("refuses: no key, other stores (even opted in), other stores' plans, $0 first payments; errors carry the DEMO label", async () => {
  const promo = fakePromo();
  const none = await connect("acme", { stores: new Set(["acme"]), apiKey: undefined, fetchImpl: promo.fetchImpl });
  const n = await call(none, { plan_id: "plan_1", amount_usd: 5 });
  assert.ok(n.isError); assert.ok(n.text.startsWith(PROMO_NOT_CONFIGURED)); assert.match(n.text, /DEMO: no Bilt Cash/);
  const other = await connect("other", { stores: new Set(["other"]), apiKey: KEY, fetchImpl: promo.fetchImpl });
  assert.match((await call(other, { plan_id: "plan_o", amount_usd: 5 })).text, /NOT_OWN_STORE/);
  const c = await connect("acme", { stores: new Set(["acme"]), apiKey: KEY, fetchImpl: promo.fetchImpl });
  assert.match((await call(c, { plan_id: "plan_o", amount_usd: 5 })).text, /No plan plan_o/);
  assert.match((await call(c, { plan_id: "plan_free", amount_usd: 5 })).text, /US-dollar first payment/);
  assert.equal(promo.posts.length, 0);
});
