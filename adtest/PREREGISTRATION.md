# Pre-registration: ad test of the human-side models

> **Status:** filled in for the DeskTangle test, Dec 12, 2026, before any traffic.
> The machine-readable version is `prereg/predictions.json`: its sha256 (in
> `prereg/predictions.sha256`) is posted on issue #1, and it records the sha256 of this file,
> of both scans, the site build and the analysis code. `adtest.analyze` refuses to run if the
> predictions don't match the posted hash or the hash was never posted, and refuses (unless
> `--allow-deviation`, which labels every claim) when any pre-registered input changed.
>
> **To reuse for another page:** copy this file, replace every section marked *(page-specific)*,
> keep the rest, then run `adtest.predict` and post the hash before any traffic.

## 1. Question

Do real visitors behave the way our human-side models predict? Specifically: do they spend
their time on the page sections Foveacast predicts will draw the eye, and does a change
chosen from the models' findings move behaviour in the predicted direction?

This is a **validation of predictions, not a conversion test.** The budget ($50-100) buys
maybe 50-300 visitors. That is enough to test section-level time on screen within visitors,
and not enough to show an effect on buying.

## 2. Page and variants *(page-specific)*

- **Page:** DeskTangle Supply, `https://desktangle-supply.whop.site/`, a teammate's Whop
  store. A product preview: it sells magnetic cable clip packs (Clip Set $14 / 6 clips,
  Desk Kit $24 / 12, Studio Kit $39 / 24) and says "Orders are unavailable". We serve static
  copies; the live store is never written to.
- **A (current):** the page as it is.
- **B (one change):** the hero's "Shop kits" link (12 px grey text under the two hero
  buttons) becomes a high-contrast yellow button reading **"Shop clip kits · from $14"**.
  Same link target (`#packs`), same position. $14 is the real price of the cheapest pack.
  Visible text only; nothing hidden, nothing aimed at agents.
- **Buy action logged:** "Add to cart". Checkout opens the store's own page: "Checkout
  unavailable. We could not start your order. No payment was taken." Nobody can be charged.

### Why B *(page-specific)*

From the scan of the live page (`scans/live/`, Foveacast + real TRIBE, 1280x800):

- The hero's call to action is **not reached by predicted gaze at 1 s, 3 s or 7 s**
  (`gaze_hits_cta` false in all three windows for section 0; mean saliency over the CTA
  0.004 / 0.005 / 0.027 against a section mean of 0.060 / 0.085 / 0.071).
- The packs' "Add to cart" is only predicted to be noticed at **7 s** (finding
  `foveacast.delayed_cta_discovery`, severity critical, section "packs").
- The first price on the page sits at y = 1278 px, below an 800 px first screen.

So the cheapest visible change in the models' terms is to put a clear way to the packs,
with a price, on the first screen. B does that with one element and no layout change.

## 3. Predictions *(page-specific; numbers from `prereg/predictions.json`)*

From the scans of the pages as served (`scans/a`, `scans/b`: `/?v=a` and `/?v=b` through the
real collector, with the notice, Foveacast + real TRIBE on Modal, 1280x800):

Predicted gaze per section (mean Foveacast saliency of the section's own crop), and whether
gaze reaches the section's primary call to action:

| section | top px (A / B) | A 1s / 3s / 7s | B 1s / 3s / 7s | CTA reached A (1s/3s/7s) | CTA reached B |
|---|---|---|---|---|---|
| hero | 155.0 / 155.0 | 0.061 / 0.088 / 0.068 | 0.062 / 0.090 / 0.077 | n/n/n | n/n/y |
| before_after | 811.0 / 811.0 | 0.069 / 0.042 / 0.082 | 0.069 / 0.042 / 0.082 | n/n/n | n/n/n |
| packs | 1277.8 / 1277.8 | 0.072 / 0.076 / 0.099 | 0.072 / 0.076 / 0.099 | n/n/y | n/n/y |
| compare | 2103.3 / 2103.3 | 0.050 / 0.044 / 0.065 | 0.050 / 0.044 / 0.065 | n/n/n | n/n/n |
| guide | 2362.3 / 2362.3 | 0.030 / 0.043 / 0.058 | 0.030 / 0.043 / 0.058 | n/n/n | n/n/n |
| footer | 2569.8 / 2569.8 | 0.052 / 0.073 / 0.101 | 0.052 / 0.073 / 0.101 | y/y/y | y/y/y |

Predicted section rankings (most time first):

- **A** gaze 7s (primary): footer > packs > before_after > hero > compare > guide
  - gaze 1s: packs > before_after > hero > footer > compare > guide
  - gaze 3s: hero > packs > footer > compare > guide > before_after
  - position only (reference): hero > before_after > packs > compare > guide > footer
  - TRIBE attention (exploratory): compare > hero > packs > before_after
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

- **H4 hero link clicks, B > A** (min n 141 per arm). Model backs the direction: **yes**. Foveacast predicts gaze reaches B's hero CTA and not A's, so more B visitors should use it. Gaze predicts looking, not clicking: this tests the fix, with visibility as the mechanism.
- **H5 packs on screen >= 1 s, B > A** (min n 93 per arm). B points to the packs from the first screen and shows a price there.
- **H6 add to cart:** descriptive only (would need 749 per arm).
- **TRIBE, which page is stronger:** attention: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); decision: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); engagement: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means); reward: not predicted: composites in scan_result.json are z-scored within each page, so the two pages' levels are not comparable (no brain.page_raw_means)

Notes, written before any traffic:

- B's hero call to action is predicted to be reached by gaze at 7 s (mean saliency over it
  0.187 vs 0.027 for A's "Shop kits" link), so H4's direction is backed by the model.
- The 7 s ranking puts the footer first and the hero fourth. Crop-normalised scores favour
  small, dense sections like the footer, and position favours the hero; H1b exists to tell
  the two apart. We pre-register the ranking as the model gives it, not as we'd like it.
- TRIBE section means exist for 4 of the 6 sections, so its rankings have 4 entries and are
  exploratory only.

## 4. Hypotheses

| id | hypothesis | role |
|---|---|---|
| H1 | Per visitor, the ranking of sections by time on screen correlates positively with the ranking by our per-section gaze score at **7 s** (mean Foveacast saliency of each section's own crop, as in our reports), pooled over both variants (each visitor against their own variant's predictions) | **primary** (alpha 0.05) |
| H1b | Gaze beats a position-only baseline (top of the page first): mean per-visitor (rho_gaze - rho_position) > 0 | secondary (Bonferroni, alpha 0.05/3) |
| H4 | More B visitors than A visitors click the hero link to the packs | secondary (Bonferroni, alpha 0.05/3) |
| H5 | More B visitors than A visitors have the packs on screen for at least 1 s | secondary (Bonferroni, alpha 0.05/3) |
| H1c | H1 within each variant | exploratory, no verdict |
| H2 | H1 with the 1 s and 3 s gaze windows | exploratory, no verdict |
| H3 | TRIBE section ranking (per composite, real TRIBE only) vs time on screen | exploratory, no verdict |
| H6 | Add-to-cart rate, B vs A | descriptive only |

H1 asks whether the per-section scores we put in reports carry information about where real
visitors spend time. It is not an eye-tracking test: time on screen is not gaze.

Not predicted: which page drives a stronger TRIBE response. The composites in
`scan_result.json` are z-scored within each page, so levels can't be compared across pages.

## 5. Measures

Logged per page view by `site/tracker.js` (definitions are the code):

- **Time on screen per section:** active time while at least 50% of the section (or of the
  screen, for sections taller than the screen) is visible. "Active" means the tab is visible
  and there was input (scroll, mouse, touch, key) in the last 30 s.
- **Sections:** hero, before/after, packs, compare, guide, footer, located by CSS selector
  on the live DOM, so they match on any screen size. They are the same regions as the scan's
  bands (`common.derive_bands`); `predict.py` checks the pairing.
- **Scroll depth:** deepest bottom edge of the screen reached, and the page height.
- **Clicks:** "Add to cart" (per pack), cart "Checkout", the three hero links, the cart button.

## 6. Inclusion

- One record per visitor: the last snapshot of their first page view.
- Only page views assigned by the 50/50 split (not forced with `?v=`), served by the
  pre-registered site build, after `predictions.json` was created.
- Only page views where all six sections were found on the page.
- Dwell analyses (H1-H3) use visitors with at least 2 s of active time; the others are
  counted as bounces and reported. H4-H6 use all included visitors.
- Not logged at all: browsers sending Global Privacy Control or Do Not Track, and
  automated browsers (`navigator.webdriver`).

## 7. Analysis

- **H1-H3:** per-visitor Spearman rho between predicted and observed time per section;
  mean over visitors with a percentile bootstrap CI (4000 resamples, seed 20261212): 95% for
  H1, 98.33% for H1b, 95% (no verdict) for the exploratory ones.
  Visitors whose times are all equal (rho undefined) are counted and left out.
- **H4-H6:** difference of proportions (B - A) with a Newcombe CI (98.33% for H4 and H5,
  95% for H6); Fisher exact p reported.
- **Minimum n:** 40 visitors with dwell, pooled, for H1/H1b/H2; 30 per variant for H1c.
  H4, H5, H6 use the power-based n per arm in `predictions.json` (80% power, alpha 0.05).
- **Verdicts (H1, H1b, H4, H5 only):** *matched* if n is at least the minimum and the CI
  lies entirely on the predicted side of 0; *contradicted* if it lies entirely on the other
  side; *inconclusive* otherwise, including any n below the minimum. A matched primary still
  has about a 5% chance of being noise; the three secondaries share a 5% family-wise rate.
- **Sensitivity (exploratory):** H1 on desktop-width visitors only (window width >= 1024 px),
  and H1 without page views whose IP had loaded the page more than 3 times in the previous
  10 minutes, or whose count is unknown (the collector stores that count, never the IP).
- **Stopping rule:** analyse once, after the budget is spent or the ad is stopped. An earlier
  look must use `--interim` and is reported as interim; no verdict stands on it.

## 8. Deviations

Any change after the hash is posted (page, build, scans, analysis code, plan) is a
deviation: `analyze.py` refuses to run unless `--allow-deviation`, then lists it at the top
of the report and labels every claim "NOT AS PRE-REGISTERED", and the write-up must say what
changed and why. Bugs found later are fixed in a new commit and reported as deviations, not
folded in silently.

## 9. Known limits

- Foveacast saliency is computed per section crop and normalised within the crop, so a
  section's mean predicts how much of it draws the eye, not its share of the whole page.
- Time on screen depends on position: everyone sees the top. That's why H1b exists.
- The pipeline's "primary CTA" for a section is its highest-importance interactive
  element. In A that is the "Shop kits" link, whose box spans the full hero width
  (1236 px) though its text is short, so its gaze mean is diluted by empty space.
- The scans were taken at 1280x800. Phones lay the page out differently; the desktop-only
  sensitivity analysis covers that.
- Paid traffic includes bots and accidental clicks. Automated browsers aren't logged and
  sessions under 2 s of activity are excluded from dwell analyses.
- The events are client telemetry. A scripted client that loads the page can send made-up
  measurements for its own page view. Signed page-view tokens, rate limits, one record per
  visitor and the busy-IP sensitivity analysis limit this; they don't prevent it. The
  in-memory rate limits reset if the collector restarts.
- One page, one store, one change: results don't generalise beyond it without more tests.

## 10. Privacy and ethics

A visible notice on every page ("Design study: this page records scroll and clicks under a
random ID..."), a privacy page at `/_t/privacy`, one first-party cookie (7 days) with a random
id. The data is pseudonymous: no name, email or IP address is stored, no fingerprinting, no
third-party requests. Browsers sending GPC or Do Not Track get no cookie and nothing is
recorded. Records are deleted within 90 days of the study ending. The ad targets the US only.
Nobody can buy anything or be charged.
