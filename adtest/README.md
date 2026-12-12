# Ad test kit

A small paid-ad test that checks our human-side models against real visitors. It is a
**validation of predictions, not a conversion test**: a $50-100 budget brings maybe 50-300
visitors, enough to test whether visitors spend time where Foveacast predicted they'd
look, and not enough to show an effect on buying.

- **Page:** Polly's DeskTangle Supply store, `https://desktangle-supply.whop.site/` (a
  product preview: "Orders are unavailable"). We serve static copies. The live store is
  never written to.
- **A** = the page as it is. **B** = one change our models point to: the hero's small grey
  "Shop kits" link becomes a high-contrast button reading "Shop clip kits · from $14". Why
  B, from the scan: see `PREREGISTRATION.md`.
- **Split:** 50/50 at random on the first visit, kept for return visits by a signed
  first-party cookie.
- **Buy action:** "Add to cart". The cart's "Checkout" opens the store's own page,
  "Checkout unavailable ... No payment was taken". Nothing can be bought and nobody is charged.

## Run it (Krish)

Already done: the A/B site is built (`site/build/`), both variants were scanned on Modal
with real TRIBE (`scans/a`, `scans/b`), the predictions are written and hashed
(`prereg/predictions.json`), and the hash is posted on issue #1.

1. **Start:** from the repo root, `adtest/launch.sh`. It checks the predictions still match
   the posted hash and the site is the pre-registered build, runs the tests, deploys the
   Modal app `legible-adtest`, turns collection on, and prints the URL.
2. **Point the ad at** the printed URL: `https://<workspace>--legible-adtest.modal.run/`
   (the root, not `/?v=a` or `/?v=b`: forced visits are left out of the analysis).
3. **Stop** when the budget is spent: `.venv/bin/modal run adtest/collector.py::switch --off`,
   then `.venv/bin/modal app stop legible-adtest`.
4. **Analyse:**
   ```
   .venv/bin/modal run adtest/collector.py::export --out adtest/data/events.jsonl
   .venv/bin/python -m adtest.analyze --events adtest/data/events.jsonl
   ```
   It finds the hash on issue #1 itself (only traffic after that comment counts) and
   refuses if anything pre-registered changed. Writes `adtest/data/analysis.md` and `.json`. Add `--interim` for a look before the end;
   it is labelled as such and no verdict stands on it.

### Ad settings

- **Budget:** $50-100 total, run until spent. Expect CPCs of $0.30-2, so 25-300 visitors.
- **Audience:** US only (see privacy below). Desktop placements preferred: the scans were
  taken at 1280x800, and a desktop-only check is pre-registered. Mobile is allowed and
  analysed too, because the logger times page sections, not pixels.
- **Copy:** honest and plain, e.g. "Magnetic cable clips for tidier desks (product
  preview)". Don't promise a sale: orders are unavailable. Some ad platforms reject
  landing pages where nothing can be bought; if so, say "preview" in the ad and try
  another platform rather than changing the page.
- **Don't** change the page, the spec or the build after the hash is posted: the analysis
  matches events to the pre-registered build id and flags any change.

### What to watch while it runs

- `.venv/bin/modal app logs legible-adtest`: 4xx bursts mean bots or abuse (the rate
  limits will hold; nothing to do unless it's constant).
- `.venv/bin/modal run adtest/collector.py::export --out /tmp/peek.jsonl` and `wc -l` it for
  a count. Don't analyse mid-way except with `--interim`.
- Spend in the ad dashboard. Stop at the budget, not at a "good" result.

## How it works

| piece | file | what it does |
|---|---|---|
| site build | `site/build.py`, `spec.json` | mirrors the live page (HTML, JS, CSS, images; read-only GETs) with `bench/static_site.py`, applies B's text edit to HTML and JS alike, strips third-party scripts (Whop pixel, Cloudflare analytics), serves each variant's files under `/_a/` or `/_b/` so both live at `/`, adds the logger. `manifest.json` hashes every file into a `build_id` |
| logger | `site/tracker.js` | per page view: active time, time each section was on screen (>= 50% visible), deepest scroll, page height, window size rounded to 32 px, counts of Add to cart / Checkout / hero links / cart button. Sends to `/_t/e` every 5 s, on clicks and on leaving. Shows a visible notice. Sends nothing for GPC, Do Not Track or automated browsers |
| server | `collector.py` | Modal app `legible-adtest`: serves the page, assigns the variant, signs a token per page view, validates every event (strict schema, same origin, signed token, plausible times, increasing sequence), rate-limits per IP (salted hash, memory only; each record keeps only a count of recent page loads from its IP), caps storage, appends JSONL to the Volume `legible-adtest-data`. GPC/DNT browsers get no cookie and collect nothing. Collection is **off** until `switch --no-off` |
| checks | `modal_check.py` | on Modal, not public: scans both served variants with the human pipeline, and runs a browser through the real page and server (scroll, add to cart, checkout page, GPC) |
| predictions | `predict.py`, `PREREGISTRATION.md` | writes `prereg/predictions.json` from the scans before any traffic: per-section gaze (1s/3s/7s), predicted rankings, a position-only baseline, TRIBE where real, A vs B predictions, the analysis plan, and the hash of every input and of the analysis code |
| analysis | `analyze.py`, `stats.py` | refuses to run unless the predictions' hash was posted on issue #1, and (unless `--allow-deviation`) if any code, scan, spec, pre-registration or build changed; per-visitor Spearman between predicted gaze and time per section with bootstrap CIs, gaze vs a position-only baseline, A vs B proportions with Newcombe CIs and Fisher exact tests. Verdicts only for the primary (H1) and three Bonferroni-adjusted secondaries (H1b, H4, H5), only at or above the pre-registered n; everything else is an estimate |

Tests: `.venv/bin/python -m pytest adtest/tests -q` (no network, no Modal).
Re-run the Modal checks: `.venv/bin/modal run adtest/modal_check.py::browser` and
`::scans --real-tribe` (a few minutes of H100 for TRIBE; changes the scans, so only
before predictions are written).

## Privacy and consent

- **Visible notice** on every page: "Design study: this page records scroll and clicks
  under a random ID. No name, email or IP address is stored.", linking to `/_t/privacy`.
- **Pseudonymous, no directly identifying data:** a random server-made visitor id and
  page-view id, the variant, times, scroll depth, rounded window size, click counts, and a
  count of page loads from the same IP in the last 10 minutes (to spot bots). No IP, user
  agent, referrer, URL, typed text, cart contents or device details. No fingerprinting.
  Delete the data within 90 days of the study ending (the privacy page promises this).
- **One first-party cookie** (`adt`, HttpOnly, 7 days) holds the random id and variant.
  No third-party requests at all: the CSP blocks them.
- **Opt-out respected:** Global Privacy Control and Do Not Track mean no cookie and
  nothing is recorded.
- **Consent:** we show a notice, not a consent banner. That's why the ad should target the
  US only; EU/UK visitors would need opt-in consent for the cookie. (Not legal advice.)
- **Nothing aimed at agents** and no hidden text: B's change is visible, factual text
  ($14 is the real price of the Clip Set).

## What we can claim afterwards

`analyze.py` writes the claims from the verdicts. In short:

- If H1 is **matched**: "Sections our per-section gaze score ranks higher got more time on
  screen from real visitors (rho = x, 95% CI [..], n = ..)." Time on screen is not gaze, and
  the scores are per-section crop summaries, not shares of the page. Add "beyond what
  position on the page explains" only if H1b is matched too.
- If the A vs B tests are **matched**: "Making the hero link visible increased its use /
  the share of visitors who reached the packs (A k/n vs B k/n, CI ...)."
- If **inconclusive**: say so, with the n. Don't round it up to "promising".
- Exploratory results (per variant, other windows, desktop-only, busy IPs removed, TRIBE)
  are estimates, not findings. A matched verdict can still be noise (about 5%).
- The events are client telemetry: a scripted visitor could fake its own measurements.
  The busy-IP sensitivity analysis is how we check that a result isn't driven by that.
- Always: this is one store page and a small sample. Add to cart is descriptive only. We
  don't claim which page drives a stronger brain response (TRIBE composites are z-scored
  per page). TRIBE isn't eye tracking, Foveacast predicts looking not clicking, and none
  of this is "mind reading" or "proven to convert" (project-context §7).
