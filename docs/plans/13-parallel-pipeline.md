# Plan 13: Parallel Human+Agent Pipeline with WebSocket Viz

## Goal
Restructure the loop orchestrator for parallel data collection (human scan + agent swarm), inline analysis, and real-time streaming to the viz dashboard via WebSocket.

## New Pipeline Flow

```
ROUND N:
  Phase 1: DATA COLLECTION (parallel ThreadPoolExecutor)
    ├── Thread A: ModalScanner.scan(url, applied_patches)
    │   → Foveacast saliency + TRIBE v2 brain composites (Modal H100)
    │   → Emits: human_scan_start, human_scan_done
    └── Thread B: String+Qwen shoppers (screen pass)
        → 20 runs per task against the page
        → Emits: screen.start, screen.run (per run), screen.done

  Phase 2: ANALYSIS
    ├── Extract human findings from scan result
    ├── Extract agent findings from screen rows
    └── Merge into prioritized suggestions (suggest.merge.build_report)
    → Emits: analysis

  Phase 3: FIX GENERATION (per top suggestion)
    ├── Qwen writes patch (bench/fixpass/writer.py)
    ├── D1 critic veto check (<5ms)
    ├── Code guardrails (pure Python)
    └── Qwen generates diagnosis text (only if D1 vetoes)
    → Emits: fix, guardrails, critic

  Phase 4: RE-VALIDATE (parallel)
    ├── Thread A: ModalScanner.scan(url, patch) → after scan
    ├── Thread B: String+Qwen confirm (original vs fix vs control arms)
    └── Accept decision: Fisher exact test + human score comparison
    → Emits: human, confirm, accept

  Phase 5: LOOP
    └── If open tasks remain and budget allows → Phase 1
```

## Orchestrator Changes (`loop/orchestrator.py`)

### New method: `_parallel_collect()`
```python
def _parallel_collect(self, url, tasks, patches):
    """Phase 1: Run human scan + agent screen in parallel."""
    from concurrent.futures import ThreadPoolExecutor
    if self.emitter:
        self.emitter.on_human_scan_start()
    with ThreadPoolExecutor(max_workers=2) as pool:
        scan_fut = pool.submit(self.scanner.scan, url, patches)
        screen_fut = pool.submit(self.engine.screen, url, tasks, runs=self.cfg.screen_runs)
    scan_result = scan_fut.result()
    if self.emitter:
        self.emitter.on_human_scan_done(scan_result)
    return scan_result, screen_fut.result()
```

### New method: `_analyze()`
```python
def _analyze(self, scan_result, screen_result, url):
    """Phase 2: Merge human + agent findings into suggestions."""
    from suggest.merge import build_report
    from human.findings import extract_findings
    from bench.findings import bench_findings

    human_findings = extract_findings(scan_result) if scan_result else []
    agent_findings = bench_findings(screen_result.get("rows", []))
    suggestions = build_report(url, human=human_findings, agent=agent_findings)
    if self.emitter:
        self.emitter.on_analysis(len(suggestions))
    return suggestions
```

### Modified `_run()` flow
```python
def _run(self):
    tasks = self.engine.generate_tasks(url)

    while True:  # Phase 5: loop
        # Phase 1: parallel data collection
        scan, screened = self._parallel_collect(url, tasks, self.history.combined_patch())

        # Phase 2: analysis
        suggestions = self._analyze(scan, screened, url)

        # Phase 3: per-suggestion fix generation (existing _fix_and_checks)
        for suggestion in suggestions:
            self._attempt(round_no, task, tasks, rows, catalog, page_files, page_text)

        # Phase 4: re-validate (existing confirm + human guard, now parallel)
        # ... existing confirm logic, but ModalScanner instead of NullScanner

        # Phase 5: check stopping conditions
        if not self.history.open_tasks() or not self.budget.can_afford(...):
            break
```

## Emitter Additions (`loop/emitter.py`)

```python
def on_human_scan_start(self) -> None:
    with self._lock:
        self._report["human"]["scanning"] = True
    self._emit("human_scan_start")

def on_human_scan_done(self, scan_result: dict | None) -> None:
    with self._lock:
        self._report["human"]["scanning"] = False
        self._report["human"]["has_scan"] = True
        if scan_result:
            # Populate TRIBE timeseries
            brain = (scan_result.get("brain") or {}).get("timeseries")
            if brain and isinstance(brain, dict) and brain.get("timestamps"):
                self._report["human"]["tribe"] = {
                    k: list(brain[k])
                    for k in ("attention", "engagement", "reward", "decision", "timestamps")
                    if k in brain
                }
            # Populate quality labels
            meta = scan_result.get("meta") or {}
            dq = meta.get("data_quality") or {}
            self._report["human"]["quality"] = {
                "raw": dq,
                "labels": {
                    "gaze": "Foveacast gaze model" if dq.get("gaze") == "real_model" else "not used",
                    "brain": "TRIBE v2" if meta.get("tribe_real") else "not used",
                    "scroll": "scroll analysis" if dq.get("scroll") == "real_model" else "not used",
                },
            }
            scores = scan_result.get("scores") or {}
            if "human_score" in scores:
                self._report["human"]["human_score"] = scores["human_score"]
    self._emit("human_scan_done")

def on_analysis(self, n_suggestions: int) -> None:
    self._emit("analysis", {"n_suggestions": n_suggestions})
```

## Server Changes (`loop/server.py`)

```python
# Replace NullScanner with ModalScanner
from loop.modal_scanner import ModalScanner

scanner = ModalScanner(
    cache_dir=f"{out}/human_scans",
    real_tribe=True,
)

# Replace QwenCritic with D1Critic
from loop.d1_critic import D1Critic
critic = D1Critic()

# Use String+Qwen shoppers
# (FixPassEngine already accepts injected runner)

loop = Loop(cfg, FixPassEngine(), critic, scanner, budget, emitter=emitter)
```

## Viz WebSocket Changes (`viz/src/app/lib/websocket.ts`)

New events in `EVENT_STAGE_MAP`:
```typescript
const EVENT_STAGE_MAP: Record<string, PipelineStage> = {
  round: "mirroring",
  human_scan_start: "human_eval",
  human_scan_done: "human_eval",
  screen: "agent_eval",
  "screen.start": "agent_eval",
  "screen.done": "agent_eval",
  analysis: "suggesting",
  fix: "suggesting",
  guardrails: "policy",
  critic: "critic",
  human: "human_eval",
  confirm: "re_eval",
  budget: "re_eval",
  stop: "complete",
};
```

TRIBE data extraction already wired (from previous session):
- `report.human.tribe` → `TribeData` → `BrainViz` component

## Pipeline Stages for Viz

```typescript
export const PIPELINE_STAGES: { key: PipelineStage; label: string }[] = [
  { key: "mirroring", label: "Mirror" },
  { key: "human_eval", label: "Human Scan" },   // renamed from "Human Eval"
  { key: "agent_eval", label: "Agent Swarm" },   // renamed from "Agent Eval"
  { key: "suggesting", label: "Analysis" },       // renamed from "Merge"
  { key: "policy", label: "Guardrails" },         // renamed from "Policy"
  { key: "critic", label: "D1 Critic" },          // renamed from "Critic"
  { key: "applying", label: "Apply" },
  { key: "re_eval", label: "Re-Validate" },       // renamed from "Re-Eval"
];
```

## Files to Modify

| File | Changes |
|------|---------|
| `loop/orchestrator.py` | Add `_parallel_collect()`, `_analyze()`, restructure `_run()` |
| `loop/emitter.py` | Add `on_human_scan_start`, `on_human_scan_done`, `on_analysis`, add `scanning` to `_empty_report` |
| `loop/server.py` | Use ModalScanner, D1Critic, String shopper runner |
| `viz/src/app/lib/websocket.ts` | Add new events to EVENT_STAGE_MAP |
| `viz/src/app/lib/mock-data.ts` | Update PIPELINE_STAGES labels |
