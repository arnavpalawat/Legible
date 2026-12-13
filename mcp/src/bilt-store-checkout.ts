// Pay with Bilt on the per-store MCP: checkout_with_bilt(plan_id) opens a Bilt Checkout STAGING session whose one
// line item is that store plan's first payment, and returns a link for the person to click. bilt_checkout_status
// reads the session back; "paid" only when Bilt says COMPLETED. Store MCPs return links; the agent never pays.
//
// The Bilt URL carries a one-time launch code, a bearer credential. It never reaches the model or the logs:
// - the session is opened at tool time, and the launch code Bilt returns is dropped;
// - the link the model gets is /mcp/<store>/bilt-checkout/<token>, where <token> is the session's order nonce, line
//   item and expiry, sealed with AES-256-GCM under a key derived from the client secret and bound to the store
//   (Netlify functions are stateless, so the link carries what a click needs; nobody without the secret can forge
//   or alter it, and the Idempotency-Key is derived from the nonce under that key, so it isn't in the link at all);
// - a click re-posts the same line item with the same Idempotency-Key and orderId, which Bilt answers with the same
//   session and a fresh launch code, and gets a 302 to Bilt's hosted page. The code only travels in that Location.
//
// On every Whop store that resolves (since Dec 13; before, only stores listed in BILT_CHECKOUT_STORES). Kill switch:
// BILT_CHECKOUT_OFF=1, or BILT_CHECKOUT_STORES=off (also none/0/false), turns Pay with Bilt off on every store. A store
// list in BILT_CHECKOUT_STORES no longer limits anything. Abuse is bounded by the per-process session caps below and the
// per-IP cap on checkout_with_bilt (mint-limit.ts; the pay page has its own, pay-page.ts).
//
// Points: checkout_with_bilt(points) applies Bilt points on the BILT side. Bilt is asked for the first payment minus the
// points' demo value (1.25 cents per point, points-dummy.ts), and the line item says so. Nothing is written to the store:
// no Whop promo code, no Whop key, so it works on any store's plan. Capped at 1,000 points per checkout, never the whole
// first payment, and never more than the member's balance when the agent passes it. The points are NOT deducted from the
// member's Bilt account (Bilt has no redemption API), and every result says so.
//
// Bilt Cash: checkout_with_bilt(bilt_cash_usd, available_bilt_cash_usd) takes Bilt Cash off the Bilt amount the same way
// (no Whop write, any store), alone or together with points. Refused over the member's balance (which the agent must
// pass, from the Bilt Member MCP's get_bilt_cash_info), over $50 per checkout, or if points and Bilt Cash together would
// leave less than $1.00 for Bilt. Nothing is deducted from the member's Bilt Cash either (no Bilt API spends it outside
// Bilt), and every result says so.
// Credentials come from the server environment only: BILT_CHECKOUT_CLIENT_SECRET (+ optional BILT_CHECKOUT_CLIENT_ID).
// Without the secret the tools fail closed with [NOT_CONFIGURED]. Only the local dev server has a mock
// (BILT_CHECKOUT_MOCK=1, benchmark runs), which makes no Bilt call at all. Staging takes test cards only, so no real money moves. Prices come from Whop, never the model.
import { createCipheriv, createDecipheriv, createHmac, randomBytes } from "node:crypto";
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { z } from "zod";
import { BiltCheckoutError, biltCheckout, mockCheckout, type CartLine, type CheckoutProvider } from "../../assistant/src/checkout.ts";
import type { Company, Variant } from "./whop.ts";
import { archivePromo, checkPromo, findPromo, firstPaymentCents, promoBackend, promoGuard, type PromoBackend } from "./whop-promo.ts";
import { BILT_POINTS_NOTE, DUMMY_CENTS_PER_POINT, DUMMY_LABEL, MAX_POINTS_PER_CHECKOUT, MIN_LEFT_CENTS, centsToPoints, pointsCapFor, pointsToCents } from "./points-dummy.ts";
import { BILT_CARD_URI, CARD_RESULT_KEY, cardToolMeta } from "./checkout-card.ts";

export { firstPaymentCents };
export const BILT_CASH_LABEL = "DEMO: no Bilt Cash was checked or spent; Bilt has no API to spend Bilt Cash outside Bilt yet.";
/** Bilt Cash taken off the Bilt amount (checkout_with_bilt(bilt_cash_usd)): at most this much per checkout. */
export const MAX_BILT_CASH_CENTS = 5000;
/** What every checkout_with_bilt result says (points or Bilt Cash or neither): staging, and nothing is deducted. */
export const NO_DEDUCTION = "Bilt staging: no points or Bilt Cash are actually deducted from the member's Bilt account.";
export const BILT_CASH_NOTE = "demo, Bilt staging; Bilt Cash is not actually deducted (Bilt has no API to spend it outside Bilt)";

export const BILT_NOT_CONFIGURED =
  "[NOT_CONFIGURED] Pay with Bilt is not configured on this server (it needs BILT_CHECKOUT_CLIENT_SECRET in the server " +
  "environment). Use create_checkout_link to give the person the store's normal checkout instead.";
export const LINK_SEGMENT = "bilt-checkout";
const MAX_SESSIONS = 25;           // sessions opened per warm instance per SESSION_WINDOW_MS, so a looping agent can't flood Bilt staging
const SESSION_WINDOW_MS = 60 * 60_000; // a sliding hour: the cap pauses Pay with Bilt, it doesn't switch it off for the instance's life
const MAX_MINTS = 200;             // click re-mints per warm instance
const MAX_MINTS_PER_LINK = 10;     // per link per warm instance, so one link (or a preview bot) can't use them all
const STATUS_GRACE_S = 24 * 3600;  // status reads keep working a day past the link's expiry, then the link is dead
const LINK_TTL_MS = 60 * 60_000;   // a link works for at most an hour, or until Bilt's session expires if sooner
const CLIENT_ID = "partner-bilt-hackathon";
const ENVIRONMENT = "Bilt Checkout STAGING: test cards only, no real money moves";
const MOCK_ENVIRONMENT = "MOCK (benchmark run): no Bilt session was opened";

const OFF = /^\s*(off|none|0|false|disabled?)\s*$/i;
/** Which stores offer Pay with Bilt: every store ("*"), unless the kill switch is on (an empty set). */
export const biltStores = (list = process.env.BILT_CHECKOUT_STORES, off = process.env.BILT_CHECKOUT_OFF) =>
  new Set(OFF.test(list ?? "") || /^\s*(1|true|yes|on)\s*$/i.test(off ?? "") ? [] : ["*"]);

const json = (data: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(data, null, 2) }] });
const fail = (text: string) => ({ content: [{ type: "text" as const, text }], isError: true });
const failBilt = (text: string) => fail(`${text} ${NO_DEDUCTION}`);
// The same text result, plus names for the checkout card on the result's _meta (hosts pass it to the card).
const withCard = <T extends object>(result: T, card: { store: string; plan: string }) => ({ ...result, _meta: { [CARD_RESULT_KEY]: card } });
const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;
// Code and HTTP status only: Bilt's error text never reaches the model or a page, in case it ever carries a credential.
// The code itself is upstream data, so only a short CONSTANT_CASE code passes; anything else is UNKNOWN.
const safeCode = (e: BiltCheckoutError) => (/^[A-Z][A-Z0-9_]{0,39}$/.test(e.code) ? e.code : "UNKNOWN");
const biltError = (e: unknown) => (e instanceof BiltCheckoutError ? `[${safeCode(e)}] (HTTP ${Number(e.status) | 0}) ` : "");

// What a click needs to re-mint a launch code, sealed into the link. Short keys keep the link short (agents copy it).
// The store is bound as GCM associated data, so a link only opens under the store MCP that made it.
interface Sealed {
  p: string;  // plan id
  t: string;  // line item title
  c: number;  // price in cents
  n: string;  // order nonce: Idempotency-Key, orderId and integratorCustomerId derive from it (orderKeys)
  i: string;  // Bilt session id
  e: number;  // link expiry, seconds since epoch
  m?: 1;      // mock session (benchmark run): no Bilt page
}

export interface BiltStoreOptions {
  stores?: Set<string>;          // default biltStores(): every store unless the kill switch is on
  provider?: CheckoutProvider;   // undefined: not configured
  secret?: string;               // derives the link key; with no secret (mock), a random per-process key
  promo?: PromoBackend;          // coupon lookups; default promoBackend() at call time (env, or the dev mock)
  now?: () => number;
}

// What a coupon is, from its code's prefix (promo.ts mints BILT-, bilt-cash.ts mints BILTCASH-; Whop lowercases).
export const couponKind = (code: string) =>
  /^biltcash-/i.test(code) ? "bilt_cash" as const : /^bilt-/i.test(code) ? "points" as const : "other" as const;

export type BiltStoreCheckout = ReturnType<typeof createBiltStoreCheckout>;

export function createBiltStoreCheckout(opts: BiltStoreOptions) {
  const stores = opts.stores ?? biltStores();
  const now = opts.now ?? Date.now;
  const key = opts.secret
    ? createHmac("sha256", opts.secret).update("legible/bilt-store-link/v1").digest()
    : randomBytes(32);
  const promo = () => opts.promo ?? promoBackend();
  const spent = new Set<string>(); // coupon ids priced into a Bilt checkout by this instance (a second call can't race)
  let openedAt: number[] = []; // when this instance opened each Bilt session in the last SESSION_WINDOW_MS
  const opened = () => (openedAt = openedAt.filter((t) => now() - t < SESSION_WINDOW_MS)).length;
  let minted = 0;
  const mintedPerLink = new Map<string, number>();

  const aad = (storeKey: string) => Buffer.from(`legible-bilt-link/v1/${storeKey.toLowerCase()}`, "utf8");
  const seal = (d: Sealed, storeKey: string) => {
    const iv = randomBytes(12);
    const c = createCipheriv("aes-256-gcm", key, iv);
    c.setAAD(aad(storeKey));
    const body = Buffer.concat([c.update(JSON.stringify(d), "utf8"), c.final()]);
    return Buffer.concat([iv, body, c.getAuthTag()]).toString("base64url");
  };
  const open = (token: string, storeKey: string): Sealed | undefined => {
    try {
      const raw = Buffer.from(token, "base64url");
      if (raw.length < 12 + 16 + 2 || raw.length > 2048) return undefined;
      const d = createDecipheriv("aes-256-gcm", key, raw.subarray(0, 12));
      d.setAAD(aad(storeKey));
      d.setAuthTag(raw.subarray(raw.length - 16));
      const out = JSON.parse(Buffer.concat([d.update(raw.subarray(12, raw.length - 16)), d.final()]).toString("utf8"));
      return typeof out?.i === "string" && typeof out?.n === "string" && Number.isSafeInteger(out?.c) ? (out as Sealed) : undefined;
    } catch {
      return undefined;
    }
  };
  const cartOf = (d: Pick<Sealed, "p" | "t" | "c">): CartLine[] => [{ item: { id: d.p, name: d.t, price_cents: d.c }, quantity: 1 }];
  // Same nonce, same keys: a click re-posts exactly what the tool posted, so Bilt answers with the same session.
  const orderKeys = (n: string) => {
    const h = createHmac("sha256", key).update(`idempotency/${n}`).digest("hex");
    const idempotencyKey = `${h.slice(0, 8)}-${h.slice(8, 12)}-4${h.slice(13, 16)}-a${h.slice(17, 20)}-${h.slice(20, 32)}`;
    return { order: { idempotencyKey, orderId: `legible-${n}` }, customer: `legible-${n.slice(0, 8)}` };
  };
  // The token from a full link, a path, or the bare token.
  const tokenOf = (link: string) => {
    const m = new RegExp(`/${LINK_SEGMENT}/([A-Za-z0-9_-]+)/?(?:[?#].*)?$`).exec(link.trim());
    return m ? m[1] : /^[A-Za-z0-9_-]+$/.test(link.trim()) ? link.trim() : undefined;
  };

  const enabled = (storeKey: string) => stores.has("*") || stores.has(storeKey.toLowerCase());

  function register(server: McpServer, store: {
    key: string; linkBase: string; // linkBase: this server's /mcp URL
    company: () => Promise<Company>;
    ownPlan: (planId: string) => Promise<Variant | undefined>;
  }) {
    if (!enabled(store.key)) return;
    const storeKey = store.key.toLowerCase();

    server.registerTool("checkout_with_bilt", {
      title: "Pay with Bilt (Bilt Checkout staging)",
      description:
        "Pay with Bilt: opens a Bilt Checkout session for one plan of this store and returns a link for the person. " +
        "This is Bilt's STAGING environment: only test cards work and no real money moves. The person opens the link " +
        "and pays on Bilt's own hosted checkout page; you never pay and never see payment details. The title and price " +
        "come from this store's Whop data (the plan's first payment), not from you. Bilt points: first read the member's " +
        "balance from the Bilt Member MCP (get_loyalty_user, data.availablePoints), then ASK the member how many points " +
        "to use, and pass that as points with the balance as available_points. Bilt is then asked for the first payment " +
        `minus the points at a demo value of ${DUMMY_CENTS_PER_POINT} cents per point (at most ${MAX_POINTS_PER_CHECKOUT.toLocaleString("en-US")} points, and never the whole first ` +
        "payment); it works on any store and nothing is written to the store. Demo points value, Bilt staging: the points " +
        "are not actually deducted from the member's Bilt account (that needs Bilt's redemption API). Never pick the number " +
        "of points yourself. Bilt Cash: read the member's balance from the Bilt Member MCP (get_bilt_cash_info " +
        "{balance_only: true}, data.biltCashBalanceCents / 100), ask how much to use, and pass bilt_cash_usd with the " +
        "balance as available_bilt_cash_usd (required). At most $50 of Bilt Cash, never more than the balance, and points " +
        "plus Bilt Cash always leave at least $1.00 to pay with Bilt; it is also taken off the Bilt amount, works on any " +
        "store and writes nothing to the store. Demo, Bilt staging: no Bilt Cash is actually deducted. A coupon_code from create_points_coupon or apply_bilt_cash also works (where offered), but not " +
        "together with points or bilt_cash_usd. If you have the member's available credit, call check_affordability first. Demo: the payee " +
        "is Bilt's test merchant, so paying here does not start a Whop membership. Nothing is paid until " +
        "bilt_checkout_status reports COMPLETED. Use it when the person asks to pay with Bilt; otherwise use create_checkout_link.",
      inputSchema: {
        plan_id: z.string().describe("Plan ID from search_products, prefixed plan_"),
        points: z.number().int().min(1).max(10_000_000).optional()
          .describe(`Optional: Bilt points the member chose to put toward this plan (ask them; at most ${MAX_POINTS_PER_CHECKOUT.toLocaleString("en-US")}, demo value ${DUMMY_CENTS_PER_POINT} cents per point)`),
        available_points: z.number().int().min(0).max(100_000_000).optional()
          .describe("The member's points balance from the Bilt Member MCP (get_loyalty_user, data.availablePoints); the tool refuses to use more"),
        bilt_cash_usd: z.number().min(0.01).max(1_000_000).optional()
          .describe("Optional: dollars of Bilt Cash the member chose to put toward this plan (ask them; at most $50, demo, nothing deducted)"),
        available_bilt_cash_usd: z.number().min(0).max(10_000_000).optional()
          .describe("Required with bilt_cash_usd: the member's Bilt Cash balance in dollars (get_bilt_cash_info data.biltCashBalanceCents / 100); the tool refuses to use more"),
        coupon_code: z.string().max(64).optional().describe("Optional: a coupon code from create_points_coupon or apply_bilt_cash for this plan (not with points or bilt_cash_usd)"),
      },
      annotations: { readOnlyHint: false, destructiveHint: false, idempotentHint: false, openWorldHint: true },
      _meta: cardToolMeta(BILT_CARD_URI), // MCP Apps hosts show the checkout card; others ignore it
    }, async ({ plan_id, points, available_points, bilt_cash_usd, available_bilt_cash_usd, coupon_code }) => {
      if (!opts.provider) return fail(BILT_NOT_CONFIGURED);
      if (points !== undefined && coupon_code?.trim()) return fail("Pass points or coupon_code, not both.");
      if (bilt_cash_usd !== undefined && coupon_code?.trim()) return failBilt("Pass bilt_cash_usd or coupon_code, not both. No checkout was opened.");
      // Bilt Cash in whole cents. The balance is required: only the agent can see the member's Bilt account.
      const cashCents = bilt_cash_usd === undefined ? undefined : Math.round(bilt_cash_usd * 100);
      if (cashCents !== undefined) {
        if (!Number.isSafeInteger(cashCents) || cashCents < 1 || Math.abs(cashCents - bilt_cash_usd! * 100) > 1e-6) {
          return failBilt("bilt_cash_usd must be a dollar amount in whole cents, e.g. 5 or 5.25. No checkout was opened.");
        }
        if (available_bilt_cash_usd === undefined) {
          return failBilt("[NEED_BILT_CASH_BALANCE] Pass available_bilt_cash_usd: the member's Bilt Cash balance from the Bilt Member MCP " +
            "(get_bilt_cash_info {balance_only: true}, data.biltCashBalanceCents / 100). No checkout was opened.");
        }
        if (cashCents > Math.round(available_bilt_cash_usd * 100)) {
          return failBilt(`[NOT_ENOUGH_BILT_CASH] The member's Bilt Cash balance is less than the ${usd(cashCents)} asked for. Tell the person, ` +
            "and ask how much of the Bilt Cash they have to use. No checkout was opened.");
        }
        if (cashCents > MAX_BILT_CASH_CENTS) {
          return failBilt(`[TOO_MUCH_BILT_CASH] At most ${usd(MAX_BILT_CASH_CENTS)} of Bilt Cash per checkout (demo). Ask the person to pick a smaller amount. No checkout was opened.`);
        }
      }
      if (points !== undefined && available_points !== undefined && points > available_points) {
        return fail(`[NOT_ENOUGH_POINTS] The member has ${available_points.toLocaleString("en-US")} points, fewer than the ` +
          `${points.toLocaleString("en-US")} asked for. Tell the person, and ask how many of the points they have to use. No checkout was opened.`);
      }
      if (points !== undefined && points > MAX_POINTS_PER_CHECKOUT) {
        return fail(`[TOO_MANY_POINTS] At most ${MAX_POINTS_PER_CHECKOUT.toLocaleString("en-US")} points per checkout (demo points value). ` +
          "Ask the person to pick a smaller number. No checkout was opened.");
      }
      if (opened() >= MAX_SESSIONS) return fail("[LIMIT] This server has opened its Bilt checkouts for now. Use create_checkout_link, or try again later.");
      const [company, v] = await Promise.all([store.company(), store.ownPlan(plan_id)]);
      if (!v) return fail(`No plan ${plan_id} in this store. Call search_products to see every plan ID.`);
      const cents = firstPaymentCents(v);
      if (cents === undefined) {
        return fail(`Bilt Checkout here takes one US-dollar payment now, and this plan's first payment is ` +
          `${v.initial_price_due ? `${v.initial_price_due.amount} ${v.initial_price_due.currency}` : "unknown"} (${v.formatted_price}` +
          `${v.trial_period_days ? `, ${v.trial_period_days}-day trial` : ""}). Use create_checkout_link for this plan.`);
      }
      const what = [v.product?.title, v.title].filter(Boolean).join(" - ") || plan_id;
      let price = cents;
      let suffix = " (first payment)";
      let coupon: { code: string; amount_off: string; kind: string; points?: number; dummy_data?: true; label?: string } | undefined;
      let pointsApplied: { points: number; amount_off: string; cents_per_point: number; dummy_data: true; label: string; note: string } | undefined;
      let cashApplied: { amount_off: string; dummy_data: true; label: string; note: string } | undefined;
      if (points !== undefined || cashCents !== undefined) {
        let pointsOff = 0;
        if (points !== undefined) {
          // Applied on the Bilt side: Bilt is asked for less. Nothing is written to the store, so any store's plan works.
          const cap = pointsCapFor(cents);
          if (cap < 1) {
            return failBilt(`Points can't be used on this plan: its first payment is ${usd(cents)}, and points always leave at ` +
              "least $1.00 to pay with Bilt. Call checkout_with_bilt without points.");
          }
          if (points > cap) {
            return failBilt(`[TOO_MANY_POINTS] At most ${cap.toLocaleString("en-US")} points on this plan (its first payment is ` +
              `${usd(cents)}, and points always leave at least $1.00 to pay with Bilt; demo points value). Ask the person to pick a smaller number. No checkout was opened.`);
          }
          pointsOff = pointsToCents(points);
          pointsApplied = { points, amount_off: usd(pointsOff), cents_per_point: DUMMY_CENTS_PER_POINT, dummy_data: true, label: DUMMY_LABEL, note: BILT_POINTS_NOTE };
        }
        // Bilt Cash the same way, and points + Bilt Cash together always leave at least $1.00 for Bilt.
        const cashOff = cashCents ?? 0;
        if (cents - pointsOff - cashOff < MIN_LEFT_CENTS) {
          return failBilt(`[TOO_LITTLE_LEFT] Points and Bilt Cash together must leave at least $1.00 to pay with Bilt. This plan's first payment is ` +
            `${usd(cents)}${pointsOff ? `, the points are ${usd(pointsOff)}` : ""} and the Bilt Cash is ${usd(cashOff)}. Ask the person to use less. No checkout was opened.`);
        }
        price = cents - pointsOff - cashOff;
        if (cashCents !== undefined) cashApplied = { amount_off: usd(cashOff), dummy_data: true, label: BILT_CASH_LABEL, note: BILT_CASH_NOTE };
        const pts = points !== undefined ? `− ${points.toLocaleString("en-US")} Bilt points (${usd(pointsOff)}, demo points value)` : "";
        const cash = cashCents !== undefined ? `− ${usd(cashOff)} Bilt Cash (demo, nothing deducted)` : "";
        // Both: a shorter form (one demo label for the two, no first payment) so the plan name still fits Bilt's 100 characters.
        suffix = pts && cash
          ? ` − ${points!.toLocaleString("en-US")} Bilt points (${usd(pointsOff)}) − ${usd(cashOff)} Bilt Cash (demo, nothing deducted)`
          : ` ${usd(cents)} ${pts || cash}`;
      } else if (coupon_code?.trim()) {
        // The discount is whatever Whop says this code is worth, for this plan, right now. Never the model's number.
        const b = promo();
        const refused = promoGuard(b, company.id, "Coupons with pay with Bilt");
        if (refused) return fail(refused);
        let p;
        try {
          p = await findPromo(b, company.id, coupon_code);
        } catch {
          return fail("Couldn't look up that coupon on Whop just now. Try again, or check out without it.");
        }
        if (!p) return fail(`No coupon "${coupon_code.trim()}" in this store. Pass a code create_points_coupon or apply_bilt_cash returned, or omit coupon_code.`);
        const ok = checkPromo(p, v, company.id, now());
        if (!ok.ok) return fail(`Coupon "${coupon_code.trim()}" can't be used on this plan: ${ok.reason}.`);
        if (spent.has(p.id)) return fail(`Coupon "${coupon_code.trim()}" is already used in a Bilt checkout.`);
        const kind = couponKind(p.code);
        // Only codes our own tools minted (BILT-, BILTCASH-). Any other code is the store's own campaign code: taking it
        // here would archive it for everyone (using a code up archives it) without anyone paying.
        if (kind === "other") return fail(`Coupon "${coupon_code.trim()}" isn't a Bilt points or Bilt Cash code. Pass a code create_points_coupon or apply_bilt_cash returned, or use points.`);
        const off = Math.min(ok.offCents, cents);
        price = cents - off;
        coupon = {
          code: coupon_code.trim(), amount_off: usd(off), kind,
          ...(kind === "points" ? { points: centsToPoints(off), dummy_data: true as const, label: DUMMY_LABEL } : {}),
          ...(kind === "bilt_cash" ? { dummy_data: true as const, label: BILT_CASH_LABEL } : {}),
        };
        if (price === 0) {
          // Nothing left for Bilt: the person redeems the code on Whop's own checkout. The code stays usable there.
          return withCard(json({
            nothing_left_to_pay: true, plan_id: v.id, plan_price: v.formatted_price, first_payment: usd(cents),
            coupon, amount_due_with_bilt: usd(0), checkout_url: v.purchase_url, paid: false,
            note: "The coupon covers the whole first payment, so there is nothing left to pay with Bilt and no Bilt " +
              "checkout was opened. Give the person the Whop link and the code; they enter the code at Whop's checkout " +
              "themselves. Later renewals are charged at the normal price." + (coupon.label ? ` ${coupon.label}` : ""),
          }), { store: company.title, plan: what });
        }
        // Used up before the session opens, so the same code can't also be redeemed on Whop (or in a second checkout).
        spent.add(p.id);
        if (!(await archivePromo(b, company.id, p.id).catch(() => false))) {
          spent.delete(p.id);
          return fail("Couldn't mark the coupon as used on Whop, so no Bilt checkout was opened. Try again, or check out without it.");
        }
        suffix = kind === "points" ? ` (first payment after ${centsToPoints(off)}-point coupon (demo points value))`
          : kind === "bilt_cash" ? ` (first payment after ${usd(off)} Bilt Cash coupon (demo))`
          : ` (first payment after ${usd(off)} coupon)`;
      }
      // Bilt titles are capped at 100 characters, and the coupon label must survive: drop the store name first.
      const full = `${company.title}: ${what}`;
      const head = full.length + suffix.length <= 100 ? full : what.length + suffix.length <= 100 ? what : `${what.slice(0, Math.max(0, 99 - suffix.length))}…`;
      const title = head + suffix;
      const n = randomBytes(12).toString("base64url");
      const { order, customer } = orderKeys(n);
      // Checked again after the Whop reads, so concurrent calls can't all pass the cap while they waited.
      if (opened() >= MAX_SESSIONS) return fail("[LIMIT] This server has opened its Bilt checkouts for now. Use create_checkout_link, or try again later.");
      const slot = now();
      openedAt.push(slot);
      try {
        const s = await opts.provider.createSession(cartOf({ p: v.id, t: title, c: price }), customer, order);
        // s.checkoutUrl holds the launch code: dropped here, never returned or logged. A click mints a fresh one.
        const sessionEnd = Date.parse(s.expiresAt);
        const e = Math.floor(Math.min(now() + LINK_TTL_MS, Number.isFinite(sessionEnd) ? sessionEnd : Infinity) / 1000);
        const token = seal({ p: v.id, t: title, c: price, n, i: s.sessionId, e, ...(s.mock ? { m: 1 as const } : {}) }, storeKey);
        return withCard(json({
          checkout_link: `${store.linkBase}/${encodeURIComponent(store.key)}/${LINK_SEGMENT}/${token}`,
          plan_id: v.id,
          line_item: title,
          amount: usd(price),
          plan_price: v.formatted_price,
          ...(coupon ? { first_payment: usd(cents), coupon } : {}),
          ...(pointsApplied || cashApplied ? { first_payment: usd(cents) } : {}),
          ...(pointsApplied ? { points_applied: pointsApplied } : {}),
          ...(cashApplied ? { bilt_cash_applied: cashApplied } : {}),
          ...(pointsApplied || cashApplied ? { deducted: false } : {}),
          environment: s.mock ? MOCK_ENVIRONMENT : ENVIRONMENT,
          link_expires_at: new Date(e * 1000).toISOString(),
          status: "OPEN",
          paid: false,
          note: "Give this link to the person. They pay on Bilt's hosted page themselves; nothing has been paid yet. " +
            (pointsApplied || cashApplied ? "Bilt was asked for the first payment minus " +
              [pointsApplied && `${pointsApplied.points.toLocaleString("en-US")} points (${pointsApplied.amount_off}): ${BILT_POINTS_NOTE}`,
                cashApplied && `${cashApplied.amount_off} of Bilt Cash: ${BILT_CASH_NOTE}`].filter(Boolean).join("; and ") +
              ". Nothing was written to the store. "
              : coupon ? `Only the first payment minus the coupon (${coupon.amount_off}) is in this checkout, and the coupon is now used up. ` +
              (coupon.label ? `${coupon.label} ` : "")
              : "Only the first payment is in this checkout, and no Bilt Cash or points are applied. ") +
            `${NO_DEDUCTION} Call bilt_checkout_status with the link to see whether it was paid.`,
        }), { store: company.title, plan: what });
      } catch (err) {
        // No session opened: give the slot back, so a failing Bilt can't use up the cap.
        const at = openedAt.indexOf(slot);
        if (at >= 0) openedAt.splice(at, 1);
        return fail(`${biltError(err)}Bilt Checkout didn't open a session. ` + (coupon
          ? `The coupon ${coupon.code} was already marked used; get a new one if the person still wants it.`
          : "Use create_checkout_link instead."));
      }
    });

    server.registerTool("bilt_checkout_status", {
      title: "Bilt checkout status",
      description: "Whether a checkout_with_bilt link has been paid, read from Bilt (staging). paid is true only when " +
        "Bilt reports the session COMPLETED; anything else (OPEN, EXPIRED, ...) means not paid. Pass the checkout_link.",
      inputSchema: { checkout_link: z.string().max(4096).describe("The checkout_link that checkout_with_bilt returned") },
      annotations: { readOnlyHint: true, openWorldHint: true },
    }, async ({ checkout_link }) => {
      if (!opts.provider) return fail(BILT_NOT_CONFIGURED);
      const token = tokenOf(checkout_link);
      const d = token ? open(token, storeKey) : undefined;
      if (d && now() / 1000 > d.e + STATUS_GRACE_S) return fail("This Bilt checkout link is too old to check. Ask the person whether they paid, or open a new checkout.");
      if (!d) return fail("That isn't a Bilt checkout link from this store. Pass the checkout_link checkout_with_bilt returned.");
      try {
        const st = await opts.provider.status(d.i);
        const paid = st.status === "COMPLETED";
        return json({
          plan_id: d.p, line_item: d.t, amount: usd(d.c), status: st.status, paid,
          environment: d.m ? MOCK_ENVIRONMENT : ENVIRONMENT,
          note: d.m ? `MOCK (benchmark run): no Bilt session exists, so nothing can be paid; the mock reports ${st.status}.`
            : paid ? "Bilt reports this checkout COMPLETED (a staging test payment; no real money moved)."
            : `Not paid: Bilt reports ${st.status}. Only COMPLETED means paid.`,
        });
      } catch (err) {
        return fail(`${biltError(err)}Couldn't read this checkout from Bilt. Its payment status is unknown, so don't call it paid.`);
      }
    });
  }

  // GET /mcp/<store>/bilt-checkout/<token>: 302 to Bilt's hosted page with a fresh launch code.
  async function handleLink(req: Request, storeKey: string, token: string): Promise<Response> {
    const text = (status: number, body: string) => new Response(body, {
      status, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store", "x-robots-tag": "noindex" },
    });
    if (req.method !== "GET" && req.method !== "HEAD") return text(405, "Use GET");
    if (!opts.provider) return text(503, "Pay with Bilt isn't configured on this server.");
    const d = open(token, storeKey);
    if (!d) return text(404, "This checkout link is unknown. Ask your assistant for a new one.");
    if (now() > d.e * 1000) return text(410, "This checkout link has expired. Ask your assistant for a new one.");
    if (d.m) return text(200, "Mock checkout (benchmark run): no Bilt page, nothing to pay.");
    if (req.method === "HEAD") return text(200, "");
    const perLink = mintedPerLink.get(d.n) ?? 0;
    if (minted >= MAX_MINTS || perLink >= MAX_MINTS_PER_LINK) return text(429, "Too many checkout opens right now. Ask your assistant for a new link, or try again later.");
    minted++;
    mintedPerLink.set(d.n, perLink + 1);
    try {
      // Same Idempotency-Key + orderId + line item while the session is open = the same session, a new launch code.
      const { order, customer } = orderKeys(d.n);
      const s = await opts.provider.createSession(cartOf(d), customer, order);
      if (s.sessionId !== d.i) return text(502, "Bilt opened a different checkout. Ask your assistant for a new link.");
      return new Response(null, {
        status: 302,
        headers: { location: s.checkoutUrl, "cache-control": "no-store", "referrer-policy": "no-referrer", "x-robots-tag": "noindex" },
      });
    } catch (err) {
      // No launch code was minted, so a Bilt hiccup doesn't use up this link. The instance-wide cap still counts the
      // attempt, so a failing Bilt isn't hammered.
      mintedPerLink.set(d.n, (mintedPerLink.get(d.n) ?? 1) - 1);
      const code = err instanceof BiltCheckoutError ? ` [${safeCode(err)}]` : "";
      return text(502, `Bilt Checkout couldn't reopen this checkout${code}. Ask your assistant for a new link.`);
    }
  }

  return { enabled, register, handleLink };
}

// One instance per process, from the environment, so the session cap and the Bilt token are shared per warm instance.
// Deployed code has no mock: without the secret the tools answer [NOT_CONFIGURED]. The mock is only for the local dev
// server (dev.ts, BILT_CHECKOUT_MOCK=1), for benchmark runs.
let fromEnv: BiltStoreCheckout | undefined;
export function biltFromEnv(env: Record<string, string | undefined> = process.env): BiltStoreCheckout {
  if (fromEnv) return fromEnv;
  const secret = env.BILT_CHECKOUT_CLIENT_SECRET?.trim() || undefined;
  const provider = secret
    ? biltCheckout({ clientId: env.BILT_CHECKOUT_CLIENT_ID?.trim() || CLIENT_ID, clientSecret: secret, merchant: "Bilt Checkout staging", items: [] })
    : undefined;
  return (fromEnv = createBiltStoreCheckout({ stores: biltStores(env.BILT_CHECKOUT_STORES), provider, secret }));
}

// Local benchmark runs only: no Bilt call, links work within this one process.
export const biltMock = (env: Record<string, string | undefined> = process.env) =>
  createBiltStoreCheckout({ stores: biltStores(env.BILT_CHECKOUT_STORES), provider: mockCheckout("Bilt Checkout (mock)", []) });
