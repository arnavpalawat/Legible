"use client";

// Accept changes / Versions for the demo, on a real whop.site store. Two backends, same endpoint shapes:
// - laptop: the local owner API (loop/owner_api.py, `python -m loop.server`, default http://127.0.0.1:8791), only
//   reachable from localhost;
// - live site: NEXT_PUBLIC_OWNER_API=/api/site (mcp/src/site-demo.ts, a same-origin Netlify function holding the
//   DesignForge owner's key, allowlisted to promote only the draft and the original build). Then the buttons work on
//   legibleperi.netlify.app/loop/ too. If it asks for a passcode, the card prompts once (kept in sessionStorage).
// Anywhere else, or with no backend answering, the buttons are disabled: never faked.

import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";

// python -m loop.site_demo writes /tmp/loop-out/legible-demo; with --store designforge, /tmp/loop-out/designforge-demo
const RUN = process.env.NEXT_PUBLIC_DEMO_RUN || "legible-demo";
const DF = RUN === "designforge-demo";
const API = (process.env.NEXT_PUBLIC_OWNER_API || "http://127.0.0.1:8791").replace(/\/+$/, "");

type Fix = { find: string; replace: string; visible?: boolean; excerpt?: string | null };
type Live = { url: string; served_build: string | null; draft_build_id: string; before_build_id: string; fix_live: boolean; fixes: Fix[] };
type Build = { build_id: string; created_at: string; status: string; is_live: boolean; from_legible: boolean; summary: string; can_revert: boolean };
type History = { live_build_id: string | null; builds: Build[] };

// A relative API (/api/site) is served by whichever site hosts this page, so it works on any host.
const SAME_ORIGIN = API.startsWith("/");
const isLocal = () => typeof window !== "undefined"
  && (SAME_ORIGIN || ["localhost", "127.0.0.1"].includes(window.location.hostname));
const PASS_KEY = "legible-demo-passcode";
const passcode = () => { try { return sessionStorage.getItem(PASS_KEY) || ""; } catch { return ""; } };

async function call<T>(path: string, body?: object, retried = false): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json", "X-Legible-Owner": "1" };
  if (body && passcode()) headers["X-Demo-Passcode"] = passcode();
  const r = await fetch(`${API}/runs/${RUN}${path}`, body
    ? { method: "POST", headers, body: JSON.stringify(body) }
    : { cache: "no-store" });
  const d = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (r.status === 401 && d.passcode_required && body && !retried) {
    const p = window.prompt("Passcode for the live demo") || "";
    if (p) {
      try { sessionStorage.setItem(PASS_KEY, p); } catch { /* private mode: ask again next time */ }
      return call<T>(path, body, true);
    }
  }
  if (r.status === 401 && d.passcode_required) { try { sessionStorage.removeItem(PASS_KEY); } catch { /* */ } }
  if (!r.ok) throw new Error(d.error || `HTTP ${r.status}`);
  return d as T;
}

export function SiteAcceptButton({ tallies, openSignal = 0 }: { tallies?: string; openSignal?: number }) {
  const [open, setOpen] = useState(false);
  // The replay's "Apply this change" (in its iframe) asks the dashboard to open this dialog.
  useEffect(() => { if (openSignal > 0) setOpen(true); }, [openSignal]);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="btn">{DF ? "Accept on DesignForge" : "Accept on our store"}</button>
      {open && <SiteAcceptPanel tallies={tallies} onClose={() => setOpen(false)} />}
    </>
  );
}

function SiteAcceptPanel({ tallies, onClose }: { tallies?: string; onClose: () => void }) {
  const [tab, setTab] = useState<"accept" | "versions">("accept");
  const [live, setLive] = useState<Live | null>(null);
  const [hist, setHist] = useState<History | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [frameKey, setFrameKey] = useState(0);
  const local = isLocal();
  const [reachable, setReachable] = useState<boolean | null>(null);

  const refresh = useCallback(async (): Promise<Live | null> => {
    try {
      const [l, h] = await Promise.all([call<Live>("/live"), call<History>("/history")]);
      setLive(l); setHist(h); setReachable(true); setFrameKey((k) => k + 1);
      return l;
    } catch (e) {
      setReachable(false); setErr(String((e as Error).message || e));
      return null;
    }
  }, []);

  useEffect(() => { if (local) refresh(); else setReachable(false); }, [local, refresh]);

  const act = async (label: string, path: string, body: object) => {
    setBusy(label); setErr(null);
    let target: string | undefined;
    try { target = (await call<{ build_id?: string }>(path, body)).build_id; } catch (e) { setErr(String((e as Error).message || e)); }
    // Whop's edge takes a few seconds to serve a promoted build: re-check the live page until it does (up to ~45 s).
    for (let i = 0; i < 15; i++) {
      const l = await refresh();
      if (!target || !l || l.served_build === target) break;
      await new Promise((r) => setTimeout(r, 3000));
    }
    setBusy(null);
  };

  const disabled = !local || reachable === false || busy != null;
  const fix = live?.fixes[0];
  const note = !local || reachable === false
    ? (SAME_ORIGIN ? "The live demo is not answering on this site. Disabled here." : "Runs on the presenter's laptop (local loop server). Disabled here.")
    : null;

  // Portal to <body>: the demo's end card is animated (a transform), which would trap a fixed dialog inside it.
  return createPortal(
    <div className="fixed inset-0 z-[85] bg-bg/95 flex items-start justify-center overflow-auto p-6" role="dialog" aria-modal="true">
      <div className="panel w-full max-w-[1100px] p-5 flex flex-col gap-4">
        <div className="flex items-center gap-3">
          <p className="font-medium text-text">{DF ? "Live on DesignForge" : "Live on our own store: the same fix"}</p>
          <span className="text-[12px] text-text2">{DF ? "The accepted fix. Writes to designforge-pro.whop.site with its owner's Whop key." : "The replay was DesignForge (recorded). This writes to our Legible test store."}</span>
          <div className="flex-1" />
          <button type="button" className={`btn ${tab === "accept" ? "btn-primary" : ""}`} onClick={() => setTab("accept")}>Accept changes</button>
          <button type="button" className={`btn ${tab === "versions" ? "btn-primary" : ""}`} onClick={() => setTab("versions")}>Versions</button>
          <button type="button" className="btn" onClick={onClose}>Close ✕</button>
        </div>
        {note && <p className="text-warn text-[13px]">{note}</p>}
        {err && <p className="text-err text-[13px] break-all">{err}</p>}

        {tab === "accept" ? (
          <div className="flex flex-col gap-2 text-[13px]">
            {fix ? (
              <>
                <p className="text-text2">Before: <span className="text-text">“{fix.find}”</span></p>
                <p className="text-text2">After: <span className="text-text">“{fix.find}<mark className="bg-accent text-[#141415] px-0.5">{fix.replace.slice(fix.find.length)}</mark>”</span></p>
              </>
            ) : <p className="text-muted">{note ? "" : "Loading the draft…"}</p>}
            {tallies && <p className="text-text2">DesignForge replay (recorded): <span className="fig text-text">{tallies}</span> picked the wrong plan</p>}
            <p className="text-text2">Draft build <span className="fig">{live?.draft_build_id ?? "?"}</span> · live now <span className="fig">{live?.served_build ?? "?"}</span> ·{" "}
              {live ? (live.fix_live ? <span className="text-ok">fix is live</span> : <span className="text-text2">fix not live</span>) : "?"}</p>
            <div className="flex gap-2">
              <button type="button" className="btn btn-primary" disabled={disabled || !!live?.fix_live} onClick={() => act("accept", "/accept", {})}>
                {busy === "accept" ? "Promoting + live check…" : "Accept changes"}
              </button>
              <button type="button" className="btn" disabled={disabled || !live?.fix_live} onClick={() => act("undo", "/undo", {})}>
                {busy === "undo" ? "Rolling back…" : "Undo"}
              </button>
            </div>
          </div>
        ) : (
          <table className="text-[12px] w-full">
            <tbody>
              {(hist?.builds ?? []).map((b) => (
                <tr key={b.build_id} className="border-t border-line">
                  <td className="py-1.5 pr-3 fig">{b.build_id}</td>
                  <td className="pr-3 text-text2">{b.created_at?.slice(0, 16).replace("T", " ")}</td>
                  <td className="pr-3">{b.is_live ? <span className="text-ok">● live</span> : <span className="text-muted">{b.status}</span>}</td>
                  <td className="pr-3 text-text2 max-w-[460px] truncate" title={b.summary}>{b.summary}</td>
                  <td className="text-right">
                    {b.can_revert && (
                      <button type="button" className="btn" disabled={disabled} onClick={() => act(b.build_id, "/revert", { build_id: b.build_id })}>
                        {busy === b.build_id ? "Reverting…" : "Revert to this"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {live?.url && local && reachable && (
          <div>
            <p className="text-[12px] text-text2 mb-1">The live page now ({live.url}){fix?.excerpt && <> · <span className="text-text">…{fix.excerpt}…</span></>}</p>
            <iframe key={frameKey} src={`${live.url}/?legible_nocache=${frameKey}-${Date.now()}`} className="w-full h-[420px] border border-line rounded-lg bg-white" title="Live store page" />
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
