"use client";

import { motion } from "framer-motion";

interface HeaderProps {
  url: string;
  stage: string;
  connected?: boolean;
}

const stageLabels: Record<string, string> = {
  idle: "Waiting",
  mirroring: "Mirroring page",
  human_eval: "Human scan running",
  agent_eval: "Agent swarm active",
  suggesting: "Analyzing findings",
  policy: "Checking guardrails",
  critic: "D1 critic review",
  applying: "Applying fix",
  re_eval: "Re-validating",
  accept: "Fix accepted",
  reject: "Fix rejected",
  complete: "Complete",
};

export default function Header({ url, stage, connected = false }: HeaderProps) {
  const isActive = connected && stage !== "idle" && stage !== "complete";
  const dotColor = !connected ? "rgba(255,255,255,0.15)" : stage === "complete" ? "#4cc38a" : "#ff8a3d";

  return (
    <div className="flex items-center justify-between px-1">
      {/* Logo + title */}
      <div className="flex items-center gap-3">
        <motion.div
          className="w-6 h-6 rounded-lg flex items-center justify-center"
          style={{
            background: "linear-gradient(135deg, rgba(255,138,61,0.13), rgba(167,139,250,0.10))",
            border: "1px solid rgba(255,138,61,0.15)",
          }}
          animate={{
            boxShadow: [
              "0 0 8px rgba(255,138,61,0.1)",
              "0 0 16px rgba(255,138,61,0.2)",
              "0 0 8px rgba(255,138,61,0.1)",
            ],
          }}
          transition={{ duration: 4, repeat: Infinity }}
        >
          <span className="text-[10px] font-bold" style={{ color: "#ff8a3d" }}>
            L
          </span>
        </motion.div>
        <div className="flex flex-col">
          <span className="text-[11px] font-semibold text-white/80 tracking-wide">
            Legible RL Loop
          </span>
          {url ? (
            <span className="text-[9px] font-mono text-white/25 truncate max-w-[300px]">
              {url}
            </span>
          ) : (
            <div className="shimmer rounded h-2.5 w-40 mt-0.5" />
          )}
        </div>
      </div>

      {/* Stage indicator */}
      <div className="flex items-center gap-2">
        <motion.div
          className="w-1.5 h-1.5 rounded-full"
          style={{ backgroundColor: dotColor }}
          animate={isActive ? { opacity: [0.3, 1, 0.3] } : {}}
          transition={{ duration: 1.5, repeat: Infinity }}
        />
        <span
          className="text-[9px] font-mono uppercase tracking-wider"
          style={{ color: connected ? "rgba(255,138,61,0.6)" : "rgba(255,255,255,0.2)" }}
        >
          {stageLabels[stage] || stage.replace(/_/g, " ")}
        </span>
      </div>
    </div>
  );
}
