// Sign in with Whop: OAuth 2.1 authorization code + PKCE, run entirely on our server.
//
// Docs (fetched Dec 12, 2026): https://docs.whop.com/developer/guides/oauth.md
//   authorize: GET  https://api.whop.com/oauth/authorize?response_type=code&client_id=app_…&redirect_uri=…&scope=openid
//              profile&state=…&nonce=…&code_challenge=<S256>&code_challenge_method=S256
//   token:     POST https://api.whop.com/oauth/token  JSON {grant_type:"authorization_code", code, redirect_uri, client_id,
//              code_verifier}  (+ client_secret for a confidential client; "invalid_client … oauth:token_exchange"
//              means the app's Permissions tab needs oauth:token_exchange)
//   userinfo:  GET  https://api.whop.com/oauth/userinfo  Bearer <access_token> → {sub: "user_…", name, preferred_username}
//   revoke:    POST https://api.whop.com/oauth/revoke  JSON {token: <refresh_token>, client_id}
//   Redirect URIs must match exactly what is registered on the app.
//
// What we keep: only the Whop user id, name and username, sealed (AES-256-GCM) in an HttpOnly cookie. We drop the
// access token after userinfo and revoke the refresh token, so no Whop token is ever stored or sent to the browser.
// The PKCE verifier, state and return path ride in a separate sealed, short-lived cookie scoped to /api/whop.
import { createCipheriv, createDecipheriv, hkdfSync, randomBytes, createHash, timingSafeEqual } from "node:crypto";
import type { Fetch } from "./whop.ts";

export interface AuthConfig {
  clientId: string | undefined;      // WHOP_OAUTH_CLIENT_ID (app_…)
  clientSecret: string | undefined;  // WHOP_OAUTH_CLIENT_SECRET (optional: PKCE works without it)
  redirectUri: string | undefined;   // WHOP_OAUTH_REDIRECT_URI; default <origin>/api/whop/callback
  sessionSecret: string | undefined; // LEGIBLE_SESSION_SECRET: ≥ 32 chars, seals the cookies
  oauthBase: string;                 // WHOP_OAUTH_BASE; default https://api.whop.com/oauth
}

export function authConfigFromEnv(env: Record<string, string | undefined> = process.env): AuthConfig {
  return {
    clientId: env.WHOP_OAUTH_CLIENT_ID || undefined,
    clientSecret: env.WHOP_OAUTH_CLIENT_SECRET || undefined,
    redirectUri: env.WHOP_OAUTH_REDIRECT_URI || undefined,
    sessionSecret: env.LEGIBLE_SESSION_SECRET || undefined,
    oauthBase: (env.WHOP_OAUTH_BASE || "https://api.whop.com/oauth").replace(/\/+$/, ""),
  };
}

export const authReady = (c: AuthConfig) => Boolean(c.clientId && c.sessionSecret && c.sessionSecret.length >= 32);

export const SESSION_COOKIE = "lg_whop_session";
export const OAUTH_COOKIE = "lg_whop_oauth";
const COOKIE_PATH = "/api/whop";
const SESSION_SECONDS = 7 * 86_400;
const OAUTH_SECONDS = 10 * 60;

// ---------- sealing ----------

const b64u = (b: Buffer) => b.toString("base64url");
function key(secret: string, purpose: string) {
  return Buffer.from(hkdfSync("sha256", secret, "legible-whop", purpose, 32));
}
/** AES-256-GCM, key derived per purpose, purpose also bound as associated data. */
export function seal(secret: string, purpose: string, value: unknown): string {
  const iv = randomBytes(12);
  const c = createCipheriv("aes-256-gcm", key(secret, purpose), iv);
  c.setAAD(Buffer.from(purpose));
  const ct = Buffer.concat([c.update(JSON.stringify(value), "utf8"), c.final()]);
  return b64u(Buffer.concat([iv, ct, c.getAuthTag()]));
}
export function unseal<T>(secret: string, purpose: string, token: string | undefined): T | null {
  if (!token || token.length > 4096) return null;
  try {
    const raw = Buffer.from(token, "base64url");
    if (raw.length < 12 + 16 + 1) return null;
    const d = createDecipheriv("aes-256-gcm", key(secret, purpose), raw.subarray(0, 12));
    d.setAAD(Buffer.from(purpose));
    d.setAuthTag(raw.subarray(raw.length - 16));
    const pt = Buffer.concat([d.update(raw.subarray(12, raw.length - 16)), d.final()]);
    const v = JSON.parse(pt.toString("utf8"));
    if (typeof v?.exp !== "number" || v.exp * 1000 < Date.now()) return null;
    return v as T;
  } catch { return null; }
}

// ---------- cookies ----------

export function readCookie(req: Request, name: string): string | undefined {
  for (const part of (req.headers.get("cookie") ?? "").split(";")) {
    const i = part.indexOf("=");
    if (i > 0 && part.slice(0, i).trim() === name) return part.slice(i + 1).trim();
  }
  return undefined;
}
function cookie(req: Request, name: string, value: string, maxAge: number) {
  const secure = new URL(req.url).protocol === "https:" ? "; Secure" : "";
  return `${name}=${value}; Path=${COOKIE_PATH}; Max-Age=${maxAge}; HttpOnly; SameSite=Lax${secure}`;
}

// ---------- return path (no open redirect) ----------

/** Only a path on this site: "/…", never "//host", "/\host", a scheme, or control characters. */
export function safeReturnTo(raw: string | null | undefined): string {
  if (!raw || raw.length > 512 || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return "/";
  if (/[\u0000-\u001f\u007f\\]/.test(raw)) return "/";
  try {
    const base = "https://return.invalid";
    const u = new URL(raw, base);
    if (u.origin !== base) return "/";
    const out = `${u.pathname}${u.search}${u.hash}`;
    // Re-check AFTER normalising: "/.//evil.com" parses on our origin with pathname "//evil.com", which a browser
    // resolves to another host.
    if (!out.startsWith("/") || out.startsWith("//") || out.startsWith("/\\")) return "/";
    return out;
  } catch { return "/"; }
}
function withFlag(path: string, flag: string) {
  const [beforeHash, hash = ""] = path.split(/#(.*)/s, 2) as [string, string?];
  return `${beforeHash}${beforeHash.includes("?") ? "&" : "?"}whop=${flag}${hash ? `#${hash}` : ""}`;
}

// ---------- the flow ----------

interface OAuthState { state: string; verifier: string; nonce: string; returnTo: string; redirectUri: string; exp: number }
export interface Session { sub: string; name: string | null; username: string | null; exp: number }

const random = (n: number) => b64u(randomBytes(n));
const s256 = (v: string) => b64u(createHash("sha256").update(v).digest());
const redirect = (location: string, cookies: string[] = []) => {
  const h = new Headers({ location, "cache-control": "no-store", "referrer-policy": "no-referrer" });
  for (const c of cookies) h.append("set-cookie", c);
  return new Response(null, { status: 302, headers: h });
};
const redirectUriFor = (req: Request, c: AuthConfig) => c.redirectUri ?? `${new URL(req.url).origin}${COOKIE_PATH}/callback`;

/** GET /api/whop/login?return=/app/#/… → 302 to Whop's consent screen. */
export function startLogin(req: Request, c: AuthConfig): Response {
  if (!authReady(c)) return new Response("Sign in with Whop isn't configured on this server.", { status: 503 });
  const url = new URL(req.url);
  const st: OAuthState = {
    state: random(24), verifier: random(48), nonce: random(16), returnTo: safeReturnTo(url.searchParams.get("return")),
    redirectUri: redirectUriFor(req, c), exp: Math.floor(Date.now() / 1000) + OAUTH_SECONDS,
  };
  const params = new URLSearchParams({
    response_type: "code", client_id: c.clientId!, redirect_uri: st.redirectUri, scope: "openid profile",
    state: st.state, nonce: st.nonce, code_challenge: s256(st.verifier), code_challenge_method: "S256",
  });
  return redirect(`${c.oauthBase}/authorize?${params}`, [cookie(req, OAUTH_COOKIE, seal(c.sessionSecret!, "oauth", st), OAUTH_SECONDS)]);
}

export type LoginLog = (line: Record<string, unknown>) => void;

/** GET /api/whop/callback?code=…&state=… → session cookie, 302 back to where the user started. */
export async function finishLogin(req: Request, c: AuthConfig, fetchImpl: Fetch = fetch,
  log: LoginLog = (l) => console.log(`WHOPAUTH ${JSON.stringify(l)}`)): Promise<Response> {
  if (!authReady(c)) return new Response("Sign in with Whop isn't configured on this server.", { status: 503 });
  const url = new URL(req.url);
  const st = unseal<OAuthState>(c.sessionSecret!, "oauth", readCookie(req, OAUTH_COOKIE));
  const clearOAuth = cookie(req, OAUTH_COOKIE, "", 0);
  const fail = (why: string) => {
    log({ event: "signin_failed", why });
    return redirect(withFlag(st?.returnTo ?? "/", "signin_failed"), [clearOAuth]);
  };
  if (!st) return fail("no_or_expired_state_cookie");
  const state = url.searchParams.get("state") ?? "";
  const a = Buffer.from(state), b = Buffer.from(st.state);
  if (a.length !== b.length || !timingSafeEqual(a, b)) return fail("state_mismatch");
  if (url.searchParams.get("error")) return fail("denied_or_error");
  const code = url.searchParams.get("code");
  if (!code || code.length > 2048) return fail("no_code");

  try {
    const body: Record<string, string> = {
      grant_type: "authorization_code", code, redirect_uri: st.redirectUri, client_id: c.clientId!, code_verifier: st.verifier,
    };
    if (c.clientSecret) body.client_secret = c.clientSecret;
    const tok = await fetchImpl(`${c.oauthBase}/token`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body), signal: AbortSignal.timeout(8_000),
    });
    if (!tok.ok) {
      const err = (await tok.json().catch(() => ({}))) as { error?: string };
      return fail(`token_${tok.status}_${String(err.error ?? "").replace(/[^a-z_]/g, "").slice(0, 40)}`);
    }
    const tokens = (await tok.json()) as { access_token?: string; refresh_token?: string };
    if (!tokens.access_token) return fail("no_access_token");
    const ui = await fetchImpl(`${c.oauthBase}/userinfo`, {
      headers: { authorization: `Bearer ${tokens.access_token}` }, signal: AbortSignal.timeout(8_000),
    });
    if (!ui.ok) return fail(`userinfo_${ui.status}`);
    const info = (await ui.json()) as { sub?: string; name?: string; preferred_username?: string };
    if (!info.sub || !/^user_[A-Za-z0-9]{1,64}$/.test(info.sub)) return fail("bad_sub");
    // We only needed who they are: give the refresh token back. Best effort; access tokens expire in an hour.
    if (tokens.refresh_token) {
      await fetchImpl(`${c.oauthBase}/revoke`, {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ token: tokens.refresh_token, client_id: c.clientId }), signal: AbortSignal.timeout(3_000),
      }).catch(() => undefined);
    }
    const session: Session = {
      sub: info.sub, name: clip(info.name), username: clip(info.preferred_username),
      exp: Math.floor(Date.now() / 1000) + SESSION_SECONDS,
    };
    log({ event: "signed_in", user: info.sub });
    return redirect(st.returnTo, [clearOAuth, cookie(req, SESSION_COOKIE, seal(c.sessionSecret!, "session", session), SESSION_SECONDS)]);
  } catch {
    return fail("network");
  }
}
const clip = (s: unknown) => (typeof s === "string" && s ? s.slice(0, 80) : null);

export function readSession(req: Request, c: AuthConfig): Session | null {
  if (!authReady(c)) return null;
  const s = unseal<Session>(c.sessionSecret!, "session", readCookie(req, SESSION_COOKIE));
  return s && /^user_[A-Za-z0-9]{1,64}$/.test(s.sub) ? s : null;
}

export function logoutCookie(req: Request) { return cookie(req, SESSION_COOKIE, "", 0); }
