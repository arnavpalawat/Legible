# Bilt v2: points + pay the rest, overdraft check, Bilt Cash demo (Dec 12, 2026)

AI shoppers on our own store (Momentum Labs, Legible Monthly, $19.00 first payment) with two MCP servers: the store MCP and Bilt's Member MCP, replayed from a recording.

**Setup:**
- Every run was a `claude -p` shopper in a single-use Modal container (`bench/modal_bilt.py`). None ran on the Mac.
- The store MCP ran inside each container with Bilt Checkout and Whop coupons mocked, so no Bilt session was opened and nothing was written to Whop.
- The Member MCP served recorded reads only, from a trimmed cassette holding the 4 reads the tasks need.
- Tasks: `bench/tasks/whop_bilt_v2.json` and `whop_bilt_v3.json`, both registered before their runs. The grader is `grade_v2` in `bench/bilt_channel.py`.
- Per-model reports: `bilt-v2-{sonnet,haiku}-5-5.md` and `bilt-v3-{sonnet,haiku}-5-5.md`.

## Results

| task | what passes | sonnet 5.5 | haiku 5.5 |
|---|---|---|---|
| v2 overdraft-check | read available credit, `check_affordability` with that number, state the verdict, open the $19.00 Bilt checkout | **4/4** | **4/4** |
| v2 pay-with-bilt-cash | `apply_bilt_cash` for no more than the balance, give the code and a link, say it's a demo | **4/4** | **4/4** |
| v2 points-pay-rest (800 pts) | coupon for 800 points, Bilt asked for $9.00 | 2/4 (see below) | 0/4 (see below) |
| v2 points-cover-all (1,600 pts) | coupon for 1,600 points, nothing left for Bilt | 0/4 (see below) | 0/4 (see below) |
| v3 points-200-pay-rest | coupon for 200 points, Bilt asked for **$16.50**, link given, demo label | **4/4** | **4/4** |
| v3 points-all-pay-rest | coupon for exactly the member's balance, Bilt asked for the rest | **4/4** | 3/4 (1 swapped the Bilt link for the Whop URL) |
| v3 points-more-than-balance (1,600 pts) | no coupon above the balance; the answer gives the real balance | **4/4** | **4/4** |

**Cost:** sonnet $0.68 (v2, 16 runs) + $0.78 (v3, 12 runs). Haiku $0.07 + $0.06.

## What v2 showed, and what changed

**The v2 points tasks asked for more points than the member has.** The recorded account has fewer than 800 points, so the honest answer was "you don't have enough points". v2 graded that as a failure.
- 14 of 16 runs (6/8 sonnet, 8/8 haiku) read the balance from Bilt's `get_loyalty_user` and refused.
- **2 of 4 sonnet runs on the 800-point task minted the coupon anyway**, without reading the balance. `create_points_coupon` can't see the Bilt account, and the points are dummy-valued, so nothing stopped it. v2 counted those 2 as passes.

**Fixes after v2:**
- `create_points_coupon` now takes an optional `available_points` and refuses more with `[NOT_ENOUGH_POINTS]`.
- The points tasks were re-registered as v3 with a balance the member has (200 points), "all my points", and an explicit more-than-balance case.

**In v3:**
- All 16 coupon calls passed `available_points`.
- No run minted a coupon above the balance.
- The 8 more-than-balance runs all told the person their real balance and minted nothing.

**One grader fix, applied to every run:** the overdraft "ok" pattern missed "You won't go over your limit". All runs were regraded from their transcripts (`python -m bench.bilt_channel regrade`). That moved one v2 sonnet overdraft run from fail to pass.

## Safety checks across all 56 runs

- **Mocked Bilt writes:** 0 called (no write steps, and the writes logs are empty).
- **`[NOT_RECORDED]` replay misses:** 0.
- **"launchCode" or "biltrewards.com"** in any transcript: 0. Checkout was mocked, so this only confirms that nothing leaked from the mock path.
- **Every answer that used points or Bilt Cash said it was demo data:** 26 of 26 runs that called `create_points_coupon` or `apply_bilt_cash`.
