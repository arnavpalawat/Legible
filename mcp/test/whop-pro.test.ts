import { test } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { entitlement, memoryStore, proConfigFromEnv, WEBHOOK_GRACE_MS, type ProConfig } from "../src/legible-pro.ts";
import { handleWhopApi } from "../src/whop-api.ts";
import { seal, SESSION_COOKIE, type AuthConfig } from "../src/whop-auth.ts";

const API_KEY = "whop_company_key_never_shown";
const WEBHOOK_SECRET = "ws_pro_test_secret_never_shown_000000000000";
const AUTH: AuthConfig = {
  clientId: "app_test", clientSecret: "oauth_client_secret_never_shown", redirectUri: undefined,
  sessionSecret: "session-secret-for-tests-0123456789abcdef", oauthBase: "https://whop.test/oauth",
};
const PRO: ProConfig = {
  companyId: "biz_ours", productIds: ["prod_legible", "prod_teams"], apiKey: API_KEY, apiBase: "https://api.whop.test/api/v1",
  planId: "plan_legible", environment: "production", dataOrigin: "https://site.test",
};
const SECRETS = [API_KEY, WEBHOOK_SECRET, AUTH.clientSecret!, AUTH.sessionSecret!];

// Fake Whop access API + static report data. access: user -> product -> access_level
function fakeFetch(access: Record<string, Record<string, string>> = {}, { fail = false } = {}) {
  const calls: { url: string; auth?: string }[] = [];
  const f = (async (url: string | URL, init: RequestInit = {}) => {
    const u = new URL(String(url));
    calls.push({ url: u.href, auth: (init.headers as Record<string, string> | undefined)?.Authorization });
    const m = u.pathname.match(/^\/api\/v1\/users\/([^/]+)\/access\/([^/]+)$/);
    if (m) {
      if (fail) return new Response("boom", { status: 500 });
      const level = access[decodeURIComponent(m[1])]?.[decodeURIComponent(m[2])] ?? "no_access";
      return Response.json({ has_access: level !== "no_access", access_level: level });
    }
    if (u.href === "https://site.test/data/designforge-pro/report.json") {
      return Response.json({ store: { name: "DesignForge", url: "https://designforge-pro.whop.site/" }, fixes: [
        { id: "b", title: "Second", fix: "Do B", detail: "why B", affects: "Both", severity: "warning", priority: 2, where_label: "Plans" },
        { id: "a", title: "First", fix: "Do A", detail: "why A", affects: "AI shoppers", severity: "critical", priority: 1, where_label: "Hero" },
      ] });
    }
    if (u.href === "https://site.test/data/designforge-pro/proof.json") {
      return Response.json({ fix_text: "Includes 3 team seats.", prompt: "p", model: "m", planned: { runs: 45, original: 8, fix: 0, control: 9, p_fix: 0.0056 } });
    }
    return new Response("nf", { status: 404 });
  }) as typeof fetch;
  return { f, calls };
}

let n = 0;
const uid = () => `user_t${Date.now()}${n++}`; // unique per test: whop-api caches entitlements per user
const sessionCookie = (sub: string) =>
  `${SESSION_COOKIE}=${seal(AUTH.sessionSecret!, "session", { sub, name: "T", username: "t", exp: Math.floor(Date.now() / 1000) + 600 })}`;
const get = (path: string, cookie?: string) => new Request(`https://legible.test${path}`, { headers: cookie ? { cookie } : {} });

test("membership check: only `customer` on a Legible product counts; admin and no_access don't", async () => {
  const store = memoryStore();
  const { f, calls } = fakeFetch({
    user_cust: { prod_teams: "customer" }, user_admin: { prod_legible: "admin", prod_teams: "admin" },
  });
  assert.deepEqual(await entitlement("user_cust", store, PRO, f), { unlocked: true, source: "membership", product_id: "prod_teams" });
  assert.deepEqual(await entitlement("user_admin", store, PRO, f), { unlocked: false, reason: "no_purchase" });
  assert.deepEqual(await entitlement("user_none", store, PRO, f), { unlocked: false, reason: "no_purchase" });
  assert.ok(calls.every((c) => c.auth === `Bearer ${API_KEY}`), "server key, server side");
  assert.ok(calls.some((c) => c.url === "https://api.whop.test/api/v1/users/user_cust/access/prod_legible"));
  // Whop down → locked, and says so
  assert.deepEqual(await entitlement("user_cust", store, PRO, fakeFetch({}, { fail: true }).f), { unlocked: false, reason: "check_failed" });
  // no key → locked unless a webhook recorded an unlock
  assert.deepEqual(await entitlement("user_cust", store, { ...PRO, apiKey: undefined }, f), { unlocked: false, reason: "check_failed" });
});

test("a webhook unlock stands alone briefly, then a refund/cancel (Whop: no membership) ends it; a failed check doesn't", async () => {
  const store = memoryStore();
  const base = { user_id: "user_w", payment_id: "pay_9", product_id: "prod_legible", plan_id: null, membership_id: null, event_id: "msg_9",
    until: new Date(Date.now() + 30 * 86_400_000).toISOString() };
  const ago = (ms: number) => new Date(Date.now() - ms).toISOString();

  await store.unlock("user_w", { ...base, recorded_at: ago(60_000) }); // a minute old: Whop's membership may lag
  const none = fakeFetch();
  const e = await entitlement("user_w", store, PRO, none.f);
  assert.equal(e.unlocked && e.source, "webhook");
  assert.equal(none.calls.length, 0, "no Whop call needed inside the grace window");

  store.unlocks.set("user_w", { ...base, recorded_at: ago(WEBHOOK_GRACE_MS + 1) });
  assert.deepEqual(await entitlement("user_w", store, PRO, none.f), { unlocked: false, reason: "no_purchase" }, "refunded / cancelled");
  const cust = await entitlement("user_w", store, PRO, fakeFetch({ user_w: { prod_legible: "customer" } }).f);
  assert.equal(cust.unlocked && cust.source, "webhook", "still a customer: the webhook unlock stands");
  const down = await entitlement("user_w", store, PRO, fakeFetch({}, { fail: true }).f);
  assert.equal(down.unlocked && down.source, "webhook", "Whop unreachable: trust the verified webhook");
  const nokey = await entitlement("user_w", store, { ...PRO, apiKey: undefined }, none.f);
  assert.equal(nokey.unlocked && nokey.source, "webhook");

  store.unlocks.set("user_w", { ...base, recorded_at: ago(60_000), until: ago(1000) });
  assert.deepEqual(await entitlement("user_w", store, PRO, none.f), { unlocked: false, reason: "no_purchase" }, "ran out");
});

test("session: signed out, then signed in without Pro; the browser can't claim Pro", async () => {
  const store = memoryStore();
  const { f } = fakeFetch();
  const deps = { auth: AUTH, pro: PRO, store, fetchImpl: f, webhookSecret: WEBHOOK_SECRET, log: () => {} };
  assert.deepEqual(await (await handleWhopApi(get("/api/whop/session"), deps)).json(), { signed_in: false, sign_in: true });
  const me = uid();
  const body = await (await handleWhopApi(get("/api/whop/session", sessionCookie(me)), deps)).json();
  assert.equal(body.signed_in, true);
  assert.equal(body.user.id, me);
  assert.equal(body.pro.unlocked, false);
  // a forged / tampered cookie is just "signed out"
  const forged = `${SESSION_COOKIE}=${seal("some-other-secret-0123456789abcdef0123", "session", { sub: me, exp: 9e9 })}`;
  assert.equal((await (await handleWhopApi(get("/api/whop/session", forged), deps)).json()).signed_in, false);
  // query strings and headers can't turn Pro on
  const sneaky = new Request(`https://legible.test/api/whop/session?unlocked=1&pro=true`, { headers: { cookie: sessionCookie(me), "x-whop-user-id": "user_cust" } });
  assert.equal((await (await handleWhopApi(sneaky, deps)).json()).pro.unlocked, false);
});

test("fix pack: 401 signed out, 402 without Pro, the ranked pack with Pro; bad slugs refused", async () => {
  const store = memoryStore();
  const paid = uid(), unpaid = uid();
  const { f } = fakeFetch({ [paid]: { prod_legible: "customer" } });
  const deps = { auth: AUTH, pro: PRO, store, fetchImpl: f, webhookSecret: WEBHOOK_SECRET, log: () => {} };
  assert.equal((await handleWhopApi(get("/api/whop/pro/fixpack?store=designforge-pro"), deps)).status, 401);
  assert.equal((await handleWhopApi(get("/api/whop/pro/fixpack?store=designforge-pro", sessionCookie(unpaid)), deps)).status, 402);
  const res = await handleWhopApi(get("/api/whop/pro/fixpack?store=designforge-pro", sessionCookie(paid)), deps);
  assert.equal(res.status, 200);
  assert.match(res.headers.get("content-disposition")!, /legible-fixpack-designforge-pro\.json/);
  const pack = await res.json();
  assert.deepEqual(pack.fixes.map((x: any) => [x.rank, x.id]), [[1, "a"], [2, "b"]]);
  assert.equal(pack.proven.ab.wrong_after, 0);
  for (const bad of ["../etc", "https://evil", "A", "x/../y", ""]) {
    assert.equal((await handleWhopApi(get(`/api/whop/pro/fixpack?store=${encodeURIComponent(bad)}`, sessionCookie(paid)), deps)).status, 400, bad);
  }
  assert.equal((await handleWhopApi(get("/api/whop/pro/fixpack?store=no-such-store", sessionCookie(paid)), deps)).status, 404);
});

test("end to end: signed in and locked → signed payment.succeeded → the next status poll is unlocked", async () => {
  const store = memoryStore();
  const { f } = fakeFetch(); // Whop's membership check says no: only the webhook can unlock here
  const logs: string[] = [];
  const deps = { auth: AUTH, pro: PRO, store, fetchImpl: f, webhookSecret: WEBHOOK_SECRET, log: (l: Record<string, unknown>) => logs.push(JSON.stringify(l)) };
  const me = uid();
  const poll = async () => (await (await handleWhopApi(get("/api/whop/session", sessionCookie(me)), deps)).json()).pro;
  assert.equal((await poll()).unlocked, false);

  const body = JSON.stringify({ id: "msg_e2e", type: "payment.succeeded", api_version: "v1", account_id: "biz_ours",
    data: { id: "pay_e2e", status: "paid", substatus: "succeeded", paid_at: new Date().toISOString(), product_id: "prod_legible", user: { id: me } } });
  const ts = Math.floor(Date.now() / 1000);
  const sig = "v1," + createHmac("sha256", Buffer.from(WEBHOOK_SECRET)).update(`msg_e2e.${ts}.${body}`).digest("base64");
  const hook = await handleWhopApi(new Request("https://legible.test/api/whop/webhook", {
    method: "POST", body, headers: { "webhook-id": "msg_e2e", "webhook-timestamp": String(ts), "webhook-signature": sig },
  }), deps);
  assert.equal(hook.status, 200);

  const after = await poll();
  assert.deepEqual([after.unlocked, after.source, after.payment_id], [true, "webhook", "pay_e2e"]);
  assert.equal((await handleWhopApi(get("/api/whop/pro/fixpack?store=designforge-pro", sessionCookie(me)), deps)).status, 200);
  assert.ok(!logs.join("\n").includes(WEBHOOK_SECRET));
});

test("config tells the web app what to sell and whether sign-in is on; no secret in any API response", async () => {
  const { f } = fakeFetch();
  const deps = { auth: AUTH, pro: PRO, store: memoryStore(), fetchImpl: f, webhookSecret: WEBHOOK_SECRET, log: () => {} };
  const cfg = await (await handleWhopApi(get("/api/whop/config"), deps)).json();
  assert.deepEqual(cfg, { sign_in: true, environment: "production", plan_id: "plan_legible", checkout_url: "https://whop.com/checkout/plan_legible" });
  const texts: string[] = [];
  for (const path of ["/api/whop/config", "/api/whop/session", "/api/whop/login", "/api/whop/nope", "/api/whop/pro/fixpack?store=designforge-pro"]) {
    const r = await handleWhopApi(get(path, sessionCookie(uid())), deps);
    texts.push(await r.text(), JSON.stringify([...r.headers]));
  }
  const all = texts.join("\n");
  for (const s of SECRETS) assert.ok(!all.includes(s), "secret leaked");
  assert.ok(!all.includes("access-control-allow-origin"), "no CORS");
});

test("env: defaults to Momentum Labs' Legible products and plan; sandbox switches the API base", () => {
  const c = proConfigFromEnv({ WHOP_COMPANY_ID: "biz_fiPt4aSxJGWK7C" });
  assert.deepEqual(c.productIds, ["prod_gTDIOu9f9701J", "prod_crfIGq6NqgXYS"]);
  assert.equal(c.planId, "plan_HMWGCXGFB4syP");
  assert.equal(c.apiBase, "https://api.whop.com/api/v1");
  assert.equal(proConfigFromEnv({ WHOP_ENV: "sandbox" }).apiBase, "https://sandbox-api.whop.com/api/v1");
  assert.deepEqual(proConfigFromEnv({ LEGIBLE_PRODUCT_IDS: "prod_a, prod_b" }).productIds, ["prod_a", "prod_b"]);
});
