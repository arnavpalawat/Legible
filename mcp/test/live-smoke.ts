// Live check against the real Whop API, no key needed: node test/live-smoke.ts [store-slug]
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { handle } from "../src/handler.ts";

const slug = process.argv[2] ?? "tpnetrading";
const client = new Client({ name: "smoke", version: "0" });
await client.connect(new StreamableHTTPClientTransport(new URL(`http://local/mcp/${slug}`), {
  fetch: ((url: string | URL, init?: RequestInit) => handle(new Request(url, init))) as typeof fetch,
}));
const call = async (name: string, args = {}) => {
  const r = (await client.callTool({ name, arguments: args })) as { content: { text: string }[]; isError?: boolean };
  assert.ok(!r.isError, `${name} failed: ${r.content[0].text}`);
  return JSON.parse(r.content[0].text);
};

const all = (await call("search_products")).products;
console.log(`${all.length} products:`, all.map((p: any) => p.title).join(" | "));
const products = all.filter((p: any) => p.buyable_online);
const plans = await call("list_plans", { product_id: products[0].product_id });
console.log(`plans for "${products[0].title}":`, plans.map((p: any) => p.price).join(", "));
const link = await call("create_checkout_link", { plan_id: plans[0].plan_id });
assert.match(link.checkout_url, /^https:\/\/whop\.com\/checkout\/plan_/);
console.log("checkout link:", link.checkout_url);
console.log("reviews:", (await call("get_reviews", { product_id: products[0].product_id })).total_reviews);
console.log("about:", (await call("get_policies")).about?.slice(0, 80));
console.log("OK");
await client.close();
