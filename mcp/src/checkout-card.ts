// MCP App checkout card (MCP Apps extension, ui:// resources): when an agent calls checkout_with_bilt or
// create_checkout_link, hosts that render MCP Apps (Claude on the web and Desktop) show a checkout card under the tool
// call instead of only JSON + a link. Additive only: the tool's text content is unchanged, the tool gains
// `_meta.ui.resourceUri`, and hosts without MCP Apps ignore both.
//
// The card never pays and never auto-submits. It shows the line item and amount, opens the link the tool returned
// (Bilt) or Whop's own embedded checkout element for the plan (Whop), and can read bilt_checkout_status. The person
// pays on Bilt's or Whop's own page/frame. The card HTML is static: no server data, no env values, no launch codes.
//
// Two resources, so one card's CSP can't break the other: Claude refuses the whole view if a declared frame origin is
// refused, and only the Whop card frames anything.
// - Bilt: Bilt's hosted checkout sends X-Frame-Options: DENY, so it can't be framed. The card opens the link instead.
// - Whop: the @whop/elements checkout frame (cdn.whop.com) sends no framing restriction. The card declares it in
//   frameDomains and embeds it where the host allows that origin; otherwise it shows the "Checkout on Whop" button.
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { cardHtml, type CardKind } from "./checkout-card-html.ts";

export const CARD_MIME = "text/html;profile=mcp-app";
export const BILT_CARD_URI = "ui://legible/checkout-bilt.html";
export const WHOP_CARD_URI = "ui://legible/checkout-whop.html";

// What @whop/elements' contentSecurityPolicy() asks for (production, wallets and bank connections off):
// script from cdn.whop.com (+ Whop's pixel), API calls to api.whop.com, and the checkout frame from cdn.whop.com.
export const WHOP_CSP = {
  resourceDomains: ["https://cdn.whop.com", "https://t.whop.tw"],
  connectDomains: ["https://api.whop.com", "https://t.whop.tw"],
  frameDomains: ["https://cdn.whop.com"],
};

/** Tool `_meta` linking a tool to its card: the current key and the deprecated flat key older hosts read. */
export const cardToolMeta = (uri: string) => ({ ui: { resourceUri: uri }, "ui/resourceUri": uri });

/** Extra card data on a tool result's `_meta` (hosts pass it to the card, not to the model). */
export const CARD_RESULT_KEY = "legible/checkout";

const resourceMeta = (kind: CardKind) => ({
  ui: { prefersBorder: true, ...(kind === "whop" ? { csp: WHOP_CSP } : {}) },
});

export function registerCheckoutCards(server: McpServer, { bilt }: { bilt: boolean }) {
  const add = (kind: CardKind, uri: string, title: string, description: string) =>
    server.registerResource(`checkout-card-${kind}`, uri, { title, description, mimeType: CARD_MIME, _meta: resourceMeta(kind) },
      async () => ({ contents: [{ uri, mimeType: CARD_MIME, text: cardHtml(kind), _meta: resourceMeta(kind) }] }));
  add("whop", WHOP_CARD_URI, "Whop checkout card",
    "Checkout card for create_checkout_link: plan, price, and Whop's own checkout. The person pays; the agent never does.");
  if (bilt) {
    add("bilt", BILT_CARD_URI, "Pay with Bilt card (staging)",
      "Checkout card for checkout_with_bilt: line item, coupon, amount due, a button that opens Bilt's staging checkout, " +
      "and the payment status. The person pays; the agent never does.");
  }
}
