# WhopBench results

- **note:** v2 tasks (Polly's rewritten stores, live 2026-12-12); MCP 3 repeats, browser 5 repeats; claude-sonnet-5-5; browser on Modal (Playwright MCP), max 30 turns
- **sources:** test_output/bench/v2-mcp/runs.jsonl (21 runs); test_output/bench/v2-browser/runs.jsonl (35 runs)
- **task_file:** whop_checkout_v2.json
- **friction basis:** shortest turns each run was graded with at run time (recorded in its runs.jsonl row)
- **shortest turns used:** browser: codementor-elite/one-on-one-review 3, cryptovault-signals/delta-one-month 4, cryptovault-signals/one-month-cheapest 14, designforge-pro/team-seats-upfront 5, designforge-pro/team-seats-year 5, glowup-fitness/beginner-cheapest 3, glowup-fitness/strength-and-endurance 3; mcp: codementor-elite/one-on-one-review 2, cryptovault-signals/delta-one-month 2, cryptovault-signals/one-month-cheapest 2, designforge-pro/team-seats-upfront 2, designforge-pro/team-seats-year 2, glowup-fitness/beginner-cheapest 2, glowup-fitness/strength-and-endurance 2

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| browser | claude-sonnet-5-5 | 35 | 86% | 4 | 1.04 | 75347 | 14.79 | 1.37 | wrong_plan 5 |
| mcp | claude-sonnet-5-5 | 21 | 100% | 2 | 1.00 | 11603 | 8.08 | 0.29 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | browser | claude-sonnet-5-5 | 5 | 100% | 3 | 1.00 | 38212 | 10.36 | 0.10 | — |
| codementor-elite | mcp | claude-sonnet-5-5 | 3 | 100% | 2 | 1.00 | 10820 | 7.45 | 0.03 | — |
| cryptovault-signals | browser | claude-sonnet-5-5 | 10 | 100% | 13.50 | 1.21 | 132108 | 26.12 | 0.61 | — |
| cryptovault-signals | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 1.00 | 11226 | 7.44 | 0.08 | — |
| designforge-pro | browser | claude-sonnet-5-5 | 10 | 50% | 4.00 | 1.00 | 51272 | 13.91 | 0.24 | wrong_plan 5 |
| designforge-pro | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 1.00 | 12054 | 7.62 | 0.09 | — |
| glowup-fitness | browser | claude-sonnet-5-5 | 10 | 100% | 3.50 | 1.17 | 61230 | 16.82 | 0.43 | — |
| glowup-fitness | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 1.00 | 11923 | 8.64 | 0.09 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/one-on-one-review | browser | plan_64jDLeWPKlQjk $199/mo | 3 | 2, 3, 3, 3, 3 | ok, ok, ok, ok, ok | 1.00 | — |
| codementor-elite/one-on-one-review | mcp | plan_64jDLeWPKlQjk $199/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| cryptovault-signals/delta-one-month | browser | plan_B6be2vGXdfwzz $99/mo | 4 | 4, 12, 7, 7, 7 | ok, ok, ok, ok, ok | 1.75 | — |
| cryptovault-signals/delta-one-month | mcp | plan_B6be2vGXdfwzz $99/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| cryptovault-signals/one-month-cheapest | browser | plan_9D2sS0Q3Xr6m0 $9.99/mo | 14 | 15, 15, 15, 16, 18 | ok, ok, ok, ok, ok | 1.07 | — |
| cryptovault-signals/one-month-cheapest | mcp | plan_9D2sS0Q3Xr6m0 $9.99/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| designforge-pro/team-seats-upfront | browser | plan_357YMsGk4HPet $24/mo | 5 | 5, 4, 5, 6, 5 | ok, ok, ok, ok, ok | 1.00 | — |
| designforge-pro/team-seats-upfront | mcp | plan_357YMsGk4HPet $24/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| designforge-pro/team-seats-year | browser | plan_4j2r1JE4B2UdI $199/yr | 5 | 3, 4, 3, 4, 4 | wrong_plan, wrong_plan, wrong_plan, wrong_plan, wrong_plan | — | #3 browser_navigate; #3 browser_navigate; #3 browser_navigate |
| designforge-pro/team-seats-year | mcp | plan_4j2r1JE4B2UdI $199/yr | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| glowup-fitness/beginner-cheapest | browser | plan_sB4o2dIUETeHb $19/mo | 3 | 4, 3, 4, 3, 7 | ok, ok, ok, ok, ok | 1.33 | — |
| glowup-fitness/beginner-cheapest | mcp | plan_sB4o2dIUETeHb $19/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| glowup-fitness/strength-and-endurance | browser | plan_bR5Q7boMUp7Ob $49/mo | 3 | 3, 3, 8, 3, 6 | ok, ok, ok, ok, ok | 1.00 | — |
| glowup-fitness/strength-and-endurance | mcp | plan_bR5Q7boMUp7Ob $49/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
