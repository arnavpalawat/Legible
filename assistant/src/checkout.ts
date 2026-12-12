// Checkout: Bilt's one-time hosted payment (developers.bilt.com/docs/specs/checkout-sdk.yml, checked Dec 11).
// Our server opens a session with our own line items; the member pays on Bilt's hosted page.
import { randomUUID } from "node:crypto";

export interface Item { id: string; name: string; price_cents: number; description?: string; category?: string }
export interface CartLine { item: Item; quantity: number }

// checkoutUrl carries the one-time launch code, a bearer credential ("never log it"): it goes to the app
// to open, never into the model's context or logs.
export interface CheckoutSession { sessionId: string; checkoutUrl: string; expiresAt: string; launchCodeExpiresAt?: string; mock: boolean }
// Same key + same orderId while the session is open = the same session with a fresh launch code (Bilt docs).
export interface OrderKey { idempotencyKey: string; orderId: string }
export interface CheckoutStatus { sessionId: string; status: string; paid: boolean; checkoutPaymentId: string | null }

export interface CheckoutProvider {
  merchant: string;
  catalog(): Promise<Item[]>;
  createSession(cart: CartLine[], memberRef: string, order?: OrderKey): Promise<CheckoutSession>;
  status(sessionId: string): Promise<CheckoutStatus>;
}

export class BiltCheckoutError extends Error {
  status: number; code: string;
  constructor(status: number, code: string, message: string) { super(message); this.status = status; this.code = code; }
}

const STAGING = {
  token: "https://staging.biltrewards.com/realms/enterprise-partner/protocol/openid-connect/token",
  api: "https://staging.partnerapi.biltrewards.com/partner/checkout/v1",
  page: "https://staging.biltrewards.com/checkout",
};
// Bilt only accepts [A-Za-z0-9_.:~-] in customer and order ids.
const safeId = (s: string) => s.replace(/[^A-Za-z0-9_.:~-]/g, "_").slice(0, 64) || "member";

export function biltCheckout(opts: {
  clientId: string; clientSecret: string; merchant: string; items: Item[];
  redirects?: { paymentSuccess?: string; sessionCancel?: string; sessionExpired?: string };
  fetchImpl?: typeof fetch; urls?: typeof STAGING;
}): CheckoutProvider {
  const f = opts.fetchImpl ?? fetch;
  const urls = opts.urls ?? STAGING;
  let token: { value: string; until: number } | undefined;

  async function accessToken() {
    if (token && Date.now() < token.until) return token.value;
    const res = await f(urls.token, {
      method: "POST",
      // Scope and audience are bound to the client by Bilt; never sent.
      body: new URLSearchParams({ grant_type: "client_credentials", client_id: opts.clientId, client_secret: opts.clientSecret }),
    });
    if (!res.ok) throw new BiltCheckoutError(res.status, "TOKEN_FAILED", `Bilt token endpoint returned ${res.status}`);
    const t = (await res.json()) as { access_token: string; expires_in?: number };
    token = { value: t.access_token, until: Date.now() + ((t.expires_in ?? 900) - 60) * 1000 }; // refresh a minute early
    return token.value;
  }

  async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
    const res = await f(`${urls.api}${path}`, {
      ...init,
      headers: { Authorization: `Bearer ${await accessToken()}`, "Content-Type": "application/json", ...init.headers },
    });
    const body = (await res.json().catch(() => ({}))) as { data?: T; error?: { code?: string; message?: string } };
    if (!res.ok || !body.data) {
      throw new BiltCheckoutError(res.status, body.error?.code ?? "UNKNOWN", body.error?.message ?? `Bilt Checkout returned ${res.status}`);
    }
    return body.data;
  }

  return {
    merchant: opts.merchant,
    catalog: async () => opts.items,
    async createSession(cart, memberRef, order) {
      const data = await api<{ sessionId: string; launchCode?: string; launchCodeExpiresAt?: string; expiresAt: string }>("/checkout-sessions", {
        method: "POST",
        headers: { "Idempotency-Key": order?.idempotencyKey ?? randomUUID() },
        body: JSON.stringify({
          integratorCustomerId: safeId(memberRef),
          orderId: order?.orderId ?? `legible-${randomUUID()}`,
          lineItems: cart.map(({ item, quantity }) => ({
            integratorSkuId: item.id,
            title: item.name.slice(0, 100),
            lineItemType: "PRODUCT",
            quantity,
            unitPriceCents: item.price_cents,
            amountCents: item.price_cents * quantity,
            currency: "USD",
          })),
          metadata: { source: "legible-bilt-assistant" },
          ...(opts.redirects ? { redirectOverrides: opts.redirects } : {}),
        }),
      });
      if (!data.launchCode) throw new BiltCheckoutError(200, "NO_LAUNCH_CODE", "Bilt created the session but returned no launch code");
      return {
        sessionId: data.sessionId,
        checkoutUrl: `${urls.page}/${encodeURIComponent(data.sessionId)}#launchCode=${encodeURIComponent(data.launchCode)}`,
        expiresAt: data.expiresAt,
        launchCodeExpiresAt: data.launchCodeExpiresAt,
        mock: false,
      };
    },
    async status(sessionId) {
      const d = await api<{ sessionId: string; status: string; checkoutPaymentId?: string }>(`/checkout-sessions/${encodeURIComponent(sessionId)}`);
      if (d.sessionId !== sessionId) throw new BiltCheckoutError(200, "SESSION_MISMATCH", "Bilt returned a different checkout session");
      // Paid means exactly what Bilt's session read says: status COMPLETED (Bilt reports CAPTURED as COMPLETED).
      // Anything else, including an unknown status, is not paid. Webhooks stay the source of truth for money movement.
      return { sessionId: d.sessionId, status: d.status, paid: d.status === "COMPLETED", checkoutPaymentId: d.checkoutPaymentId ?? null };
    },
  };
}

// For tests and for running without the staging secret.
export function mockCheckout(merchant: string, items: Item[]): CheckoutProvider {
  const sessions = new Set<string>();
  return {
    merchant,
    catalog: async () => items,
    createSession: async () => {
      const sessionId = `mock_${randomUUID()}`;
      sessions.add(sessionId);
      return { sessionId, checkoutUrl: `about:blank#mock-${sessionId}`, expiresAt: new Date(Date.now() + 30 * 60_000).toISOString(), mock: true };
    },
    status: async (sessionId) => {
      if (!sessions.has(sessionId)) throw new BiltCheckoutError(404, "SESSION_NOT_FOUND", "No such checkout session");
      return { sessionId, status: "OPEN", paid: false, checkoutPaymentId: null };
    },
  };
}
