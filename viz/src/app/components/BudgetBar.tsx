"use client";

import { motion, useSpring, useTransform } from "framer-motion";
import { useEffect, useRef } from "react";

interface BudgetBarProps {
  used: number;
  total: number;
  timeElapsed: number;
}

export default function BudgetBar({ used, total, timeElapsed }: BudgetBarProps) {
  const pct = (used / total) * 100;
  const widthSpring = useSpring(0, { stiffness: 50, damping: 20 });
  const displayUsed = useSpring(0, { stiffness: 50, damping: 20 });
  const usedRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    widthSpring.set(pct);
    displayUsed.set(used);
  }, [pct, used, widthSpring, displayUsed]);

  useEffect(() => {
    const unsubscribe = displayUsed.on("change", (v) => {
      if (usedRef.current) {
        usedRef.current.textContent = `$${v.toFixed(2)}`;
      }
    });
    return unsubscribe;
  }, [displayUsed]);

  const widthPct = useTransform(widthSpring, (v) => `${v}%`);
  const barColor =
    pct < 60 ? "#4cc38a" : pct < 85 ? "#e2a336" : "#e5484d";

  const mins = Math.floor(timeElapsed / 60);
  const secs = Math.floor(timeElapsed % 60);

  return (
    <div className="flex items-center gap-4">
      {/* Budget */}
      <div className="flex items-center gap-2 flex-1">
        <span className="text-[9px] uppercase tracking-[0.15em] text-white/30 shrink-0">
          Budget
        </span>
        <div className="flex-1 h-1.5 rounded-full bg-white/[0.04] overflow-hidden">
          <motion.div
            className="h-full rounded-full"
            style={{
              width: widthPct,
              backgroundColor: barColor,
              boxShadow: `0 0 8px ${barColor}44`,
            }}
          />
        </div>
        <span className="text-[10px] font-mono text-white/40 tabular-nums shrink-0">
          <span ref={usedRef}>${used.toFixed(2)}</span>
          <span className="text-white/20"> / ${total.toFixed(0)}</span>
        </span>
      </div>

      {/* Time */}
      <div className="flex items-center gap-1.5">
        <span className="text-[9px] uppercase tracking-[0.15em] text-white/30">
          Time
        </span>
        <span className="text-[10px] font-mono text-white/40 tabular-nums">
          {String(mins).padStart(2, "0")}:{String(secs).padStart(2, "0")}
        </span>
      </div>
    </div>
  );
}
