"use client";

import { motion } from "framer-motion";
import type { IterationData } from "../lib/mock-data";

interface TimelineProps {
  iterations: IterationData[];
  currentIteration: number;
  maxIterations: number;
}

export default function Timeline({
  iterations,
  currentIteration,
  maxIterations,
}: TimelineProps) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <span className="text-[9px] uppercase tracking-[0.2em] text-white/30">
          Trajectory
        </span>
        <span className="text-[10px] font-mono text-white/20">
          iter {currentIteration}/{maxIterations}
        </span>
      </div>
      <div className="flex items-center gap-1">
        {Array.from({ length: maxIterations + 1 }, (_, i) => {
          const iter = iterations[i];
          const isCurrent = i === currentIteration;
          const isFuture = i > iterations.length - 1;

          let color = "rgba(255,255,255,0.08)";
          if (iter) {
            if (i === 0) color = "#ff8a3d";
            else if (iter.accepted) color = "#4cc38a";
            else color = "#e5484d";
          }
          if (isCurrent && !iter) color = "#e2a336";

          return (
            <div key={i} className="flex items-center flex-1">
              <motion.div
                className="relative flex flex-col items-center flex-1"
                initial={false}
              >
                {/* Line to next */}
                {i < maxIterations && (
                  <div
                    className="absolute top-[7px] left-1/2 w-full h-px"
                    style={{
                      backgroundColor: isFuture
                        ? "rgba(255,255,255,0.05)"
                        : `${color}44`,
                    }}
                  />
                )}
                {/* Node */}
                <motion.div
                  className="relative z-10 rounded-full"
                  style={{
                    width: isCurrent ? 14 : 10,
                    height: isCurrent ? 14 : 10,
                    backgroundColor: color,
                    boxShadow: isCurrent
                      ? `0 0 12px ${color}, 0 0 30px ${color}44`
                      : isFuture
                        ? "none"
                        : `0 0 6px ${color}44`,
                  }}
                  animate={
                    isCurrent
                      ? {
                          boxShadow: [
                            `0 0 12px ${color}, 0 0 30px ${color}44`,
                            `0 0 20px ${color}, 0 0 50px ${color}66`,
                            `0 0 12px ${color}, 0 0 30px ${color}44`,
                          ],
                        }
                      : {}
                  }
                  transition={{ duration: 2, repeat: Infinity }}
                />
                {/* Score label */}
                {iter && (
                  <span
                    className="text-[8px] font-mono mt-1.5 tabular-nums"
                    style={{ color: `${color}cc` }}
                  >
                    {iter.composite.toFixed(0)}
                  </span>
                )}
                {/* Iteration number */}
                <span className="text-[7px] font-mono text-white/15 mt-0.5">
                  {i === 0 ? "base" : `#${i}`}
                </span>
              </motion.div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
