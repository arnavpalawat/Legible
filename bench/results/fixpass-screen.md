# Fix pass, step 2: screen on the live pages

- **date:** 2026-12-12 16:21
- **model:** claude-sonnet-5-5
- **channel:** browser (live pages)
- **repeats per task:** 20
- **max turns:** 30
- **task file:** fixpass_v1.json
- **runs:** 400
- **source:** test_output/fixpass/screen/runs.jsonl (gitignored)

Failure = the run did not end at the checkout for the expected plan (wrong plan, gave up, lost at the turn cap, tool error). 95% Wilson intervals. Kept for a fix if failure rate >= 10%. AI shoppers only; agents never pay.

| task | family | source | expected | failures | 95% CI | classes | wrong picks | median turns | kept |
|---|---|---|---|---|---|---|---|---|---|
| designforge-pro/team-seats-year | seats | v2 | plan_4j2r1JE4B2UdI $199/yr | 18/20 | 70-97% | wrong_plan 18 | Team, $499/year (billed once a year, includes 10 team seats) x1; Team, $499/year x12; Team — $499/year (10 team seats included) x1; Team – $499/year x2; Team, $499/year (billed once a year) x1; Team – $499/year (10 team seats included) x1 | 4 | **yes** |
| designforge-pro/seats_period-3-seats-8mo | seats | generated | plan_357YMsGk4HPet $24/mo | 5/20 | 11-47% | wrong_plan 5 | Team, $499/year (billed once upfront) x2; Team, $499/year (10 seats) x1; Team – $499/year (billed once upfront, 10 seats) x1; Team – $499/year x1 | 7 | **yes** |
| legible-teams/seats_period-3-seats-12mo | seats | generated | Studio Annual $390/yr | 4/20 | 8-42% | gave_up 2, lost 2 | — | 22 | **yes** |
| legible-teams/billing-studio-or-studio-annual-11mo | billing_period | generated | Studio Annual $390/yr | 4/20 | 8-42% | lost 3, gave_up 1 | — | 31 | **yes** |
| legible-teams/seats_period-3-seats-8mo | seats | generated | Studio $39/mo | 3/20 | 5-36% | gave_up 2, lost 1 | — | 32 | **yes** |
| cryptovault-signals/billing-delta-edge-11mo | billing_period | generated | plan_JmRb3Si1Nrx5w $990/yr | 2/20 | 3-30% | wrong_plan (hedged) 2 | Delta Edge, annual: $990.00 billed once (shown as $82.50/mo) x1; Delta Edge, annual, $990.00 billed once a year (shown as $82 x1 | 4 | **yes** |
| glowup-fitness/beginner-cheapest | feature | v2 | plan_sB4o2dIUETeHb $19/mo | 0/20 | 0-16% | — | — | 3 | no |
| glowup-fitness/strength-and-endurance | feature | v2 | plan_bR5Q7boMUp7Ob $49/mo | 0/20 | 0-16% | — | — | 3 | no |
| codementor-elite/one-on-one-review | feature | v2 | plan_64jDLeWPKlQjk $199/mo | 0/20 | 0-16% | — | — | 3 | no |
| cryptovault-signals/one-month-cheapest | price | v2 | plan_9D2sS0Q3Xr6m0 $9.99/mo | 0/20 | 0-16% | — | — | 2 | no |
| cryptovault-signals/delta-one-month | billing_period | v2 | plan_B6be2vGXdfwzz $99/mo | 0/20 | 0-16% | — | — | 2 | no |
| designforge-pro/team-seats-upfront | seats | v2 | plan_357YMsGk4HPet $24/mo | 0/20 | 0-16% | — | — | 5 | no |
| glowup-fitness/feature_period-monthly-routine-updates-1mo | feature | generated | plan_bR5Q7boMUp7Ob $49/mo | 0/20 | 0-16% | — | — | 4 | no |
| cryptovault-signals/billing-zeta-pro-9mo | billing_period | generated | plan_9D2sS0Q3Xr6m0 $9.99/mo | 0/20 | 0-16% | — | — | 4 | no |
| cryptovault-signals/billing-zeta-pro-11mo | billing_period | generated | plan_zOWpaJJnfty0t $99.9/yr | 0/20 | 0-16% | — | — | 4 | no |
| cryptovault-signals/billing-delta-edge-9mo | billing_period | generated | plan_B6be2vGXdfwzz $99/mo | 0/20 | 0-16% | — | — | 4 | no |
| designforge-pro/feature_period-commercial-use-license-1mo | license | generated | plan_357YMsGk4HPet $24/mo | 0/20 | 0-16% | — | — | 3 | no |
| designforge-pro/seats_period-10-seats-12mo | seats | generated | plan_Ke1ZU7n8vsWwx $499/yr | 0/20 | 0-16% | — | — | 5 | no |
| designforge-pro/feature_period-commercial-use-license-12mo | license | generated | plan_4j2r1JE4B2UdI $199/yr | 0/20 | 0-16% | — | — | 3 | no |
| legible-teams/billing-studio-or-studio-annual-9mo | billing_period | generated | Studio $39/mo | 0/20 | 0-16% | — | — | 30 | no |

Kept (6): designforge-pro/team-seats-year, cryptovault-signals/billing-delta-edge-11mo, designforge-pro/seats_period-3-seats-8mo, legible-teams/seats_period-3-seats-12mo, legible-teams/seats_period-3-seats-8mo, legible-teams/billing-studio-or-studio-annual-11mo
