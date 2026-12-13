"use client";

import { useState } from "react";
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

function Edit({ edit, index }: { edit: EditCard; index: number }) {
  const [open, setOpen] = useState(false);
  const cfg = statusConfig[edit.status];
  return (
    <motion.div
      layout
      initial={{ opacity: 0, x: 24 }}
      animate={{ opacity: 1, x: 0 }}
      exit={{ opacity: 0, x: -16 }}
      transition={{ delay: index * 0.06, type: "spring", stiffness: 260, damping: 28 }}
      className="rounded-lg border border-line bg-bg p-3"
    >
      <div className="flex items-center justify-between gap-3 mb-2">
        <span className="flex items-center gap-2 text-[12px] font-medium transition-colors duration-300" style={{ color: cfg.color }}>
          <span className="w-1.5 h-1.5 rounded-full transition-colors duration-300" style={{ backgroundColor: cfg.color }} />
          {cfg.label}
        </span>
        <span className="flex items-center gap-3 text-[12px] text-muted">
          <span>{edit.affects.join(" · ")}</span>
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

      {/* The reason: two lines at a glance, the rest on a click. */}
      {edit.rationale && (
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          className={`w-full text-left text-[12px] leading-[18px] text-text2 mt-2 cursor-pointer hover:text-text transition-colors ${open ? "" : "line-clamp-2"}`}
        >
          {edit.rationale}
        </button>
      )}
    </motion.div>
  );
}

export default function EditCards({ edits, loading = false }: EditCardsProps) {
  const waiting = loading || edits.length === 0;

  return (
    <div className="flex flex-col h-full min-h-0">
      <div className="flex items-center justify-between mb-3">
        <span className="label">Proposed edits</span>
        <span className={`fig text-[12px] text-muted ${waiting ? "live-dot" : ""}`}>{waiting ? "Waiting" : edits.length}</span>
      </div>
      <div className="flex flex-col gap-2 overflow-y-auto overflow-x-hidden min-h-0 pr-1">
        <AnimatePresence mode="popLayout">
          {edits.map((edit, i) => (
            <Edit key={edit.id} edit={edit} index={i} />
          ))}
        </AnimatePresence>
      </div>
    </div>
  );
}
