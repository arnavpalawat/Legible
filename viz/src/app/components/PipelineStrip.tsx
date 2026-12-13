"use client";

import { motion } from "framer-motion";
import { PIPELINE_STAGES, type PipelineStage } from "../lib/mock-data";

interface PipelineStripProps {
  currentStage: PipelineStage;
}

const stageColors: Record<string, string> = {
  mirroring: "#a78bfa",
  human_eval: "#ff8a3d",
  agent_eval: "#ff8a3d",
  suggesting: "#e2a336",
  policy: "#a78bfa",
  critic: "#e5484d",
  applying: "#4cc38a",
  re_eval: "#ff8a3d",
};

export default function PipelineStrip({ currentStage }: PipelineStripProps) {
  const activeIdx = PIPELINE_STAGES.findIndex((s) => s.key === currentStage);

  return (
    <div className="flex flex-col items-center gap-1 py-4">
      <span className="text-[9px] uppercase tracking-[0.2em] text-white/30 mb-2">
        Pipeline
      </span>
      {PIPELINE_STAGES.map((stage, i) => {
        const isActive = stage.key === currentStage;
        const isPast = i < activeIdx;
        const color = stageColors[stage.key] || "#00f0ff";

        return (
          <div key={stage.key} className="flex flex-col items-center">
            {/* Connector line */}
            {i > 0 && (
              <div
                className="w-px h-3 transition-colors duration-500"
                style={{
                  backgroundColor: isPast
                    ? `${color}66`
                    : isActive
                      ? color
                      : "rgba(255,255,255,0.08)",
                }}
              />
            )}
            {/* Node */}
            <div className="relative flex items-center gap-2">
              <motion.div
                className="relative"
                animate={
                  isActive
                    ? {
                        boxShadow: [
                          `0 0 8px ${color}66`,
                          `0 0 20px ${color}88`,
                          `0 0 8px ${color}66`,
                        ],
                      }
                    : {}
                }
                transition={
                  isActive
                    ? { duration: 1.5, repeat: Infinity, ease: "easeInOut" }
                    : {}
                }
                style={{ borderRadius: "50%" }}
              >
                <div
                  className="w-3 h-3 rounded-full border transition-all duration-500"
                  style={{
                    borderColor: isPast || isActive ? color : "rgba(255,255,255,0.1)",
                    backgroundColor:
                      isActive
                        ? color
                        : isPast
                          ? `${color}33`
                          : "transparent",
                  }}
                />
                {/* Active ring pulse */}
                {isActive && (
                  <motion.div
                    className="absolute inset-0 rounded-full"
                    style={{ border: `1px solid ${color}` }}
                    animate={{ scale: [1, 2.2], opacity: [0.6, 0] }}
                    transition={{
                      duration: 1.5,
                      repeat: Infinity,
                      ease: "easeOut",
                    }}
                  />
                )}
              </motion.div>
              <span
                className="text-[10px] font-mono transition-all duration-500 whitespace-nowrap"
                style={{
                  color: isActive ? color : isPast ? `${color}99` : "rgba(255,255,255,0.2)",
                  fontWeight: isActive ? 600 : 400,
                }}
              >
                {stage.label}
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
}
