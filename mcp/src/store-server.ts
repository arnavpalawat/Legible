// One MCP server per Whop store: read-only tools plus checkout *links*. Agents never pay.
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import type { Product, Variant, Whop } from "./whop.ts";

const productUrl = (store: string, product: string) => `https://whop.com/${store}/${product}/`;
const json = (data: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(data, null, 2) }] });
const fail = (text: string) => ({ content: [{ type: "text" as const, text }], isError: true });

const plan = (v: Variant) => ({
  plan_id: v.id,
  product_id: v.product?.id ?? null,
  title: v.title ?? v.product?.title ?? null,
  price: v.formatted_price,
  billing: v.billing_type,
  billing_period_days: v.billing_period,
  trial_days: v.trial_period_days,
  access_days: v.expiration_days,
  description: v.description,
});

export function createStoreServer(slug: string, whop: Whop) {
  // Load the store once per server; each request builds a fresh server, so this is per request.
  let store: Promise<{ company: Awaited<ReturnType<Whop["company"]>>; products: Product[] }> | undefined;
  const load = () =>
    (store ??= whop.company(slug).then(async (company) => ({ company, products: await whop.products(company.id) })));

  async function ownProduct(productId: string) {
    const { products } = await load();
    return products.find((p) => p.id === productId);
  }
  // A plan must belong to this store, so one store's MCP can't hand out another store's links.
  async function ownPlan(planId: string) {
    const [{ company }, v] = await Promise.all([load(), whop.variant(planId).catch(() => undefined)]);
    return v && v.account?.id === company.id ? v : undefined;
  }
  const noProduct = (id: string) => fail(`No product ${id} in this store. Call search_products to see product IDs.`);
  const noPlan = (id: string) => fail(`No plan ${id} in this store. Call list_plans to see plan IDs.`);

  const server = new McpServer({ name: `whop-store-${slug}`, version: "0.1.0" });

  server.registerTool("search_products", {
    title: "Search products",
    description: "List this store's products, optionally filtered by a search query. Returns product IDs for the other tools. " +
      "Products with buyable_online: false have no public plan; send the person to the product page instead.",
    inputSchema: {
      query: z.string().optional().describe("Words to match in the title or description; omit to list all"),
      limit: z.number().int().min(1).max(50).optional().describe("Most results to return (default 20)"),
    },
    annotations: { readOnlyHint: true },
  }, async ({ query, limit = 20 }) => {
    const { company, products } = await load();
    const words = (query ?? "").toLowerCase().split(/\s+/).filter(Boolean);
    const hits = products.filter((p) => {
      const text = `${p.title} ${p.headline ?? ""} ${p.description ?? ""}`.toLowerCase();
      return words.every((w) => text.includes(w));
    });
    return json({
      total_matches: hits.length,
      ...(hits.length > limit ? { note: `Showing ${limit} of ${hits.length}. Narrow the query to see others.` } : {}),
      products: hits.slice(0, limit).map((p) => ({
        product_id: p.id, title: p.title, headline: p.headline,
        description: p.description?.slice(0, 400) ?? null,
        buyable_online: p.default_variant !== null,
        url: productUrl(company.route, p.route),
        rating: p.published_reviews_count ? p.average_review_rating : null,
        reviews: p.published_reviews_count, members: p.member_count,
      })),
    });
  });

  server.registerTool("list_plans", {
    title: "List plans",
    description: "List the buyable plans (prices, billing period, trial) for one product.",
    inputSchema: { product_id: z.string().describe("Product ID from search_products, prefixed prod_") },
    annotations: { readOnlyHint: true },
  }, async ({ product_id }) => {
    const p = await ownProduct(product_id);
    if (!p) return noProduct(product_id);
    const plans = (await whop.variants(product_id)).map(plan);
    if (plans.length) return json(plans);
    const { company } = await load();
    return json({ plans: [], note: `"${p.title}" has no public plan, so it can't be bought through a checkout link. ` +
      `It may be sold by application or direct contact; send the person to ${productUrl(company.route, p.route)}.` });
  });

  server.registerTool("get_plan", {
    title: "Get plan",
    description: "Full detail for one plan.",
    inputSchema: { plan_id: z.string().describe("Plan ID from list_plans, prefixed plan_") },
    annotations: { readOnlyHint: true },
  }, async ({ plan_id }) => {
    const v = await ownPlan(plan_id);
    return v ? json(plan(v)) : noPlan(plan_id);
  });

  server.registerTool("get_reviews", {
    title: "Get reviews",
    description: "Published customer reviews for one product, highest rated first.",
    inputSchema: { product_id: z.string().describe("Product ID from search_products") },
    annotations: { readOnlyHint: true },
  }, async ({ product_id }) => {
    const p = await ownProduct(product_id);
    if (!p) return noProduct(product_id);
    const reviews = await whop.reviews(product_id);
    return json({
      average_rating: p.published_reviews_count ? p.average_review_rating : null,
      total_reviews: p.published_reviews_count,
      reviews: reviews.map((r) => ({
        stars: r.stars, title: r.title, text: r.description, verified_purchase: r.paid_for_product, date: r.published_at,
      })),
    });
  });

  server.registerTool("get_policies", {
    title: "Get store info and policies",
    description: "The store's own description and what each product includes, as written by the creator.",
    inputSchema: {},
    annotations: { readOnlyHint: true },
  }, async () => {
    const { company, products } = await load();
    // shortcut: no refund/FAQ text yet; the plan is creator-confirmed policy text from the store page (§3.6).
    return json({
      store: company.title,
      about: company.description,
      audience: company.target_audience ?? null,
      products: products.map((p) => ({ product_id: p.id, title: p.title, includes: p.description })),
      refund_policy: null,
      note: "This store has not published a structured refund policy. Check the checkout page before paying.",
    });
  });

  server.registerTool("create_checkout_link", {
    title: "Create checkout link",
    description: "Get a checkout link for a plan. A person opens the link and pays; this tool never charges anyone.",
    inputSchema: { plan_id: z.string().describe("Plan ID from list_plans") },
    annotations: { readOnlyHint: true, openWorldHint: false },
  }, async ({ plan_id }) => {
    const v = await ownPlan(plan_id);
    if (!v) return noPlan(plan_id);
    return json({ checkout_url: v.purchase_url, price: v.formatted_price, note: "Give this link to the person; they complete payment themselves." });
  });

  return server;
}
