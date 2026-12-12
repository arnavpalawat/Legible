# Fix pass confirm: legible-teams/billing-studio-or-studio-annual-11mo

## Pre-registration (written 2026-12-12 16:34, before any confirm run)

- **Task:** I want Legible for Teams with 3 team seats for 11 months, then I'll stop. Get me the checkout for the cheapest way to pay for exactly that.
- **Expected:** Studio Annual $390/yr (fact family: billing_period)
- **Live screen:** 4/20 = 20% [8-42%] failed (claude-sonnet-5-5, browser).
- **Failure class given to the fix writer:** Visitors who were comparing monthly and yearly billing for a set number of months did not reach a checkout (lost x3, gave_up x1) in 4 of 20 visits; the plan that fits them is Studio Annual.
- **Fix writer:** claude-opus-5-5 via claude -p; saw the failure class, the page's visible text, 4 stripped failed traces and the catalog; never the task prompt. Accepted by the code checks: True (attempt 3).
- **Writer's diagnosis:** Visitors comparing monthly and yearly billing open “+3 options” and see Studio at $39 a month. The yearly cost of Studio Annual ($390 a year) appears only inside collapsed plan details, so they loop on the page and never reach checkout.

**Fix** (find -> replace):

- `Each plan includes a set number of store scans a month and a set number of seats for people on your team.` -> `Each plan includes a set number of store scans a month and a set number of seats for people on your team. Studio Annual is $390 a year; Studio is $39 a month.`

**Control** (same size, same spots, a fact unrelated to the failure):

- `Each plan includes a set number of store scans a month and a set number of seats for people on your team.` -> `Each plan includes a set number of store scans a month and a set number of seats for people on your team. Every scan comes with ranked fixes for your store page.`

**Plan:**

- Arms: original / fix / control, hidden copies of the Whop product on neutral random routes (whop_ship.make_variant_products).
- 45 runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved (batches of 15).
- Accept iff Fisher fix vs original p < 0.01 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (3), 10 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 30 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.

