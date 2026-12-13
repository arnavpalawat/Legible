"use client";

import { useState, useMemo, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { motion } from "framer-motion";
import Header from "./components/Header";
import PipelineStrip from "./components/PipelineStrip";
import ScoreGauge from "./components/ScoreGauge";
import EditCards from "./components/EditCards";
import BudgetBar from "./components/BudgetBar";
import Timeline from "./components/Timeline";
import BrainViz from "./components/BrainViz";
import {
  type PipelineStage,
  type EditCard,
  type IterationData,
} from "./lib/mock-data";
import { useLoopSocket } from "./lib/websocket";

const EMPTY_ITERATION: IterationData = {
  iteration: 0,
  humanScore: 0,
  agentScore: 0,
  composite: 0,
  accepted: true,
  edits: [],
  deltaHuman: 0,
  deltaAgent: 0,
};

function Home() {
  const searchParams = useSearchParams();
  const wsRaw = searchParams.get("ws");
  const urlParam = searchParams.get("url");

  // Reconstruct the full WS URL when &url= gets split by the browser
  const wsUrl = useMemo(() => {
    if (!wsRaw) return null;
    if (urlParam && !wsRaw.includes("url=")) {
      return `${wsRaw}${wsRaw.includes("?") ? "&" : "?"}url=${encodeURIComponent(urlParam)}`;
    }
    return wsRaw;
  }, [wsRaw, urlParam]);

  const { state: liveState, connected } = useLoopSocket(wsUrl);
  const isLive = connected && liveState != null;

  const [sidebarTab, setSidebarTab] = useState<"scores" | "brain">("scores");

  // All state derives from live WebSocket data, with empty defaults
  const iterations: IterationData[] = isLive ? liveState.iterations : [EMPTY_ITERATION];
  const currentIter = iterations[iterations.length - 1];
  const currentStage: PipelineStage = isLive ? liveState.currentStage : "idle";
  const edits: EditCard[] = isLive ? liveState.activeEdits : [];
  const effectiveBudgetUsed = isLive ? liveState.budgetUsed : 0;
  const effectiveBudgetTotal = isLive ? liveState.budgetTotal : parseFloat(searchParams.get("budget") || "20");
  const effectiveTimeElapsed = isLive ? liveState.timeElapsed : 0;
  const effectiveIteration = isLive ? liveState.currentIteration : 0;
  const effectiveMaxIterations = isLive ? liveState.maxIterations : parseInt(searchParams.get("rounds") || "3", 10);
  const effectiveUrl = isLive ? liveState.url : (urlParam || "");

  return (
    <div className="h-screen flex flex-col p-4 gap-3">
      {/* Header */}
      <Header url={effectiveUrl} stage={currentStage} />

      {/* Main content area */}
      <div className="flex-1 flex gap-3 min-h-0">
        {/* Left: Pipeline strip */}
        <div className="w-[100px] shrink-0 glass-card rounded-xl flex flex-col items-center justify-center">
          <PipelineStrip currentStage={currentStage as PipelineStage} />
        </div>

        {/* Center: Page view */}
        <div className="flex-1 flex flex-col min-h-0 gap-3">
          {isLive ? (
            <div className="flex-1 glass-card rounded-xl flex items-center justify-center overflow-hidden">
              <iframe
                src={effectiveUrl}
                className="w-full h-full border-0"
                sandbox="allow-scripts allow-same-origin"
                title="Store page"
              />
            </div>
          ) : (
            <div className="flex-1 glass-card rounded-xl flex items-center justify-center">
              <div className="text-center">
                <p className="text-white/20 font-mono text-xs uppercase tracking-wider mb-2">
                  No live connection
                </p>
                <p className="text-white/10 font-mono text-[10px]">
                  Connect with ?ws=ws://host:port
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Right: Tabbed scores/brain + edit cards */}
        <div className="w-[300px] shrink-0 flex flex-col gap-3 min-h-0">
          {/* Tab toggle */}
          <div className="glass-card rounded-xl p-1.5 flex gap-1">
            <button
              onClick={() => setSidebarTab("scores")}
              className={`flex-1 text-[10px] uppercase tracking-wider py-1.5 rounded-lg font-mono transition-colors cursor-pointer ${
                sidebarTab === "scores"
                  ? "bg-white/10 text-white/80"
                  : "text-white/30 hover:text-white/50"
              }`}
            >
              Scores
            </button>
            <button
              onClick={() => setSidebarTab("brain")}
              className={`flex-1 text-[10px] uppercase tracking-wider py-1.5 rounded-lg font-mono transition-colors cursor-pointer ${
                sidebarTab === "brain"
                  ? "bg-white/10 text-white/80"
                  : "text-white/30 hover:text-white/50"
              }`}
            >
              Brain
            </button>
          </div>

          {/* Tabbed content */}
          {sidebarTab === "scores" ? (
            <div className="glass-card rounded-xl p-4">
              <div className="flex items-center justify-around">
                <ScoreGauge
                  label="Human"
                  score={currentIter?.humanScore ?? 0}
                  color="#ff8a3d"
                  glowColor="rgba(255,138,61,0.3)"
                  delta={currentIter?.deltaHuman}
                  size={100}
                />
                <ScoreGauge
                  label="Agent"
                  score={currentIter?.agentScore ?? 0}
                  color="#a78bfa"
                  glowColor="rgba(167,139,250,0.3)"
                  delta={currentIter?.deltaAgent}
                  size={100}
                />
                <ScoreGauge
                  label="Composite"
                  score={currentIter?.composite ?? 0}
                  color="#4cc38a"
                  glowColor="rgba(76,195,138,0.3)"
                  size={100}
                />
              </div>
            </div>
          ) : (
            <div className="glass-card rounded-xl p-2 aspect-square">
              <BrainViz
                tribeData={isLive ? liveState.tribeData : undefined}
                autoAdvance={isLive}
                interactive
              />
            </div>
          )}

          {/* Edit cards */}
          <div className="flex-1 min-h-0 glass-card rounded-xl p-3">
            <EditCards edits={edits} />
          </div>
        </div>
      </div>

      {/* Bottom bar */}
      <div className="glass-card rounded-xl p-3 flex flex-col gap-2">
        <Timeline
          iterations={iterations}
          currentIteration={effectiveIteration}
          maxIterations={effectiveMaxIterations}
        />
        <BudgetBar used={effectiveBudgetUsed} total={effectiveBudgetTotal} timeElapsed={effectiveTimeElapsed} />
      </div>

      {/* Waiting overlay when not connected */}
      {!isLive && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          className="fixed inset-0 z-50 flex items-center justify-center pointer-events-none"
          style={{ background: "rgba(20,20,21,0.5)", backdropFilter: "blur(4px)" }}
        >
          <div className="text-center">
            <motion.div
              className="w-3 h-3 rounded-full mx-auto mb-4"
              style={{ backgroundColor: wsUrl ? "#e2a336" : "rgba(255,255,255,0.15)" }}
              animate={wsUrl ? {
                opacity: [0.4, 1, 0.4],
                scale: [0.9, 1.1, 0.9],
              } : {}}
              transition={{ duration: 1.5, repeat: Infinity }}
            />
            <p className="font-mono text-xs text-white/40 uppercase tracking-wider">
              {wsUrl ? "Connecting to loop…" : "Waiting for loop"}
            </p>
            {!wsUrl && (
              <p className="font-mono text-[10px] text-white/15 mt-2">
                ?ws=ws://localhost:8765
              </p>
            )}
          </div>
        </motion.div>
      )}
    </div>
  );
}

export default function Page() {
  return (
    <Suspense>
      <Home />
    </Suspense>
  );
}
