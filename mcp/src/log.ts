// One JSON line per store-MCP tool call, for benchmark runs to join on run_id.
// On Netlify it goes to the function log as `MCPLOG {json}`; locally dev.ts can also append it to
// a JSONL file (MCP_LOG_FILE). Never logs headers (only the run id taken from one), and args are
// store queries and Whop ids, so there is no secret or personal data to leak.
import { appendFileSync } from "node:fs";

export interface CallLog {
  ts: string;              // ISO time the call started
  run_id: string | null;   // x-run-id header or ?run_id=
  store: string;           // the store as named in the URL (route, <sub>.whop.site or biz_ id)
  tool: string;
  args: Record<string, unknown>;
  result_bytes: number;    // size of the text returned to the agent
  latency_ms: number;
  error: string | null;    // the error text the agent saw, if any
}

export type LogSink = (entry: CallLog) => void;

export const LOG_PREFIX = "MCPLOG ";
export const consoleSink: LogSink = (e) => console.log(LOG_PREFIX + JSON.stringify(e));
export const fileSink = (path: string): LogSink => (e) => appendFileSync(path, JSON.stringify(e) + "\n");

// A run id is opaque, but it lands in log lines, so keep it short and to a safe alphabet.
export function runIdFrom(req: Request, url = new URL(req.url)): string | null {
  const raw = req.headers.get("x-run-id") ?? url.searchParams.get("run_id");
  if (!raw) return null;
  return raw.slice(0, 128).replace(/[^\w.:-]/g, "_") || null;
}

// A search query is free text an agent may have copied from its user, so mask what looks like an
// email address or a long number (phone, card) before it reaches the log.
const MAX_ARG = 200;
// A pay-with-Bilt link (bilt-store-checkout.ts) opens a checkout for whoever holds it, so it never reaches the log either.
const scrub = (s: string) => s
  .replace(/bilt-checkout\/[A-Za-z0-9_-]+/g, "bilt-checkout/[link]")
  .replace(/[^\s@]+@[^\s@]+\.[^\s@]+/g, "[email]")
  .replace(/\+?\d[\d -]{7,}\d/g, "[number]");
// Balances the agent copied from the member's Bilt account (check_affordability, checkout_with_bilt): never logged.
// bilt_cash_usd is check_affordability's balance (on checkout_with_bilt it's the amount used); masked either way.
const MEMBER_ARGS = new Set(["available_points", "available_bilt_cash_usd", "card_available_usd", "bilt_cash_usd"]);
export function logArgs(args: unknown): Record<string, unknown> {
  if (!args || typeof args !== "object") return {};
  return Object.fromEntries(Object.entries(args).map(([k, v]) => {
    if (MEMBER_ARGS.has(k)) return [k, "[member]"];
    if (typeof v !== "string") return [k, v];
    const s = scrub(v);
    return [k, s.length > MAX_ARG ? `${s.slice(0, MAX_ARG)}…` : s];
  }));
}

type ToolResult = { content?: { type: string; text?: string }[]; isError?: boolean };
export const resultText = (r: ToolResult | undefined) =>
  (r?.content ?? []).map((c) => c.text ?? "").join("");
