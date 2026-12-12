// Checkout behind one interface, because the real Bilt Checkout contract for the hackathon is still unknown:
// the public Partner API (developers.bilt.com) opens a session against an existing restaurant check
// (lookupUrl / reservationExternalId), not a cart of items. The track guide's quick start for its pinned
// staging merchant should decide the real provider. Until then, mockCheckout keeps the assistant runnable.
import { randomUUID } from "node:crypto";

export interface Item { id: string; name: string; price_cents: number; description?: string }
export interface CartLine { item: Item; quantity: number }

// The handoff token is a credential (Bilt: "do not log it or put it in a URL"), so it goes to the app,
// never into the model's context.
export interface CheckoutSession { sessionId: string; handoffToken: string; expiresAt: string; mock: boolean }

export interface CheckoutProvider {
  merchant: string;
  catalog(): Promise<Item[]>;
  createSession(cart: CartLine[], memberRef: string): Promise<CheckoutSession>;
}

export function mockCheckout(merchant: string, items: Item[]): CheckoutProvider {
  return {
    merchant,
    catalog: async () => items,
    createSession: async () => ({
      sessionId: `mock_${randomUUID()}`,
      handoffToken: `cst_mock_${randomUUID().replaceAll("-", "")}`,
      expiresAt: new Date(Date.now() + 30 * 60_000).toISOString(),
      mock: true,
    }),
  };
}
