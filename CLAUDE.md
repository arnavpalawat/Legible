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
