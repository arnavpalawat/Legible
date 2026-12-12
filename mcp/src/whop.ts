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
  initial_price_due?: (Money & { decimals?: number }) | null; // what the first payment charges, e.g. {usd, "19.00"}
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

// Whop rate-limits by IP, and a hosted MCP serves many agents from one IP, so identical reads are
// shared for a minute. Store data changes rarely; a minute-old price is fine for an agent browsing.
const CACHE_MS = 60_000;
const MAX_PAGES = 10; // up to 1,000 products per store

export function createWhop(fetchImpl: Fetch = fetch, apiKey = process.env.WHOP_API_KEY) {
  const cache = new Map<string, { until: number; value: Promise<unknown> }>();

  async function fetchJson<T>(path: string, url: string): Promise<T> {
    const headers: Record<string, string> = { "Api-Version-Date": VERSION };
    if (apiKey) headers.Authorization = `Bearer ${apiKey}`;
    const res = await fetchImpl(url, { headers });
    if (!res.ok) {
      const body = await res.text();
      const hint = res.status === 429 ? " Whop is rate limiting; try again in a few seconds." : "";
      throw new WhopError(res.status, `Whop ${path} returned ${res.status}.${hint} ${body.slice(0, 200)}`);
    }
    return res.json() as Promise<T>;
  }
  function get<T>(path: string, query: Record<string, string> = {}): Promise<T> {
    const url = `${BASE}${path}?${new URLSearchParams(query)}`;
    const hit = cache.get(url);
    if (hit && hit.until > Date.now()) return hit.value as Promise<T>;
    const value = fetchJson<T>(path, url);
    cache.set(url, { until: Date.now() + CACHE_MS, value });
    value.catch(() => cache.delete(url)); // never cache a failure
    return value;
  }
  type Page<T> = { data: T[]; page_info?: { has_next_page: boolean; end_cursor: string | null } };
  const list = <T>(path: string, query: Record<string, string>) =>
    get<Page<T>>(path, { first: "100", ...query }).then((r) => r.data);
  async function listAll<T>(path: string, query: Record<string, string>) {
    const out: T[] = [];
    let after: string | null = null;
    for (let i = 0; i < MAX_PAGES; i++) {
      const page: Page<T> = await get<Page<T>>(path, { first: "100", ...query, ...(after ? { after } : {}) });
      out.push(...page.data);
      if (!page.page_info?.has_next_page || !page.page_info.end_cursor) break;
      after = page.page_info.end_cursor;
    }
    return out;
  }

  // A public web page (a creator's <sub>.whop.site and its JS bundles). Returns null on 404.
  async function page(url: string): Promise<string | null> {
    // Follow redirects by hand, and only within whop.site, so a page can't point this server elsewhere.
    let res = await fetchImpl(url, { signal: AbortSignal.timeout(8_000), redirect: "manual" });
    for (let hops = 0; res.status >= 300 && res.status < 400 && hops < 3; hops++) {
      const next = new URL(res.headers.get("location") ?? "", url);
      if (next.protocol !== "https:" || !next.host.endsWith(".whop.site")) return null;
      res = await fetchImpl((url = next.href), { signal: AbortSignal.timeout(8_000), redirect: "manual" });
    }
    if (res.status === 404 || (res.status >= 300 && res.status < 400)) return null;
    if (!res.ok) throw new WhopError(res.status, `${new URL(url).host} returned ${res.status}.`);
    return (await res.text()).slice(0, 2_000_000);
  }

  return {
    page,
    // shortcut: /companies/{route} is the legacy path, absent from the v1 spec but public; switch to
    // /accounts/{route} (needs a key) if it disappears. Also accepts a biz_ company id, keyless.
    company: (route: string) => get<Company>(`/companies/${encodeURIComponent(route)}`),
    products: (accountId: string) => listAll<Product>("/products", { account_id: accountId }),
    // shortcut: first 100 plans and 20 reviews per product; no product we sampled came close.
    variants: (productId: string) => list<Variant>("/variants", { product_ids: productId }),
    variant: (id: string) => get<Variant>(`/variants/${encodeURIComponent(id)}`),
    reviews: (productId: string) =>
      list<Review>("/reviews", { product_id: productId, first: "20", order: "stars" }),
  };
}

export type Whop = ReturnType<typeof createWhop>;
