// Which Whop store does /mcp/<ref> mean? <ref> is one of:
//   <route>            the whop.com company route (whop.com/<route>), e.g. glowup-fitness-319b
//   <sub>.whop.site    a creator's whop.site host, e.g. glowup-fitness.whop.site
//   biz_<id>           a Whop company id, e.g. biz_tKP1VFYpSfXTn1
// The whop.site subdomain is often NOT the route (glowup-fitness.whop.site sells under
// glowup-fitness-319b, while whop.com/glowup-fitness is someone else's company), so the site form
// carries its own suffix and can never be mistaken for a route: routes have no dots.
import { WhopError, type Whop } from "./whop.ts";

export type StoreRef =
  | { kind: "route"; route: string; key: string }
  | { kind: "site"; sub: string; key: string }
  | { kind: "biz"; id: string; key: string };

const SUB = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
const SITE = /^([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)\.whop\.site$/i;
const BIZ = /^biz_[A-Za-z0-9]{4,40}$/;
const ROUTE = /^[a-z0-9][a-z0-9_-]{0,63}$/i;

export function parseStoreRef(segment: string): StoreRef | null {
  const site = SITE.exec(segment);
  if (site) {
    const sub = site[1].toLowerCase();
    return { kind: "site", sub, key: `${sub}.whop.site` };
  }
  if (BIZ.test(segment)) return { kind: "biz", id: segment, key: segment }; // ids are case-sensitive
  if (ROUTE.test(segment)) {
    const route = segment.toLowerCase();
    return { kind: "route", route, key: route };
  }
  return null;
}

export class StoreNotFound extends Error {}

// whop.com paths that are Whop's own pages, not a store's route.
const NOT_STORES = new Set([
  "checkout", "login", "signup", "register", "discover", "hub", "joined", "apps", "app", "marketplace",
  "dashboard", "api", "blog", "legal", "terms", "privacy", "sell", "affiliates", "home", "search",
  "settings", "orders", "messages", "support", "help", "creators", "business", "invite",
]);
const ROUTE_LINK = /\/\/(?:www\.)?whop\.com\/([a-z0-9][a-z0-9_-]*)/gi;
const SCOPE = /setScope\(\s*["'](biz_[A-Za-z0-9]+)["']/;
const SCRIPT = /(?:src|href)=["'](\/assets\/[\w.-]+\.js)["']/g;
const MAX_SCRIPTS = 8;

function countRoutes(text: string, into = new Map<string, number>()) {
  for (const m of text.matchAll(ROUTE_LINK)) {
    const route = m[1].toLowerCase();
    if (route.length <= 64 && !NOT_STORES.has(route)) into.set(route, (into.get(route) ?? 0) + 1);
  }
  return into;
}

// The route a whop.site sells under: the whop.com/<route>/... links on the page, else in its JS
// bundles (the plan links often live in assets/routes-*.js), else the page's company id
// (whop.setScope("biz_...")) looked up on Whop. Null when there is no such site.
async function siteRoute(whop: Whop, sub: string): Promise<string | null> {
  const origin = `https://${sub}.whop.site`;
  const html = await whop.page(`${origin}/`);
  if (html === null) return null;
  const counts = countRoutes(html);
  if (!counts.size) {
    const scripts = [...new Set([...html.matchAll(SCRIPT)].map((m) => m[1]))]
      .sort((a, b) => Number(/\/routes-/.test(b)) - Number(/\/routes-/.test(a)))
      .slice(0, MAX_SCRIPTS);
    for (const path of scripts) {
      const js = await whop.page(origin + path);
      if (js) countRoutes(js, counts);
      if (counts.size) break;
    }
  }
  const scope = SCOPE.exec(html)?.[1];
  const ranked = [...counts].sort((a, b) => b[1] - a[1]).map(([route]) => route);
  if (ranked.length === 1) return ranked[0];
  // Several stores linked (say, a partner's): the page's own company id decides, if it is one of
  // them; otherwise the route linked most.
  const lookup = scope ? bizRoute(whop, scope) : Promise.resolve(null);
  // With links in hand, a failed lookup just falls back to them; with none, it must not be cached as "no store".
  const own = await (ranked.length ? lookup.catch(() => null) : lookup);
  if (own && (ranked.includes(own) || !ranked.length)) return own;
  return ranked[0] ?? null;
}

async function bizRoute(whop: Whop, id: string): Promise<string | null> {
  try {
    return (await whop.company(id)).route;
  } catch (e) {
    if (e instanceof WhopError && e.status === 404) return null;
    throw e;
  }
}

// Resolutions change rarely (a creator would have to rename their store), so keep them 10 minutes.
// Not-found answers are cached too; transient failures (429, timeouts) are not.
const RESOLVE_MS = 10 * 60_000;
const MAX_ENTRIES = 1_000;

export function createResolver(whop: Whop) {
  const cache = new Map<string, { until: number; value: Promise<string | null> }>();
  function cached(key: string, fn: () => Promise<string | null>) {
    const hit = cache.get(key);
    if (hit && hit.until > Date.now()) return hit.value;
    const value = fn();
    // Callers choose the keys, so bound the map: drop the oldest entry (Maps keep insertion order).
    cache.delete(key);
    if (cache.size >= MAX_ENTRIES) cache.delete(cache.keys().next().value!);
    cache.set(key, { until: Date.now() + RESOLVE_MS, value });
    value.catch(() => cache.delete(key));
    return value;
  }
  const site = (sub: string) => cached(`site:${sub}`, () => siteRoute(whop, sub));

  return {
    site,
    /** The whop.com route for a ref. Throws StoreNotFound with an explanation if there is none. */
    async route(ref: StoreRef): Promise<string> {
      if (ref.kind === "route") return ref.route;
      if (ref.kind === "biz") {
        const route = await cached(`biz:${ref.id}`, () => bizRoute(whop, ref.id));
        if (!route) throw new StoreNotFound(`No Whop company ${ref.id}.`);
        return route;
      }
      const route = await site(ref.sub);
      if (!route) {
        throw new StoreNotFound(`Couldn't find a Whop store behind ${ref.sub}.whop.site: the site doesn't exist, ` +
          `or it links to no whop.com/<route> product page. Use the store's whop.com route instead.`);
      }
      return route;
    },
    /** If <route>.whop.site exists and sells under a different route, that route. Never throws. */
    async otherRoute(route: string): Promise<string | null> {
      if (!SUB.test(route)) return null;
      try {
        const other = await site(route);
        return other && other !== route ? other : null;
      } catch {
        return null;
      }
    },
  };
}

export type Resolver = ReturnType<typeof createResolver>;
