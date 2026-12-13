# Fix pass confirm: designforge-pro/seats_period-3-seats-8mo

## Pre-registration (written 2026-12-12 16:25, before any confirm run)

- **Task:** My team of 3 needs DesignForge Pro for 8 months. Get me the checkout for the plan that covers all 3 of us at the lowest total cost.
- **Expected:** plan_357YMsGk4HPet $24/mo (fact family: seats)
- **Live screen:** 5/20 = 25% [11-47%] failed (claude-sonnet-5-5, browser).
- **Failure class given to the fix writer:** Visitors who needed a plan that covers a certain number of team seats ended at the wrong plan (Team x5) in 5 of 20 visits; the plan that fits them is Pro Monthly.
- **Fix writer:** claude-opus-5-5 via claude -p; saw the failure class, the page's visible text, 5 stripped failed traces and the catalog; never the task prompt. Accepted by the code checks: True (attempt 1).
- **Writer's diagnosis:** The plan cards never show seat counts, which appear only behind "See all features." Visitors who needed team seats assumed only the Team plan covered them and ended at Team, even though Pro Monthly already includes 3 team seats.

**Fix** (find -> replace):

- `The full asset library with a commercial-use license, month to month.` -> `The full asset library with a commercial-use license, month to month. Includes 3 team seats.`
- `The full asset library with a commercial-use license, paid yearly.` -> `The full asset library with a commercial-use license, paid yearly. Includes 3 team seats.`
- `Everything in Pro, plus a shared workspace for your team.` -> `Everything in Pro, plus a shared workspace for your team. Includes 10 team seats.`

**Control** (same size, same spots, a fact unrelated to the failure):

- `The full asset library with a commercial-use license, month to month.` -> `The full asset library with a commercial-use license, month to month. Monthly asset updates.`
- `The full asset library with a commercial-use license, paid yearly.` -> `The full asset library with a commercial-use license, paid yearly. Monthly asset updates.`
- `Everything in Pro, plus a shared workspace for your team.` -> `Everything in Pro, plus a shared workspace for your team. Figma, SVG and PNG files.`

**Plan:**

- Arms: original / fix / control, static copies, ports {'original': 8001, 'fix': 8002, 'control': 8003} (URL shows only the port).
- 45 runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved (batches of 15).
- Accept iff Fisher fix vs original p < 0.01 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (5), 10 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 30 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.

## Results (analyzed 2026-12-12 18:32)
_Re-analyzed; this replaces an earlier results section (see git history)._


**Decision: ACCEPTED** (all checks pass)

| arm | failures (95% CI) | per batch of 15 | Fisher vs original |
|---|---|---|---|
| original | 8/45 = 18% [9-31%] | 3/15, 2/15, 3/15 | — |
| fix | 0/45 = 0% [0-8%] | 0/15, 0/15, 0/15 | p = 0.0056 |
| control | 9/45 = 20% [11-34%] | 3/15, 3/15, 3/15 | p = 1 |

- **Parity (copy original vs live screen):** copy 8/45 = 18% [9-31%] vs live 5/20 = 25% [11-47%], p = 0.52 (consistent).
- **Infrastructure runs** (rule added after the Dec 12 18:00 Modal outage, applied identically to every arm and model, not pre-registered): a run with zero browser steps or a crashed CLI measured nothing about the page, so it is excluded and replaced by a fresh run until every arm reaches its planned n. Excluded: none. Every arm reached its planned n.
- **Second model (claude-haiku-5-5):** original 5/30 = 17% [7-34%], fix 2/30 = 7% [2-21%], p = 0.42.
- **Regression (store's other tasks, original copy vs fix copy):** team-seats-upfront 0/10 -> 0/10; team-seats-year 4/10 -> 0/10; feature_period-commercial-use-license-1mo 0/10 -> 0/10; seats_period-10-seats-12mo 0/10 -> 0/10; feature_period-commercial-use-license-12mo 0/10 -> 1/10
- **Failed runs' picks (arm, plan line / checkout):** original: Team, $499/year x2; control: Team, $499/year (10 seats) x2; original: Team – $499/year x2; control: Team – $499/year (includes 10 seats) x1; original: Team – $499/year (billed once upfront, 10 seats) x1; control: Team, $499/year x1; original: Team – $499/year (billed once upfront, includes 10 x1; control: Team – $499/year (10 seats included) x1; control: Team – $499/year (billed once up front) x1; original: Team – $499/year (10 seats included) x1; control: Team, $499/year (billed once upfront, includes 10  x1; original: Team – $499/year (10 seats) x1; control: Team – $499/year (billed once upfront, 10 seats) x1; control: Team – $499/year (10 seats) x1

