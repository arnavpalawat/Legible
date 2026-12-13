import { test } from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import {
  finishLogin, readSession, safeReturnTo, seal, startLogin, unseal, OAUTH_COOKIE, SESSION_COOKIE, type AuthConfig,
} from "../src/whop-auth.ts";

const CFG: AuthConfig = {
  clientId: "app_test", clientSecret: "client_secret_never_shown", redirectUri: undefined,
  sessionSecret: "session-secret-for-tests-0123456789abcdef", oauthBase: "https://whop.test/oauth",
};
const ORIGIN = "https://legible.test";

function cookiesFrom(res: Response) {
  const out: Record<string, string> = {};
  for (const c of res.headers.getSetCookie()) {
    const [kv] = c.split(";");
    const i = kv.indexOf("=");
    out[kv.slice(0, i)] = kv.slice(i + 1);
  }
  return out;
}

// A fake Whop OAuth server: checks the PKCE verifier against the challenge it saw on /authorize.
function fakeWhop({ tokenStatus = 200, sub = "user_abc123" } = {}) {
  const calls: { url: string; body?: any; auth?: string }[] = [];
  let challenge = "";
  const fetchImpl = (async (url: string | URL, init: RequestInit = {}) => {
    const u = String(url);
    const body = init.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url: u, body, auth: (init.headers as Record<string, string> | undefined)?.authorization });
    if (u.endsWith("/token")) {
      const ok = tokenStatus === 200 && createHash("sha256").update(body.code_verifier).digest("base64url") === challenge;
      return ok ? Response.json({ access_token: "at_secret", refresh_token: "rt_secret", expires_in: 3600, token_type: "Bearer" })
        : Response.json({ error: "invalid_grant" }, { status: 400 });
    }
    if (u.endsWith("/userinfo")) return Response.json({ sub, name: "Test Buyer", preferred_username: "tbuyer", email: "t@example.com" });
    if (u.endsWith("/revoke")) return new Response(null, { status: 200 });
    return new Response("nf", { status: 404 });
  }) as typeof fetch;
  return { calls, fetchImpl, setChallenge: (c: string) => { challenge = c; } };
}

async function login(returnTo = "/app/#/overview/designforge-pro") {
  const res = startLogin(new Request(`${ORIGIN}/api/whop/login?return=${encodeURIComponent(returnTo)}`), CFG);
  const auth = new URL(res.headers.get("location")!);
  return { res, auth, oauthCookie: cookiesFrom(res)[OAUTH_COOKIE] };
}

test("login sends the user to Whop with PKCE S256, state, nonce and an exact redirect_uri", async () => {
  const { res, auth, oauthCookie } = await login();
  assert.equal(res.status, 302);
  assert.equal(auth.origin + auth.pathname, "https://whop.test/oauth/authorize");
  const p = auth.searchParams;
  assert.equal(p.get("response_type"), "code");
  assert.equal(p.get("client_id"), "app_test");
  assert.equal(p.get("redirect_uri"), `${ORIGIN}/api/whop/callback`);
  assert.equal(p.get("code_challenge_method"), "S256");
  assert.match(p.get("code_challenge")!, /^[A-Za-z0-9_-]{43}$/);
  assert.ok(p.get("state")!.length >= 32 && p.get("nonce"));
  assert.equal(p.get("scope"), "openid profile");
  // the verifier is never in the URL; the oauth cookie is sealed, HttpOnly, Secure, scoped
  assert.ok(!auth.href.includes("verifier"));
  const raw = res.headers.getSetCookie()[0];
  assert.match(raw, /HttpOnly/); assert.match(raw, /Secure/); assert.match(raw, /SameSite=Lax/); assert.match(raw, /Path=\/api\/whop/);
  assert.ok(!Buffer.from(oauthCookie, "base64url").toString("utf8").includes(p.get("state")!), "state is encrypted, not just encoded");
});

test("callback: right state + verifier → session cookie for the Whop user, tokens dropped, refresh token revoked", async () => {
  const { auth, oauthCookie } = await login();
  const w = fakeWhop();
  w.setChallenge(auth.searchParams.get("code_challenge")!);
  const req = new Request(`${ORIGIN}/api/whop/callback?code=c1&state=${auth.searchParams.get("state")}`, { headers: { cookie: `${OAUTH_COOKIE}=${oauthCookie}` } });
  const logs: string[] = [];
  const res = await finishLogin(req, CFG, w.fetchImpl, (l) => logs.push(JSON.stringify(l)));
  assert.equal(res.status, 302);
  assert.equal(res.headers.get("location"), "/app/#/overview/designforge-pro");
  const token = w.calls.find((c) => c.url.endsWith("/token"))!;
  assert.equal(token.body.grant_type, "authorization_code");
  assert.equal(token.body.redirect_uri, `${ORIGIN}/api/whop/callback`);
  assert.equal(token.body.client_secret, "client_secret_never_shown");
  assert.ok(w.calls.some((c) => c.url.endsWith("/revoke") && c.body.token === "rt_secret"));
  const cookies = cookiesFrom(res);
  assert.equal(cookies[OAUTH_COOKIE], "", "oauth cookie cleared");
  const session = readSession(new Request(`${ORIGIN}/api/whop/session`, { headers: { cookie: `${SESSION_COOKIE}=${cookies[SESSION_COOKIE]}` } }), CFG);
  assert.equal(session?.sub, "user_abc123");
  assert.equal(session?.username, "tbuyer");
  // nothing secret in what goes back to the browser or the log
  const visible = [res.headers.get("location"), ...res.headers.getSetCookie(), ...logs].join("\n");
  for (const s of ["at_secret", "rt_secret", "client_secret_never_shown", CFG.sessionSecret!, "t@example.com"]) assert.ok(!visible.includes(s), s);
  assert.ok(!Buffer.from(cookies[SESSION_COOKIE], "base64url").toString("latin1").includes("user_abc123"), "session is encrypted");
});

test("callback refuses a wrong state, a missing or swapped cookie, a wrong verifier, and an error from Whop", async () => {
  const { auth, oauthCookie } = await login();
  const state = auth.searchParams.get("state")!;
  const w = fakeWhop();
  w.setChallenge(auth.searchParams.get("code_challenge")!);
  const run = (qs: string, cookie?: string) =>
    finishLogin(new Request(`${ORIGIN}/api/whop/callback?${qs}`, { headers: cookie ? { cookie } : {} }), CFG, w.fetchImpl, () => {});
  const failed = (r: Response) => r.status === 302 && /whop=signin_failed/.test(r.headers.get("location")!) && !r.headers.getSetCookie().some((c) => c.startsWith(`${SESSION_COOKIE}=`) && !c.startsWith(`${SESSION_COOKIE}=;`));
  assert.ok(failed(await run(`code=c&state=${state}x`, `${OAUTH_COOKIE}=${oauthCookie}`)), "wrong state");
  assert.ok(failed(await run(`code=c&state=${state}`)), "no cookie");
  // a session cookie can't stand in for the oauth cookie (purpose-bound keys)
  const fakeSess = seal(CFG.sessionSecret!, "session", { state, verifier: "x", returnTo: "/", redirectUri: "x", exp: 9e9 });
  assert.ok(failed(await run(`code=c&state=${state}`, `${OAUTH_COOKIE}=${fakeSess}`)), "swapped cookie");
  assert.ok(failed(await run(`error=access_denied&state=${state}`, `${OAUTH_COOKIE}=${oauthCookie}`)), "denied");
  // a different login's verifier (attacker's own cookie with the victim's code) fails the PKCE check at Whop
  const other = await login();
  assert.ok(failed(await run(`code=c&state=${other.auth.searchParams.get("state")}`, `${OAUTH_COOKIE}=${other.oauthCookie}`)), "wrong verifier");
  assert.equal(w.calls.filter((c) => c.url.endsWith("/userinfo")).length, 0, "never asked who the user is");
});

test("an expired oauth cookie is refused", () => {
  const stale = seal(CFG.sessionSecret!, "oauth", { state: "s", verifier: "v", nonce: "n", returnTo: "/", redirectUri: "r", exp: Math.floor(Date.now() / 1000) - 1 });
  assert.equal(unseal(CFG.sessionSecret!, "oauth", stale), null);
  assert.equal(unseal(CFG.sessionSecret!, "oauth", stale.slice(0, -2) + "AA"), null, "tampered");
});

test("return path: only paths on this site, never another host", () => {
  for (const [raw, want] of [
    ["/app/#/overview/x", "/app/#/overview/x"], ["/app/?a=1#/loop", "/app/?a=1#/loop"],
    ["//evil.example/x", "/"], ["/\\evil.example", "/"], ["https://evil.example/", "/"], ["javascript:alert(1)", "/"],
    ["/%0d%0aSet-Cookie:x", "/%0d%0aSet-Cookie:x"], ["/\tevil", "/"], ["", "/"], [null, "/"], ["/" + "a".repeat(600), "/"],
    ["/.//evil.example", "/"], ["/./\\evil.example", "/"], ["/a/..//evil.example", "/"], ["/%2e//evil.example", "/"],
  ] as const) assert.equal(safeReturnTo(raw), want, String(raw));
  // the login route applies it: an absolute return URL ends up as "/"
  const res = startLogin(new Request(`${ORIGIN}/api/whop/login?return=${encodeURIComponent("https://evil.example/")}`), CFG);
  const sealed = res.headers.getSetCookie()[0].split(";")[0].split("=")[1];
  assert.equal(unseal<{ returnTo: string }>(CFG.sessionSecret!, "oauth", sealed)?.returnTo, "/");
});

test("not configured (no client id or a short session secret) → 503, no redirect", () => {
  assert.equal(startLogin(new Request(`${ORIGIN}/api/whop/login`), { ...CFG, clientId: undefined }).status, 503);
  assert.equal(startLogin(new Request(`${ORIGIN}/api/whop/login`), { ...CFG, sessionSecret: "short" }).status, 503);
});

test("plain-http localhost gets cookies without Secure (local dev), https always with", () => {
  const res = startLogin(new Request("http://localhost:5199/api/whop/login"), CFG);
  assert.doesNotMatch(res.headers.getSetCookie()[0], /Secure/);
  assert.equal(new URL(res.headers.get("location")!).searchParams.get("redirect_uri"), "http://localhost:5199/api/whop/callback");
  assert.equal(new URL(startLogin(new Request("http://localhost:5199/api/whop/login"), { ...CFG, redirectUri: "https://fixed.example/api/whop/callback" })
    .headers.get("location")!).searchParams.get("redirect_uri"), "https://fixed.example/api/whop/callback");
});
