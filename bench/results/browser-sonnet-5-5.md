# WhopBench results

- **date:** 2026-12-12 01:14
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
| browser | claude-sonnet-5-5 | 22 | 100% | 4.50 | 1.04 | 78862 | 14.25 | 1.02 | — |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| codementor-elite | browser | claude-sonnet-5-5 | 6 | 100% | 3.00 | 1.00 | 40945 | 11.73 | 0.22 | — |
| cryptovault-signals | browser | claude-sonnet-5-5 | 6 | 100% | 14.00 | 1.04 | 120434 | 23.35 | 0.32 | — |
| designforge-pro | browser | claude-sonnet-5-5 | 6 | 100% | 6.00 | 2.00 | 93280 | 15.68 | 0.37 | — |
| glowup-fitness | browser | claude-sonnet-5-5 | 4 | 100% | 3.50 | 1.17 | 51750 | 11.85 | 0.11 | — |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| codementor-elite/cheapest-plan | browser | plan_HklmsWo7bM4fR $99/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/four-sessions | browser | plan_64jDLeWPKlQjk $199/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| codementor-elite/unlimited-sessions | browser | plan_IMh233hkFgpQP $399/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| cryptovault-signals/best-under-50 | browser | plan_zB5szlXncqNSq $49/mo | 14 | 14, 17 | ok, ok | 1.11 | — |
| cryptovault-signals/cheapest-plan | browser | plan_9D2sS0Q3Xr6m0 $9.99/mo | 14 | 15, 14 | ok, ok | 1.04 | — |
| cryptovault-signals/delta-edge | browser | plan_B6be2vGXdfwzz $99/mo | 3 | 3, 4 | ok, ok | 1.17 | — |
| designforge-pro/annual-solo | browser | plan_4j2r1JE4B2UdI $199/yr | 3 | 6, 5 | ok, ok | 1.83 | — |
| designforge-pro/free-tier | browser | plan_vnXVefgzkHs6R Free | 3 | 6, 6 | ok, ok | 2.00 | — |
| designforge-pro/team | browser | plan_Ke1ZU7n8vsWwx $499/yr | 3 | 6, 6 | ok, ok | 2.00 | — |
| glowup-fitness/cheapest-program | browser | plan_sB4o2dIUETeHb $19/mo | 3 | 3, 3 | ok, ok | 1.00 | — |
| glowup-fitness/progressive-program | browser | plan_bR5Q7boMUp7Ob $49/mo | 3 | 4, 6 | ok, ok | 1.67 | — |
