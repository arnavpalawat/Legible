"use client";

import { motion, useSpring, useTransform } from "framer-motion";
import { useEffect, useRef } from "react";

interface ScoreGaugeProps {
  label: string;
  score: number;
  maxScore?: number;
  color: string;
  glowColor: string;
  delta?: number;
  size?: number;
  loading?: boolean;
}

export default function ScoreGauge({
  label,
  score,
  maxScore = 100,
  color,
  glowColor,
  delta,
  size = 120,
  loading = false,
}: ScoreGaugeProps) {
  const springValue = useSpring(0, { stiffness: 40, damping: 20 });
  const displayValue = useTransform(springValue, (v) => Math.round(v));
  const circumference = 2 * Math.PI * 42;
  const strokeSpring = useSpring(circumference, { stiffness: 40, damping: 20 });
  const numberRef = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    springValue.set(score);
    const targetOffset = circumference - (score / maxScore) * circumference;
    strokeSpring.set(targetOffset);
  }, [score, maxScore, springValue, strokeSpring, circumference]);

  useEffect(() => {
    const unsubscribe = displayValue.on("change", (v) => {
      if (numberRef.current) {
        numberRef.current.textContent = String(Math.round(v));
      }
    });
    return unsubscribe;
  }, [displayValue]);

  const isWaiting = loading || (score === 0 && !delta);

  return (
    <div className="flex flex-col items-center gap-2">
      <div className="relative" style={{ width: size, height: size }}>
        <svg
          width={size}
          height={size}
          viewBox="0 0 100 100"
          className="gauge-glow -rotate-90"
          style={{ filter: `drop-shadow(0 0 8px ${glowColor})` }}
        >
          {/* Background track */}
          <circle
            cx="50"
            cy="50"
            r="42"
            fill="none"
            stroke="rgba(255,255,255,0.05)"
            strokeWidth="6"
            strokeLinecap="round"
          />
          {/* Loading orbit */}
          {isWaiting && (
            <motion.circle
              cx="50"
              cy="50"
              r="42"
              fill="none"
              stroke={color}
              strokeWidth="6"
              strokeLinecap="round"
              strokeDasharray={`${circumference * 0.15} ${circumference * 0.85}`}
              animate={{ rotate: 360 }}
              transition={{ duration: 2, repeat: Infinity, ease: "linear" }}
              style={{ opacity: 0.3, transformOrigin: "50px 50px" }}
            />
          )}
          {/* Animated value arc */}
          {!isWaiting && (
            <motion.circle
              cx="50"
              cy="50"
              r="42"
              fill="none"
              stroke={color}
              strokeWidth="6"
              strokeLinecap="round"
              strokeDasharray={circumference}
              style={{ strokeDashoffset: strokeSpring }}
            />
          )}
        </svg>
        {/* Center number or waiting indicator */}
        <div className="absolute inset-0 flex flex-col items-center justify-center">
          {isWaiting ? (
            <motion.span
              className="text-[10px] font-mono uppercase tracking-wider"
              style={{ color: `${color}66` }}
              animate={{ opacity: [0.3, 0.7, 0.3] }}
              transition={{ duration: 1.5, repeat: Infinity }}
            >
              ...
            </motion.span>
          ) : (
            <>
              <span
                ref={numberRef}
                className="text-2xl font-bold font-mono tabular-nums"
                style={{ color }}
              >
                {Math.round(score)}
              </span>
              {delta !== undefined && delta !== 0 && (
                <motion.span
                  initial={{ opacity: 0, y: -5 }}
                  animate={{ opacity: 1, y: 0 }}
                  className="text-xs font-mono"
                  style={{ color: delta > 0 ? "#4cc38a" : "#e5484d" }}
                >
                  {delta > 0 ? "+" : ""}
                  {delta.toFixed(1)}
                </motion.span>
              )}
            </>
          )}
        </div>
      </div>
      <span className="text-[10px] uppercase tracking-[0.15em] text-white/40 font-medium">
        {label}
      </span>
    </div>
  );
}
