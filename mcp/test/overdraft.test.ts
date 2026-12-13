import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { moneyCents, registerOverdraftTool } from "../src/overdraft.ts";
import { mintPromo, mockPromoBackend, type PromoBackend } from "../src/whop-promo.ts";
import type { Variant } from "../src/whop.ts";

const plan = (id: string, amount: string, account = "biz_acme") => ({
  id, title: "Studio", description: null, formatted_price: `$${amount} / month`, billing_type: "renewal", billing_period: 30,
  trial_period_days: null, expiration_days: null, visibility: "visible", purchase_url: `https://whop.com/checkout/${id}`,
  account: { id: account }, product: { id: "prod_1", title: "Teams" }, initial_price_due: { currency: "usd", amount },
}) as Variant;
const plans: Record<string, Variant> = { plan_39: plan("plan_39", "39.00"), plan_free: plan("plan_free", "0.00") };

// No fetch at all: the tool never calls Bilt (or anything) unless a coupon is passed.
async function connect(o: { stores?: Set<string>; promo?: PromoBackend } = {}) {
  const server = new McpServer({ name: "store", version: "0" });
  server.registerTool("noop", { description: "x" }, async () => ({ content: [] }));
  registerOverdraftTool(server, { key: "acme", company: async () => ({ id: "biz_acme" }), ownPlan: async (id) => plans[id] },
    { stores: o.stores ?? new Set(["acme"]), promo: o.promo, now: () => Date.parse("2026-12-12T00:00:00Z") });
  const client = new Client({ name: "agent", version: "0" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await server.connect(a); await client.connect(b);
  return client;
}
const call = async (c: Client, args: Record<string, unknown>) => {
  const r = (await c.callTool({ name: "check_affordability", arguments: args })) as any;
  return { isError: r.isError === true, text: r.content[0].text as string, data: r.isError ? undefined : JSON.parse(r.content[0].text) };
};

test("read-only, opt-in, and the description names Bilt's real fields", async () => {
  const off = await connect({ stores: new Set(["other"]) });
  assert.ok(!(await off.listTools()).tools.some((t) => t.name === "check_affordability"));
  const tool = (await (await connect()).listTools()).tools.find((t) => t.name === "check_affordability")!;
  assert.equal(tool.annotations?.readOnlyHint, true);
  for (const f of [/get_bilt_card_account_summary/, /data\.availableCredit/, /biltCashBalanceCents/, /before checkout_with_bilt/]) assert.match(tool.description!, f);
});

test("warns in plain words when the first payment is over the available credit", async () => {
  const c = await connect();
  const over = await call(c, { plan_id: "plan_39", card_available_usd: "$25" });
  assert.equal(over.data.verdict, "over_available_credit");
  assert.equal(over.data.warning, "Warning: this would put you over your available credit by $14.00 ($39.00 due, $25.00 available).");
  const ok = await call(c, { plan_id: "plan_39", card_available_usd: "$1,234" });
  assert.equal(ok.data.verdict, "ok"); assert.match(ok.data.message, /leaving \$1,?195\.00/);
  const exact = await call(c, { plan_id: "plan_39", card_available_usd: 39 });
  assert.equal(exact.data.verdict, "ok");
  const unknown = await call(c, { plan_id: "plan_39" });
  assert.equal(unknown.data.verdict, "unknown"); assert.equal(unknown.data.card_available, null);
});

test("Bilt Cash is reported but never called spendable here", async () => {
  const r = await call(await connect(), { plan_id: "plan_39", bilt_cash_usd: 50 });
  assert.equal(r.data.bilt_cash, "$50.00"); assert.match(r.data.bilt_cash_note, /would cover \$39\.00/);
  assert.match(r.data.bilt_cash_note, /no way to spend Bilt Cash outside Bilt/);
});

test("a coupon counts only as much as Whop says it is worth", async () => {
  const promo = mockPromoBackend("biz_acme");
  assert.ok((await mintPromo(promo, { companyId: "biz_acme", code: "BILT-X", cents: 2000, plan: plans.plan_39, expiresAt: "2099-01-01T00:00:00Z", idempotencyKey: "k" })).ok);
  const c = await connect({ promo });
  const r = await call(c, { plan_id: "plan_39", card_available_usd: "$25", coupon_code: "bilt-x" });
  assert.equal(r.data.amount_due, "$19.00"); assert.equal(r.data.verdict, "ok");
  const bad = await call(c, { plan_id: "plan_39", card_available_usd: "$25", coupon_code: "MADE-UP" });
  assert.equal(bad.data.amount_due, "$39.00"); assert.match(bad.data.coupon.note, /not counted/);
});

test("points count as checkout_with_bilt would take them: demo value, within the cap only", async () => {
  const c = await connect();
  const r = await call(c, { plan_id: "plan_39", card_available_usd: "$35", points: 400 });
  assert.equal(r.data.amount_due, "$34.00"); assert.equal(r.data.verdict, "ok");
  assert.match(r.data.points.note, /demo points value/);
  const over = await call(c, { plan_id: "plan_39", card_available_usd: "$35", points: 1001 });
  assert.equal(over.data.amount_due, "$39.00"); assert.match(over.data.points.note, /not counted: at most 1,000/);
});

test("bad inputs and plans are refused", async () => {
  const c = await connect();
  assert.match((await call(c, { plan_id: "plan_nope" })).text, /No plan plan_nope/);
  assert.match((await call(c, { plan_id: "plan_free" })).text, /nothing to check/);
  assert.match((await call(c, { plan_id: "plan_39", card_available_usd: "lots" })).text, /isn't a dollar amount/);
  assert.match((await call(c, { plan_id: "plan_39", card_available_usd: -5 })).text, /isn't a dollar amount/);
  assert.equal(moneyCents("$9,999"), 999900); assert.equal(moneyCents("1234.5"), 123450); assert.equal(moneyCents("12,34"), undefined);
  assert.equal(moneyCents("$1.234"), undefined);
});
