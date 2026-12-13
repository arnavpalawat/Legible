"use client";

import { useState, useMemo, useCallback, Suspense } from "react";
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
  const [iframeLoaded, setIframeLoaded] = useState(false);
  const onIframeLoad = useCallback(() => setIframeLoaded(true), []);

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

  // Loading states
  const scoresLoading = isLive && (currentStage === "idle" || currentStage === "mirroring");
  const editsLoading = isLive && edits.length === 0 && currentStage !== "complete";
  const hasTribe = isLive && !!liveState.tribeData;

  return (
    <div className="h-screen flex flex-col p-4 gap-3">
      {/* Header */}
      <Header url={effectiveUrl} stage={currentStage} connected={connected} />

      {/* Main content area */}
      <div className="flex-1 flex gap-3 min-h-0">
        {/* Left: Pipeline strip */}
        <div className="w-[100px] shrink-0 glass-card rounded-xl flex flex-col items-center justify-center">
          <PipelineStrip currentStage={currentStage as PipelineStage} />
        </div>

        {/* Center: Page view */}
        <div className="flex-1 flex flex-col min-h-0 gap-3">
          {isLive ? (
            <div className="flex-1 glass-card rounded-xl relative overflow-hidden">
              {/* Iframe loading overlay */}
              {!iframeLoaded && (
                <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3">
                  <motion.div
                    className="w-8 h-8 rounded-full border-2 border-t-transparent"
                    style={{ borderColor: "rgba(255,138,61,0.3)", borderTopColor: "transparent" }}
                    animate={{ rotate: 360 }}
                    transition={{ duration: 1, repeat: Infinity, ease: "linear" }}
                  />
                  <span className="text-[10px] font-mono text-white/20 uppercase tracking-wider">
                    Loading page
                  </span>
                </div>
              )}
              <iframe
                src={effectiveUrl}
                className="w-full h-full border-0"
                sandbox="allow-scripts allow-same-origin"
                title="Store page"
                onLoad={onIframeLoad}
                style={{ opacity: iframeLoaded ? 1 : 0 }}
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
                  loading={scoresLoading}
                />
                <ScoreGauge
                  label="Agent"
                  score={currentIter?.agentScore ?? 0}
                  color="#a78bfa"
                  glowColor="rgba(167,139,250,0.3)"
                  delta={currentIter?.deltaAgent}
                  size={100}
                  loading={scoresLoading}
                />
                <ScoreGauge
                  label="Composite"
                  score={currentIter?.composite ?? 0}
                  color="#4cc38a"
                  glowColor="rgba(76,195,138,0.3)"
                  size={100}
                  loading={scoresLoading}
                />
              </div>
            </div>
          ) : (
            <div className="glass-card rounded-xl p-2 aspect-square relative">
              <BrainViz
                tribeData={isLive ? liveState.tribeData : undefined}
                autoAdvance={isLive}
                interactive
              />
              {/* Scanning overlay when waiting for TRIBE data */}
              {isLive && !hasTribe && (
                <div className="absolute inset-0 flex items-end justify-center pb-3 pointer-events-none">
                  <motion.span
                    className="text-[9px] font-mono uppercase tracking-wider px-2 py-1 rounded-md"
                    style={{ color: "rgba(255,138,61,0.5)", background: "rgba(20,20,21,0.8)" }}
                    animate={{ opacity: [0.4, 0.8, 0.4] }}
                    transition={{ duration: 2, repeat: Infinity }}
                  >
                    Awaiting brain scan
                  </motion.span>
                </div>
              )}
            </div>
          )}

          {/* Edit cards */}
          <div className="flex-1 min-h-0 glass-card rounded-xl p-3">
            <EditCards edits={edits} loading={editsLoading} />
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
          style={{ background: "rgba(20,20,21,0.6)", backdropFilter: "blur(6px)" }}
        >
          <div className="text-center">
            {wsUrl ? (
              <>
                {/* Spinner ring */}
                <motion.div
                  className="w-10 h-10 rounded-full border-2 border-t-transparent mx-auto mb-4"
                  style={{ borderColor: "rgba(255,138,61,0.25)", borderTopColor: "transparent" }}
                  animate={{ rotate: 360 }}
                  transition={{ duration: 1.2, repeat: Infinity, ease: "linear" }}
                />
                <p className="font-mono text-xs text-white/40 uppercase tracking-wider">
                  Connecting to loop
                </p>
                <motion.div
                  className="flex gap-1 justify-center mt-3"
                  animate={{ opacity: [0.2, 0.6, 0.2] }}
                  transition={{ duration: 1.5, repeat: Infinity }}
                >
                  {[0, 1, 2].map((i) => (
                    <motion.div
                      key={i}
                      className="w-1 h-1 rounded-full"
                      style={{ backgroundColor: "#ff8a3d" }}
                      animate={{ scale: [0.8, 1.3, 0.8] }}
                      transition={{ duration: 1, repeat: Infinity, delay: i * 0.2 }}
                    />
                  ))}
                </motion.div>
              </>
            ) : (
              <>
                <div
                  className="w-10 h-10 rounded-full mx-auto mb-4 flex items-center justify-center"
                  style={{ background: "rgba(255,255,255,0.03)", border: "1px solid rgba(255,255,255,0.06)" }}
                >
                  <span className="text-white/15 text-lg">?</span>
                </div>
                <p className="font-mono text-xs text-white/30 uppercase tracking-wider">
                  No loop connected
                </p>
                <p className="font-mono text-[10px] text-white/10 mt-2">
                  ?ws=ws://localhost:8765/ws&url=...
                </p>
              </>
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
