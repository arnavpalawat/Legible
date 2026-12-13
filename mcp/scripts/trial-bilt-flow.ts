// Trial of points + pay the rest with Bilt on OUR store (Momentum Labs), through the real MCP tools:
//   create_points_coupon -> check_affordability -> checkout_with_bilt(plan, coupon) -> bilt_checkout_status
// against the real Whop API and a real Bilt Checkout STAGING session (test cards only, no real money moves).
//
//   node scripts/trial-bilt-flow.ts [plan_id] [points] [--live]
//
// --live: mint the pay link for the DEPLOYED server (legibleperi.netlify.app, store momentum-labs-57cd) and print it,
// so a person can open it and pay on Bilt's staging page with a test account. The link is our server's URL; Bilt's
// launch code is only minted when it is opened. Then: node scripts/trial-bilt-flow.ts --status <checkout_link>
//
// Reads WHOP_API_KEY, WHOP_COMPANY_ID and BILT_CHECKOUT_CLIENT_SECRET from ../.env.local (never printed). It prints
// the amount Bilt was asked for (read from the session request our server sent) and never the launch code. The
// coupon is archived by checkout_with_bilt; the script checks that and deletes it if it is still active. It only
// ever writes to WHOP_COMPANY_ID: the tools refuse any other company.
import { readFileSync } from "node:fs";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createWhop } from "../src/whop.ts";
import { registerPromoTools } from "../src/promo.ts";
import { createBiltStoreCheckout } from "../src/bilt-store-checkout.ts";
import { registerOverdraftTool } from "../src/overdraft.ts";
import { biltCheckout } from "../../assistant/src/checkout.ts";
import type { PromoBackend } from "../src/whop-promo.ts";

const envFile = new URL("../../.env.local", import.meta.url);
for (const line of readFileSync(envFile, "utf8").split("\n")) {
  const m = /^([A-Z_]+)=(.*)$/.exec(line.trim());
  if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, "");
}
const key = process.env.WHOP_API_KEY, company = process.env.WHOP_COMPANY_ID, secret = process.env.BILT_CHECKOUT_CLIENT_SECRET;
if (!key || !company || !secret) throw new Error("WHOP_API_KEY, WHOP_COMPANY_ID and BILT_CHECKOUT_CLIENT_SECRET must be set in .env.local");

const live = process.argv.includes("--live");
const statusOf = process.argv.indexOf("--status");
const args = process.argv.slice(2).filter((a) => !a.startsWith("--") && !/^https?:/.test(a));
const planId = args[0] ?? "plan_zgIoAZRZu6LCl"; // Momentum Labs "Studio", $39.00 first payment
const points = Number(args[1] ?? 1600);         // 1,600 points x 1.25c (dummy) = $20.00
const API = "https://api.whop.com/api/v1";
const auth = { Authorization: `Bearer ${key}` };

// What our server asked Bilt for: the session request's line items, recorded on the way out. Responses (which carry
// the launch code) are passed through untouched and never printed.
const asked: { title: string; amountCents: number }[] = [];
const recordingFetch = (async (url: string | URL, init: RequestInit = {}) => {
  if (String(url).endsWith("/checkout-sessions") && init.method === "POST") {
    for (const li of JSON.parse(String(init.body)).lineItems ?? []) asked.push({ title: li.title, amountCents: li.amountCents });
  }
  return fetch(url, init);
}) as typeof fetch;

const whop = createWhop(fetch, key);
const promo: PromoBackend = { apiKey: key, ownCompany: company, fetchImpl: fetch, base: API };
const storeKey = live || statusOf > 0 ? "momentum-labs-57cd" : "momentum";
const store = {
  key: storeKey,
  linkBase: live || statusOf > 0 ? "https://legibleperi.netlify.app/mcp" : "http://localhost:8787/mcp",
  company: async () => ({ ...(await whop.company(company)), id: company }),
  ownPlan: async (id: string) => { const v = await whop.variant(id).catch(() => undefined); return v?.account?.id === company ? v : undefined; },
};
const server = new McpServer({ name: "momentum-trial", version: "0" });
registerPromoTools(server, store, whop, { backend: promo, stores: new Set([storeKey]) });
registerOverdraftTool(server, store, { stores: new Set([storeKey]), promo });
createBiltStoreCheckout({
  stores: new Set([storeKey]), secret, promo,
  provider: biltCheckout({ clientId: "partner-bilt-hackathon", clientSecret: secret, merchant: "Bilt Checkout staging", items: [], fetchImpl: recordingFetch }),
}).register(server, store);
const [a, b] = InMemoryTransport.createLinkedPair();
await server.connect(b);
const client = new Client({ name: "trial", version: "0" });
await client.connect(a);
const call = async (name: string, args: Record<string, unknown>) => {
  const r = (await client.callTool({ name, arguments: args })) as { content: { text: string }[]; isError?: boolean };
  if (r.isError) { console.error(`${name} ERROR:`, r.content[0].text); process.exit(1); }
  return JSON.parse(r.content[0].text);
};

if (statusOf > 0) {
  const st = await call("bilt_checkout_status", { checkout_link: process.argv[statusOf + 1] });
  console.log(`bilt_checkout_status: ${st.status}, paid=${st.paid}`);
  process.exit(0);
}
console.log("tools:", (await client.listTools()).tools.map((t) => t.name).join(", "));
const coupon = await call("create_points_coupon", { plan_id: planId, points });
console.log(`1. create_points_coupon: ${coupon.coupon_code} = ${coupon.discount} (${points} points, dummy rate); first payment ${coupon.first_payment}`);
const afford = await call("check_affordability", { plan_id: planId, card_available_usd: "$25", coupon_code: coupon.coupon_code });
console.log(`2. check_affordability (example $25 available credit): ${afford.amount_due} due -> ${afford.verdict}${afford.warning ? `: ${afford.warning}` : ""}`);
const co = await call("checkout_with_bilt", { plan_id: planId, coupon_code: coupon.coupon_code });
console.log(`3. checkout_with_bilt: amount ${co.amount} (first payment ${co.first_payment} - coupon ${co.coupon?.amount_off}); ${co.environment}`);
console.log(`   line item: ${co.line_item}`);
for (const li of asked) console.log(`   Bilt staging was asked for: ${(li.amountCents / 100).toFixed(2)} USD ("${li.title}")`);
const st = await call("bilt_checkout_status", { checkout_link: co.checkout_link });
console.log(`4. bilt_checkout_status: ${st.status}, paid=${st.paid}`);
if (live) console.log(`\nPAY LINK (Bilt staging, test account only): ${co.checkout_link}`);

// The coupon should now be archived on Whop (used up by the Bilt checkout). Delete it if it isn't.
const list = await (await fetch(`${API}/promo_codes?account_id=${company}&first=50`, { headers: auth })).json() as
  { data?: { id: string; code: string; status: string }[] };
const found = list.data?.find((p) => p.code.toLowerCase() === coupon.coupon_code.toLowerCase());
console.log(`5. coupon on Whop afterwards: ${found ? `${found.id} status=${found.status}` : "not listed"}`);
if (found && found.status === "active") {
  const del = await fetch(`${API}/promo_codes/${found.id}`, { method: "DELETE", headers: auth });
  console.log(del.ok ? `   deleted ${found.id} (trial only)` : `   delete failed (${del.status}); it expires in 24 hours anyway`);
}
await client.close();
