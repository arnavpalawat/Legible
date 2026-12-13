"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import type { DemoCurrent, DemoFile, HandoffContext } from "../lib/demo";

const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:8000").replace(/\/+$/, "");

/** Only same-site relative paths from the file are allowed into the iframe. */
export function handoffUrl(path: string): string | null {
  if (!path.startsWith("/") || path.startsWith("//")) return null;
  return `${SITE_URL}${path}`;
}

// --- Bottom-right tab ---

export function DemoTab({ active, onClick }: { active: boolean; onClick: () => void }) {
  return (
    <motion.button
      type="button"
      onClick={onClick}
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      whileHover={{ scale: 1.04 }}
      whileTap={{ scale: 0.97 }}
      className="fixed bottom-4 right-4 z-[60] flex items-center gap-2 px-3 py-1.5 rounded-full font-mono text-[10px] uppercase tracking-wider cursor-pointer glass-card"
      style={{
        color: active ? "rgba(255,255,255,0.7)" : "#ff8a3d",
        border: `1px solid ${active ? "rgba(255,255,255,0.12)" : "rgba(255,138,61,0.35)"}`,
        boxShadow: active ? "none" : "0 0 16px rgba(255,138,61,0.15)",
      }}
      title={active ? "Leave demo mode" : "Replay a recorded run at high speed"}
    >
      <span
        className="w-1.5 h-1.5 rounded-full"
        style={{ backgroundColor: active ? "rgba(255,255,255,0.4)" : "#ff8a3d" }}
      />
      {active ? "Exit demo" : "Demo"}
    </motion.button>
  );
}

// --- Banner strip ---

function SimulatedBadge() {
  return (
    <motion.span
      initial={{ opacity: 0, scale: 0.9 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0, scale: 0.9 }}
      className="shrink-0 px-1.5 py-0.5 rounded text-[9px] font-mono font-bold uppercase tracking-wider"
      style={{ color: "#141415", background: "#e2a336" }}
      title="This step is simulated, not recorded from the real run"
    >
      Simulated
    </motion.span>
  );
}

function RecordedBadge() {
  return (
    <span
      className="shrink-0 px-1.5 py-0.5 rounded text-[9px] font-mono uppercase tracking-wider"
      style={{ color: "#4cc38a", border: "1px solid rgba(76,195,138,0.35)" }}
      title="This step is recorded from the real run"
    >
      Recorded
    </span>
  );
}

export function DemoBanner({
  file,
  current,
  progress,
  speed,
  error,
  done,
}: {
  file: DemoFile | null;
  current: DemoCurrent | null;
  progress: number;
  speed: number;
  error: string | null;
  done: boolean;
}) {
  const [aboutOpen, setAboutOpen] = useState(false);
  const simulatedCount = file ? file.messages.filter((m) => m.simulated).length : 0;

  return (
    <div className="relative glass-card rounded-xl overflow-visible" style={{ borderColor: "rgba(255,138,61,0.25)" }}>
      <div className="flex items-center gap-3 px-3 py-2">
        <span className="shrink-0 text-[10px] font-mono font-semibold uppercase tracking-wider" style={{ color: "#ff8a3d" }}>
          Demo · recorded run replayed at {speed ? `${speed}×` : "high speed"}
        </span>
        <span className="text-white/15">|</span>
        <div className="flex-1 min-w-0 flex items-center gap-2">
          {error ? (
            <span className="text-[11px] font-mono truncate" style={{ color: "#e5484d" }}>
              {error}
            </span>
          ) : current ? (
            <>
              <AnimatePresence mode="wait" initial={false}>
                {current.simulated ? <SimulatedBadge key="sim" /> : <RecordedBadge key="rec" />}
              </AnimatePresence>
              <span
                className="text-[11px] truncate"
                style={{ color: current.simulated ? "#e2a336" : "rgba(255,255,255,0.75)" }}
                title={current.source ? `source: ${current.source}` : undefined}
              >
                {current.label || "(unlabeled step)"}
              </span>
              {done && <span className="shrink-0 text-[10px] font-mono text-white/30">· end of recording</span>}
            </>
          ) : (
            <span className="text-[11px] font-mono text-white/30">Loading recording…</span>
          )}
        </div>
        <button
          type="button"
          onClick={() => setAboutOpen((o) => !o)}
          className="shrink-0 text-[10px] font-mono uppercase tracking-wider text-white/40 hover:text-white/70 cursor-pointer"
          aria-expanded={aboutOpen}
        >
          About this demo {aboutOpen ? "▴" : "▾"}
        </button>
      </div>

      {/* Progress bar */}
      <div className="h-[2px] w-full bg-white/5 rounded-b-xl overflow-hidden">
        <motion.div
          className="h-full"
          style={{ background: current?.simulated ? "#e2a336" : "#ff8a3d" }}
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
            className="absolute right-0 top-full mt-2 z-[65] w-[420px] max-w-[90vw] rounded-xl p-4 text-[11px] leading-relaxed"
            style={{ background: "#19191b", border: "1px solid rgba(255,255,255,0.1)", boxShadow: "0 12px 40px rgba(0,0,0,0.5)" }}
          >
            {!file ? (
              <p className="text-white/40">{error ?? "Recording not loaded yet."}</p>
            ) : (
              <>
                <p className="text-white/70 mb-1">
                  Recorded loop run on <span className="font-mono">{file.store || file.url}</span>, replayed at {file.speed}×.
                  {file.duration_sec != null && <> Original duration {Math.round(file.duration_sec)}s.</>}
                </p>
                <p className="text-white/50 mb-3">
                  {file.messages.length} steps, {simulatedCount} simulated
                  {simulatedCount > 0 && <> (marked <span style={{ color: "#e2a336" }}>SIMULATED</span> while they play)</>}.
                  {file.generated && <> Generated {file.generated}.</>}
                </p>
                {file.notes && <p className="text-white/60 mb-3 whitespace-pre-wrap">{file.notes}</p>}
                {file.sources.length > 0 && (
                  <ul className="flex flex-col gap-1.5">
                    {file.sources.map((s, i) => (
                      <li key={i} className="flex items-start gap-2">
                        <span
                          className="shrink-0 mt-[1px] px-1 rounded text-[9px] font-mono uppercase"
                          style={
                            s.real
                              ? { color: "#4cc38a", border: "1px solid rgba(76,195,138,0.35)" }
                              : { color: "#141415", background: "#e2a336" }
                          }
                        >
                          {s.real ? "Real" : "Simulated"}
                        </span>
                        <span className="text-white/60">
                          {s.what}
                          {s.path && (
                            <span className="block font-mono text-[10px] text-white/25 break-all">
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

/** "8 of 45 → 0 of 45 picked the wrong plan", from the replay's own recorded tallies. */
function tallyLine(ctx: HandoffContext | undefined): string {
  const b = ctx?.tally.before, a = ctx?.tally.after;
  if (!b || !a) return "";
  return `${b.wrong} of ${b.runs} → ${a.wrong} of ${a.runs} recorded shoppers picked the wrong plan`;
}

export function DemoHandoff({ file, onReplay }: { file: DemoFile; onReplay: () => void }) {
  const [open, setOpen] = useState(false);
  // Counts down once, then continues into the replay; "Stay here", or opening/closing it by hand, stops it for good.
  const [count, setCount] = useState<number | null>(AUTO_CONTINUE_SECONDS);
  const src = file.handoff ? handoffUrl(file.handoff.path) : null;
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
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        className="fixed bottom-16 left-1/2 -translate-x-1/2 z-[55] glass-card rounded-xl px-5 py-4 flex flex-col gap-3 max-w-[min(720px,calc(100vw-32px))]"
        style={{ border: "1px solid rgba(76,195,138,0.3)", boxShadow: "0 0 24px rgba(76,195,138,0.12)", background: "rgba(25,25,27,0.95)" }}
      >
        <div className="flex items-start gap-2">
          <span className="w-2 h-2 mt-1.5 rounded-full shrink-0" style={{ backgroundColor: "#4cc38a" }} />
          <div className="min-w-0">
            <p className="text-[12px] font-semibold text-white/85">The improved page is built</p>
            {added && (
              <p className="text-[11px] text-white/55 mt-0.5">
                Fix accepted: <span className="text-white/80">“{added}”</span>
                {tallies && <> · {tallies}</>}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-3 flex-wrap">
          {src && file.handoff && (
            <button
              type="button"
              onClick={openNow}
              className="px-3 py-1.5 rounded-lg text-[11px] font-medium cursor-pointer"
              style={{ background: "#ff8a3d", color: "#141415" }}
            >
              {file.handoff.label}
              {count != null && count > 0 && <span className="opacity-60"> · {count}s</span>}
            </button>
          )}
          {count != null && src && (
            <button
              type="button"
              onClick={() => setCount(null)}
              className="text-[10px] font-mono uppercase tracking-wider text-white/40 hover:text-white/70 cursor-pointer"
            >
              Stay here
            </button>
          )}
          <button
            type="button"
            onClick={onReplay}
            className="px-3 py-1.5 rounded-lg text-[11px] font-mono uppercase tracking-wider text-white/50 hover:text-white/80 cursor-pointer"
            style={{ border: "1px solid rgba(255,255,255,0.1)" }}
          >
            Replay demo
          </button>
        </div>
      </motion.div>

      <AnimatePresence>
        {open && src && file.handoff && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-[80] flex flex-col p-6 gap-3"
            style={{ background: "rgba(20,20,21,0.85)", backdropFilter: "blur(6px)" }}
            role="dialog"
            aria-modal="true"
            aria-label={file.handoff.label}
          >
            <div className="flex items-start gap-3">
              <div className="flex-1 min-w-0">
                <p className="text-[12px] font-semibold text-white/85 truncate">
                  {ctx?.task_id ? "Same task, same fix: now an AI agent shops the fixed page" : file.handoff.label}
                </p>
                {ctx && (
                  <p className="text-[11px] text-white/55 mt-0.5">
                    {ctx.task && <span className="italic">“{ctx.task}”</span>}
                    {added && <> · fix: “{added}”</>}
                    {tallies && <> · {tallies}</>}
                  </p>
                )}
                {ctx?.note && (
                  <p className="text-[10px] font-mono mt-1" style={{ color: "rgba(245,166,35,0.85)" }}>
                    {ctx.note}
                  </p>
                )}
              </div>
              <a
                href={src}
                target="_blank"
                rel="noopener noreferrer"
                className="text-[10px] font-mono uppercase tracking-wider text-white/50 hover:text-white/80 shrink-0 pt-1"
              >
                Open in new tab ↗
              </a>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  onReplay();
                }}
                className="px-3 py-1.5 rounded-lg text-[10px] font-mono uppercase tracking-wider text-white/60 hover:text-white/90 cursor-pointer shrink-0"
                style={{ border: "1px solid rgba(255,255,255,0.12)" }}
              >
                Replay demo
              </button>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="px-3 py-1.5 rounded-lg text-[10px] font-mono uppercase tracking-wider cursor-pointer shrink-0"
                style={{ background: "rgba(255,255,255,0.08)", color: "rgba(255,255,255,0.8)" }}
                aria-label="Close"
              >
                Close ✕
              </button>
            </div>
            <div className="flex-1 glass-card rounded-xl overflow-hidden">
              <iframe src={src} className="w-full h-full border-0 bg-white" title={file.handoff.label} />
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
