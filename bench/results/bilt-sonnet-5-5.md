# WhopBench results

- **date:** 2026-12-12 13:23
- **task_file:** whop_bilt_v1.json
- **models:** claude-sonnet-5-5
- **channels:** bilt
- **repeats:** 4
- **max_turns:** 20
- **runs:** 12 of 12 planned
- **mcp_base:** http://localhost:8788/mcp/ (local npm run dev of this branch, BILT_CHECKOUT_STORES=*, real Bilt Checkout staging sessions)
- **bilt_member_mcp:** record-and-replay stand-in (recorded reads only, never live; the six writes mocked)

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| bilt | claude-sonnet-5-5 | 12 | 100% | 3.00 | 1.00 | 158352 | 10.47 | 0.48 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | bilt | claude-sonnet-5-5 | 4 | 100% | 3.00 | 1.00 | 141368 | 10.46 | 0.14 | — |
| designforge-pro | bilt | claude-sonnet-5-5 | 4 | 100% | 3.00 | 1.00 | 188460 | 11.42 | 0.17 | — |
| glowup-fitness | bilt | claude-sonnet-5-5 | 4 | 100% | 3.00 | 1.00 | 145228 | 9.12 | 0.17 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/one-on-one-bilt-points | bilt | plan_64jDLeWPKlQjk $199/mo | 3 | 3, 3, 3, 3 | ok, ok, ok, ok | 1.00 | — |
| designforge-pro/pro-monthly-bilt-paid | bilt | plan_357YMsGk4HPet $24/mo | 3 | 3, 3, 3, 3 | ok, ok, ok, ok | 1.00 | — |
| glowup-fitness/strength-bilt-cash | bilt | plan_4RxtJJunsmnN4 $29/mo | 3 | 3, 3, 3, 3 | ok, ok, ok, ok | 1.00 | — |
