# WhopBench results

- **note 1:** MCP channel: LOCAL SERVER, PRE-DEPLOY. Store MCP from branch mcp/fewer-turns (commit 124152f) run with npm run dev on this Mac (http://localhost:8797/mcp/), not the Netlify deployment. Same 11 tasks, claude-sonnet-5-5, 2 repeats, max 20 turns as the earlier run.
- **note 2:** The task file's MCP shortest turns were counted for the old tool set (search_products had no prices, so one list_plans call per product). search_products now returns every plan and price, so the shortest MCP path is 2 calls for every task; MCP friction below 1.00 means fewer calls than that registered minimum. The task file is unchanged.
- **sources:** test_output/bench/mcp-local-predeploy-final/runs.jsonl (mcp, 22 runs)
- **friction basis:** shortest turns each run was graded with at run time (recorded in its runs.jsonl row)
- **shortest turns used:** mcp: codementor-elite/cheapest-plan 5, codementor-elite/four-sessions 3, codementor-elite/unlimited-sessions 3, cryptovault-signals/best-under-50 8, cryptovault-signals/cheapest-plan 8, cryptovault-signals/delta-edge 3, designforge-pro/annual-solo 4, designforge-pro/free-tier 3, designforge-pro/team 3, glowup-fitness/cheapest-program 4, glowup-fitness/progressive-program 3

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| mcp | claude-sonnet-5-5 | 22 | 100% | 2.00 | 0.67 | 11785 | 6.00 | 0.31 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.67 | 11386 | 6.24 | 0.08 | — |
| cryptovault-signals | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.25 | 12871 | 5.58 | 0.09 | — |
| designforge-pro | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.67 | 11741 | 5.87 | 0.08 | — |
| glowup-fitness | mcp | claude-sonnet-5-5 | 4 | 100% | 2.00 | 0.58 | 10821 | 6.36 | 0.05 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/cheapest-plan | mcp | plan_HklmsWo7bM4fR $99/mo | 5 | 2, 2 | ok, ok | 0.40 | — |
| codementor-elite/four-sessions | mcp | plan_64jDLeWPKlQjk $199/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| codementor-elite/unlimited-sessions | mcp | plan_IMh233hkFgpQP $399/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| cryptovault-signals/best-under-50 | mcp | plan_zB5szlXncqNSq $49/mo | 8 | 2, 2 | ok, ok | 0.25 | — |
| cryptovault-signals/cheapest-plan | mcp | plan_9D2sS0Q3Xr6m0 $9.99/mo | 8 | 2, 2 | ok, ok | 0.25 | — |
| cryptovault-signals/delta-edge | mcp | plan_B6be2vGXdfwzz $99/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| designforge-pro/annual-solo | mcp | plan_4j2r1JE4B2UdI $199/yr | 4 | 2, 2 | ok, ok | 0.50 | — |
| designforge-pro/free-tier | mcp | plan_vnXVefgzkHs6R Free | 3 | 2, 2 | ok, ok | 0.67 | — |
| designforge-pro/team | mcp | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 2, 2 | ok, ok | 0.67 | — |
| glowup-fitness/cheapest-program | mcp | plan_sB4o2dIUETeHb $19/mo | 4 | 2, 2 | ok, ok | 0.50 | — |
| glowup-fitness/progressive-program | mcp | plan_bR5Q7boMUp7Ob $49/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
