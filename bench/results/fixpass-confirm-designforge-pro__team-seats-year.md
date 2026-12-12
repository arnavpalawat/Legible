# Fix pass confirm: designforge-pro/team-seats-year

## Pre-registration (written 2026-12-12 16:25, before any confirm run)

- **Task:** My team of three needs DesignForge Pro with team seats for a full year. Get me the checkout for the plan that covers that at the lowest total cost.
- **Expected:** plan_4j2r1JE4B2UdI $199/yr (fact family: seats)
- **Live screen:** 18/20 = 90% [70-97%] failed (claude-sonnet-5-5, browser).
- **Failure class given to the fix writer:** Visitors who needed a plan that covers a certain number of team seats ended at the wrong plan (Team x18) in 18 of 20 visits; the plan that fits them is Pro Annual.
- **Fix writer:** claude-opus-5-5 via claude -p; saw the failure class, the page's visible text, 6 stripped failed traces and the catalog; never the task prompt. Accepted by the code checks: True (attempt 1).
- **Writer's diagnosis:** Seat counts are not on the plan cards; they appear only behind ‘See all features’. Visitors needing a small team assumed only the Team plan includes seats and ended at Team. Pro Annual already includes 3 team seats.

**Fix** (find -> replace):

- `The full asset library with a commercial-use license, paid yearly.` -> `The full asset library with a commercial-use license, paid yearly. Includes 3 team seats.`
- `Everything in Pro, plus a shared workspace for your team.` -> `Everything in Pro, plus a shared workspace for your team. Includes 10 team seats.`

**Control** (same size, same spots, a fact unrelated to the failure):

- `The full asset library with a commercial-use license, paid yearly.` -> `The full asset library with a commercial-use license, paid yearly. Figma, SVG and PNG files.`
- `Everything in Pro, plus a shared workspace for your team.` -> `Everything in Pro, plus a shared workspace for your team. Monthly asset updates.`

**Plan:**

- Arms: original / fix / control, static copies, ports {'original': 8001, 'fix': 8002, 'control': 8003} (URL shows only the port).
- 45 runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved (batches of 15).
- Accept iff Fisher fix vs original p < 0.01 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (5), 10 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 30 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.

