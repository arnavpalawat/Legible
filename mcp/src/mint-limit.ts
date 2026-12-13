// Per-IP limits on the public store MCP's costly tools, per warm instance (Netlify functions are stateless), like the
// pay page's limits:
// - coupon minting (create_points_coupon, apply_bilt_cash): those hand out an active Whop code on our own store, and the
//   agent supplies the member's balance, so nothing else stops one caller from minting many;
// - checkout_with_bilt: Pay with Bilt is open to every Whop store, and its points are applied on the Bilt side, so this
//   bounds how many Bilt staging sessions (and demo-points discounts) one connection can open. The per-process session
//   cap in bilt-store-checkout.ts still holds on top.
const HOUR = 60 * 60 * 1000;
export const MCP_LIMITS = {
  mint: { tools: new Set(["create_points_coupon", "apply_bilt_cash"]), n: 10, ms: HOUR,
    text: "[LIMIT] Too many coupons from this connection. Try again in an hour, or use checkout_with_bilt without a coupon." },
  bilt: { tools: new Set(["checkout_with_bilt"]), n: 10, ms: HOUR,
    text: "[LIMIT] Too many Bilt checkouts from this connection. Try again in an hour, or use create_checkout_link." },
};
type Bucket = keyof typeof MCP_LIMITS;
const hits: Record<Bucket, Map<string, number[]>> = { mint: new Map(), bilt: new Map() };

/** Tests only. */
export const resetMintLimit = () => { for (const m of Object.values(hits)) m.clear(); };

export const clientIp = (req: Request) =>
  req.headers.get("x-nf-client-connection-ip")?.trim() ||
  req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "local";

type Rpc = { id?: unknown; method?: unknown; params?: { name?: unknown } };

/** A JSON-RPC response refusing the call if this request goes over a per-IP limit, else undefined. */
export async function mintLimited(req: Request, now = Date.now()): Promise<Response | undefined> {
  if (req.method !== "POST") return undefined;
  let body: unknown;
  try { body = await req.clone().json(); } catch { return undefined; }
  const calls = (Array.isArray(body) ? body : [body]) as Rpc[];
  const ip = clientIp(req);
  for (const bucket of Object.keys(MCP_LIMITS) as Bucket[]) {
    const { tools, n, ms, text } = MCP_LIMITS[bucket];
    const limited = calls.filter((c) => c?.method === "tools/call" && tools.has(String(c.params?.name)));
    if (!limited.length) continue;
    const map = hits[bucket];
    const recent = (map.get(ip) ?? []).filter((t) => now - t < ms);
    if (recent.length + limited.length > n) {
      map.set(ip, recent);
      const refuse = (c: Rpc) => ({ jsonrpc: "2.0", id: c.id ?? null, result: { content: [{ type: "text", text }], isError: true } });
      const out = Array.isArray(body) ? limited.map(refuse) : refuse(limited[0]);
      return new Response(JSON.stringify(out), { headers: { "content-type": "application/json" } });
    }
    for (let i = 0; i < limited.length; i++) recent.push(now);
    map.set(ip, recent);
    if (map.size > 10_000) map.delete(map.keys().next().value!);
  }
  return undefined;
}
