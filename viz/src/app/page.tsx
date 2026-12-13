"use client";

import { useState, useMemo, useCallback, Suspense } from "react";
import { useSearchParams, useRouter, usePathname } from "next/navigation";
import Header from "./components/Header";
import PipelineStrip from "./components/PipelineStrip";
import ScoreGauge from "./components/ScoreGauge";
import EditCards from "./components/EditCards";
import BudgetBar from "./components/BudgetBar";
import Timeline from "./components/Timeline";
import BrainViz from "./components/BrainViz";
import { DemoTab, DemoBanner, DemoHandoff } from "./components/DemoMode";
import {
  type PipelineStage,
  type EditCard,
  type IterationData,
} from "./lib/mock-data";
import { useLoopSocket } from "./lib/websocket";
import { useDemoReplay } from "./lib/demo";

const DEFAULT_DEMO = "designforge-pro";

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

  // ?demo=<store> replays /demo/<store>.json through the same state mapping as
  // a live run. The socket is not opened while demoing.
  const demoParam = searchParams.get("demo");
  const isDemo = !!demoParam;
  const socket = useLoopSocket(isDemo ? null : wsUrl);
  const demo = useDemoReplay(demoParam);
  const liveState = isDemo ? demo.state : socket.state;
  const connected = isDemo ? demo.state != null : socket.connected;
  const isLive = connected && liveState != null;

  const router = useRouter();
  const pathname = usePathname();
  const toggleDemo = useCallback(() => {
    const params = new URLSearchParams(searchParams.toString());
    if (isDemo) params.delete("demo");
    else params.set("demo", DEFAULT_DEMO);
    const qs = params.toString();
    router.push(qs ? `${pathname}?${qs}` : pathname);
  }, [isDemo, searchParams, router, pathname]);

  const [sidebarTab, setSidebarTab] = useState<"scores" | "brain">("scores");
  const [iframeLoaded, setIframeLoaded] = useState(false);
  const onIframeLoad = useCallback(() => setIframeLoaded(true), []);
  // Switching between live and demo mounts a different iframe; show its loader again.
  const [iframeMode, setIframeMode] = useState(isDemo);
  if (iframeMode !== isDemo) {
    setIframeMode(isDemo);
    setIframeLoaded(false);
  }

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

  // The center panel says what it is waiting for when there is no page to show.
  const centerNote = isDemo
    ? demo.error
      ? { title: "Demo recording unavailable", detail: demo.error, bad: true }
      : { title: "Loading recorded run", spin: true }
    : wsUrl
      ? { title: "Connecting to loop", spin: true }
      : { title: "No loop connected", detail: "Open this page with ?ws=ws://localhost:8765/ws&url=<store URL>, or press Demo." };

  return (
    <div className="h-screen flex flex-col p-4 gap-3">
      {/* Header: the store and the stage, with the Demo button */}
      <div className="flex items-center gap-4">
        <div className="flex-1 min-w-0">
          <Header url={effectiveUrl} stage={currentStage} connected={connected} />
        </div>
        <DemoTab active={isDemo} onClick={toggleDemo} />
      </div>

      {isDemo && (
        <DemoBanner
          file={demo.file}
          current={demo.current}
          progress={demo.progress}
          speed={demo.speed}
          error={demo.error}
          done={demo.done}
        />
      )}

      <div className="flex-1 flex gap-3 min-h-0">
        {/* Left: the pipeline */}
        <div className="w-[184px] shrink-0 panel">
          <PipelineStrip currentStage={currentStage as PipelineStage} />
        </div>

        {/* Center: the store page */}
        <div className="flex-1 min-w-0 panel relative overflow-hidden">
          {isLive ? (
            <>
              {!iframeLoaded && (
                <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3">
                  <span className="spinner" />
                  <span className="text-muted">Loading page</span>
                </div>
              )}
              <iframe
                key={isDemo ? "demo" : "live"}
                src={effectiveUrl}
                className="w-full h-full border-0 transition-opacity duration-300"
                sandbox="allow-scripts allow-same-origin"
                title="Store page"
                onLoad={onIframeLoad}
                style={{ opacity: iframeLoaded ? 1 : 0 }}
              />
            </>
          ) : (
            <div className="h-full flex flex-col items-center justify-center gap-3 text-center px-6">
              {centerNote.spin && <span className="spinner" />}
              <p className={centerNote.bad ? "text-err" : "text-text2"}>{centerNote.title}</p>
              {centerNote.detail && <p className="fig text-[12px] text-muted max-w-md break-words">{centerNote.detail}</p>}
            </div>
          )}
        </div>

        {/* Right: scores or brain, then the edits */}
        <div className="w-[340px] shrink-0 flex flex-col gap-3 min-h-0">
          <div className="panel p-4 flex flex-col gap-4">
            <div className="flex gap-1 p-1 rounded-lg bg-bg border border-line" role="tablist">
              {(["scores", "brain"] as const).map((tab) => (
                <button
                  key={tab}
                  role="tab"
                  aria-selected={sidebarTab === tab}
                  onClick={() => setSidebarTab(tab)}
                  className={`flex-1 h-7 rounded-md text-[12px] cursor-pointer transition-colors ${
                    sidebarTab === tab ? "bg-raised text-text" : "text-muted hover:text-text2"
                  }`}
                >
                  {tab === "scores" ? "Scores" : "Brain"}
                </button>
              ))}
            </div>

            {sidebarTab === "scores" ? (
              <div className="flex divide-x divide-line">
                <ScoreGauge label="Human" score={currentIter?.humanScore ?? 0} delta={currentIter?.deltaHuman} loading={scoresLoading} />
                <ScoreGauge label="Agent" score={currentIter?.agentScore ?? 0} delta={currentIter?.deltaAgent} loading={scoresLoading} />
                <ScoreGauge label="Composite" score={currentIter?.composite ?? 0} loading={scoresLoading} />
              </div>
            ) : (
              <div className="aspect-square relative">
                <BrainViz tribeData={isLive ? liveState.tribeData : undefined} autoAdvance={isLive} interactive />
                {isLive && !hasTribe && (
                  <span className="absolute inset-x-0 bottom-0 text-center text-[12px] text-muted pointer-events-none">Awaiting brain scan</span>
                )}
              </div>
            )}
          </div>

          <div className="flex-1 min-h-0 panel p-4">
            <EditCards edits={edits} loading={editsLoading} />
          </div>
        </div>
      </div>

      {/* Bottom: the rounds so far, the budget and the clock */}
      <div className="panel px-4 py-3 flex flex-col gap-3">
        <Timeline iterations={iterations} currentIteration={effectiveIteration} maxIterations={effectiveMaxIterations} />
        <BudgetBar used={effectiveBudgetUsed} total={effectiveBudgetTotal} timeElapsed={effectiveTimeElapsed} />
      </div>

      {isDemo && demo.done && demo.file && <DemoHandoff file={demo.file} onReplay={demo.restart} />}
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
