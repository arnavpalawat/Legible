// Sign in with Whop + Legible Pro, from the browser's side. Everything that decides access lives on the server
// (mcp/src/whop-api.ts): this file only asks it. Same origin: in dev, vite proxies /api to the local MCP server.
import { useCallback, useEffect, useRef, useState } from "react";

const API = "/api/whop";

export interface WhopConfig { sign_in: boolean; environment: "production" | "sandbox"; plan_id: string; checkout_url: string }
export type Pro =
  | { unlocked: true; source: "webhook"; payment_id: string; until: string }
  | { unlocked: true; source: "membership"; product_id: string }
  | { unlocked: false; reason: string };
export interface WhopUser { id: string; name: string | null; username: string | null }
export interface WhopSession { signed_in: boolean; sign_in?: boolean; user?: WhopUser; pro?: Pro }

const POLL_MS = 2_500;
const POLL_FOR_MS = 3 * 60_000;

async function getJSON<T>(path: string): Promise<T | null> {
  try {
    const r = await fetch(`${API}/${path}`, { credentials: "same-origin", cache: "no-store" });
    if (!r.ok || !r.headers.get("content-type")?.includes("application/json")) return null;
    return (await r.json()) as T;
  } catch {
    return null;
  }
}

/** `whop=signin_failed` on the URL after a failed sign-in (the server adds it); read once, then removed. */
function takeSigninFlag(): boolean {
  const u = new URL(window.location.href);
  if (u.searchParams.get("whop") !== "signin_failed") return false;
  u.searchParams.delete("whop");
  window.history.replaceState(null, "", u.pathname + u.search + u.hash);
  return true;
}

const SIGNIN_FAILED = typeof window !== "undefined" && takeSigninFlag();

export function useWhopAccount() {
  // null while loading; config === null after loading means there is no API here (a static deploy)
  const [loaded, setLoaded] = useState(false);
  const [config, setConfig] = useState<WhopConfig | null>(null);
  const [session, setSession] = useState<WhopSession | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [timedOut, setTimedOut] = useState(false);
  const timer = useRef<number | undefined>(undefined);

  const refresh = useCallback(async () => {
    const s = await getJSON<WhopSession>("session");
    if (s) setSession(s);
    return s;
  }, []);

  useEffect(() => {
    let live = true;
    (async () => {
      const c = await getJSON<WhopConfig>("config");
      const s = c ? await getJSON<WhopSession>("session") : null;
      if (!live) return;
      setConfig(c);
      setSession(s);
      setLoaded(true);
    })();
    return () => {
      live = false;
      window.clearTimeout(timer.current);
    };
  }, []);

  /** After the checkout completes: poll until the server says Legible Pro is on (webhook or membership). */
  const waitForUnlock = useCallback(() => {
    window.clearTimeout(timer.current);
    setWaiting(true);
    setTimedOut(false);
    const started = Date.now();
    const tick = async () => {
      const s = await refresh();
      if (s?.pro?.unlocked) return setWaiting(false);
      if (Date.now() - started > POLL_FOR_MS) {
        setWaiting(false);
        setTimedOut(true);
        return;
      }
      timer.current = window.setTimeout(tick, POLL_MS);
    };
    void tick();
  }, [refresh]);

  const signOut = useCallback(async () => {
    await fetch(`${API}/logout`, { method: "POST", credentials: "same-origin" }).catch(() => undefined);
    setSession({ signed_in: false, sign_in: config?.sign_in });
  }, [config]);

  const here = () => window.location.pathname + window.location.search + window.location.hash;
  const signInHref = () => `${API}/login?return=${encodeURIComponent(here())}`;

  return { loaded, available: config !== null, config, session, waiting, timedOut, signinFailed: SIGNIN_FAILED, waitForUnlock, refresh, signOut, signInHref };
}

export interface FixPackFix {
  rank: number; id: string; title: string; fix: string; why: string; affects: string; severity: string; where: string;
}
export interface FixPack {
  schema: string; store: { slug: string; name: string; url: string | null }; generated_at: string; fixes: FixPackFix[];
  proven: null | { fix_text: string; ab: { runs: number; wrong_before: number; wrong_after: number; control: number; p: number } };
}

/** The paid fix pack for a store. The server answers 401/402 unless this Whop user has Legible Pro. */
export async function fetchFixPack(slug: string): Promise<{ pack: FixPack; raw: string } | { error: number }> {
  try {
    const r = await fetch(`${API}/pro/fixpack?store=${encodeURIComponent(slug)}`, { credentials: "same-origin", cache: "no-store" });
    if (!r.ok) return { error: r.status };
    const raw = await r.text();
    return { pack: JSON.parse(raw) as FixPack, raw };
  } catch {
    return { error: 0 };
  }
}

export function download(filename: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1_000);
}
