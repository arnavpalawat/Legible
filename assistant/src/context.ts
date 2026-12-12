// Turns Bilt Member MCP results into the UI's "member context" and "dining" panels, and keeps
// per-session evidence for the "What Bilt could add" section. Pure functions over tool results;
// every parse is defensive because Bilt's responses vary in shape (see docs/bilt-gaps.md).

export interface MemberContext {
  tier?: { name: string; next?: string; tierPoints?: number; nextThreshold?: number; source: string };
  points?: { available: number; source: string };
  biltCash?: { balanceCents: number; expiring: { expires: string; amount: string }[]; source: string };
  cards?: { items: { product: string; status: string; type?: string }[]; source: string };
  // City and state only: the street address never goes on screen.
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
export interface Dining { venues: Venue[]; availability: Record<string, Availability> }

export interface Evidence {
  biltCalls: number;
  byTool: Record<string, number>;
  unsupportedVenues: string[];     // merchant ids where availability said UNSUPPORTED_PLATFORM
  redirectBookings: number;        // availability results whose booking_method is "redirect"
  rateLimited: number;
  guidanceBytes: number;           // model_guidance bytes the agent had to read
  resultBytes: number;
  mockedWrites: string[];
}

export const emptyEvidence = (): Evidence => ({
  biltCalls: 0, byTool: {}, unsupportedVenues: [], redirectBookings: 0, rateLimited: 0, guidanceBytes: 0, resultBytes: 0, mockedWrites: [],
});

type Json = Record<string, any>;
const parse = (text: string | undefined): Json | undefined => {
  if (!text) return undefined;
  try { const v = JSON.parse(text); return v && typeof v === "object" ? v : undefined; } catch { return undefined; }
};
const str = (v: unknown) => (typeof v === "string" ? v : undefined);
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : undefined);

// omnisearch offers come in two shapes: a group { total_value, components[] } or flat entries { value }.
function offerValues(offers: unknown): string[] {
  if (!Array.isArray(offers)) return [];
  const out: string[] = [];
  for (const o of offers) {
    if (!o || typeof o !== "object") continue;
    const v = str((o as Json).total_value) ?? str((o as Json).value);
    if (v && (o as Json).value_type === "EARN_POINTS") out.push(v);
  }
  return out;
}
const multiplier = (v: string) => Number(/^(\d+(?:\.\d+)?)X$/i.exec(v)?.[1] ?? 0);

export function applyToolResult(
  name: string, input: unknown, text: string | undefined,
  state: { member: MemberContext; dining: Dining },
): boolean {
  const j = parse(text);
  if (!j) return false;
  const d: Json = j.data ?? {};
  const src = name;
  switch (name) {
    case "get_loyalty_user": {
      if (!j.success) return false;
      if (str(d.currentTierName)) state.member.tier = { name: d.currentTierName, next: str(d.nextTierName), tierPoints: num(d.tierPoints), nextThreshold: num(d.nextTierPointThreshold), source: src };
      if (num(d.availablePoints) !== undefined) state.member.points = { available: d.availablePoints, source: src };
      if (num(d.biltCashCents) !== undefined && !state.member.biltCash) state.member.biltCash = { balanceCents: d.biltCashCents, expiring: [], source: src };
      return true;
    }
    case "get_bilt_cash_info": {
      if (!j.success) return false;
      const cents = num(d.biltCashBalanceCents) ?? num(d.totalBiltCashBalanceCents);
      if (cents === undefined) return false;
      const expiring = Array.isArray(d.expiringByMonth)
        ? d.expiringByMonth.filter((r: Json) => str(r?.expires) && str(r?.amount)).map((r: Json) => ({ expires: r.expires, amount: r.amount }))
        : [];
      state.member.biltCash = { balanceCents: cents, expiring, source: src };
      return true;
    }
    case "get_bilt_cards": {
      if (!j.success || !Array.isArray(d.content)) return false;
      state.member.cards = { items: d.content.map((c: Json) => ({ product: str(c.cardProduct) ?? "Bilt Card", status: str(c.cardStatus) ?? "UNKNOWN", type: str(c.cardType) })), source: src };
      return true;
    }
    case "get_all_units": {
      if (!j.success) return false;
      const u: Json | undefined = d.currentlySelectedUnit;
      if (!u || !str(u.city)) return false;
      const kind = u.isMortgage ? "owned (mortgage)" : u.inNetworkUnit ? "rental (in network)" : "home (not in Bilt's network)";
      state.member.home = { city: u.city, state: str(u.state) ?? "", inNetwork: !!u.inNetworkUnit, kind, autopay: !!u.autopayEnabled, source: src };
      return true;
    }
    case "list_my_leases": {
      const leases = Array.isArray(j.leases) ? j.leases : Array.isArray(d.leases) ? d.leases : undefined;
      if (!leases) return false;
      state.member.leases = { count: leases.length, source: src };
      return true;
    }
    case "get_latest_reservations": {
      if (!j.success || !Array.isArray(d.reservations)) return false;
      state.member.reservations = { count: d.reservations.length, source: src };
      return true;
    }
    case "get_fitness_credit": {
      if (!j.success) return false;
      state.member.fitnessCredits = { total: num(d.total_credits) ?? 0, source: src };
      return true;
    }
    case "omnisearch":
    case "get_restaurant_by_name": {
      if (!j.success) return false;
      const list: Json[] = Array.isArray(d.merchants) ? d.merchants : Array.isArray(d.restaurants) ? d.restaurants : Array.isArray(d) ? d : [];
      const venues: Venue[] = list
        .filter((m) => str(m?.merchant_catalog_id) && str(m?.name) && (!m.category || m.category === "DINING"))
        .map((m) => {
          const offers = offerValues(m.offers);
          const best = [...offers].sort((a, b) => multiplier(b) - multiplier(a))[0];
          return { id: m.merchant_catalog_id, name: m.name, description: str(m.description), city: str(m.address?.city), bestOffer: best, offers,
            why: Array.isArray(m.ranking?.why) ? m.ranking.why.filter((w: unknown) => typeof w === "string").slice(0, 2) : [] };
        });
      if (!venues.length) return false;
      const known = new Map(state.dining.venues.map((v) => [v.id, v]));
      for (const v of venues) known.set(v.id, v);
      state.dining.venues = [...known.values()];
      return true;
    }
    case "get_reservation_availability": {
      const args = (input ?? {}) as Json;
      const id = str(args.merchant_catalog_id);
      if (!id) return false;
      const base = { partySize: num(args.party_size), window: str(args.start_time) && str(args.end_time) ? { start: args.start_time, end: args.end_time } : undefined };
      if (!j.success) {
        state.dining.availability[id] = { ...base, status: j.error_code === "UNSUPPORTED_PLATFORM" ? "unsupported" : "error", slots: [], error: str(j.error), errorCode: str(j.error_code) };
        return true;
      }
      const slots: Slot[] = Array.isArray(d.available_reservations)
        ? d.available_reservations.map((s: Json) => ({ time: str(s.time) ?? "", date: str(s.raw_date) ?? "", rawTime: str(s.raw_time) ?? "", bookingUrl: safeUrl(s.booking_url), typeId: str(s.type_id) }))
        : [];
      const methods = Object.values(d.platform_info ?? {}).map((p: any) => str(p?.booking_method)).filter(Boolean) as string[];
      state.dining.availability[id] = { ...base, status: slots.length ? "available" : "none", platform: str(d.reservation_platform), bookingMethod: methods[0], slots };
      return true;
    }
  }
  return false;
}

// Only https links from Bilt results reach the UI.
export function safeUrl(v: unknown): string | undefined {
  if (typeof v !== "string") return undefined;
  try { const u = new URL(v); return u.protocol === "https:" ? u.toString() : undefined; } catch { return undefined; }
}

export function noteEvidence(ev: Evidence, name: string, input: unknown, text: string | undefined, isBilt: boolean) {
  if (!isBilt) return;
  ev.biltCalls++;
  ev.byTool[name] = (ev.byTool[name] ?? 0) + 1;
  if (!text) return;
  ev.resultBytes += text.length;
  if (text.includes("[RATE_LIMITED]")) ev.rateLimited++;
  const j = parse(text);
  if (!j) return;
  if (j.model_guidance) ev.guidanceBytes += JSON.stringify(j.model_guidance).length;
  if (name === "get_reservation_availability") {
    const id = str((input as Json | undefined)?.merchant_catalog_id);
    if (j.error_code === "UNSUPPORTED_PLATFORM" && id && !ev.unsupportedVenues.includes(id)) ev.unsupportedVenues.push(id);
    const methods = Object.values(j.data?.platform_info ?? {}).map((p: any) => p?.booking_method);
    if (methods.includes("redirect")) ev.redirectBookings++;
  }
}
