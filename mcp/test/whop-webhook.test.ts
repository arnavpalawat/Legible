import { test } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { verifyWhopSignature, handleWhopWebhook, TOLERANCE_SECONDS } from "../src/whop-webhook.ts";
import { memoryStore } from "../src/legible-pro.ts";

const SECRET = "ws_test_secret_never_logged_0123456789abcdef0123456789abcdef";
const COMPANY = "biz_ours";
const PRODUCT = "prod_legible";
const config = { companyId: COMPANY, productIds: [PRODUCT, "prod_teams"] };

const sign = (secret: string, id: string, ts: number, body: string) =>
  "v1," + createHmac("sha256", Buffer.from(secret, "utf8")).update(`${id}.${ts}.${body}`).digest("base64");

function payment(over: Record<string, unknown> = {}, env: Record<string, unknown> = {}) {
  return {
    id: "msg_1", type: "payment.succeeded", api_version: "v1", timestamp: new Date().toISOString(), account_id: COMPANY,
    data: {
      id: "pay_1", status: "paid", substatus: "succeeded", paid_at: new Date().toISOString(), product_id: PRODUCT,
      variant_id: "plan_x", membership_id: "mem_1", user: { id: "user_buyer1", name: "B" },
      customer_email: "buyer@example.com", metadata: { whop_user_id: "user_someoneelse" }, line_items: [], ...over,
    },
    ...env,
  };
}

function request(body: string, { id = "msg_1", ts = Math.floor(Date.now() / 1000), secret = SECRET, sig }: {
  id?: string; ts?: number; secret?: string; sig?: string;
} = {}) {
  return new Request("https://legible.test/api/whop/webhook", {
    method: "POST", body,
    headers: { "content-type": "application/json", "webhook-id": id, "webhook-timestamp": String(ts), "webhook-signature": sig ?? sign(secret, id, ts, body) },
  });
}

function deps(store = memoryStore()) {
  const logs: string[] = [];
  return { store, logs, d: { secret: SECRET, store, config, log: (l: Record<string, unknown>) => logs.push(JSON.stringify(l)) } };
}

test("the signature example from Whop's webhook guide verifies", () => {
  // https://docs.whop.com/developer/guides/webhooks.md#verify-without-an-sdk
  const r = verifyWhopSignature(
    "ws_0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    { id: "msg_bQPHmO2eBnHYtWWuxAN9K3Xd", timestamp: "1786381404", signature: "v1,046B11XXOpx7zrQSTM+XYW8FwYZ+NqHCuvMDAF5Wr/A=" },
    '{"id":"msg_bQPHmO2eBnHYtWWuxAN9K3Xd","type":"payment.succeeded","api_version":"v1"}',
    1786381404,
  );
  assert.deepEqual(r, { ok: true });
});

test("signature: wrong secret, altered body, missing headers and old or future timestamps are rejected", () => {
  const now = 1_800_000_000, body = '{"a":1}';
  const ok = sign(SECRET, "msg_x", now, body);
  assert.deepEqual(verifyWhopSignature(SECRET, { id: "msg_x", timestamp: String(now), signature: ok }, body, now), { ok: true });
  assert.equal(verifyWhopSignature("ws_other", { id: "msg_x", timestamp: String(now), signature: ok }, body, now).ok, false);
  assert.equal(verifyWhopSignature(SECRET, { id: "msg_x", timestamp: String(now), signature: ok }, '{"a":2}', now).ok, false);
  assert.equal(verifyWhopSignature(SECRET, { id: "msg_y", timestamp: String(now), signature: ok }, body, now).ok, false);
  assert.deepEqual(verifyWhopSignature(SECRET, { id: null, timestamp: String(now), signature: ok }, body, now), { ok: false, reason: "missing" });
  const old = now - TOLERANCE_SECONDS - 1;
  assert.deepEqual(verifyWhopSignature(SECRET, { id: "msg_x", timestamp: String(old), signature: sign(SECRET, "msg_x", old, body) }, body, now),
    { ok: false, reason: "stale" });
  const future = now + TOLERANCE_SECONDS + 1;
  assert.equal(verifyWhopSignature(SECRET, { id: "msg_x", timestamp: String(future), signature: sign(SECRET, "msg_x", future, body) }, body, now).ok, false);
  // several signatures: any valid v1 one is enough; other versions are ignored
  assert.equal(verifyWhopSignature(SECRET, { id: "msg_x", timestamp: String(now), signature: `v1,AAAA v2,zzz ${ok}` }, body, now).ok, true);
  assert.equal(verifyWhopSignature(SECRET, { id: "msg_x", timestamp: String(now), signature: ok.replace("v1,", "v2,") }, body, now).ok, false);
  // a base64-decoded key (what generic Standard Webhooks libraries do) must NOT verify: Whop keys with the raw ws_ string
  const decodedKeySig = "v1," + createHmac("sha256", Buffer.from(SECRET, "base64")).update(`msg_x.${now}.${body}`).digest("base64");
  assert.equal(verifyWhopSignature(SECRET, { id: "msg_x", timestamp: String(now), signature: decodedKeySig }, body, now).ok, false);
});

test("a verified payment.succeeded for our Legible product unlocks the buyer Whop names, not the metadata user", async () => {
  const { store, d } = deps();
  const res = await handleWhopWebhook(request(JSON.stringify(payment())), d);
  assert.equal(res.status, 200);
  assert.deepEqual(await res.json(), { ok: true, unlocked: "user_buyer1", payment: "pay_1" });
  const rec = await store.getUnlock("user_buyer1");
  assert.equal(rec?.payment_id, "pay_1");
  assert.ok(Date.parse(rec!.until) > Date.now() + 30 * 86_400_000);
  assert.equal(await store.getUnlock("user_someoneelse"), null);
});

test("idempotent by webhook-id: a retried delivery is acknowledged and changes nothing", async () => {
  const { store, d } = deps();
  const body = JSON.stringify(payment());
  assert.equal((await handleWhopWebhook(request(body), d)).status, 200);
  const before = JSON.stringify([...store.unlocks]);
  const again = await handleWhopWebhook(request(body), d);
  assert.equal(again.status, 200);
  assert.deepEqual(await again.json(), { ok: true, duplicate: true });
  assert.equal(JSON.stringify([...store.unlocks]), before);
  assert.equal(store.events.size, 1);
});

test("forged, replayed-late and unsigned deliveries unlock nothing", async () => {
  const { store, d } = deps();
  const body = JSON.stringify(payment());
  assert.equal((await handleWhopWebhook(request(body, { secret: "ws_attacker" }), d)).status, 401);
  assert.equal((await handleWhopWebhook(request(body, { ts: Math.floor(Date.now() / 1000) - 3600 }), d)).status, 401);
  assert.equal((await handleWhopWebhook(request(body, { sig: "v1," }), d)).status, 401);
  // a valid signature over a different body can't be reused with an edited body
  const good = request(body);
  const tampered = new Request(good.url, { method: "POST", headers: good.headers, body: body.replace("user_buyer1", "user_attacker") });
  assert.equal((await handleWhopWebhook(tampered, d)).status, 401);
  assert.equal(store.unlocks.size, 0);
  assert.equal(store.events.size, 0);
});

test("other companies, other products, unpaid payments and other event types unlock nothing", async () => {
  const { store, d } = deps();
  const cases = [
    payment({}, { account_id: "biz_someone_else" }),
    payment({ product_id: "prod_other" }),
    payment({ status: "open", substatus: "pending" }),
    payment({ user: null }),
    { ...payment(), type: "payment.failed" },
  ];
  for (const [i, ev] of cases.entries()) {
    const res = await handleWhopWebhook(request(JSON.stringify(ev), { id: `msg_case${i}` }), d);
    assert.equal(res.status, 200, `case ${i} is acknowledged so Whop doesn't retry`);
    assert.ok((await res.json()).ignored, `case ${i} ignored`);
  }
  assert.equal(store.unlocks.size, 0);
});

test("older pins: company_id in the envelope, product in line_items", async () => {
  const { store, d } = deps();
  const ev = payment({ product_id: null, line_items: [{ product_id: "prod_teams", variant_id: "plan_t" }] }, { account_id: undefined, company_id: COMPANY });
  assert.equal((await handleWhopWebhook(request(JSON.stringify(ev)), d)).status, 200);
  assert.equal((await store.getUnlock("user_buyer1"))?.product_id, "prod_teams");
});

test("not configured → 503; GET → 405; the secret and the buyer's email never reach the response or the log", async () => {
  const { d, logs } = deps();
  assert.equal((await handleWhopWebhook(request("{}"), { ...d, secret: undefined })).status, 503);
  assert.equal((await handleWhopWebhook(new Request("https://legible.test/api/whop/webhook"), d)).status, 405);
  const bodies: string[] = [];
  for (const r of [request(JSON.stringify(payment())), request("{}", { secret: "ws_bad", id: "msg_2" })]) {
    bodies.push(await (await handleWhopWebhook(r, d)).text());
  }
  const all = bodies.join("\n") + logs.join("\n");
  assert.ok(!all.includes(SECRET) && !all.includes("ws_test"), "no secret");
  assert.ok(!all.includes("buyer@example.com"), "no email");
});
