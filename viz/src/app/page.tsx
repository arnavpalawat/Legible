"use client";

import { useState, useEffect, useCallback, Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import Header from "./components/Header";
import PageCompare from "./components/PageCompare";
import PipelineStrip from "./components/PipelineStrip";
import ScoreGauge from "./components/ScoreGauge";
import EditCards from "./components/EditCards";
import BudgetBar from "./components/BudgetBar";
import Timeline from "./components/Timeline";
import BrainViz from "./components/BrainViz";
import {
  MOCK_ITERATIONS,
  MOCK_ACTIVE_EDITS,
  MOCK_TRIBE_DATA,
  type PipelineStage,
  type EditCard,
  type IterationData,
} from "./lib/mock-data";
import { useLoopSocket } from "./lib/websocket";

// Demo auto-advance: cycles through pipeline stages for each iteration
const STAGE_SEQUENCE: PipelineStage[] = [
  "human_eval",
  "agent_eval",
  "suggesting",
  "policy",
  "critic",
  "applying",
  "re_eval",
  "accept",
];

function Home() {
  // --- Live WebSocket mode (activated by ?ws=ws://localhost:8765) ---
  const searchParams = useSearchParams();
  const wsUrl = searchParams.get("ws");
  const urlParam = searchParams.get("url");
  const { state: liveState, connected } = useLoopSocket(wsUrl);
  const isLive = connected && liveState != null;

  // --- Demo mode state (used when no WS connection) ---
  const [iterIdx, setIterIdx] = useState(0);
  const [stageIdx, setStageIdx] = useState(0);
  const [displayedIterations, setDisplayedIterations] = useState<IterationData[]>([
    MOCK_ITERATIONS[0],
  ]);
  const [activeEdits, setActiveEdits] = useState<EditCard[]>([]);
  const [accepted, setAccepted] = useState<boolean | null>(null);
  const [budgetUsed, setBudgetUsed] = useState(0.1);
  const [timeElapsed, setTimeElapsed] = useState(0);
  const [demoRunning, setDemoRunning] = useState(false);
  const [sidebarTab, setSidebarTab] = useState<"scores" | "brain">("scores");

  // --- Derived state: live takes priority over demo ---
  const iterations = isLive ? liveState.iterations : displayedIterations;
  const currentIter = iterations[iterations.length - 1];
  const currentStage: PipelineStage = isLive
    ? liveState.currentStage
    : demoRunning
      ? STAGE_SEQUENCE[stageIdx] || "idle"
      : "idle";
  const edits: EditCard[] = isLive
    ? liveState.activeEdits
    : activeEdits.length > 0
      ? activeEdits
      : currentIter?.edits?.length > 0
        ? currentIter.edits
        : MOCK_ACTIVE_EDITS;
  const effectiveBudgetUsed = isLive ? liveState.budgetUsed : budgetUsed;
  const effectiveBudgetTotal = isLive ? liveState.budgetTotal : parseFloat(searchParams.get("budget") || "20");
  const effectiveTimeElapsed = isLive ? liveState.timeElapsed : timeElapsed;
  const effectiveIteration = isLive
    ? liveState.currentIteration
    : iterIdx + (stageIdx >= 6 ? 1 : 0);
  const effectiveMaxIterations = isLive ? liveState.maxIterations : parseInt(searchParams.get("rounds") || "3", 10);
  const effectiveUrl = isLive ? liveState.url : (urlParam || "");
  const effectiveAccepted = isLive
    ? (currentIter?.accepted ?? null)
    : accepted;

  // Time ticker (demo only)
  useEffect(() => {
    if (isLive || !demoRunning) return;
    const timer = setInterval(() => setTimeElapsed((t) => t + 1), 1000);
    return () => clearInterval(timer);
  }, [demoRunning, isLive]);

  // Demo auto-advance (demo only)
  const advanceDemo = useCallback(() => {
    if (stageIdx < STAGE_SEQUENCE.length - 1) {
      const nextStageIdx = stageIdx + 1;
      setStageIdx(nextStageIdx);

      if (STAGE_SEQUENCE[nextStageIdx] === "policy" && iterIdx + 1 < MOCK_ITERATIONS.length) {
        setActiveEdits(MOCK_ITERATIONS[iterIdx + 1].edits);
      }

      if (STAGE_SEQUENCE[nextStageIdx] === "critic") {
        setTimeout(() => {
          if (iterIdx + 1 < MOCK_ITERATIONS.length) {
            setActiveEdits(MOCK_ITERATIONS[iterIdx + 1].edits);
          }
        }, 500);
      }

      if (
        STAGE_SEQUENCE[nextStageIdx] === "accept" &&
        iterIdx + 1 < MOCK_ITERATIONS.length
      ) {
        const nextIter = MOCK_ITERATIONS[iterIdx + 1];
        setAccepted(nextIter.accepted);
        setDisplayedIterations((prev) => [...prev, nextIter]);
        setBudgetUsed((b) => b + effectiveBudgetTotal * 0.05 + Math.random() * effectiveBudgetTotal * 0.03);
      }
    } else {
      const nextIterIdx = iterIdx + 1;
      if (nextIterIdx < MOCK_ITERATIONS.length - 1) {
        setIterIdx(nextIterIdx);
        setStageIdx(0);
        setActiveEdits([]);
        setAccepted(null);
      } else {
        setDemoRunning(false);
        setActiveEdits(MOCK_ACTIVE_EDITS);
      }
    }
  }, [stageIdx, iterIdx]);

  useEffect(() => {
    if (isLive || !demoRunning) return;
    const delay = currentStage === "accept" || currentStage === "re_eval" ? 2500 : 1600;
    const timer = setTimeout(advanceDemo, delay);
    return () => clearTimeout(timer);
  }, [demoRunning, stageIdx, advanceDemo, currentStage, isLive]);

  const startDemo = useCallback(() => {
    setDemoRunning(true);
    setIterIdx(0);
    setStageIdx(0);
    setDisplayedIterations([MOCK_ITERATIONS[0]]);
    setActiveEdits([]);
    setAccepted(null);
    setBudgetUsed(0.1);
    setTimeElapsed(0);
  }, []);

  // Auto-start demo when ?url= param is present
  useEffect(() => {
    if (urlParam && !isLive && !demoRunning) {
      startDemo();
    }
  }, [urlParam, isLive]); // eslint-disable-line react-hooks/exhaustive-deps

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

        {/* Center: Page comparison iframes */}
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
            <PageCompare
              originalUrl="/mock-store/original.html"
              optimizedUrl={
                (iterIdx > 0 || stageIdx >= 5)
                  ? "/mock-store/optimized.html"
                  : "/mock-store/original.html"
              }
              iteration={effectiveIteration}
              accepted={effectiveAccepted}
            />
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
                tribeData={MOCK_TRIBE_DATA}
                timePosition={
                  demoRunning
                    ? (iterIdx * STAGE_SEQUENCE.length + stageIdx) /
                      (MOCK_ITERATIONS.length * STAGE_SEQUENCE.length)
                    : undefined
                }
                autoAdvance={!demoRunning}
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

      {/* Start demo button (overlay when idle, demo mode only) */}
      <AnimatePresence>
        {!isLive && !demoRunning && displayedIterations.length <= 1 && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center"
            style={{ background: "rgba(20,20,21,0.7)", backdropFilter: "blur(8px)" }}
          >
            <motion.button
              onClick={startDemo}
              className="group relative px-8 py-4 rounded-2xl font-mono text-sm font-semibold tracking-wider uppercase cursor-pointer"
              style={{
                background: "linear-gradient(135deg, rgba(255,138,61,0.1), rgba(167,139,250,0.1))",
                border: "1px solid rgba(255,138,61,0.2)",
                color: "#ff8a3d",
              }}
              whileHover={{ scale: 1.05 }}
              whileTap={{ scale: 0.98 }}
              animate={{
                boxShadow: [
                  "0 0 20px rgba(255,138,61,0.1), 0 0 60px rgba(167,139,250,0.05)",
                  "0 0 40px rgba(255,138,61,0.2), 0 0 80px rgba(167,139,250,0.1)",
                  "0 0 20px rgba(255,138,61,0.1), 0 0 60px rgba(167,139,250,0.05)",
                ],
              }}
              transition={{ duration: 3, repeat: Infinity }}
            >
              <span className="relative z-10">Start Optimization Loop</span>
              <motion.div
                className="absolute inset-0 rounded-2xl opacity-0 group-hover:opacity-100 transition-opacity"
                style={{
                  background: "linear-gradient(135deg, rgba(255,138,61,0.15), rgba(167,139,250,0.15))",
                }}
              />
            </motion.button>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Restart button (when demo complete, demo mode only) */}
      <AnimatePresence>
        {!isLive && !demoRunning && displayedIterations.length > 1 && (
          <motion.button
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }}
            onClick={startDemo}
            className="fixed bottom-6 right-6 z-50 px-4 py-2 rounded-lg font-mono text-[10px] uppercase tracking-wider cursor-pointer"
            style={{
              background: "rgba(255,255,255,0.05)",
              border: "1px solid rgba(255,255,255,0.1)",
              color: "rgba(255,255,255,0.4)",
            }}
            whileHover={{ scale: 1.05, borderColor: "rgba(255,138,61,0.3)" }}
          >
            Replay Demo
          </motion.button>
        )}
      </AnimatePresence>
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
