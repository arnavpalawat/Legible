import { test } from "node:test";
import assert from "node:assert/strict";
import { biltCheckout, BiltCheckoutError } from "../src/checkout.ts";

// Fake Bilt staging: token endpoint + checkout sessions, shaped like developers.bilt.com/docs/specs/checkout-sdk.yml.
function fakeBilt(opts: { createStatus?: number; createBody?: unknown } = {}) {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetchImpl = (async (url: string | URL, init: RequestInit = {}) => {
    const u = String(url);
    calls.push({ url: u, init });
    if (u.endsWith("/token")) return Response.json({ access_token: "tok_1", expires_in: 900 });
    if (u.endsWith("/checkout-sessions") && init.method === "POST") {
      return Response.json(opts.createBody ?? { data: {
        sessionId: "f47ac10b-58cc-4372-a567-0e02b2c3d479", mode: "hosted", status: "OPEN", orderId: "x",
        amounts: { subtotalCents: 9997, currency: "USD" }, launchCode: "lc_abc", launchCodeExpiresAt: "2026-12-12T02:05:00Z", expiresAt: "2026-12-12T02:30:00Z",
      } }, { status: opts.createStatus ?? 200 });
    }
    if (u.includes("/checkout-sessions/")) return Response.json({ data: { sessionId: "s1", mode: "hosted", status: "COMPLETED", orderId: "x", checkoutPaymentId: "pay_1", amounts: {}, expiresAt: "" } });
    return new Response("not found", { status: 404 });
  }) as typeof fetch;
  return { calls, fetchImpl };
}
const items = [{ id: "pan", name: "10-inch nonstick skillet", price_cents: 3499 }, { id: "glasses", name: "Glasses (8)", price_cents: 2999 }];

test("creates a hosted session with our line items and builds the checkout URL", async () => {
  const { calls, fetchImpl } = fakeBilt();
  const co = biltCheckout({ clientId: "partner-bilt-hackathon", clientSecret: "s3cret", merchant: "Shop", items, fetchImpl });
  const s = await co.createSession([{ item: items[0], quantity: 2 }, { item: items[1], quantity: 1 }], "member 42!");

  assert.equal(s.checkoutUrl, "https://staging.biltrewards.com/checkout/f47ac10b-58cc-4372-a567-0e02b2c3d479#launchCode=lc_abc");
  assert.equal(s.mock, false);

  const tokenBody = new URLSearchParams(String(calls[0].init.body));
  assert.equal(tokenBody.get("grant_type"), "client_credentials");
  assert.equal(tokenBody.get("client_id"), "partner-bilt-hackathon");
  assert.equal(tokenBody.get("scope"), null, "scope is bound by Bilt, never sent");

  const create = calls[1];
  assert.equal(create.url, "https://staging.partnerapi.biltrewards.com/partner/checkout/v1/checkout-sessions");
  const headers = create.init.headers as Record<string, string>;
  assert.equal(headers.Authorization, "Bearer tok_1");
  assert.match(headers["Idempotency-Key"], /^[0-9a-f-]{36}$/);
  const body = JSON.parse(String(create.init.body));
  assert.equal(body.integratorCustomerId, "member_42_");
  assert.match(body.orderId, /^legible-/);
  assert.deepEqual(body.lineItems[0], { integratorSkuId: "pan", title: "10-inch nonstick skillet", lineItemType: "PRODUCT",
    quantity: 2, unitPriceCents: 3499, amountCents: 6998, currency: "USD" });
});

test("reuses the token, reads status, and maps COMPLETED to paid", async () => {
  const { calls, fetchImpl } = fakeBilt();
  const co = biltCheckout({ clientId: "c", clientSecret: "s", merchant: "Shop", items, fetchImpl });
  await co.createSession([{ item: items[0], quantity: 1 }], "m");
  const st = await co.status("s1");
  assert.deepEqual(st, { sessionId: "s1", status: "COMPLETED", paid: true, checkoutPaymentId: "pay_1" });
  assert.equal(calls.filter((c) => c.url.endsWith("/token")).length, 1);
});

test("Bilt errors surface with their code", async () => {
  const { fetchImpl } = fakeBilt({ createStatus: 404, createBody: { error: { code: "CUSTOMER_NOT_FOUND", message: "Unknown integratorCustomerId" } } });
  const co = biltCheckout({ clientId: "c", clientSecret: "s", merchant: "Shop", items, fetchImpl });
  await assert.rejects(co.createSession([{ item: items[0], quantity: 1 }], "m"),
    (e: unknown) => e instanceof BiltCheckoutError && e.code === "CUSTOMER_NOT_FOUND" && e.status === 404);
});

test("an order key reuses the idempotency key and orderId, so a re-post gets a fresh launch code for the same session", async () => {
  const { calls, fetchImpl } = fakeBilt();
  const co = biltCheckout({ clientId: "c", clientSecret: "s", merchant: "Shop", items, fetchImpl });
  const order = { idempotencyKey: "11111111-1111-4111-8111-111111111111", orderId: "legible-fixed" };
  const s = await co.createSession([{ item: items[0], quantity: 1 }], "m", order);
  await co.createSession([{ item: items[0], quantity: 1 }], "m", order);
  const posts = calls.filter((c) => c.init.method === "POST" && c.url.endsWith("/checkout-sessions"));
  assert.deepEqual(posts.map((p) => (p.init.headers as Record<string, string>)["Idempotency-Key"]), [order.idempotencyKey, order.idempotencyKey]);
  assert.deepEqual(posts.map((p) => JSON.parse(String(p.init.body)).orderId), ["legible-fixed", "legible-fixed"]);
  assert.equal(s.launchCodeExpiresAt, "2026-12-12T02:05:00Z");
});
