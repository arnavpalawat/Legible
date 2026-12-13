// Live check of Pay with Bilt with points on ANY Whop store (not ours), through the real store MCP:
//   search_products -> checkout_with_bilt(plan, points, available_points)
// against the real Whop API (reads only) and a real Bilt Checkout STAGING session (test cards only, no real money).
//
//   node scripts/trial-bilt-points.ts [store] [points]        default: designforge-pro-2627 (designforge-pro.whop.site), 200 points
//
// Prints the amount Bilt was asked for (read from the session request our server sent), the line item, and how many
// Whop writes happened (must be 0). Never prints the launch code or the client secret. Reads WHOP_API_KEY and
// BILT_CHECKOUT_CLIENT_SECRET from ENV_FILE, or ../../.env.local (never printed). The member's balance is a fixed demo
// number standing in for Bilt's get_loyalty_user (the real one needs the member's phone sign-in).
import { readFileSync } from "node:fs";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createWhop } from "../src/whop.ts";
import { createResolver, parseStoreRef } from "../src/resolve.ts";
import { createStoreServer } from "../src/store-server.ts";
import { biltStores, createBiltStoreCheckout } from "../src/bilt-store-checkout.ts";
import { biltCheckout } from "../../assistant/src/checkout.ts";

const envFile = process.env.ENV_FILE ?? new URL("../../.env.local", import.meta.url);
for (const line of readFileSync(envFile, "utf8").split("\n")) {
  const m = /^([A-Z_]+)=(.*)$/.exec(line.trim());
  if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, "");
}
const secret = process.env.BILT_CHECKOUT_CLIENT_SECRET;
if (!secret) throw new Error("BILT_CHECKOUT_CLIENT_SECRET must be set in the env file");

const storeName = process.argv[2] ?? "designforge-pro-2627";
const points = Number(process.argv[3] ?? 200);
const AVAILABLE = 4210; // stand-in for get_loyalty_user data.availablePoints

// Every Whop request, by method: this flow must never write to the store.
const whopCalls: string[] = [];
const whop = createWhop((async (url: string | URL, init: RequestInit = {}) => {
  whopCalls.push((init.method ?? "GET").toUpperCase());
  return fetch(url, init);
}) as typeof fetch, process.env.WHOP_API_KEY);
// What our server asked Bilt for: the session request's line items. Responses (they carry the launch code) pass
// through untouched and are never printed.
const asked: { title: string; amountCents: number }[] = [];
const recordingFetch = (async (url: string | URL, init: RequestInit = {}) => {
  if (String(url).endsWith("/checkout-sessions") && init.method === "POST") {
    for (const li of JSON.parse(String(init.body)).lineItems ?? []) asked.push({ title: li.title, amountCents: li.amountCents });
  }
  return fetch(url, init);
}) as typeof fetch;

const ref = parseStoreRef(storeName);
if (!ref) throw new Error(`Not a store name: ${storeName}`);
// Default store set (every store), as deployed: no allowlist entry for this store.
const bilt = createBiltStoreCheckout({
  stores: biltStores(undefined, undefined), secret,
  provider: biltCheckout({ clientId: "partner-bilt-hackathon", clientSecret: secret, merchant: "Bilt Checkout staging", items: [], fetchImpl: recordingFetch }),
});
const server = createStoreServer(ref, whop, { resolver: createResolver(whop), base: "http://localhost:8787/mcp", runId: "trial-bilt-points", log: () => {}, bilt });
const [a, b] = InMemoryTransport.createLinkedPair();
const client = new Client({ name: "trial", version: "0" });
await Promise.all([server.connect(b), client.connect(a)]);
const call = async (name: string, args: Record<string, unknown>) => {
  const r = (await client.callTool({ name, arguments: args })) as { content: { text: string }[]; isError?: boolean };
  if (r.isError) { console.error(`${name} ERROR:`, r.content[0].text); process.exit(1); }
  return JSON.parse(r.content[0].text);
};

const found = await call("search_products", {});
const plans: string[] = JSON.stringify(found).match(/plan_[A-Za-z0-9]{8,}/g) ?? [];
let result: any;
for (const plan_id of [...new Set(plans)]) {
  const r = (await client.callTool({ name: "checkout_with_bilt", arguments: { plan_id, points, available_points: AVAILABLE } })) as { content: { text: string }[]; isError?: boolean };
  if (!r.isError) { result = JSON.parse(r.content[0].text); break; }
  console.log(`skip ${plan_id}: ${r.content[0].text.slice(0, 140)}`);
}
if (!result) { console.error("No plan on this store took a Bilt checkout with points."); process.exit(1); }

console.log(`store:            ${storeName} (not Momentum Labs)`);
console.log(`plan:             ${result.plan_id}, first payment ${result.first_payment}`);
console.log(`points:           ${result.points_applied.points} (${result.points_applied.amount_off}, demo points value)`);
console.log(`tool amount:      ${result.amount}`);
console.log(`Bilt was asked:   $${(asked[0].amountCents / 100).toFixed(2)}  (${asked[0].amountCents} cents)`);
console.log(`line item:        ${asked[0].title}`);
console.log(`environment:      ${result.environment}`);
console.log(`Whop writes:      ${whopCalls.filter((m) => m !== "GET").length} (of ${whopCalls.length} Whop requests)`);
console.log(`note:             ${result.points_applied.note}`);
await client.close();
