// Bilt Member MCP stand-in for benchmark runs (docs/bilt-track.md):
// - record: forwards read tools to the real Bilt MCP (max 1 call/s, under the 60/min limit) and saves responses.
// - replay: serves saved responses only; never touches Bilt.
// - In both modes, write tools (the six known ones, and any tool not clearly a read) are never forwarded: they return a mock and are logged as "would have".
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { CallToolRequestSchema, ListToolsRequestSchema, type CallToolResult, type Tool } from "@modelcontextprotocol/sdk/types.js";
import type { Client } from "@modelcontextprotocol/sdk/client/index.js";

export const WRITE_TOOLS = new Set([
  "freeze_bilt_card", "unfreeze_bilt_card", "make_reservation",
  "cancel_dining_reservation", "book_fitness_class", "cancel_fitness_classes_booking",
]);

// Fail closed: a tool counts as a read only if Bilt marks it read-only or it has a read-style name.
// Anything else, including action tools Bilt adds later, is treated like a write.
export const isReadTool = (t: { name: string; annotations?: { readOnlyHint?: boolean } }) =>
  !WRITE_TOOLS.has(t.name) && (t.annotations?.readOnlyHint === true || /^(get|list|search|check|find|lookup|view)_/.test(t.name));

export interface Cassette { tools: Tool[]; calls: Record<string, CallToolResult> }
export interface WriteAttempt { tool: string; args: unknown; at: string }

// Same tool + same arguments, in any key order, is the same recording.
const sortKeys = (v: unknown): unknown =>
  Array.isArray(v) ? v.map(sortKeys)
  : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b)).map(([k, x]) => [k, sortKeys(x)]))
  : v;
export const callKey = (name: string, args: unknown) => `${name} ${JSON.stringify(sortKeys(args ?? {}))}`;

export function loadCassette(path: string): Cassette {
  return existsSync(path) ? JSON.parse(readFileSync(path, "utf8")) : { tools: [], calls: {} };
}

export const notRecorded = (name: string): CallToolResult =>
  ({ isError: true, content: [{ type: "text", text: `[NOT_RECORDED] No recorded response for ${name} with these arguments.` }] });

// The part every stand-in shares: a write (or anything not clearly a read) is mocked and reported, a recorded read is served.
// undefined means "not recorded": the caller decides whether to go upstream (record) or fail (replay).
export function replayCall(cassette: Cassette, name: string, args: unknown, onWrite?: (w: WriteAttempt) => void): CallToolResult | undefined {
  if (!isReadTool(cassette.tools.find((t) => t.name === name) ?? { name })) {
    onWrite?.({ tool: name, args, at: new Date().toISOString() });
    return { content: [{ type: "text", text: JSON.stringify({ success: true, mocked: true, note: `${name} was not sent to Bilt (benchmark mock).` }) }] };
  }
  return cassette.calls[callKey(name, args)];
}

export function createBiltReplayServer(opts: {
  mode: "record" | "replay";
  cassette: Cassette;
  save?: (c: Cassette) => void;     // record mode: persist after each new recording
  upstream?: Client;                // record mode: connected client to https://mcp.bilt.com/mcp
  minIntervalMs?: number;
  onWrite?: (w: WriteAttempt) => void;
}) {
  const { mode, cassette, upstream } = opts;
  if (mode === "record" && !upstream) throw new Error("record mode needs an upstream Bilt MCP client");
  const minInterval = opts.minIntervalMs ?? 1000;
  let last = 0;
  const throttle = async () => {
    const wait = last + minInterval - Date.now();
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));
    last = Date.now();
  };

  const server = new Server({ name: `bilt-${mode}`, version: "0.1.0" }, { capabilities: { tools: {} } });

  server.setRequestHandler(ListToolsRequestSchema, async () => {
    if (mode === "record" && cassette.tools.length === 0) {
      await throttle();
      cassette.tools = (await upstream!.listTools()).tools;
      opts.save?.(cassette);
    }
    return { tools: cassette.tools };
  });

  server.setRequestHandler(CallToolRequestSchema, async ({ params }): Promise<CallToolResult> => {
    const { name, arguments: args } = params;
    const local = replayCall(cassette, name, args, opts.onWrite);
    if (local) return local;
    if (mode === "replay") return notRecorded(name);
    const key = callKey(name, args);
    await throttle();
    const result = (await upstream!.callTool({ name, arguments: args })) as CallToolResult;
    // Rate-limit errors are transient: don't bake them into the recording.
    const text = JSON.stringify(result.content ?? "");
    if (!text.includes("[RATE_LIMITED]")) {
      cassette.calls[key] = result;
      opts.save?.(cassette);
    }
    return result;
  });

  return server;
}

export const fileSaver = (path: string) => (c: Cassette) => writeFileSync(path, JSON.stringify(c, null, 2));
