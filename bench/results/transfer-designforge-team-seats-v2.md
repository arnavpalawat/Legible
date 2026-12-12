# WhopBench results

- **note 1:** Claude transfer check: claude-sonnet-5-5, browser channel, same task on three static copies of the live DesignForge Pro page (original / fix / matched control), served inside the Modal browser container at http://127.0.0.1:800x/ (the URL does not name the variant). Three interleaved batches of 15 per variant (n=45). Wrong-plan counts per batch, original / fix / control: batch 1 8/15, 0/15, 5/15; batch 2 7/15, 0/15, 6/15; batch 3 4/15, 0/15, 4/15. Batch 1 was the pre-registered n; batches 2-3 were added because control vs original was inconclusive. Batch 3 ran after a static-server fix (the copies had answered the page's analytics beacon POST with 501, an extra console error the live page lacks); batches 1-2 had that error equally in all three variants. On the live page the same task was wrong in 15/15 runs (5 in bench v2 + 10 extra), so the static copies are less error-prone than the live page; the comparison that matters is between the three copies.
- **note 2:** Fisher exact (two-sided), n=45 each: fix 0/45 vs original 19/45 p=3.4e-7; control 15/45 vs original 19/45 p=0.51.
- **sources:** test_output/bench/transfer-v2/runs.jsonl (45 runs); test_output/bench/transfer-v2-b2/runs.jsonl (45 runs); test_output/bench/transfer-v3/runs.jsonl (45 runs)
- **task_file:** whop_transfer_v2.json
- **friction basis:** shortest turns each run was graded with at run time (recorded in its runs.jsonl row)
- **shortest turns used:** browser: designforge-pro/team-seats-year~control 5, designforge-pro/team-seats-year~fix 5, designforge-pro/team-seats-year~original 5

Success first: a run counts only if it ends at the checkout for the expected plan. Friction = turns / shortest-path turns, over successful runs only (1.00 = frictionless). Tokens = input (incl. cache) + output, mean per run that reached an agent. Agents never pay.

## Overall (channel x model)

| channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|
| browser | claude-sonnet-5-5 | 135 | 75% | 4 | 0.80 | 46915 | 12.13 | 3.16 | wrong_plan 34 |

## By store

| store | channel | model | runs | success | median turns | friction | tokens | seconds | cost $ | failures |
|---|---|---|---|---|---|---|---|---|---|---|
| designforge-pro | browser | claude-sonnet-5-5 | 135 | 75% | 4 | 0.80 | 46915 | 12.13 | 3.16 | wrong_plan 34 |

## By task

| task | channel | expected | shortest | turns | outcomes | friction | first wrong step |
|---|---|---|---|---|---|---|---|
| designforge-pro/team-seats-year~control | browser | plan_4j2r1JE4B2UdI $199/yr | 5 | 4, 4, 5, 5, 4, 4, 5, 5, 5, 4, 4, 7, 5, 5, 5, 4, 5, 4, 4, 5, 5, 4, 5, 4, 5, 4, 5, 5, 5, 3, 5, 5, 4, 5, 5, 4, 5, 5, 5, 4, 5, 3, 5, 5, 5 | wrong_plan, wrong_plan, ok, ok, ok, wrong_plan, ok, ok, ok, wrong_plan, wrong_plan, ok, ok, ok, ok, wrong_plan, ok, ok, wrong_plan, ok, ok, ok, ok, wrong_plan, ok, wrong_plan, wrong_plan, ok, ok, wrong_plan, ok, ok, ok, ok, ok, wrong_plan, ok, wrong_plan, ok, wrong_plan, ok, wrong_plan, ok, ok, ok | 1.00 | #3 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #4 browser_click; #3 browser_navigate |
| designforge-pro/team-seats-year~fix | browser | plan_4j2r1JE4B2UdI $199/yr | 5 | 3, 2, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 2, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3 | ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok, ok | 0.60 | — |
| designforge-pro/team-seats-year~original | browser | plan_4j2r1JE4B2UdI $199/yr | 5 | 5, 5, 4, 4, 3, 4, 4, 4, 4, 5, 3, 4, 6, 3, 3, 4, 3, 3, 5, 5, 5, 4, 5, 3, 5, 3, 4, 3, 5, 4, 3, 4, 5, 5, 5, 5, 5, 5, 4, 5, 4, 4, 5, 3, 7 | wrong_plan, ok, wrong_plan, wrong_plan, wrong_plan, ok, ok, wrong_plan, ok, ok, wrong_plan, ok, ok, wrong_plan, wrong_plan, ok, wrong_plan, wrong_plan, ok, wrong_plan, ok, ok, ok, wrong_plan, ok, wrong_plan, wrong_plan, wrong_plan, ok, ok, wrong_plan, ok, ok, ok, ok, ok, ok, ok, ok, ok, wrong_plan, wrong_plan, ok, wrong_plan, ok | 1.00 | #4 browser_click; #3 browser_click; #3 browser_click; #3 browser_click; #4 browser_click; #3 browser_click; #3 browser_click; #3 browser_click |
