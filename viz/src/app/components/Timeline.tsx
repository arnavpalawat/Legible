"use client";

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
          const isFuture = i > iterations.length - 1;

          // Color carries the outcome: the baseline is neutral, an accepted round green, a rejected one red.
          let color = "var(--line2)";
          if (iter) color = i === 0 ? "var(--text2)" : iter.accepted ? "var(--ok)" : "var(--err)";
          if (isCurrent && !iter) color = "var(--accent)";

          return (
            <li key={i} className="relative flex-1 flex flex-col items-center gap-1">
              {i < maxIterations && (
                <span className="absolute top-[5px] left-1/2 w-full h-px" style={{ backgroundColor: isFuture ? "var(--line)" : "var(--line2)" }} />
              )}
              <span
                className="relative z-10 w-[10px] h-[10px] rounded-full"
                style={{
                  backgroundColor: iter || isCurrent ? color : "var(--card)",
                  border: `1px solid ${color}`,
                  outline: isCurrent ? "3px solid rgb(237 237 237 / .1)" : "none",
                }}
              />
              <span className="fig text-[12px] leading-4 h-4 text-text2">{iter ? iter.composite.toFixed(0) : ""}</span>
              <span className="text-[11px] leading-4 text-muted">{i === 0 ? "Base" : `Round ${i}`}</span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
