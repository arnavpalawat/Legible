// create_points_coupon: turns a member's Bilt points (valued with DUMMY data, see points-dummy.ts) into a
// single-use, plan-scoped Whop promo code, returned with the plan's checkout link. The person enters the code at
// checkout and pays; the agent never pays. No Bilt points are checked or spent: Bilt has no redemption API.
// Opt-in per store: the tool exists only on stores listed in WHOP_PROMO_STORES, and it works only when
// WHOP_PROMO_API_KEY (a Whop key with promo_code:create) is set. Both come from the server environment only.
import { randomBytes, randomUUID } from "node:crypto";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import type { Fetch, Whop } from "./whop.ts";
import { DUMMY_CENTS_PER_POINT, DUMMY_LABEL, pointsToCents, usd } from "./points-dummy.ts";

const VERSION = "2026-12-09-3"; // same API version pin as whop.ts
const MAX_COUPON_CENTS = 5000;  // $50 per code: the points are free dummy data, so keep each code small
const MAX_PER_PROCESS = 25;     // codes per warm instance, so a looping agent can't mint without bound
const TTL_MS = 24 * 3600_000;

export const PROMO_NOT_CONFIGURED =
  "[NOT_CONFIGURED] Points coupons aren't set up on this server: it needs WHOP_PROMO_API_KEY (a Whop API key with promo_code:create) " +
  "in its environment. Use create_checkout_link for the normal price.";

export const promoStores = (list = process.env.WHOP_PROMO_STORES) =>
  new Set((list ?? "").split(",").map((s) => s.trim().toLowerCase()).filter(Boolean));

const json = (data: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(data, null, 2) }] });
const fail = (text: string) => ({ content: [{ type: "text" as const, text }], isError: true });
// "$10.00 / month" -> 1000. Only dollar prices; anything else is undefined.
const priceCents = (formatted: string) => {
  const m = /\$\s?([\d,]+(?:\.\d{1,2})?)/.exec(formatted);
  return m ? Math.round(Number(m[1].replace(/,/g, "")) * 100) : undefined;
};

// `store.key` is the name the MCP was opened with (checked against WHOP_PROMO_STORES); `store.company` loads the
// Whop company it resolves to, so this works with whatever store resolution store-server.ts uses.
export interface PromoStore { key: string; company: () => Promise<{ id: string }> }

export function registerPromoTools(server: McpServer, store: PromoStore, whop: Whop, opts: {
  apiKey?: string; stores?: Set<string>; fetchImpl?: Fetch; base?: string; now?: () => number;
} = {}) {
  if (!(opts.stores ?? promoStores()).has(store.key.toLowerCase())) return;
  const apiKey = "apiKey" in opts ? opts.apiKey : process.env.WHOP_PROMO_API_KEY;
  const f = opts.fetchImpl ?? fetch;
  const base = opts.base ?? process.env.WHOP_API_BASE ?? "https://api.whop.com/api/v1";
  const now = opts.now ?? Date.now;
  let minted = 0;

  server.registerTool("create_points_coupon", {
    title: "Create points coupon (dummy points value)",
    description:
      `Make a one-time discount code for one plan in this store, worth the member's Bilt points at a DUMMY rate of ${DUMMY_CENTS_PER_POINT} cents per point ` +
      "(demo data: no points are checked or spent). Returns the code and the plan's checkout link; the person enters the code at checkout and pays. " +
      "Single use, this plan only, first payment only, expires in 24 hours, at most $50.",
    inputSchema: {
      plan_id: z.string().describe("Plan ID from list_plans, prefixed plan_"),
      points: z.number().int().min(1).max(10_000_000).describe("Bilt points to put toward the plan"),
    },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true },
  }, async ({ plan_id, points }) => {
    if (!apiKey) return fail(PROMO_NOT_CONFIGURED);
    if (minted >= MAX_PER_PROCESS) return fail("[LIMIT] Too many coupons from this server right now. Try again later.");

    // The plan must belong to this store, as for create_checkout_link.
    const [company, v] = await Promise.all([store.company(), whop.variant(plan_id).catch(() => undefined)]);
    if (!v || v.account?.id !== company.id) return fail(`No plan ${plan_id} in this store. Call list_plans to see plan IDs.`);
    const price = priceCents(v.formatted_price);
    if (price === undefined) return fail(`Points coupons only work on dollar-priced plans; this plan is ${v.formatted_price}.`);
    const cents = Math.min(pointsToCents(points), MAX_COUPON_CENTS, price);
    if (cents < 100) return fail(`${points} points are worth ${usd(pointsToCents(points))} at the dummy rate; a coupon needs at least $1.00.`);

    const code = `BILT-${randomBytes(5).toString("hex").toUpperCase()}`;
    const expires_at = new Date(now() + TTL_MS).toISOString();
    const res = await f(`${base}/promo_codes`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json",
        "Api-Version-Date": VERSION, "Idempotency-Key": randomUUID(),
      },
      body: JSON.stringify({
        account_id: company.id, code, promo_type: "flat_amount", amount_off: cents / 100, base_currency: "usd",
        ...(v.product?.id ? { product_id: v.product.id } : {}), variant_ids: [plan_id],
        stock: 1, unlimited_stock: false, one_per_customer: true, new_users_only: false,
        promo_duration_months: 1, expires_at,
      }),
    });
    if (!res.ok) {
      const body = (await res.json().catch(() => ({}))) as { error?: { message?: string } };
      // Whop's message helps (e.g. a missing scope), but the key is scrubbed in case it is ever echoed.
      const detail = (body.error?.message ?? "no detail").split(apiKey).join("[redacted]").slice(0, 200);
      return fail(`Whop didn't create the code (${res.status}): ${detail}. Use create_checkout_link for the normal price.`);
    }
    minted++;
    return json({
      coupon_code: code,
      discount: `${usd(cents)} off the first payment`,
      plan_id, price: v.formatted_price,
      checkout_url: v.purchase_url,
      single_use: true, expires_at,
      points_valued: points,
      dummy_data: true,
      label: DUMMY_LABEL,
      note: "Give the person the link and the code. They enter the code at checkout and pay themselves. The points value is dummy data: no Bilt points were checked or spent.",
    });
  });
}
