"use client";

import { motion } from "framer-motion";

interface HeaderProps {
  url: string;
  stage: string;
}

export default function Header({ url, stage }: HeaderProps) {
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
          <span className="text-[9px] font-mono text-white/25 truncate max-w-[300px]">
            {url}
          </span>
        </div>
      </div>

      {/* Stage indicator */}
      <div className="flex items-center gap-2">
        <motion.div
          className="w-1.5 h-1.5 rounded-full"
          style={{ backgroundColor: "#ff8a3d" }}
          animate={{ opacity: [0.3, 1, 0.3] }}
          transition={{ duration: 1.5, repeat: Infinity }}
        />
        <span className="text-[9px] font-mono uppercase tracking-wider" style={{ color: "rgba(255,138,61,0.6)" }}>
          {stage.replace(/_/g, " ")}
        </span>
      </div>
    </div>
  );
}
