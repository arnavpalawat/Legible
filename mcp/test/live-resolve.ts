// Live check of store-name resolution against Polly's whop.site test stores (read-only GETs,
// spaced out): node test/live-resolve.ts [origin]. With an origin (e.g. https://legibleperi.netlify.app)
// it checks the deployed server; without one, the local handler.
import assert from "node:assert/strict";
import { setTimeout as sleep } from "node:timers/promises";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { handle } from "../src/handler.ts";

const origin = process.argv[2] ?? "http://local";
const fetchImpl = (process.argv[2] ? fetch
  : (url: string | URL, init?: RequestInit) => handle(new Request(url, init))) as typeof fetch;

// whop.site subdomain → the whop.com route its plan links use (checked by hand on Dec 12).
const STORES: Record<string, string> = {
  "glowup-fitness": "glowup-fitness-319b",
  "designforge-pro": "designforge-pro-2627",
  "cryptovault-signals": "cryptovault-signals-99f7",
  "codementor-elite": "codementor-elite",
};

async function search(ref: string) {
  const client = new Client({ name: "live-resolve", version: "0" });
  await client.connect(new StreamableHTTPClientTransport(new URL(`${origin}/mcp/${ref}`), { fetch: fetchImpl }));
  const r = (await client.callTool({ name: "search_products", arguments: {} })) as { content: { text: string }[]; isError?: boolean };
  await client.close();
  return { isError: !!r.isError, text: r.content[0].text };
}

for (const [sub, route] of Object.entries(STORES)) {
  const viaSite = await search(`${sub}.whop.site`);
  assert.ok(!viaSite.isError, `${sub}.whop.site: ${viaSite.text}`);
  const viaRoute = await search(route);
  assert.equal(viaSite.text, viaRoute.text, `${sub}.whop.site and /mcp/${route} differ`);
  const products = JSON.parse(viaSite.text).products.map((p: { title: string }) => p.title);
  console.log(`${sub}.whop.site → ${route}: ${products.length} products (${products.join(" | ")})`);
  if (sub !== route) {
    const bare = await search(sub);
    assert.ok(bare.isError && bare.text.includes(`"${route}"`), `/mcp/${sub} should point at ${route}: ${bare.text}`);
    console.log(`  /mcp/${sub} → ${bare.text}`);
  }
  await sleep(1000);
}
console.log("OK");
