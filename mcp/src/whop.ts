// Minimal Whop REST client. Every call here works without an API key on public stores
// (checked live on Dec 11, 2026); a key, if set, only widens what Whop returns.

const BASE = process.env.WHOP_API_BASE ?? "https://api.whop.com/api/v1";
// Pin the API version so field shapes don't shift under us mid-hackathon.
const VERSION = "2026-12-09-3";

export type Fetch = typeof fetch;

export interface Money { currency: string; amount: string }

export interface Company {
  id: string; title: string; route: string; description: string | null;
  target_audience?: string | null;
}

export interface Product {
  id: string; title: string; route: string; headline: string | null; description: string | null;
  member_count: number; average_review_rating: number; published_reviews_count: number;
  default_variant: { id: string } | null;
}

export interface Variant {
  id: string; title: string | null; description: string | null; formatted_price: string;
  billing_type: string; billing_period: number | null; trial_period_days: number | null;
  expiration_days: number | null; purchase_url: string; visibility: string;
  account: { id: string } | null; product: { id: string; title: string } | null;
}

export interface Review {
  id: string; title: string | null; description: string | null; stars: number;
  paid_for_product: boolean | null; published_at: string | null;
}

export class WhopError extends Error {
  status: number;
  constructor(status: number, message: string) { super(message); this.status = status; }
}

export function createWhop(fetchImpl: Fetch = fetch, apiKey = process.env.WHOP_API_KEY) {
  async function get<T>(path: string, query: Record<string, string> = {}): Promise<T> {
    const url = `${BASE}${path}?${new URLSearchParams(query)}`;
    const headers: Record<string, string> = { "Api-Version-Date": VERSION };
    if (apiKey) headers.Authorization = `Bearer ${apiKey}`;
    const res = await fetchImpl(url, { headers });
    if (!res.ok) {
      const body = await res.text();
      throw new WhopError(res.status, `Whop ${path} returned ${res.status}: ${body.slice(0, 200)}`);
    }
    return res.json() as Promise<T>;
  }
  const list = <T>(path: string, query: Record<string, string>) =>
    get<{ data: T[] }>(path, { first: "100", ...query }).then((r) => r.data);

  return {
    // shortcut: /companies/{route} is the legacy path, absent from the v1 spec but public; switch to
    // /accounts/{route} (needs a key) if it disappears.
    company: (route: string) => get<Company>(`/companies/${encodeURIComponent(route)}`),
    // shortcut: first 100 products/variants/reviews only, no pagination; fine for creator stores.
    products: (accountId: string) => list<Product>("/products", { account_id: accountId }),
    variants: (productId: string) => list<Variant>("/variants", { product_ids: productId }),
    variant: (id: string) => get<Variant>(`/variants/${encodeURIComponent(id)}`),
    reviews: (productId: string) =>
      list<Review>("/reviews", { product_id: productId, first: "20", order: "stars" }),
  };
}

export type Whop = ReturnType<typeof createWhop>;
