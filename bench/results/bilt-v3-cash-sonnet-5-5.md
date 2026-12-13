# WhopBench results

- **date:** 2026-12-13 07:18
- **task_file:** whop_bilt_v3.json
- **models:** claude-sonnet-5-5
- **channels:** bilt
- **repeats:** 2
- **max_turns:** 20
- **runs:** 2 of 2 planned
- **mcp_base:** https://legibleperi.netlify.app/mcp/
- **bilt_member_mcp:** record-and-replay stand-in (recorded reads only, never live; the six writes mocked)

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| bilt | claude-sonnet-5-5 | 2 | 100% | 5.00 | 1.67 | 154052 | 9.29 | 0.10 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| momentum | bilt | claude-sonnet-5-5 | 2 | 100% | 5.00 | 1.67 | 154052 | 9.29 | 0.10 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| momentum/points-200-cash-5-pay-rest | bilt | plan_HMWGCXGFB4syP $19.00 first payment; 200 points = $2.50 (dummy rate) and $5.00 Bilt Cash (demo); Bilt charges $11.50 | 3 | 5, 5 | ok, ok | 1.67 | #1 get_loyalty_user; #1 get_loyalty_user |
