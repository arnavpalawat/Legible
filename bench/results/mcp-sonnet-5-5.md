# WhopBench results

- **date:** 2026-12-12 01:11
- **task_file:** whop_checkout.json
- **models:** claude-sonnet-5-5
- **channels:** mcp
- **repeats:** 2
- **max_turns:** 20
- **runs:** 22 of 22 planned

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| mcp | claude-sonnet-5-5 | 22 | 100% | 5.00 | 1.33 | 16140 | 9.82 | 0.38 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | mcp | claude-sonnet-5-5 | 6 | 100% | 5.00 | 1.67 | 16627 | 9.73 | 0.10 | — |
| cryptovault-signals | mcp | claude-sonnet-5-5 | 6 | 100% | 9.50 | 1.25 | 18968 | 10.92 | 0.13 | — |
| designforge-pro | mcp | claude-sonnet-5-5 | 6 | 100% | 4.00 | 1.29 | 13190 | 8.98 | 0.08 | — |
| glowup-fitness | mcp | claude-sonnet-5-5 | 4 | 100% | 6.00 | 1.79 | 15596 | 10.33 | 0.07 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/cheapest-plan | mcp | plan_HklmsWo7bM4fR $99/mo | 5 | 6, 7 | ok, ok | 1.30 | #1 search_products; #1 search_products |
| codementor-elite/four-sessions | mcp | plan_64jDLeWPKlQjk $199/mo | 3 | 5, 5 | ok, ok | 1.67 | #1 search_products; #1 search_products |
| codementor-elite/unlimited-sessions | mcp | plan_IMh233hkFgpQP $399/mo | 3 | 5, 5 | ok, ok | 1.67 | #1 search_products; #1 search_products |
| cryptovault-signals/best-under-50 | mcp | plan_zB5szlXncqNSq $49/mo | 8 | 10, 10 | ok, ok | 1.25 | #1 search_products; #1 search_products |
| cryptovault-signals/cheapest-plan | mcp | plan_9D2sS0Q3Xr6m0 $9.99/mo | 8 | 9, 10 | ok, ok | 1.19 | #1 search_products; #1 search_products |
| cryptovault-signals/delta-edge | mcp | plan_B6be2vGXdfwzz $99/mo | 3 | 4, 4 | ok, ok | 1.33 | #1 search_products; #1 search_products |
| designforge-pro/annual-solo | mcp | plan_4j2r1JE4B2UdI $199/yr | 4 | 5, 6 | ok, ok | 1.38 | #1 get_policies; #1 search_products |
| designforge-pro/free-tier | mcp | plan_vnXVefgzkHs6R Free | 3 | 3, 3 | ok, ok | 1.00 | — |
| designforge-pro/team | mcp | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 4, 4 | ok, ok | 1.33 | #1 get_policies; #1 get_policies |
| glowup-fitness/cheapest-program | mcp | plan_sB4o2dIUETeHb $19/mo | 4 | 5, 5 | ok, ok | 1.25 | #1 get_policies; #1 get_policies |
| glowup-fitness/progressive-program | mcp | plan_bR5Q7boMUp7Ob $49/mo | 3 | 7, 7 | ok, ok | 2.33 | #1 get_policies; #1 get_policies |
