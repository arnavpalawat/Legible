"use client";

import { motion, AnimatePresence } from "framer-motion";
import type { EditCard } from "../lib/mock-data";

interface EditCardsProps {
  edits: EditCard[];
  loading?: boolean;
}

const statusConfig = {
  pending: { label: "Pending", color: "var(--accent)" },
  accepted: { label: "Accepted", color: "var(--ok)" },
  rejected: { label: "Rejected", color: "var(--err)" },
  vetoed: { label: "Critic veto", color: "var(--err)" },
};

const criticColor = (score: number) => (score >= 7 ? "var(--ok)" : score >= 5 ? "var(--warn)" : "var(--err)");

export default function EditCards({ edits, loading = false }: EditCardsProps) {
  const waiting = loading || edits.length === 0;

  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="flex items-center justify-between mb-3">
        <span className="label">Proposed edits</span>
        <span className="fig text-[12px] text-muted">{waiting ? "Waiting" : `${edits.length} ${edits.length === 1 ? "edit" : "edits"}`}</span>
      </div>
      {waiting && <p className="text-muted">No edits yet. They appear here as the loop writes them.</p>}
      <div className="flex flex-col gap-2 overflow-y-auto min-h-0 pr-1">
        <AnimatePresence mode="popLayout">
          {edits.map((edit) => {
            const cfg = statusConfig[edit.status];
            return (
              <motion.div
                key={edit.id}
                layout
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.24, ease: [0.2, 0.8, 0.2, 1] }}
                className="rounded-lg border border-line bg-bg p-3"
              >
                <div className="flex items-center justify-between gap-3 mb-2">
                  <span className="flex items-center gap-2 text-[12px] font-medium" style={{ color: cfg.color }}>
                    <span className="w-1.5 h-1.5 rounded-full" style={{ backgroundColor: cfg.color }} />
                    {cfg.label}
                  </span>
                  <span className="flex items-center gap-3 text-[12px] text-muted">
                    {edit.affects.length > 0 && <span>{edit.affects.join(" · ")}</span>}
                    {edit.criticScore !== undefined && (
                      <span className="fig" style={{ color: criticColor(edit.criticScore) }} title="Critic score, out of 10">
                        {edit.criticScore.toFixed(1)}
                      </span>
                    )}
                  </span>
                </div>

                {/* Find → replace */}
                <div className="fig text-[12px] leading-[18px] flex flex-col gap-1">
                  <div className="flex gap-2">
                    <span className="text-err shrink-0">−</span>
                    <span className="text-muted line-through">{edit.find}</span>
                  </div>
                  <div className="flex gap-2">
                    <span className="text-ok shrink-0">+</span>
                    <span className="text-text">{edit.replace}</span>
                  </div>
                </div>

                {edit.rationale && <p className="text-[12px] leading-[18px] text-text2 mt-2">{edit.rationale}</p>}
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
    </div>
  );
}
