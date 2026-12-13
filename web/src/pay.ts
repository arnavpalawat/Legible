// Pay with Bilt (staging) for people, from the browser's side: the server's /pay/<store>/<plan_id>/* API
// (mcp/src/pay-page.ts) opens the Bilt checkout and reads its status. Nothing here pays: the person opens Bilt's page.
// Same origin: in dev, vite proxies /pay to the local MCP server.

/** The Whop store Legible itself is sold from (our own company), as the store MCP names it. */
export const LEGIBLE_STORE = "momentum-labs-57cd";

export interface PayInfo {
  store: string; plan: string; plan_id: string; price: string; first_payment: string | null; checkout_url: string;
  bilt: boolean; bilt_environment: string; points: boolean; max_points: number; cents_per_point: number; points_label: string;
  points_note?: string;
}
export interface BiltCheckout {
  checkout_link: string; amount: string; plan_price: string; first_payment?: string;
  /** Bilt points applied on the Bilt side (demo value; not actually deducted from the member's Bilt account). */
  points_applied?: { points: number; amount_off: string; label?: string; note?: string };
  environment: string; link_expires_at: string; status: string; paid: false;
}
export type Result<T> = { ok: true; data: T } | { ok: false; error: string };

const base = (store: string, planId: string) => `/pay/${encodeURIComponent(store)}/${encodeURIComponent(planId)}`;

async function call<T>(url: string, init?: RequestInit): Promise<Result<T>> {
  try {
    const r = await fetch(url, { credentials: "same-origin", cache: "no-store", ...init });
    const body = r.headers.get("content-type")?.includes("application/json") ? await r.json() : null;
    if (!r.ok || !body) return { ok: false, error: body?.error ?? "Pay with Bilt isn't available right now." };
    return { ok: true, data: body as T };
  } catch {
    return { ok: false, error: "Couldn't reach the server. Try again." };
  }
}

export const payInfo = (store: string, planId: string) => call<PayInfo>(`${base(store, planId)}/info`);

export const openBiltCheckout = (store: string, planId: string, points: number) =>
  call<BiltCheckout>(`${base(store, planId)}/bilt`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ points }),
  });

export const biltStatus = (store: string, planId: string, link: string) =>
  call<{ status: string; paid: boolean }>(`${base(store, planId)}/status?link=${encodeURIComponent(link)}`);

/** Only our own pay links (same origin, /bilt-checkout/<token>) are ever opened. */
export function safeBiltLink(link: string): string | null {
  try {
    const u = new URL(link, window.location.href);
    return u.origin === window.location.origin && /\/bilt-checkout\/[A-Za-z0-9_-]+\/?$/.test(u.pathname) ? u.href : null;
  } catch {
    return null;
  }
}
