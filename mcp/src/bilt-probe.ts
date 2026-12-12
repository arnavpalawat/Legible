// Read-only probe of the live Bilt Member MCP through the recorder (write tools fail closed there).
//   node src/bilt-probe.ts tools                      list tools + required args
//   node src/bilt-probe.ts call name '{"arg":1}' ...  call read tools, record into ../bilt-cassette.json
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";

const [cmd, ...rest] = process.argv.slice(2);
const client = new Client({ name: "legible-bilt-probe", version: "0.1.0" });
// BILT_CASSETTE overrides the recording path (e.g. the main checkout's, from a git worktree).
await client.connect(new StdioClientTransport({
  command: "node", args: ["src/bilt-replay-cli.ts", "record", process.env.BILT_CASSETTE ?? "../bilt-cassette.json"],
  env: process.env as Record<string, string>,
}));
if (cmd === "tools") {
  const { tools } = await client.listTools();
  for (const t of tools) {
    const req = (t.inputSchema as any)?.required ?? [];
    const props = Object.keys((t.inputSchema as any)?.properties ?? {});
    console.log(`${t.name}  req=[${req}]  args=[${props}]  ${t.annotations?.readOnlyHint ? "RO" : ""}`);
  }
} else if (cmd === "call") {
  for (let i = 0; i < rest.length; i += 2) {
    const name = rest[i], args = JSON.parse(rest[i + 1] ?? "{}");
    const r: any = await client.callTool({ name, arguments: args });
    const text = (r.content ?? []).map((c: any) => c.text ?? "").join(" ").replace(/\s+/g, " ");
    console.log(`== ${name}${r.isError ? " [ERROR]" : ""}: ${text.slice(0, 700)}`);
    await new Promise((res) => setTimeout(res, 1500)); // stay well under 60 calls/min
  }
}
await client.close();
