// Mirrors the server's snapshot and chat events (src/demo.ts, src/context.ts, src/gaps.ts).
export interface MemberContext {
  tier?: { name: string; next?: string; tierPoints?: number; nextThreshold?: number; source: string };
  points?: { available: number; source: string };
  biltCash?: { balanceCents: number; expiring: { expires: string; amount: string }[]; source: string };
  cards?: { items: { product: string; status: string; type?: string }[]; source: string };
  home?: { city: string; state: string; inNetwork: boolean; kind: string; autopay: boolean; source: string };
  leases?: { count: number; source: string };
  reservations?: { count: number; source: string };
  fitnessCredits?: { total: number; source: string };
}
export interface Venue { id: string; name: string; description?: string; city?: string; bestOffer?: string; offers: string[]; why: string[] }
export interface Slot { time: string; date: string; rawTime: string; bookingUrl?: string; typeId?: string }
export interface Availability {
  status: "available" | "none" | "unsupported" | "error";
  platform?: string; bookingMethod?: string; slots: Slot[]; error?: string; errorCode?: string;
  partySize?: number; window?: { start: string; end: string };
}
export interface Gap { id: string; title: string; observed: string; ask: string; seen?: string }
export interface CartView {
  merchant: string;
  lines: { item_id: string; name: string; category?: string; quantity: number; unit_price: string; line_total: string }[];
  total: string; total_cents: number;
}
export interface CheckoutInfo {
  sessionId: string; mock: boolean; total: string; expiresAt: string; status: string; paid: boolean; checkoutPaymentId: string | null;
  lines: { name: string; quantity: number; line_total: string }[];
}
export interface ConfirmEvent {
  type: "confirm"; id: string; kind: "bilt" | "checkout"; tool: string; summary: string; live: boolean; input: unknown;
  details: Record<string, any>;
}
export interface Snapshot {
  mode: "live" | "replay"; checkoutMode: "staging" | "mock"; merchant: string; model: string; busy: boolean;
  member: MemberContext; dining: { venues: Venue[]; availability: Record<string, Availability> };
  cart: CartView; gaps: Gap[]; evidence: { biltCalls: number; mockedWrites: number };
  checkouts: CheckoutInfo[]; pendingConfirm: ConfirmEvent | null;
}
export type ChatEvent =
  | { type: "user"; text: string }
  | { type: "text"; seg: string; delta: string }
  | { type: "tool"; id: string; name: string; label: string; phase: "start" | "end"; isError?: boolean; venueIds?: string[]; venueId?: string }
  | ConfirmEvent
  | { type: "confirm_resolved"; id: string; approved: boolean; reason?: string }
  | { type: "mock_write"; tool: string; args: unknown }
  | { type: "checkout"; sessionId: string; mock: boolean; total: string; expiresAt: string }
  | { type: "checkout_status"; sessionId: string; status: string; paid: boolean }
  | { type: "error"; message: string }
  | { type: "turn_end" };
