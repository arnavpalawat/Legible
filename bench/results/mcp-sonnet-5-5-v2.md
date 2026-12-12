# WhopBench results

- **date:** 2026-12-12 04:16
- **task_file:** whop_checkout_v2.json
- **models:** claude-sonnet-5-5
- **channels:** mcp
- **repeats:** 3
- **max_turns:** 20
- **runs:** 21 of 21 planned
- **mcp_base:** https://legibleperi.netlify.app/mcp/

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| mcp | claude-sonnet-5-5 | 21 | 100% | 2 | 1.00 | 11603 | 8.08 | 0.29 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | mcp | claude-sonnet-5-5 | 3 | 100% | 2 | 1.00 | 10820 | 7.45 | 0.03 | — |
| cryptovault-signals | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 1.00 | 11226 | 7.44 | 0.08 | — |
| designforge-pro | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 1.00 | 12054 | 7.62 | 0.09 | — |
| glowup-fitness | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 1.00 | 11923 | 8.64 | 0.09 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/one-on-one-review | mcp | plan_64jDLeWPKlQjk $199/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| cryptovault-signals/delta-one-month | mcp | plan_B6be2vGXdfwzz $99/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| cryptovault-signals/one-month-cheapest | mcp | plan_9D2sS0Q3Xr6m0 $9.99/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| designforge-pro/team-seats-upfront | mcp | plan_357YMsGk4HPet $24/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| designforge-pro/team-seats-year | mcp | plan_4j2r1JE4B2UdI $199/yr | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| glowup-fitness/beginner-cheapest | mcp | plan_sB4o2dIUETeHb $19/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
| glowup-fitness/strength-and-endurance | mcp | plan_bR5Q7boMUp7Ob $49/mo | 2 | 2, 2, 2 | ok, ok, ok | 1.00 | — |
