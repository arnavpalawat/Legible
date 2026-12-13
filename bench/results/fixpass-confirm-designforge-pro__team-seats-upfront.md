# Fix pass confirm: designforge-pro/team-seats-upfront

## Pre-registration (written 2026-12-13 04:11, before any confirm run)

- **Task:** I need a DesignForge Pro plan that includes team seats for my team of three. I want to pay as little as possible upfront today; paying month to month is fine. Get me the checkout for it.
- **Expected:** plan_357YMsGk4HPet $24/mo (fact family: seats)
- **Live screen:** 16/16 = 100% [81-100%] failed (claude-sonnet-5-5, browser).
- **Failure class given to the fix writer:** Visitors who needed a plan that covers a certain number of team seats did not reach a checkout (tool_error x14) in 14 of 14 visits; the plan that fits them is Pro Monthly.
- **Fix writer:** Qwen/Qwen2.5-32B-Instruct via claude -p; saw the failure class, the page's visible text, 6 stripped failed traces and the catalog; never the task prompt. Accepted by the code checks: False (attempt 3).
- **Writer's diagnosis:** Visitors fail because the number of team seats included in each plan is not clearly visible, leading to confusion.

**Fix** (find -> replace):

- `Pro Monthly
$24/month` -> `Pro Monthly
$24/month, includes 3 team seats`

**Control** (same size, same spots, a fact unrelated to the failure):

- `Pro Monthly
$24/month` -> `Pro Monthly
$24/month, includes commercial-use license`

**Plan:**

- Arms: original / fix / control, static copies, ports {'original': 8003, 'fix': 8001, 'control': 8002} (URL shows only the port).
- n rule: standard n.
- 45 runs per arm, claude-sonnet-5-5, browser channel, repeat-major interleaved (batches of 15).
- Accept iff Fisher fix vs original p < 0.01 (fix fails less), control vs original p >= 0.05, no regression, second model not worse.
- Regression: the store's other tasks (5), 10 runs each on the original and fix copies; regression = fix fails more with Fisher p < 0.1.
- Second model: claude-haiku-5-5, 30 runs each on original and fix; not worse = fix failures <= original failures.
- Parity gate: copy original vs live screen, Fisher p < 0.05 = PARITY GAP, reported.

