"use client";

import { motion } from "framer-motion";

interface PageCompareProps {
  originalUrl: string;
  optimizedUrl: string;
  iteration: number;
  accepted: boolean | null;
}

export default function PageCompare({
  originalUrl,
  optimizedUrl,
  iteration,
  accepted,
}: PageCompareProps) {
  const rightGlowClass =
    accepted === null
      ? "glow-border-cyan"
      : accepted
        ? "glow-border-green glow-border-pulse"
        : "glow-border-red";

  return (
    <div className="flex gap-3 flex-1 min-h-0">
      {/* Original */}
      <div className="flex-1 flex flex-col min-h-0">
        <div className="flex items-center gap-2 mb-2">
          <div className="w-1.5 h-1.5 rounded-full bg-red-400/60" />
          <span className="text-[9px] uppercase tracking-[0.2em] text-white/30">
            Original
          </span>
        </div>
        <div className="flex-1 rounded-xl overflow-hidden glow-border-red relative">
          <div className="absolute inset-0 bg-gradient-to-b from-red-500/[0.03] to-transparent pointer-events-none z-10" />
          <iframe
            src={originalUrl}
            className="w-full h-full border-0 bg-white"
            title="Original page"
            sandbox="allow-scripts allow-same-origin"
          />
        </div>
      </div>

      {/* Optimized */}
      <div className="flex-1 flex flex-col min-h-0">
        <div className="flex items-center gap-2 mb-2">
          <motion.div
            className="w-1.5 h-1.5 rounded-full"
            style={{ backgroundColor: accepted === false ? "#ff3366" : "#00ff88" }}
            animate={
              accepted === null
                ? { opacity: [0.4, 1, 0.4] }
                : {}
            }
            transition={{ duration: 1.5, repeat: Infinity }}
          />
          <span className="text-[9px] uppercase tracking-[0.2em] text-white/30">
            Optimized
          </span>
          <span className="text-[9px] font-mono text-white/20">
            iter #{iteration}
          </span>
          {accepted !== null && (
            <motion.span
              initial={{ opacity: 0, scale: 0.8 }}
              animate={{ opacity: 1, scale: 1 }}
              className="text-[8px] font-mono font-bold uppercase tracking-wider px-1.5 py-0.5 rounded"
              style={{
                color: accepted ? "#00ff88" : "#ff3366",
                backgroundColor: accepted
                  ? "rgba(0,255,136,0.1)"
                  : "rgba(255,51,102,0.1)",
              }}
            >
              {accepted ? "ACCEPTED" : "REJECTED"}
            </motion.span>
          )}
        </div>
        <div className={`flex-1 rounded-xl overflow-hidden ${rightGlowClass} relative`}>
          <div
            className="absolute inset-0 pointer-events-none z-10"
            style={{
              background: accepted
                ? "linear-gradient(to bottom, rgba(0,255,136,0.03), transparent)"
                : accepted === false
                  ? "linear-gradient(to bottom, rgba(255,51,102,0.03), transparent)"
                  : "linear-gradient(to bottom, rgba(0,240,255,0.02), transparent)",
            }}
          />
          <iframe
            src={optimizedUrl}
            className="w-full h-full border-0 bg-white"
            title="Optimized page"
            sandbox="allow-scripts allow-same-origin"
          />
        </div>
      </div>
    </div>
  );
}
