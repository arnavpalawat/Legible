// Legible Pro: who has it, where unlocks are recorded, and the paid fix pack.
//
// A Whop user has Legible Pro when EITHER
//   1. a verified `payment.succeeded` webhook for a Legible product recorded an unlock for them that hasn't run
//      out (whop-webhook.ts), OR
//   2. Whop says they hold a valid membership to a Legible product right now:
//      GET /api/v1/users/{user_id}/access/{prod_id} with our company key, `access_level === "customer"`.
//      Docs: https://docs.whop.com/developer/guides/authentication.md#check-access and
//      https://docs.whop.com/api-reference/users/check-user-access.md (response `{has_access, access_level}`,
//      access_level one of no_access | admin | customer).
// `admin` (a team member of Momentum Labs) does NOT count: being on our team is not a purchase.
// The browser is never asked: both checks run on the server with the signed-in user's id from the session.
import type { Fetch } from "./whop.ts";

const VERSION = "2026-12-09-3"; // same API version pin as whop.ts

export interface ProConfig {
  companyId: string | undefined;   // WHOP_COMPANY_ID: only events for this company unlock anything
  productIds: string[];            // LEGIBLE_PRODUCT_IDS: the Legible products (Legible, Legible for Teams)
  apiKey: string | undefined;      // WHOP_API_KEY (else WHOP_PROMO_API_KEY): our company key, for the membership check
  apiBase: string;                 // WHOP_API_BASE (sandbox: https://sandbox-api.whop.com/api/v1)
  planId: string;                  // LEGIBLE_PLAN_ID: what the embedded checkout sells
  environment: "production" | "sandbox";
  dataOrigin: string;              // LEGIBLE_DATA_ORIGIN: where the static report JSON is served
}

// Momentum Labs' Legible products, read live on Dec 12, 2026 (GET /products?account_id=biz_fiPt4aSxJGWK7C):
// prod_gTDIOu9f9701J "Legible" (plan_HMWGCXGFB4syP, $19/mo) and prod_crfIGq6NqgXYS "Legible for Teams" (Solo, Studio,
// Team, Studio Annual).
export const DEFAULT_PRODUCTS = ["prod_gTDIOu9f9701J", "prod_crfIGq6NqgXYS"];
export const DEFAULT_PLAN = "plan_HMWGCXGFB4syP";

export function proConfigFromEnv(env: Record<string, string | undefined> = process.env): ProConfig {
  const list = (s: string | undefined) => (s ?? "").split(",").map((x) => x.trim()).filter(Boolean);
  const environment = env.WHOP_ENV === "sandbox" ? "sandbox" : "production";
  return {
    companyId: env.WHOP_COMPANY_ID || undefined,
    productIds: list(env.LEGIBLE_PRODUCT_IDS).length ? list(env.LEGIBLE_PRODUCT_IDS) : DEFAULT_PRODUCTS,
    apiKey: env.WHOP_API_KEY || env.WHOP_PROMO_API_KEY || undefined, // both are Momentum Labs company keys
    apiBase: env.WHOP_API_BASE ?? (environment === "sandbox" ? "https://sandbox-api.whop.com/api/v1" : "https://api.whop.com/api/v1"),
    planId: env.LEGIBLE_PLAN_ID || DEFAULT_PLAN,
    environment,
    dataOrigin: (env.LEGIBLE_DATA_ORIGIN || "https://legibleperi.netlify.app").replace(/\/+$/, ""),
  };
}

// ---------- where unlocks and processed webhook ids live ----------

export interface UnlockRecord {
  user_id: string; payment_id: string; product_id: string; plan_id: string | null; membership_id: string | null;
  event_id: string; until: string; // ISO time the unlock runs out
  recorded_at?: string;             // when the webhook recorded it (ISO)
}

export interface UnlockStore {
  seenEvent(id: string): Promise<boolean>;
  markEvent(id: string, info: Record<string, unknown>): Promise<void>;
  unlock(userId: string, rec: UnlockRecord): Promise<void>;
  getUnlock(userId: string): Promise<UnlockRecord | null>;
}

export function memoryStore(): UnlockStore & { events: Map<string, unknown>; unlocks: Map<string, UnlockRecord> } {
  const events = new Map<string, unknown>();
  const unlocks = new Map<string, UnlockRecord>();
  return {
    events, unlocks,
    async seenEvent(id) { return events.has(id); },
    async markEvent(id, info) { if (!events.has(id)) events.set(id, info); },
    async unlock(userId, rec) {
      const old = unlocks.get(userId);
      unlocks.set(userId, old && old.until > rec.until ? { ...rec, until: old.until } : rec);
    },
    async getUnlock(userId) { return unlocks.get(userId) ?? null; },
  };
}

// Netlify Blobs (https://docs.netlify.com/build/data-and-storage/netlify-blobs/), strongly consistent so a
// status poll right after the webhook sees the unlock. Only used when the function runs on Netlify.
type BlobStore = {
  get(key: string, o: { type: "json" }): Promise<any>;
  setJSON(key: string, v: unknown): Promise<unknown>;
};
export function blobsStore(store: BlobStore): UnlockStore {
  return {
    async seenEvent(id) { return (await store.get(`events/${id}`, { type: "json" })) != null; },
    async markEvent(id, info) { await store.setJSON(`events/${id}`, info); },
    async unlock(userId, rec) {
      const old: UnlockRecord | null = await store.get(`unlocks/${userId}`, { type: "json" });
      await store.setJSON(`unlocks/${userId}`, old && old.until > rec.until ? { ...rec, until: old.until } : rec);
    },
    async getUnlock(userId) { return (await store.get(`unlocks/${userId}`, { type: "json" })) ?? null; },
  };
}

let shared: Promise<UnlockStore> | undefined;
/** Netlify Blobs on Netlify, an in-memory store elsewhere (local dev, tests). One per process. */
export function defaultStore(env: Record<string, string | undefined> = process.env): Promise<UnlockStore> {
  shared ??= (async () => {
    const g = globalThis as any;
    if (env.NETLIFY_BLOBS_CONTEXT || env.NETLIFY === "true" || g.netlifyBlobsContext || g.Netlify) {
      try {
        const { getStore } = await import("@netlify/blobs");
        return blobsStore(getStore({ name: "legible-whop", consistency: "strong" }) as unknown as BlobStore);
      } catch (e) {
        // Unlocks then live per instance only; the live membership check still decides Legible Pro.
        console.error(`WHOPHOOK blobs unavailable, using memory: ${e instanceof Error ? e.name : "error"}`);
      }
    }
    return memoryStore();
  })();
  return shared;
}

// ---------- entitlement ----------

export type Entitlement =
  | { unlocked: true; source: "webhook"; payment_id: string; until: string }
  | { unlocked: true; source: "membership"; product_id: string }
  | { unlocked: false; reason: "no_purchase" | "check_failed" };

// Whop's membership can lag the payment webhook by a moment, so a fresh webhook unlock stands on its own for this
// long. After that the live check must not say "no Legible membership": a refund or a cancelled membership then
// ends Pro without waiting out the 35 days. If the check itself fails (Whop down, key lacks scope), the webhook's
// record still stands.
export const WEBHOOK_GRACE_MS = 15 * 60_000;

export async function entitlement(userId: string, store: UnlockStore, cfg: ProConfig, fetchImpl: Fetch = fetch,
  now = Date.now()): Promise<Entitlement> {
  const rec = await store.getUnlock(userId);
  const fresh = rec && Date.parse(rec.until) > now ? rec : null;
  const viaWebhook = (r: UnlockRecord): Entitlement => ({ unlocked: true, source: "webhook", payment_id: r.payment_id, until: r.until });
  if (fresh && now - Date.parse(fresh.recorded_at ?? "") < WEBHOOK_GRACE_MS) return viaWebhook(fresh);
  if (!cfg.apiKey) return fresh ? viaWebhook(fresh) : { unlocked: false, reason: "check_failed" };
  const m = await membership(userId, cfg, fetchImpl);
  if (fresh) return m.product || m.failed ? viaWebhook(fresh) : { unlocked: false, reason: "no_purchase" };
  if (m.product) return { unlocked: true, source: "membership", product_id: m.product };
  return { unlocked: false, reason: m.failed ? "check_failed" : "no_purchase" };
}

/** Does Whop say this user is a customer of a Legible product right now? `failed`: some check couldn't be read. */
async function membership(userId: string, cfg: ProConfig, fetchImpl: Fetch): Promise<{ product?: string; failed: boolean }> {
  let failed = false;
  for (const product of cfg.productIds) {
    try {
      const res = await fetchImpl(`${cfg.apiBase}/users/${encodeURIComponent(userId)}/access/${encodeURIComponent(product)}`, {
        headers: { Authorization: `Bearer ${cfg.apiKey}`, "Api-Version-Date": VERSION },
        signal: AbortSignal.timeout(6_000),
      });
      if (!res.ok) { failed ||= res.status !== 404; continue; }
      const body = (await res.json()) as { has_access?: boolean; access_level?: string };
      if (body.has_access === true && body.access_level === "customer") return { product, failed };
    } catch { failed = true; }
  }
  return { failed };
}

// ---------- the paid feature: a store's fix pack ----------

export const SLUG = /^[a-z0-9][a-z0-9-]{0,63}$/;

interface ReportFix {
  id: string; title: string; fix: string; detail: string; affects: string; severity: string; priority: number;
  where_label: string; evidence?: { human?: string[]; agent?: string[] }; claims?: string[]; verified?: string | null;
}

/** The fix pack: every fix for the store in priority order, plus the proven A/B fix where there is one. */
export async function buildFixPack(slug: string, cfg: Pick<ProConfig, "dataOrigin">, fetchImpl: Fetch = fetch) {
  if (!SLUG.test(slug)) throw new FixPackError(400, "bad store");
  const get = async (path: string) => {
    const res = await fetchImpl(`${cfg.dataOrigin}/data/${slug}/${path}`, { signal: AbortSignal.timeout(8_000), redirect: "error" });
    if (res.status === 404) return null;
    if (!res.ok) throw new FixPackError(502, `report data returned ${res.status}`);
    return res.json() as Promise<any>;
  };
  const report = await get("report.json");
  if (!report) throw new FixPackError(404, "no report for that store");
  const proof = await get("proof.json").catch(() => null);
  const fixes = ([...(report.fixes ?? [])] as ReportFix[]).sort((a, b) => a.priority - b.priority);
  return {
    schema: "legible.fixpack/v1",
    store: { slug, name: report.store?.name ?? slug, url: report.store?.url ?? null },
    generated_at: new Date().toISOString(),
    fixes: fixes.map((f, i) => ({
      rank: i + 1, id: f.id, title: f.title, fix: f.fix, why: f.detail, affects: f.affects, severity: f.severity,
      where: f.where_label, evidence: f.evidence ?? {}, claims: f.claims ?? [], verified: f.verified ?? null,
    })),
    proven: proof ? {
      fix_text: proof.fix_text, task: proof.prompt, model: proof.model,
      ab: { runs: proof.planned?.runs, wrong_before: proof.planned?.original, wrong_after: proof.planned?.fix,
        control: proof.planned?.control, p: proof.planned?.p_fix },
    } : null,
    how_to_apply: "Each fix is a small visible text change. Ship one through Whop App Builds with whopsite/edit.py " +
      "(dry run first), or paste the text into your page editor.",
  };
}

export class FixPackError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}
