# Ad test kit

A small paid-ad test on a **seeded copy of a real store**. Version A is a **seeded copy** of
DeskTangle Supply: the real page with typical store problems **planted on purpose**. Version B is
an **agent-designed full fix** (written by Claude on Krish's instruction, not the loop's output):
the planted problems undone plus a visible redesign of the packs built only from catalog facts.
Two ads, one per page, send real visitors to two Whop sites the store owner deploys
(`deploy/desktangle-a`, `deploy/desktangle-b`), and we measure what they do.

The only claim this test can support is **"fixing planted problems on a copy of a real store"**.
It is never evidence that we improved the real store: the real store does not have these
problems, and it was never changed. The optimisation loop's own accepted fix (round 1: one
"N magnetic clips." sentence per card, 0/12 vs 12/12 failures on AI shoppers) is recorded in
`loop_run/` and the replay, but it is not what B deploys.

The primary metric is whether visitors take a **first step toward buying**: a click on a
pack's Color, Quantity or Add to cart, on the hero link to the packs, or on the compare table.

- **Page:** Polly's DeskTangle Supply store, `https://desktangle-supply.whop.site/`. It is a
  product preview: "Orders are unavailable". We serve static copies. The live store is only
  read, never written to.
- **A = seeded copy** (`loop/seeded/desktangle.json`; each plant only removes or vaguens
  information the live page shows, checked in code by `loop.seeded.desktangle.check_truthful`):
  - `counts-off-cards`: the pack cards no longer say how many clips each pack holds;
  - `compare-without-counts`: the compare table's Clips column is removed;
  - `included-list-without-counts`: "What's included" says "Magnetic clips" without the number;
  - `vague-hero-cta`: the hero link "Shop kits" reads "Learn more".
- **B = agent-designed full fix** (`b_design.json`, checked by `agent_design.py`: every added number is a
  catalog fact or computed from one, no hidden text, nothing aimed at agents, no urgency or review
  claims). It shows each pack's clip count as a large headline, its price per clip, a "Best value per
  clip" badge on the Studio Kit (truly the cheapest per clip), and names the pack sizes in the hero
  link. AI-shopper check (`b_check/`, pre-registered): B failed 0/24 vs A 24/24 (Sonnet), 3/15 vs
  15/15 (Haiku).
- **Assignment: by ad.** Two ads, one per site, same audience, budget and creative, started at
  the same time. Ad platforms deliver each ad to different people, so this is not a pure
  randomized split (PREREGISTRATION.md §1 and §9).
- **Buy action:** "Add to cart". The cart's "Checkout" opens the store's own page,
  "Checkout unavailable ... No payment was taken". Nothing can be bought and nobody is charged.
- **Withdrawn:** an earlier pre-registration (A = the live page, B = one gaze-guided edit,
  sha256 `74d704b0...`) was withdrawn before any traffic (`prereg/withdrawn.json`);
  `launch.sh` and `analyze` refuse it.

## Run it (Polly or Krish)

Already done:

- the A/B site is built (`site/build/`);
- both variants were scanned on Modal with real TRIBE (`scans/a`, `scans/b`);
- the predictions are written and hashed (`prereg/predictions.json`);
- the hash is posted on issue #1.

One Modal app serves both the page and the collector, so there is one deploy and one URL.

1. **Start** from the repo root with `adtest/launch.sh`. It:
   - checks the predictions still match the posted hash and the site is the
     pre-registered build;
   - runs the tests;
   - deploys the Modal app `legible-adtest`
     (`.venv/bin/modal deploy adtest/collector.py`);
   - turns collection on (`.venv/bin/modal run adtest/collector.py::switch --no-off`);
   - prints the URL.
2. **Point the ad at** the URL `launch.sh` prints (it depends on the Modal workspace). Use the root,
   not `/?v=a` or `/?v=b`: forced visits are left out of the analysis.
3. **Stop** when the budget is spent:
   ```
   .venv/bin/modal run adtest/collector.py::switch --off
   .venv/bin/modal app stop legible-adtest
   ```
4. **Analyse:**
   ```
   .venv/bin/modal run adtest/collector.py::export --out adtest/data/events.jsonl
   .venv/bin/python -m adtest.analyze --events adtest/data/events.jsonl
   .venv/bin/python -m http.server -d adtest/data/report 8000   # open http://localhost:8000
   ```
   - The export also unpacks the session recordings into `adtest/data/rr/`.
   - `analyze` finds the hash on issue #1 itself; only traffic after that comment counts. It
     refuses if anything pre-registered changed.
   - It writes `adtest/data/analysis.md` and `.json`, and the report page.
   - Add `--interim` for a look before the end. It is labelled as such, and no verdict
     stands on it.

### The report page

Three tabs:

- **Predicted vs real:** for A and B side by side, Foveacast's predicted gaze next to where
  real visitors' pointers rested on the same screenshot (desktop-width visitors), plus each
  section's predicted gaze share against its real share of time on screen.
- **Sessions:** pick any visitor to see:
  - their pointer path, screen position and clicks replayed over the screenshot, next to
    the predicted gaze;
  - their rrweb session recording, with form fields masked;
  - a timeline of clicks, hovers, the first step and tab switches.
- **Funnel and numbers:** landed → packs on screen → touched a pack → Add to cart, for A
  and B with CIs, the claims, and the session analytics.

### Ad settings

- **Budget:** $50-100 total, run until spent. Expect CPCs of $0.30-2, so 25-300 visitors.
- **Audience:** US only (see privacy below). Desktop placements are preferred, because the
  scans were taken at 1280x800 and the heatmap uses desktop visitors. Mobile is allowed and
  analysed too.
- **Copy:** honest and plain, e.g. "Magnetic cable clips for tidier desks (product
  preview)". Don't promise a sale: orders are unavailable. Some ad platforms reject landing
  pages where nothing can be bought. If so, say "preview" in the ad and try another
  platform rather than changing the page.
- **Tracking:** UTM parameters on the ad URL are recorded (e.g.
  `?utm_source=meta&utm_campaign=adtest`) and kept out of the replay. Ad click ids are noted
  as present or absent, never stored.
- **Don't** change the page, the spec or the build after the hash is posted. The analysis
  matches events to the pre-registered build id and flags any change.

### What to watch while it runs

- `.venv/bin/modal app logs legible-adtest`: 4xx bursts mean bots or abuse. The rate limits
  will hold; nothing to do unless it's constant.
- `.venv/bin/modal run adtest/collector.py::export --out /tmp/peek.jsonl --no-replays`, then
  `wc -l` it for a count. Don't analyse mid-way except with `--interim`.
- Spend in the ad dashboard. Stop at the budget, not at a "good" result.

## How it works

| piece | file | what it does |
|---|---|---|
| site build | `site/build.py`, `spec.json`, `catalog.json` | Mirrors the live page with `bench/static_site.py` (HTML, JS, CSS, images; read-only GETs). Applies the seeded store's planted edits (A), and applies B's agent design to the original page, after `agent_design.py` passes it. Strips third-party scripts, serves each variant under `/_a/` or `/_b/`, and adds the logger and the vendored rrweb. `manifest.json` hashes every file into a `build_id`. |
| logger | `site/tracker.js`, `site/vendor/rrweb-2.4.0.min.js` | On the landing page only. Records the first step (kind and time), active time per section, scroll depth, and clicks on the buy path. Traces pointer (~30 Hz while moving), scroll, labelled clicks, hovers and tab visibility. Sends session meta: UTM, referrer host, screen, load timing. Records rrweb with all inputs masked, in gzip batches with a per-session cap. Shows a visible notice. Sends nothing for GPC, Do Not Track or automated browsers. |
| server | `collector.py` | Modal app `legible-adtest`. Serves the page, assigns the variant, and signs a token per page view. Validates every record: strict schema, same origin, signed token, plausible values, increasing sequence; replay batches are bounded when decompressed. Classifies the user agent into families and drops it. Rate-limits per IP (salted hash, memory only). Enforces caps per day, per session and in total. Appends JSONL, and replay batches, to the Volume `legible-adtest-data`. Collection is **off** until `switch --no-off`. |
| checks | `modal_check.py` | On Modal, not public. Scans both served variants with the human pipeline. Drives a real browser through the page and server: pointer, hover, dead click, colour, quantity, add to cart, checkout page, UTM and click id, replay masking, GPC. |
| predictions | `predict.py`, `PREREGISTRATION.md` | Writes `prereg/predictions.json` from the scans before any traffic: per-section gaze (1 s / 3 s / 7 s), predicted rankings, a position-only baseline, TRIBE where real, the A vs B predictions with minimum n, the analysis plan, and the hash of every input and of the analysis code. |
| analysis | `analyze.py`, `stats.py` | Refuses unless the hash was posted on issue #1, and (without `--allow-deviation`) if anything pre-registered changed. Primary P1: first-step rate B > A. Secondaries (Bonferroni): S1 time to first step, S2 time per section vs predicted gaze, S3 Add to cart. Everything else is an estimate with no verdict: funnel, session analytics, other windows, TRIBE, sensitivity. |
| report | `report.py`, `report_assets/` | The report page above. rrweb-player 2.4.0 is vendored. Pointer positions are mapped onto the scan screenshot section by section. |

- **Tests:** `.venv/bin/python -m pytest adtest/tests -q` (no network, no Modal).
- **Re-run the Modal checks:** `.venv/bin/modal run adtest/modal_check.py::browser`, and
  `::scans --real-tribe` (a few minutes of H100 for TRIBE). Rescanning changes the scans, so
  only do it before the predictions are written.

## Privacy and consent

- **Visible notice** on every page, linking to `/_t/privacy`: "Design study: this page
  records scrolling, pointer movement and clicks under a random ID. No typing, name, email
  or IP address is stored."
- **Pseudonymous; no directly identifying data.** What is recorded:
  - a random visitor id and page-view id;
  - pointer, scroll, clicks and hovers. Clicks carry the element's own label, prefixed with
    the pack name inside a pack card; never a form value.
  - a session recording with every form field masked;
  - UTM parameters and the referrer's host;
  - device, OS and browser family, screen size rounded to 32 px, and load timing;
  - a count of page loads from the same IP in the last 10 minutes, to spot bots.

  What is never recorded: IP, raw user agent, keystrokes, form values, ad click ids. No
  fingerprinting. Delete the data within 90 days of the study ending; the privacy page
  promises this.
- **One first-party cookie** (`adt`, HttpOnly, 7 days) holds the random id and variant. No
  third-party requests at all: the CSP blocks them, and rrweb is self-hosted.
- **Opt-out respected:** Global Privacy Control and Do Not Track mean no cookie and nothing
  recorded.
- **Caps and off switch:** a hard cap on records per UTC day, caps on replay bytes per
  session and in all (they hold across restarts), and a total storage cap. `switch --off`
  stops collection within about a second.
- **Consent:** we show a notice, not a consent banner. That's why the ad should target the
  US only; EU/UK visitors would need opt-in consent. (Not legal advice.)
- **Nothing aimed at agents** and no hidden text: B's change is visible, factual text.

## What we can claim afterwards

`analyze.py` writes the claims from the verdicts. In short:

- If P1 is **matched**: "More visitors took a first step toward buying on B than on A (A k/n
  vs B k/n, 95% CI ...)." That is evidence for this one edit on this page.
  - It is evidence for the gaze model's call-to-action prediction only if the B scan
    predicted gaze reaches the new link. The claims say which case applies.
- If S2 is **matched**: "Sections our per-section gaze score ranks higher got more time on
  screen from real visitors." Time on screen is not gaze, and pointer position is not gaze
  either.
- If **inconclusive**: say so, with the n. Don't round it up to "promising".
- Estimates, not findings: the funnel, heatmaps, replays and session analytics. A matched
  verdict can still be noise (about 5%).
- Always:
  - This is one store page, one edit and a small sample. Nobody could buy, so nothing here
    measures sales.
  - TRIBE isn't eye tracking, and Foveacast predicts looking, not clicking.
  - None of this is "mind reading" or "proven to convert" (project-context §7).
