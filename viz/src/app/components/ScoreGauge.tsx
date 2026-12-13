"use client";

import { motion, useAnimationControls, useSpring, useTransform } from "framer-motion";
import { useEffect, useRef } from "react";

interface ScoreGaugeProps {
  label: string;
  score: number;
  delta?: number;
  loading?: boolean;
}

/** One score: its label, the number, and the change from the last accepted round. */
export default function ScoreGauge({ label, score, delta, loading = false }: ScoreGaugeProps) {
  const springValue = useSpring(0, { stiffness: 40, damping: 20 });
  const displayValue = useTransform(springValue, (v) => Math.round(v));
  const numberRef = useRef<HTMLSpanElement>(null);
  const flash = useAnimationControls();

  useEffect(() => {
    springValue.set(score);
    // A changed score lights up in the accent, then settles.
    if (score) flash.start({ color: ["#ff8a3d", "#ededed"], scale: [1.08, 1], transition: { duration: 0.6, ease: "easeOut" } });
  }, [score, springValue, flash]);

  useEffect(() => {
    const unsubscribe = displayValue.on("change", (v) => {
      if (numberRef.current) numberRef.current.textContent = String(Math.round(v));
    });
    return unsubscribe;
  }, [displayValue]);

  const isWaiting = loading || (score === 0 && !delta);
  const hasDelta = !isWaiting && delta !== undefined && delta !== 0;

  return (
    <div className="flex-1 flex flex-col gap-1 px-4 first:pl-0 last:pr-0">
      <span className="label">{label}</span>
      {isWaiting ? (
        <span className="fig text-[28px] leading-8 text-muted live-dot" aria-label="Not measured yet">–</span>
      ) : (
        <motion.span ref={numberRef} animate={flash} className="fig text-[28px] leading-8 text-text origin-left inline-block">
          {Math.round(score)}
        </motion.span>
      )}
      <span className="h-4">
        {hasDelta && (
          <motion.span
            key={delta}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.24 }}
            className={`fig block text-[12px] leading-4 ${delta! > 0 ? "text-ok" : "text-err"}`}
          >
            {delta! > 0 ? "+" : ""}
            {delta!.toFixed(1)}
          </motion.span>
        )}
      </span>
    </div>
  );
}
