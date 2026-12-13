// POST /api/whop/webhook: Whop's `payment.succeeded` unlocks Legible Pro for the buyer.
//
// Docs (fetched Dec 12, 2026):
//   https://docs.whop.com/developer/guides/webhooks.md: Standard Webhooks. Whop signs
//     `{webhook-id}.{webhook-timestamp}.{raw body}` with HMAC-SHA256, keyed with the UTF-8 bytes of the WHOLE
//     `ws_...` secret (prefix included, not base64-decoded). `webhook-signature` is `v1,<base64>` (space-separated
//     when there are several). Reject timestamps more than 5 minutes off. Delivery is at least once and each retry
//     carries the same `webhook-id`: store it and ignore duplicates. Answer 2xx within 5 s.
//   https://docs.whop.com/api-reference/payments/payment-succeeded.md: the envelope is
//     `{id, type, api_version, timestamp, account_id (company_id on pins before 2026-08-14), data: Payment}`;
//     Payment carries `user.id`, `product_id`, `variant_id`, `membership_id`, `status`, `substatus`, `paid_at`,
//     `line_items[].product_id`.
//
// What is trusted: only a body whose signature verifies with WHOP_WEBHOOK_SECRET. Even then the event must be
// for OUR company (WHOP_COMPANY_ID) and one of the Legible products, and the payment must be paid. The buyer is
// `data.user.id` as Whop reports it: checkout metadata is set by the browser, so it is never used to pick who
// gets unlocked.
import { createHmac, timingSafeEqual } from "node:crypto";
import type { UnlockStore, ProConfig } from "./legible-pro.ts";

export const TOLERANCE_SECONDS = 5 * 60;
const MAX_BODY_BYTES = 512 * 1024;
// An unlock lasts one monthly period plus a few days of grace; each renewal's payment.succeeded extends it.
// Annual plans also stay unlocked through the live membership check (legible-pro.ts).
export const UNLOCK_DAYS = 35;

export type VerifyResult = { ok: true } | { ok: false; reason: "missing" | "stale" | "bad_signature" };

/** Standard Webhooks check, as Whop documents it. `nowSec` is injectable for tests. */
export function verifyWhopSignature(
  secret: string,
  headers: { id: string | null; timestamp: string | null; signature: string | null },
  rawBody: string,
  nowSec = Math.floor(Date.now() / 1000),
): VerifyResult {
  const { id, timestamp, signature } = headers;
  if (!secret || !id || !timestamp || !signature) return { ok: false, reason: "missing" };
  if (!/^\d{1,12}$/.test(timestamp)) return { ok: false, reason: "stale" };
  if (Math.abs(nowSec - Number(timestamp)) > TOLERANCE_SECONDS) return { ok: false, reason: "stale" };
  const expected = createHmac("sha256", Buffer.from(secret, "utf8")).update(`${id}.${timestamp}.${rawBody}`).digest();
  for (const part of signature.split(" ")) {
    const [version, b64] = part.split(",", 2);
    if (version !== "v1" || !b64) continue;
    const given = Buffer.from(b64, "base64");
    if (given.length === expected.length && timingSafeEqual(given, expected)) return { ok: true };
  }
  return { ok: false, reason: "bad_signature" };
}

interface PaymentData {
  id?: string; status?: string; substatus?: string; paid_at?: string | null; product_id?: string | null;
  variant_id?: string | null; membership_id?: string | null; user?: { id?: string } | null;
  line_items?: { product_id?: string | null; variant_id?: string | null }[] | null;
}
interface Envelope { id?: string; type?: string; account_id?: string | null; company_id?: string | null; data?: PaymentData }

export interface WebhookDeps {
  secret: string | undefined;
  store: UnlockStore;
  config: Pick<ProConfig, "companyId" | "productIds">;
  log?: (line: Record<string, unknown>) => void;
  nowSec?: () => number;
  onUnlock?: (userId: string) => void;
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

export async function handleWhopWebhook(req: Request, deps: WebhookDeps): Promise<Response> {
  const log = deps.log ?? ((l) => console.log(`WHOPHOOK ${JSON.stringify(l)}`));
  if (req.method !== "POST") return json(405, { error: "POST only" });
  if (!deps.secret) return json(503, { error: "webhook not configured" });
  const declared = Number(req.headers.get("content-length") ?? 0);
  if (declared > MAX_BODY_BYTES) return json(413, { error: "too large" });
  const raw = await req.text(); // the raw bytes are what was signed: never parse before verifying
  if (raw.length > MAX_BODY_BYTES) return json(413, { error: "too large" });

  const id = req.headers.get("webhook-id");
  const check = verifyWhopSignature(deps.secret, {
    id, timestamp: req.headers.get("webhook-timestamp"), signature: req.headers.get("webhook-signature"),
  }, raw, deps.nowSec?.());
  if (!check.ok) {
    log({ event: "rejected", reason: check.reason });
    return json(401, { error: "invalid signature" });
  }
  const eventId = id!;
  if (!/^[A-Za-z0-9_.-]{1,128}$/.test(eventId)) return json(400, { error: "bad webhook-id" });

  let ev: Envelope;
  try { ev = JSON.parse(raw); } catch { return json(400, { error: "bad json" }); }

  // Idempotency: the same webhook-id is a retry of the same event. The unlock itself is a keyed upsert, so a
  // race between two deliveries of one event writes the same record twice and nothing worse.
  if (await deps.store.seenEvent(eventId)) {
    log({ event: "duplicate", id: eventId, type: ev.type });
    return json(200, { ok: true, duplicate: true });
  }

  const result = ev.type === "payment.succeeded" ? await unlockFromPayment(ev, eventId, deps) : { ignored: `type ${ev.type}` };
  await deps.store.markEvent(eventId, { type: String(ev.type ?? ""), at: new Date().toISOString(), ...result });
  log({ event: "processed", id: eventId, type: ev.type, ...result });
  return json(200, { ok: true, ...result });
}

async function unlockFromPayment(ev: Envelope, eventId: string, deps: WebhookDeps) {
  const { companyId, productIds } = deps.config;
  const account = ev.account_id ?? ev.company_id ?? null;
  if (!companyId || account !== companyId) return { ignored: "not our company" };
  const p = ev.data ?? {};
  if (p.status !== "paid" || (p.substatus && p.substatus !== "succeeded")) return { ignored: "not paid" };
  const products = new Set([p.product_id, ...(p.line_items ?? []).map((l) => l.product_id)].filter(Boolean) as string[]);
  const product = [...products].find((x) => productIds.includes(x));
  if (!product) return { ignored: "not a Legible product" };
  const userId = p.user?.id;
  if (!userId || !/^user_[A-Za-z0-9]{1,64}$/.test(userId)) return { ignored: "no buyer" };
  const paidMs = Date.parse(p.paid_at ?? "") || Date.now();
  const until = new Date(Math.min(paidMs, Date.now()) + UNLOCK_DAYS * 86_400_000).toISOString();
  await deps.store.unlock(userId, {
    user_id: userId, payment_id: String(p.id ?? ""), product_id: product, plan_id: p.variant_id ?? null,
    membership_id: p.membership_id ?? null, event_id: eventId, until, recorded_at: new Date().toISOString(),
  });
  deps.onUnlock?.(userId);
  return { unlocked: userId, payment: String(p.id ?? "") };
}
