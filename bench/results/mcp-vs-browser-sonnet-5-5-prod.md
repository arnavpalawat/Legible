# WhopBench results

- **note 1:** MCP channel: production deploy (legibleperi.netlify.app, main incl. PR #25), Dec 12 ~03:45 EST. Same 11 tasks, claude-sonnet-5-5, 2 repeats, max 20 turns.
- **note 2:** Browser channel: the existing run (test_output/bench/20261212-011132), same rows as the earlier side-by-side.
- **note 3:** The task file's MCP shortest turns were counted for the old tool set; search_products now returns every plan and price, so 2 calls is the floor and MCP friction below 1.00 means fewer calls than that registered minimum.
- **sources:** test_output/bench/20261212-011132/runs.jsonl (browser, 22 runs); test_output/bench/mcp-prod-20261212/runs.jsonl (mcp, 22 runs)
- **friction basis:** shortest turns each run was graded with at run time (recorded in its runs.jsonl row)
- **shortest turns used:** browser: codementor-elite/cheapest-plan 3, codementor-elite/four-sessions 3, codementor-elite/unlimited-sessions 3, cryptovault-signals/best-under-50 20, cryptovault-signals/cheapest-plan 20, cryptovault-signals/delta-edge 5, designforge-pro/annual-solo 3, designforge-pro/free-tier 3, designforge-pro/team 3, glowup-fitness/cheapest-program 3, glowup-fitness/progressive-program 3; mcp: codementor-elite/cheapest-plan 5, codementor-elite/four-sessions 3, codementor-elite/unlimited-sessions 3, cryptovault-signals/best-under-50 8, cryptovault-signals/cheapest-plan 8, cryptovault-signals/delta-edge 3, designforge-pro/annual-solo 4, designforge-pro/free-tier 3, designforge-pro/team 3, glowup-fitness/cheapest-program 4, glowup-fitness/progressive-program 3

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| browser | claude-sonnet-5-5 | 22 | 100% | 4.50 | 1.00 | 78862 | 14.25 | 1.02 | — |
| mcp | claude-sonnet-5-5 | 22 | 100% | 2.00 | 0.67 | 11783 | 7.42 | 0.28 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | browser | claude-sonnet-5-5 | 6 | 100% | 3.00 | 1.00 | 40945 | 11.73 | 0.22 | — |
| codementor-elite | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.67 | 11369 | 8.00 | 0.07 | — |
| cryptovault-signals | browser | claude-sonnet-5-5 | 6 | 100% | 14.00 | 0.72 | 120434 | 23.35 | 0.32 | — |
| cryptovault-signals | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.25 | 12873 | 7.04 | 0.09 | — |
| designforge-pro | browser | claude-sonnet-5-5 | 6 | 100% | 6.00 | 2.00 | 93280 | 15.68 | 0.37 | — |
| designforge-pro | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.67 | 11756 | 6.90 | 0.08 | — |
| glowup-fitness | browser | claude-sonnet-5-5 | 4 | 100% | 3.50 | 1.17 | 51750 | 11.85 | 0.11 | — |
| glowup-fitness | mcp | claude-sonnet-5-5 | 4 | 100% | 2.00 | 0.58 | 10811 | 8.66 | 0.04 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/cheapest-plan | browser | plan_HklmsWo7bM4fR $99/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/cheapest-plan | mcp | plan_HklmsWo7bM4fR $99/mo | 5 | 2, 2 | ok, ok | 0.40 | — |
| codementor-elite/four-sessions | browser | plan_64jDLeWPKlQjk $199/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/four-sessions | mcp | plan_64jDLeWPKlQjk $199/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| codementor-elite/unlimited-sessions | browser | plan_IMh233hkFgpQP $399/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/unlimited-sessions | mcp | plan_IMh233hkFgpQP $399/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| cryptovault-signals/best-under-50 | browser | plan_zB5szlXncqNSq $49/mo | 20 | 14, 17 | ok, ok | 0.77 | — |
| cryptovault-signals/best-under-50 | mcp | plan_zB5szlXncqNSq $49/mo | 8 | 2, 2 | ok, ok | 0.25 | — |
| cryptovault-signals/cheapest-plan | browser | plan_9D2sS0Q3Xr6m0 $9.99/mo | 20 | 15, 14 | ok, ok | 0.72 | — |
| cryptovault-signals/cheapest-plan | mcp | plan_9D2sS0Q3Xr6m0 $9.99/mo | 8 | 2, 2 | ok, ok | 0.25 | — |
| cryptovault-signals/delta-edge | browser | plan_B6be2vGXdfwzz $99/mo | 5 | 3, 4 | ok, ok | 0.70 | — |
| cryptovault-signals/delta-edge | mcp | plan_B6be2vGXdfwzz $99/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| designforge-pro/annual-solo | browser | plan_4j2r1JE4B2UdI $199/yr | 3 | 6, 5 | ok, ok | 1.83 | — |
| designforge-pro/annual-solo | mcp | plan_4j2r1JE4B2UdI $199/yr | 4 | 2, 2 | ok, ok | 0.50 | — |
| designforge-pro/free-tier | browser | plan_vnXVefgzkHs6R Free | 3 | 6, 6 | ok, ok | 2.00 | — |
| designforge-pro/free-tier | mcp | plan_vnXVefgzkHs6R Free | 3 | 2, 2 | ok, ok | 0.67 | — |
| designforge-pro/team | browser | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 6, 6 | ok, ok | 2.00 | — |
| designforge-pro/team | mcp | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 2, 2 | ok, ok | 0.67 | — |
| glowup-fitness/cheapest-program | browser | plan_sB4o2dIUETeHb $19/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| glowup-fitness/cheapest-program | mcp | plan_sB4o2dIUETeHb $19/mo | 4 | 2, 2 | ok, ok | 0.50 | — |
| glowup-fitness/progressive-program | browser | plan_bR5Q7boMUp7Ob $49/mo | 3 | 4, 6 | ok, ok | 1.67 | — |
| glowup-fitness/progressive-program | mcp | plan_bR5Q7boMUp7Ob $49/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
