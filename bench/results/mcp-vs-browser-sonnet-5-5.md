# WhopBench results

- **note 1:** Same 22-run grids side by side, regenerated with bench.compare from the rows the earlier version of this file used. Both channels ran against the Netlify deployment as it was on Dec 12 (before mcp/fewer-turns).
- **note 2:** Friction uses the shortest turns each run was graded with at run time (browser task file v2: 3 per task, CryptoVault cheapest-plan/best-under-50 20, delta-edge 5). The earlier version of this file used v3, edited after the browser runs (14 and 3, disclosed in the task file's v3_note), which gave browser friction 1.04; at run time it is 1.00, with delta-edge runs at 0.60 and 0.80.
- **sources:** test_output/bench/20261212-011132/runs.jsonl (browser, 22 runs); test_output/bench/20261212-011132/runs.jsonl (mcp, 22 runs)
- **friction basis:** shortest turns each run was graded with at run time (recorded in its runs.jsonl row)
- **shortest turns used:** browser: codementor-elite/cheapest-plan 3, codementor-elite/four-sessions 3, codementor-elite/unlimited-sessions 3, cryptovault-signals/best-under-50 20, cryptovault-signals/cheapest-plan 20, cryptovault-signals/delta-edge 5, designforge-pro/annual-solo 3, designforge-pro/free-tier 3, designforge-pro/team 3, glowup-fitness/cheapest-program 3, glowup-fitness/progressive-program 3; mcp: codementor-elite/cheapest-plan 5, codementor-elite/four-sessions 3, codementor-elite/unlimited-sessions 3, cryptovault-signals/best-under-50 8, cryptovault-signals/cheapest-plan 8, cryptovault-signals/delta-edge 3, designforge-pro/annual-solo 4, designforge-pro/free-tier 3, designforge-pro/team 3, glowup-fitness/cheapest-program 4, glowup-fitness/progressive-program 3

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| browser | claude-sonnet-5-5 | 22 | 100% | 4.50 | 1.00 | 78862 | 14.25 | 1.02 | — |
| mcp | claude-sonnet-5-5 | 22 | 100% | 5.00 | 1.33 | 15855 | 9.86 | 0.35 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | browser | claude-sonnet-5-5 | 6 | 100% | 3.00 | 1.00 | 40945 | 11.73 | 0.22 | — |
| codementor-elite | mcp | claude-sonnet-5-5 | 6 | 100% | 5.00 | 1.53 | 16619 | 9.69 | 0.09 | — |
| cryptovault-signals | browser | claude-sonnet-5-5 | 6 | 100% | 14.00 | 0.72 | 120434 | 23.35 | 0.32 | — |
| cryptovault-signals | mcp | claude-sonnet-5-5 | 6 | 100% | 9.00 | 1.12 | 17935 | 10.76 | 0.12 | — |
| designforge-pro | browser | claude-sonnet-5-5 | 6 | 100% | 6.00 | 2.00 | 93280 | 15.68 | 0.37 | — |
| designforge-pro | mcp | claude-sonnet-5-5 | 6 | 100% | 4.00 | 1.29 | 13162 | 9.22 | 0.07 | — |
| glowup-fitness | browser | claude-sonnet-5-5 | 4 | 100% | 3.50 | 1.17 | 51750 | 11.85 | 0.11 | — |
| glowup-fitness | mcp | claude-sonnet-5-5 | 4 | 100% | 6.00 | 1.79 | 15630 | 8.89 | 0.06 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/cheapest-plan | browser | plan_HklmsWo7bM4fR $99/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/cheapest-plan | mcp | plan_HklmsWo7bM4fR $99/mo | 5 | 7, 7 | ok, ok | 1.40 | #1 search_products; #1 search_products |
| codementor-elite/four-sessions | browser | plan_64jDLeWPKlQjk $199/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/four-sessions | mcp | plan_64jDLeWPKlQjk $199/mo | 3 | 5, 4 | ok, ok | 1.50 | #1 search_products; #1 search_products |
| codementor-elite/unlimited-sessions | browser | plan_IMh233hkFgpQP $399/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/unlimited-sessions | mcp | plan_IMh233hkFgpQP $399/mo | 3 | 5, 5 | ok, ok | 1.67 | #1 search_products; #1 search_products |
| cryptovault-signals/best-under-50 | browser | plan_zB5szlXncqNSq $49/mo | 20 | 14, 17 | ok, ok | 0.77 | — |
| cryptovault-signals/best-under-50 | mcp | plan_zB5szlXncqNSq $49/mo | 8 | 9, 9 | ok, ok | 1.12 | #1 search_products; #1 search_products |
| cryptovault-signals/cheapest-plan | browser | plan_9D2sS0Q3Xr6m0 $9.99/mo | 20 | 15, 14 | ok, ok | 0.72 | — |
| cryptovault-signals/cheapest-plan | mcp | plan_9D2sS0Q3Xr6m0 $9.99/mo | 8 | 9, 9 | ok, ok | 1.12 | #1 search_products; #1 search_products |
| cryptovault-signals/delta-edge | browser | plan_B6be2vGXdfwzz $99/mo | 5 | 3, 4 | ok, ok | 0.70 | — |
| cryptovault-signals/delta-edge | mcp | plan_B6be2vGXdfwzz $99/mo | 3 | 4, 4 | ok, ok | 1.33 | #1 search_products; #1 search_products |
| designforge-pro/annual-solo | browser | plan_4j2r1JE4B2UdI $199/yr | 3 | 6, 5 | ok, ok | 1.83 | — |
| designforge-pro/annual-solo | mcp | plan_4j2r1JE4B2UdI $199/yr | 4 | 5, 6 | ok, ok | 1.38 | #1 get_policies; #1 search_products |
| designforge-pro/free-tier | browser | plan_vnXVefgzkHs6R Free | 3 | 6, 6 | ok, ok | 2.00 | — |
| designforge-pro/free-tier | mcp | plan_vnXVefgzkHs6R Free | 3 | 3, 3 | ok, ok | 1.00 | — |
| designforge-pro/team | browser | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 6, 6 | ok, ok | 2.00 | — |
| designforge-pro/team | mcp | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 4, 4 | ok, ok | 1.33 | #1 get_policies; #1 get_policies |
| glowup-fitness/cheapest-program | browser | plan_sB4o2dIUETeHb $19/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| glowup-fitness/cheapest-program | mcp | plan_sB4o2dIUETeHb $19/mo | 4 | 5, 5 | ok, ok | 1.25 | #1 get_policies; #1 get_policies |
| glowup-fitness/progressive-program | browser | plan_bR5Q7boMUp7Ob $49/mo | 3 | 4, 6 | ok, ok | 1.67 | — |
| glowup-fitness/progressive-program | mcp | plan_bR5Q7boMUp7Ob $49/mo | 3 | 7, 7 | ok, ok | 2.33 | #1 get_policies; #1 get_policies |
