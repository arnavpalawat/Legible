// Screenshot fixture: the real demo server and UI, driven by a SCRIPTED model and SYNTHETIC Bilt data.
// It exists so design/shoot.py can photograph the UI on Modal without Claude credentials or a real member account.
// Not the product: `npm run demo` is. Every name, number and place below is made up.
//   node design/fixture-server.ts [port]
import { createServer } from "node:http";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type Anthropic from "@anthropic-ai/sdk";
import { callKey, type Cassette } from "@legible/mcp/src/bilt-replay.ts";
import { createDemo } from "../src/demo.ts";
import { replayBilt } from "../src/bilt-client.ts";
import { biltCheckout, type Item } from "../src/checkout.ts";

const port = Number(process.argv[2] ?? 5178);
const V1 = "aaaaaaaa-0000-4000-8000-000000000001", V2 = "aaaaaaaa-0000-4000-8000-000000000002", V3 = "aaaaaaaa-0000-4000-8000-000000000003";
const guidance = ["Synthetic guidance text. ".repeat(120)];
const ok = (data: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify({ success: true, data, model_guidance: guidance }) }] });
const ro = { readOnlyHint: true };
const tool = (name: string, annotations?: { readOnlyHint: boolean }) => ({ name, inputSchema: { type: "object" as const }, ...(annotations ? { annotations } : {}) });
const SEARCH = { query: "dinner for five", location_name: "Maplewood, NJ", categories: ["DINING"] };
const WINDOW = { party_size: 5, start_time: "2026-12-19T18:00:00", end_time: "2026-12-19T21:00:00" };
const slots = ["6:30 PM", "6:45 PM", "7:00 PM", "7:15 PM", "7:30 PM", "8:00 PM", "8:30 PM"].map((t) => {
  const [h, m] = t.split(/[: ]/);
  return { time: t, raw_time: `${Number(h) + 12}:${m}:00`, raw_date: "2026-12-19", platform: "open_table", type_id: "1", booking_url: "https://example.com/synthetic-slot" };
});

const cassette: Cassette = {
  tools: [tool("get_all_units", ro), tool("get_loyalty_user", ro), tool("get_bilt_cash_info", ro), tool("get_bilt_cards", ro), tool("omnisearch", ro), tool("get_reservation_availability", ro), tool("make_reservation")],
  calls: {
    [callKey("get_all_units", {})]: ok({ currentlySelectedUnit: { city: "Maplewood", state: "NJ", inNetworkUnit: false, isMortgage: false, autopayEnabled: false } }),
    [callKey("get_loyalty_user", {})]: ok({ currentTierName: "Blue Tier", nextTierName: "Silver Tier", tierPoints: 4200, nextTierPointThreshold: 50000, availablePoints: 1850, biltCashCents: 6420 }),
    [callKey("get_bilt_cash_info", { balance_only: true })]: ok({ biltCashBalanceCents: 6420, expiringByMonth: [{ expires: "Mar 31, 2027", amount: "$12.40" }, { expires: "Apr 30, 2027", amount: "$20.00" }, { expires: "May 31, 2027", amount: "$31.80" }] }),
    [callKey("get_bilt_cards", {})]: ok({ content: [{ cardProduct: "Bilt Blue", cardStatus: "ACTIVE", cardType: "PHYSICAL" }] }),
    [callKey("omnisearch", SEARCH)]: ok({ merchants: [
      { name: "Harbor & Vine", merchant_catalog_id: V1, category: "DINING", description: "Seasonal small plates", address: { city: "Maplewood" }, offers: [{ value_type: "EARN_POINTS", total_value: "4X", components: [] }], ranking: { why: ["0.8 mi away, closest on this page"] } },
      { name: "Saffron Table", merchant_catalog_id: V2, category: "DINING", description: "Modern Indian, family style", address: { city: "South Orange" }, offers: [{ value_type: "EARN_POINTS", total_value: "3X", components: [] }], ranking: { why: ["1.4 mi away"] } },
      { name: "Ember Pizza Co.", merchant_catalog_id: V3, category: "DINING", description: "Wood-fired pizza", address: { city: "Maplewood" }, offers: [{ value_type: "EARN_POINTS", value: "1X" }], ranking: { why: ["1.1 mi away"] } },
    ] }),
    [callKey("get_reservation_availability", { merchant_catalog_id: V1, ...WINDOW })]: { content: [{ type: "text", text: JSON.stringify({ success: false, error: "Reservations for this restaurant aren't available through Bilt.", error_code: "UNSUPPORTED_PLATFORM", model_guidance: guidance }) }] },
    [callKey("get_reservation_availability", { merchant_catalog_id: V2, ...WINDOW })]: ok({ available_reservations: slots, platform_info: { open_table: { booking_method: "redirect" } }, reservation_platform: "OpenTable" }),
  },
};

type Block = { type: "text"; text: string } | { type: "tool_use"; id: string; name: string; input: unknown };
let n = 0;
const use = (name: string, input: unknown = {}): Block => ({ type: "tool_use", id: `t${++n}`, name, input });
const text = (t: string): Block => ({ type: "text", text: t });
const turns: { stop: string; content: Block[] }[] = [
  { stop: "tool_use", content: [text("Let me start with your home and rewards."), use("get_all_units"), use("get_loyalty_user"), use("get_bilt_cash_info", { balance_only: true }), use("get_bilt_cards")] },
  { stop: "tool_use", content: [text("You're in Maplewood, NJ. Searching Bilt dining partners near home for a party of five."), use("omnisearch", SEARCH)] },
  { stop: "tool_use", content: [use("get_reservation_availability", { merchant_catalog_id: V1, ...WINDOW }), use("get_reservation_availability", { merchant_catalog_id: V2, ...WINDOW })] },
  { stop: "tool_use", content: [
    text("**Harbor & Vine** (4X) isn't bookable through Bilt, so I checked the next-best offer. **Saffron Table** earns **3X** and has a table for five on Saturday, Dec 19 at **7:00 PM**."),
    use("make_reservation", { platform: "open_table", party_size: 5, reservation_date: "2026-12-19", reservation_time: "19:00:00", merchant_catalog_id: V2, type_id: "1" }),
  ] },
  { stop: "tool_use", content: [text("Now the house. Picking hosting basics from the home shop within your $150."), use("list_catalog")] },
  { stop: "tool_use", content: [use("add_to_cart", { item_id: "wine-glasses-6", quantity: 1 }), use("add_to_cart", { item_id: "napkins-6", quantity: 1 }), use("add_to_cart", { item_id: "serving-board", quantity: 1 }), use("add_to_cart", { item_id: "candles-3", quantity: 1 }), use("add_to_cart", { item_id: "cleaning-kit", quantity: 1 })] },
  { stop: "tool_use", content: [text("Cart is **$122.00**, under your $150. Opening Bilt checkout for your OK."), use("start_checkout")] },
  { stop: "end_turn", content: [text([
    "Here's the plan:",
    "- **Dinner:** Saturday Dec 19, 7:00 PM, Saffron Table, party of 5 (3X points with a linked card).",
    "- **House:** wine glasses, napkins, a serving board, candles and a quick-clean kit, **$122.00** on Bilt's checkout page.",
    "- **Bilt Cash:** $12.40 expires Mar 31, 2027. I can't apply it myself; Bilt's checkout page decides what applies.",
  ].join("\n"))] },
];
const anthropic = { beta: { messages: { stream: () => {
  const t = turns.shift() ?? { stop: "end_turn", content: [text("(end of the screenshot script)")] };
  const handlers: ((d: string) => void)[] = [];
  return {
    on: (_: string, cb: (d: string) => void) => { handlers.push(cb); },
    finalMessage: async () => {
      await new Promise((r) => setTimeout(r, 350));
      for (const b of t.content) if (b.type === "text") handlers.forEach((h) => h(b.text));
      return { content: t.content, stop_reason: t.stop };
    },
  };
} } } } as unknown as Anthropic;

// Fake Bilt Checkout staging: the session reads COMPLETED a few seconds after it is opened.
let openedAt = 0;
const fetchImpl = (async (url: string | URL, init: RequestInit = {}) => {
  const u = String(url);
  if (u.endsWith("/token")) return Response.json({ access_token: "fixture", expires_in: 900 });
  if (u.endsWith("/checkout-sessions") && init.method === "POST") {
    openedAt ||= Date.now();
    return Response.json({ data: { sessionId: "fixture-session-0001", status: "OPEN", launchCode: "fixture", expiresAt: "2026-12-19T23:00:00Z" } });
  }
  const done = openedAt && Date.now() - openedAt > Number(process.env.FIXTURE_PAY_AFTER_MS ?? 6000);
  return Response.json({ data: { sessionId: "fixture-session-0001", status: done ? "COMPLETED" : "OPEN", checkoutPaymentId: done ? "fixture-payment-0001" : null } });
}) as typeof fetch;

const catalog = JSON.parse(readFileSync(new URL("../catalog.json", import.meta.url), "utf8")) as { merchant: string; items: Item[] };
let demo: Awaited<ReturnType<typeof createDemo>> | undefined;
const bilt = await replayBilt(cassette, (w) => demo?.mockWrite(w));
demo = await createDemo({
  anthropic, bilt, port, mode: "replay", checkoutMode: "staging",
  checkout: biltCheckout({ clientId: "fixture", clientSecret: "fixture", ...catalog, fetchImpl }),
  staticDir: fileURLToPath(new URL("../web/dist", import.meta.url)),
});
createServer(demo.handler).listen(port, "127.0.0.1", () => console.log(`fixture on http://localhost:${port}`));
