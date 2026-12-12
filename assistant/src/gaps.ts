// "What Bilt could add": the short UI version of docs/bilt-gaps.md. Each entry is something we hit
// building this demo, with the behavior we observed; `seen` marks the ones this session ran into again.
import type { Evidence } from "./context.ts";

export interface Gap { id: string; title: string; observed: string; ask: string; seen?: string }

const GAPS: Omit<Gap, "seen">[] = [
  { id: "bookable",
    title: "Search doesn't say what's bookable",
    observed: "Near the member's home, both 4X partner restaurants we checked returned UNSUPPORTED_PLATFORM from get_reservation_availability; the bookable one earned 1X. omnisearch results carry no platform or bookable flag, so the agent probes venues one by one.",
    ask: "A bookable / reservation_platform field on omnisearch results, or the availability-filtered search the tool descriptions already mention." },
  { id: "bilt-cash",
    title: "No way to put expiring Bilt Cash to work",
    observed: "get_bilt_cash_info returns the balance and expiringByMonth rows, but no Member MCP tool redeems Bilt Cash, and the Checkout session request has no rewards field. Session reads return only subtotalCents, so the agent can't tell the member beforehand what will apply.",
    ask: "A rewards quote for an open Checkout session (Bilt Cash and points that would apply), or a redeem tool on the MCP." },
  { id: "write-hold",
    title: "Writes have no hold or dry run",
    observed: "make_reservation's description: \"The first call books — there is no confirm step on this server.\" The bookable venue's slots came back with booking_method \"redirect\", and nothing says what make_reservation does for those.",
    ask: "A validate_only / hold step that returns exactly what would be booked, and documented results for redirect platforms." },
  { id: "phantom-tools",
    title: "Docs point at tools that aren't there",
    observed: "get_reservation_availability's description refers to discover_restaurants_with_availability, and omnisearch's model_guidance to verify_merchant_offers. Neither is in tools/list.",
    ask: "Keep descriptions and guidance in sync with the exposed tool list." },
  { id: "guidance-weight",
    title: "Guidance outweighs data",
    observed: "Across the 15 reads we recorded, model_guidance was about half the response bytes. A one-line UNSUPPORTED_PLATFORM error carried 3.4 KB of guidance.",
    ask: "Send guidance once (tool descriptions or a resource), not in every result." },
  { id: "one-merchant",
    title: "One merchant per Checkout client",
    observed: "The hackathon Checkout client is pinned to one merchant and the session request has no merchant field, so a cart that mixes stores needs one session per merchant. Nothing links the Member MCP's signed-in member to a Checkout customer id either.",
    ask: "Multi-merchant carts for partners, and a way to hand the signed-in member to Checkout." },
];

export function gapsFor(ev: Evidence): Gap[] {
  return GAPS.map((g) => {
    let seen: string | undefined;
    if (g.id === "bookable" && ev.unsupportedVenues.length) seen = `${ev.unsupportedVenues.length} venue${ev.unsupportedVenues.length > 1 ? "s" : ""} not bookable through Bilt this session`;
    if (g.id === "write-hold" && ev.redirectBookings) seen = `${ev.redirectBookings} availability result${ev.redirectBookings > 1 ? "s" : ""} with booking_method "redirect" this session`;
    if (g.id === "guidance-weight" && ev.resultBytes > 0) seen = `${Math.round((ev.guidanceBytes / ev.resultBytes) * 100)}% of ${(ev.resultBytes / 1024).toFixed(0)} KB this session was guidance`;
    return { ...g, seen };
  });
}
