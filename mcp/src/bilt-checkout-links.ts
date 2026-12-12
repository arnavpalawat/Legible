// Gateway checkout tools: start_bilt_checkout opens a Bilt Checkout STAGING session for a cart (via
// assistant/src/checkout.ts) and returns only a local link for the person to click.
// The Bilt URL carries a one-time launch code, a bearer credential. It stays inside this process: the person's
// browser gets it through a 302 from 127.0.0.1, and neither the model nor the logs ever see it.
// Store tools return links; the agent never pays. Staging takes test cards only, so no real money moves.
import { randomBytes, randomUUID } from "node:crypto";
import type { CallToolResult } from "@modelcontextprotocol/sdk/types.js";
import { z } from "zod";
import { BiltCheckoutError, type CartLine, type CheckoutProvider, type OrderKey } from "../../assistant/src/checkout.ts";
import type { GatewayTool } from "./bilt-gateway.ts";
import { usd } from "./points-dummy.ts";

export const NOT_CONFIGURED =
  "[NOT_CONFIGURED] Bilt Checkout is not configured on this gateway. The operator must set BILT_CHECKOUT_CLIENT_SECRET in .env.local " +
  "on the server (Bilt staging), or start the gateway with --mock-checkout for benchmark runs. Tell the member checkout isn't available right now.";
export const LINK_PATH = "/bilt-checkout/";
const MAX_SESSIONS = 20;           // per gateway process, so a looping agent can't flood Bilt staging
const LAUNCH_CODE_MS = 4 * 60_000; // Bilt says ~5 min; re-mint a minute early when Bilt doesn't say

const json = (data: unknown): CallToolResult => ({ content: [{ type: "text", text: JSON.stringify(data) }] });
const fail = (text: string): CallToolResult => ({ isError: true, content: [{ type: "text", text }] });

const CartInput = z.object({
  items: z.array(z.object({ item_id: z.string(), quantity: z.number().int().min(1).max(99) })).min(1).max(20),
});

interface Entry {
  sessionId: string; cart: CartLine[]; order: OrderKey; expiresAt: string; mock: boolean;
  url?: string; launchUntil: number; // the unused launch-code URL, if we hold one, and until when it is good
}

export function createCheckoutTools(opts: {
  provider?: CheckoutProvider; // undefined: not configured
  baseUrl: string;             // where handleLink is served, e.g. http://127.0.0.1:45455
  memberRef?: string;
  now?: () => number;
}) {
  const now = opts.now ?? Date.now;
  const links = new Map<string, Entry>();
  const launchUntil = (s: { launchCodeExpiresAt?: string }) =>
    s.launchCodeExpiresAt ? Date.parse(s.launchCodeExpiresAt) - 30_000 : now() + LAUNCH_CODE_MS;

  const catalogTool: GatewayTool = {
    tool: {
      name: "list_checkout_catalog",
      description: "List the items (with prices) that can go in a Bilt Checkout cart. start_bilt_checkout only accepts these item IDs.",
      inputSchema: { type: "object", properties: {} },
      annotations: { readOnlyHint: true, title: "List checkout catalog" },
    },
    async run() {
      if (!opts.provider) return fail(NOT_CONFIGURED);
      const items = await opts.provider.catalog();
      return json({ merchant: opts.provider.merchant, items: items.map((i) => ({ item_id: i.id, name: i.name, price: usd(i.price_cents) })) });
    },
  };

  const startTool: GatewayTool = {
    tool: {
      name: "start_bilt_checkout",
      description:
        "Open a Bilt Checkout session for a cart of catalog items and get a link for the member. The member opens the link, " +
        "reviews the cart and pays on Bilt's own checkout page; this tool never charges anyone. Bilt staging: test cards only, no real money. " +
        "Prices come from the catalog (list_checkout_catalog), not from you. Payment has not happened until the member completes it.",
      inputSchema: {
        type: "object",
        properties: {
          items: {
            type: "array", minItems: 1, maxItems: 20,
            items: {
              type: "object",
              properties: { item_id: { type: "string" }, quantity: { type: "integer", minimum: 1, maximum: 99 } },
              required: ["item_id", "quantity"],
            },
          },
        },
        required: ["items"],
      },
      annotations: { readOnlyHint: false, destructiveHint: false, openWorldHint: true, title: "Start Bilt checkout" },
    },
    async run(args) {
      if (!opts.provider) return fail(NOT_CONFIGURED);
      const p = CartInput.safeParse(args);
      if (!p.success) return fail(`Invalid input: ${p.error.issues.map((i) => `${i.path.join(".")}: ${i.message}`).join("; ")}`);
      if (links.size >= MAX_SESSIONS) return fail(`[LIMIT] This gateway has opened ${MAX_SESSIONS} checkouts; restart it to open more.`);

      const catalog = new Map((await opts.provider.catalog()).map((i) => [i.id, i]));
      const qty = new Map<string, number>();
      for (const { item_id, quantity } of p.data.items) {
        if (!catalog.has(item_id)) return fail(`No item ${item_id} in the catalog. Call list_checkout_catalog.`);
        qty.set(item_id, (qty.get(item_id) ?? 0) + quantity);
      }
      const cart: CartLine[] = [...qty].map(([id, quantity]) => ({ item: catalog.get(id)!, quantity }));
      const order: OrderKey = { idempotencyKey: randomUUID(), orderId: `legible-${randomUUID()}` };
      try {
        const s = await opts.provider.createSession(cart, opts.memberRef ?? "local-member", order);
        const handle = randomBytes(16).toString("base64url");
        links.set(handle, { sessionId: s.sessionId, cart, order, expiresAt: s.expiresAt, mock: s.mock, url: s.checkoutUrl, launchUntil: launchUntil(s) });
        const total = cart.reduce((sum, l) => sum + l.item.price_cents * l.quantity, 0);
        return json({
          checkout_link: `${opts.baseUrl}${LINK_PATH}${handle}`,
          session_id: s.sessionId,
          merchant: opts.provider.merchant,
          lines: cart.map((l) => ({ item_id: l.item.id, name: l.item.name, quantity: l.quantity, line_total: usd(l.item.price_cents * l.quantity) })),
          total: usd(total),
          expires_at: s.expiresAt,
          ...(s.mock ? { mock: true } : { environment: "Bilt staging (test cards only, no real money)" }),
          note: "Give this link to the member. They review and pay on Bilt's checkout page themselves; nothing has been paid yet. The link opens on this computer only.",
        });
      } catch (err) {
        // Code and status only: upstream error text never reaches the model, in case it ever carries a credential.
        const detail = err instanceof BiltCheckoutError ? `[${err.code}] (HTTP ${err.status}) ` : "";
        return fail(`${detail}Bilt Checkout didn't open a session. Tell the member checkout isn't available right now.`);
      }
    },
  };

  // GET /bilt-checkout/<handle>: redirect the person's browser to Bilt's hosted page with a fresh launch code.
  async function handleLink(req: Request): Promise<Response | undefined> {
    const path = new URL(req.url).pathname;
    if (!path.startsWith(LINK_PATH)) return undefined;
    const text = (status: number, body: string) =>
      new Response(body, { status, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });
    if (req.method !== "GET") return text(405, "Use GET");
    const e = links.get(path.slice(LINK_PATH.length));
    if (!e) return text(404, "This checkout link is unknown. Ask the assistant for a new one.");
    if (e.expiresAt && now() > Date.parse(e.expiresAt)) return text(410, "This checkout has expired. Ask the assistant for a new one.");
    if (e.mock) return text(200, `Mock checkout (benchmark run): no Bilt page. Session ${e.sessionId}.`);
    if (!e.url || now() >= e.launchUntil) {
      // A launch code works once and for a few minutes. Same idempotency key + orderId = same session, new code.
      try {
        const s = await opts.provider!.createSession(e.cart, opts.memberRef ?? "local-member", e.order);
        e.url = s.checkoutUrl;
        e.launchUntil = launchUntil(s);
      } catch (err) {
        const code = err instanceof BiltCheckoutError ? ` [${err.code}]` : "";
        return text(502, `Bilt Checkout couldn't reopen this session${code}. Ask the assistant for a new link.`);
      }
    }
    const location = e.url!;
    e.url = undefined; // used once; the next click mints a new code
    return new Response(null, { status: 302, headers: { location, "cache-control": "no-store", "referrer-policy": "no-referrer" } });
  }

  return { tools: [catalogTool, startTool], handleLink };
}
