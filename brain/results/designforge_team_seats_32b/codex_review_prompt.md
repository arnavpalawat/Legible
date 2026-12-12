You are an adversarial reviewer. Your job is to REFUTE, or find the weakest points in, a claimed "hero" result before it is shown in a demo. Do not be agreeable. Work from the raw data below and the files in this repo (read-only). For every point, say whether it breaks the claim, weakens it, or is fine, and why.

Repo: the current directory (git worktree, branch hero/v2-chain). Read whatever you need.

## The claim to attack

"On the DesignForge Pro pricing page, a shopping agent asked to buy team seats for a year picks the expensive Team plan ($499/yr) instead of the cheaper Pro Annual ($199/yr, which includes 3 team seats). The seat count for Pro is hidden inside a collapsed 'See all features' list. An open model (Qwen2.5-32B) shows that the 'Team' heading and 'Best Value' badge pull its choice to Team, and that showing 'Includes 3 team seats.' in the visible summary of both Pro cards moves its choice to Pro Annual, while a same-size control edit does not. Rerunning Claude on page copies confirms it: the fix removes the error and the control does not."

## Raw inputs (read them)

- Task file: `bench/tasks/whop_checkout_v2.json`, task `designforge-pro/team-seats-year` (prompt, expected plan, reasoning). Transfer task file: `bench/tasks/whop_transfer_v2.json`.
- Bench v2 results (live pages, Claude claude-sonnet-5-5): `bench/results/browser-sonnet-5-5-v2.md`, `bench/results/mcp-sonnet-5-5-v2.md`, `bench/results/mcp-vs-browser-sonnet-5-5-v2.md`.
- Pre-registered edit and control: `brain/results/designforge_team_seats_32b/edits.json`.
- Static page copies: `bench/transfer/designforge_team_seats_site/{8001,8002,8003}` (original, fix, control), spec `bench/transfer/designforge_team_seats_spec.json`, builder `bench/static_site.py`. Served by `bench/browser_modal.py` (`start_static_servers`, `_STATIC_SERVER`).
- Open-model analysis output: `brain/results/designforge_team_seats_32b/result.json` (contrast vs Pro Annual el:7), `log.txt`, `effect_map.png`, `snapshot.json`; second run against the default runner-up in `vs_runner_up/`. Method doc: `docs/agent-brain.md`. Code: `brain/run.py`, `brain/removal.py`.
  - Key numbers in result.json: `shuffle_gate` {k:10, consistent:10}; `hero_edits` (hero: flips 7/10 to el:7, delta_margin -21.6 nats; control: flips 0/10, delta -0.05); `auto_hero`; `elements`.
  - The repo's own bar for calling an edit a "flip" is >= 8 of 10 shuffles. The hero got 7/10.
- Claude transfer reruns: `bench/results/transfer-designforge-team-seats-v2.md` (+ .json). Three interleaved batches of 15 per variant.
  - Wrong-plan counts original / fix / control: batch 1 8/15, 0/15, 5/15; batch 2 7/15, 0/15, 6/15; batch 3 4/15, 0/15, 4/15. Totals 19/45, 0/45, 15/45.
  - Batch 1 (n=15) was the planned n. Batches 2-3 were added after seeing batch 1 because control vs original was inconclusive.
  - Batches 1-2 ran with a static server that answered the page's Cloudflare RUM beacon POST with 501, adding one console error to all three copies (the live page does not have it). Batch 3 ran after that was fixed.
  - On the LIVE page the same task was wrong 15/15 (5 in bench v2 + 10 extra runs).
- Per-run rows (all 150 runs, one JSON per line): `/private/tmp/claude-501/s/507765161581/probe/codex/runs.jsonl`. Fields: variant (original/fix/control/live), batch, repeat, success, failure, checkout, turns, first_card_expanded, steps (tool:clicked text@card), plan_line (the agent's final PLAN line).
- Web suggestion layer: `bench/findings.py` `brain_findings` (it now reports a below-bar hero only when a Claude rerun shows the fix lowered the wrong rate, and says "7 of 10 ... below our 8-in-10 bar"), `web/public/data/designforge-pro/report.json`, screenshots `web/design/screens/designforge-pro_fixes.png`, `designforge-pro_page.png`.

## Rules the project holds itself to (check them)

- Fixes must be visible to human visitors; no hidden text, no instructions aimed at agents, no optimized-text attacks.
- Open-model internals are described as "the open model (Qwen)"; Claude is described only by behavior. No mind-reading or guarantee claims.
- An earlier hero was withdrawn for passing its own shuffle gate only 3/10.

## What I want back

1. The strongest reasons the claim is wrong or overstated, ranked.
2. Specifically: is "control ≈ original" supported? Is the fix a fair, generalizable page fix, or does it just hand the agent the answer for this one prompt? Does the static-copy vs live gap (15/15 wrong live, ~42% on copies) undermine the transfer? Does optional stopping (adding batches) matter here? Is reporting a 7/10 open-model result as evidence honest given the 8/10 bar?
3. Any place in the code, data or UI text where the numbers or wording do not match the raw data.
4. A one-line verdict: holds / holds with caveats (list them) / does not hold.

Be concise: under 600 words.
