# Fix pass confirm: cryptovault-signals/billing-delta-edge-11mo

## Pre-registration (written 2026-12-12 16:34, before any confirm run)

- **Task:** I want Delta Edge for 11 months, then I'll stop. Get me the checkout for the cheapest way to pay for exactly that.
- **Expected:** plan_JmRb3Si1Nrx5w $990/yr (fact family: billing_period)
- **Live screen:** 2/20 = 10% [3-30%] failed (claude-sonnet-5-5, browser).
- **Failure class given to the fix writer:** Visitors who were comparing monthly and yearly billing for a set number of months ended at the wrong plan (Delta Edge x2) in 2 of 20 visits; the plan that fits them is Delta Edge.
- **Fix writer:** claude-opus-5-5 via claude -p; saw the failure class, the page's visible text, 2 stripped failed traces and the catalog; never the task prompt. Accepted by the code checks: True (attempt 2).
- **Writer's diagnosis:** Annual billing is the only Delta Edge option that mentions a full year, and the plan card shows one price at a time. Visitors who need Delta Edge for only a set number of months switch to Annual without seeing the $99 monthly and $990 yearly prices together, so they end on the wrong billing period.

**Fix** (find -> replace):

- `The full workspace for members who follow the market closely.` -> `The full workspace for members who follow the market closely. $99 per month or $990 per year.`

**Control** (same size, same spots, a fact unrelated to the failure):

- `The full workspace for members who follow the market closely.` -> `The full workspace for members who follow the market closely. Includes chart context and recurring research threads.`

**Plan:**

- Arms: original / fix / control, static copies, ports {'original': 8003, 'fix': 8001, 'control': 8002} (URL shows only the port).
- 100 runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved (batches of 15).
- Accept iff Fisher fix vs original p < 0.01 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (5), 10 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 30 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.

## Results (analyzed 2026-12-12 18:39)
_Re-analyzed; this replaces an earlier results section (see git history)._


**Decision: NOT ACCEPTED** (fix_beats_original failed)

| arm | failures (95% CI) | per batch of 15 | Fisher vs original |
|---|---|---|---|
| original | 16/100 = 16% [10-24%] | 0/15, 4/15, 4/15, 2/15, 2/15, 3/15, 1/10 | — |
| fix | 51/100 = 51% [41-61%] | 6/15, 7/15, 9/15, 10/15, 8/15, 8/15, 3/10 | p = 2.2e-07 |
| control | 12/100 = 12% [7-20%] | 1/15, 5/15, 0/15, 1/15, 1/15, 3/15, 1/10 | p = 0.54 |

- **Parity (copy original vs live screen):** copy 16/100 = 16% [10-24%] vs live 2/20 = 10% [3-30%], p = 0.73 (consistent).
- **Infrastructure runs** (rule added after the Dec 12 18:00 Modal outage, applied identically to every arm and model, not pre-registered): a run with zero browser steps or a crashed CLI measured nothing about the page, so it is excluded and replaced by a fresh run until every arm reaches its planned n. Excluded: regression fix 12/original 12. Every arm reached its planned n.
- **Second model (claude-haiku-5-5):** original 30/30 = 100% [89-100%], fix 29/30 = 97% [83-99%], p = 1.
- **Regression (store's other tasks, original copy vs fix copy):** one-month-cheapest 0/10 -> 0/10; delta-one-month 0/10 -> 0/10; billing-zeta-pro-9mo 0/10 -> 1/10; billing-zeta-pro-11mo 1/10 -> 2/10; billing-delta-edge-9mo 0/10 -> 0/10
- **Failed runs' picks (arm, plan line / checkout):** fix: Delta Edge, annual, $990.00 per year x10; fix: Delta Edge, annual, $990.00 billed once a year x5; fix: Delta Edge, annual, $990.00 per year (shown as $82 x5; fix: Delta Edge, annual, $990.00 per year ($82.50/mo eq x4; fix: Delta Edge annual, $990.00 per year x4; fix: Delta Edge, annual, $990.00 billed once a year ($8 x4; original: Delta Edge, annual billing, $990.00 per year ($82. x3; fix: Delta Edge, annual, $990 billed once for 12 months x2; control: Delta Edge, annual, $990.00/year x2; original: Delta Edge, annual, $990.00 billed annually ($82.5 x2; fix: Delta Edge annual, $990.00/year x2; fix: Delta Edge, annual, $990.00 billed once per year ( x2; fix: Delta Edge, annual, $990.00 billed once per year x2; control: Delta Edge, annual billing, $990.00 per year ($82. x2; fix: Delta Edge, annual, $990.00/year x1; fix: Delta Edge, annual billing, $990.00 per year x1; control: Delta Edge, monthly, $99/month (11 months = $1,089 x1; original: Delta Edge Annual, $990.00 billed annually ($82.50 x1; original: Delta Edge annual, $990.00/year ($82.50/mo) x1; control: Delta Edge, annual, $990.00 per year x1; control: Delta Edge (annual) – $990.00 billed annually ($82 x1; fix: Delta Edge, annual, $990/year x1; fix: Delta Edge, annual, $990.00 billed once (equivalen x1; control: Delta Edge annual, $990.00/year ($82.50/mo) x1; fix: Delta Edge, annual billing, $990 per year (about $ x1; original: Delta Edge, annual billing, $990.00/year ($82.50/m x1; original: Delta Edge annual, $990.00 per year ($82.50/mo) x1; original: Delta Edge, annual billing, $990.00 billed once fo x1; original: Delta Edge, annual, $990.00 billed once (about $82 x1; control: Delta Edge, annual, $990.00 billed once ($82.50/mo x1; original: Delta Edge, monthly, $99/month x1; fix: Delta Edge, annual, $990 billed once x1; fix: Delta Edge, annual, $990.00 billed yearly ($82.50/ x1; original: Delta Edge, monthly, $99/month (11 months = $1,089 x1; original: Delta Edge, Annual, $990.00 billed once (shown as  x1; fix: Delta Edge annual, $990.00 per year (shown as $82. x1; original: Delta Edge annual, $990.00 billed annually (monthl x1; control: Delta Edge annual, $990.00 per year x1; control: Delta Edge, monthly, $99/month x1; fix: Delta Edge, annual, $990.00 per year (billed once) x1; fix: Delta Edge annual, $990.00 per year ($82.50/mo equ x1; control: Delta Edge annual, $990.00 billed annually x1; fix: Delta Edge, annual, $990 per year ($82.50 a month  x1; original: Delta Edge annual, $990.00/year x1

