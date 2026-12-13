"use client";

import { motion, AnimatePresence } from "framer-motion";
import type { EditCard } from "../lib/mock-data";

interface EditCardsProps {
  edits: EditCard[];
}

const statusConfig = {
  pending: { border: "rgba(255,138,61,0.3)", bg: "rgba(255,138,61,0.05)", label: "PENDING", labelColor: "#ff8a3d" },
  accepted: { border: "rgba(76,195,138,0.3)", bg: "rgba(76,195,138,0.05)", label: "ACCEPTED", labelColor: "#4cc38a" },
  rejected: { border: "rgba(229,72,77,0.3)", bg: "rgba(229,72,77,0.05)", label: "REJECTED", labelColor: "#e5484d" },
  vetoed: { border: "rgba(229,72,77,0.5)", bg: "rgba(229,72,77,0.08)", label: "CRITIC VETO", labelColor: "#e5484d" },
};

export default function EditCards({ edits }: EditCardsProps) {
  return (
    <div className="flex flex-col gap-2 overflow-y-auto max-h-full pr-1 pb-2">
      <div className="flex items-center justify-between mb-1">
        <span className="text-[9px] uppercase tracking-[0.2em] text-white/30">
          Proposed Edits
        </span>
        <span className="text-[10px] font-mono text-white/20">
          {edits.length} edits
        </span>
      </div>
      <AnimatePresence mode="popLayout">
        {edits.map((edit, i) => {
          const cfg = statusConfig[edit.status];
          return (
            <motion.div
              key={edit.id}
              layout
              initial={{ opacity: 0, x: 40, scale: 0.95 }}
              animate={{ opacity: 1, x: 0, scale: 1 }}
              exit={{ opacity: 0, x: -40, scale: 0.95 }}
              transition={{ delay: i * 0.08, type: "spring", stiffness: 200, damping: 25 }}
              className="rounded-lg p-3 relative overflow-hidden"
              style={{
                background: cfg.bg,
                border: `1px solid ${cfg.border}`,
              }}
            >
              {/* Status badge */}
              <div className="flex items-center justify-between mb-2">
                <span
                  className="text-[8px] font-mono font-bold uppercase tracking-[0.15em] px-1.5 py-0.5 rounded"
                  style={{
                    color: cfg.labelColor,
                    backgroundColor: `${cfg.labelColor}15`,
                  }}
                >
                  {cfg.label}
                </span>
                <div className="flex items-center gap-2">
                  {edit.affects.map((a) => (
                    <span
                      key={a}
                      className="text-[7px] font-mono uppercase tracking-wider px-1 py-0.5 rounded"
                      style={{
                        color: a === "human" ? "#ff8a3d" : "#a78bfa",
                        backgroundColor: a === "human" ? "rgba(255,138,61,0.1)" : "rgba(167,139,250,0.1)",
                      }}
                    >
                      {a}
                    </span>
                  ))}
                  {edit.criticScore !== undefined && (
                    <span
                      className="text-[9px] font-mono font-bold"
                      style={{
                        color:
                          edit.criticScore >= 7
                            ? "#4cc38a"
                            : edit.criticScore >= 5
                              ? "#e2a336"
                              : "#e5484d",
                      }}
                    >
                      {edit.criticScore.toFixed(1)}
                    </span>
                  )}
                </div>
              </div>

              {/* Find → Replace diff */}
              <div className="space-y-1.5">
                <div className="flex items-start gap-1.5">
                  <span className="text-[9px] font-mono text-red-400/70 mt-0.5 shrink-0">−</span>
                  <span className="text-[11px] font-mono text-red-300/60 line-through leading-tight">
                    {edit.find}
                  </span>
                </div>
                <div className="flex items-start gap-1.5">
                  <span className="text-[9px] font-mono text-green-400/70 mt-0.5 shrink-0">+</span>
                  <span className="text-[11px] font-mono text-green-300/80 leading-tight">
                    {edit.replace}
                  </span>
                </div>
              </div>

              {/* Rationale */}
              <p className="text-[9px] text-white/30 mt-2 leading-relaxed italic">
                {edit.rationale}
              </p>

              {/* Subtle glow on accepted */}
              {edit.status === "accepted" && (
                <motion.div
                  className="absolute inset-0 pointer-events-none rounded-lg"
                  animate={{
                    boxShadow: [
                      "inset 0 0 20px rgba(76,195,138,0.05)",
                      "inset 0 0 40px rgba(76,195,138,0.1)",
                      "inset 0 0 20px rgba(76,195,138,0.05)",
                    ],
                  }}
                  transition={{ duration: 3, repeat: Infinity }}
                />
              )}
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}
