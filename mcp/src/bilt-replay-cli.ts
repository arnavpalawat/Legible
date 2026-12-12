// Run the Bilt stand-in over stdio, for Claude Code or the benchmark runner:
//   node src/bilt-replay-cli.ts replay [cassette.json]
//   node src/bilt-replay-cli.ts record [cassette.json]   (needs `node src/bilt-auth.ts login` first)
// Write-tool attempts are appended to <cassette>.writes.jsonl.
import { appendFileSync } from "node:fs";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";
import { createBiltReplayServer, fileSaver, loadCassette } from "./bilt-replay.ts";
import { freshAccessToken } from "./bilt-auth.ts";

const [mode, path = "bilt-cassette.json"] = process.argv.slice(2);
if (mode !== "record" && mode !== "replay") {
  console.error("usage: bilt-replay-cli.ts record|replay [cassette.json]");
  process.exit(1);
}

let upstream: Client | undefined;
if (mode === "record") {
  // shortcut: one access token per process (15 min). Restart the recorder if a session runs longer.
  const token = await freshAccessToken();
  upstream = new Client({ name: "legible-bilt-recorder", version: "0.1.0" });
  await upstream.connect(new StreamableHTTPClientTransport(new URL("https://mcp.bilt.com/mcp"), {
    requestInit: { headers: { Authorization: `Bearer ${token}` } },
  }));
}

const server = createBiltReplayServer({
  mode, upstream, cassette: loadCassette(path), save: fileSaver(path),
  // BILT_WRITES_LOG: where mocked write attempts go (a benchmark run keeps one log per run).
  onWrite: (w) => appendFileSync(process.env.BILT_WRITES_LOG ?? `${path}.writes.jsonl`, JSON.stringify(w) + "\n"),
});
await server.connect(new StdioServerTransport());
