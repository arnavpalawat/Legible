// apply_bilt_cash: an IDEA DEMO of "spend Bilt Cash on a Whop checkout". Bilt Cash is dollar-denominated and today
// can only be spent inside Bilt; Bilt has no API to spend it anywhere else. So this tool checks and spends nothing at
// Bilt: it mints a single-use Whop promo code worth the dollars asked for (capped at $50 and the plan's first payment)
// on OUR store only, and every result says, in plain words, that it is a demo and no Bilt Cash moved.
// The person enters the code at Whop's checkout, or the agent passes it to checkout_with_bilt to pay the rest with
// Bilt. The agent never pays.
// Opt-in per store (WHOP_BILT_CASH_STORES), and the same safety as promo.ts: WHOP_COMPANY_ID only, WHOP_PROMO_API_KEY.
import { randomBytes, randomUUID } from "node:crypto";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import type { Whop } from "./whop.ts";
import { PROMO_NOT_CONFIGURED, firstPaymentCents, mintPromo, promoGuard, usd } from "./whop-promo.ts";
import { backendOf, type PromoOptions, type PromoStore } from "./promo.ts";
import { BILT_CASH_LABEL } from "./bilt-store-checkout.ts";

const MAX_CENTS = 5000;        // $50 per code
const MAX_PER_PROCESS = 25;    // codes per warm instance
const TTL_MS = 24 * 3600_000;

export { BILT_CASH_LABEL };
export const biltCashStores = (list = process.env.WHOP_BILT_CASH_STORES) =>
  new Set((list ?? "").split(",").map((s) => s.trim().toLowerCase()).filter(Boolean));

const json = (data: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(data, null, 2) }] });
const fail = (text: string) => ({ content: [{ type: "text" as const, text: `${text} ${BILT_CASH_LABEL}` }], isError: true });

export function registerBiltCashTools(server: McpServer, store: PromoStore, whop: Whop, opts: PromoOptions = {}) {
  if (!(opts.stores ?? biltCashStores()).has(store.key.toLowerCase())) return;
  const backend = backendOf(opts);
  const now = opts.now ?? Date.now;
  let minted = 0;

  server.registerTool("apply_bilt_cash", {
    title: "Apply Bilt Cash (DEMO: no Bilt Cash is spent)",
    description:
      "DEMO of spending Bilt Cash on this store. Bilt has no API to spend Bilt Cash outside Bilt yet, so this checks " +
      "and spends no Bilt Cash: it makes a one-time discount code worth amount_usd for one plan (at most $50 and the " +
      "plan's first payment). Use the member's Bilt Cash balance from Bilt's get_bilt_cash_info (balance_only: true; " +
      "data.biltCashBalanceCents is in cents, so divide by 100) and never ask for more than that. Returns the code and " +
      "the plan's Whop checkout link; the person enters the code there and pays, or pass the code to checkout_with_bilt " +
      "as coupon_code to pay the rest with Bilt. Tell the person it is a demo and no Bilt Cash was spent.",
    inputSchema: {
      plan_id: z.string().describe("Plan ID from search_products, prefixed plan_"),
      amount_usd: z.number().min(1).max(50).describe("US dollars of Bilt Cash to put toward the first payment (1 to 50)"),
    },
    annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true },
  }, async ({ plan_id, amount_usd }) => {
    if (!backend.apiKey || !backend.ownCompany) return fail(PROMO_NOT_CONFIGURED);
    if (minted >= MAX_PER_PROCESS) return fail("[LIMIT] Too many codes from this server right now. Try again later.");
    const asked = Math.round(amount_usd * 100);
    if (Math.abs(asked - amount_usd * 100) > 1e-6) return fail("amount_usd must be a dollar amount with at most two decimals.");

    const [company, v] = await Promise.all([store.company(), whop.variant(plan_id).catch(() => undefined)]);
    const refused = promoGuard(backend, company.id, "Bilt Cash codes");
    if (refused) return fail(refused);
    if (!v || v.account?.id !== company.id) return fail(`No plan ${plan_id} in this store. Call search_products to see plan IDs.`);
    const price = firstPaymentCents(v);
    if (price === undefined) {
      return fail(`This only works on plans with a US-dollar first payment; this plan's first payment is ` +
        `${v.initial_price_due ? `${v.initial_price_due.amount} ${v.initial_price_due.currency}` : "unknown"} (${v.formatted_price}).`);
    }
    const cents = Math.min(asked, MAX_CENTS, price);

    const code = `BILTCASH-${randomBytes(5).toString("hex").toUpperCase()}`;
    const expires_at = new Date(now() + TTL_MS).toISOString();
    const r = await mintPromo(backend, { companyId: company.id, code, cents, plan: v, expiresAt: expires_at, idempotencyKey: randomUUID() });
    if (!r.ok) return fail(`Whop didn't create the code (${r.status}): ${r.detail}. Use create_checkout_link for the normal price.`);
    minted++;
    return json({
      demo: true,
      label: BILT_CASH_LABEL,
      coupon_code: code,
      discount: `${usd(cents)} off the first payment`,
      ...(cents < asked ? { capped: `Asked for ${usd(asked)}; capped at ${usd(cents)} (the first payment, or $50).` } : {}),
      plan_id, price: v.formatted_price, first_payment: usd(price), left_to_pay: usd(price - cents),
      checkout_url: v.purchase_url,
      single_use: true, expires_at,
      ...(backend.mock ? { environment: "MOCK (benchmark run): no Whop code was created" } : {}),
      note: "DEMO: tell the person no Bilt Cash was checked or spent. Give them the link and the code (they enter it at " +
        "checkout and pay themselves), or pass the code to checkout_with_bilt as coupon_code to pay the rest with Bilt.",
    });
  });
}
