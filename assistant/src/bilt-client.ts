// The demo's connection to the Bilt Member MCP, live or replayed.
// - replay: the recorded cassette through the replay server (write tools are mocked and logged, never sent).
//   A read recorded with other arguments is served as the nearest recording and says so in the result.
// - live: https://mcp.bilt.com/mcp with a fresh access token per request window, throttled under
//   Bilt's 60 calls/min, and identical reads within two minutes served from memory.
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import type { CallToolResult } from "@modelcontextprotocol/sdk/types.js";
import { createBiltReplayServer, callKey, isReadTool, type Cassette, type WriteAttempt } from "@legible/mcp/src/bilt-replay.ts";

export type BiltLike = Pick<Client, "listTools" | "callTool">;
type CallArgs = Parameters<Client["callTool"]>[0];

// Pick the recording of the same tool whose arguments share the most values with this call.
// An id argument (merchant, card, class, booking...) must match exactly: one venue's recording never stands in for another's.
const isIdArg = (k: string) => /(^|_)(id|uuid)$/.test(k);
export function nearestRecording(cassette: Cassette, name: string, args: Record<string, unknown>) {
  let best: { key: string; score: number } | undefined;
  for (const key of Object.keys(cassette.calls)) {
    if (!key.startsWith(`${name} `)) continue;
    let rec: Record<string, unknown>;
    try { rec = JSON.parse(key.slice(name.length + 1)); } catch { continue; }
    if (Object.entries(args).some(([k, v]) => isIdArg(k) && JSON.stringify(rec[k]) !== JSON.stringify(v))) continue;
    let score = 0;
    for (const [k, v] of Object.entries(args)) if (JSON.stringify(rec[k]) === JSON.stringify(v)) score++;
    if (!best || score > best.score) best = { key, score };
  }
  return best && { key: best.key, args: best.key.slice(name.length + 1), result: cassette.calls[best.key] };
}

export async function replayBilt(cassette: Cassette, onWrite: (w: WriteAttempt) => void): Promise<BiltLike> {
  const [a, b] = InMemoryTransport.createLinkedPair();
  await createBiltReplayServer({ mode: "replay", cassette, onWrite }).connect(a);
  const client = new Client({ name: "threshold-demo-replay", version: "0.1.0" });
  await client.connect(b);
  const tools = new Map(cassette.tools.map((t) => [t.name, t]));
  return {
    listTools: (...p: Parameters<Client["listTools"]>) => client.listTools(...p),
    callTool: (async (params: CallArgs) => {
      const r = (await client.callTool(params)) as CallToolResult;
      const notRecorded = r.isError && JSON.stringify(r.content).includes("[NOT_RECORDED]");
      if (!notRecorded || !isReadTool(tools.get(params.name) ?? { name: params.name })) return r;
      const near = nearestRecording(cassette, params.name, (params.arguments ?? {}) as Record<string, unknown>);
      if (!near) return r;
      const note = `Replay: no recording for these exact arguments; this is the recording for ${near.args}.`;
      const content = (near.result.content ?? []).map((c, i) => {
        if (i > 0 || c.type !== "text") return c;
        try { const j = JSON.parse(c.text); if (j && typeof j === "object" && !Array.isArray(j)) return { ...c, text: JSON.stringify({ replay_note: note, ...j }) }; } catch { /* not JSON */ }
        return { ...c, text: `${note}\n${c.text}` };
      });
      return { ...near.result, content };
    }) as Client["callTool"],
  };
}

export async function liveBilt(opts: {
  accessToken: () => Promise<string>;
  url?: string;
  minIntervalMs?: number;     // spacing between live calls
  perMinute?: number;         // our own cap, under Bilt's 60/min
  cacheMs?: number;
}): Promise<BiltLike & { close: () => Promise<void> }> {
  let token: { value: string; at: number } | undefined;
  const TOKEN_TTL = 12 * 60_000; // Bilt access tokens last 15 minutes; refresh early
  const bearer = async () => {
    if (!token || Date.now() - token.at > TOKEN_TTL) token = { value: await opts.accessToken(), at: Date.now() };
    return token.value;
  };
  const authedFetch: typeof fetch = async (input, init) => {
    const headers = new Headers(init?.headers);
    headers.set("Authorization", `Bearer ${await bearer()}`);
    return fetch(input, { ...init, headers });
  };
  const client = new Client({ name: "threshold-demo", version: "0.1.0" });
  await client.connect(new StreamableHTTPClientTransport(new URL(opts.url ?? "https://mcp.bilt.com/mcp"), { fetch: authedFetch }));

  const minInterval = opts.minIntervalMs ?? 1100;
  const perMinute = opts.perMinute ?? 50;
  const cacheMs = opts.cacheMs ?? 120_000;
  const stamps: number[] = [];
  let chain = Promise.resolve();
  // Calls queue one at a time, at least minInterval apart and at most perMinute in any 60 s.
  const slot = () => {
    const next = chain.then(async () => {
      for (;;) {
        const now = Date.now();
        while (stamps.length && now - stamps[0] > 60_000) stamps.shift();
        const wait = Math.max(stamps.length ? stamps[stamps.length - 1] + minInterval - now : 0, stamps.length >= perMinute ? stamps[0] + 60_000 - now : 0);
        if (wait <= 0) break;
        await new Promise((r) => setTimeout(r, wait));
      }
      stamps.push(Date.now());
    });
    chain = next.catch(() => {});
    return next;
  };
  const cache = new Map<string, { at: number; result: unknown }>();
  let listed: Awaited<ReturnType<Client["listTools"]>> | undefined;
  // Only reads are cached, judged the same fail-closed way as everywhere else.
  const readOnly = (name: string) => !!listed?.tools.some((t) => t.name === name && isReadTool(t));

  return {
    listTools: (async () => {
      if (listed) return listed;
      await slot();
      listed = await client.listTools();
      return listed;
    }) as Client["listTools"],
    callTool: (async (params: CallArgs) => {
      const read = readOnly(params.name);
      const key = callKey(params.name, params.arguments);
      const hit = read ? cache.get(key) : undefined;
      if (hit && Date.now() - hit.at < cacheMs) return hit.result;
      await slot();
      const result = await client.callTool(params);
      if (read && !JSON.stringify((result as CallToolResult).content ?? "").includes("[RATE_LIMITED]")) cache.set(key, { at: Date.now(), result });
      return result;
    }) as Client["callTool"],
    close: () => client.close(),
  };
}
