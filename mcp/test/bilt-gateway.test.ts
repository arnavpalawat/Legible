import { test } from "node:test";
import assert from "node:assert/strict";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import type { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { callKey, type Cassette } from "../src/bilt-replay.ts";
import {
  createBiltGatewayServer, gatewayHttpHandler, parseVariant, variantBDescription, VARIANT_B_DESCRIPTIONS,
  type GatewayEvent, type GatewayTool,
} from "../src/bilt-gateway.ts";

const cassette = (): Cassette => ({
  tools: [
    { name: "get_points_balance", description: "Get points.", inputSchema: { type: "object" } },
    { name: "get_rent_balance", description: "Rent owed.", inputSchema: { type: "object" } },
    { name: "make_reservation", description: "Make a reservation.", inputSchema: { type: "object" } },
    { name: "transfer_points", description: "Move points.", inputSchema: { type: "object" } }, // unknown action tool
  ],
  calls: { [callKey("get_points_balance", {})]: { content: [{ type: "text", text: '{"points":12000}' }] } },
});

async function connect(server: Server) {
  const client = new Client({ name: "agent", version: "0" });
  const [a, b] = InMemoryTransport.createLinkedPair();
  await server.connect(a); await client.connect(b);
  return client;
}
const text = (r: any) => r.content[0].text as string;

test("variant A serves Bilt's tools exactly as recorded", async () => {
  const c = cassette();
  const a = await connect(createBiltGatewayServer({ variant: "A", cassette: c }));
  const { tools } = await a.listTools();
  assert.deepEqual(tools.map((t) => [t.name, t.description]), c.tools.map((t) => [t.name, t.description]));
  assert.equal(text(await a.callTool({ name: "get_points_balance", arguments: {} })), '{"points":12000}');
  const miss = await a.callTool({ name: "get_points_balance", arguments: { x: 1 } });
  assert.ok(miss.isError); assert.match(text(miss), /NOT_RECORDED/);
  assert.match(text(await a.callTool({ name: "quote_points_value", arguments: { points: 1 } })), /UNKNOWN_TOOL/, "A has no quote tool");
});

test("variant B rewrites descriptions visibly and adds the mock quote tool", async () => {
  const b = await connect(createBiltGatewayServer({ variant: "B", cassette: cassette() }));
  const tools = Object.fromEntries((await b.listTools()).tools.map((t) => [t.name, t]));
  assert.deepEqual(Object.keys(tools).sort(), ["get_points_balance", "get_rent_balance", "make_reservation", "quote_points_value", "transfer_points"]);
  assert.equal(tools.make_reservation.description, VARIANT_B_DESCRIPTIONS.make_reservation);
  assert.match(tools.get_points_balance.description!, /^Read-only\. Get points\. .*quote_points_value \(mock data\)/);
  assert.match(tools.get_rent_balance.description!, /Rent payments and autopay changes aren't available/);
  assert.match(tools.transfer_points.description!, /confirm with the member before calling/);
  assert.match(tools.quote_points_value.description!, /^MOCK, dummy data\./);
  assert.equal(tools.quote_points_value.annotations?.readOnlyHint, true);

  const q = JSON.parse(text(await b.callTool({ name: "quote_points_value", arguments: { points: 12000, amount_usd: 60 } })));
  assert.equal(q.mock, true); assert.equal(q.dummy_data, true); assert.match(q.label, /DUMMY DATA/);
  assert.equal(q.estimated_value, "$150.00");
  assert.equal(q.points_needed, 4800);
  assert.equal(q.points_cover_amount, true);
  assert.ok((await b.callTool({ name: "quote_points_value", arguments: {} })).isError);
  // Recorded reads are served the same in both variants.
  assert.equal(text(await b.callTool({ name: "get_points_balance", arguments: {} })), '{"points":12000}');
});

test("writes are mocked and logged as would-have in both variants; every call is logged", async () => {
  const events: GatewayEvent[] = [];
  for (const variant of ["A", "B"] as const) {
    const c = await connect(createBiltGatewayServer({ variant, cassette: cassette(), onEvent: (e) => events.push(e) }));
    for (const name of ["make_reservation", "transfer_points"]) {
      assert.match(text(await c.callTool({ name, arguments: { venue: "x" } })), /"mocked":true/);
    }
  }
  const would = events.filter((e) => e.kind === "would_have");
  assert.deepEqual(would.map((e) => `${e.variant}:${e.tool}`), ["A:make_reservation", "A:transfer_points", "B:make_reservation", "B:transfer_points"]);
  assert.deepEqual(would[0].args, { venue: "x" });
  assert.equal(events.filter((e) => e.kind === "call").length, 4);
});

test("gateway tools are served in both variants and shadow a Bilt tool of the same name", async () => {
  const extra: GatewayTool = {
    tool: { name: "get_points_balance", description: "ours", inputSchema: { type: "object" } },
    run: async () => ({ content: [{ type: "text", text: "from gateway" }] }),
  };
  for (const variant of ["A", "B"] as const) {
    const c = await connect(createBiltGatewayServer({ variant, cassette: cassette(), extraTools: [extra] }));
    const named = (await c.listTools()).tools.filter((t) => t.name === "get_points_balance");
    assert.equal(named.length, 1); assert.equal(named[0].description, "ours");
    assert.equal(text(await c.callTool({ name: "get_points_balance", arguments: {} })), "from gateway");
  }
});

test("the HTTP path selects the variant; other paths fall through", async () => {
  const c = cassette();
  const handle = gatewayHttpHandler({
    serverFor: (variant) => createBiltGatewayServer({ variant, cassette: c }),
    fallback: async (req) => (new URL(req.url).pathname === "/ping" ? new Response("pong") : undefined),
  });
  const names = async (path: string) => {
    const client = new Client({ name: "t", version: "0" });
    await client.connect(new StreamableHTTPClientTransport(new URL(`http://gw${path}`), {
      fetch: ((u: string | URL, init?: RequestInit) => handle(new Request(u, init))) as typeof fetch,
    }));
    return (await client.listTools()).tools.map((t) => t.name);
  };
  assert.ok(!(await names("/bilt/a")).includes("quote_points_value"));
  assert.ok((await names("/bilt/B")).includes("quote_points_value"));
  assert.equal(await (await handle(new Request("http://gw/ping"))).text(), "pong");
  assert.equal((await handle(new Request("http://gw/bilt/c"))).status, 404);
  assert.equal(parseVariant(" b "), "B"); assert.equal(parseVariant("x"), undefined);
  assert.match(variantBDescription({ name: "list_trips", inputSchema: { type: "object" } }), /^Read-only\. List trips\./);
});
