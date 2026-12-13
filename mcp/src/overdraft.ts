// check_affordability: an overdraft warning before pay with Bilt. Read-only, and it never calls Bilt: the member's
// numbers come from Bilt's own Member MCP, which the agent has connected next to this store's MCP (our server can't
// hold a member sign-in; docs/bilt-gaps.md gap 2). The agent passes them in; the price comes from Whop.
//
// The fields, as Bilt's Member MCP returned them on Dec 12 (recorded, not committed):
//   get_bilt_card_account_summary -> data.availableCredit, a display string such as "$1,234" (also creditLimit,
//                                    currentBalance); its outputSchema is untyped, so the field isn't documented
//   get_bilt_cash_info {balance_only: true} -> data.biltCashBalanceCents, an integer in cents
// Offered with pay with Bilt (every store unless BILT_CHECKOUT_OFF is set).
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import type { Variant } from "./whop.ts";
import { MAX_BILT_CASH_CENTS, biltStores } from "./bilt-store-checkout.ts";
import { checkPromo, findPromo, firstPaymentCents, promoBackend, promoGuard, usd, type PromoBackend } from "./whop-promo.ts";
import { MIN_LEFT_CENTS, pointsCapFor, pointsToCents } from "./points-dummy.ts";

const json = (data: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(data, null, 2) }] });
const fail = (text: string) => ({ content: [{ type: "text" as const, text }], isError: true });

// 1234.5, "1234.50", "$1,234" or "$1,234.56" -> cents. Anything else (negative, words, more decimals) is undefined.
export function moneyCents(x: number | string | undefined): number | undefined {
  if (x === undefined) return undefined;
  if (typeof x === "number") return Number.isFinite(x) && x >= 0 && x < 1e9 ? Math.round(x * 100) : undefined;
  const m = /^\s*\$?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?\s*(?:usd)?\s*$/i.exec(x);
  if (!m) return undefined;
  const cents = Number(m[1].replace(/,/g, "")) * 100 + Number((m[2] ?? "").padEnd(2, "0"));
  return Number.isSafeInteger(cents) && cents < 1e11 ? cents : undefined;
}

const money = z.union([z.number(), z.string().max(32)]);

export function registerOverdraftTool(server: McpServer, store: {
  key: string;
  company: () => Promise<{ id: string }>;
  ownPlan: (planId: string) => Promise<Variant | undefined>;
}, opts: { stores?: Set<string>; promo?: PromoBackend; now?: () => number } = {}) {
  if (!(opts.stores ?? biltStores()).has("*") && !(opts.stores ?? biltStores()).has(store.key.toLowerCase())) return;
  const now = opts.now ?? Date.now;

  server.registerTool("check_affordability", {
    title: "Check affordability before paying with Bilt (read-only)",
    description:
      "Overdraft check before checkout_with_bilt. Call it first whenever you have the member's numbers from Bilt's " +
      "Member MCP: card_available_usd = data.availableCredit from get_bilt_card_account_summary (pass the string as " +
      "Bilt returns it, e.g. \"$1,234\", or a number of dollars), and/or bilt_cash_usd = data.biltCashBalanceCents from " +
      "get_bilt_cash_info (balance_only: true) divided by 100. Pass points (the number the member chose for " +
      "checkout_with_bilt), bilt_cash_to_use_usd (the Bilt Cash dollars the member chose for checkout_with_bilt's " +
      "bilt_cash_usd) or coupon_code too if the person is using them. Returns " +
      "the plan's first payment (from this store's Whop data) and a plain warning when it is more than the available " +
      "credit. Read-only: it charges nothing, and this server never sees the Bilt account.",
    inputSchema: {
      plan_id: z.string().describe("Plan ID from search_products, prefixed plan_"),
      card_available_usd: money.optional().describe("Available credit on the member's Bilt Card (get_bilt_card_account_summary data.availableCredit)"),
      bilt_cash_usd: money.optional().describe("The member's Bilt Cash balance in dollars (get_bilt_cash_info data.biltCashBalanceCents / 100)"),
      points: z.number().int().min(1).max(10_000_000).optional().describe("Optional: Bilt points the member chose to pass to checkout_with_bilt (demo value)"),
      bilt_cash_to_use_usd: money.optional().describe("Optional: Bilt Cash dollars the member chose to pass to checkout_with_bilt as bilt_cash_usd (demo, nothing deducted)"),
      coupon_code: z.string().max(64).optional().describe("Optional coupon code the person will use (create_points_coupon or apply_bilt_cash)"),
    },
    annotations: { readOnlyHint: true, openWorldHint: false },
  }, async ({ plan_id, card_available_usd, bilt_cash_usd, points, bilt_cash_to_use_usd, coupon_code }) => {
    const v = await store.ownPlan(plan_id);
    if (!v) return fail(`No plan ${plan_id} in this store. Call search_products to see every plan ID.`);
    const first = firstPaymentCents(v);
    if (first === undefined) {
      return fail(`This plan's first payment isn't a US-dollar amount above $0 (${v.formatted_price}), so there is nothing to check here.`);
    }
    const available = moneyCents(card_available_usd);
    const cash = moneyCents(bilt_cash_usd);
    if (card_available_usd !== undefined && available === undefined) {
      return fail(`card_available_usd "${String(card_available_usd).slice(0, 32)}" isn't a dollar amount. Pass e.g. "$1,234" or 1234.`);
    }
    if (bilt_cash_usd !== undefined && cash === undefined) {
      return fail(`bilt_cash_usd "${String(bilt_cash_usd).slice(0, 32)}" isn't a dollar amount. Pass dollars, e.g. 12.5.`);
    }
    const useCash = moneyCents(bilt_cash_to_use_usd);
    if (bilt_cash_to_use_usd !== undefined && (useCash === undefined || useCash < 1)) {
      return fail(`bilt_cash_to_use_usd "${String(bilt_cash_to_use_usd).slice(0, 32)}" isn't a dollar amount above $0. Pass dollars, e.g. 5.`);
    }

    // With a coupon, the amount due is the first payment minus what Whop says the coupon is worth.
    let due = first;
    let coupon: Record<string, unknown> | undefined;
    let pointsCounted: Record<string, unknown> | undefined;
    if (points !== undefined) {
      // The same rule checkout_with_bilt applies: demo value, capped, never the whole first payment.
      const cap = pointsCapFor(first);
      if (points <= cap) {
        due = first - pointsToCents(points);
        pointsCounted = { points, note: `${points.toLocaleString("en-US")} points (${usd(pointsToCents(points))}, demo points value) counted, as checkout_with_bilt would.` };
      } else pointsCounted = { points, note: `Points not counted: at most ${cap.toLocaleString("en-US")} on this plan, so checkout_with_bilt would refuse ${points.toLocaleString("en-US")}.` };
    }
    let cashCounted: Record<string, unknown> | undefined;
    if (useCash !== undefined && coupon_code?.trim()) {
      cashCounted = { amount: usd(useCash), note: "Bilt Cash not counted: checkout_with_bilt takes bilt_cash_usd or a coupon_code, not both." };
    } else if (useCash !== undefined) {
      // The same rules checkout_with_bilt applies: within the balance, at most $50, and at least $1.00 left with points.
      const why = cash !== undefined && useCash > cash ? `more than the member's Bilt Cash balance`
        : useCash > MAX_BILT_CASH_CENTS ? `more than ${usd(MAX_BILT_CASH_CENTS)} per checkout`
        : due - useCash < MIN_LEFT_CENTS ? "points and Bilt Cash together would leave less than $1.00 to pay with Bilt"
        : undefined;
      if (why) cashCounted = { amount: usd(useCash), note: `Bilt Cash not counted: ${why}, so checkout_with_bilt would refuse it.` };
      else {
        due -= useCash;
        cashCounted = { amount: usd(useCash), note: `${usd(useCash)} of Bilt Cash counted (demo, nothing deducted), as checkout_with_bilt would.` };
      }
    }
    if (coupon_code?.trim() && points === undefined && useCash === undefined) {
      const b = opts.promo ?? promoBackend();
      const company = await store.company();
      const refused = promoGuard(b, company.id, "Coupons");
      let note: string;
      if (refused) note = "Coupon not checked: coupons aren't available on this store.";
      else {
        const p = await findPromo(b, company.id, coupon_code).catch(() => undefined);
        const ok = p ? checkPromo(p, v, company.id, now()) : undefined;
        if (ok?.ok) {
          due = Math.max(0, first - ok.offCents);
          note = `Coupon worth ${usd(Math.min(ok.offCents, first))} counted.`;
        } else note = `Coupon not counted: ${ok ? ok.reason : "no such coupon in this store"}.`;
      }
      coupon = { code: coupon_code.trim(), note };
    }

    const over = available !== undefined ? due - available : undefined;
    const verdict = available === undefined ? "unknown" : over! > 0 ? "over_available_credit" : "ok";
    const warning = verdict === "over_available_credit"
      ? `Warning: this would put you over your available credit by ${usd(over!)} (${usd(due)} due, ${usd(available!)} available).`
      : undefined;
    return json({
      plan_id: v.id, plan_price: v.formatted_price, first_payment: usd(first), amount_due: usd(due),
      ...(coupon ? { coupon } : {}),
      ...(pointsCounted ? { points: pointsCounted } : {}),
      ...(cashCounted ? { bilt_cash_used: cashCounted } : {}),
      card_available: available !== undefined ? usd(available) : null,
      verdict,
      ...(warning ? { warning } : {}),
      ...(verdict === "ok" ? { message: `OK: ${usd(due)} fits within your ${usd(available!)} available credit, leaving ${usd(available! - due)}.` } : {}),
      ...(verdict === "unknown" ? { message: "No available credit given, so this can't say whether it fits. Read it from Bilt's get_bilt_card_account_summary (data.availableCredit)." } : {}),
      ...(cash !== undefined ? {
        bilt_cash: usd(cash),
        bilt_cash_note: (cash >= due ? `Your Bilt Cash (${usd(cash)}) would cover ${usd(due)}. ` : `Your Bilt Cash (${usd(cash)}) is less than ${usd(due)}. `) +
          "Bilt has no way to spend Bilt Cash outside Bilt yet; apply_bilt_cash (if this store has it) is only a demo.",
      } : {}),
      note: "Read-only check from the numbers you passed (the member's own Bilt data) and this store's Whop price. Nothing was charged. " +
        "Renewals are not included. Bilt staging: no points or Bilt Cash are actually deducted.",
    });
  });
}
