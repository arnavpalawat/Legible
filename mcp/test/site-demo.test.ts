import { test } from "node:test";
import assert from "node:assert/strict";
import { makeSiteDemo, LIMITS, type Env, type Kv } from "../src/site-demo.ts";

const KEY = "apik_SECRET_owner_key_123";
const APP = "app_DF123";
const DRAFT = "apbu_Draft1", ORIG = "apbu_Orig1", OTHER = "apbu_Other1", FOREIGN = "apbu_Foreign1";
const FIX = "Includes 3 team seats.";
const baseEnv: Env = {
  SITE_DEMO_WHOP_API_KEY: KEY, SITE_DEMO_APP_ID: APP, SITE_DEMO_DRAFT_BUILD: DRAFT, SITE_DEMO_ORIGINAL_BUILD: ORIG,
  SITE_DEMO_URL: "https://designforge-pro.whop.site/", SITE_DEMO_FIX_TEXT: FIX,
};

/** A fake Whop + live page. Records every call. */
function fakeWhop() {
  const state = { live: ORIG };
  const calls: { method: string; url: string; auth?: string }[] = [];
  const fetch = async (url: string, init: RequestInit = {}) => {
    const method = init.method ?? "GET";
    const h = (init.headers ?? {}) as Record<string, string>;
    calls.push({ method, url, auth: h.Authorization });
    const u = new URL(url);
    const j = (b: unknown, s = 200) => new Response(JSON.stringify(b), { status: s, headers: { "content-type": "application/json" } });
    if (u.hostname === "designforge-pro.whop.site") {
      const text = state.live === DRAFT ? `month to month. ${FIX}` : "month to month.";
      return new Response(`<html><script>var k="${FIX}"</script><p>The full asset library with a commercial-use license, ${text}</p></html>`,
        { headers: { "x-whop-build": state.live } });
    }
    assert.equal(u.hostname, "api.whop.com");
    if (method === "GET" && u.pathname === `/api/v1/apps/${APP}`) return j({ id: APP, production_web_build: { id: state.live } });
    if (method === "GET" && u.pathname === "/api/v1/app_builds") {
      assert.equal(u.searchParams.get("app_id"), APP);
      return j({ data: [DRAFT, ORIG, OTHER].map((id) => ({ id, status: id === DRAFT ? "draft" : "approved", created_at: "2026-12-13T00:00:00Z", is_production: id === state.live })) });
    }
    const m = /^\/api\/v1\/app_builds\/(apbu_\w+)(\/promote)?$/.exec(u.pathname);
    if (m && method === "GET") return j({ id: m[1], is_production: m[1] === state.live });
    if (m && method === "POST" && m[2]) { state.live = m[1]; return j({ id: m[1] }); }
    return j({ error: "nope" }, 404);
  };
  return { fetch, calls, state, writes: () => calls.filter((c) => c.method !== "GET") };
}

function memKv(): Kv {
  const m = new Map<string, unknown>();
  return { get: async (k) => m.get(k) ?? null, set: async (k, v) => { m.set(k, v); },
    claim: async (k) => { await Promise.resolve(); if (m.has(k)) return false; m.set(k, 1); return true; } };
}

function setup(env: Env = baseEnv) {
  const w = fakeWhop();
  const handler = makeSiteDemo({ env, fetch: w.fetch as typeof fetch, kv: memKv(), now: () => Date.parse("2026-12-13T12:00:00Z"), sleep: async () => {} });
  return { w, handler };
}

const ORIGIN = "https://legibleperi.netlify.app";
const post = (action: string, body: object = {}, headers: Record<string, string> = {}, ip = "1.2.3.4") =>
  new Request(`${ORIGIN}/api/site/runs/designforge-demo/${action}`, {
    method: "POST", body: JSON.stringify(body),
    headers: { "content-type": "application/json", "x-legible-owner": "1", origin: ORIGIN, "x-nf-client-connection-ip": ip, ...headers },
  });
const get = (action: string) => new Request(`${ORIGIN}/api/site/runs/designforge-demo/${action}`);

test("live: served build, fix visible only in visible text, draft id", async () => {
  const { handler } = setup();
  const r = await handler(get("live"));
  assert.equal(r.status, 200);
  const d = await r.json() as { served_build: string; fix_live: boolean; draft_build_id: string; fixes: { find: string; replace: string }[] };
  assert.equal(d.served_build, ORIG);
  assert.equal(d.fix_live, false, "the fix text inside a <script> does not count");
  assert.equal(d.draft_build_id, DRAFT);
  assert.ok(d.fixes[0].replace.startsWith(d.fixes[0].find));
});

test("accept promotes the draft, undo promotes the original; only those two are ever written", async () => {
  const { w, handler } = setup();
  const a = await handler(post("accept"));
  assert.equal(a.status, 200);
  assert.equal(w.state.live, DRAFT);
  assert.equal((await (await handler(get("live"))).json() as { fix_live: boolean }).fix_live, true);
  const u = await handler(post("undo"));
  assert.equal(u.status, 200);
  assert.equal(w.state.live, ORIG);
  assert.deepEqual(w.writes().map((c) => new URL(c.url).pathname),
    [`/api/v1/app_builds/${DRAFT}/promote`, `/api/v1/app_builds/${ORIG}/promote`]);
});

test("revert: the two allowlisted builds are allowed, any other id is refused with no Whop write", async () => {
  const { w, handler } = setup();
  assert.equal((await handler(post("revert", { build_id: DRAFT }))).status, 200);
  for (const bad of [OTHER, FOREIGN, "apbu_x/../../apps", "", 5, null, undefined]) {
    const r = await handler(post("revert", { build_id: bad }));
    assert.equal(r.status, 403, `refused ${String(bad)}`);
  }
  assert.equal(w.writes().length, 1);
  assert.equal(w.state.live, DRAFT);
});

test("history marks live and can_revert only on the allowlisted builds", async () => {
  const { handler } = setup();
  const d = await (await handler(get("history"))).json() as { live_build_id: string; builds: { build_id: string; is_live: boolean; can_revert: boolean }[] };
  assert.equal(d.live_build_id, ORIG);
  const by = Object.fromEntries(d.builds.map((b) => [b.build_id, b]));
  assert.equal(by[DRAFT].can_revert, true);
  assert.equal(by[ORIG].can_revert, false, "already live");
  assert.equal(by[OTHER].can_revert, false, "not allowlisted");
});

test("writes are same-origin JSON only", async () => {
  const { w, handler } = setup();
  assert.equal((await handler(post("accept", {}, { origin: "https://evil.example" }))).status, 403);
  const noOrigin = post("accept"); const h = new Headers(noOrigin.headers); h.delete("origin");
  assert.equal((await handler(new Request(noOrigin.url, { method: "POST", headers: h, body: "{}" }))).status, 403);
  assert.equal((await handler(post("accept", {}, { "x-legible-owner": "" }))).status, 403);
  assert.equal((await handler(post("accept", {}, { "content-type": "text/plain" }))).status, 403);
  const opt = await handler(new Request(`${ORIGIN}/api/site/runs/x/accept`, { method: "OPTIONS", headers: { origin: "https://evil.example" } }));
  assert.equal(opt.headers.get("access-control-allow-origin"), null);
  assert.equal(w.writes().length, 0);
});

test("passcode is enforced when set", async () => {
  const { w, handler } = setup({ ...baseEnv, SITE_DEMO_PASSCODE: "judges-2026" });
  const r = await handler(post("accept"));
  assert.equal(r.status, 401);
  assert.equal((await r.json() as { passcode_required: boolean }).passcode_required, true);
  assert.equal((await handler(post("accept", {}, { "x-demo-passcode": "wrong" }))).status, 401);
  assert.equal(w.writes().length, 0);
  assert.equal((await handler(post("accept", {}, { "x-demo-passcode": "judges-2026" }))).status, 200);
  assert.equal((await handler(get("live"))).status, 200, "reads need no passcode");
});

test("kill switch and missing config refuse everything", async () => {
  for (const env of [{ ...baseEnv, SITE_DEMO_OFF: "1" }, { ...baseEnv, SITE_DEMO_WHOP_API_KEY: "" },
    { ...baseEnv, SITE_DEMO_URL: "https://evil.example/" }, { ...baseEnv, SITE_DEMO_DRAFT_BUILD: ORIG }]) {
    const { w, handler } = setup(env);
    assert.equal((await handler(post("accept"))).status, 503);
    assert.equal((await handler(get("live"))).status, 503);
    assert.equal(w.calls.length, 0);
  }
});

test("rate limits: per IP per hour, and per day in total", async () => {
  const { w, handler } = setup();
  for (let i = 0; i < LIMITS.perIpHour; i++) assert.equal((await handler(post(i % 2 ? "undo" : "accept"))).status, 200);
  assert.equal((await handler(post("accept"))).status, 429);
  let ok = LIMITS.perIpHour;
  for (let ip = 2; ok < LIMITS.perDay; ip++) {
    for (let i = 0; i < LIMITS.perIpHour && ok < LIMITS.perDay; i++, ok++) {
      assert.equal((await handler(post("undo", {}, {}, `9.9.9.${ip}`))).status, 200);
    }
  }
  assert.equal((await handler(post("undo", {}, {}, "8.8.8.8"))).status, 429, "daily total");
  assert.equal(w.writes().length, LIMITS.perDay);
  assert.equal((await handler(post("revert", { build_id: OTHER }, {}, "7.7.7.7"))).status, 403, "refusals do not need budget");
});

test("the key never appears in any response, and is only sent to api.whop.com", async () => {
  const { w, handler } = setup();
  const bodies: string[] = [];
  for (const r of [get("live"), get("history"), post("accept"), post("undo"), post("revert", { build_id: OTHER }), post("accept", {}, { origin: "x" })]) {
    const res = await handler(r);
    bodies.push(await res.text(), JSON.stringify([...res.headers]));
  }
  // and when Whop fails
  const failing = makeSiteDemo({ env: baseEnv, kv: memKv(), sleep: async () => {},
    fetch: (async (url: string) => new Response(`bad key ${KEY}`, { status: 401 })) as typeof fetch });
  bodies.push(await (await failing(get("live"))).text(), await (await failing(post("accept"))).text());
  const thrower = makeSiteDemo({ env: baseEnv, kv: memKv(), fetch: (async () => { throw new Error(`boom ${KEY}`); }) as typeof fetch });
  bodies.push(await (await thrower(get("history"))).text());
  for (const b of bodies) assert.ok(!b.includes(KEY), b);
  for (const c of w.calls.filter((c) => c.auth)) assert.equal(new URL(c.url).hostname, "api.whop.com");
});

test("rate limit holds under concurrent writes (slots are claimed, not read-then-written)", async () => {
  const { w, handler } = setup();
  const rs = await Promise.all(Array.from({ length: 25 }, () => handler(post("accept"))));
  assert.equal(rs.filter((r) => r.status === 200).length, LIMITS.perIpHour);
  assert.equal(rs.filter((r) => r.status === 429).length, 25 - LIMITS.perIpHour);
  assert.equal(w.writes().length, LIMITS.perIpHour);
});

test("wrong passcodes are limited per IP, and then even the right one is not checked", async () => {
  const { w, handler } = setup({ ...baseEnv, SITE_DEMO_PASSCODE: "judges-2026" });
  for (let i = 0; i < LIMITS.badPassPerIpHour; i++) assert.equal((await handler(post("accept", {}, { "x-demo-passcode": `g${i}` }))).status, 401);
  assert.equal((await handler(post("accept", {}, { "x-demo-passcode": "again" }))).status, 429);
  assert.equal((await handler(post("accept", {}, { "x-demo-passcode": "judges-2026" }))).status, 429, "out of guesses: no oracle");
  assert.equal((await handler(post("accept", {}, { "x-demo-passcode": "judges-2026" }, "5.5.5.5"))).status, 200, "other IPs unaffected");
  assert.equal(w.writes().length, 1);
});
