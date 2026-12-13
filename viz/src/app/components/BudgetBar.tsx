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
      if (usedRef.current) usedRef.current.textContent = `$${v.toFixed(2)}`;
    });
    return unsubscribe;
  }, [displayUsed]);

  const widthPct = useTransform(widthSpring, (v) => `${v}%`);
  // The bar turns amber, then red, as the budget runs out.
  const barColor = pct < 60 ? "var(--text2)" : pct < 85 ? "var(--warn)" : "var(--err)";

  const mins = Math.floor(timeElapsed / 60);
  const secs = Math.floor(timeElapsed % 60);

  return (
    <div className="flex items-center gap-6">
      <span className="label w-[136px] shrink-0">Budget</span>
      <div className="flex-1 h-1 rounded-full bg-line overflow-hidden">
        <motion.div className="h-full rounded-full" style={{ width: widthPct, backgroundColor: barColor }} />
      </div>
      <span className="fig text-[12px] text-text2 shrink-0">
        <span ref={usedRef}>${used.toFixed(2)}</span>
        <span className="text-muted"> of ${total.toFixed(2)}</span>
      </span>
      <span className="flex items-center gap-2 shrink-0">
        <span className="label">Time</span>
        <span className="fig text-[12px] text-text2">
          {String(mins).padStart(2, "0")}:{String(secs).padStart(2, "0")}
        </span>
      </span>
    </div>
  );
}
