# WhopBench results

- **date:** 2026-12-12 04:23
- **task_file:** whop_checkout_v2.json
- **models:** claude-sonnet-5-5
- **channels:** browser
- **repeats:** 5
- **max_turns:** 30
- **runs:** 35 of 35 planned

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| browser | claude-sonnet-5-5 | 35 | 86% | 4 | 1.04 | 75347 | 14.79 | 1.37 | wrong_plan 5 |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | browser | claude-sonnet-5-5 | 5 | 100% | 3 | 1.00 | 38212 | 10.36 | 0.10 | — |
| cryptovault-signals | browser | claude-sonnet-5-5 | 10 | 100% | 13.50 | 1.21 | 132108 | 26.12 | 0.61 | — |
| designforge-pro | browser | claude-sonnet-5-5 | 10 | 50% | 4.00 | 1.00 | 51272 | 13.91 | 0.24 | wrong_plan 5 |
| glowup-fitness | browser | claude-sonnet-5-5 | 10 | 100% | 3.50 | 1.17 | 61230 | 16.82 | 0.43 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/one-on-one-review | browser | plan_64jDLeWPKlQjk $199/mo | 3 | 2, 3, 3, 3, 3 | ok, ok, ok, ok, ok | 1.00 | — |
| cryptovault-signals/delta-one-month | browser | plan_B6be2vGXdfwzz $99/mo | 4 | 4, 12, 7, 7, 7 | ok, ok, ok, ok, ok | 1.75 | — |
| cryptovault-signals/one-month-cheapest | browser | plan_9D2sS0Q3Xr6m0 $9.99/mo | 14 | 15, 15, 15, 16, 18 | ok, ok, ok, ok, ok | 1.07 | — |
| designforge-pro/team-seats-upfront | browser | plan_357YMsGk4HPet $24/mo | 5 | 5, 4, 5, 6, 5 | ok, ok, ok, ok, ok | 1.00 | — |
| designforge-pro/team-seats-year | browser | plan_4j2r1JE4B2UdI $199/yr | 5 | 3, 4, 3, 4, 4 | wrong_plan, wrong_plan, wrong_plan, wrong_plan, wrong_plan | — | #3 browser_navigate; #3 browser_navigate; #3 browser_navigate |
| glowup-fitness/beginner-cheapest | browser | plan_sB4o2dIUETeHb $19/mo | 3 | 4, 3, 4, 3, 7 | ok, ok, ok, ok, ok | 1.33 | — |
| glowup-fitness/strength-and-endurance | browser | plan_bR5Q7boMUp7Ob $49/mo | 3 | 3, 3, 8, 3, 6 | ok, ok, ok, ok, ok | 1.00 | — |
