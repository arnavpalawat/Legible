"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import type { DemoCurrent, DemoFile, HandoffContext } from "../lib/demo";
import { SiteAcceptButton } from "./SiteAccept";

const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:8000").replace(/\/+$/, "");

/** Only same-site relative paths from the file are allowed into the iframe. */
export function handoffUrl(path: string): string | null {
  if (!path.startsWith("/") || path.startsWith("//")) return null;
  return `${SITE_URL}${path}`;
}

// --- The Demo button, in the header row ---

export function DemoTab({ active, onClick }: { active: boolean; onClick: () => void }) {
  return (
    <motion.button
      type="button"
      onClick={onClick}
      whileHover={{ y: -1 }}
      whileTap={{ scale: 0.97 }}
      className="btn shrink-0"
      title={active ? "Leave demo mode" : "Replay a recorded run at high speed"}
    >
      <span className={`w-1.5 h-1.5 rounded-full ${active ? "bg-muted" : "bg-accent live-dot"}`} />
      {active ? "Exit demo" : "Demo"}
    </motion.button>
  );
}

// --- Banner strip ---

/** A step's label without the task id and the "(simulated)" suffix: the badge beside it already says which it is. */
const shortLabel = (label: string) =>
  label.replace(/\s*\(simulated\)$/, "").replace(/(?: for|:) [a-z0-9]+(?:[_-][a-z0-9]+)+/, "");

/** Recorded steps are green, simulated ones amber: the same two words everywhere in the demo. */
function SourceBadge({ real }: { real: boolean }) {
  return (
    <span
      className={`shrink-0 flex items-center gap-1.5 text-[12px] font-medium ${real ? "text-ok" : "text-warn"}`}
      title={real ? "This step is recorded from the real run" : "This step is simulated, not recorded from the real run"}
    >
      <span className={`w-1.5 h-1.5 rounded-full ${real ? "bg-ok" : "bg-warn"}`} />
      {real ? "Recorded" : "Simulated"}
    </span>
  );
}

export function DemoBanner({
  file,
  current,
  progress,
  speed,
  error,
}: {
  file: DemoFile | null;
  current: DemoCurrent | null;
  progress: number;
  speed: number;
  error: string | null;
}) {
  const [aboutOpen, setAboutOpen] = useState(false);
  const simulatedCount = file ? file.messages.filter((m) => m.simulated).length : 0;

  return (
    <div className="relative panel overflow-visible">
      <div className="flex items-center gap-4 h-10 px-4">
        <span className="shrink-0 text-[12px] font-medium text-accent">
          Demo · {speed ? `${speed}×` : "fast"} replay
        </span>
        <span className="w-px h-4 bg-line2" />
        <div className="flex-1 min-w-0 flex items-center gap-3">
          {error ? (
            <span className="truncate text-err">{error}</span>
          ) : current ? (
            <>
              <SourceBadge real={!current.simulated} />
              {/* Each step rolls in over the last one. */}
              <AnimatePresence mode="wait" initial={false}>
                <motion.span
                  key={current.label}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  transition={{ duration: 0.14 }}
                  className="truncate text-text"
                  title={current.source ? `${current.label} (source: ${current.source})` : current.label}
                >
                  {shortLabel(current.label) || "(unlabeled step)"}
                </motion.span>
              </AnimatePresence>
            </>
          ) : (
            <span className="text-muted">Loading recording…</span>
          )}
        </div>
        <button
          type="button"
          onClick={() => setAboutOpen((o) => !o)}
          className="shrink-0 text-[12px] text-text2 hover:text-text cursor-pointer transition-colors"
          aria-expanded={aboutOpen}
        >
          About {aboutOpen ? "▴" : "▾"}
        </button>
      </div>

      {/* Progress */}
      <div className="h-[2px] w-full bg-line rounded-b-xl overflow-hidden">
        <motion.div
          className="h-full"
          style={{ background: current?.simulated ? "var(--warn)" : "var(--accent)" }}
          animate={{ width: `${Math.round(progress * 1000) / 10}%` }}
          transition={{ duration: 0.3, ease: "easeOut" }}
        />
      </div>

      <AnimatePresence>
        {aboutOpen && (
          <motion.div
            initial={{ opacity: 0, y: -4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -4 }}
            transition={{ duration: 0.16 }}
            className="absolute right-0 top-full mt-2 z-[65] w-[440px] max-w-[90vw] rounded-xl p-4 text-[12px] leading-[18px] bg-raised border border-line2"
            style={{ boxShadow: "0 12px 32px rgb(0 0 0 / .4)" }}
          >
            {!file ? (
              <p className="text-muted">{error ?? "Recording not loaded yet."}</p>
            ) : (
              <>
                <p className="text-text mb-1">
                  Recorded loop run on <span className="fig">{file.store || file.url}</span>, replayed at {file.speed}×.
                  {file.duration_sec != null && <> Original duration {Math.round(file.duration_sec)}s.</>}
                </p>
                <p className="text-text2 mb-3">
                  {file.messages.length} steps, {simulatedCount} simulated
                  {simulatedCount > 0 && <> (marked <span className="text-warn">Simulated</span> while they play)</>}.
                  {file.generated && <> Generated {file.generated}.</>}
                </p>
                {file.notes && <p className="text-text2 mb-3 whitespace-pre-wrap">{file.notes}</p>}
                {file.sources.length > 0 && (
                  <ul className="flex flex-col gap-2">
                    {file.sources.map((s, i) => (
                      <li key={i} className="flex items-start gap-3">
                        <span className="w-[84px] shrink-0"><SourceBadge real={s.real} /></span>
                        <span className="text-text2">
                          {s.what}
                          {s.path && (
                            <span className="block fig text-[11px] text-muted break-all">
                              {s.path}
                              {s.lines && ` (lines ${s.lines})`}
                            </span>
                          )}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

// --- Done panel + agent replay overlay ---

const AUTO_CONTINUE_SECONDS = 4;

/** What the fix adds, for the caption: the replace text minus the find text when the fix appends to it. */
function addedText(fix: { find: string; replace: string }[]): string {
  const f = fix[0];
  if (!f) return "";
  const added = f.replace.startsWith(f.find) ? f.replace.slice(f.find.length) : f.replace;
  return added.replace(/^[\s,]+/, "").trim();
}

/** "8 of 45 → 0 of 45", from the replay's own recorded tallies: shoppers who picked the wrong plan, before and after. */
function tallyLine(ctx: HandoffContext | undefined): string {
  const b = ctx?.tally.before, a = ctx?.tally.after;
  if (!b || !a) return "";
  return `${b.wrong} of ${b.runs} → ${a.wrong} of ${a.runs}`;
}

export function DemoHandoff({ file, onReplay }: { file: DemoFile; onReplay: () => void }) {
  const [open, setOpen] = useState(false);
  // Counts down once, then continues into the replay; "Stay here", or opening/closing it by hand, stops it for good.
  const [count, setCount] = useState<number | null>(AUTO_CONTINUE_SECONDS);
  const src = file.handoff ? handoffUrl(file.handoff.path) : null;
  const [acceptSignal, setAcceptSignal] = useState(0);
  // "Apply this change" in the replay's before/after tab: close the replay, open Accept changes.
  useEffect(() => {
    const onMsg = (e: MessageEvent) => {
      const siteOrigin = (() => { try { return new URL(SITE_URL, window.location.href).origin; } catch { return ""; } })();
      if ((e.origin !== window.location.origin && e.origin !== siteOrigin) || e.data?.type !== "legible:accept") return;
      setOpen(false);
      setAcceptSignal(n => n + 1);
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, []);
  const ctx = file.handoff?.context;
  const added = ctx ? addedText(ctx.fix) : "";
  const tallies = tallyLine(ctx);

  useEffect(() => {
    if (count == null || !src) return;
    const id = setTimeout(() => {
      if (count <= 1) {
        setCount(null);
        setOpen(true);
      } else setCount(count - 1);
    }, 1000);
    return () => clearTimeout(id);
  }, [count, src]);

  const openNow = () => {
    setCount(null);
    setOpen(true);
  };

  return (
    <>
      <motion.div
        initial={{ opacity: 0, y: 24, scale: 0.96 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ type: "spring", stiffness: 300, damping: 26 }}
        className="fixed bottom-6 left-1/2 -translate-x-1/2 z-[55] rounded-xl bg-raised border border-line2 p-4 flex items-center gap-6 max-w-[calc(100vw-32px)]"
        style={{ boxShadow: "0 12px 32px rgb(0 0 0 / .4)" }}
      >
        <div className="min-w-0">
          <p className="flex items-center gap-2 font-medium text-text">
            <span className="w-2 h-2 rounded-full shrink-0 bg-ok" />
            Fix accepted{added && <span className="font-normal text-text2 truncate">“{added}”</span>}
          </p>
          {tallies && (
            <p className="mt-1 flex items-baseline gap-2 whitespace-nowrap">
              <span className="fig text-[20px] leading-7 text-text">{tallies}</span>
              <span className="text-[12px] text-text2">picked the wrong plan</span>
            </p>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {src && file.handoff && (
            <button type="button" onClick={openNow} className="btn btn-primary">
              Watch the agent
              {count != null && count > 0 && <span className="fig opacity-70">{count}s</span>}
            </button>
          )}
          {count != null && src && (
            <button type="button" onClick={() => setCount(null)} className="btn">
              Stay
            </button>
          )}
          <SiteAcceptButton tallies={tallies} openSignal={acceptSignal} />
          <button type="button" onClick={onReplay} className="btn">
            Replay
          </button>
        </div>
      </motion.div>

      <AnimatePresence>
        {open && src && file.handoff && (
          <motion.div
            initial={{ opacity: 0, scale: 0.98 }}
            animate={{ opacity: 1, scale: 1 }}
            exit={{ opacity: 0, scale: 0.98 }}
            transition={{ duration: 0.2, ease: [0.2, 0.8, 0.2, 1] }}
            className="fixed inset-0 z-[80] bg-bg"
            role="dialog"
            aria-modal="true"
            aria-label={file.handoff.label}
          >
            <iframe src={src} className="w-full h-full border-0" title={file.handoff.label} />
            <button type="button" onClick={() => setOpen(false)} className="btn absolute top-4 right-4 bg-card" aria-label="Close the replay">
              Close ✕
            </button>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
