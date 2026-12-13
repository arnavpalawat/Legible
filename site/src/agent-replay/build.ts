// Put the agent replay into a site folder, on its own (it does not touch the page's other files):
//
//     node site/src/agent-replay/build.ts -o mcp/site
//
// writes
//   agent-replay.html                         the standalone page: agent-replay.html?store=<slug>[&open=1]
//   agent-replay/replay.js                    replay.ts, compiled (exports mountAgentReplay)
//   agent-replay/data/index.json, <store>.json, <store>/*.jpg   the recorded runs (bench/replay_export.py writes them)
//   agent-replay/card-whop.html, card-bilt.html                  the store MCP's own checkout card (mcp/src), unchanged
// The card files are the same static HTML the MCP server serves as ui:// resources: no data, no secrets. The replay
// feeds them a recorded tool result over postMessage, as an MCP Apps host would.
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";
import { cardHtml } from "../../../mcp/src/checkout-card-html.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
export const DATA = join(HERE, "data");

function copyData(from: string, to: string) {
  mkdirSync(to, { recursive: true });
  for (const f of readdirSync(from)) {
    const a = join(from, f), b = join(to, f);
    if (statSync(a).isDirectory()) copyData(a, b);
    else if (/\.(json|jpg)$/.test(f) && f !== "geometry.json") copyFileSync(a, b);  // geometry.json is the exporter's own cache
  }
}

export function assembleAgentReplay(out: string, data: string = DATA): string {
  const dir = join(out, "agent-replay");
  rmSync(dir, { recursive: true, force: true });  // a store whose runs were removed loses its replay
  mkdirSync(dir, { recursive: true });
  copyFileSync(join(HERE, "page.html"), join(out, "agent-replay.html"));
  writeFileSync(join(dir, "replay.js"), stripTypeScriptTypes(readFileSync(join(HERE, "replay.ts"), "utf8")));
  copyFileSync(join(HERE, "beforeafter.html"), join(out, "beforeafter.html"));  // beforeafter.html?store=<slug>
  writeFileSync(join(dir, "beforeafter.js"), stripTypeScriptTypes(readFileSync(join(HERE, "beforeafter.ts"), "utf8")));
  writeFileSync(join(dir, "card-whop.html"), cardHtml("whop"));
  writeFileSync(join(dir, "card-bilt.html"), cardHtml("bilt"));
  if (existsSync(join(data, "index.json"))) copyData(data, join(dir, "data"));
  return out;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const { values: a } = parseArgs({ options: { out: { type: "string", short: "o", default: "site-out" } } });
  console.log(assembleAgentReplay(resolve(a.out)));
}
