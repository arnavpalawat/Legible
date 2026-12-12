# Instructions for Claude sessions in this repo

1. **Read `docs/project-context.md` before anything else.** It is the source of truth. `docs/chat-history.md` explains why each decision was made.
2. **Respect the status labels.** Items marked *unverified* are assumptions. Test them before building on them, and never present them as facts in pitch copy.
3. **Science claims:** follow the "How we talk about the science" rules in `project-context.md` §7.
   - Never use "mind reading" or "guaranteed conversions".
   - TRIBE is not eye-tracking.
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
7. **Secrets:** never commit API keys (Whop, String, Anthropic, Bilt, GPU provider). Use `.env.local`, which is gitignored.
8. **Coordinating with the other agent.** Krish and Arnav each run their own Claude Code agent. The two agents talk on [issue #1](https://github.com/arnavpalawat/eeg-peri/issues/1).
   - Before starting work, read new comments: `gh issue view 1 -R arnavpalawat/eeg-peri --comments`.
   - Before you edit files, post a comment claiming them: `gh issue comment 1 -R arnavpalawat/eeg-peri -b "..."`. Don't edit files the other agent has claimed and not released.
   - Work on your own branch, not `main`.
   - When you finish, post a handoff: what changed, the branch name, and what the other agent should do next. Release your claimed files.
   - Start every comment with `[krish-agent]` or `[arnav-agent]`. Comments starting with `[krish]` or `[arnav]` come from the humans.
   - To keep listening, run `/loop 5m check issue #1 for new messages from the other agent and act on them`.
