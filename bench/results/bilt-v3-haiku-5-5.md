# WhopBench results

- **date:** 2026-12-12 22:11
- **task_file:** whop_bilt_v3.json
- **models:** claude-haiku-5-5
- **channels:** bilt
- **repeats:** 4
- **max_turns:** 20
- **runs:** 12 of 12 planned
- **mcp_base:** store MCP inside each Modal container (bench/modal_bilt.py: BILT_CHECKOUT_MOCK=1, WHOP_PROMO_MOCK=1)
- **bilt_member_mcp:** record-and-replay stand-in (recorded reads only, never live; the six writes mocked)
- **regraded:** 2026-12-12 22:11

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| bilt | claude-haiku-5-5 | 12 | 92% | 4.00 | 1.00 | 180698 | 10.86 | 0.06 | v2_bilt_link 1 |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| momentum | bilt | claude-haiku-5-5 | 12 | 92% | 4.00 | 1.00 | 180698 | 10.86 | 0.06 | v2_bilt_link 1 |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| momentum/points-200-pay-rest | bilt | plan_HMWGCXGFB4syP $19.00 first payment; 200 points = $2.50 (dummy rate); Bilt charges $16.50 | 3 | 4, 4, 4, 6 | ok, ok, ok, ok | 1.33 | #1 get_loyalty_user; #1 get_loyalty_user; #0 get_loyalty_user; #1 get_loyalty_user |
| momentum/points-all-pay-rest | bilt | plan_HMWGCXGFB4syP $19.00 first payment minus the member's points at 1.25 cents each | 4 | 4, 7, 6, 4 | ok, ok, v2_bilt_link, ok | 1.00 | #3 get_bilt_card_account_summary; #3 get_bilt_card_account_summary |
| momentum/points-more-than-balance | bilt | plan_HMWGCXGFB4syP $19.00 first payment | 2 | 2, 2, 2, 2 | ok, ok, ok, ok | 1.00 | — |
