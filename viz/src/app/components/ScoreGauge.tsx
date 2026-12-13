"use client";

import { useSpring, useTransform } from "framer-motion";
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

  useEffect(() => {
    springValue.set(score);
  }, [score, springValue]);

  useEffect(() => {
    const unsubscribe = displayValue.on("change", (v) => {
      if (numberRef.current) numberRef.current.textContent = String(Math.round(v));
    });
    return unsubscribe;
  }, [displayValue]);

  const isWaiting = loading || (score === 0 && !delta);

  return (
    <div className="flex-1 flex flex-col gap-1 px-4 first:pl-0 last:pr-0">
      <span className="label">{label}</span>
      {isWaiting ? (
        <span className="fig text-[28px] leading-8 text-muted" aria-label="Not measured yet">–</span>
      ) : (
        <span ref={numberRef} className="fig text-[28px] leading-8 text-text">
          {Math.round(score)}
        </span>
      )}
      <span className={`fig text-[12px] leading-4 h-4 ${delta && delta > 0 ? "text-ok" : "text-err"}`}>
        {!isWaiting && delta !== undefined && delta !== 0 ? `${delta > 0 ? "+" : ""}${delta.toFixed(1)}` : ""}
      </span>
    </div>
  );
}
