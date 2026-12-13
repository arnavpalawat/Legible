import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { handle } from "../src/handler.ts";

// Pay with Bilt is on every store by default (bilt-store-checkout.test.ts covers that); this file tests the base tools.
process.env.BILT_CHECKOUT_OFF = "1";
import { createWhop } from "../src/whop.ts";

// Fake Whop API: one store (acme) with one product and one plan, plus another store's plan.
const variant = (id: string, account: string) => ({
  id, title: "Monthly", description: null, formatted_price: "$10.00 / month", billing_type: "renewal",
  billing_period: 30, trial_period_days: 7, expiration_days: null, visibility: "visible",
  purchase_url: `https://whop.com/checkout/${id}`, account: { id: account }, product: { id: "prod_1", title: "Course" },
});
const routes: Record<string, unknown> = {
  "/companies/acme": { id: "biz_acme", title: "Acme", route: "acme", description: "We teach things." },
  "/products?account_id=biz_acme": { data: [
    { id: "prod_1", title: "Course", route: "c", headline: "Learn fast", description: "Video lessons", member_count: 5,
      average_review_rating: 4.5, published_reviews_count: 2, default_variant: { id: "plan_1" } },
    { id: "prod_2", title: "Coaching", route: "k", headline: null, description: "One-on-one calls, by application",
      member_count: 0, average_review_rating: 0, published_reviews_count: 0, default_variant: null },
  ] },
  "/variants?product_ids=prod_1": { data: [variant("plan_1", "biz_acme")] },
  "/variants/plan_1": variant("plan_1", "biz_acme"),
  "/variants/plan_other": variant("plan_other", "biz_other"),
  "/reviews?product_id=prod_1": { data: [{ id: "r1", title: "Great", description: "Loved it", stars: 5, paid_for_product: true, published_at: "2026-12-01" }] },
};
const fakeFetch = (async (input: string | URL) => {
  const u = new URL(String(input));
  const q = [...u.searchParams].filter(([k]) => !["first", "order"].includes(k)).map(([k, v]) => `${k}=${v}`).join("&");
  const key = u.pathname.replace("/api/v1", "") + (q ? `?${q}` : "");
  return key in routes ? Response.json(routes[key]) : new Response("not found", { status: 404 });
}) as typeof fetch;
const whop = createWhop(fakeFetch, undefined);

async function connect(slug: string, whopClient = whop) {
  const client = new Client({ name: "test", version: "0" });
  const transport = new StreamableHTTPClientTransport(new URL(`http://test/mcp/${slug}`), {
    fetch: ((url: string | URL, init?: RequestInit) => handle(new Request(url, init), whopClient)) as typeof fetch,
  });
  await client.connect(transport);
  return client;
}
const call = async (client: Client, name: string, args: Record<string, unknown> = {}) => {
  const r = (await client.callTool({ name, arguments: args })) as { content: { text: string }[]; isError?: boolean };
  return { isError: !!r.isError, text: r.content[0].text, data: r.isError ? undefined : JSON.parse(r.content[0].text) };
};

test("lists the six tools", async () => {
  const client = await connect("acme");
  const { tools } = await client.listTools();
  assert.deepEqual(tools.map((t) => t.name).sort(),
    ["create_checkout_link", "get_plan", "get_policies", "get_reviews", "list_plans", "search_products"]);
});

test("search, plans, reviews and policies return store data", async () => {
  const client = await connect("acme");
  assert.equal((await call(client, "search_products", { query: "video" })).data.products[0].product_id, "prod_1");
  const plans = (await call(client, "list_plans", { product_id: "prod_1" })).data;
  assert.equal(plans[0].plan_id, "plan_1");
  assert.equal(plans[0].trial_days, 7);
  assert.equal((await call(client, "get_reviews", { product_id: "prod_1" })).data.reviews[0].stars, 5);
  assert.equal((await call(client, "get_policies")).data.about, "We teach things.");
});

test("checkout returns a link, only for this store's plans", async () => {
  const client = await connect("acme");
  assert.equal((await call(client, "create_checkout_link", { plan_id: "plan_1" })).data.checkout_url,
    "https://whop.com/checkout/plan_1");
  assert.ok((await call(client, "create_checkout_link", { plan_id: "plan_other" })).isError);
  assert.ok((await call(client, "get_plan", { plan_id: "plan_missing" })).isError);
  assert.ok((await call(client, "list_plans", { product_id: "prod_other" })).isError);
});

test("unknown store errors at the tool, bad paths 404, agents.md renders", async () => {
  const client = await connect("nostore");
  assert.ok((await call(client, "search_products")).isError);
  assert.equal((await handle(new Request("http://test/mcp/../etc"), whop)).status, 404);
  const md = await (await handle(new Request("http://test/mcp/acme/agents.md"), whop)).text();
  assert.match(md, /claude mcp add --transport http whop-acme http:\/\/test\/mcp\/acme/);
  assert.equal((await handle(new Request("http://test/mcp/nostore/agents.md"), whop)).status, 404);
});

test("one search_products call is the whole store: about text, products, plans and prices", async () => {
  const client = await connect("acme");
  const store = (await call(client, "search_products")).data;
  assert.equal(store.store, "Acme");
  assert.equal(store.about, "We teach things.");
  assert.equal(store.total_matches, 2);
  assert.equal(store.returned, 2);
  assert.equal(store.match, "no query: whole store");
  const [course, coaching] = store.products;
  assert.deepEqual(course.plans.map((p: { plan_id: string; price: string; trial_days: number }) =>
    [p.plan_id, p.price, p.trial_days]), [["plan_1", "$10.00 / month", 7]]);
  assert.equal(course.buyable_online, true);
  assert.deepEqual(coaching.plans, []);
  assert.equal(coaching.buyable_online, false);
});

test("search widens instead of returning nothing, and says so", async () => {
  const client = await connect("acme");
  const search = async (query: string) => (await call(client, "search_products", { query })).data;
  const ids = (r: { products: { product_id: string }[] }) => r.products.map((p) => p.product_id);
  // Exact match: no note.
  const video = await search("video");
  assert.deepEqual(ids(video), ["prod_1"]);
  assert.equal(video.note, undefined);
  assert.equal(video.match, "all words");
  // The store's own name narrows nothing.
  const named = await search("Acme");
  assert.equal(named.total_matches, 2);
  assert.match(named.note, /store's own name/);
  const namedPlus = await search("Acme coaching");
  assert.deepEqual(ids(namedPlus), ["prod_2"]);
  assert.match(namedPlus.note, /Ignored the store's own name/);
  // Any word, then everything.
  const loose = await search("video yoga");
  assert.deepEqual(ids(loose), ["prod_1"]);
  assert.match(loose.note, /any of them/);
  const none = await search("nothing-matches");
  assert.equal(none.total_matches, 2);
  assert.match(none.note, /all of the store.s products, not matches/);
  assert.equal(none.match, "nothing matched: whole store");
});

test("a product whose plans can't be read still lists, with plans: null and a note", async () => {
  delete routes["/variants?product_ids=prod_1"];
  try {
    const client = await connect("acme", createWhop(fakeFetch, undefined)); // fresh client: no cached plans
    const store = (await call(client, "search_products")).data;
    assert.equal(store.products[0].plans, null);
    assert.equal(store.products[0].buyable_online, null);
    assert.match(store.note, /call list_plans/);
  } finally {
    routes["/variants?product_ids=prod_1"] = { data: [variant("plan_1", "biz_acme")] };
  }
});

test("the server tells agents the two-call flow at connect time", async () => {
  const client = await connect("acme");
  const text = client.getInstructions() ?? "";
  assert.match(text, /search_products/);
  assert.match(text, /create_checkout_link/);
  assert.match(text, /cannot pay/);
});

test("a partial page says so, so an agent doesn't call the cheapest of 1 product the cheapest", async () => {
  const client = await connect("acme");
  const page = (await call(client, "search_products", { limit: 1 })).data;
  assert.equal(page.total_matches, 2);
  assert.equal(page.returned, 1);
  assert.match(page.note, /have not seen them all/);
  assert.match(client.getInstructions() ?? "", /total_matches is larger/);
});
