# WhopBench results

- **date:** 2026-12-12 13:30
- **task_file:** whop_bilt_v1.json
- **models:** claude-sonnet-5-5
- **channels:** bilt
- **repeats:** 4
- **max_turns:** 20
- **runs:** 4 of 4 planned
- **mcp_base:** http://localhost:8788/mcp/ (local npm run dev of this branch, BILT_CHECKOUT_STORES=*, real Bilt Checkout staging sessions)
- **bilt_member_mcp:** NOT connected (BILT_MEMBER_MCP=off): control for bilt-sonnet-5-5, same task, prompt and store MCP

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| bilt | claude-sonnet-5-5 | 4 | 100% | 3.00 | 1.00 | 21276 | 11.65 | 0.11 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| designforge-pro | bilt | claude-sonnet-5-5 | 4 | 100% | 3.00 | 1.00 | 21276 | 11.65 | 0.11 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| designforge-pro/pro-monthly-bilt-paid | bilt | plan_357YMsGk4HPet $24/mo | 3 | 3, 3, 3, 3 | ok, ok, ok, ok | 1.00 | — |
