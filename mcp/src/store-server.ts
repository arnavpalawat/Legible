// One MCP server per Whop store: read-only tools plus checkout *links*. Agents never pay.
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { WhopError, type Company, type Product, type Variant, type Whop } from "./whop.ts";
import { StoreNotFound, type Resolver, type StoreRef } from "./resolve.ts";
import { consoleSink, logArgs, resultText, type LogSink } from "./log.ts";
import { registerPromoTools } from "./promo.ts";
import { biltFromEnv, type BiltStoreCheckout } from "./bilt-store-checkout.ts";
import { registerBiltCashTools } from "./bilt-cash.ts";
import { registerOverdraftTool } from "./overdraft.ts";
import { CARD_RESULT_KEY, WHOP_CARD_URI, cardToolMeta, registerCheckoutCards } from "./checkout-card.ts";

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
// The same fields inside a product, which already names itself.
const planInProduct = (v: Variant) => {
  const { product_id: _, ...rest } = plan(v);
  return rest;
};

// fn over items with at most `n` calls in flight, results in input order.
async function mapLimit<T, R>(items: T[], n: number, fn: (item: T) => Promise<R>): Promise<R[]> {
  const out: R[] = new Array(items.length);
  let next = 0;
  const worker = async () => { while (next < items.length) { const i = next++; out[i] = await fn(items[i]); } };
  await Promise.all(Array.from({ length: Math.min(n, items.length) }, worker));
  return out;
}

// Lowercase words, punctuation dropped: "CodeMentor Elite's" -> ["codementor", "elite"].
const wordsOf = (text: string | null | undefined) => (text ?? "").toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];

// How the server is meant to be used, sent to the agent at connect time (MCP `instructions`).
// Store-agnostic: the same two-call flow holds for any Whop store.
export const instructions = (storeKey: string) =>
  `This is the store "${storeKey}" on Whop. You can read its catalog and get checkout links; you cannot pay.\n` +
  "Shopping flow: call search_products with no query. It returns the store's name and description and its " +
  "products (up to `limit`, default 20, max 50), each with all of its buyable plans (plan_id, price, billing period, " +
  "trial, description), so you can compare prices and pick a plan from that one result. If total_matches is larger " +
  "than the number of products returned, you have not seen the whole store: raise limit or narrow the query before " +
  "saying a plan is the cheapest or best. Then call create_checkout_link with the chosen plan_id and give the person " +
  "the link; they open it and pay themselves.\n" +
  "list_plans and get_plan return the same plan fields that search_products already includes. get_policies adds " +
  "only the refund policy; get_reviews adds customer reviews. Call them only when the person asks about those.";

// Added to the instructions on stores that offer pay with Bilt (bilt-store-checkout.ts).
export const biltInstructions =
  "\nPay with Bilt: if the person wants to pay with Bilt, call checkout_with_bilt with the chosen plan_id instead of " +
  "create_checkout_link and give them that link. It is Bilt Checkout staging (test cards only); they pay on Bilt's " +
  "hosted page, never you. It is not paid until bilt_checkout_status says COMPLETED. If you have the member's " +
  "available credit from Bilt, call check_affordability first. To use Bilt points, read the member's balance from the " +
  "Bilt Member MCP (get_loyalty_user, data.availablePoints), ASK the member how many points to use, and pass points and " +
  "available_points to checkout_with_bilt (demo points value, Bilt staging; points are not actually deducted). To use " +
  "Bilt Cash, read the balance from the Bilt Member MCP (get_bilt_cash_info {balance_only: true}, " +
  "data.biltCashBalanceCents / 100), ASK how much to use, and pass bilt_cash_usd and available_bilt_cash_usd to " +
  "checkout_with_bilt (alone or with points; demo, Bilt staging, not actually deducted).";

export interface Store { company: Company; products: Product[] }

// The store a ref names. `base` is this server's /mcp URL, for pointing at the right endpoint.
// A route that 404s or has no products while <route>.whop.site sells under another route is
// almost always the wrong store (whop.com/glowup-fitness is not glowup-fitness.whop.site), so that
// is an error naming the right endpoint, not an empty store.
export async function loadStore(ref: StoreRef, whop: Whop, resolver: Resolver, base: string): Promise<Store> {
  const route = await resolver.route(ref);
  const moved = async () => {
    const other = ref.kind === "route" ? await resolver.otherRoute(route) : null;
    return other ? ` The store at ${route}.whop.site sells under the Whop route "${other}": ` +
      `use ${base}/${other} (or ${base}/${route}.whop.site).` : "";
  };
  let company: Company;
  try {
    company = await whop.company(route);
  } catch (e) {
    if (e instanceof WhopError && e.status === 404) throw new StoreNotFound(`No Whop store with route "${route}".${await moved()}`);
    throw e;
  }
  const products = await whop.products(company.id);
  if (!products.length) {
    const hint = await moved();
    if (hint) throw new StoreNotFound(`whop.com/${route} is a different Whop store, with no products.${hint}`);
  }
  return { company, products };
}

export interface StoreServerOptions {
  resolver: Resolver;
  base: string;
  runId?: string | null;
  log?: LogSink;
  bilt?: BiltStoreCheckout; // default: from the environment (BILT_CHECKOUT_*)
}

export function createStoreServer(ref: StoreRef, whop: Whop, { resolver, base, runId = null, log = consoleSink, bilt = biltFromEnv() }: StoreServerOptions) {
  // Load the store once per server; each request builds a fresh server, so this is per request.
  let store: Promise<Store> | undefined;
  const load = () => (store ??= loadStore(ref, whop, resolver, base));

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
  const noPlan = (id: string) => fail(`No plan ${id} in this store. Call search_products to see every plan ID.`);

  const withBilt = bilt.enabled(ref.key);
  const server = new McpServer({ name: `whop-store-${ref.key}`, version: "0.2.0" },
    { instructions: instructions(ref.key) + (withBilt ? biltInstructions : "") });

  // Every tool registered below is wrapped to write one log line per call (see log.ts).
  const register = server.registerTool.bind(server);
  server.registerTool = ((name: string, config: { inputSchema?: unknown }, cb: (...a: unknown[]) => Promise<unknown>) =>
    register(name, config as never, (async (...a: unknown[]) => {
      const ts = new Date().toISOString();
      const t0 = performance.now();
      let result: unknown;
      let error: string | null = null;
      try {
        result = await cb(...a);
        if ((result as { isError?: boolean })?.isError) error = resultText(result as never).slice(0, 500);
        return result;
      } catch (e) {
        error = (e instanceof Error ? e.message : String(e)).slice(0, 500);
        throw e;
      } finally {
        try {
          log({
            ts, run_id: runId, store: ref.key, tool: name,
            args: config.inputSchema ? logArgs(a[0]) : {},
            // A thrown error reaches the agent as its message.
            result_bytes: Buffer.byteLength(result ? resultText(result as never) : (error ?? "")),
            latency_ms: Math.round(performance.now() - t0), error,
          });
        } catch { /* logging never breaks a tool call */ }
      }
    }) as never)) as typeof server.registerTool;

  server.registerTool("search_products", {
    title: "Browse the store: products with plans and prices",
    description: "Start here. One call returns this store's name and description and its products, each with every " +
      "buyable plan: plan_id, price, billing period, trial and description. That is enough to compare prices and " +
      "choose a plan; then call create_checkout_link with its plan_id. Omit query to browse the whole store (best " +
      "for 'cheapest' or 'best' questions); if total_matches exceeds returned, raise limit or narrow the query " +
      "before comparing. A query matches words in product titles and descriptions; `match` says how the products " +
      "relate to it, and if nothing matches, the whole store is returned with a note saying so. " +
      "Products with buyable_online: false have no public plan; send the person to the product page instead.",
    inputSchema: {
      query: z.string().optional().describe("Words to match in product titles or descriptions; omit to list every product"),
      limit: z.number().int().min(1).max(50).optional().describe("Most products to return (default 20)"),
    },
    annotations: { readOnlyHint: true },
  }, async ({ query, limit = 20 }) => {
    const { company, products } = await load();
    const text = (p: Product) => wordsOf(`${p.title} ${p.headline ?? ""} ${p.description ?? ""}`).join(" ");
    const every = (ws: string[]) => products.filter((p) => ws.every((w) => text(p).includes(w)));
    const some = (ws: string[]) => products.filter((p) => ws.some((w) => text(p).includes(w)));
    // Every product is the store's own, so the store's name narrows nothing ("CodeMentor Elite plans").
    const storeWords = new Set(wordsOf(company.title));
    const asked = wordsOf(query);
    const words = asked.filter((w) => !storeWords.has(w));
    // Widen until something matches, and say so: all words, then without the store's name, then any word, then all.
    let hits = every(asked);
    let note: string | undefined;
    // How the products relate to the query, so a widened result is never mistaken for a match.
    let match = asked.length ? "all words" : "no query: whole store";
    if (!hits.length && asked.length) {
      if (words.length && (hits = every(words)).length) {
        match = "all words except the store's name";
        note = `Ignored the store's own name in "${query}".`;
      } else if (words.length && (hits = some(words)).length) {
        match = "any word";
        note = `No product matched every word of "${query}"; showing products that match any of them.`;
      } else {
        hits = products;
        match = words.length ? "nothing matched: whole store" : "query is the store's name: whole store";
        note = words.length ? `No product matched "${query}"; these are all of the store's products, not matches.`
          : `"${query}" is the store's own name; showing every product in the store.`;
      }
    }
    const shown = hits.slice(0, limit);
    const notes = [note];
    if (hits.length > limit) {
      notes.push(`Showing ${limit} of ${hits.length}: you have not seen them all. Raise limit (max 50) or narrow the ` +
        "query before calling any plan the cheapest or best.");
    }
    // Plans inline, so comparing prices takes one call, not one list_plans call per product. At most 5 Whop reads
    // at a time. A product whose plans can't be read right now (e.g. Whop rate limiting) gets plans: null and
    // buyable_online: null (unknown), and the rest of the store still comes back.
    const plans = await mapLimit(shown, 5, (p) =>
      p.default_variant ? whop.variants(p.id).catch(() => null) : Promise.resolve([]));
    if (plans.includes(null)) {
      notes.push("Plans marked null could not be read just now; call list_plans for those products before choosing one.");
    }
    note = notes.filter(Boolean).join(" ") || undefined;
    return json({
      store: company.title,
      about: company.description,
      match,
      total_matches: hits.length,
      returned: shown.length,
      ...(note ? { note } : {}),
      products: shown.map((p, i) => ({
        product_id: p.id, title: p.title, headline: p.headline,
        description: p.description?.slice(0, 1000) ?? null,
        buyable_online: plans[i] ? plans[i].length > 0 : null,
        plans: plans[i]?.map(planInProduct) ?? null,
        url: productUrl(company.route, p.route),
        rating: p.published_reviews_count ? p.average_review_rating : null,
        reviews: p.published_reviews_count, members: p.member_count,
      })),
    });
  });

  server.registerTool("list_plans", {
    title: "List plans",
    description: "The buyable plans (price, billing period, trial) of one product. search_products already includes " +
      "these for every product, so this is only needed to refresh one product's plans.",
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
    description: "One plan by plan_id. Same fields as the plans in search_products and list_plans; use it only for " +
      "a plan_id you got somewhere else, such as a link.",
    inputSchema: { plan_id: z.string().describe("Plan ID from search_products or list_plans, prefixed plan_") },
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
    title: "Get refund policy",
    description: "The store's refund policy, if it has published one, with the store and product descriptions. " +
      "Not needed to choose or buy a plan: search_products already has the descriptions, plans and prices.",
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
    description: "Get the checkout link for a plan, usually right after search_products. A person opens the link and " +
      "pays; this tool never charges anyone.",
    inputSchema: { plan_id: z.string().describe("Plan ID from search_products (or list_plans), prefixed plan_") },
    annotations: { readOnlyHint: true, openWorldHint: false },
    _meta: cardToolMeta(WHOP_CARD_URI), // MCP Apps hosts show the checkout card; others ignore it
  }, async ({ plan_id }) => {
    const [{ company }, v] = await Promise.all([load(), ownPlan(plan_id)]);
    if (!v) return noPlan(plan_id);
    return {
      ...json({ checkout_url: v.purchase_url, price: v.formatted_price, note: "Give this link to the person; they complete payment themselves." }),
      _meta: { [CARD_RESULT_KEY]: { store: company.title, plan: [v.product?.title, v.title].filter(Boolean).join(" - ") || v.id, plan_id: v.id } },
    };
  });

  // The checkout cards (MCP Apps ui:// resources) for create_checkout_link and checkout_with_bilt.
  registerCheckoutCards(server, { bilt: withBilt });

  // Only on stores listed in WHOP_PROMO_STORES (by the name the MCP was opened with), and only with WHOP_PROMO_API_KEY.
  registerPromoTools(server, { key: ref.key, company: async () => (await load()).company }, whop);

  // On every store unless the kill switch is on (BILT_CHECKOUT_OFF); fails closed without BILT_CHECKOUT_CLIENT_SECRET.
  bilt.register(server, { key: ref.key, linkBase: base, company: async () => (await load()).company, ownPlan });

  // Only on stores listed in WHOP_BILT_CASH_STORES; a demo that spends no Bilt Cash (bilt-cash.ts).
  registerBiltCashTools(server, { key: ref.key, company: async () => (await load()).company }, whop);

  // Read-only overdraft check, next to pay with Bilt (overdraft.ts).
  if (withBilt) registerOverdraftTool(server, { key: ref.key, company: async () => (await load()).company, ownPlan }, { stores: new Set(["*"]) });

  return server;
}
