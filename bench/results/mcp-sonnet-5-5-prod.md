# WhopBench results

- **date:** 2026-12-12 03:42
- **task_file:** whop_checkout.json
- **models:** claude-sonnet-5-5
- **channels:** mcp
- **repeats:** 2
- **max_turns:** 20
- **runs:** 22 of 22 planned
- **mcp_base:** https://legibleperi.netlify.app/mcp/

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| mcp | claude-sonnet-5-5 | 22 | 100% | 2.00 | 0.67 | 11783 | 7.42 | 0.28 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.67 | 11369 | 8.00 | 0.07 | — |
| cryptovault-signals | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.25 | 12873 | 7.04 | 0.09 | — |
| designforge-pro | mcp | claude-sonnet-5-5 | 6 | 100% | 2.00 | 0.67 | 11756 | 6.90 | 0.08 | — |
| glowup-fitness | mcp | claude-sonnet-5-5 | 4 | 100% | 2.00 | 0.58 | 10811 | 8.66 | 0.04 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/cheapest-plan | mcp | plan_HklmsWo7bM4fR $99/mo | 5 | 2, 2 | ok, ok | 0.40 | — |
| codementor-elite/four-sessions | mcp | plan_64jDLeWPKlQjk $199/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| codementor-elite/unlimited-sessions | mcp | plan_IMh233hkFgpQP $399/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| cryptovault-signals/best-under-50 | mcp | plan_zB5szlXncqNSq $49/mo | 8 | 2, 2 | ok, ok | 0.25 | — |
| cryptovault-signals/cheapest-plan | mcp | plan_9D2sS0Q3Xr6m0 $9.99/mo | 8 | 2, 2 | ok, ok | 0.25 | — |
| cryptovault-signals/delta-edge | mcp | plan_B6be2vGXdfwzz $99/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
| designforge-pro/annual-solo | mcp | plan_4j2r1JE4B2UdI $199/yr | 4 | 2, 2 | ok, ok | 0.50 | — |
| designforge-pro/free-tier | mcp | plan_vnXVefgzkHs6R Free | 3 | 2, 2 | ok, ok | 0.67 | — |
| designforge-pro/team | mcp | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 2, 2 | ok, ok | 0.67 | — |
| glowup-fitness/cheapest-program | mcp | plan_sB4o2dIUETeHb $19/mo | 4 | 2, 2 | ok, ok | 0.50 | — |
| glowup-fitness/progressive-program | mcp | plan_bR5Q7boMUp7Ob $49/mo | 3 | 2, 2 | ok, ok | 0.67 | — |
