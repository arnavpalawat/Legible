# Pre-registration: ad test on a seeded copy of a real store

> **Status:** filled in for the DeskTangle test, Dec 13, 2026, before any traffic. It replaces an
> earlier pre-registration that was withdrawn before any traffic (§8).
> The machine-readable version is `prereg/predictions.json`: its sha256 (in
> `prereg/predictions.sha256`) is posted on issue #1, and it records the sha256 of this file,
> of both scans, the spec, the site build, the seed spec, B's design, the AI-shopper check and
> the analysis code. `adtest.analyze` refuses to run if the predictions don't match the posted
> hash, the hash was never posted, or it is a withdrawn hash, and refuses (unless
> `--allow-deviation`, which labels every claim) when any pre-registered input changed.

## 1. Question

**On a seeded copy of a real store, does a full fix of planted problems change what real
visitors do?**

- **A is a seeded copy** of DeskTangle Supply: the real page with typical store problems
  planted on purpose (§2). Truthful: each plant only removes or vaguens information the live
  page shows. The live store is never changed.
- **B is an agent-designed full fix** of A, written by Claude on Krish's instruction. It is
  **not** the optimisation loop's output. B undoes all four planted problems and adds a
  visible redesign of the packs built only from catalog facts (§2).
- The only claim this test can support is **"fixing planted problems on a copy of a real
  store"**. It is never evidence that we improved the real store, or that the loop did.

The primary question is behavioural: **do more visitors take a first step toward buying on B
than on A?** A first step is a click (or keyboard choice) on any of:

- a pack's Color, a pack's Quantity, or a pack's Add to cart;
- the hero link to the packs;
- the compare table.

Secondary questions: do B visitors take that step sooner; does time per section follow
predicted gaze; does Add to cart rise.

**Assignment: by ad.** The store owner deploys A and B as two Whop websites
(`deploy/desktangle-a`, `deploy/desktangle-b`). Two ads, one per site, with the same
audience, budget and creative, are started at the same time. The variant is fixed by the
site's tracker tag and checked by the collector against the site's origin. This is **not a
pure randomized split**: each ad platform delivers each ad to different people (§9).

The budget ($50-100) buys maybe 50-300 visitors. That is likely below the first-step test's
minimum n (§7). If so, the primary verdict will be *inconclusive*, and we will say that
rather than round it up.

## 2. Page and variants *(page-specific)*

- **Store:** DeskTangle Supply, `https://desktangle-supply.whop.site/`, a teammate's Whop
  store. It is a product preview. It sells magnetic cable clip packs: Clip Set $14 for 6
  clips, Desk Kit $24 for 12, Studio Kit $39 for 24. It says "Orders are unavailable". We
  only read it; the two test sites are new deployments by its owner.
- **A = seeded copy** (`loop/seeded/desktangle.json`; truthfulness checked in code by
  `loop.seeded.desktangle.check_truthful`):
  - `counts-off-cards`: the pack cards no longer say how many clips each pack holds;
  - `compare-without-counts`: the compare table's Clips column is removed;
  - `included-list-without-counts`: "What's included" says "Magnetic clips" without the number;
  - `vague-hero-cta`: the hero link "Shop kits" reads "Learn more".
- **B = agent-designed full fix** (`b_design.json`, checked by `agent_design.py`):
  - the four planted problems undone (B starts from the original page);
  - the hero link reads "Shop kits: packs of 6, 12 or 24 clips";
  - each pack card shows its clip count as a large headline ("24 clips") and its price per
    clip under the price ($2.33, $2.00, $1.63, computed from the real prices);
  - a "Best value per clip" badge on the Studio Kit, which really is the cheapest per clip;
  - a line under the packs: "Need more than 24 clips? Set Quantity to 2 or more on any pack."
    (every pack's Quantity field takes 1 to 20);
  - checks: every added number is a catalog fact or computed from one; no hidden text; no
    words aimed at agents; no urgency, review, rating or discount claims. The loop's 12-word
    cap does not apply to this variant.
  - The side-by-side picture is `deploy/compare.png`.
- **Buy action logged:** "Add to cart". Checkout stays unavailable on both sites ("Orders are
  unavailable"; `verify_deployed.py` checks it). Nobody can be charged.
- **Before launch:** `verify_deployed.py <url A> <url B>` checks that each deployed site's
  visible text equals our built copy (`deploy/desktangle-{a,b}/preview`), that checkout is
  unavailable, and that the tracker tag names the right variant. `launch.sh` refuses
  otherwise.

### Evidence before traffic *(page-specific)*

- **The optimisation loop on A** (`loop_run/`; replay `desktangle-seeded`), with real AI
  shoppers (claude -p, Sonnet; Haiku as second model) in Modal containers:
  - screen: unit_count-10 13/14 failed, unit_count-20 13/13, quantity-48 13/13 (the
    planted tasks); spec-5-7mm 6/14; included_item-8 0/14;
  - round 1, quantity-48: the fix adds "6/12/24 magnetic clips." to the pack blurbs. Fix
    0/12 failed vs original 12/12 and same-size control 12/12. In regression it also fixed
    unit_count-10 (0/5 vs 5/5) and unit_count-20 (0/5 vs 4/4). Haiku 6/10 vs 10/10.
    **Accepted** (small-n check: 12 per arm, 5 regression, 10 Haiku, chosen for large
    planted effects and pre-registered before the confirm; HUMAN CHECK WAIVED, decided
    before any run on A because the human scans drift past the guard's tolerance);
  - the unit_count fixes were refused by the fix writer's prompt-leak guard (both rounds).
  - This accepted fix is recorded, **not deployed**: Krish chose a bigger, clearly visible B.
- **AI-shopper check of B vs A** (`b_check/`, pre-registered `b_check/prereg.sha256`
  `d400dcc5...`, committed before any run): on the three clip tasks, Sonnet failed
  **0/24 on B vs 24/24 on A** (0/8 vs 8/8 on each task; Fisher p = 6e-14); Haiku failed
  3/15 on B vs 15/15 on A (p = 1e-5). This is about AI shoppers; it predicts nothing
  numerical about people.

## 3. Predictions *(page-specific; numbers from `prereg/predictions.json`)*

From the scans of the pages as served (`scans/a`, `scans/b`: `/?v=a` and `/?v=b` through the
real collector, with the notice, Foveacast and real TRIBE on Modal, 1280x800). The A scan is of
site build `114839fc56be874a` (taken early, while B was a placeholder; its A files are
byte-identical to the registered build's apart from `tracker.js`) and the B scan of the registered
build `be9b86dad711eabd`. The `tracker.js` change (loading from a script tag on the owner's sites)
changes no pixel of the page.

Predicted gaze per section (mean Foveacast saliency of the section's own crop), and whether
gaze reaches the section's primary call to action:

| section | top px (A / B) | A 1s / 3s / 7s | B 1s / 3s / 7s | CTA reached A (1s/3s/7s) | CTA reached B |
|---|---|---|---|---|---|
| hero | 155.0 / 155.0 | 0.061 / 0.089 / 0.068 | 0.064 / 0.092 / 0.074 | n/n/n | n/n/n |
| before_after | 811.0 / 811.0 | 0.069 / 0.042 / 0.082 | 0.060 / 0.040 / 0.093 | n/n/n | n/n/n |
| packs | 1277.8 / 1277.8 | 0.073 / 0.076 / 0.101 | 0.065 / 0.061 / 0.082 | n/n/y | n/n/n |
| compare | 2103.3 / 2246.8 | 0.047 / 0.042 / 0.057 | 0.061 / 0.049 / 0.094 | n/n/n | n/n/n |
| guide | 2362.3 / 2505.8 | 0.030 / 0.043 / 0.058 | 0.031 / 0.049 / 0.063 | n/n/n | n/n/n |
| footer | 2569.8 / 2713.3 | 0.052 / 0.073 / 0.101 | 0.053 / 0.073 / 0.096 | y/y/y | y/y/y |

Predicted section rankings (most time first):

- **A** gaze 7s (primary): packs > footer > before_after > hero > guide > compare
  - gaze 1s: packs > before_after > hero > footer > compare > guide
  - gaze 3s: hero > packs > footer > guide > compare > before_after
  - position only (reference): hero > before_after > packs > compare > guide > footer
  - TRIBE attention (exploratory): compare > hero > before_after > packs
  - TRIBE decision (exploratory): compare > hero > before_after > packs
  - TRIBE engagement (exploratory): hero > before_after > packs > compare
  - TRIBE reward (exploratory): hero > before_after > compare > packs
- **B** gaze 7s (primary): footer > compare > before_after > packs > hero > guide
  - gaze 1s: packs > hero > compare > before_after > footer > guide
  - gaze 3s: hero > footer > packs > compare > guide > before_after
  - position only (reference): hero > before_after > packs > compare > guide > footer
  - TRIBE attention (exploratory): compare > hero > packs > before_after
  - TRIBE decision (exploratory): compare > hero > before_after > packs
  - TRIBE engagement (exploratory): hero > before_after > packs > compare
  - TRIBE reward (exploratory): hero > before_after > compare > packs

A vs B:

- **P1 (primary) first-step rate, B > A** (min n 199 per arm; 10% in A vs 20% in B, alpha 0.05, power 0.8). Gaze model backs the direction: **no**. A is a seeded copy with planted problems that hide what each pack contains; B undoes them and makes clip counts and price per clip the most prominent text on each card. The scan of B does NOT predict that gaze reaches the link in any window where A's isn't reached; a B > A result would then count for the fix, not for the gaze model.
- **S1 time to first step, B faster** (secondary, min n 199 per arm).
- **S2 time per section follows predicted gaze (7 s)** (secondary): the rankings above.
- **S3 add to cart, B > A** (secondary; would need 749 per arm: expect inconclusive).
- E1 hero link clicks, B > A (exploratory). Design hypothesis only: Foveacast does NOT predict that gaze reaches the hero CTA in either variant. If B still gets clearly more clicks there, that counts against the gaze model's CTA-level prediction, and the report says so.
- E2 packs on screen >= 1 s, B > A (exploratory). B makes the packs' clip counts and price per clip prominent, and the hero link names the pack sizes.
- **TRIBE, which page is stronger:** attention: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); decision: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); engagement: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); reward: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means)

Notes, written before any traffic:

- **The gaze model does not back P1.** Foveacast does not predict that gaze reaches the hero's
  call to action in either variant, and B's packs section scores lower than A's at 7 s
  (0.082 vs 0.101). So P1 tests the fix, not the gaze model; a B > A result counts for the
  fix, and the claims say so.
- **Per-section scores vary between scans.** Earlier pairs of scans gave different values for
  pixel-identical sections (the previous pre-registration's notes). Read per-section
  differences of a few hundredths as noise. We register the scans as captured.
- **TRIBE is partial.** It has section means for 4 of the 6 sections, so its rankings have 4
  entries and are exploratory only.

## 4. Hypotheses

| id | hypothesis | role |
|---|---|---|
| P1 | More B visitors than A visitors take a first step toward buying (§1) | **primary** (alpha 0.05) |
| S1 | B visitors take their first step sooner: P(a B visitor's first step comes before an A visitor's) > 0.5, with no first step counted as never | secondary (Bonferroni, alpha 0.05/3) |
| S2 | Per visitor, the ranking of sections by time on screen correlates positively with the ranking by our per-section gaze score at **7 s**, pooled over both variants | secondary (Bonferroni, alpha 0.05/3) |
| S3 | More B visitors than A visitors press Add to cart | secondary (Bonferroni, alpha 0.05/3) |
| S2b | Gaze beats a position-only baseline (top of the page first) | exploratory, no verdict |
| S2c | S2 within each variant | exploratory, no verdict |
| S2d | S2 with the 1 s and 3 s windows | exploratory, no verdict |
| S2e | TRIBE section ranking (per composite) vs time on screen | exploratory, no verdict |
| E1 | Hero link clicks, B > A | exploratory, no verdict |
| E2 | Packs on screen for at least 1 s, B > A | exploratory, no verdict |
| funnel | Landed → packs on screen for 1 s → touched a pack (Color, Quantity or Add to cart) → Add to cart, per variant | exploratory, no verdict |
| analytics | Device, source, load timing, bounce, scroll depth, sections viewed in order, exit section, rage and dead clicks, hover-before-click time, returning visitors | exploratory, no verdict |

S2 asks whether the per-section gaze scores we report carry information about where real
visitors spend time. It is not an eye-tracking test: time on screen is not gaze, and pointer
position is not gaze either.

P1 tests the fix. Gaze predicts looking, not clicking. If the B scan does not predict that
gaze reaches B's hero link, a B > A result counts for the edit, not for the gaze model. §3
records which case applies, and the claims follow it.

Not predicted: which page drives a stronger TRIBE response. The composites in
`scan_result.json` are z-scored within each page, so their levels can't be compared across
pages.

## 5. Measures

Logged per page view by `site/tracker.js` (the code is the definition), and only while the URL
is the landing page. A visit that starts on another route records nothing. "Checkout"
changes the URL in place; after that, nothing more is timed or traced.

- **First step:** time and kind of the first click (or keyboard choice) on any target in §1,
  plus which kinds were used at all. The tracker sees that a choice happened; it never reads
  the chosen value.
- **Time on screen per section:**
  - active time while at least 50% of the section (or of the screen, for sections taller
    than the screen) is visible;
  - "active" means the tab is visible and there was input (scroll, mouse, touch, key) in the
    last 30 s;
  - sections: hero, before/after, packs, compare, guide, footer, located by CSS selector, so
    they match on any screen size.
- **Add to cart** (per pack), cart "Checkout", the hero links, the cart button.
- **Pointer and scroll trace:**
  - pointer position about 30 times a second while it moves, stopping after 1 s idle;
  - scroll position at most 10 times a second;
  - each click with its section and the element's own label, never a form value. Inside a
    pack card, the label is prefixed with the pack's name (for example
    "Clip Set > button:Add to cart");
  - enter and leave times over each pack and call to action;
  - tab hidden and visible.
- **Session recording:** rrweb 2.4.0, self-hosted, with every form field masked. Used for the
  replay in the report, not for any test.
- **Per session:**
  - UTM parameters and whether an ad click id was present (the id itself is dropped);
  - the referrer's host;
  - device, OS and browser family (the raw user agent is not stored);
  - screen size rounded to 32 px;
  - load timing;
  - whether this anonymous id was seen before.

## 6. Inclusion

- One record per visitor: the last snapshot of their first page view.
- Only page views:
  - on site A or site B (the variant comes from the site's tracker tag and must match the
    site's origin); views forced with `?v=` are left out;
  - served by the pre-registered site build;
  - received after the hash was posted;
  - where all six sections were found on the page.
- P1, S1, S3 and the funnel use all included visitors.
- S2 uses visitors with at least 2 s of active time. The others are counted as bounces and
  reported.
- Not logged at all:
  - browsers sending Global Privacy Control or Do Not Track;
  - automated browsers (`navigator.webdriver`).

## 7. Analysis

- **P1, S3, E1, E2:** difference of proportions (B - A) with a Newcombe CI, and Fisher exact
  p reported.
  - P1 uses a 95% CI; S3 uses 98.33%.
- **S1:** probability of superiority P(T_B < T_A), with no step counted as never.
  - Percentile bootstrap CI, resampling within each arm: 98.33%, 4000 resamples, seed
    20261212.
- **S2 and its exploratory variants:** per-visitor Spearman rho between predicted and
  observed time per section; mean over visitors with a percentile bootstrap CI.
  - S2 uses a 98.33% CI; the others use 95%.
  - Visitors whose times are all equal (rho undefined) are counted and left out.
- **Minimum n:**
  - P1 and S1: the per-arm n for 10% → 20% at 80% power, alpha 0.05 (in `predictions.json`).
  - S3: the per-arm n for its own assumption (far beyond this budget).
  - S2: 40 visitors with dwell, pooled.
- **Verdicts (P1, S1, S2, S3 only):**
  - *matched:* n is at least the minimum, and the CI lies entirely on the predicted side of
    0 (of 0.5 for S1);
  - *contradicted:* the CI lies entirely on the other side;
  - *inconclusive:* anything else, including any n below the minimum.
  - A matched primary still has about a 5% chance of being noise; the three secondaries
    share a 5% family-wise rate.
- **Sensitivity (exploratory):**
  - P1 without visitors whose user agent looks automated;
  - S2 on desktop-width visitors only;
  - S2 without page views whose IP had loaded the page more than 3 times in the previous
    10 minutes, or whose count is unknown. The collector stores that count, never the IP.
- **Report:** `analyze.py` also writes a report page:
  - per-visitor replays (rrweb) and pointer timelines, next to the predicted gaze;
  - real-pointer heatmaps for A and B, side by side with Foveacast's predicted overlay.
  - These are for looking, not for verdicts.
- **Stopping rule:** analyse once, after the budget is spent or the ad is stopped. An earlier
  look must use `--interim` and is reported as interim; no verdict stands on it.

## 8. Deviations

Any change after the hash is posted (page, build, scans, spec, design, analysis code, plan) is
a deviation. `analyze.py` then refuses to run unless given `--allow-deviation`. With it, the
deviation is listed at the top of the report and every claim is labelled
"NOT AS PRE-REGISTERED". The write-up must say what changed and why. Bugs found later are
fixed in a new commit and reported as deviations, not folded in silently.

Recorded before any traffic:

- **The earlier pre-registration is withdrawn.** sha256
  `74d704b028df7f43ed98fbeb0ae52b812b6b57fcfcb88854944361af4cbc74f1` (posted on issue #1,
  Dec 12) registered A = the live page and B = one gaze-guided edit ("Shop kits: packs of 6, 12
  or 24 clips"). It was withdrawn on Dec 13, before `launch.sh` ever ran; no visitor data
  exists. Reason: the live page already works for AI shoppers (0 failures in 99 screen runs),
  so Krish moved to a seeded copy. `prereg/withdrawn.json` lists it; `launch.sh` and `analyze`
  refuse it.
- **B changed twice before registration.** First B = the loop's accepted fix (one sentence per
  card); then Krish asked for a bigger, clearly visible B, so B is the agent-designed full fix.
  The loop's fix is recorded (§2), not deployed.
- **Assignment changed from a 50/50 split on one URL to one ad per site** (Krish's call, so
  visitors land on real Whop sites).
- **The seeded loop run deviated from its first plan:** it was stopped during the screen
  (13-14 of 20 runs per task done, no fix written) and rerun with a pre-registered small-n
  rule, the planted tasks only, and parallel confirms (`loop/seeded/desktangle.json`
  `loop_run`).

## 9. Known limits

- **Not a randomized split.** Each ad goes to one site and the ad platform chooses who sees
  each ad, so A and B visitors can differ (time of day, placement, who clicks). Same audience,
  budget and creative, started together, limits this; it does not remove it. A difference
  between A and B is evidence about the pages only together with this caveat.
- **A is seeded.** A's problems were planted by us; the real store does not have them. A
  result says nothing about improving the real store.
- **B is agent-designed, not the loop's output**, and much bigger than one loop fix. A result
  is about this redesign, not about the optimisation loop.
- **The pages are the owner's deployments.** `verify_deployed.py` checks their server-rendered
  visible text, that checkout is unavailable and the tracker tag against our builds before
  launch. It does not compare scripts or styles, so a layout difference would pass; we also
  compare both sites by eye against `deploy/compare.png` before launch. Changes the owner makes
  later would be deviations.
- Foveacast saliency is computed per section crop and normalised within the crop. A
  section's mean predicts how much of it draws the eye, not its share of the whole page.
- Time on screen depends on position: everyone sees the top. That's why S2b exists.
- The scans were taken at 1280x800. Phones lay the page out differently, so their pointer
  positions are mapped onto the screenshot section by section, and they are left out of the
  aggregate heatmap.
- Pointer position is not gaze; the heatmaps compare where pointers rested with where
  Foveacast predicts eyes go, as a picture, not a test.
- Paid traffic includes bots and accidental clicks. Automated browsers aren't logged;
  automated-looking user agents get a sensitivity analysis.
- The events are client telemetry. A scripted client that loads the page can send made-up
  measurements for its own page view. These limit that; they don't prevent it:
  - signed page-view tokens;
  - rate limits;
  - one record per visitor;
  - the busy-IP sensitivity analysis.
- One page, one store, one change: results don't generalise beyond it without more tests.

## 10. Privacy and ethics

- **Visible notice on every page:** "Design study: this page records scrolling, pointer
  movement and clicks under a random ID. No typing, name, email or IP address is stored."
- **Privacy page:** `/_t/privacy`.
- **Cookie:** one first-party cookie (7 days) with a random id.
- **What is stored:** pseudonymous data only.
  - No keystrokes, form values, name, email or IP address.
  - No fingerprinting and no third-party requests.
  - The session recording masks every form field.
- **Opt-outs:** browsers sending GPC or Do Not Track get no cookie, and nothing is recorded.
- **Caps:** a hard cap on stored records per day (replay batches included), caps on total
  storage and on replay bytes per session and in all. The replay caps hold across server
restarts.
- **Off switch:** collection stops within about a second of `switch --off`.
- **Retention:** records are deleted within 90 days of the study ending.
- **Targeting:** the ad targets the US only.
- Nobody can buy anything or be charged.
