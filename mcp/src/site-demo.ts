// The demo's "Accept changes" / "Versions" on the LIVE site, for one store: /api/site/* (netlify/functions/site-demo.ts).
// The same shapes as the laptop's owner API (loop/owner_api.py), so viz/src/app/components/SiteAccept.tsx works on both:
//   GET  /api/site/runs/<id>/live      served build, whether the fix text is on the live page now, draft id
//   GET  /api/site/runs/<id>/history   this app's web builds, live marked
//   POST /api/site/runs/<id>/accept    promote SITE_DEMO_DRAFT_BUILD
//   POST /api/site/runs/<id>/undo      promote SITE_DEMO_ORIGINAL_BUILD
//   POST /api/site/runs/<id>/revert    {"build_id"}: promote, only if it is one of those two
// (<id> is ignored: there is exactly one store and one fix here.)
//
// The store owner's Whop key sits behind a public page, so the hard limits are the point:
// - Promotes ONLY SITE_DEMO_DRAFT_BUILD or SITE_DEMO_ORIGINAL_BUILD, and only after Whop lists that build under
//   SITE_DEMO_APP_ID. Any other build id is refused before any Whop call. The only Whop write is that promote.
// - Same-origin writes only: no CORS headers, POSTs need an Origin matching this host, JSON and X-Legible-Owner: 1.
// - Writes are rate limited: 10 per IP per hour and 60 a day in total (Netlify Blobs, store "legible-site-demo"). Each
//   write claims a numbered slot with a create-only write, so concurrent requests cannot overshoot the limits.
// - SITE_DEMO_PASSCODE, if set, is required on writes (x-demo-passcode header). Wrong guesses are limited too: 5 per IP
//   per hour and 200 a day in total, after which passcodes are not even checked.
// - SITE_DEMO_OFF=1 refuses everything, no redeploy of code needed (env change + redeploy).
// - The key is never returned or logged: Whop errors come back as a status code only.

const WHOP = "https://api.whop.com/api/v1";
const VERSION = "2026-12-09-3"; // same pin as src/whop.ts
const BUILD_ID = /^apbu_[A-Za-z0-9]{1,40}$/;
const APP_ID = /^app_[A-Za-z0-9]{1,40}$/;
export const LIMITS = { perIpHour: 10, perDay: 60, badPassPerIpHour: 5, badPassPerDay: 200 };
const HOUR = 3_600_000;
// The DesignForge fix's first edit, for the card's Before/After line (override with SITE_DEMO_FIX_FIND).
const DEFAULT_FIND = "The full asset library with a commercial-use license, month to month.";

export type Env = Record<string, string | undefined>;
/** claim(key): create the key only if it does not exist yet; true if this call created it (atomic). */
export type Kv = { get(key: string): Promise<unknown>; set(key: string, value: unknown): Promise<void>; claim(key: string): Promise<boolean> };
type Fetch = (url: string, init?: RequestInit) => Promise<Response>;
export type Deps = { env: Env; fetch?: Fetch; kv: Kv; now?: () => number; sleep?: (ms: number) => Promise<void> };

type Conf = { key: string; app: string; draft: string; original: string; url: string; fixText: string; find: string; passcode: string };

class HttpError extends Error {
  readonly status: number;
  readonly extra: Record<string, unknown>;
  constructor(status: number, message: string, extra: Record<string, unknown> = {}) {
    super(message);
    this.status = status;
    this.extra = extra;
  }
}

function conf(env: Env): Conf {
  if (env.SITE_DEMO_OFF === "1") throw new HttpError(503, "The live demo is switched off.");
  const c = {
    key: env.SITE_DEMO_WHOP_API_KEY ?? "", app: env.SITE_DEMO_APP_ID ?? "", draft: env.SITE_DEMO_DRAFT_BUILD ?? "",
    original: env.SITE_DEMO_ORIGINAL_BUILD ?? "", url: (env.SITE_DEMO_URL ?? "").replace(/\/+$/, ""),
    fixText: env.SITE_DEMO_FIX_TEXT ?? "", find: env.SITE_DEMO_FIX_FIND || DEFAULT_FIND, passcode: env.SITE_DEMO_PASSCODE ?? "",
  };
  let host = "";
  try { host = new URL(c.url).hostname; } catch { /* checked below */ }
  if (!c.key || !APP_ID.test(c.app) || !BUILD_ID.test(c.draft) || !BUILD_ID.test(c.original) || c.draft === c.original
      || !c.url.startsWith("https://") || !host.endsWith(".whop.site") || !c.fixText) {
    throw new HttpError(503, "The live demo is not configured on this site.");
  }
  return c;
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

// --- Whop: reads, and the one allowlisted write ---

function whop(c: Conf, f: Fetch) {
  async function call<T>(method: "GET" | "POST", path: string, query?: Record<string, string>): Promise<T> {
    const q = query ? `?${new URLSearchParams(query)}` : "";
    const headers: Record<string, string> = { Authorization: `Bearer ${c.key}`, "Api-Version-Date": VERSION, Accept: "application/json" };
    if (method === "POST") { headers["Content-Type"] = "application/json"; headers["Idempotency-Key"] = crypto.randomUUID(); }
    const r = await f(WHOP + path + q, { method, headers, redirect: "manual", ...(method === "POST" ? { body: "{}" } : {}) });
    if (!r.ok) throw new HttpError(502, `Whop ${method} ${path.replace(/\/app_builds\/[^/]+/, "/app_builds/…")} returned ${r.status}`);
    return r.json() as Promise<T>;
  }
  type B = { id?: string; created_at?: string; status?: string; is_production?: boolean };
  return {
    async app() {
      const a = await call<{ id?: string; production_web_build?: { id?: string } | null }>("GET", `/apps/${c.app}`);
      if (a.id !== c.app) throw new HttpError(502, "Whop returned a different app");
      return a;
    },
    async builds(): Promise<B[]> {
      const out: B[] = [];
      let after = "";
      for (let i = 0; i < 3; i++) {
        const page = await call<{ data?: B[]; page_info?: { has_next_page?: boolean; end_cursor?: string } }>(
          "GET", "/app_builds", { app_id: c.app, platform: "web", first: "100", ...(after ? { after } : {}) });
        out.push(...(page.data ?? []));
        if (!page.page_info?.has_next_page || !page.page_info.end_cursor) break;
        after = page.page_info.end_cursor;
      }
      return out;
    },
    async build(id: string) { return call<B>("GET", `/app_builds/${id}`); },
    async promote(id: string) {
      if (id !== c.draft && id !== c.original) throw new HttpError(403, "That build is not one this demo may promote.");
      return call<B>("POST", `/app_builds/${id}/promote`);
    },
  };
}

// --- The live page ---

const visibleText = (html: string) => html
  .replace(/<script[\s\S]*?<\/script>/gi, " ").replace(/<style[\s\S]*?<\/style>/gi, " ").replace(/<!--[\s\S]*?-->/g, " ")
  .replace(/<[^>]+>/g, " ").replace(/&nbsp;/g, " ").replace(/&amp;/g, "&").replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"')
  .replace(/\s+/g, " ").trim();

async function live(c: Conf, f: Fetch, now: number) {
  const w = whop(c, f);
  const [app, page] = await Promise.all([
    w.app(),
    f(`${c.url}/?legible_nocache=${now}`, { headers: { "User-Agent": "Legible site demo", "Cache-Control": "no-cache" } }),
  ]);
  const html = await page.text();
  const vis = visibleText(html);
  const find = c.find.replace(/\s+/g, " ").trim(), rep = `${find} ${c.fixText.trim()}`;
  const shown = vis.includes(c.fixText.trim());
  const i = vis.indexOf(shown ? c.fixText.trim() : find);
  const excerpt = i >= 0 ? vis.slice(Math.max(0, i - 60), i + (shown ? c.fixText.length : find.length) + 60) : null;
  return {
    url: c.url, http: page.status,
    served_build: page.headers.get("x-whop-build") || app.production_web_build?.id || null,
    live_build_id: app.production_web_build?.id ?? null,
    draft_build_id: c.draft, before_build_id: c.original, fix_live: shown,
    fixes: [{ find: c.find, replace: rep, visible: shown, excerpt }],
    checked_at: new Date(now).toISOString(),
  };
}

async function history(c: Conf, f: Fetch) {
  const w = whop(c, f);
  await w.app();
  const builds = (await w.builds()).map((b) => {
    const id = b.id ?? "", allowed = id === c.draft || id === c.original;
    return {
      build_id: id, created_at: b.created_at ?? "", status: b.status ?? "", is_live: !!b.is_production,
      from_legible: id === c.draft,
      summary: id === c.draft ? `Legible fix: adds "${c.fixText}"` : id === c.original ? "before Legible's fix" : "not from Legible",
      fixes: id === c.draft ? [{ find: c.find, replace: `${c.find} ${c.fixText}` }] : [],
      can_revert: allowed && !b.is_production,
    };
  });
  return { app_id: c.app, base_url: c.url, live_build_id: builds.find((b) => b.is_live)?.build_id ?? null, builds };
}

async function promote(c: Conf, f: Fetch, id: string, action: string, sleep: (ms: number) => Promise<void>) {
  if (id !== c.draft && id !== c.original) throw new HttpError(403, "That build is not one this demo may promote.");
  const w = whop(c, f);
  await w.app();
  if (!(await w.builds()).some((b) => b.id === id)) throw new HttpError(409, "Whop does not list that build under this app.");
  await w.promote(id);
  let live = false;
  for (let i = 0; i < 3 && !live; i++) { // short: Netlify's 10 s function limit; the card keeps re-checking the page
    live = !!(await w.build(id)).is_production;
    if (!live) await sleep(1000);
  }
  console.log(`SITEDEMO ${action} ${id} live=${live}`);
  return { action, status: live ? "live" : "promoting", build_id: id, app_id: c.app };
}

// --- Rate limits (Netlify Blobs; best effort, not atomic) ---

async function sha(s: string) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return [...new Uint8Array(d)].slice(0, 12).map((b) => b.toString(16).padStart(2, "0")).join("");
}

export const clientIp = (req: Request) =>
  req.headers.get("x-nf-client-connection-ip")?.trim() || req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "local";

/** Take one of a bucket's n numbered slots. Slots are created only-if-new, so at most n calls ever succeed per bucket,
 * however many run at once. `<bucket>/n` is only a hint of where to start looking. */
async function take(kv: Kv, bucket: string, n: number): Promise<boolean> {
  const hint = Number(await kv.get(`${bucket}/n`)) || 0;
  for (let i = Math.max(0, Math.min(hint, n)); i < n; i++) {
    if (await kv.claim(`${bucket}/${i}`)) { await kv.set(`${bucket}/n`, i + 1); return true; }
  }
  return false;
}
const used = async (kv: Kv, bucket: string, n: number) => (Number(await kv.get(`${bucket}/n`)) || 0) >= n;

async function buckets(ip: string, now: number) {
  return { hour: `${await sha(ip)}/${Math.floor(now / HOUR)}`, day: new Date(now).toISOString().slice(0, 10) };
}

async function spend(kv: Kv, ip: string, now: number) {
  const b = await buckets(ip, now);
  if (!(await take(kv, `ip/${b.hour}`, LIMITS.perIpHour))) throw new HttpError(429, "Too many changes from here. Try again in an hour.");
  if (!(await take(kv, `day/${b.day}`, LIMITS.perDay))) throw new HttpError(429, "The live demo has hit today's limit. Try again tomorrow.");
}

async function checkPasscode(kv: Kv, req: Request, want: string, now: number) {
  const b = await buckets(clientIp(req), now);
  const tooMany = () => new HttpError(429, "Too many wrong passcodes. Try again later.");
  // Out of guesses: refuse before comparing, so a further guess tells nothing.
  if (await used(kv, `badpass/${b.hour}`, LIMITS.badPassPerIpHour) || await used(kv, `badpassday/${b.day}`, LIMITS.badPassPerDay)) throw tooMany();
  if (safeEqual(req.headers.get("x-demo-passcode") ?? "", want)) return;
  if (!(await take(kv, `badpass/${b.hour}`, LIMITS.badPassPerIpHour)) || !(await take(kv, `badpassday/${b.day}`, LIMITS.badPassPerDay))) throw tooMany();
  throw new HttpError(401, "This demo needs its passcode.", { passcode_required: true });
}

function sameOrigin(req: Request) {
  const origin = req.headers.get("origin");
  if (!origin) return false;
  try { return new URL(origin).host === new URL(req.url).host; } catch { return false; }
}

function safeEqual(a: string, b: string) {
  if (a.length !== b.length) return false;
  let d = 0;
  for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return d === 0;
}

export function makeSiteDemo(deps: Deps) {
  const f = deps.fetch ?? fetch;
  const now = deps.now ?? Date.now;
  const sleep = deps.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  return async (req: Request): Promise<Response> => {
    let key = "";
    try {
      const c = conf(deps.env);
      key = c.key;
      const parts = new URL(req.url).pathname.split("/").filter(Boolean); // api site runs <id> <action>
      if (parts[0] !== "api" || parts[1] !== "site") throw new HttpError(404, "not found");
      const rest = parts.slice(2);
      const action = rest[0] === "runs" && rest.length === 3 && /^[A-Za-z0-9_-]{1,80}$/.test(rest[1]) ? rest[2]
        : rest.length === 1 ? rest[0] : "";
      if (req.method === "GET") {
        if (action === "live" || action === "status") return json(await live(c, f, now()));
        if (action === "history") return json(await history(c, f));
        throw new HttpError(404, "not found");
      }
      if (req.method !== "POST") throw new HttpError(405, "method not allowed");
      if (!["accept", "undo", "revert"].includes(action)) throw new HttpError(404, "not found");
      if (!sameOrigin(req) || req.headers.get("x-legible-owner") !== "1"
          || !(req.headers.get("content-type") ?? "").startsWith("application/json")) {
        throw new HttpError(403, "same-origin JSON requests only");
      }
      if (c.passcode) await checkPasscode(deps.kv, req, c.passcode, now());
      const text = await req.text();
      if (text.length > 2_000) throw new HttpError(413, "body too large");
      let body: { build_id?: unknown } = {};
      try { body = text ? JSON.parse(text) : {}; } catch { throw new HttpError(400, "body is not JSON"); }
      const id = action === "accept" ? c.draft : action === "undo" ? c.original : body?.build_id;
      if (typeof id !== "string" || (id !== c.draft && id !== c.original)) {
        throw new HttpError(403, "That build is not one this demo may promote.");
      }
      await spend(deps.kv, clientIp(req), now());
      return json(await promote(c, f, id, action, sleep));
    } catch (e) {
      if (e instanceof HttpError) return json({ error: e.message, ...e.extra }, e.status);
      const name = e instanceof Error ? e.name : "error";
      const msg = (e instanceof Error ? e.message : String(e)).split(key || "\u0000").join("<key>").slice(0, 200);
      console.error(`SITEDEMO failed: ${name}`);
      return json({ error: `${name}: ${msg}` }, 502);
    }
  };
}
