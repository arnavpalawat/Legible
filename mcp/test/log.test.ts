import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { handle } from "../src/handler.ts";
import { createWhop } from "../src/whop.ts";
import { consoleSink, fileSink, logArgs, runIdFrom, type CallLog } from "../src/log.ts";

const api: Record<string, unknown> = {
  "/companies/acme": { id: "biz_acme", title: "Acme", route: "acme", description: "We teach things." },
  "/products?account_id=biz_acme": { data: [{ id: "prod_1", title: "Course", route: "c", headline: null, description: "Video",
    member_count: 0, average_review_rating: 0, published_reviews_count: 0, default_variant: { id: "plan_1" } }] },
};
const whop = createWhop((async (input: string | URL) => {
  const u = new URL(String(input));
  const q = [...u.searchParams].filter(([k]) => k !== "first").map(([k, v]) => `${k}=${v}`).join("&");
  const key = u.pathname.replace("/api/v1", "") + (q ? `?${q}` : "");
  return key in api ? Response.json(api[key]) : new Response("not found", { status: 404 });
}) as typeof fetch, undefined);

async function session(path: string, headers: Record<string, string> = {}) {
  const lines: CallLog[] = [];
  const client = new Client({ name: "t", version: "0" });
  await client.connect(new StreamableHTTPClientTransport(new URL(`http://t${path}`), {
    requestInit: { headers },
    fetch: ((url: string | URL, init?: RequestInit) => handle(new Request(url, init), whop, { log: (e) => lines.push(e) })) as typeof fetch,
  }));
  return { lines, call: (name: string, args: Record<string, unknown> = {}) => client.callTool({ name, arguments: args }) };
}

test("run id comes from x-run-id, else ?run_id=, and is sanitized", () => {
  const req = (h: Record<string, string>, q = "") => new Request(`http://t/mcp/acme${q}`, { headers: h });
  assert.equal(runIdFrom(req({ "x-run-id": "run-42:a.b" })), "run-42:a.b");
  assert.equal(runIdFrom(req({}, "?run_id=q1")), "q1");
  assert.equal(runIdFrom(req({ "x-run-id": "h1" }, "?run_id=q1")), "h1");
  assert.equal(runIdFrom(req({})), null);
  assert.equal(runIdFrom(req({ "x-run-id": "a b\"}{" })), "a_b___");
  assert.equal(runIdFrom(req({ "x-run-id": "x".repeat(500) }))!.length, 128);
});

test("logged args mask emails and long numbers, and cap length", () => {
  assert.deepEqual(logArgs({ query: "course for jo.doe@mail.com call +1 415 555 0100", limit: 5 }),
    { query: "course for [email] call [number]", limit: 5 });
  assert.deepEqual(logArgs({ product_id: "prod_vxb1wXRY4lFwI" }), { product_id: "prod_vxb1wXRY4lFwI" });
  assert.equal((logArgs({ query: "a".repeat(500) }).query as string).length, 201);
});

test("member balances the agent passes on (points, Bilt Cash, credit) never reach the log", () => {
  assert.deepEqual(logArgs({ plan_id: "plan_1", points: 200, available_points: 5000, bilt_cash_usd: 5, available_bilt_cash_usd: 1234.56, card_available_usd: "$2,500" }),
    { plan_id: "plan_1", points: 200, available_points: "[member]", bilt_cash_usd: "[member]", available_bilt_cash_usd: "[member]", card_available_usd: "[member]" });
});

test("every tool call writes one line: run id, store, tool, args, size, latency, error, time", async () => {
  const { lines, call } = await session("/mcp/acme", { "x-run-id": "run-7", authorization: "Bearer sk_secret", cookie: "s=1" });
  await call("search_products", { query: "video" });
  await call("list_plans", { product_id: "prod_missing" });
  await call("get_policies");
  assert.equal(lines.length, 3);

  const [search, missing, policies] = lines;
  assert.deepEqual(Object.keys(search), ["ts", "run_id", "store", "tool", "args", "result_bytes", "latency_ms", "error"]);
  assert.equal(search.run_id, "run-7");
  assert.equal(search.store, "acme");
  assert.equal(search.tool, "search_products");
  assert.deepEqual(search.args, { query: "video" });
  assert.ok(search.result_bytes > 50);
  assert.ok(search.latency_ms >= 0);
  assert.equal(search.error, null);
  assert.ok(!Number.isNaN(Date.parse(search.ts)));

  assert.match(missing.error!, /No product prod_missing/);
  assert.deepEqual(policies.args, {});
  const all = JSON.stringify(lines);
  assert.ok(!all.includes("sk_secret") && !all.includes("s=1"), "no other headers are logged");
});

test("run id from the query string; a store that fails to load is logged as an error", async () => {
  const { lines, call } = await session("/mcp/nostore?run_id=q-9");
  await call("search_products");
  assert.equal(lines[0].run_id, "q-9");
  assert.equal(lines[0].store, "nostore");
  assert.match(lines[0].error!, /No Whop store with route "nostore"/);
  assert.equal(lines[0].result_bytes, Buffer.byteLength(lines[0].error!));
});

test("console sink prints MCPLOG {json}; file sink appends JSONL", () => {
  const entry: CallLog = { ts: "2026-12-12T00:00:00.000Z", run_id: "r", store: "acme", tool: "get_policies", args: {},
    result_bytes: 10, latency_ms: 3, error: null };
  const printed: string[] = [];
  const orig = console.log;
  console.log = (s: string) => printed.push(s);
  try { consoleSink(entry); } finally { console.log = orig; }
  assert.equal(printed[0], `MCPLOG ${JSON.stringify(entry)}`);

  const file = join(mkdtempSync(join(tmpdir(), "mcplog-")), "calls.jsonl");
  fileSink(file)(entry);
  fileSink(file)({ ...entry, tool: "search_products" });
  const rows = readFileSync(file, "utf8").trim().split("\n").map((l) => JSON.parse(l));
  assert.deepEqual(rows.map((r) => r.tool), ["get_policies", "search_products"]);
});
