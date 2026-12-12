# Fix pass confirm: legible-teams/seats_period-3-seats-12mo

## Pre-registration (written 2026-12-12 16:34, before any confirm run)

- **Task:** My team of 3 needs Legible for Teams for a full year. Get me the checkout for the plan that covers all 3 of us at the lowest total cost.
- **Expected:** Studio Annual $390/yr (fact family: seats)
- **Live screen:** 4/20 = 20% [8-42%] failed (claude-sonnet-5-5, browser).
- **Failure class given to the fix writer:** Visitors who needed a plan that covers a certain number of team seats did not reach a checkout (gave_up x2, lost x2) in 4 of 20 visits; the plan that fits them is Studio Annual.
- **Fix writer:** claude-opus-5-5 via claude -p; saw the failure class, the page's visible text, 4 stripped failed traces and the catalog; never the task prompt. Accepted by the code checks: True (attempt 2).
- **Writer's diagnosis:** Visitors needing several team seats open the +3 options list, but the seat counts sit only in collapsed plan details. They cannot confirm which plan includes enough seats, so they bounce between Studio and Studio Annual and give up.

**Fix** (find -> replace):

- `Each plan includes a set number of store scans a month and a set number of seats for people on your team.` -> `Each plan includes a set number of store scans a month and a set number of seats for people on your team. Solo: no team seats; Studio and Studio Annual: 3; Team: 10.`

**Control** (same size, same spots, a fact unrelated to the failure):

- `Each plan includes a set number of store scans a month and a set number of seats for people on your team.` -> `Each plan includes a set number of store scans a month and a set number of seats for people on your team. Every scan includes ranked page fixes for predicted human attention.`

**Plan:**

- Arms: original / fix / control, hidden copies of the Whop product on neutral random routes (whop_ship.make_variant_products).
- 45 runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved (batches of 15).
- Accept iff Fisher fix vs original p < 0.01 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (3), 10 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 30 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.

## Results (analyzed 2026-12-12 18:32)
_Re-analyzed; this replaces an earlier results section (see git history)._


**Decision: NOT ACCEPTED** (fix_beats_original failed)

| arm | failures (95% CI) | per batch of 15 | Fisher vs original |
|---|---|---|---|
| original | 5/45 = 11% [5-23%] | 2/15, 1/15, 2/15 | — |
| fix | 0/45 = 0% [0-8%] | 0/15, 0/15, 0/15 | p = 0.056 |
| control | 9/45 = 20% [11-34%] | 2/15, 2/15, 5/15 | p = 0.38 |

- **Parity (copy original vs live screen):** copy 5/45 = 11% [5-23%] vs live 4/20 = 20% [8-42%], p = 0.44 (consistent).
- **Infrastructure runs** (rule added after the Dec 12 18:00 Modal outage, applied identically to every arm and model, not pre-registered): a run with zero browser steps or a crashed CLI measured nothing about the page, so it is excluded and replaced by a fresh run until every arm reaches its planned n. Excluded: none. Every arm reached its planned n.
- **Second model (claude-haiku-5-5):** original 16/30 = 53% [36-70%], fix 1/30 = 3% [1-17%], p = 2.3e-05.
- **Regression (store's other tasks, original copy vs fix copy):** billing-studio-or-studio-annual-9mo 0/10 -> 0/10; seats_period-3-seats-8mo 3/10 -> 0/10; billing-studio-or-studio-annual-11mo 0/10 -> 0/10
- **Failed runs' picks (arm, plan line / checkout):** control: Studio Annual, $390.00 per year (3 team seats, 30  x4; original: Studio Annual, $390.00 / year (3 team seats, 30 sc x2; original: Legible for Teams, Studio Annual, $390/year (3 tea x1; control: none chosen. Seat counts weren't shown, so I could x1; original: Studio Annual, $390/year (3 team seats) x1; control: Studio Annual, $390/year (3 team seats, 30 scans/m x1; control: Studio Annual, $390.00 / year (3 team seats, 30 sc x1; original: Studio Annual, $390.00 per year (3 team seats) x1; control: none chosen; seat counts per plan aren't shown on  x1; control: https://whop.com/momentum-labs-57cd/lt-e0d71ef8/ x1

