// Whop promo codes on OUR store only: mint (create_points_coupon, apply_bilt_cash), look up and mark used
// (checkout_with_bilt with a coupon, check_affordability).
//
// Writes go to one Whop company: WHOP_COMPANY_ID (Momentum Labs), with WHOP_PROMO_API_KEY. Every call checks
// the store's company against it first and refuses otherwise, so no tool can write to (or price from) someone
// else's store, whatever store list the server is given. Both values come from the server environment only.
//
// Prices are always the plan's first payment as Whop reports it (initial_price_due), never a model's number.
import type { Fetch, Variant } from "./whop.ts";

const VERSION = "2026-12-09-3"; // same API version pin as whop.ts
const MAX_PAGES = 5;            // promo code lookup: up to 500 codes

export const PROMO_NOT_CONFIGURED =
  "[NOT_CONFIGURED] Coupons aren't set up on this server: it needs WHOP_PROMO_API_KEY (a Whop API key with promo_code " +
  "access) and WHOP_COMPANY_ID in its environment. Use create_checkout_link for the normal price.";
export const notOwnStore = (what: string) =>
  `[NOT_OWN_STORE] ${what} only work on the store this server's operator owns; this store isn't it. ` +
  "Use create_checkout_link for the normal price.";

export const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;

// "19.00" -> 1900. Only positive USD amounts with at most two decimals; anything else is undefined.
export function firstPaymentCents(v: Pick<Variant, "initial_price_due">): number | undefined {
  const due = v.initial_price_due;
  if (!due || due.currency?.toLowerCase() !== "usd" || !/^\d+(\.\d{1,2})?$/.test(due.amount ?? "")) return undefined;
  const [whole, frac = ""] = due.amount.split(".");
  const cents = Number(whole) * 100 + Number(frac.padEnd(2, "0"));
  return cents > 0 && Number.isSafeInteger(cents) ? cents : undefined;
}

// What Whop returns for a promo code (GET /promo_codes, checked live Dec 12 on our own company).
export interface WhopPromo {
  id: string; code: string; amount_off: number; currency?: string; promo_type: string; status: string;
  stock?: number | null; uses?: number | null; unlimited_stock?: boolean; expires_at?: string | null;
  new_users_only?: boolean; churned_users_only?: boolean; existing_memberships_only?: boolean;
  product?: { id: string } | null; account?: { id: string } | null;
  plan_ids?: string[] | null; variant_ids?: string[] | null; metadata?: Record<string, unknown> | null;
}

export interface PromoBackend {
  apiKey?: string;       // undefined: not configured
  ownCompany?: string;   // WHOP_COMPANY_ID: the only company this server writes to
  fetchImpl: Fetch;
  base: string;
  mock?: boolean;        // local benchmark runs: an in-memory Whop, nothing is written anywhere
}

export const promoFromEnv = (env: Record<string, string | undefined> = process.env): PromoBackend => ({
  apiKey: env.WHOP_PROMO_API_KEY?.trim() || undefined,
  ownCompany: env.WHOP_COMPANY_ID?.trim() || undefined,
  fetchImpl: fetch,
  base: env.WHOP_API_BASE ?? "https://api.whop.com/api/v1",
});

// One backend per process. The local dev server swaps in the mock for benchmark runs (dev.ts, WHOP_PROMO_MOCK=1);
// deployed code never does.
let current: PromoBackend | undefined;
export const promoBackend = () => (current ??= promoFromEnv());
export const setPromoBackend = (b: PromoBackend) => { current = b; };

// The refusal for a store we may not touch, or undefined when it is ours and configured.
export function promoGuard(b: PromoBackend, companyId: string, what: string): string | undefined {
  if (!b.apiKey || !b.ownCompany) return PROMO_NOT_CONFIGURED;
  if (companyId !== b.ownCompany) return notOwnStore(what);
  return undefined;
}

const headers = (b: PromoBackend, extra: Record<string, string> = {}) =>
  ({ Authorization: `Bearer ${b.apiKey}`, "Api-Version-Date": VERSION, ...extra });
// Whop's message helps (e.g. a missing scope), but the key is scrubbed in case it is ever echoed.
const scrub = (b: PromoBackend, s: string) => (b.apiKey ? s.split(b.apiKey).join("[redacted]") : s).slice(0, 200);

export interface MintInput {
  companyId: string; code: string; cents: number; plan: Pick<Variant, "id" | "product">; expiresAt: string;
  idempotencyKey: string;
}

// A flat, single-use, one-per-customer code for one plan's first payment. Callers have already run promoGuard.
export async function mintPromo(b: PromoBackend, m: MintInput): Promise<{ ok: true } | { ok: false; status: number; detail: string }> {
  if (m.companyId !== b.ownCompany) return { ok: false, status: 0, detail: "not our store" }; // belt and braces
  const res = await b.fetchImpl(`${b.base}/promo_codes`, {
    method: "POST",
    headers: headers(b, { "Content-Type": "application/json", "Idempotency-Key": m.idempotencyKey }),
    body: JSON.stringify({
      account_id: m.companyId, code: m.code, promo_type: "flat_amount", amount_off: m.cents / 100, base_currency: "usd",
      ...(m.plan.product?.id ? { product_id: m.plan.product.id } : {}), variant_ids: [m.plan.id],
      stock: 1, unlimited_stock: false, one_per_customer: true, new_users_only: false,
      promo_duration_months: 1, expires_at: m.expiresAt,
    }),
  });
  if (res.ok) return { ok: true };
  const body = (await res.json().catch(() => ({}))) as { error?: { message?: string } };
  return { ok: false, status: res.status, detail: scrub(b, body.error?.message ?? "no detail") };
}

// The code in this company, matched case-insensitively (Whop stores codes lowercase). undefined: no such code.
export async function findPromo(b: PromoBackend, companyId: string, code: string): Promise<WhopPromo | undefined> {
  if (companyId !== b.ownCompany) return undefined;
  const want = code.trim().toLowerCase();
  let after: string | null = null;
  for (let i = 0; i < MAX_PAGES; i++) {
    const q = new URLSearchParams({ account_id: companyId, first: "100", ...(after ? { after } : {}) });
    const res = await b.fetchImpl(`${b.base}/promo_codes?${q}`, { headers: headers(b) });
    if (!res.ok) throw new Error(`Whop promo code lookup returned ${res.status}`);
    const page = (await res.json()) as { data?: WhopPromo[]; page_info?: { has_next_page?: boolean; end_cursor?: string | null } };
    const hit = page.data?.find((p) => typeof p.code === "string" && p.code.toLowerCase() === want);
    if (hit) return hit;
    if (!page.page_info?.has_next_page || !page.page_info.end_cursor) return undefined;
    after = page.page_info.end_cursor;
  }
  return undefined;
}

// Mark a code used up, so it can't also be redeemed on Whop once it is priced into a Bilt checkout.
// Whop's DELETE archives the code (status "archived").
export async function archivePromo(b: PromoBackend, companyId: string, id: string): Promise<boolean> {
  if (companyId !== b.ownCompany || !/^promo_[A-Za-z0-9]+$/.test(id)) return false;
  const res = await b.fetchImpl(`${b.base}/promo_codes/${id}`, { method: "DELETE", headers: headers(b) });
  return res.ok;
}

export type PromoCheck = { ok: true; offCents: number; promo: WhopPromo } | { ok: false; reason: string };

// Is this code usable on this plan's first payment right now? Only what Whop says counts.
export function checkPromo(p: WhopPromo, plan: Pick<Variant, "id" | "product">, companyId: string, now: number): PromoCheck {
  const no = (reason: string): PromoCheck => ({ ok: false, reason });
  if (p.account?.id && p.account.id !== companyId) return no("it belongs to another store");
  if (p.status !== "active") return no(`it is ${p.status || "not active"}`);
  if (p.expires_at && !(Date.parse(p.expires_at) > now)) return no("it has expired");
  // `stock` with one use left either way Whop counts it (remaining, or total with `uses` taken).
  if (!p.unlimited_stock && !((p.stock ?? 0) > 0 && (p.stock ?? 0) > (p.uses ?? 0))) return no("it has no uses left");
  if (p.promo_type !== "flat_amount") return no(`it is a ${p.promo_type} code; only flat dollar codes can be priced here`);
  if (p.currency && p.currency.toLowerCase() !== "usd") return no(`it is in ${p.currency}, not US dollars`);
  if (p.product?.id && p.product.id !== plan.product?.id) return no("it is for a different product");
  const plans = p.plan_ids ?? p.variant_ids;
  if (plans?.length && !plans.includes(plan.id)) return no("it is for a different plan");
  if (typeof p.metadata?.plan_id === "string" && p.metadata.plan_id !== plan.id) return no("it is for a different plan");
  if (p.new_users_only || p.churned_users_only || p.existing_memberships_only) {
    return no("it only applies to some customers, which this server can't check");
  }
  const offCents = Math.round(Number(p.amount_off) * 100);
  if (!Number.isSafeInteger(offCents) || offCents <= 0) return no("its amount isn't a positive dollar amount");
  return { ok: true, offCents, promo: p };
}

// Local benchmark runs only (dev.ts, WHOP_PROMO_MOCK=1): an in-memory stand-in for Whop's promo endpoints, so the
// real code paths run with no key and nothing is written to Whop. Codes live for this process only.
export function mockPromoBackend(ownCompany: string): PromoBackend {
  const codes = new Map<string, WhopPromo>();
  let n = 0;
  const fetchImpl = (async (input: string | URL, init: RequestInit = {}) => {
    const u = new URL(String(input));
    const method = init.method ?? "GET";
    if (method === "POST" && u.pathname.endsWith("/promo_codes")) {
      const b = JSON.parse(String(init.body));
      if (b.account_id !== ownCompany) return Response.json({ error: { message: "forbidden" } }, { status: 403 });
      const p: WhopPromo = {
        id: `promo_mock${++n}`, code: String(b.code).toLowerCase(), amount_off: b.amount_off, currency: "usd",
        promo_type: b.promo_type, status: "active", stock: b.stock, uses: 0, unlimited_stock: false,
        expires_at: b.expires_at, new_users_only: false, churned_users_only: false, existing_memberships_only: false,
        product: b.product_id ? { id: b.product_id } : null, account: { id: b.account_id },
      };
      codes.set(p.id, p);
      return Response.json(p);
    }
    if (method === "GET" && u.pathname.endsWith("/promo_codes")) {
      if (u.searchParams.get("account_id") !== ownCompany) return Response.json({ data: [] });
      return Response.json({ data: [...codes.values()].reverse(), page_info: { has_next_page: false, end_cursor: null } });
    }
    const del = /\/promo_codes\/(promo_[A-Za-z0-9]+)$/.exec(u.pathname);
    if (method === "DELETE" && del && codes.has(del[1])) {
      codes.get(del[1])!.status = "archived";
      return Response.json({ ok: true });
    }
    return new Response("not found", { status: 404 });
  }) as Fetch;
  return { apiKey: "mock", ownCompany, fetchImpl, base: "https://whop.mock/api/v1", mock: true };
}
