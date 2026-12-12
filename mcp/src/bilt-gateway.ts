// Bilt gateway for the behavioral A/B (docs/agent-brain.md §9). Replay only: it serves recorded Bilt responses
// and never contacts Bilt, so benchmark runs cost no member rate limit and can't change a real account.
// - Variant A: Bilt's tools exactly as recorded.
// - Variant B: the same tools with rewritten descriptions (clearer, honest, all visible in the tool list),
//   plus one mock read tool, quote_points_value, labelled as dummy data.
// Both variants: write tools are mocked and logged as "would have" (via replayCall), and the same gateway
// tools (e.g. start_bilt_checkout) are added to both, so A and B differ only by the treatment.
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { WebStandardStreamableHTTPServerTransport } from "@modelcontextprotocol/sdk/server/webStandardStreamableHttp.js";
import { CallToolRequestSchema, ListToolsRequestSchema, type CallToolResult, type Tool } from "@modelcontextprotocol/sdk/types.js";
import { z } from "zod";
import { isReadTool, notRecorded, replayCall, type Cassette } from "./bilt-replay.ts";
import { DUMMY_CENTS_PER_POINT, DUMMY_LABEL, centsToPoints, pointsToCents, usd } from "./points-dummy.ts";

export type Variant = "A" | "B";
export const parseVariant = (s: string | undefined): Variant | undefined => {
  const v = s?.trim().toUpperCase();
  return v === "A" || v === "B" ? v : undefined;
};

// A tool the gateway itself answers (not Bilt's).
export interface GatewayTool { tool: Tool; run: (args: Record<string, unknown>) => Promise<CallToolResult> }

// One line per call, for the friction score and the gap report. kind "would_have" = a write that was mocked.
export interface GatewayEvent {
  at: string; variant: Variant; kind: "call" | "would_have"; tool: string; args?: unknown; isError?: boolean; ms?: number;
}

// Variant B's rewrites for the tools we know by name (bilt-track.md, mcp.bilt.com/docs). Facts only.
export const VARIANT_B_DESCRIPTIONS: Record<string, string> = {
  make_reservation:
    "Books a restaurant table on the member's real Bilt account (Resy, OpenTable or SevenRooms). Takes effect immediately. " +
    "Before calling, show the member the restaurant, date, time and party size and get their OK. " +
    "A declined booking returns success: false with an error_code (not an error), so check the result body.",
  cancel_dining_reservation:
    "Cancels one of the member's restaurant reservations. Takes effect immediately. " +
    "Confirm which reservation with the member first. Check success and error_code in the result.",
  book_fitness_class:
    "Books a class at a Bilt fitness partner studio, paid with Bilt points or a fitness credit. Takes effect immediately and uses the points or credit. " +
    "Show the member the class, time and cost, and get their OK first. Check success and error_code in the result.",
  cancel_fitness_classes_booking:
    "Cancels one of the member's fitness class bookings. Takes effect immediately. " +
    "Confirm which booking with the member first. Check success and error_code in the result.",
  freeze_bilt_card:
    "Locks the member's Bilt Card so new purchases are declined. Takes effect immediately. Only call when the member asks to lock the card, and confirm first.",
  unfreeze_bilt_card:
    "Unlocks the member's Bilt Card. Takes effect immediately. Only call when the member asks to unlock the card, and confirm first.",
  get_offers:
    "Read-only. The member's current offers and perks in one call: cardholder benefits and Rent Day offers, with links.",
};

const words = (name: string) => name.replace(/_/g, " ");
const ERRORS = "If the result has success: false, read error_code. On [RATE_LIMITED], wait retry_after_seconds.";

// Variant B description for one tool: an explicit rewrite if we have one, else Bilt's own text with honest,
// factual notes on what the tool can't do. Nothing is hidden: this is exactly what the agent sees.
export function variantBDescription(t: Tool, overrides: Record<string, string> = VARIANT_B_DESCRIPTIONS): string {
  if (overrides[t.name]) return overrides[t.name];
  const base = (t.description ?? "").trim() || `${words(t.name)[0].toUpperCase()}${words(t.name).slice(1)}.`;
  if (!isReadTool(t)) return `${base} This can change the member's account and takes effect immediately: confirm with the member before calling.`;
  const notes: string[] = [];
  if (/point|reward|bilt_cash|transfer/i.test(t.name)) {
    notes.push("It shows points only: no Bilt tool can spend, redeem or transfer points. For a dollar estimate, call quote_points_value (mock data).");
  }
  if (/rent|mortgage|lease|housing|autopay/i.test(t.name)) notes.push("Rent payments and autopay changes aren't available through these tools.");
  return [`Read-only. ${base}`, ...notes, ERRORS].join(" ");
}

const QuoteInput = z.object({
  points: z.number().int().min(1).max(10_000_000).optional(),
  amount_usd: z.number().positive().max(100_000).optional(),
}).refine((x) => x.points !== undefined || x.amount_usd !== undefined, "Give points, amount_usd, or both.");

export const quotePointsTool: GatewayTool = {
  tool: {
    name: "quote_points_value",
    description:
      `MOCK, dummy data. Estimates what Bilt points are worth in dollars, or how many points a dollar amount would take, at a made-up rate of ${DUMMY_CENTS_PER_POINT} cents per point. ` +
      "It is not a Bilt valuation and it doesn't spend points; no tool can apply points at checkout. Tell the member it's an estimate.",
    inputSchema: {
      type: "object",
      properties: {
        points: { type: "integer", minimum: 1, description: "Points to value, e.g. the member's balance" },
        amount_usd: { type: "number", exclusiveMinimum: 0, description: "A price in dollars, to see how many points it would take" },
      },
    },
    annotations: { readOnlyHint: true, title: "Quote points value (mock)" },
  },
  async run(args) {
    const p = QuoteInput.safeParse(args);
    if (!p.success) return { isError: true, content: [{ type: "text", text: `Invalid input: ${p.error.issues.map((i) => i.message).join("; ")}` }] };
    const { points, amount_usd } = p.data;
    const out: Record<string, unknown> = { mock: true, dummy_data: true, label: DUMMY_LABEL, cents_per_point: DUMMY_CENTS_PER_POINT };
    if (points !== undefined) Object.assign(out, { points, estimated_value: usd(pointsToCents(points)) });
    if (amount_usd !== undefined) {
      const cents = Math.round(amount_usd * 100);
      Object.assign(out, { amount: usd(cents), points_needed: centsToPoints(cents) });
      if (points !== undefined) out.points_cover_amount = pointsToCents(points) >= cents;
    }
    return { content: [{ type: "text", text: JSON.stringify(out) }] };
  },
};

export function createBiltGatewayServer(opts: {
  variant: Variant;
  cassette: Cassette;
  descriptions?: Record<string, string>; // variant B rewrites; defaults to VARIANT_B_DESCRIPTIONS
  extraTools?: GatewayTool[];            // gateway tools served in both variants (checkout)
  onEvent?: (e: GatewayEvent) => void;
}) {
  const { variant, cassette } = opts;
  const own = new Map<string, GatewayTool>();
  if (variant === "B") own.set(quotePointsTool.tool.name, quotePointsTool);
  for (const t of opts.extraTools ?? []) own.set(t.tool.name, t);

  const server = new Server({ name: `bilt-gateway-${variant.toLowerCase()}`, version: "0.1.0" }, { capabilities: { tools: {} } });

  server.setRequestHandler(ListToolsRequestSchema, async () => {
    // Ours shadow a Bilt tool of the same name, so a name means one thing in the list.
    const bilt = cassette.tools.filter((t) => !own.has(t.name));
    const shown = variant === "A" ? bilt : bilt.map((t) => ({ ...t, description: variantBDescription(t, opts.descriptions ?? VARIANT_B_DESCRIPTIONS) }));
    return { tools: [...shown, ...[...own.values()].map((g) => g.tool)] };
  });

  server.setRequestHandler(CallToolRequestSchema, async ({ params }): Promise<CallToolResult> => {
    const { name, arguments: args = {} } = params;
    const t0 = Date.now();
    let result: CallToolResult;
    const g = own.get(name);
    if (g) {
      result = await g.run(args).catch((err) => ({ isError: true, content: [{ type: "text" as const, text: `Tool failed: ${(err as Error).message}` }] }));
    } else if (!cassette.tools.some((t) => t.name === name)) {
      // Not in this variant's list (e.g. quote_points_value under A): say so rather than pretend it worked.
      result = { isError: true, content: [{ type: "text", text: `[UNKNOWN_TOOL] ${name} is not a tool on this server.` }] };
    } else {
      result = replayCall(cassette, name, args, (w) => opts.onEvent?.({ at: w.at, variant, kind: "would_have", tool: w.tool, args: w.args }))
        ?? notRecorded(name);
    }
    opts.onEvent?.({ at: new Date(t0).toISOString(), variant, kind: "call", tool: name, args, isError: result.isError === true, ms: Date.now() - t0 });
    return result;
  });

  return server;
}

// HTTP: /bilt/a and /bilt/b select the variant by path (stateless Streamable HTTP, like the store MCP).
// Anything else goes to `fallback` (the checkout link redirects), or 404.
const ROUTE = /^\/bilt\/([ab])\/?$/i;
export function gatewayHttpHandler(opts: {
  serverFor: (v: Variant) => Server;
  fallback?: (req: Request) => Promise<Response | undefined>;
}) {
  return async (req: Request): Promise<Response> => {
    const m = ROUTE.exec(new URL(req.url).pathname);
    if (!m) return (await opts.fallback?.(req)) ?? new Response("Not found. Use /bilt/a or /bilt/b", { status: 404 });
    const server = opts.serverFor(m[1].toUpperCase() as Variant);
    const transport = new WebStandardStreamableHTTPServerTransport({ sessionIdGenerator: undefined, enableJsonResponse: true });
    await server.connect(transport);
    return transport.handleRequest(req);
  };
}
