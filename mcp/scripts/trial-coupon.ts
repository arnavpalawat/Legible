// Trial of create_points_coupon on OUR store (Momentum Labs), through the real MCP tool and the real Whop API.
//
//   node scripts/trial-coupon.ts [plan_id] [points] [--keep]
//
// Reads WHOP_API_KEY and WHOP_COMPANY_ID from ../.env.local (never printed). It mints a real single-use,
// 24-hour Whop promo code for one plan, checks Whop lists it, then deletes it again unless --keep is given.
// It refuses to run against any company but WHOP_COMPANY_ID: we only write to stores we own.
import { readFileSync } from "node:fs";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createWhop } from "../src/whop.ts";
import { registerPromoTools } from "../src/promo.ts";

const envFile = new URL("../../.env.local", import.meta.url);
for (const line of readFileSync(envFile, "utf8").split("\n")) {
  const m = /^([A-Z_]+)=(.*)$/.exec(line.trim());
  if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, "");
}
const key = process.env.WHOP_API_KEY, company = process.env.WHOP_COMPANY_ID;
if (!key || !company) throw new Error("WHOP_API_KEY and WHOP_COMPANY_ID must be set in .env.local");

const args = process.argv.slice(2).filter((a) => !a.startsWith("--"));
const keep = process.argv.includes("--keep");
const planId = args[0] ?? "plan_zgIoAZRZu6LCl"; // Momentum Labs "Studio", $39/month
const points = Number(args[1] ?? 1600);         // 1,600 points x 1.25c (dummy) = $20.00
const API = "https://api.whop.com/api/v1";
const auth = { Authorization: `Bearer ${key}` };

const whop = createWhop(fetch, key);
const server = new McpServer({ name: "momentum-trial", version: "0" });
registerPromoTools(server, { key: "momentum", company: async () => ({ id: company }) }, whop,
  { apiKey: key, stores: new Set(["momentum"]) });
const [a, b] = InMemoryTransport.createLinkedPair();
await server.connect(b);
const client = new Client({ name: "trial", version: "0" });
await client.connect(a);

const tools = (await client.listTools()).tools.map((t) => t.name);
console.log("tools on the store MCP:", tools.join(", "));
const res = await client.callTool({ name: "create_points_coupon", arguments: { plan_id: planId, points } });
const text = (res.content as { text: string }[])[0]?.text ?? "";
if (res.isError) { console.error("TOOL ERROR:", text); process.exit(1); }
const out = JSON.parse(text);
console.log(`coupon ${out.coupon_code}: ${out.discount} on ${out.price}; checkout ${out.checkout_url}; expires ${out.expires_at}`);

// Check Whop itself has the code, in our company, for this plan only.
const list = await (await fetch(`${API}/promo_codes?account_id=${company}&first=50`, { headers: auth })).json() as
  { data?: { id: string; code: string; amount_off?: number; stock?: number }[] };
const found = list.data?.find((p) => p.code.toLowerCase() === out.coupon_code.toLowerCase()); // Whop stores codes lowercase
console.log(found ? `verified in Whop: ${found.id} (amount_off ${found.amount_off}, stock ${found.stock})`
  : "NOT FOUND in Whop's promo code list");
if (!found) process.exit(1);

if (keep) console.log("kept (--keep). It is single use and expires in 24 hours.");
else {
  const del = await fetch(`${API}/promo_codes/${found.id}`, { method: "DELETE", headers: auth });
  console.log(del.ok ? `deleted ${found.id} (trial only)` : `delete failed (${del.status}); it expires in 24 hours anyway`);
}
await client.close();
