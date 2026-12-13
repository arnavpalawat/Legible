// The public pay page (/pay/<store>/<plan_id>): Whop or Pay with Bilt (staging) for people, with no agent. It reuses
// the store MCP tools, so the kill switch, caps and points rules hold; and, being public, it caps points, rate-limits
// per IP, never writes to the store (points come off the Bilt amount), and never pays.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { handle } from "../src/handler.ts";
import { createWhop } from "../src/whop.ts";
import { biltCheckout } from "../../assistant/src/checkout.ts";
import { createBiltStoreCheckout } from "../src/bilt-store-checkout.ts";
import { mockPromoBackend, setPromoBackend } from "../src/whop-promo.ts";
import { LIMITS, PAY_CSP, resetPayLimits } from "../src/pay-page.ts";

const SECRET = "bilt-client-secret-never-shown";
const variant = (id: string, account: string) => ({
  id, title: "Monthly", description: null, formatted_price: "$10.00 / month", billing_type: "renewal",
  billing_period: 30, trial_period_days: null, expiration_days: null, visibility: "visible",
  purchase_url: `https://whop.com/checkout/${id}`, account: { id: account }, product: { id: "prod_1", title: "Course" },
  initial_price_due: { currency: "usd", amount: "10.00", decimals: 2 },
});
const routes: Record<string, unknown> = {
  "/companies/acme": { id: "biz_acme", title: "Acme", route: "acme", description: "We teach things." },
  "/companies/other": { id: "biz_other", title: "Other", route: "other", description: null },
  "/products?account_id=biz_acme": { data: [{ id: "prod_1", title: "Course", route: "c", headline: null, description: "Video",
    member_count: 0, average_review_rating: 0, published_reviews_count: 0, default_variant: { id: "plan_1" } }] },
  "/products?account_id=biz_other": { data: [{ id: "prod_9", title: "X", route: "x", headline: null, description: null,
    member_count: 0, average_review_rating: 0, published_reviews_count: 0, default_variant: { id: "plan_9" } }] },
  "/variants/plan_1": variant("plan_1", "biz_acme"),
  "/variants/plan_9": variant("plan_9", "biz_other"),
};
const whop = createWhop((async (input: string | URL) => {
  const u = new URL(String(input));
  const q = [...u.searchParams].filter(([k]) => !["first", "order"].includes(k)).map(([k, v]) => `${k}=${v}`).join("&");
  const key = u.pathname.replace("/api/v1", "") + (q ? `?${q}` : "");
  return key in routes ? Response.json(routes[key]) : new Response("not found", { status: 404 });
}) as typeof fetch, undefined);

function fakeBilt(o: { fail?: boolean; status?: string } = {}) {
  const posts: any[] = [];
  const provider = biltCheckout({
    clientId: "partner-bilt-hackathon", clientSecret: SECRET, merchant: "Bilt staging", items: [],
    fetchImpl: (async (url: string | URL, init: RequestInit = {}) => {
      const u = String(url);
      if (u.endsWith("/token")) return Response.json({ access_token: "tok_never_shown", expires_in: 900 });
      if (u.endsWith("/checkout-sessions") && init.method === "POST") {
        if (o.fail) return Response.json({ error: { code: "BOOM", message: "no" } }, { status: 500 });
        posts.push(JSON.parse(String(init.body)));
        return Response.json({ data: { sessionId: "sess_1", status: "OPEN", launchCode: "lc_secret_code", expiresAt: "2099-01-01T00:00:00Z" } });
      }
      if (u.includes("/checkout-sessions/sess_1")) return Response.json({ data: { sessionId: "sess_1", status: o.status ?? "OPEN" } });
      return new Response("not found", { status: 404 });
    }) as typeof fetch,
  });
  return { posts, provider };
}

const NOW = Date.parse("2026-12-12T12:00:00Z");
let promo = mockPromoBackend("biz_acme");
beforeEach(() => {
  resetPayLimits();
  promo = mockPromoBackend("biz_acme");
  setPromoBackend(promo);
  process.env.WHOP_PROMO_STORES = "acme";
});

function site(o: { stores?: string[]; fail?: boolean; status?: string } = {}) {
  const b = fakeBilt(o);
  const bilt = createBiltStoreCheckout({ stores: new Set(o.stores ?? ["acme"]), provider: b.provider, secret: SECRET, now: () => NOW });
  const go = (path: string, init: RequestInit & { ip?: string } = {}) => {
    const headers = new Headers(init.headers);
    headers.set("x-nf-client-connection-ip", init.ip ?? "203.0.113.7");
    return handle(new Request(`https://legible.test${path}`, { ...init, headers }), whop, { log: () => {}, bilt });
  };
  const pay = (body: unknown, extra: { ip?: string; origin?: string; type?: string; path?: string } = {}) => go(extra.path ?? "/pay/acme/plan_1/bilt", {
    method: "POST", ip: extra.ip, body: typeof body === "string" ? body : JSON.stringify(body),
    headers: { "content-type": extra.type ?? "application/json", ...(extra.origin ? { origin: extra.origin } : {}) },
  });
  return { go, pay, posts: b.posts };
}
const NO_SECRETS = [SECRET, "tok_never_shown", "lc_secret_code", "launchCode"];

test("the page is static HTML with a strict CSP and the chooser", async () => {
  const { go } = site();
  const r = await go("/pay/acme/plan_1");
  assert.equal(r.status, 200);
  assert.equal(r.headers.get("content-security-policy"), PAY_CSP);
  assert.match(PAY_CSP, /frame-ancestors 'none'/);
  const html = await r.text();
  assert.match(html, /How do you want to pay\?/);
  assert.match(html, /Pay with Whop/);
  assert.match(html, /Pay with Bilt \(staging\)/);
  assert.match(html, /Not checked against your Bilt balance, and points are not actually deducted/);
  for (const sink of ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("]) assert.ok(!html.includes(sink), sink);
  assert.ok(!html.includes("Acme"), "the page carries no store data; it reads /info");
  assert.equal((await go("/pay/acme/plan_1", { method: "POST" })).status, 405);
  assert.equal((await go("/pay/acme/not-a-plan")).status, 404);
});

test("info: plan, price, which options this store offers, and the points cap", async () => {
  const { go } = site();
  const d = await (await go("/pay/acme/plan_1/info")).json();
  assert.equal(d.store, "Acme");
  assert.equal(d.plan, "Course - Monthly");
  assert.equal(d.price, "$10.00 / month");
  assert.equal(d.checkout_url, "https://whop.com/checkout/plan_1");
  assert.equal(d.bilt, true);
  assert.equal(d.points, true);
  assert.equal(d.max_points, 720); // $10.00 first payment, at least $1.00 left: $9.00 / 1.25c
  assert.equal((await go("/pay/acme/plan_9/info")).status, 404, "another store's plan");
  const off = await (await site({ stores: [] }).go("/pay/acme/plan_1/info")).json();
  assert.equal(off.bilt, false);
  assert.equal(off.points, false);
});

test("Pay with Bilt with points: Bilt is asked for less, no Whop code is minted, nothing paid", async () => {
  const { pay, posts } = site();
  const r = await pay({ points: 200 }, { origin: "https://legible.test" });
  assert.equal(r.status, 200);
  const text = await r.text();
  const d = JSON.parse(text);
  assert.match(d.checkout_link, /^https:\/\/legible\.test\/mcp\/acme\/bilt-checkout\/[A-Za-z0-9_-]+$/);
  assert.equal(d.amount, "$7.50");
  assert.equal(d.first_payment, "$10.00");
  assert.deepEqual(d.points_applied, { points: 200, amount_off: "$2.50", label: d.points_applied.label, note: d.points_applied.note });
  assert.match(d.points_applied.label, /DUMMY DATA/);
  assert.match(d.points_applied.note, /not actually deducted/);
  assert.match(d.line_item, /\$10\.00 − 200 Bilt points \(\$2\.50, demo points value\)$/);
  assert.equal(d.coupon, undefined);
  assert.equal(d.paid, false);
  for (const s of NO_SECRETS) assert.ok(!text.includes(s), s);
  assert.equal(posts.length, 1);
  assert.equal(posts[0].lineItems[0].amountCents, 750);
  const all = await (await promo.fetchImpl(`${promo.base}/promo_codes?account_id=biz_acme`)).json();
  assert.equal(all.data.length, 0, "no Whop code: points come off the Bilt amount");
});

test("points work on a store that isn't ours, with no promo stores configured", async () => {
  process.env.WHOP_PROMO_STORES = "";
  const { go, pay, posts } = site({ stores: ["*"] });
  const info = await (await go("/pay/other/plan_9/info")).json();
  assert.equal(info.bilt, true);
  assert.equal(info.points, true);
  assert.match(info.points_note, /not actually deducted/);
  const r = await pay({ points: 400 }, { path: "/pay/other/plan_9/bilt" });
  assert.equal(r.status, 200);
  const d = await r.json();
  assert.equal(d.amount, "$5.00");
  assert.match(d.checkout_link, /\/mcp\/other\/bilt-checkout\//);
  assert.equal(posts[0].lineItems[0].amountCents, 500);
});

test("without points: a plain Bilt checkout; no coupon is minted", async () => {
  const { pay } = site();
  const d = await (await pay({})).json();
  assert.equal(d.amount, "$10.00");
  assert.equal(d.points_applied, undefined);
  const all = await (await promo.fetchImpl(`${promo.base}/promo_codes?account_id=biz_acme`)).json();
  assert.equal(all.data.length, 0);
});

test("refuses bad input, too many points, cross-site posts and stores without Bilt", async () => {
  const { pay, posts } = site();
  assert.equal((await pay({ points: 721 })).status, 400, "over the cap for this plan");
  assert.equal((await pay({ points: -5 })).status, 400);
  assert.equal((await pay({ points: 1.5 })).status, 400);
  assert.equal((await pay({ points: "lots" })).status, 400);
  assert.equal((await pay({ points: 10 }, { origin: "https://evil.example" })).status, 403);
  assert.equal((await pay("points=10", { type: "application/x-www-form-urlencoded" })).status, 415);
  assert.equal((await site({ stores: [] }).pay({})).status, 404);
  assert.equal(posts.length, 0, "no refused request reached Bilt");
});

test("per-IP rate limits on checkouts and points checkouts", async () => {
  const { pay } = site();
  for (let i = 0; i < LIMITS.points.n; i++) assert.equal((await pay({ points: 100 })).status, 200);
  assert.equal((await pay({ points: 100 })).status, 429, "points limit");
  for (let i = LIMITS.points.n; i < LIMITS.checkout.n; i++) assert.equal((await pay({})).status, 200);
  assert.equal((await pay({})).status, 429, "checkout limit");
  assert.equal((await pay({ points: 100 }, { ip: "198.51.100.2" })).status, 200, "another IP is fine");
});

test("if Bilt fails, or Pay with Bilt isn't configured, nothing is left behind on Whop", async () => {
  const r = await site({ fail: true }).pay({ points: 200 });
  assert.equal(r.status, 502);
  const bilt = createBiltStoreCheckout({ stores: new Set(["acme"]), provider: undefined, secret: SECRET, now: () => NOW });
  const r2 = await handle(new Request("https://legible.test/pay/acme/plan_1/bilt", {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ points: 200 }),
  }), whop, { log: () => {}, bilt });
  assert.equal(r2.status, 502);
  assert.match((await r2.json()).error, /NOT_CONFIGURED/);
  const all = await (await promo.fetchImpl(`${promo.base}/promo_codes?account_id=biz_acme`)).json();
  assert.equal(all.data.length, 0);
});

test("status reads Bilt; paid only on COMPLETED", async () => {
  const open = site();
  const link = (await (await open.pay({})).json()).checkout_link;
  const s = await (await open.go(`/pay/acme/plan_1/status?link=${encodeURIComponent(link)}`)).json();
  assert.deepEqual({ status: s.status, paid: s.paid }, { status: "OPEN", paid: false });
  const done = site({ status: "COMPLETED" });
  const link2 = (await (await done.pay({}, { ip: "198.51.100.3" })).json()).checkout_link;
  const s2 = await (await done.go(`/pay/acme/plan_1/status?link=${encodeURIComponent(link2)}`)).json();
  assert.equal(s2.paid, true);
  assert.equal((await open.go(`/pay/acme/plan_1/status?link=nope`)).status, 400);
});
