// Threshold, a home concierge concept for the Bilt track: local web demo.
//   npm run demo                       live Bilt member account (writes run only after you approve them in the app)
//   npm run demo -- --replay [file]    recorded Bilt reads (default ../bilt-cassette.json); writes are mocked
// Options: --port <n> (default 5178), --mock-checkout (no Bilt Checkout calls), --no-open.
// Needs ANTHROPIC_API_KEY (or `ant auth login`). Checkout uses Bilt staging when BILT_CHECKOUT_CLIENT_SECRET is set in .env.local.
import { createServer } from "node:http";
import { appendFileSync, existsSync, readFileSync } from "node:fs";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";
import Anthropic from "@anthropic-ai/sdk";
import { loadCassette } from "@legible/mcp/src/bilt-replay.ts";
import { freshAccessToken, TOKEN_FILE } from "@legible/mcp/src/bilt-auth.ts";
import { biltCheckout, mockCheckout, type Item } from "./checkout.ts";
import { liveBilt, replayBilt, type BiltLike } from "./bilt-client.ts";
import { createDemo } from "./demo.ts";

const argv = process.argv.slice(2);
const flag = (name: string) => argv.includes(name);
const value = (name: string) => { const i = argv.indexOf(name); const v = argv[i + 1]; return i >= 0 && v && !v.startsWith("--") ? v : undefined; };

const repoRoot = fileURLToPath(new URL("../../", import.meta.url));
const envFile = process.env.DEMO_ENV_FILE ?? `${repoRoot}.env.local`;
if (existsSync(envFile)) process.loadEnvFile(envFile);

const port = Number(value("--port") ?? process.env.DEMO_PORT ?? 5178);
const replay = flag("--replay");
const cassettePath = value("--replay") ?? process.env.BILT_CASSETTE ?? `${repoRoot}bilt-cassette.json`;

let demo: Awaited<ReturnType<typeof createDemo>> | undefined;
let bilt: BiltLike;
if (replay) {
  if (!existsSync(cassettePath)) {
    console.error(`No Bilt recording at ${cassettePath}. Record one with mcp/src/bilt-probe.ts, or pass --replay <file>.`);
    process.exit(1);
  }
  bilt = await replayBilt(loadCassette(cassettePath), (w) => {
    appendFileSync(`${cassettePath}.writes.jsonl`, JSON.stringify(w) + "\n", { mode: 0o600 });
    demo?.mockWrite(w);
  });
  console.log("Bilt: replaying recorded reads. Write tools are mocked and logged; nothing is sent to Bilt.");
} else {
  try {
    await freshAccessToken(); // fail fast if the sign-in is missing or expired
  } catch (err) {
    console.error(`Bilt sign-in needed (${(err as Error).message}). Run, from the repo root:\n  node mcp/src/bilt-auth.ts login\n(token file: ${TOKEN_FILE})`);
    process.exit(1);
  }
  bilt = await liveBilt({ accessToken: freshAccessToken });
  console.log("Bilt: LIVE member account. Bilt writes run for real, and only after you approve them in the app.");
}

const catalog = JSON.parse(readFileSync(new URL("../catalog.json", import.meta.url), "utf8")) as { merchant: string; items: Item[] };
const secret = process.env.BILT_CHECKOUT_CLIENT_SECRET;
const useStaging = !!secret && !flag("--mock-checkout");
const origin = `http://localhost:${port}`;
const checkout = useStaging
  ? biltCheckout({
      clientId: process.env.BILT_CHECKOUT_CLIENT_ID ?? "partner-bilt-hackathon", clientSecret: secret!, ...catalog,
      // Bilt sends the member back here; the app then reads the session status from Bilt (the URL itself proves nothing).
      redirects: { paymentSuccess: `${origin}/?checkout=return`, sessionCancel: `${origin}/?checkout=cancel`, sessionExpired: `${origin}/?checkout=expired` },
    })
  : mockCheckout(catalog.merchant, catalog.items);
console.log(useStaging ? "Checkout: Bilt staging (Adyen test cards only)." : "Checkout: MOCK. Set BILT_CHECKOUT_CLIENT_SECRET in .env.local for Bilt staging.");

demo = await createDemo({
  anthropic: new Anthropic(),
  bilt, checkout, port,
  mode: replay ? "replay" : "live",
  checkoutMode: useStaging ? "staging" : "mock",
  staticDir: fileURLToPath(new URL("../web/dist", import.meta.url)),
  memberRef: "threshold-demo-member",
  log: (line) => console.log(`  ${new Date().toLocaleTimeString()} ${line}`),
});

// Bilt's return URLs use "localhost", which may resolve to IPv4 or IPv6: listen on both loopbacks, never on the network.
// If another process holds either loopback on this port, the browser could reach it instead of us: refuse to start.
const listen = (host: string) => new Promise<ReturnType<typeof createServer> | undefined>((ok, fail) => {
  const s = createServer(demo!.handler);
  s.once("error", (err: NodeJS.ErrnoException) =>
    host === "::1" && (err.code === "EADDRNOTAVAIL" || err.code === "EAFNOSUPPORT") ? ok(undefined) // no IPv6 loopback on this machine
    : fail(err.code === "EADDRINUSE" ? new Error(`Port ${port} is already in use on ${host}. Pick another: npm run demo -- --port <n>`) : err));
  s.listen(port, host, () => ok(s));
});
let v4: Awaited<ReturnType<typeof listen>>, v6: Awaited<ReturnType<typeof listen>>;
try {
  v4 = await listen("127.0.0.1");
  v6 = await listen("::1");
} catch (err) {
  console.error((err as Error).message);
  process.exit(1);
}

console.log(`\nThreshold is running at ${origin}\n`);
if (!flag("--no-open")) execFile("open", [origin], () => {});
const stop = () => { demo?.close(); v4?.close(); v6?.close(); process.exit(0); };
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
