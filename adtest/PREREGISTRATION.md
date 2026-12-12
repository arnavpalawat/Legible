# Pre-registration: ad test of one gaze-guided fix

> **Status:** filled in for the DeskTangle test, Dec 12, 2026, before any traffic.
> The machine-readable version is `prereg/predictions.json`: its sha256 (in
> `prereg/predictions.sha256`) is posted on issue #1, and it records the sha256 of this file,
> of both scans, the spec, the site build and the analysis code. `adtest.analyze` refuses to
> run if the predictions don't match the posted hash or the hash was never posted, and
> refuses (unless `--allow-deviation`, which labels every claim) when any pre-registered
> input changed.
>
> **To reuse for another page:** copy this file, replace every section marked *(page-specific)*,
> keep the rest, then run `adtest.predict` and post the hash before any traffic.

## 1. Question

Does one round of a gaze-guided fix change what real visitors do? We take the human-side
models' findings on a live page (Foveacast gaze, TRIBE), make the one change the loop's edit
rules allow that addresses the strongest finding, and send paid traffic to the page with and
without it (50/50).

The primary question is behavioural and simple: **do more visitors take a first step toward
buying on B than on A?** A first step is a click (or keyboard choice) on any of:

- a pack's Color, a pack's Quantity, or a pack's Add to cart;
- the hero link to the packs ("Shop kits");
- the compare table.

Secondary questions: do B visitors take that step sooner; does time per section follow
predicted gaze; does Add to cart rise.

What B is: **one round of a gaze-guided fix**, one text edit checked by
`loop.guardrails.check_patch`. It is not a full optimisation loop, and a result here says
nothing about what more rounds would do.

The budget ($50-100) buys maybe 50-300 visitors. That is likely below the first-step test's
minimum n (§7). If so, the primary verdict will be *inconclusive*, and we will say that
rather than round it up.

## 2. Page and variants *(page-specific)*

- **Page:** DeskTangle Supply, `https://desktangle-supply.whop.site/`, a teammate's Whop
  store. It is a product preview. It sells magnetic cable clip packs: Clip Set $14 for 6
  clips, Desk Kit $24 for 12, Studio Kit $39 for 24. It says "Orders are unavailable". We
  serve static copies; the live store is only read, never written to.
- **A (current):** the page as it is.
- **B (gaze-guided fix, round 1):** the hero's "Shop kits" link becomes **"Shop kits: packs
  of 6, 12 or 24 clips"**.
  - Same link, same target (`#packs`), same place, same style.
  - The clip counts are those of the three packs (`catalog.json`).
  - Visible text only: nothing hidden, nothing aimed at agents.
- **Buy action logged:** "Add to cart". Checkout opens the store's own page: "Checkout
  unavailable. We could not start your order. No payment was taken." Nobody can be charged.

### Why B *(page-specific)*

From the scan of the live page (`scans/live/`, Foveacast and real TRIBE, 1280x800):

- Predicted gaze does **not reach the hero's call to action** (the small "Shop kits" link)
  at 1 s, 3 s or 7 s.
- The packs' "Add to cart" is only predicted to be noticed at **7 s**
  (`foveacast.delayed_cta_discovery`, critical).
- Nothing on the first screen says what the packs are; the first price sits below it.

The loop's edit rules (`loop.guardrails.check_patch`, on main) allow only plain visible text:

- no markup or styling;
- no prices;
- at most 12 words;
- no new facts beyond the catalog.

An earlier candidate (a yellow button with "from $14") was rejected by those rules. B is the
allowed edit closest to the finding: it says on the first screen, in the link to the packs,
what the packs contain. The check's full result is stored in the build manifest
(`variants.b.loop_guardrails`: no blocking reasons, no warnings).

## 3. Predictions *(page-specific; numbers from `prereg/predictions.json`)*

From the scans of the pages as served (`scans/a`, `scans/b`: `/?v=a` and `/?v=b` through the
real collector, with the notice, Foveacast and real TRIBE on Modal, 1280x800). The scans are of
site build `e36313cedc4e38fe`. The registered build (`predictions.json`) differs from it in
only two ways, and neither changes a pixel:

- `tracker.js`: a visit that starts off the landing page records nothing;
- the store's server-render timestamps in the mirrored HTML.

Predicted gaze per section (mean Foveacast saliency of the section's own crop), and whether
gaze reaches the section's primary call to action:

| section | top px (A / B) | A 1s / 3s / 7s | B 1s / 3s / 7s | CTA reached A (1s/3s/7s) | CTA reached B |
|---|---|---|---|---|---|
| hero | 155.0 / 155.0 | 0.066 / 0.085 / 0.070 | 0.060 / 0.085 / 0.073 | n/n/n | n/n/n |
| before_after | 811.0 / 811.0 | 0.060 / 0.040 / 0.093 | 0.069 / 0.042 / 0.082 | n/n/n | n/n/n |
| packs | 1277.8 / 1277.8 | 0.079 / 0.063 / 0.087 | 0.072 / 0.076 / 0.099 | n/n/n | n/n/y |
| compare | 2103.3 / 2103.3 | 0.059 / 0.051 / 0.098 | 0.050 / 0.044 / 0.065 | n/n/n | n/n/n |
| guide | 2362.3 / 2362.3 | 0.030 / 0.048 / 0.065 | 0.030 / 0.043 / 0.058 | n/n/n | n/n/n |
| footer | 2569.8 / 2569.8 | 0.051 / 0.074 / 0.100 | 0.052 / 0.073 / 0.101 | y/y/y | y/y/y |

Predicted section rankings (most time first):

- **A** gaze 7s (primary): footer > compare > before_after > packs > hero > guide
  - gaze 1s: packs > hero > before_after > compare > footer > guide
  - gaze 3s: hero > footer > packs > compare > guide > before_after
  - position only (reference): hero > before_after > packs > compare > guide > footer
  - TRIBE attention (exploratory): compare > hero > before_after > packs
  - TRIBE decision (exploratory): compare > hero > before_after > packs
  - TRIBE engagement (exploratory): hero > before_after > packs > compare
  - TRIBE reward (exploratory): hero > before_after > compare > packs
- **B** gaze 7s (primary): footer > packs > before_after > hero > compare > guide
  - gaze 1s: packs > before_after > hero > footer > compare > guide
  - gaze 3s: hero > packs > footer > compare > guide > before_after
  - position only (reference): hero > before_after > packs > compare > guide > footer
  - TRIBE attention (exploratory): compare > hero > packs > before_after
  - TRIBE decision (exploratory): compare > hero > before_after > packs
  - TRIBE engagement (exploratory): hero > before_after > packs > compare
  - TRIBE reward (exploratory): hero > before_after > compare > packs

A vs B:

- **P1 (primary) first-step rate, B > A** (min n 199 per arm; 10% in A vs 20% in B, alpha 0.05, power 0.8). Gaze model backs the direction: **no**. B is one round of a gaze-guided fix: it adds what the packs contain to the hero link to them, the call to action the live scan says gaze misses. The scan of B does NOT predict that gaze reaches the link in any window where A's isn't reached; a B > A result would then count for the fix, not for the gaze model.
- **S1 time to first step, B faster** (secondary, min n 199 per arm).
- **S2 time per section follows predicted gaze (7 s)** (secondary): the rankings above.
- **S3 add to cart, B > A** (secondary; would need 749 per arm: expect inconclusive).
- E1 hero link clicks, B > A (exploratory). Design hypothesis only: Foveacast does NOT predict that gaze reaches the hero CTA in either variant. If B still gets clearly more clicks there, that counts against the gaze model's CTA-level prediction, and the report says so.
- E2 packs on screen >= 1 s, B > A (exploratory). B says what the packs contain on the first screen, in the link to them.
- **TRIBE, which page is stronger:** attention: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); decision: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); engagement: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); reward: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means)

Notes, written before any traffic:

- **The gaze model does not back P1.**
  - Foveacast does not predict that gaze reaches the hero's call to action in either
    variant, at any window.
  - Mean saliency over the hero link: A 0.004 / 0.005 / 0.026, B 0.004 / 0.008 / 0.043.
  - So P1 tests the edit. A B > A result would support this fix, not the gaze model's
    call-to-action prediction, and the claims say so.
- **Identical sections got different scores.**
  - Before/after, compare and guide are pixel-identical in the A and B screenshots. Yet
    their scores differ between the two scans: compare at 7 s is A 0.098 vs B 0.065.
  - The previous pair of scans gave identical values for these sections, matching this B
    scan.
  - The section crops are cut from those screenshots, so the variation comes from the
    saliency step. Its cause was not found before registration.
  - We register the scans as captured, rather than rescanning until they agree. Read
    per-section differences of this size as noise. The same applies to the packs' Add to
    cart being reached at 7 s in B but not in this A scan.
- **The 7 s ranking puts the footer first.** Crop-normalised scores favour small, dense
  sections like the footer, and position favours the hero; S2b exists to tell the two apart.
  We register the ranking as the model gives it, not as we'd like it.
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
  - assigned by the 50/50 split (not forced with `?v=`);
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

Any change after the hash is posted (page, build, scans, spec, analysis code, plan) is a
deviation. `analyze.py` then refuses to run unless given `--allow-deviation`. With it, the
deviation is listed at the top of the report and every claim is labelled
"NOT AS PRE-REGISTERED". The write-up must say what changed and why. Bugs found later are
fixed in a new commit and reported as deviations, not folded in silently.

## 9. Known limits

- B is one text-only edit; the loop may not restyle or add prices. A small effect is likely,
  and the test may not have the visitors to see it.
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
