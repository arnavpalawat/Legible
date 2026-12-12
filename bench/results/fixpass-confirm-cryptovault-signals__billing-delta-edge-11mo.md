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

