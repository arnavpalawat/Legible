import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { CallToolRequestSchema, ListToolsRequestSchema } from "@modelcontextprotocol/sdk/types.js";
import { createBiltReplayServer, callKey, type Cassette, type WriteAttempt } from "../src/bilt-replay.ts";

// Fake Bilt upstream that counts the calls it receives.
async function fakeBilt() {
  const calls: string[] = [];
  let rateLimitNext = false;
  const s = new Server({ name: "fake-bilt", version: "0" }, { capabilities: { tools: {} } });
  s.setRequestHandler(ListToolsRequestSchema, async () => ({
    tools: [{ name: "get_points_balance", inputSchema: { type: "object" } }, { name: "make_reservation", inputSchema: { type: "object" } }],
  }));
  s.setRequestHandler(CallToolRequestSchema, async ({ params }) => {
    calls.push(params.name);
    if (rateLimitNext) { rateLimitNext = false; return { isError: true, content: [{ type: "text", text: "[RATE_LIMITED] retry_after_seconds=5" }] }; }
    return { content: [{ type: "text", text: JSON.stringify({ points: 1200, args: params.arguments }) }] };
  });
  const client = new Client({ name: "up", version: "0" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await s.connect(a); await client.connect(b);
  return { client, calls, rateLimit: () => { rateLimitNext = true; } };
}

async function connect(server: Server) {
  const client = new Client({ name: "agent", version: "0" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await server.connect(a); await client.connect(b);
  return client;
}
const text = (r: any) => r.content[0].text as string;

test("record saves reads, replay serves them without upstream", async () => {
  const up = await fakeBilt();
  const cassette: Cassette = { tools: [], calls: {} };
  let saves = 0;
  const rec = await connect(createBiltReplayServer({ mode: "record", upstream: up.client, cassette, save: () => saves++, minIntervalMs: 0 }));
  assert.equal((await rec.listTools()).tools.length, 2);
  const live = await rec.callTool({ name: "get_points_balance", arguments: { b: 1, a: 2 } });
  assert.match(text(live), /1200/);
  assert.deepEqual(up.calls, ["get_points_balance"]);
  assert.ok(saves >= 2);

  // Replay has no upstream at all; argument order doesn't matter.
  const rep = await connect(createBiltReplayServer({ mode: "replay", cassette: structuredClone(cassette) }));
  assert.equal((await rep.listTools()).tools.length, 2);
  assert.equal(text(await rep.callTool({ name: "get_points_balance", arguments: { a: 2, b: 1 } })), text(live));
  const miss = await rep.callTool({ name: "get_points_balance", arguments: { a: 3 } });
  assert.ok(miss.isError);
  assert.match(text(miss), /NOT_RECORDED/);
});

test("write tools never reach Bilt, in either mode, and are logged", async () => {
  const up = await fakeBilt();
  const writes: WriteAttempt[] = [];
  for (const mode of ["record", "replay"] as const) {
    const c = await connect(createBiltReplayServer({ mode, upstream: up.client, cassette: { tools: [], calls: {} }, onWrite: (w) => writes.push(w), minIntervalMs: 0 }));
    const r = await c.callTool({ name: "make_reservation", arguments: { venue: "x", party_size: 2 } });
    assert.match(text(r), /"mocked":true/);
  }
  assert.deepEqual(up.calls, []);
  assert.deepEqual(writes.map((w) => w.tool), ["make_reservation", "make_reservation"]);
});

test("an unknown action tool is mocked, not forwarded (fail closed)", async () => {
  const up = await fakeBilt();
  const writes: WriteAttempt[] = [];
  const c = await connect(createBiltReplayServer({ mode: "record", upstream: up.client, cassette: { tools: [], calls: {} }, onWrite: (w) => writes.push(w), minIntervalMs: 0 }));
  assert.match(text(await c.callTool({ name: "transfer_points", arguments: { to: "x" } })), /"mocked":true/);
  assert.match(text(await c.callTool({ name: "get_points_balance", arguments: {} })), /1200/);
  assert.deepEqual(up.calls, ["get_points_balance"]);
  assert.deepEqual(writes.map((w) => w.tool), ["transfer_points"]);
});

test("rate-limit errors aren't recorded, and upstream calls are spaced", async () => {
  const up = await fakeBilt();
  const cassette: Cassette = { tools: [], calls: {} };
  const rec = await connect(createBiltReplayServer({ mode: "record", upstream: up.client, cassette, minIntervalMs: 150 }));
  up.rateLimit();
  const t0 = Date.now();
  assert.ok((await rec.callTool({ name: "get_points_balance", arguments: {} })).isError);
  assert.equal(cassette.calls[callKey("get_points_balance", {})], undefined);
  await rec.callTool({ name: "get_points_balance", arguments: {} });
  assert.ok(Date.now() - t0 >= 150, "second upstream call waited for the interval");
  assert.ok(cassette.calls[callKey("get_points_balance", {})]);
  assert.throws(() => createBiltReplayServer({ mode: "record", cassette }), /upstream/);
});
