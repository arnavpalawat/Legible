// /api/whop/*: Sign in with Whop, the Legible Pro status the web app polls, the paid fix pack, and Whop's webhook.
//
//   GET  /api/whop/config               what the web app needs to render: sign-in on?, plan to sell, environment
//   GET  /api/whop/login?return=/path   → Whop consent screen (whop-auth.ts)
//   GET  /api/whop/callback             ← Whop; sets the session cookie, back to `return`
//   POST /api/whop/logout               clears the session cookie
//   GET  /api/whop/session              {signed_in, user, pro}: pro is decided here, never by the browser
//   GET  /api/whop/pro/fixpack?store=…  the paid feature; 401 signed out, 402 without Legible Pro
//   POST /api/whop/webhook              Whop → us; payment.succeeded records the unlock (whop-webhook.ts)
//
// Same-origin only: no CORS headers, cookies are HttpOnly + SameSite=Lax and scoped to /api/whop.
import type { Fetch } from "./whop.ts";
import { authConfigFromEnv, authReady, finishLogin, logoutCookie, readSession, startLogin, type AuthConfig } from "./whop-auth.ts";
import { buildFixPack, defaultStore, entitlement, FixPackError, proConfigFromEnv, SLUG, type Entitlement, type ProConfig, type UnlockStore } from "./legible-pro.ts";
import { handleWhopWebhook } from "./whop-webhook.ts";

export const API_PREFIX = "/api/whop/";

export interface WhopApiDeps {
  auth?: AuthConfig;
  pro?: ProConfig;
  store?: UnlockStore | Promise<UnlockStore>;
  webhookSecret?: string;
  fetchImpl?: Fetch;
  log?: (line: Record<string, unknown>) => void;
}

const json = (status: number, body: unknown, extra: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status, headers: { "content-type": "application/json", "cache-control": "no-store", ...extra },
  });

// The status poll runs every few seconds after a checkout: keep Whop calls down with a short per-user cache.
const cache = new Map<string, { until: number; value: Entitlement }>();
async function cachedEntitlement(userId: string, store: UnlockStore, pro: ProConfig, fetchImpl: Fetch) {
  const hit = cache.get(userId);
  if (hit && hit.until > Date.now()) return hit.value;
  const value = await entitlement(userId, store, pro, fetchImpl);
  // An unlock is cached longer than a "not yet", so a fresh payment shows up on the next poll.
  cache.set(userId, { until: Date.now() + (value.unlocked ? 60_000 : 2_000), value });
  if (cache.size > 5_000) cache.delete(cache.keys().next().value!);
  return value;
}

export async function handleWhopApi(req: Request, deps: WhopApiDeps = {}): Promise<Response> {
  const auth = deps.auth ?? authConfigFromEnv();
  const pro = deps.pro ?? proConfigFromEnv();
  const fetchImpl = deps.fetchImpl ?? fetch;
  const route = new URL(req.url).pathname.slice(API_PREFIX.length).replace(/\/+$/, "");
  const method = req.method;
  const store = () => Promise.resolve(deps.store ?? defaultStore());

  if (route === "webhook") {
    return handleWhopWebhook(req, {
      secret: deps.webhookSecret ?? process.env.WHOP_WEBHOOK_SECRET, store: await store(), config: pro, log: deps.log,
      onUnlock: (userId) => cache.delete(userId), // this instance's next poll sees it at once
    });
  }
  if (method === "GET" && route === "config") {
    const host = pro.environment === "sandbox" ? "https://sandbox.whop.com" : "https://whop.com";
    return json(200, {
      sign_in: authReady(auth), environment: pro.environment, plan_id: pro.planId, checkout_url: `${host}/checkout/${pro.planId}`,
    });
  }
  if (method === "GET" && route === "login") return startLogin(req, auth);
  if (method === "GET" && route === "callback") return finishLogin(req, auth, fetchImpl, deps.log);
  if (method === "POST" && route === "logout") return json(200, { ok: true }, { "set-cookie": logoutCookie(req) });

  if (method === "GET" && (route === "session" || route === "pro/fixpack")) {
    const session = readSession(req, auth);
    if (route === "session" && !session) return json(200, { signed_in: false, sign_in: authReady(auth) });
    if (!session) return json(401, { error: "Sign in with Whop first." });
    const pro_ = await cachedEntitlement(session.sub, await store(), pro, fetchImpl);
    if (route === "session") {
      return json(200, {
        signed_in: true, user: { id: session.sub, name: session.name, username: session.username }, pro: pro_,
      });
    }
    if (!pro_.unlocked) return json(402, { error: "Legible Pro isn't active for this Whop account.", reason: pro_.reason });
    const slug = new URL(req.url).searchParams.get("store") ?? "";
    if (!SLUG.test(slug)) return json(400, { error: "bad store" });
    try {
      const pack = await buildFixPack(slug, pro, fetchImpl);
      return json(200, pack, { "content-disposition": `attachment; filename="legible-fixpack-${slug}.json"` });
    } catch (e) {
      const status = e instanceof FixPackError ? e.status : 502;
      return json(status, { error: e instanceof FixPackError ? e.message : "couldn't build the fix pack" });
    }
  }
  return json(404, { error: "not found" });
}
