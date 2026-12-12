// The Bilt shopping assistant: Claude + the Bilt Member MCP's tools + a cart and checkout handoff.
// Manual tool loop (not the tool runner) because every action that changes something waits for the member's OK.
import Anthropic from "@anthropic-ai/sdk";
import type { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { z } from "zod";
import { isReadTool } from "@legible/mcp/src/bilt-replay.ts";
import { BiltCheckoutError, type CartLine, type CheckoutProvider, type CheckoutSession } from "./checkout.ts";

type Param = Anthropic.Beta.Messages.BetaMessageParam;
type Tool = Anthropic.Beta.Messages.BetaTool;
type ToolResult = Anthropic.Beta.Messages.BetaToolResultBlockParam;
type ToolUse = Anthropic.Beta.Messages.BetaToolUseBlock;

export interface PendingAction { tool: string; input: unknown; summary: string }

export interface AssistantDeps {
  anthropic: Anthropic;
  bilt: Client;                                   // connected to the Bilt Member MCP (live or replay)
  checkout: CheckoutProvider;
  confirm: (action: PendingAction) => Promise<boolean>;
  onText?: (delta: string) => void;
  onCheckout?: (session: CheckoutSession) => void;
  model?: string;
  memberRef?: string;                             // stable partnerUserId for checkout sessions
}

const MAX_STEPS = 25; // tool rounds per member message, so a looping model can't run forever

const SYSTEM = `You are a shopping assistant for a Bilt member, working inside Bilt.
You can read the member's Bilt account through the Bilt tools (points, Bilt Cash, card, rent and lease, dining, fitness, travel, offers), and you can build a cart from the checkout merchant's catalog and hand it to Bilt Checkout.

How to work:
- Use the member's real context when it helps: their lease or unit for move-in requests, their points and Bilt Cash, and offers that apply.
- Stay inside any budget the member gives. Show the cart total before starting checkout.
- Only add items that are in the merchant catalog (list_catalog). Don't invent products or prices.
- Actions that change something (reservations, fitness bookings, card lock or unlock, starting checkout) ask the member for confirmation automatically. Call the tool when the member wants the action; if they decline, don't retry it.
- Checkout is a handoff: the member reviews and pays on Bilt's checkout page. Only say a payment went through if checkout_status returns paid: true.
- If a tool result says success: false, explain the error_code plainly. On [RATE_LIMITED], wait and say so.
- If something the member asks for isn't possible with these tools, say what is missing.
Keep replies short.`;

const localTools: Tool[] = [
  { name: "list_catalog", description: "List the checkout merchant's items with prices. Only these can go in the cart.",
    input_schema: { type: "object", properties: {} } },
  { name: "add_to_cart", description: "Add an item from the catalog to the cart, or change its quantity.",
    input_schema: { type: "object", properties: { item_id: { type: "string" }, quantity: { type: "integer", minimum: 1 } }, required: ["item_id", "quantity"] } },
  { name: "remove_from_cart", description: "Remove an item from the cart.",
    input_schema: { type: "object", properties: { item_id: { type: "string" } }, required: ["item_id"] } },
  { name: "view_cart", description: "Show the cart and its total.", input_schema: { type: "object", properties: {} } },
  { name: "start_checkout", description: "Hand the cart to Bilt Checkout, where the member reviews and pays. Asks the member to confirm first.",
    input_schema: { type: "object", properties: {} } },
  { name: "checkout_status", description: "Check whether the member has paid for the checkout started in this conversation.",
    input_schema: { type: "object", properties: {} } },
];

const AddInput = z.object({ item_id: z.string(), quantity: z.number().int().min(1).max(99) });
const RemoveInput = z.object({ item_id: z.string() });
const dollars = (cents: number) => `$${(cents / 100).toFixed(2)}`;

export async function createAssistant(deps: AssistantDeps) {
  const { anthropic, bilt, checkout } = deps;
  const cart = new Map<string, CartLine>();
  let lastSessionId: string | undefined;
  const messages: Param[] = [];
  // The model has no clock; the date is fixed per conversation so the prompt stays cacheable.
  const system = `${SYSTEM}\nToday is ${new Date().toLocaleDateString("en-US", { weekday: "long", year: "numeric", month: "long", day: "numeric" })}.`;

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

  const cartView = () => {
    const lines = [...cart.values()].map((l) => ({ item_id: l.item.id, name: l.item.name, quantity: l.quantity, line_total: dollars(l.item.price_cents * l.quantity) }));
    const total = [...cart.values()].reduce((s, l) => s + l.item.price_cents * l.quantity, 0);
    return { merchant: checkout.merchant, lines, total: dollars(total), total_cents: total };
  };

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
        return { text: JSON.stringify(cartView()) };
      }
      case "remove_from_cart": {
        const p = RemoveInput.safeParse(input);
        if (!p.success) return { text: `Invalid input: ${p.error.message}`, isError: true };
        cart.delete(p.data.item_id);
        return { text: JSON.stringify(cartView()) };
      }
      case "view_cart":
        return { text: JSON.stringify(cartView()) };
      case "start_checkout": {
        const view = cartView();
        if (!view.lines.length) return { text: "The cart is empty.", isError: true };
        const ok = await deps.confirm({ tool: name, input: view, summary: `Start Bilt checkout at ${view.merchant} for ${view.total}` });
        if (!ok) return { text: "The member declined to start checkout.", isError: true };
        const session = await checkout.createSession([...cart.values()], deps.memberRef ?? "local-member");
        lastSessionId = session.sessionId;
        deps.onCheckout?.(session);
        return { text: JSON.stringify({ checkout_session: session.sessionId, expires_at: session.expiresAt, mock: session.mock,
          note: "Bilt's checkout page is open for the member to review and pay. Payment has not happened yet." }) };
      }
      case "checkout_status": {
        if (!lastSessionId) return { text: "No checkout has been started in this conversation.", isError: true };
        return { text: JSON.stringify(await checkout.status(lastSessionId)) };
      }
    }
    return { text: `Unknown tool ${name}`, isError: true };
  }

  async function runBilt(name: string, input: unknown): Promise<{ text: string; isError?: boolean }> {
    if (!readOnly.has(name)) {
      const ok = await deps.confirm({ tool: name, input, summary: `Run ${name} on your Bilt account` });
      if (!ok) return { text: "The member declined this action. Do not retry it unless they ask again.", isError: true };
    }
    const r = (await bilt.callTool({ name, arguments: input as Record<string, unknown> })) as {
      content?: { type: string; text?: string }[]; isError?: boolean;
    };
    const text = (r.content ?? []).map((c) => (c.type === "text" ? c.text : `[${c.type}]`)).join("\n");
    return { text: text || "(empty result)", isError: r.isError };
  }

  async function runTool(call: ToolUse): Promise<ToolResult> {
    try {
      const r = biltNames.has(call.name) ? await runBilt(call.name, call.input) : await runLocal(call.name, call.input);
      return { type: "tool_result", tool_use_id: call.id, content: r.text, is_error: r.isError };
    } catch (err) {
      const code = err instanceof BiltCheckoutError ? ` [${err.code}]` : "";
      return { type: "tool_result", tool_use_id: call.id, content: `Tool failed${code}: ${(err as Error).message}`, is_error: true };
    }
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
