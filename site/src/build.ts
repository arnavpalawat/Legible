// Put the page (index.html and src/app.ts, compiled) and the report data it reads into one folder any static host can serve.
//
//     node site/src/build.ts -o mcp/site [--scan-api /api] [--data web/public/data]
//
// The page holds no store data. When it opens it fetches data/index.json and data/<slug>/report.json, the files
// web/build_data.py writes for the web app, so both surfaces show the same scans and runs. With --scan-api (default
// $LEGIBLE_SCAN_API) the folder also gets data/try.json, which turns on the page's "Scan this store" button.
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { parseArgs } from "node:util";

const SITE = resolve(dirname(fileURLToPath(import.meta.url)), "..");
export const DATA = resolve(SITE, "..", "web", "public", "data");
export const DEMO_STORE = "designforge-pro";  // the store whose recorded run the dashboard plays in demo mode

export function assemble(out: string, data: string = DATA, scanApi = "", vizUrl = "", demoStore = DEMO_STORE, demoUrl = ""): string {
  if (!existsSync(join(data, "index.json"))) throw new Error(`No index.json in ${data}. Run web/build_data.py first.`);
  mkdirSync(join(out, "data"), { recursive: true });
  copyFileSync(join(SITE, "index.html"), join(out, "index.html"));
  writeFileSync(join(out, "app.js"), stripTypeScriptTypes(readFileSync(join(SITE, "src", "app.ts"), "utf8")));
  copyFileSync(join(data, "index.json"), join(out, "data", "index.json"));
  for (const slug of readdirSync(data)) {
    if (!existsSync(join(data, slug, "report.json"))) continue;
    mkdirSync(join(out, "data", slug), { recursive: true });
    for (const f of readdirSync(join(data, slug))) {  // the report, a confirmed fix's proof, and the before/after images
      if (f === "report.json" || f === "proof.json" || f.endsWith(".jpg")) copyFileSync(join(data, slug, f), join(out, "data", slug, f));
    }
  }
  const tryFile = join(out, "data", "try.json");
  // vizUrl: the loop dashboard address, ending where the store URL goes (a local demo; see POLLY_LOOK_HERE.md).
  if (scanApi || vizUrl) writeFileSync(tryFile, JSON.stringify({ ...(scanApi && { api: scanApi.replace(/\/+$/, "") }), ...(vizUrl && { vizUrl }) }));
  else rmSync(tryFile, { force: true });  // an old folder must not keep a button that leads nowhere
  // demoStore: the page's Demo tab opens the loop dashboard replaying that store's recorded run. It shows only when
  // vizUrl is set too (the dashboard has an address), or when demoUrl names a hosted copy of the dashboard (/loop/ on
  // the live site: only its recorded demo works there, there is no loop server). An empty demoStore turns it off.
  const demoFile = join(out, "data", "demo.json");
  if (demoStore) writeFileSync(demoFile, JSON.stringify({ store: demoStore, ...(demoUrl && { url: demoUrl }) }));
  else rmSync(demoFile, { force: true });
  return out;
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const { values: a } = parseArgs({ options: {
    out: { type: "string", short: "o", default: "site-out" },
    data: { type: "string", default: DATA },
    "scan-api": { type: "string", default: process.env.LEGIBLE_SCAN_API ?? "" },
    "viz-url": { type: "string", default: process.env.LEGIBLE_VIZ_URL ?? "" },
    "demo-store": { type: "string", default: process.env.LEGIBLE_DEMO_STORE ?? DEMO_STORE },
    "demo-url": { type: "string", default: process.env.LEGIBLE_DEMO_URL ?? "" },
  } });
  console.log(assemble(resolve(a.out), resolve(a.data), a["scan-api"], a["viz-url"], a["demo-store"], a["demo-url"]));
}
