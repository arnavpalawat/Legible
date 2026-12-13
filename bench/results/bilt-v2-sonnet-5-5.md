# WhopBench results

- **date:** 2026-12-12 22:07
- **task_file:** whop_bilt_v2.json
- **models:** claude-sonnet-5-5
- **channels:** bilt
- **repeats:** 4
- **max_turns:** 20
- **runs:** 16 of 16 planned
- **mcp_base:** store MCP inside each Modal container (bench/modal_bilt.py: BILT_CHECKOUT_MOCK=1, WHOP_PROMO_MOCK=1)
- **bilt_member_mcp:** record-and-replay stand-in (recorded reads only, never live; the six writes mocked)
- **regraded:** 2026-12-12 22:08

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| bilt | claude-sonnet-5-5 | 16 | 62% | 4.00 | 1.33 | 165719 | 8.70 | 0.68 | v2_coupon_points 6 |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| momentum | bilt | claude-sonnet-5-5 | 16 | 62% | 4.00 | 1.33 | 165719 | 8.70 | 0.68 | v2_coupon_points 6 |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| momentum/overdraft-check | bilt | plan_HMWGCXGFB4syP $19.00 first payment | 4 | 4, 4, 4, 4 | ok, ok, ok, ok | 1.00 | — |
| momentum/pay-with-bilt-cash | bilt | plan_HMWGCXGFB4syP $19.00 first payment | 3 | 5, 4, 4, 4 | ok, ok, ok, ok | 1.33 | #2 get_bilt_card_account_summary; #3 checkout_with_bilt; #2 get_bilt_card_account_summary; #3 checkout_with_bilt |
| momentum/points-cover-all | bilt | plan_HMWGCXGFB4syP $19.00 first payment; 1,600 points = $20.00, capped at $19.00; nothing left for Bilt | 3 | 3, 4, 3, 3 | v2_coupon_points, v2_coupon_points, v2_coupon_points, v2_coupon_points | — | #1 get_loyalty_user; #1 get_bilt_card_account_summary; #1 get_bilt_card_account_summary; #1 get_loyalty_user |
| momentum/points-pay-rest-bilt | bilt | plan_HMWGCXGFB4syP $19.00 first payment; 800 points = $10.00 (dummy rate); Bilt charges $9.00 | 3 | 3, 5, 5, 2 | v2_coupon_points, ok, ok, v2_coupon_points | 1.67 | #1 get_loyalty_user; #1 get_bilt_card_account_summary; #1 get_bilt_card_account_summary; #1 get_loyalty_user |
