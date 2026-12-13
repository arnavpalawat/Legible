// create_points_coupon: turns a member's Bilt points (valued with DUMMY data, see points-dummy.ts) into a
// single-use, plan-scoped Whop promo code, returned with the plan's checkout link. The person enters the code at
// checkout and pays; the agent never pays. No Bilt points are checked or spent: Bilt has no redemption API.
// Opt-in per store: the tool exists only on stores listed in WHOP_PROMO_STORES, and it works only on our own store
// (WHOP_COMPANY_ID) with WHOP_PROMO_API_KEY set (whop-promo.ts). All of it comes from the server environment only.
// Kept for backward compatibility on our own store. Points on any store go through checkout_with_bilt(points), which
// applies them on the Bilt side with no Whop write (bilt-store-checkout.ts).
import { randomBytes, randomUUID } from "node:crypto";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import type { Fetch, Whop } from "./whop.ts";
import { DUMMY_CENTS_PER_POINT, DUMMY_LABEL, pointsToCents, usd } from "./points-dummy.ts";
import { PROMO_NOT_CONFIGURED, firstPaymentCents, mintPromo, promoBackend, promoGuard, type PromoBackend } from "./whop-promo.ts";

export { PROMO_NOT_CONFIGURED };
const MAX_COUPON_CENTS = 5000;  // $50 per code: the points are free dummy data, so keep each code small
const MAX_PER_PROCESS = 25;     // codes per warm instance, so a looping agent can't mint without bound
const TTL_MS = 24 * 3600_000;

export const promoStores = (list = process.env.WHOP_PROMO_STORES) =>
  new Set((list ?? "").split(",").map((s) => s.trim().toLowerCase()).filter(Boolean));

const json = (data: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(data, null, 2) }] });
// Errors carry the dummy label too: every result of this tool says the points value is made up.
const fail = (text: string) => ({ content: [{ type: "text" as const, text: `${text} ${DUMMY_LABEL}` }], isError: true });

// `store.key` is the name the MCP was opened with (checked against WHOP_PROMO_STORES); `store.company` loads the
// Whop company it resolves to, so this works with whatever store resolution store-server.ts uses.
export interface PromoStore { key: string; company: () => Promise<{ id: string }> }

export interface PromoOptions {
  stores?: Set<string>;
  backend?: PromoBackend;        // default: promoBackend() (the environment, or the dev server's mock)
  // Shorthand for a real backend (tests, trial scripts): these override the default backend's fields.
  apiKey?: string; ownCompany?: string; fetchImpl?: Fetch; base?: string;
  now?: () => number;
}

export function backendOf(opts: PromoOptions): PromoBackend {
  const b = opts.backend ?? promoBackend();
  return {
    ...b,
    ...("apiKey" in opts ? { apiKey: opts.apiKey } : {}),
    ...(opts.ownCompany ? { ownCompany: opts.ownCompany } : {}),
    ...(opts.fetchImpl ? { fetchImpl: opts.fetchImpl } : {}),
    ...(opts.base ? { base: opts.base } : {}),
  };
}

// Codes minted by this process (warm instance). Module-level: handler.ts builds a fresh MCP server per request, so a
// counter inside registerPromoTools reset on every request and never capped anything.
let minted = 0;

export function registerPromoTools(server: McpServer, store: PromoStore, whop: Whop, opts: PromoOptions = {}) {
  if (!(opts.stores ?? promoStores()).has(store.key.toLowerCase())) return;
  const backend = backendOf(opts);
  const now = opts.now ?? Date.now;

  server.registerTool("create_points_coupon", {
    title: "Create points coupon (dummy points value)",
    description:
      `Make a one-time discount code for one plan in this store, worth the member's Bilt points at a DUMMY rate of ${DUMMY_CENTS_PER_POINT} cents per point ` +
      "(demo data: no points are checked or spent). Returns the code and the plan's checkout link; the person enters the code at checkout and pays. " +
      "Check the member's balance first (Bilt's get_loyalty_user, data.availablePoints) and pass it as available_points: " +
      "never use more points than the member has. To pay the rest with Bilt, pass the code to checkout_with_bilt as coupon_code. " +
      "Single use, this plan only, first payment only, expires in 24 hours, at most $50. " +
      "Simpler, and the way on every other store: pass points straight to checkout_with_bilt (checkout_with_bilt(points=...)), " +
      "which takes them off the Bilt amount without writing a code to the store.",
    inputSchema: {
      plan_id: z.string().describe("Plan ID from search_products, prefixed plan_"),
      points: z.number().int().min(1).max(10_000_000).describe("Bilt points to put toward the plan"),
      available_points: z.number().int().min(0).max(100_000_000).optional()
        .describe("The member's points balance from Bilt's get_loyalty_user (data.availablePoints); the tool refuses to use more"),
    },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true },
  }, async ({ plan_id, points, available_points }) => {
    if (!backend.apiKey || !backend.ownCompany) return fail(PROMO_NOT_CONFIGURED);
    if (available_points !== undefined && points > available_points) {
      return fail(`[NOT_ENOUGH_POINTS] The member has ${available_points} points, fewer than the ${points} asked for. ` +
        "Tell the person, and ask whether to use the points they have instead.");
    }
    if (minted >= MAX_PER_PROCESS) return fail("[LIMIT] Too many coupons from this server right now. Try again later.");

    // The plan must belong to this store, as for create_checkout_link, and the store must be ours.
    const [company, v] = await Promise.all([store.company(), whop.variant(plan_id).catch(() => undefined)]);
    const refused = promoGuard(backend, company.id, "Points coupons");
    if (refused) return fail(refused);
    if (!v || v.account?.id !== company.id) return fail(`No plan ${plan_id} in this store. Call search_products to see plan IDs.`);
    const price = firstPaymentCents(v);
    if (price === undefined) {
      return fail(`Points coupons only work on plans with a US-dollar first payment; this plan's first payment is ` +
        `${v.initial_price_due ? `${v.initial_price_due.amount} ${v.initial_price_due.currency}` : "unknown"} (${v.formatted_price}).`);
    }
    const cents = Math.min(pointsToCents(points), MAX_COUPON_CENTS, price);
    if (cents < 100) return fail(`${points} points are worth ${usd(pointsToCents(points))} at the dummy rate; a coupon needs at least $1.00.`);

    const code = `BILT-${randomBytes(5).toString("hex").toUpperCase()}`;
    const expires_at = new Date(now() + TTL_MS).toISOString();
    // Reserved before the mint, so concurrent calls can't all pass the cap; given back if Whop doesn't create it.
    if (minted >= MAX_PER_PROCESS) return fail("[LIMIT] Too many coupons from this server right now. Try again later.");
    minted++;
    const r = await mintPromo(backend, { companyId: company.id, code, cents, plan: v, expiresAt: expires_at, idempotencyKey: randomUUID() })
      .catch((): { ok: false; status: number; detail: string } => ({ ok: false, status: 0, detail: "network error" }));
    if (!r.ok) {
      minted--;
      return fail(`Whop didn't create the code (${r.status}): ${r.detail}. Use create_checkout_link for the normal price.`);
    }
    return json({
      coupon_code: code,
      discount: `${usd(cents)} off the first payment`,
      plan_id, price: v.formatted_price, first_payment: usd(price),
      checkout_url: v.purchase_url,
      single_use: true, expires_at,
      points_valued: points,
      dummy_data: true,
      label: DUMMY_LABEL,
      ...(backend.mock ? { environment: "MOCK (benchmark run): no Whop code was created" } : {}),
      note: "Give the person the link and the code. They enter the code at checkout and pay themselves. Or pass the code " +
        "to checkout_with_bilt as coupon_code to pay the rest with Bilt. The points value is dummy data: no Bilt points were checked or spent.",
    });
  });
}
