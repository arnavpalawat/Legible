import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { handle } from "../src/handler.ts";
import { createWhop } from "../src/whop.ts";

// A big store: 230 products over three pages; every 10th product has no public plan.
const product = (i: number) => ({
  id: `prod_${i}`, title: i === 7 ? "Studio advisory" : `Item ${i}`, route: `item-${i}`, headline: null, description: `thing number ${i}`,
  member_count: 0, average_review_rating: 0, published_reviews_count: 0, default_variant: i % 10 === 7 ? null : { id: `plan_${i}` },
});
function bigStore() {
  const hits: string[] = [];
  let failNext = false;
  const fetchImpl = (async (input: string | URL) => {
    const u = new URL(String(input));
    hits.push(u.pathname + u.search);
    if (failNext) { failNext = false; return new Response("You are being rate limited", { status: 429 }); }
    if (u.pathname.endsWith("/companies/big")) return Response.json({ id: "biz_big", title: "Big", route: "big", description: null });
    if (u.pathname.endsWith("/products")) {
      const start = Number(u.searchParams.get("after") ?? 0);
      const data = Array.from({ length: Math.min(100, 230 - start) }, (_, k) => product(start + k));
      const next = start + 100 < 230;
      return Response.json({ data, page_info: { has_next_page: next, end_cursor: next ? String(start + 100) : null } });
    }
    if (u.pathname.endsWith("/variants")) return Response.json({ data: [] });
    return new Response("nf", { status: 404 });
  }) as typeof fetch;
  return { hits, whop: createWhop(fetchImpl, undefined), failNext: () => { failNext = true; } };
}

async function connect(whop: ReturnType<typeof createWhop>) {
  const client = new Client({ name: "t", version: "0" });
  await client.connect(new StreamableHTTPClientTransport(new URL("http://t/mcp/big"), {
    fetch: ((url: string | URL, init?: RequestInit) => handle(new Request(url, init), whop)) as typeof fetch,
  }));
  return async (name: string, args: Record<string, unknown> = {}) => {
    const r = (await client.callTool({ name, arguments: args })) as { content: { text: string }[]; isError?: boolean };
    return { isError: !!r.isError, text: r.content[0].text };
  };
}

test("pages through every product, caps search output, and flags unbuyable products", async () => {
  const { whop } = bigStore();
  const call = await connect(whop);
  const all = JSON.parse((await call("search_products")).text);
  assert.equal(all.total_matches, 230);
  assert.equal(all.products.length, 20);
  assert.match(all.note, /Showing 20 of 230/);

  const one = JSON.parse((await call("search_products", { query: "number 229" })).text);
  assert.equal(one.products[0].product_id, "prod_229");

  const advisory = JSON.parse((await call("search_products", { query: "advisory" })).text).products[0];
  assert.equal(advisory.buyable_online, false);
  assert.equal(advisory.url, "https://whop.com/big/item-7/");
  const plans = JSON.parse((await call("list_plans", { product_id: "prod_7" })).text);
  assert.deepEqual(plans.plans, []);
  assert.match(plans.note, /no public plan.*https:\/\/whop\.com\/big\/item-7\//);
});

test("identical reads hit Whop once; failures are not cached", async () => {
  const { hits, whop, failNext } = bigStore();
  failNext();
  await assert.rejects(whop.company("big"), /429.*rate limiting/);
  await whop.company("big");
  await whop.company("big");
  await whop.products("biz_big");
  await whop.products("biz_big");
  assert.equal(hits.filter((h) => h.includes("/companies/big")).length, 2); // the failed call, then one cached success
  assert.equal(hits.filter((h) => h.includes("/products")).length, 3);     // three pages, fetched once
});
