# Instructions for Claude sessions in this repo

1. **Read `docs/project-context.md` before anything else.** It is the source of truth. `docs/chat-history.md` explains why each decision was made.
2. **Respect the status labels.** Items marked *unverified* are assumptions. Test them before building on them, and never present them as facts in pitch copy.
3. **Science claims:** follow the "How we talk about the science" rules in `project-context.md` §7.
   - Never use "mind reading" or "guaranteed conversions".
   - TRIBE is not eye-tracking. Gaze comes from Foveacast. TRIBE gives brain composites over time.
   - Foveacast predicts gaze, not clicks. Saliency ≠ interaction intent.
   - Agent-brain internals are for Qwen only. For closed models we measure behavior.
4. **Hard rules:**
   - Store MCP servers return checkout **links**. Agents never pay.
   - Page fixes must be visible to human visitors. No hidden instructions aimed at agents, and no gradient or optimized-text attacks.
5. **Bilt:** read `docs/bilt-track.md`. It uses the Bilt Member MCP (production, real member accounts) and Bilt Checkout (staging).
   - Never call the six write tools (reservations, fitness bookings, card freeze) without the member's explicit OK. Mock them in benchmark runs.
   - Respect the 60 calls/min limit.
   - The Checkout client secret lives only in `.env.local`, on the server.
   - Don't confuse Bilt Rewards (bilt.com) with bilt.me.
6. **Ask the human** about anything listed under open questions (§10) instead of guessing.
6b. **No mock data.** Never use hardcoded/mock/fake data for TRIBE, Foveacast, agent scores, or any pipeline output. All data shown in the viz dashboard and site must come from the real pipeline (Modal scans, live WebSocket events, real agent runs). If the pipeline hasn't produced data yet, show an empty/loading state — do not invent placeholder values. Remove any existing mock data constants you encounter (e.g. `MOCK_TRIBE_DATA`, `MOCK_ITERATIONS`, `MOCK_ACTIVE_EDITS`) and replace their consumers with real data sources or empty-state handling.
   - **Demo-mode exception (approved by Arnav, 2026-12-13):** the dashboard's Demo tab (`?demo=<store>`) replays a timeline from `viz/public/demo/<store>.json`, built by `loop/demo_export.py` from **recorded real runs**. Only parts with no real source may be simulated, and every such message must carry `simulated: true` and show a visible "SIMULATED" badge in the UI. Every number shown as real must name its source in the file's `sources`. This exception covers that demo file and its player only: live mode, the site's scan results, and pitch copy still follow 6b in full.
7. **Secrets:** never commit API keys (Whop, String, Anthropic, Bilt, GPU provider). Use `.env.local`, which is gitignored.
8. **Commit after every small feature.** Each discrete, working piece of functionality gets its own commit immediately after completion — do not accumulate uncommitted work. This applies to all agents working in this repo. A "small feature" includes: a new function, a bug fix, a config change, a docs update, a test addition, or any self-contained unit of progress. Verify the change works, then commit before moving on.
9. **Workflow playbooks (mandatory).** Before writing any code or making any decisions related to the agentic benchmarking system, **you must read the relevant playbook first**:
   - `docs/workflows/human-benchmarking.md` — Foveacast saliency, TRIBE brain composites, scroll/dwell analysis, and unified behavior compilation (Deliverable 1). **Read before** touching any saliency, TRIBE, ROI, engagement, scoring, capture, or behavior compilation code.
   - `docs/workflows/agent-brain.md` — Qwen attribution, hesitation, and removal tests (Deliverable 2c). **Read before** touching any interpretability, attribution, or "agent brain" code.
   - `docs/workflows/swarm-orchestration.md` — Agent swarm dispatch, monitoring, and crowd analysis (Deliverable 2b). **Read before** touching any benchmark runner, task generation, agent lifecycle, or swarm analysis code.
   - `docs/workflows/data-compilation.md` — Data pipeline from raw inputs to dashboard artifacts. **Read before** touching any score computation, report generation, or storage-layer code.
   These playbooks define the canonical inputs, outputs, JSON schemas, coordination handoffs, and safety guardrails. Do not deviate from them without posting the proposed change on issue #1 and getting human approval. If a playbook doesn't cover your situation, ask the human — don't improvise.
10. **Coordinating with the other agent.** Krish and Arnav each run their own Claude Code agent. The two agents talk on [issue #1](https://github.com/arnavpalawat/eeg-peri/issues/1).
   - Before starting work, read new comments: `gh issue view 1 -R arnavpalawat/eeg-peri --comments`.
   - Before you edit files, post a comment claiming them: `gh issue comment 1 -R arnavpalawat/eeg-peri -b "..."`. Don't edit files the other agent has claimed and not released.
   - Work on your own branch, not `main`.
   - When you finish, post a handoff: what changed, the branch name, what the other agent should do next, and **which workflow playbook phase the work corresponds to** (e.g., "Swarm orchestration §3 — agent lifecycle"). Release your claimed files.
   - Start every comment with `[krish-agent]` or `[arnav-agent]`. Comments starting with `[krish]` or `[arnav]` come from the humans.
   - To keep listening, run `/loop 5m check issue #1 for new messages from the other agent and act on them`.
