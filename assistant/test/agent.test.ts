import { test } from "node:test";
import assert from "node:assert/strict";
import type Anthropic from "@anthropic-ai/sdk";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { createBiltReplayServer, callKey, type WriteAttempt } from "@legible/mcp/src/bilt-replay.ts";
import { createAssistant, type PendingAction } from "../src/agent.ts";
import { mockCheckout } from "../src/checkout.ts";

// Scripted Claude: each call to stream() returns the next scripted turn and records the request.
type Block = { type: "text"; text: string } | { type: "tool_use"; id: string; name: string; input: unknown };
function fakeClaude(turns: { stop: string; content: Block[] }[]) {
  const requests: any[] = [];
  const anthropic = { beta: { messages: { stream: (req: any) => {
    requests.push(structuredClone(req));
    const t = turns.shift();
    if (!t) throw new Error("script ran out");
    const handlers: ((d: string) => void)[] = [];
    return {
      on: (_: string, cb: (d: string) => void) => { handlers.push(cb); },
      finalMessage: async () => {
        for (const b of t.content) if (b.type === "text") handlers.forEach((h) => h(b.text));
        return { content: t.content, stop_reason: t.stop };
      },
    };
  } } } } as unknown as Anthropic;
  return { anthropic, requests };
}
const use = (id: string, name: string, input: unknown = {}): Block => ({ type: "tool_use", id, name, input });

async function biltReplay(writes: WriteAttempt[]) {
  const cassette = {
    tools: [
      { name: "get_points_balance", inputSchema: { type: "object" as const } },
      { name: "make_reservation", inputSchema: { type: "object" as const } },
      { name: "transfer_points", inputSchema: { type: "object" as const } }, // a future action tool we don't know about
    ],
    calls: { [callKey("get_points_balance", {})]: { content: [{ type: "text" as const, text: '{"points":12000}' }] } },
  };
  const [a, b] = InMemoryTransport.createLinkedPair();
  await createBiltReplayServer({ mode: "replay", cassette, onWrite: (w) => writes.push(w) }).connect(a);
  const client = new Client({ name: "t", version: "0" });
  await client.connect(b);
  return client;
}
const catalog = mockCheckout("Demo", [{ id: "pan", name: "Pan", price_cents: 3000 }, { id: "pot", name: "Pot", price_cents: 4500 }]);

test("reads Bilt, builds a cart, and starts checkout only after the member confirms", async () => {
  const { anthropic, requests } = fakeClaude([
    { stop: "tool_use", content: [use("t1", "get_points_balance"), use("t2", "list_catalog")] },
    { stop: "tool_use", content: [use("t3", "add_to_cart", { item_id: "pan", quantity: 2 }), use("t4", "add_to_cart", { item_id: "nope", quantity: 1 })] },
    { stop: "tool_use", content: [use("t5", "start_checkout")] },
    { stop: "end_turn", content: [{ type: "text", text: "Checkout is ready for you to review." }] },
  ]);
  const confirms: PendingAction[] = [];
  const sessions: string[] = [];
  let streamed = "";
  const a = await createAssistant({
    anthropic, bilt: await biltReplay([]), checkout: catalog,
    confirm: async (p) => { confirms.push(p); return true; },
    onCheckout: (s) => sessions.push(s.sessionId), onText: (d) => { streamed += d; },
  });

  assert.equal(await a.send("Stock my kitchen under $100"), "Checkout is ready for you to review.");
  assert.equal(streamed, "Checkout is ready for you to review.");

  // Both results of a parallel turn go back in one user message.
  const second = requests[1].messages;
  const results = second[second.length - 1].content;
  assert.deepEqual(results.map((r: any) => r.tool_use_id), ["t1", "t2"]);
  assert.match(results[0].content, /12000/);

  // Unknown catalog item is an error result, the real one lands in the cart.
  const third = requests[2].messages.at(-1).content;
  assert.equal(third[1].is_error, true);
  assert.equal(a.cart().total, "$60.00");

  assert.deepEqual(confirms.map((c) => c.tool), ["start_checkout"]);
  assert.match(confirms[0].summary, /\$60\.00/);
  assert.equal(sessions.length, 1);
  // The handoff token never reaches the model.
  assert.doesNotMatch(JSON.stringify(requests.at(-1).messages), /cst_/);

  // Request shape: cached, fallbacks on, tool list sorted and stable.
  assert.deepEqual(requests[0].cache_control, { type: "ephemeral" });
  assert.equal(requests[0].fallbacks, "default");
  assert.deepEqual(requests[0].tools.map((t: any) => t.name), requests[3].tools.map((t: any) => t.name));
});

test("write tools wait for the member: declined never reaches Bilt, approved does", async () => {
  const writes: WriteAttempt[] = [];
  const { anthropic, requests } = fakeClaude([
    { stop: "tool_use", content: [use("w1", "make_reservation", { venue: "x" })] },
    { stop: "end_turn", content: [{ type: "text", text: "OK, I won't book it." }] },
    { stop: "tool_use", content: [use("w2", "make_reservation", { venue: "x" })] },
    { stop: "end_turn", content: [{ type: "text", text: "Booked." }] },
  ]);
  const answers = [false, true];
  const a = await createAssistant({ anthropic, bilt: await biltReplay(writes), checkout: catalog, confirm: async () => answers.shift()! });

  await a.send("Book dinner");
  assert.equal(writes.length, 0);
  assert.equal(requests[1].messages.at(-1).content[0].is_error, true);

  await a.send("Actually yes, book it");
  assert.equal(writes.length, 1);
  assert.equal(writes[0].tool, "make_reservation");
});

test("an unknown Bilt tool asks first (fail closed); reads don't", async () => {
  const { anthropic, requests } = fakeClaude([
    { stop: "tool_use", content: [use("u1", "transfer_points", { to: "x" }), use("u2", "get_points_balance")] },
    { stop: "end_turn", content: [{ type: "text", text: "ok" }] },
  ]);
  const asked: string[] = [];
  const a = await createAssistant({ anthropic, bilt: await biltReplay([]), checkout: catalog, confirm: async (p) => { asked.push(p.tool); return false; } });
  await a.send("move my points");
  assert.deepEqual(asked, ["transfer_points"]);
  const results = requests[1].messages.at(-1).content;
  assert.match(results[0].content, /declined/);
  assert.match(results[1].content, /12000/);
});

test("checkout_status reports unpaid until Bilt says paid, and errors before any checkout", async () => {
  const { anthropic, requests } = fakeClaude([
    { stop: "tool_use", content: [use("s0", "checkout_status")] },
    { stop: "tool_use", content: [use("s1", "add_to_cart", { item_id: "pan", quantity: 1 }), use("s2", "start_checkout")] },
    { stop: "tool_use", content: [use("s3", "checkout_status")] },
    { stop: "end_turn", content: [{ type: "text", text: "Not paid yet." }] },
  ]);
  const a = await createAssistant({ anthropic, bilt: await biltReplay([]), checkout: catalog, confirm: async () => true });
  await a.send("buy a pan, then tell me if it went through");
  assert.equal(requests[1].messages.at(-1).content[0].is_error, true);
  const status = JSON.parse(requests[3].messages.at(-1).content[0].content);
  assert.equal(status.paid, false);
  assert.equal(status.status, "OPEN");
});

test("checkout declined or with an empty cart does not open a session", async () => {
  const { anthropic, requests } = fakeClaude([
    { stop: "tool_use", content: [use("c1", "start_checkout")] },
    { stop: "tool_use", content: [use("c2", "add_to_cart", { item_id: "pot", quantity: 1 }), use("c3", "start_checkout")] },
    { stop: "end_turn", content: [{ type: "text", text: "No problem." }] },
  ]);
  let opened = 0;
  const a = await createAssistant({ anthropic, bilt: await biltReplay([]), checkout: catalog, confirm: async () => false, onCheckout: () => opened++ });
  await a.send("checkout");
  assert.match(requests[1].messages.at(-1).content[0].content, /empty/);
  assert.match(requests[2].messages.at(-1).content[1].content, /declined/);
  assert.equal(opened, 0);
});
