// The Bilt home concierge: Claude + the Bilt Member MCP's tools + a cart and checkout handoff.
// Manual tool loop (not the tool runner) because every action that changes something waits for the member's OK.
import Anthropic from "@anthropic-ai/sdk";
import type { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { randomUUID } from "node:crypto";
import { z } from "zod";
import { isReadTool } from "@legible/mcp/src/bilt-replay.ts";
import { BiltCheckoutError, type CartLine, type CheckoutProvider, type CheckoutSession, type OrderKey } from "./checkout.ts";

type Param = Anthropic.Beta.Messages.BetaMessageParam;
type Tool = Anthropic.Beta.Messages.BetaTool;
type ToolResult = Anthropic.Beta.Messages.BetaToolResultBlockParam;
type ToolUse = Anthropic.Beta.Messages.BetaToolUseBlock;

// kind "bilt": a Bilt Member MCP action (a known write, or any tool not clearly a read). kind "checkout": opening a Bilt Checkout session.
export interface PendingAction { kind: "bilt" | "checkout"; tool: string; input: unknown; summary: string }
export interface ToolEvent { id: string; name: string; input: unknown; text?: string; isError?: boolean }
export interface CartView {
  merchant: string;
  lines: { item_id: string; name: string; category?: string; quantity: number; unit_price: string; line_total: string; line_total_cents: number }[];
  total: string;
  total_cents: number;
}
// What a started checkout was for. Re-posting the same order key mints a fresh launch code for the same session (Bilt docs).
export interface CheckoutStart { order: OrderKey; lines: CartLine[] }

export interface AssistantDeps {
  anthropic: Anthropic;
  bilt: Pick<Client, "listTools" | "callTool">;   // connected to the Bilt Member MCP (live or replay)
  checkout: CheckoutProvider;
  confirm: (action: PendingAction) => Promise<boolean>;
  onText?: (delta: string) => void;
  onCheckout?: (session: CheckoutSession, start: CheckoutStart) => void;
  onToolStart?: (e: ToolEvent) => void;
  onToolEnd?: (e: ToolEvent) => void;
  onCart?: (cart: CartView) => void;
  systemNote?: string;                            // appended to the system prompt, e.g. that Bilt data is a replay
  model?: string;
  memberRef?: string;                             // stable integratorCustomerId for checkout sessions
}

const MAX_STEPS = 25; // tool rounds per member message, so a looping model can't run forever

const SYSTEM = `You are a home concierge for a Bilt member. You work through the member's Bilt account (Bilt Member tools) and a home-goods shop whose cart you hand to Bilt Checkout.
This is a concept built for the Bilt hackathon track; you are not Bilt itself.

How to work:
- Start from the member's real context. Read what you need once: home (get_all_units), points and tier (get_loyalty_user), Bilt Cash with its expiry rows (get_bilt_cash_info with balance_only: true), cards (get_bilt_cards). Don't re-read what you already have.
- Dining near home: search with omnisearch (categories ["DINING"], location_name = the member's home city and state). Prefer the strongest Bilt points offer, but check live availability (get_reservation_availability) before proposing a venue. Some venues can't be booked through Bilt (error_code UNSUPPORTED_PLATFORM): say so briefly and try the next one. Propose one specific slot with the party size.
- Booking: call make_reservation only when the member wants that slot booked. The app shows the member the exact reservation and asks for their OK; you never ask for a typed "yes" yourself. Say a table is booked only if the result says success: true and gives a reservation. If the slot's booking_method is "redirect", tell the member they finish the booking on the slot's booking link.
- Shopping: only items from list_catalog, never invented products or prices. If the member gives one budget for the whole plan, apply it to the cart (the restaurant bill is paid at the restaurant) and say so. Show the cart total before checkout.
- Checkout is a handoff: call start_checkout, the member confirms in the app, then reviews and pays on Bilt's hosted checkout page with their own payment method. You never pay. Say it is paid only if checkout_status returns paid: true.
- Bilt Cash and points: tell the member what Bilt Cash expires soonest. You can't apply Bilt Cash or points yourself; whether any applies is decided on Bilt's checkout page, so don't promise it.
- If a Bilt result says success: false, explain the error_code plainly. On [RATE_LIMITED], wait and say so.
- If something the member asks for isn't possible with these tools, say what's missing.
Keep replies short and concrete: a few lines, not essays.`;

const localTools: Tool[] = [
  { name: "list_catalog", description: "List the home shop's items with prices and categories. Only these can go in the cart.",
    input_schema: { type: "object", properties: {} } },
  { name: "add_to_cart", description: "Add an item from the catalog to the cart, or change its quantity.",
    input_schema: { type: "object", properties: { item_id: { type: "string" }, quantity: { type: "integer", minimum: 1 } }, required: ["item_id", "quantity"] } },
  { name: "remove_from_cart", description: "Remove an item from the cart.",
    input_schema: { type: "object", properties: { item_id: { type: "string" } }, required: ["item_id"] } },
  { name: "view_cart", description: "Show the cart and its total.", input_schema: { type: "object", properties: {} } },
  { name: "start_checkout", description: "Hand the cart to Bilt Checkout, where the member reviews and pays. The app asks the member to confirm first.",
    input_schema: { type: "object", properties: {} } },
  { name: "checkout_status", description: "Check whether the member has paid for the checkout started in this conversation.",
    input_schema: { type: "object", properties: {} } },
];

const AddInput = z.object({ item_id: z.string(), quantity: z.number().int().min(1).max(99) });
const RemoveInput = z.object({ item_id: z.string() });
export const dollars = (cents: number) => `$${(cents / 100).toFixed(2)}`;

// Deep-frozen copy: what the member approves is exactly what gets sent.
function frozenCopy<T>(v: T): T {
  const c = structuredClone(v);
  const freeze = (x: unknown) => { if (x && typeof x === "object") { Object.values(x).forEach(freeze); Object.freeze(x); } };
  freeze(c);
  return c;
}

export async function createAssistant(deps: AssistantDeps) {
  const { anthropic, bilt, checkout } = deps;
  const cart = new Map<string, CartLine>();
  let lastSessionId: string | undefined;
  const messages: Param[] = [];
  // The model has no clock; the date is fixed per conversation so the prompt stays cacheable.
  const system = `${SYSTEM}\nToday is ${new Date().toLocaleDateString("en-US", { weekday: "long", year: "numeric", month: "long", day: "numeric" })}.${deps.systemNote ? `\n${deps.systemNote}` : ""}`;

  // Sorted so the tool list is byte-identical every request and stays prompt-cached.
  const listed = (await bilt.listTools()).tools;
  const biltTools: Tool[] = listed
    .map((t) => ({ name: t.name, description: t.description ?? "", input_schema: t.inputSchema as Tool["input_schema"] }))
    .sort((a, b) => a.name.localeCompare(b.name));
  const biltNames = new Set(biltTools.map((t) => t.name));
  // Fail closed: a Bilt tool skips confirmation only if it reads, by annotation or a read-style name.
  // A new action tool Bilt adds later therefore asks first, even though it isn't one of the six known write tools.
  const readOnly = new Set(listed.filter(isReadTool).map((t) => t.name));
  const tools = [...biltTools, ...localTools];

  const cartView = (): CartView => {
    const lines = [...cart.values()].map((l) => ({
      item_id: l.item.id, name: l.item.name, category: l.item.category, quantity: l.quantity,
      unit_price: dollars(l.item.price_cents), line_total: dollars(l.item.price_cents * l.quantity), line_total_cents: l.item.price_cents * l.quantity,
    }));
    const total = lines.reduce((s, l) => s + l.line_total_cents, 0);
    return { merchant: checkout.merchant, lines, total: dollars(total), total_cents: total };
  };
  const cartChanged = () => { const v = cartView(); deps.onCart?.(v); return v; };

  async function runLocal(name: string, input: unknown): Promise<{ text: string; isError?: boolean }> {
    switch (name) {
      case "list_catalog": {
        const items = await checkout.catalog();
        return { text: JSON.stringify({ merchant: checkout.merchant, items: items.map((i) => ({ ...i, price: dollars(i.price_cents) })) }) };
      }
      case "add_to_cart": {
        const p = AddInput.safeParse(input);
        if (!p.success) return { text: `Invalid input: ${p.error.message}`, isError: true };
        const item = (await checkout.catalog()).find((i) => i.id === p.data.item_id);
        if (!item) return { text: `No item ${p.data.item_id} in the catalog. Call list_catalog.`, isError: true };
        cart.set(item.id, { item, quantity: p.data.quantity });
        return { text: JSON.stringify(cartChanged()) };
      }
      case "remove_from_cart": {
        const p = RemoveInput.safeParse(input);
        if (!p.success) return { text: `Invalid input: ${p.error.message}`, isError: true };
        cart.delete(p.data.item_id);
        return { text: JSON.stringify(cartChanged()) };
      }
      case "view_cart":
        return { text: JSON.stringify(cartView()) };
      case "start_checkout": {
        // Snapshot the cart: the session is opened for exactly what the member approved.
        const lines = [...cart.values()].map((l) => ({ item: { ...l.item }, quantity: l.quantity }));
        const view = cartView();
        if (!lines.length) return { text: "The cart is empty.", isError: true };
        const ok = await deps.confirm({ kind: "checkout", tool: name, input: frozenCopy(view), summary: `Open Bilt checkout at ${view.merchant} for ${view.total}` });
        if (!ok) return { text: "The member declined to start checkout.", isError: true };
        const order: OrderKey = { idempotencyKey: randomUUID(), orderId: `legible-${randomUUID()}` };
        const session = await checkout.createSession(lines, deps.memberRef ?? "local-member", order);
        lastSessionId = session.sessionId;
        deps.onCheckout?.(session, { order, lines });
        // The checkout URL holds a one-time launch code: it goes to the app, never to the model.
        return { text: JSON.stringify({ checkout_session: session.sessionId, expires_at: session.expiresAt, mock: session.mock, total: view.total,
          note: "Bilt's checkout page is ready for the member to review and pay. Payment has not happened yet." }) };
      }
      case "checkout_status": {
        if (!lastSessionId) return { text: "No checkout has been started in this conversation.", isError: true };
        return { text: JSON.stringify(await checkout.status(lastSessionId)) };
      }
    }
    return { text: `Unknown tool ${name}`, isError: true };
  }

  async function runBilt(name: string, rawInput: unknown): Promise<{ text: string; isError?: boolean }> {
    const input = frozenCopy(rawInput ?? {});
    if (!readOnly.has(name)) {
      const ok = await deps.confirm({ kind: "bilt", tool: name, input, summary: `Run ${name} on your Bilt account` });
      if (!ok) return { text: "The member declined this action. Do not retry it unless they ask again.", isError: true };
    }
    const r = (await bilt.callTool({ name, arguments: input as Record<string, unknown> })) as {
      content?: { type: string; text?: string }[]; isError?: boolean;
    };
    const text = (r.content ?? []).map((c) => (c.type === "text" ? c.text : `[${c.type}]`)).join("\n");
    return { text: text || "(empty result)", isError: r.isError };
  }

  async function runTool(call: ToolUse): Promise<ToolResult> {
    deps.onToolStart?.({ id: call.id, name: call.name, input: call.input });
    let r: { text: string; isError?: boolean };
    try {
      r = biltNames.has(call.name) ? await runBilt(call.name, call.input) : await runLocal(call.name, call.input);
    } catch (err) {
      const code = err instanceof BiltCheckoutError ? ` [${err.code}]` : "";
      r = { text: `Tool failed${code}: ${(err as Error).message}`, isError: true };
    }
    deps.onToolEnd?.({ id: call.id, name: call.name, input: call.input, text: r.text, isError: r.isError });
    return { type: "tool_result", tool_use_id: call.id, content: r.text, is_error: r.isError };
  }

  // One member message in, the assistant's reply out (after any tool rounds).
  async function send(text: string): Promise<string> {
    messages.push({ role: "user", content: text });
    for (let step = 0; step < MAX_STEPS; step++) {
      const stream = anthropic.beta.messages.stream({
        model: deps.model ?? "claude-opus-5-5",
        max_tokens: 64000,
        system,
        tools,
        messages,
        output_config: { effort: "medium" },
        cache_control: { type: "ephemeral" },
        // On a safety decline, the API re-runs the turn on a fallback model it picks.
        betas: ["server-side-fallback-2026-07-01"],
        fallbacks: "default",
      });
      if (deps.onText) stream.on("text", deps.onText);
      const msg = await stream.finalMessage();
      messages.push({ role: "assistant", content: msg.content });

      const reply = msg.content.filter((b) => b.type === "text").map((b) => (b as { text: string }).text).join("");
      if (msg.stop_reason === "pause_turn") continue;
      if (msg.stop_reason === "refusal") return reply || "Sorry, I can't help with that request.";
      const calls = msg.content.filter((b): b is ToolUse => b.type === "tool_use");
      if (msg.stop_reason !== "tool_use" || calls.length === 0) {
        if (msg.stop_reason === "max_tokens") {
          messages.pop(); // a cut-off tool call would leave the history unusable for the next message
          throw new Error("Reply cut off at max_tokens");
        }
        return reply;
      }
      // Sequential, so confirmation prompts appear one at a time and Bilt sees no bursts. One user turn holds every result.
      const results: ToolResult[] = [];
      for (const call of calls) results.push(await runTool(call));
      messages.push({ role: "user", content: results });
    }
    return "I stopped after too many steps. Tell me how you'd like to continue.";
  }

  return { send, cart: cartView, tools: tools.map((t) => t.name) };
}
