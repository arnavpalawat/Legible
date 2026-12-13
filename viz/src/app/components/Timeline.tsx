"use client";

import { motion } from "framer-motion";
import type { IterationData } from "../lib/mock-data";

interface TimelineProps {
  iterations: IterationData[];
  currentIteration: number;
  maxIterations: number;
}

export default function Timeline({ iterations, currentIteration, maxIterations }: TimelineProps) {
  return (
    <div className="flex items-center gap-6">
      <div className="flex flex-col w-[136px] shrink-0">
        <span className="label">Trajectory</span>
        <span className="fig text-[12px] text-text2">
          Round {currentIteration} of {maxIterations}
        </span>
      </div>
      <ol className="flex-1 flex items-start">
        {Array.from({ length: maxIterations + 1 }, (_, i) => {
          const iter = iterations[i];
          const isCurrent = i === currentIteration;
          const reached = i < currentIteration;  // the line to the next round is drawn once the loop has moved past this one

          // Color carries the outcome: the baseline is neutral, an accepted round green, a rejected one red.
          let color = "var(--line2)";
          if (iter) color = i === 0 ? "var(--text2)" : iter.accepted ? "var(--ok)" : "var(--err)";
          if (isCurrent && !iter) color = "var(--accent)";

          return (
            <li key={i} className="relative flex-1 flex flex-col items-center gap-1">
              {i < maxIterations && (
                <span className="absolute top-[5px] left-1/2 w-full h-px bg-line">
                  <motion.span
                    className="absolute inset-0 bg-text2 origin-left"
                    initial={false}
                    animate={{ scaleX: reached ? 1 : 0 }}
                    transition={{ duration: 0.6, ease: [0.2, 0.8, 0.2, 1] }}
                  />
                </span>
              )}
              <span className="relative z-10 w-[10px] h-[10px]">
                <motion.span
                  key={`${!!iter}-${iter?.accepted}-${isCurrent}`}
                  className="absolute inset-0 rounded-full"
                  style={{ backgroundColor: iter || isCurrent ? color : "var(--card)", border: `1px solid ${color}` }}
                  initial={{ scale: 0.4 }}
                  animate={{ scale: 1 }}
                  transition={{ type: "spring", stiffness: 420, damping: 18 }}
                />
                {isCurrent && (
                  <motion.span
                    className="absolute inset-0 rounded-full"
                    style={{ border: `1px solid ${color}` }}
                    animate={{ scale: [1, 2.6], opacity: [0.7, 0] }}
                    transition={{ duration: 1.4, repeat: Infinity, ease: "easeOut" }}
                  />
                )}
              </span>
              <span className="fig text-[12px] leading-4 h-4 text-text2">{iter ? iter.composite.toFixed(0) : ""}</span>
              <span className={`text-[11px] leading-4 transition-colors duration-300 ${isCurrent ? "text-text" : "text-muted"}`}>
                {i === 0 ? "Base" : `Round ${i}`}
              </span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
