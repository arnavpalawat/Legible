// Bilt Member MCP sign-in (OAuth 2.1 + PKCE, public client "hackathon-connector").
// `node src/bilt-auth.ts login` opens the consent page and stores tokens in ../.env.bilt-tokens
// (gitignored by `.env.*`, mode 600). Tokens are never printed.
import { createServer } from "node:http";
import { createHash, randomBytes } from "node:crypto";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { execFile } from "node:child_process";
import { fileURLToPath } from "node:url";

const REALM = "https://www.bilt.com/realms/BILT/protocol/openid-connect";
const CLIENT_ID = "hackathon-connector";
const REDIRECT = "http://127.0.0.1:45454/callback";
// BILT_TOKEN_FILE lets a git worktree use the main checkout's sign-in.
export const TOKEN_FILE = process.env.BILT_TOKEN_FILE ?? fileURLToPath(new URL("../../.env.bilt-tokens", import.meta.url));

interface Tokens { access_token: string; refresh_token: string }

async function tokenRequest(body: Record<string, string>): Promise<Tokens> {
  const res = await fetch(`${REALM}/token`, { method: "POST", body: new URLSearchParams({ client_id: CLIENT_ID, ...body }) });
  if (!res.ok) throw new Error(`Bilt token endpoint returned ${res.status}`);
  const t = (await res.json()) as Tokens;
  writeFileSync(TOKEN_FILE, JSON.stringify({ refresh_token: t.refresh_token }), { mode: 0o600 });
  return t;
}

// Access tokens last 15 minutes, so every run starts from the refresh token (valid up to 5 days).
export async function freshAccessToken(): Promise<string> {
  if (!existsSync(TOKEN_FILE)) throw new Error("Not signed in to Bilt. Run: node src/bilt-auth.ts login");
  const { refresh_token } = JSON.parse(readFileSync(TOKEN_FILE, "utf8"));
  return (await tokenRequest({ grant_type: "refresh_token", refresh_token })).access_token;
}

export async function login() {
  const verifier = randomBytes(32).toString("base64url");
  const state = randomBytes(16).toString("base64url");
  const url = `${REALM}/auth?${new URLSearchParams({
    response_type: "code", client_id: CLIENT_ID, redirect_uri: REDIRECT, scope: "member:account:manage", state,
    code_challenge: createHash("sha256").update(verifier).digest("base64url"), code_challenge_method: "S256",
  })}`;
  // The URL holds no secret: PKCE keeps the verifier local.
  console.log(`Opening Bilt sign-in. If no browser opens, visit:\n${url}`);
  execFile("open", [url], () => {});
  const code = await new Promise<string>((resolve, reject) => {
    const srv = createServer((req, res) => {
      const q = new URL(req.url ?? "", REDIRECT).searchParams;
      if (!req.url?.startsWith("/callback")) return void res.writeHead(404).end();
      res.end("Signed in to Bilt. You can close this tab.");
      srv.close();
      q.get("state") === state && q.get("code") ? resolve(q.get("code")!) : reject(new Error(`Sign-in failed: ${q.get("error") ?? "state mismatch"}`));
    }).listen(45454, "127.0.0.1");
  });
  await tokenRequest({ grant_type: "authorization_code", code, redirect_uri: REDIRECT, code_verifier: verifier });
  console.log(`Signed in. Refresh token saved to ${TOKEN_FILE}`);
}

if (process.argv[1] === fileURLToPath(import.meta.url) && process.argv[2] === "login") {
  login().catch((e) => { console.error(e.message); process.exit(1); });
}
