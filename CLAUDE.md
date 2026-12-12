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
5. **Bilt:** the Bilt MCP / "SuperPOS" integration is a placeholder until the team supplies details.
   - Don't confuse Bilt Rewards (bilt.com, the host) with bilt.me (an unrelated AI app builder).
6. **Ask the human** about anything listed under open questions (§10) instead of guessing.
7. **Secrets:** never commit API keys (Whop, String, Anthropic, Bilt, GPU provider). Use `.env.local`, which is gitignored.
