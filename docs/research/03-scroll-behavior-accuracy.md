# Improving Scroll Behavior Signal Extraction Accuracy

> **Purpose:** Research notes on making our scroll-based attention metrics more
> accurate and robust. Covers sampling rates, pause/revisit detection,
> normalization strategies, and known confounds.
>
> **Scope:** Phase 4 of the human benchmarking pipeline
> (`docs/workflows/human-benchmarking.md` -- Scroll and Dwell Analysis).
>
> **Current state:** We sample `scroll_y` every 100 ms (~10 Hz) during a
> Playwright-driven smooth scroll at ~200 px/s. Per-section metrics include
> `dwell_sec`, `mean_speed_px_per_sec`, `min_speed_px_per_sec`, pause detection
> (`speed < 10 px/s` for `> 0.5 s`), revisit counts, and entry/exit times.

---

## 1. Scroll Behavior as a Proxy for Attention

### 1.1 What the Literature Says

Scroll behavior has emerged as a lightweight, non-invasive proxy for user
attention in web analytics. The core premise is simple: where people slow down,
pause, or return, they are likely attending to the content.

**Nielsen Norman Group (2018, 2020, 2024)** conducted large-scale eye-tracking
studies that established the attention distribution curve for scrolling pages:

- ~57% of page-viewing time is spent above the fold (first screenful).
- ~17% on the second screenful.
- The remaining ~26% is distributed in a long tail across the rest of the page.
- Approximately 74% of total viewing time falls within the first 2160 px.

Critically, NNG (2024) found that **non-linear scrolling** -- repeated
re-scanning of earlier sections -- correlates with 45% higher purchase intent
compared to simple page-bottom completions. This validates back-scrolling as a
high-value signal, not noise.

**Microsoft Research (Biedert et al., 2015)** studied gaze-scroll coordination
in text consumption tasks with 18 participants. Key findings:

- Users maintain a **preferred reading region** on screen and scroll to bring
  new content into that region, rather than tracking content with their eyes as
  it moves.
- Scrolling predominantly occurs at **paragraph boundaries**, suggesting that
  section-level metrics (not pixel-level) are the natural unit of analysis.
- Scroll velocity is **bimodal**: either near-zero (reading) or high (seeking).
  Intermediate velocities are uncommon during natural reading.

**Leppanen et al. (2026, Aalto University)** published "Attention in Motion:
Using Scroll Tracking to Measure the Dynamics of Preferential Choice" in
*Management Science*. Their findings directly relevant to our pipeline:

- Scroll tracking at a mean sampling frequency of **33.3 Hz** (SD = 16.8 Hz)
  is sufficient to recover attention allocation patterns comparable to
  eye-tracking.
- The sampling frequency is **endogenous** -- data points are recorded only when
  the scrollbar is moving, so effective resolution drops during pauses (which is
  exactly when we want it most).
- Scroll dwell time on an item predicts choice with accuracy comparable to
  fixation-based measures.

### 1.2 Implications for Our Pipeline

Our 10 Hz sampling rate is below the 33 Hz mean in the Aalto study but above
the minimum viable threshold for detecting pauses and speed changes. The key
limitation is not sampling rate alone but the fact that our scrolling is
**automated**, not user-driven (see Section 7). The scroll log measures how long
each section is in the viewport during a constant-speed traversal, not where a
real user chose to linger.

---

## 2. Sampling Rate Effects on Metric Accuracy

### 2.1 Theoretical Minimum

By the Nyquist-Shannon theorem, to accurately reconstruct a signal with
frequency component *f*, you need to sample at >= 2*f*. For scroll behavior:

| Signal | Characteristic frequency | Min sample rate |
|--------|--------------------------|-----------------|
| Sustained pause (> 500 ms) | ~2 Hz | 4 Hz |
| Brief hesitation (100-300 ms) | ~3-10 Hz | 6-20 Hz |
| Scroll speed changes | ~5 Hz | 10 Hz |
| Scroll jitter / micro-bounces | ~15-30 Hz | 30-60 Hz |

Our 10 Hz (100 ms interval) can reliably detect pauses > 200 ms and speed
changes occurring over > 200 ms windows. It **cannot** reliably detect
sub-200 ms hesitations or distinguish scroll jitter from intentional micro-
pauses.

### 2.2 Empirical Guidance

The browser-based scroll tracking literature uses a range of rates:

- **10 Hz** (our current rate): adequate for coarse dwell and speed metrics.
  Misses brief hesitations. Sufficient for section-level analysis.
- **30-60 Hz** (typical mouse/scroll event rate in browsers): captures finer
  velocity profiles. Recommended by Leppanen et al. for research-grade work.
- **60 Hz** (requestAnimationFrame-based sampling): matches display refresh.
  Provides smooth velocity curves without aliasing.

### 2.3 Speed Calculation Sensitivity

Scroll speed is computed as `delta_y / delta_t` between consecutive samples. At
10 Hz with 100 ms intervals:

- A section 400 px tall scrolled at 200 px/s produces ~20 samples in view.
  Mean speed estimation error: < 5%.
- A section 100 px tall produces ~5 samples. Speed estimates become noisy; a
  single delayed sample (due to Playwright async overhead) can distort the mean
  by 20-40%.

**Recommendation:** For sections shorter than 200 px (roughly 2 samples at our
scroll speed), report speed metrics with a low-confidence flag rather than
treating them as reliable.

### 2.4 Recommendation

Increase sampling to **20 Hz** (50 ms intervals). This doubles temporal
resolution for pause detection while remaining well within Playwright's
`wait_for_timeout` precision. It is a minimal code change (the `LOG_INTERVAL_MS`
constant in `human/capture/scroll.py`). Going higher than 30 Hz in Playwright
introduces diminishing returns due to the async evaluation overhead of
`page.evaluate()`.

---

## 3. Pause Detection Thresholds

### 3.1 Current Implementation

```python
paused: bool  # scroll speed < 10 px/s for > 0.5s
```

This is a single threshold applied uniformly. The literature suggests a more
nuanced approach.

### 3.2 Literature on Pause Thresholds

Pause detection thresholds vary substantially across studies:

| Study | Speed threshold | Duration threshold | Context |
|-------|----------------|--------------------|---------|
| Reeder & Maxion (2006) | n/a | 500 ms | Keystroke/mouse pauses |
| Leppanen et al. (2026) | Near-zero velocity | Implicit (endogenous) | Scroll tracking |
| Various HCI studies | Varies | 300-750 ms | General interaction |
| Eye-tracking fixations | < 1 deg/s | > 100 ms | Gaze analysis |

The 100 ms threshold detects the minimum perceptual unit (a visual fixation),
while 300-500 ms indicates a "decision pause" -- the user is processing what
they see. 750 ms+ suggests deliberate reading or evaluation.

### 3.3 Problems with a Single Threshold

A flat `10 px/s for 0.5 s` threshold conflates several distinct behaviors:

1. **Micro-pauses (100-300 ms):** Likely viewport stabilization or scroll
   momentum decay. Not meaningful attention in isolation, but clusters of
   micro-pauses may indicate scanning behavior.
2. **Reading pauses (500 ms - 2 s):** The user is reading or evaluating content.
   This is the target signal for our pipeline.
3. **Extended pauses (> 2 s):** Could indicate deep reading, confusion, tab
   switching, or the user being AFK. Needs disambiguation.

### 3.4 Recommended Tiered Approach

```python
@dataclass
class PauseEvent:
    start_ms: int
    end_ms: int
    duration_ms: int
    mean_speed: float       # px/s during the pause window
    tier: str               # "micro", "reading", "extended"

PAUSE_TIERS = {
    "micro":    {"speed_max": 15, "duration_min_ms": 150, "duration_max_ms": 400},
    "reading":  {"speed_max": 10, "duration_min_ms": 400, "duration_max_ms": 3000},
    "extended": {"speed_max":  5, "duration_min_ms": 3000, "duration_max_ms": None},
}
```

For the scroll score, weight **reading pauses** most heavily. Count
**micro-pauses** only when 3+ occur within the same section (indicating
scanning). Flag **extended pauses** for manual review or treat them as noise in
automated runs.

### 3.5 Speed Threshold Justification

Why 10-15 px/s and not 0?

In a browser, `scroll_y` rarely reaches exactly zero speed during a smooth
scroll because of:
- Floating-point rounding in `window.scrollY`.
- Sub-pixel rendering and scroll snapping.
- Playwright's async evaluation introducing ~5-15 ms jitter per sample.

A 10 px/s threshold provides a noise floor. At our 200 px/s scroll speed, 10
px/s represents < 5% of the nominal speed, which is within the measurement noise
band. For human-driven scrolling (if we ever capture it), 15 px/s may be more
appropriate since human scroll deceleration curves have longer tails.

---

## 4. Revisit Detection

### 4.1 Current Implementation

```python
revisited: bool  # section entered viewport more than once
```

This binary flag does not distinguish intentional re-reading from mechanical
scroll bouncing.

### 4.2 Types of Back-Scrolling

Smadja et al. (2019, Cornell / WWW Conference) studied backtracking behavior in
online news articles and identified three distinct types:

1. **Simple backtrack:** User scrolls back but does not continue scrolling
   afterward. Often a small positional adjustment or accidental overshoot.
2. **Continued backtrack:** User scrolls back and then continues forward but
   does not return to the original position. Indicates re-reading a missed
   section.
3. **Full backtrack:** User scrolls back, reads, and then returns to where they
   were. Indicates deliberate comparison or re-evaluation.

Their study found that **direction changes** are a strong discriminator between
reading and skimming: readers average ~4.5 direction changes per article vs.
~1.45 for skimmers (a 3x difference).

### 4.3 Distinguishing Signal from Noise

For our pipeline, the key confounds in revisit detection are:

**Scroll bounce:** At the bottom of a smooth scroll, momentum can carry the
viewport past a section boundary and then snap back. This produces a false
"revisit" lasting < 200 ms. **Filter:** Require the section to remain in the
viewport for > 300 ms on the second visit to count as a revisit.

**Automated scroll artifacts:** Our Playwright scroll uses `window.scrollTo()`
in discrete steps. If the step size overshoots a section boundary and the next
step corrects, this produces a false re-entry. **Filter:** Discard re-entries
where the section gap between exit and re-entry is < 2 scroll steps.

**Scroll direction ambiguity:** A section at a scroll-direction reversal point
may technically "re-enter" the viewport without the user intending to revisit
it. **Filter:** Only count revisits where the section was fully out of the
viewport (not partially visible) before re-entry.

### 4.4 Recommended Revisit Schema

```python
@dataclass
class RevisitEvent:
    section_idx: int
    visit_number: int           # 2, 3, etc.
    gap_ms: int                 # time between exit and re-entry
    gap_px: int                 # max scroll distance from section during gap
    dwell_on_revisit_ms: int    # how long the section was in viewport this time
    backtrack_type: str         # "simple", "continued", "full"
    is_meaningful: bool         # passes all noise filters

def is_meaningful_revisit(event: RevisitEvent) -> bool:
    return (
        event.dwell_on_revisit_ms > 300
        and event.gap_px > 100           # section was meaningfully scrolled away from
        and event.gap_ms > 500           # at least 0.5s elapsed between visits
    )
```

---

## 5. Dwell Time Normalization

### 5.1 The Problem

Raw dwell time is confounded by section height. A 1200 px section naturally
stays in a 900 px viewport longer than a 200 px section at the same scroll
speed. Comparing raw dwell across sections of different heights is misleading.

### 5.2 Normalization Strategies

**Strategy A: Height-normalized dwell**

```
normalized_dwell = dwell_sec / (section_height_px / viewport_height_px)
```

This computes dwell time per "screenful" of content. A section that is exactly
one viewport tall and scrolled through at constant speed gets a baseline value.
Deviations from baseline indicate above- or below-average attention.

*Pros:* Simple, interpretable. Directly comparable across sections.
*Cons:* Treats all pixels as equal. A 1200 px section of whitespace and a 1200
px section of dense text get the same normalization.

**Strategy B: Content-density-weighted dwell**

```
content_density = (text_char_count + image_area_px) / section_area_px
normalized_dwell = dwell_sec / (section_height_px * content_density)
```

*Pros:* Accounts for the fact that dense sections deserve more dwell time.
*Cons:* Requires content analysis (we have this from `d1_classify.py` and
`d1_semantic.py`). Definition of "density" is debatable -- is an image "dense"?

**Strategy C: Expected dwell baseline**

Compute the dwell each section **would have** gotten at constant scroll speed
with no pauses:

```
expected_dwell_sec = (section_height_px + viewport_height_px) / scroll_speed_px_per_sec
excess_dwell = actual_dwell_sec - expected_dwell_sec
```

*Pros:* `excess_dwell` directly measures the **extra** time spent beyond
mechanical scrolling. A positive value unambiguously indicates slowing or
pausing. Works well for our automated scroll pipeline.
*Cons:* Assumes the scroll speed baseline is known (it is, since we control it).

### 5.3 Recommendation

**Use Strategy C (expected dwell baseline) as the primary normalization** for
our automated pipeline. It is the most defensible because:

1. We control the scroll speed, so the expected dwell is deterministic.
2. `excess_dwell` is a clean signal: zero means the section got exactly the
   attention the scroll speed would naturally give it; positive means the
   section attracted extra attention (pauses, slow-downs); negative should not
   occur in a well-behaved scroll but would indicate scroll acceleration or
   section skip.
3. It does not require content analysis, avoiding the subjectivity of "density."

**Use Strategy A as a secondary normalization** for cross-section comparison in
the scroll score. Report both `excess_dwell_sec` and `height_normalized_dwell`
in the ScrollBehavior output.

### 5.4 Literature Support

Yi & Hong (2014, RecSys) demonstrated that raw dwell time is a poor predictor of
engagement when content length varies, but normalized dwell time (by document
length) significantly improves prediction accuracy. Kim et al. (2014, WSDM,
Microsoft Research) modeled dwell time distributions and found that reading
difficulty and content type must be accounted for -- longer, more complex content
naturally demands more dwell time without indicating higher satisfaction.

Page-depth dwell studies (ResearchGate, 2018) found peak average dwell at ~35%
page depth, with dwell decreasing in the bottom half. This matches the NNG
attention distribution curve and suggests that raw dwell comparisons between
top-of-page and bottom-of-page sections are inherently biased.

---

## 6. Speed Normalization

### 6.1 The Problem

Fast scrolling through a 2000 px hero image (mostly empty space) means something
very different from fast scrolling through a 2000 px pricing comparison table.
Raw `mean_speed_px_per_sec` conflates content type with user behavior.

### 6.2 Approaches

**Relative speed (z-score within page):**

```
z_speed = (section_speed - page_mean_speed) / page_std_speed
```

Sections with z > 1 were scrolled through faster than average; z < -1 indicates
unusually slow scrolling. This is page-relative and handles different scroll
speeds across different pages.

**Content-aware speed:**

If we know (from D1 analysis) that a section is "mostly image" vs. "dense text,"
we can apply different speed baselines:

| Section type | Expected speed (px/s) | Rationale |
|--------------|----------------------|-----------|
| Hero image | 250-350 | Low information density, quick scan |
| Text paragraph | 100-150 | Reading speed ~250 wpm at ~15 px/line |
| Pricing table | 80-120 | Comparison requires slower scanning |
| Whitespace/divider | 400+ | No content to process |

**Recommendation:** Use z-score speed for the scroll score computation. Use
content-aware speed only as diagnostic metadata (e.g., "this text section was
scrolled 2x faster than typical text sections, suggesting the copy isn't
engaging").

---

## 7. Known Confounds

### 7.1 Page Load Delays

When Playwright navigates to a URL, the page may not be fully rendered when
scrolling begins. Late-loading elements (fonts, images, third-party scripts) can
cause:

- **Layout shifts:** Section bounding boxes computed at scroll start become
  stale. A section recorded at y=800 may actually be at y=950 after a late image
  loads above it.
- **Dwell inflation:** If the page stalls during loading while the scroll timer
  runs, sections near the stall point get artificially inflated dwell times.

**Mitigation:** Wait for `networkidle` before starting the scroll (we already do
this). Additionally, re-query section bounding boxes **after** the scroll
completes and reconcile any shifts. If a section moved > 50 px from its initial
position, flag the scroll metrics for that section as potentially unreliable.

### 7.2 Lazy-Loaded Content

Many modern pages lazy-load images and content below the fold. As the scroll
brings content into view, new elements load and push subsequent content down.
This causes:

- **Scroll position jumps:** `scroll_y` may appear to "jump" forward or backward
  as the page height changes.
- **Section boundary instability:** Sections below the lazy-load trigger point
  shift downward as new content loads above them.

**Mitigation:** Log `document.documentElement.scrollHeight` at each sample. If
total page height changes by > 50 px between samples, mark that interval as
"layout-shifted" and exclude it from speed calculations. Consider forcing all
lazy content to load before scrolling by scrolling quickly to the bottom and back
to the top first (a "pre-scroll" pass).

### 7.3 Sticky Headers and Floating Elements

Sticky headers reduce the effective viewport height. If the viewport is 900 px
and the sticky header is 80 px, only 820 px are available for content viewing.
This affects:

- **Viewport overlap calculation:** A section at the top of the visible area may
  be partially occluded by the sticky header, inflating apparent dwell time
  (the section is "in the viewport" but not fully visible).
- **Section entry/exit timing:** The effective top of the viewport is
  `scroll_y + sticky_header_height`, not `scroll_y`.

**Mitigation:** Detect sticky/fixed elements at capture time:

```javascript
const stickyEls = [...document.querySelectorAll('*')].filter(el => {
  const style = getComputedStyle(el);
  return style.position === 'fixed' || style.position === 'sticky';
});
const stickyHeaderHeight = stickyEls
  .filter(el => el.getBoundingClientRect().top < 100)
  .reduce((max, el) => Math.max(max, el.getBoundingClientRect().height), 0);
```

Subtract `stickyHeaderHeight` from the viewport height in all viewport overlap
calculations.

### 7.4 Smooth Scroll vs. Discrete Steps

Our Playwright implementation uses `window.scrollTo()` in discrete steps, not
CSS `scroll-behavior: smooth`. This means:

- Scroll position changes are **instantaneous** between steps (no interpolation).
- The scroll log shows a staircase pattern, not a smooth curve.
- Speed calculations between steps reflect the **step size / step interval**,
  not actual scrolling dynamics.

This is acceptable for our automated pipeline because we are measuring
**viewport exposure time**, not scroll dynamics. But it means our speed metrics
describe the **simulated scroll behavior**, not anything resembling human scroll
physics.

---

## 8. Automated vs. Human Scrolling

### 8.1 Fundamental Differences

Our pipeline uses automated scrolling (Playwright driving `window.scrollTo()`
at a constant ~200 px/s). This differs fundamentally from real human scrolling:

| Dimension | Human scrolling | Our automated scrolling |
|-----------|----------------|------------------------|
| Speed profile | Variable, bimodal (fast seek / slow read) | Constant 200 px/s |
| Pauses | Frequent, content-driven | None (by design) |
| Back-scrolling | Common (~4.5 direction changes per article) | None |
| Acceleration | Gradual, momentum-based | Instantaneous (step function) |
| Jitter | Present (hand tremor, trackpad noise) | Absent |
| Content-responsive | Yes (slows at interesting content) | No |

### 8.2 What This Means for Our Metrics

Because the scroll is automated and constant-speed:

- **Dwell time is deterministic.** Each section's dwell is a function of its
  height and position, not user interest. Dwell only becomes meaningful if we
  introduce **programmatic pauses** at sections of interest (which would then be
  a simulation choice, not an observed behavior).
- **Pauses do not occur** unless caused by page load delays or Playwright
  timing jitter. Any "pause" detected is an artifact, not a signal.
- **Revisits do not occur** because the scroll is monotonically increasing.
- **Speed variations** reflect Playwright timing jitter (typically +/- 10-20%),
  not attention allocation.

### 8.3 When Scroll Metrics Are Still Useful

Despite these limitations, the automated scroll log serves two important
purposes:

1. **Viewport exposure timeline:** It tells us exactly which sections were
   visible at each timestamp, which is essential for aligning TRIBE brain
   composites (from the video) with specific sections. Without the scroll log,
   we cannot map brain activation timeseries to page sections.

2. **Baseline for comparison:** The automated scroll provides a "neutral
   attention" baseline. If we later capture real human scroll logs (via a
   browser extension or user study), we can compare them against the automated
   baseline to identify sections that attract disproportionate human attention.

### 8.4 Improving Synthetic Realism

If we want the synthetic scroll to better approximate human behavior (e.g., for
more realistic TRIBE video stimuli), consider:

- **Content-responsive speed:** Use D1 section analysis to vary scroll speed by
  section type. Slow down at text-heavy sections, speed up through images and
  whitespace.
- **Simulated pauses:** Insert 1-3 s pauses at sections with high predicted
  saliency (from Foveacast). This creates a more realistic viewing pattern for
  the TRIBE video stimulus.
- **Bezier-curved scroll profiles:** Replace the linear staircase with
  ease-in-out curves to produce more naturalistic acceleration/deceleration
  profiles in the video.

---

## 9. Recommendations Summary

### 9.1 Sampling Rate

**Increase from 100 ms to 50 ms (10 Hz to 20 Hz).** Change `LOG_INTERVAL_MS`
in `human/capture/scroll.py` from 100 to 50. This improves pause detection
resolution and speed estimation accuracy for small sections, at negligible
performance cost.

### 9.2 Pause Detection

**Replace the single boolean with a tiered pause event system:**

| Tier | Speed threshold | Duration threshold | Scroll score weight |
|------|----------------|--------------------|---------------------|
| Micro-pause | < 15 px/s | 150-400 ms | Low (count clusters only) |
| Reading pause | < 10 px/s | 400 ms - 3 s | High (+15 per pause) |
| Extended pause | < 5 px/s | > 3 s | Flag for review |

In the automated pipeline, most detected "pauses" will be artifacts. Apply a
**minimum of 3 consecutive sub-threshold samples** before declaring a pause
(at 20 Hz, this means 150 ms minimum, filtering out single-sample jitter).

### 9.3 Revisit Detection

**Replace the boolean flag with structured revisit events:**

- Require > 300 ms dwell on revisit to count.
- Require > 100 px gap distance (section was meaningfully scrolled away).
- Require > 500 ms gap duration.
- Classify as simple, continued, or full backtrack.
- In the automated pipeline, revisits should not occur. If they do, they
  indicate a scroll implementation bug (overshoot/correction).

### 9.4 Dwell Normalization

**Primary:** `excess_dwell = actual_dwell - expected_dwell` where
`expected_dwell = (section_height + viewport_height) / scroll_speed`.

**Secondary:** `height_normalized_dwell = dwell / (section_height / viewport_height)`.

Report both in the `ScrollBehavior` output.

### 9.5 Speed Normalization

**Use z-score speed** (relative to page mean) for scroll score computation.
Flag sections shorter than 200 px as low-confidence for speed metrics.

### 9.6 Confound Mitigation

| Confound | Mitigation |
|----------|-----------|
| Page load delays | Wait for networkidle; re-query bboxes after scroll |
| Lazy-loaded content | Log scrollHeight per sample; flag layout shifts > 50 px |
| Sticky headers | Detect fixed/sticky elements; subtract from viewport height |
| Short sections | Flag sections < 200 px as low-confidence for speed metrics |
| Automated scroll artifacts | Filter sub-200 ms "pauses" and sub-300 ms "revisits" |

### 9.7 Future Work

1. **Human scroll capture:** Build a lightweight browser extension or use the
   Web Vitals API to capture real user scroll logs. Compare against automated
   baselines to validate which scroll signals are most informative.
2. **Content-responsive automated scrolling:** Use Foveacast saliency and D1
   section analysis to modulate scroll speed per section, creating more
   realistic TRIBE video stimuli.
3. **Cross-page normalization:** Build a scroll behavior baseline across
   multiple pages to enable meaningful cross-store comparisons.

---

## References

1. Nielsen Norman Group. "Scrolling and Attention." nngroup.com/articles/scrolling-and-attention/ (2018, updated 2020).
2. Nielsen Norman Group. "Scrolling and Attention -- Eye-Tracking Research" (2024). Finding: 57% / 17% / 26% attention distribution; non-linear scrolling correlates with 45% higher intent.
3. Biedert, R. et al. "Understanding Gaze and Scrolling Strategies in Text Consumption Tasks." Microsoft Research (2015). microsoft.com/en-us/research/publication/understanding-gaze-scrolling-strategies-text-consumption-tasks/
4. Leppanen, I. et al. "Attention in Motion: Using Scroll Tracking to Measure the Dynamics of Preferential Choice." *Management Science* (2026). users.aalto.fi/~ileppane/Scroll_Tracking.pdf
5. Smadja, U. et al. "Understanding Reader Backtracking Behavior in Online News Articles." *WWW Conference* (2019). dl.acm.org/doi/abs/10.1145/3308558.3313571
6. Yi, X. & Hong, L. "Beyond Clicks: Dwell Time for Personalization." *RecSys* (2014). hongliangjie.com/publications/recsys2014.pdf
7. Kim, Y. et al. "Modeling Dwell Time to Predict Click-level Satisfaction." *WSDM* (2014). Microsoft Research.
8. Reeder, R.W. & Maxion, R.A. "User Interface Dependability through Goal-Error Prevention." *DSN* (2006).
9. Mancas, M. & Le Meur, O. "Memorability of Natural Scenes: The Role of Attention." *ICIP* (2013). Context for saliency-attention relationship.
10. agr.studio. "Website Jumps While Scrolling? Causes and Fixes." agr.studio/blog/website-jumps-while-scrolling/
