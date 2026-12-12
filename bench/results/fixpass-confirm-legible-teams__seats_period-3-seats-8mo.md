# Fix pass confirm: legible-teams/seats_period-3-seats-8mo

## Pre-registration (written 2026-12-12 16:34, before any confirm run)

- **Task:** My team of 3 needs Legible for Teams for 8 months. Get me the checkout for the plan that covers all 3 of us at the lowest total cost.
- **Expected:** Studio $39/mo (fact family: seats)
- **Live screen:** 3/20 = 15% [5-36%] failed (claude-sonnet-5-5, browser).
- **Failure class given to the fix writer:** Visitors who needed a plan that covers a certain number of team seats did not reach a checkout (gave_up x2, lost x1) in 3 of 20 visits; the plan that fits them is Studio.
- **Fix writer:** claude-opus-5-5 via claude -p; saw the failure class, the page's visible text, 3 stripped failed traces and the catalog; never the task prompt. Accepted by the code checks: True (attempt 2).
- **Writer's diagnosis:** Visitors who need a set number of team seats open the options list but only see plan names and prices; seat counts sit inside collapsed plan details, so they cannot confirm that Studio covers their team and give up.

**Fix** (find -> replace):

- `Each plan includes a set number of store scans a month and a set number of seats for people on your team.` -> `Each plan includes a set number of store scans a month and a set number of seats for people on your team. Team seats: Studio 3, Studio Annual 3, Team 10.`

**Control** (same size, same spots, a fact unrelated to the failure):

- `Each plan includes a set number of store scans a month and a set number of seats for people on your team.` -> `Each plan includes a set number of store scans a month and a set number of seats for people on your team. Every scan comes with a ranked list of fixes.`

**Plan:**

- Arms: original / fix / control, hidden copies of the Whop product on neutral random routes (whop_ship.make_variant_products).
- 100 runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved (batches of 15).
- Accept iff Fisher fix vs original p < 0.01 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (3), 10 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 30 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.

## Results (analyzed 2026-12-12 18:41)
_Re-analyzed; this replaces an earlier results section (see git history)._


**Decision: INCOMPLETE — not counted.** 11 arm(s) short of the planned n (listed below); the numbers in this section are partial and support no conclusion.

| arm | failures (95% CI) | per batch of 15 | Fisher vs original |
|---|---|---|---|
| original | 0/0 |  | — |
| fix | 0/0 |  | p = 1 |
| control | 0/0 |  | p = 1 |

- **Parity (copy original vs live screen):** copy 0/0 vs live 3/20 = 15% [5-36%], p = 1 (consistent).
- **Infrastructure runs** (rule added after the Dec 12 18:00 Modal outage, applied identically to every arm and model, not pre-registered): a run with zero browser steps or a crashed CLI measured nothing about the page, so it is excluded and replaced by a fresh run until every arm reaches its planned n. Excluded: none. **Arms short of planned n: main original: 0/100; main fix: 0/100; main control: 0/100; regression legible-teams/seats_period-3-seats-12mo original: 0/10; regression legible-teams/seats_period-3-seats-12mo fix: 0/10; regression legible-teams/billing-studio-or-studio-annual-9mo original: 0/10; regression legible-teams/billing-studio-or-studio-annual-9mo fix: 0/10; regression legible-teams/billing-studio-or-studio-annual-11mo original: 0/10; regression legible-teams/billing-studio-or-studio-annual-11mo fix: 0/10; model2 original: 0/30; model2 fix: 0/30 — the confirm does not count.**
- **Second model (claude-haiku-5-5):** original 0/0, fix 0/0, p = 1.
- **Regression (store's other tasks, original copy vs fix copy):** none run
- **Failed runs' picks (arm, plan line / checkout):** none

