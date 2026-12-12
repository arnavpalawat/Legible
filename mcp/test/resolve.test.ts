import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { handle } from "../src/handler.ts";
import { createWhop } from "../src/whop.ts";
import { createResolver, parseStoreRef } from "../src/resolve.ts";

// Modeled on Polly's stores (Dec 12): the whop.site subdomain is not the whop.com route.
const company = (id: string, route: string, title = route) => ({ id, route, title, description: `${title} store` });
const product = (id: string, title: string) => ({
  id, title, route: title.toLowerCase().replace(/ /g, "-"), headline: null, description: title, member_count: 0,
  average_review_rating: 0, published_reviews_count: 0, default_variant: { id: `plan_${id}` },
});
const api: Record<string, unknown> = {
  // The bare route is somebody else's, empty company.
  "/companies/glowup-fitness": company("biz_other1", "glowup-fitness"),
  "/products?account_id=biz_other1": { data: [] },
  "/companies/glowup-fitness-319b": company("biz_glow", "glowup-fitness-319b", "GlowUp Fitness"),
  "/companies/biz_glow": company("biz_glow", "glowup-fitness-319b", "GlowUp Fitness"),
  "/products?account_id=biz_glow": { data: [product("prod_starter", "Starter Plan"), product("prod_premium", "Premium Transformation")] },
  "/companies/cryptovault-signals-99f7": company("biz_crypto", "cryptovault-signals-99f7"),
  "/products?account_id=biz_crypto": { data: [product("prod_zeta", "Zeta Pro")] },
  "/companies/biz_scopeonly": company("biz_scopeonly", "scope-only-1a2b"),
  "/companies/empty-store": company("biz_empty", "empty-store"),
  "/products?account_id=biz_empty": { data: [] },
  // designforge-pro: the bare route doesn't exist at all.
  "/companies/designforge-pro-2627": company("biz_design", "designforge-pro-2627"),
  "/products?account_id=biz_design": { data: [product("prod_team", "Team")] },
};
const sites: Record<string, string> = {
  "glowup-fitness": `<html><a href="https://whop.com/glowup-fitness-319b/starter-plan-cb/">Join</a>
    <a href="https://whop.com/glowup-fitness-319b/premium-transformation/">Join</a>
    <a href="https://whop.com/checkout/plan_x">x</a><a href="https://whop.com/discover/">More on Whop</a></html>`,
  "designforge-pro": `<a href="https://whop.com/designforge-pro-2627/team/">Team</a>`,
  // Plan links live only in the JS bundle, as on cryptovault-signals.whop.site.
  "cryptovault-signals": `<html><link rel="modulepreload" href="/assets/index-AAA.js">
    <link rel="modulepreload" href="/assets/routes-BBB.js"><script src="/assets/index-AAA.js"></script>
    <a href="#plans">Plans</a></html>`,
  "cryptovault-signals/assets/routes-BBB.js": `const a="https://whop.com/cryptovault-signals-99f7/zeta-pro";`,
  "cryptovault-signals/assets/index-AAA.js": `console.log("app")`,
  // No whop.com links anywhere; only the page's company id.
  "scope-only": `<script>whop.setScope("biz_scopeonly");whop.track("page");</script>`,
  // Links a partner's store more often than its own; the page's company id settles it.
  "partner-heavy": `<script>whop.setScope("biz_glow")</script>${'<a href="https://whop.com/partner-co/x/">p</a>'.repeat(3)}
    <a href="https://whop.com/glowup-fitness-319b/starter/">own</a>`,
};
const redirects: Record<string, string> = {
  "hop": "https://glowup-fitness.whop.site/",
  "offsite": "http://169.254.169.254/latest/",
};

function fakeWhop() {
  const hits: string[] = [];
  const fetchImpl = (async (input: string | URL) => {
    const u = new URL(String(input));
    hits.push(u.host + u.pathname);
    if (u.host.endsWith(".whop.site")) {
      const key = u.host.replace(".whop.site", "") + (u.pathname === "/" ? "" : u.pathname);
      if (key in redirects) return new Response(null, { status: 302, headers: { location: redirects[key] } });
      return key in sites ? new Response(sites[key]) : new Response("Nothing here yet", { status: 404 });
    }
    const q = [...u.searchParams].filter(([k]) => !["first", "order"].includes(k)).map(([k, v]) => `${k}=${v}`).join("&");
    const key = u.pathname.replace("/api/v1", "") + (q ? `?${q}` : "");
    return key in api ? Response.json(api[key]) : new Response("not found", { status: 404 });
  }) as typeof fetch;
  return { hits, whop: createWhop(fetchImpl, undefined) };
}

async function connect(whop: ReturnType<typeof createWhop>, ref: string) {
  const client = new Client({ name: "t", version: "0" });
  await client.connect(new StreamableHTTPClientTransport(new URL(`http://t/mcp/${ref}`), {
    fetch: ((url: string | URL, init?: RequestInit) => handle(new Request(url, init), whop)) as typeof fetch,
  }));
  return async (name: string, args: Record<string, unknown> = {}) => {
    const r = (await client.callTool({ name, arguments: args })) as { content: { text: string }[]; isError?: boolean };
    return { isError: !!r.isError, text: r.content[0].text };
  };
}
const titles = (text: string) => JSON.parse(text).products.map((p: { title: string }) => p.title);

test("parses routes, whop.site hosts and biz ids, and nothing else", () => {
  assert.deepEqual(parseStoreRef("Glowup-Fitness-319b"), { kind: "route", route: "glowup-fitness-319b", key: "glowup-fitness-319b" });
  assert.deepEqual(parseStoreRef("GlowUp-Fitness.whop.site"), { kind: "site", sub: "glowup-fitness", key: "glowup-fitness.whop.site" });
  assert.deepEqual(parseStoreRef("biz_KE4aDla9ydXmoe"), { kind: "biz", id: "biz_KE4aDla9ydXmoe", key: "biz_KE4aDla9ydXmoe" });
  for (const bad of ["evil.com", "a.b.whop.site", "-x.whop.site", "x..whop.site", "..", "a%2Fb", ""]) {
    assert.equal(parseStoreRef(bad), null, bad);
  }
});

test("a whop.site resolves through its whop.com links, its JS bundle, or its company id", async () => {
  const { whop, hits } = fakeWhop();
  const r = createResolver(whop);
  assert.equal(await r.site("glowup-fitness"), "glowup-fitness-319b");
  assert.equal(await r.site("cryptovault-signals"), "cryptovault-signals-99f7");
  assert.ok(hits.includes("cryptovault-signals.whop.site/assets/routes-BBB.js"));
  assert.ok(!hits.includes("cryptovault-signals.whop.site/assets/index-AAA.js"), "routes-* bundle is read first");
  assert.equal(await r.site("scope-only"), "scope-only-1a2b");
  assert.equal(await r.site("no-such-site"), null);
  assert.equal(await r.site("partner-heavy"), "glowup-fitness-319b");
  assert.equal(await r.site("hop"), "glowup-fitness-319b", "redirects within whop.site are followed");
  assert.equal(await r.site("offsite"), null, "redirects off whop.site are not");
  assert.ok(!hits.some((h) => h.startsWith("169.254")));
  const before = hits.length;
  await r.site("glowup-fitness");
  await r.site("cryptovault-signals");
  assert.equal(hits.length, before, "resolutions are cached");
});

test("/mcp/<sub>.whop.site and /mcp/biz_<id> serve the right store", async () => {
  const { whop } = fakeWhop();
  assert.deepEqual(titles((await (await connect(whop, "glowup-fitness.whop.site"))("search_products")).text),
    ["Starter Plan", "Premium Transformation"]);
  assert.deepEqual(titles((await (await connect(whop, "cryptovault-signals.whop.site"))("search_products")).text), ["Zeta Pro"]);
  assert.deepEqual(titles((await (await connect(whop, "biz_glow"))("search_products")).text),
    ["Starter Plan", "Premium Transformation"]);

  const md = await (await handle(new Request("http://t/mcp/glowup-fitness.whop.site/agents.md"), whop)).text();
  assert.match(md, /^# GlowUp Fitness/);
  assert.match(md, /Endpoint:\*\* http:\/\/t\/mcp\/glowup-fitness\.whop\.site/);
  assert.match(md, /whop\.com route:\*\* http:\/\/t\/mcp\/glowup-fitness-319b/);
});

test("a route that is really someone else's store says which endpoint to use", async () => {
  const { whop } = fakeWhop();
  const empty = await (await connect(whop, "glowup-fitness"))("search_products");
  assert.ok(empty.isError);
  assert.match(empty.text, /glowup-fitness\.whop\.site sells under the Whop route "glowup-fitness-319b": use http:\/\/t\/mcp\/glowup-fitness-319b/);

  const missing = await (await connect(whop, "designforge-pro"))("search_products");
  assert.ok(missing.isError);
  assert.match(missing.text, /No Whop store with route "designforge-pro"\. .*use http:\/\/t\/mcp\/designforge-pro-2627/);

  const res = await handle(new Request("http://t/mcp/glowup-fitness/agents.md"), whop);
  assert.equal(res.status, 404);
  assert.match(await res.text(), /glowup-fitness-319b/);
});

test("an empty store with no conflicting site stays an empty store; unknown refs are clear errors", async () => {
  const { whop } = fakeWhop();
  assert.equal(JSON.parse((await (await connect(whop, "empty-store"))("search_products")).text).total_matches, 0);
  const nosite = await (await connect(whop, "no-such-site.whop.site"))("search_products");
  assert.ok(nosite.isError);
  assert.match(nosite.text, /Couldn't find a Whop store behind no-such-site\.whop\.site/);
  const nobiz = await (await connect(whop, "biz_nope1234"))("search_products");
  assert.match(nobiz.text, /No Whop company biz_nope1234/);
  assert.equal((await handle(new Request("http://t/mcp/evil.com"), whop)).status, 404);
});
