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

// --- The Demo button, in the header row ---

export function DemoTab({ active, onClick }: { active: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="btn shrink-0" title={active ? "Leave demo mode" : "Replay a recorded run at high speed"}>
      <span className={`w-1.5 h-1.5 rounded-full ${active ? "bg-muted" : "bg-accent"}`} />
      {active ? "Exit demo" : "Demo"}
    </button>
  );
}

// --- Banner strip ---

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
    <div className="relative panel overflow-visible">
      <div className="flex items-center gap-4 h-10 px-4">
        <span className="shrink-0 text-[12px] font-medium text-accent">
          Demo · recorded run replayed at {speed ? `${speed}×` : "high speed"}
        </span>
        <span className="w-px h-4 bg-line2" />
        <div className="flex-1 min-w-0 flex items-center gap-3">
          {error ? (
            <span className="truncate text-err">{error}</span>
          ) : current ? (
            <>
              <SourceBadge real={!current.simulated} />
              <span className="truncate text-text" title={current.source ? `source: ${current.source}` : undefined}>
                {current.label || "(unlabeled step)"}
              </span>
              {done && <span className="shrink-0 text-muted">· end of recording</span>}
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
          About this demo {aboutOpen ? "▴" : "▾"}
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
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.24, ease: [0.2, 0.8, 0.2, 1] }}
        className="fixed bottom-6 left-1/2 -translate-x-1/2 z-[55] rounded-xl bg-raised border border-line2 p-4 flex flex-col gap-3 max-w-[min(720px,calc(100vw-32px))]"
        style={{ boxShadow: "0 12px 32px rgb(0 0 0 / .4)" }}
      >
        <div className="flex items-start gap-3">
          <span className="w-2 h-2 mt-1.5 rounded-full shrink-0 bg-ok" />
          <div className="min-w-0">
            <p className="font-medium text-text">The improved page is built</p>
            {added && (
              <p className="text-[12px] leading-[18px] text-text2 mt-1">
                Fix accepted: <span className="text-text">“{added}”</span>
                {tallies && <> · {tallies}</>}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {src && file.handoff && (
            <button type="button" onClick={openNow} className="btn btn-primary">
              {file.handoff.label}
              {count != null && count > 0 && <span className="fig opacity-70">{count}s</span>}
            </button>
          )}
          {count != null && src && (
            <button type="button" onClick={() => setCount(null)} className="btn">
              Stay here
            </button>
          )}
          <button type="button" onClick={onReplay} className="btn">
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
            transition={{ duration: 0.16 }}
            className="fixed inset-0 z-[80] flex flex-col p-4 gap-3 bg-bg"
            role="dialog"
            aria-modal="true"
            aria-label={file.handoff.label}
          >
            <div className="flex items-start gap-3 px-1">
              <div className="flex-1 min-w-0">
                <p className="font-medium text-text truncate">
                  {ctx?.task_id ? "Same task, same fix: now an AI agent shops the fixed page" : file.handoff.label}
                </p>
                {ctx && (
                  <p className="text-[12px] leading-[18px] text-text2 mt-1">
                    {ctx.task && <span>“{ctx.task}”</span>}
                    {added && <> · fix: “{added}”</>}
                    {tallies && <> · {tallies}</>}
                  </p>
                )}
                {ctx?.note && <p className="text-[12px] leading-[18px] text-warn mt-1">{ctx.note}</p>}
              </div>
              <a href={src} target="_blank" rel="noopener noreferrer" className="btn shrink-0">
                Open in new tab ↗
              </a>
              <button
                type="button"
                onClick={() => {
                  setOpen(false);
                  onReplay();
                }}
                className="btn shrink-0"
              >
                Replay demo
              </button>
              <button type="button" onClick={() => setOpen(false)} className="btn shrink-0" aria-label="Close">
                Close ✕
              </button>
            </div>
            <div className="flex-1 panel overflow-hidden">
              <iframe src={src} className="w-full h-full border-0 bg-white" title={file.handoff.label} />
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </>
  );
}
