# WhopBench results

- **date:** 2026-12-12 01:16
- **task_file:** whop_checkout.json
- **models:** claude-sonnet-5-5
- **channels:** browser
- **repeats:** 2
- **max_turns:** 20
- **runs:** 22 of 22 planned

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| browser | claude-sonnet-5-5 | 22 | 100% | 3.50 | 1.00 | 72146 | 15.91 | 0.83 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | browser | claude-sonnet-5-5 | 6 | 100% | 3.00 | 1.00 | 38962 | 14.17 | 0.12 | — |
| cryptovault-signals | browser | claude-sonnet-5-5 | 6 | 100% | 18.00 | 0.90 | 123935 | 31.08 | 0.33 | — |
| designforge-pro | browser | claude-sonnet-5-5 | 6 | 100% | 5.00 | 1.67 | 73907 | 17.09 | 0.30 | — |
| glowup-fitness | browser | claude-sonnet-5-5 | 4 | 100% | 3.00 | 1.00 | 41599 | 14.19 | 0.07 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/cheapest-plan | browser | plan_HklmsWo7bM4fR $99/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/four-sessions | browser | plan_64jDLeWPKlQjk $199/mo | 3 | 2, 3 | ok, ok | 0.83 | — |
| codementor-elite/unlimited-sessions | browser | plan_IMh233hkFgpQP $399/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| cryptovault-signals/best-under-50 | browser | plan_zB5szlXncqNSq $49/mo | 20 | 19, 18 | ok, ok | 0.93 | — |
| cryptovault-signals/cheapest-plan | browser | plan_9D2sS0Q3Xr6m0 $9.99/mo | 20 | 19, 18 | ok, ok | 0.93 | — |
| cryptovault-signals/delta-edge | browser | plan_B6be2vGXdfwzz $99/mo | 5 | 3, 3 | ok, ok | 0.60 | — |
| designforge-pro/annual-solo | browser | plan_4j2r1JE4B2UdI $199/yr | 3 | 5, 5 | ok, ok | 1.67 | — |
| designforge-pro/free-tier | browser | plan_vnXVefgzkHs6R Free | 3 | 5, 6 | ok, ok | 1.83 | — |
| designforge-pro/team | browser | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 4, 6 | ok, ok | 1.67 | — |
| glowup-fitness/cheapest-program | browser | plan_sB4o2dIUETeHb $19/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| glowup-fitness/progressive-program | browser | plan_bR5Q7boMUp7Ob $49/mo | 3 | 3, 4 | ok, ok | 1.17 | — |
