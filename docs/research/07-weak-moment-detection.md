# Research 07: Improving Weak Moment Detection Accuracy

**Date:** 2026-12-12
**Status:** Research / Proposal
**Scope:** Human benchmarking pipeline — `human/analysis/weak_moments.py`, `human/config.py`, `human/analysis/detections/tribe_rules.py`

---

## 1. Background

The human benchmarking pipeline detects "weak moments" — time intervals where
brain composite z-score patterns suggest cognitive friction, disengagement, or
value perception failure. The detector scans four composite timeseries
(attention, engagement, reward, decision) derived from TRIBE v2 cortical vertex
predictions, z-scored across time and Gaussian-smoothed.

The current implementation (`weak_moments.py`) identifies contiguous runs where
any composite drops below a z-score threshold of -1.0 for at least 2
consecutive seconds. Each run is then classified into one of six named
patterns based on the mean z-scores within the window.

**Current pattern definitions:**

| Pattern | Condition | Interpretation |
|---|---|---|
| `all_low` | All four composites < -1.0 | Dead zone — nothing registers |
| `decision_high_all_others_low` | decision > 0.5, others < -1.0 | Cognitive overload |
| `reward_low_decision_high` | reward < -1.0, decision > 0.5 | Deliberating without value |
| `reward_low_attention_low` | reward < -1.0, attention < -1.0 | Disengaged — skimming past |
| `engagement_low_attention_normal` | engagement < -1.0, attention >= -1.0 | Not processing visual detail |
| `attention_low_others_normal` | attention < -1.0, engagement >= -1.0, reward >= -1.0 | Focus drifted |

This document investigates whether these thresholds, durations, and pattern
definitions are well-calibrated and proposes improvements.

---

## 2. Z-Score Threshold Calibration

### 2.1 What the Literature Uses

Z-score thresholds vary considerably across neuroimaging and neurofeedback
domains:

**fMRI statistical parametric mapping.** Standard practice uses z > 2.3
(p < 0.01) or z > 3.09 (p < 0.001) as voxelwise thresholds for detecting
significant activation, combined with cluster-extent corrections to control
family-wise error rate. These thresholds are for detecting *real activation
above noise*, not for detecting *suppression relative to a session baseline*
— a different question. ([Brett, Random Fields Tutorial](https://matthew-brett.github.io/teaching/random_fields.html); [MRC CBU Wiki](https://imaging.mrc-cbu.cam.ac.uk/imaging/PrinciplesRandomFields))

**Z-score neurofeedback.** Clinical z-score neurofeedback systems typically
set initial thresholds at +/- 2.0 SD from a normative database, with some
protocols tightening to +/- 1.5 SD as patients improve. A 2025 technical
report on z-score neurofeedback for cognitive dysfunction used initial
thresholds of +/- 2.0 SD. For real-time reward triggering, z > 1.5 is used to
capture the top ~7% of a participant's own distribution. ([Cureus 2025](https://assets.cureus.com/uploads/technical_report/pdf/338182/20250320-265143-bmr0aq.pdf))

**EEG cognitive state classification.** Recent work (2024) uses
individualized alpha power thresholds to classify 6-second windows into low,
optimal, and high cognitive load states, typically with thresholds set at
+/- 1.0 to 1.5 SD from a personalized baseline.

### 2.2 Analysis of Our Thresholds

Our current thresholds and what they capture in terms of a standard normal:

| Threshold | z-score | % of distribution below | Expected false trigger rate (single composite) |
|---|---|---|---|
| `_LOW` | -1.0 | 15.87% | ~16% of timepoints |
| `_HIGH` | +0.5 | 69.15% (above) | ~31% are above this |
| `_MOD` (tribe_rules) | -0.3 | 38.21% | ~38% of timepoints |
| Decision spike | +1.5 | 93.32% (above) | ~7% are above this |
| Reward crash | -1.5 | 6.68% | ~7% of timepoints |

**Findings:**

1. **The -1.0 threshold is liberal for a primary trigger.** At z < -1.0, we
   expect ~16% of timepoints to fall below threshold for any single composite,
   purely by chance in normally distributed data. With four composites and an
   OR gate (any one below triggers), the probability that *at least one*
   composite is below -1.0 at any timepoint is:
   `1 - (1 - 0.1587)^4 = 0.498` — roughly **50%** of timepoints under pure
   noise. This is unacceptably high for a detection trigger.

2. **The +0.5 threshold for "high" is very loose.** Nearly 31% of a normal
   distribution falls above z = 0.5. For multi-composite pattern matching
   (e.g., reward < -1.0 AND decision > 0.5), the joint probability under
   independence is ~5%, which is more reasonable.

3. **The 2-second minimum duration helps.** With a TR of 1.0s and Gaussian
   smoothing (sigma = 2.0s), consecutive samples are autocorrelated. The
   effective degrees of freedom are lower than the raw sample count, which
   reduces false positives from the duration filter. However, the magnitude of
   this correction depends on the autocorrelation structure.

### 2.3 Recommended Threshold Adjustments

| Parameter | Current | Recommended | Rationale |
|---|---|---|---|
| Primary trigger (`_LOW`) | -1.0 | -1.5 | Reduces single-composite false rate from 16% to 6.7%. Combined four-composite OR rate drops from ~50% to ~24%. Aligns with neurofeedback practice of +/- 1.5 to 2.0 SD. |
| "High" threshold (`_HIGH`) | +0.5 | +1.0 | Tightens the "above average" criterion. At z > 1.0, only ~16% of timepoints qualify, making multi-composite patterns more specific. |
| Moderate threshold (`_MOD`) | -0.3 | -0.5 | Current -0.3 is essentially the median neighborhood. -0.5 provides a clearer "below average" signal. |
| Reward crash | -1.5 | -2.0 | Restricts to the bottom ~2.3%, consistent with fMRI significance conventions. |

**Important caveat:** These numbers assume standard normal distributions.
Real TRIBE composite signals, after z-scoring and smoothing, may deviate from
normality (heavy tails, autocorrelation). Thresholds should be validated
empirically against labeled behavioral data before deployment. See Section 10.

---

## 3. Temporal Duration Requirements

### 3.1 Neuroscience of Cognitive State Persistence

Cognitive states are not instantaneous — they reflect sustained neural ensemble
activity with characteristic time constants:

- **Hemodynamic response function (HRF).** fMRI BOLD signal peaks ~5-6 seconds
  after neural activity onset and resolves over ~15-20 seconds. TRIBE v2
  predictions inherit this temporal smoothing. A single-TR (1s) fluctuation in
  the composite signal cannot reflect a true cognitive state change — it is
  dominated by noise or hemodynamic lag artifacts.

- **EEG attention lapses.** EEG studies of sustained attention find that
  attention lapses (alpha power increases, theta/beta ratio changes) persist
  for a minimum of 2-4 seconds before they are reliably distinguishable from
  moment-to-moment fluctuations (Braboszcz & Delorme, 2011).

- **Task-evoked cognitive load.** NASA-TLX and pupillometry studies show that
  cognitive load states are stable over windows of 5-30 seconds during task
  performance. Sub-second fluctuations are considered noise.

### 3.2 Analysis of Our 2-Second Minimum

The current minimum of 2 consecutive seconds (2 TRs at TR=1.0s) is **at the
lower boundary of plausibility**. Given that:

1. TRIBE outputs are smoothed with sigma = 2.0s Gaussian kernel, which
   already spreads the temporal footprint of each sample.
2. Hemodynamic delay is 5.0s — a "real" cognitive state change takes ~5s to
   appear in the signal.
3. A 2-TR run of z < -1.0 in smoothed data could easily arise from a single
   noise spike that gets temporally spread by the smoother.

### 3.3 Recommended Minimum Duration

**Recommended: 3.0 to 5.0 seconds (3-5 TRs).**

- 3 seconds is the minimum to distinguish a sustained state from a smoothed
  transient.
- 5 seconds provides higher specificity and aligns with the HRF rise time.
- For the "decision_spike" pattern (which may be genuinely brief), a shorter
  2-second minimum may be retained.

A graduated approach is preferable: flag 2-3 second events as "tentative" and
3+ second events as "confirmed" weak moments. This provides a soft boundary
rather than a hard cutoff.

---

## 4. Multi-Composite Pattern Validity

### 4.1 Reward Low + Decision High ("Deliberating Without Value")

**Neuroscience support: Strong.** This maps directly onto the well-documented
dlPFC-vmPFC interaction in value-based decision-making:

- The vmPFC (our "reward" composite parcels: 10r, 10v, OFC, pOFC, etc.)
  encodes subjective value. Low activation indicates the option being evaluated
  does not trigger anticipatory reward.
- The dlPFC (our "decision" composite parcels: 46, p9-46v, a9-46v, 8C, etc.)
  activates during deliberation, context-dependent valuation, and
  cognitive control.
- Research confirms that dlPFC-vmPFC interactions increase during
  difficult value-based choices even in the absence of competing reward
  outcomes (Hutcherson et al., J Neurosci 2015; Hare et al., PNAS 2009).
- A 2022 study partitioned the medial prefrontal cortex into value (vmPFC),
  confidence (mPFC), and deliberation (dmPFC) zones, showing that
  deliberation time is specifically tracked by dmPFC activity, independent of
  value signals ([Lopez-Persem et al., J Neurosci 2022](https://www.jneurosci.org/content/jneuro/42/28/5580.full.pdf)).

**Verdict:** The "reward_low_decision_high" pattern has strong neuroscientific
grounding. The interpretation "deliberating but not feeling value" is
accurate. However, the threshold combination (reward < -1.0, decision > 0.5)
is asymmetric — the decision threshold is notably lax. Tightening to
reward < -1.5, decision > 1.0 would improve specificity.

### 4.2 Attention High + Engagement Low ("Looking But Not Connecting")

This pattern (currently `engagement_low_attention_normal`) posits that the
dorsal/ventral attention networks are active while visual cortex engagement is
suppressed. This maps to a dissociation between top-down attentional control
(FEF, IPS/LIP, VIP) and bottom-up visual processing (V1-V4, MT, FFC).

**Neuroscience support: Moderate.** Top-down attention can be directed to a
spatial location without deep visual processing of the content there,
particularly during visual search or when attending to a location out of
habit. However, this dissociation is more commonly seen in multi-sensory or
divided-attention paradigms than in webpage viewing. The pattern is plausible
but the diagnostic label "not processing visual detail" should be treated as
a hypothesis rather than a certainty.

### 4.3 All Low ("Dead Zone")

**Support: Strong.** Simultaneous suppression of all four composites is
consistent with the neuroscience of mind-wandering and default mode network
(DMN) intrusion. When task-positive networks (attention, engagement, decision)
are all deactivated alongside reward, this strongly suggests the viewer has
disengaged entirely. The `tribe_rules.py` already has a separate DMN intrusion
detector that uses a similar pattern.

### 4.4 Decision Spike / Cognitive Overload

**Support: Moderate-to-Strong.** The dlPFC's role in cognitive control and
working memory is well-established. Elevated prefrontal activity with
suppressed visual and reward processing is consistent with cognitive
overload models (Sweller, 1988). However, the +1.5 threshold for "spike" is
appropriate — it captures top-7% events that are genuinely unusual.

---

## 5. Base Rate Analysis (False Positive Estimation)

### 5.1 Single-Composite Base Rates

Under a standard normal distribution with the current thresholds:

```
P(attention < -1.0) = 0.1587
P(engagement < -1.0) = 0.1587
P(reward < -1.0) = 0.1587
P(decision < -1.0) = 0.1587

P(any one below -1.0) = 1 - (1 - 0.1587)^4 = 0.498
P(any one below -1.5) = 1 - (1 - 0.0668)^4 = 0.242
P(any one below -2.0) = 1 - (1 - 0.0228)^4 = 0.088
```

### 5.2 Multi-Composite Pattern Base Rates

Assuming independence between composites (a simplifying assumption — real
composites share vertex neighborhoods and may be correlated):

| Pattern | Condition | Joint probability | Expected frequency |
|---|---|---|---|
| `all_low` | 4 composites < -1.0 | 0.1587^4 = 0.063% | 1 in 1,578 TRs |
| `reward_low_decision_high` | rew < -1.0, dec > 0.5 | 0.1587 * 0.3085 = 4.9% | 1 in 20 TRs |
| `reward_low_attention_low` | rew < -1.0, att < -1.0 | 0.1587^2 = 2.5% | 1 in 40 TRs |
| `engagement_low_att_normal` | eng < -1.0, att >= -1.0 | 0.1587 * 0.8413 = 13.4% | 1 in 7.5 TRs |
| `attention_low_others_normal` | att < -1.0, eng >= -1.0, rew >= -1.0 | 0.1587 * 0.8413^2 = 11.2% | 1 in 9 TRs |
| `decision_high_all_others_low` | dec > 0.5, 3 others < -1.0 | 0.3085 * 0.1587^3 = 0.12% | 1 in 814 TRs |

**Key concern:** The `engagement_low_attention_normal` and
`attention_low_others_normal` patterns have very high base rates (~11-13% of
timepoints) under the null hypothesis. Even with a 2-second minimum duration,
these patterns will fire frequently on noise. With the recommended -1.5
threshold, the base rates drop to ~2-4%, which is more acceptable.

### 5.3 Duration Correction

Consecutive timepoints are correlated after Gaussian smoothing. For a smoothing
kernel with sigma = 2.0s, the effective autocorrelation length is approximately
2 * sigma = 4 seconds. The probability of seeing N consecutive sub-threshold
samples is approximately:

```
P(run of N) ≈ P(single) * P(single)^(N/tau_eff)
```

where `tau_eff` is the effective independence interval (~4s). For a 2-TR run
at TR=1.0s, the correction factor is modest (~P^0.5). For a 5-TR run, the
factor is stronger (~P^1.25). This further supports increasing the minimum
duration.

---

## 6. Adjacent Moment Merging

### 6.1 The Problem

When two weak moments of the same pattern type are separated by a single
timestep (1 TR = 1 second) where the signal briefly rises above threshold,
they appear as separate events. Given Gaussian smoothing with sigma = 2s,
a 1-TR gap is well within the temporal uncertainty of the signal.

### 6.2 Recommendation: Merge with a Gap Tolerance

**Merge adjacent weak moments of the same pattern type if separated by
<= 2 TRs (2 seconds).**

Rationale:
- The smoothing kernel has FWHM = 2.355 * sigma = ~4.7 seconds. A 1-2 TR gap
  is within the temporal blur of the kernel and cannot be meaningfully resolved.
- Merging reduces fragmentation and produces more interpretable results.
- The merged moment's composite means should be recomputed across the full
  span (including the gap TRs).

Implementation sketch:
```python
def merge_adjacent(moments: list[WeakMoment], gap_tolerance_s: float = 2.0) -> list[WeakMoment]:
    if not moments:
        return []
    merged = [moments[0]]
    for m in moments[1:]:
        prev = merged[-1]
        if m.pattern == prev.pattern and (m.start_s - prev.end_s) <= gap_tolerance_s:
            # Merge: extend previous moment, recompute means
            merged[-1] = WeakMoment(
                pattern=prev.pattern,
                start_s=prev.start_s,
                end_s=m.end_s,
                section_idx=prev.section_idx,
                diagnosis=prev.diagnosis,
                composites={k: (prev.composites[k] + m.composites[k]) / 2 for k in prev.composites},
            )
        else:
            merged.append(m)
    return merged
```

### 6.3 Cross-Pattern Merging

Moments of *different* pattern types should **not** be merged, even if
adjacent. They represent distinct cognitive states and should be reported
separately. However, if one subsumes another (e.g., `all_low` absorbs an
adjacent `attention_low_others_normal`), the more severe pattern should take
precedence.

---

## 7. Severity Scoring

### 7.1 Why Not All Weak Moments Are Equal

A moment where attention drops to z = -1.1 for 2 seconds is qualitatively
different from one where attention drops to z = -2.5 for 8 seconds. The
current implementation treats them identically. We need a severity score.

### 7.2 Proposed Severity Model

Severity should be a composite of three factors:

**Depth:** How far below threshold the composites fall.
```
depth_score = mean(max(0, threshold - composite_z) for each composite) / abs(threshold)
```
This normalizes depth relative to the threshold. A composite at -2.0 with
threshold -1.0 has depth_score contribution of 1.0; at -1.5, it is 0.5.

**Duration:** How long the moment persists, normalized to the minimum.
```
duration_score = min(1.0, (duration_s - min_duration) / max_expected_duration)
```
Where `max_expected_duration` is a soft cap (e.g., 15 seconds — longer events
are all maximally severe for duration purposes).

**Rate of change (onset sharpness):** A sudden drop is more concerning than a
gradual decline, as it suggests a discrete cognitive event rather than slow
fatigue.
```
onset_rate = (composite_z[start] - composite_z[start - lookback]) / lookback_s
```
Normalized to [0, 1] where rapid negative slopes score higher.

**Combined severity:**
```
severity = 0.5 * depth_score + 0.3 * duration_score + 0.2 * onset_sharpness
```

Mapped to categories:
- 0.0 - 0.3: `mild` — marginal threshold crossing, short duration
- 0.3 - 0.6: `moderate` — clear signal suppression
- 0.6 - 1.0: `severe` — deep, sustained, or sharp-onset event

### 7.3 Integration with Existing Code

The `WeakMoment` dataclass should gain two fields:
```python
severity_score: float  # 0.0 to 1.0
severity_label: Literal["mild", "moderate", "severe"]
```

The `tribe_rules.py` detections already use a `severity` field ("warning",
"critical") on `UxDetection`. The weak moment severity should inform this:
severe weak moments should escalate their associated UX detections to
"critical".

---

## 8. Comparison to Other Cognitive Load Detection Methods

### 8.1 NASA-TLX (Subjective)

The NASA Task Load Index is a subjective workload assessment with six
subscales (mental demand, physical demand, temporal demand, performance, effort,
frustration). It has good test-retest reliability in both younger and older
adults ([Grier, 2015](https://pdfs.semanticscholar.org/d823/2ecca5ea8a79081b6094968cb92f8a71517b.pdf)).

**Comparison to our approach:**
- NASA-TLX requires explicit participant responses (post-task questionnaire).
  Our pipeline operates passively with no participant awareness.
- NASA-TLX measures perceived load; our composites measure neural correlates.
  These can diverge — people may report low effort while their brains show
  high prefrontal activation (unconscious processing).
- NASA-TLX provides a single retrospective score; our pipeline provides a
  continuous timeseries with temporal resolution.
- **Validation use:** NASA-TLX could serve as a coarse validation target for
  our overall session-level scores, but cannot validate moment-level
  detections.

### 8.2 Pupillometry

Pupil dilation correlates with cognitive load, arousal, and effort. Task-evoked
pupillary responses (TEPRs) are well-validated markers of cognitive processing
demand ([Beatty & Lucero-Wagoner, 2000](https://arxiv.org/pdf/2303.12757)).

**Comparison:**
- Temporal resolution: pupillometry operates at 60-1000 Hz, far exceeding our
  1 Hz composite timeseries. It could detect sub-second load fluctuations.
- Specificity: pupillometry reflects arousal and effort but cannot distinguish
  *which* cognitive system is loaded (attention vs. decision vs. reward).
  Our four-composite approach provides this decomposition.
- Practical constraint: pupillometry requires eye-tracking hardware. Our
  pipeline uses video-to-brain prediction (TRIBE v2) from standard video.
- **Validation use:** Pupil dilation during specific page sections could
  validate whether our "decision_high" and "cognitive_overload" patterns
  correspond to genuine load increases.

### 8.3 EEG Alpha/Theta Ratio

The theta/beta or theta/alpha ratio from frontal EEG is a standard
neurofeedback metric for attention and cognitive engagement. Increased frontal
theta (4-8 Hz) relative to alpha (8-12 Hz) or beta (12-30 Hz) indicates
higher cognitive load or attentional allocation. Studies use this ratio with
thresholds of +/- 1.0 to 1.5 SD from baseline.

**Comparison:**
- EEG alpha/theta provides real-time cortical measures with millisecond
  resolution but requires electrode placement and is susceptible to
  movement artifacts.
- Our TRIBE-based composites approximate fMRI-like spatial resolution from
  video, trading temporal resolution for spatial specificity and practical
  convenience.
- Both approaches face the same fundamental challenge: defining what
  constitutes a "significant" deviation from baseline.
- **Validation use:** EEG theta/beta ratio changes at weak moment timepoints
  would be strong validation evidence. This requires simultaneous EEG
  recording during the benchmark session, which could be a future
  validation study design.

### 8.4 Summary Table

| Method | Temporal res. | Spatial info | Practical burden | Decomposition |
|---|---|---|---|---|
| Our pipeline (TRIBE composites) | ~1 Hz | 4 cortical composites | Low (video only) | Attention, engagement, reward, decision |
| NASA-TLX | Post-task | None | Low (questionnaire) | 6 subscales (subjective) |
| Pupillometry | 60-1000 Hz | None (single metric) | Medium (eye tracker) | Arousal/effort only |
| EEG alpha/theta | ~250 Hz | Electrode-level | High (EEG cap) | Frontal engagement, parietal attention |
| Traditional fMRI | ~0.5-1 Hz | Voxelwise | Very high (scanner) | Full brain decomposition |

---

## 9. The Synthetic Data Problem

### 9.1 Current Situation

When TRIBE v2 inference fails or is unavailable (no GPU), the pipeline falls
back to synthetic data: randomly generated normal vertices. The composites
extracted from this data are z-scored random noise. Because the z-scoring
normalizes them to mean=0, std=1, they *look* like real composite signals and
will trigger weak moment detections at exactly the base rates computed in
Section 5.

**Every weak moment detected on synthetic data is a false positive by
definition.** There is no brain signal — only noise shaped to look like one.

### 9.2 Current Mitigation

The `tribe_rules.py` already applies a confidence discount: `confidence=0.5`
for all detections on synthetic data. However, this is insufficient because:

1. The weak moments are still detected and included in the report.
2. Downstream consumers (behavior profiles, UX detections, section scoring)
   may not propagate the confidence flag correctly.
3. Users see "weak moment" labels on sections that have no real brain data
   backing them.

### 9.3 Recommended Approach

**Tier 1: Flag at the source.** Add a `synthetic: bool` field to the
`WeakMoment` dataclass. Set it based on whether real TRIBE data was used.

**Tier 2: Suppress low-confidence detections.** On synthetic data, raise all
thresholds by 1.0 SD (e.g., trigger at z < -2.0 instead of -1.0). This
reduces the false positive rate from ~50% to ~9% per timepoint, limiting
noise detections to only the most extreme (and therefore most random) events.

**Tier 3: Quarantine in reporting.** Synthetic-data weak moments should
appear in a separate "unverified" section of the output, clearly labeled as
"detected on synthetic brain data — these patterns are not validated." They
should not contribute to section scores, severity rankings, or top-level
recommendations.

**Tier 4: Statistical gating.** Compute the expected number of weak moments
under the null (noise) hypothesis for the given session duration and
thresholds. Only report weak moments that exceed this expected count,
effectively applying a session-level significance test. For example, in a
30-second session with TR=1.0s:
```
expected_moments_noise = session_duration * P(trigger) * P(run >= min_duration)
```
If the observed count does not significantly exceed this expectation (e.g.,
using a Poisson test), suppress all detections.

---

## 10. Validation Strategy

### 10.1 The Core Problem

Weak moment detection currently has no behavioral ground truth. We detect
neural patterns and *interpret* them as cognitive friction, but we have not
verified that these patterns correspond to observable user behavior.

### 10.2 Proposed Validation Approach

**Level 1: Synthetic data null distribution (immediate, no new data).**
Run the detector on 1,000 synthetic sessions of varying lengths. Characterize
the false positive distribution: how many weak moments per minute, what
patterns, what durations. Use this as a null model. Any detection on real
data must exceed the null expectation to be considered meaningful.

**Level 2: Scroll behavior concordance (available now).**
The pipeline already captures scroll behavior (speed, dwell time, pauses,
revisits). Weak moments should correlate with scroll behavior anomalies:
- `all_low` and `reward_low_attention_low` should coincide with fast-scroll
  or quick-exit signals.
- `reward_low_decision_high` should coincide with pause/slow-reading signals
  (the user is deliberating).
- `decision_high_all_others_low` should coincide with revisit behavior
  (the user scrolls back to re-read).

Measure the concordance rate between weak moment patterns and their expected
scroll behaviors. A concordance rate significantly above chance (adjusted for
base rates) validates the detection.

**Level 3: Gaze-brain concordance (available now).**
Foveacast saliency maps predict where users look. During `attention_low`
moments, Foveacast-predicted fixation density should be lower (or more
dispersed) than during normal attention periods. During `engagement_low`
moments, visual ROI engagement should drop.

**Level 4: User action ground truth (requires instrumented study).**
Record actual user interactions (clicks, form fills, cart additions,
abandonment) alongside brain composites. Weak moments preceding abandonment
are validated true positives. Weak moments in sessions with successful
conversion are either false positives or moments that were overcome.

**Level 5: A/B test validation (gold standard, requires deployment).**
Identify the most common weak moment patterns and their page locations.
Create page variants that specifically address the diagnosed friction (e.g.,
simplify a section flagged as `decision_high_all_others_low`). If the
variant reduces both the weak moment detection rate AND improves behavioral
metrics (conversion, time-on-page), the detection is validated end-to-end.

---

## 11. Recommendations Summary

### 11.1 Threshold Tuning

| Change | From | To | Priority |
|---|---|---|---|
| Primary trigger threshold | -1.0 | -1.5 | **High** |
| "High" composite threshold | +0.5 | +1.0 | **High** |
| Moderate threshold (_MOD) | -0.3 | -0.5 | Medium |
| Reward crash threshold | -1.5 | -2.0 | Medium |

### 11.2 Minimum Duration

- Increase default from 2.0s to **3.0s** for most patterns.
- Retain 2.0s for `decision_spike`-class patterns (brief cognitive events).
- Add a "tentative" label for 2-3s events and "confirmed" for 3s+ events.

### 11.3 Severity Scoring

- Implement three-factor severity: depth (50%), duration (30%), onset
  sharpness (20%).
- Add `severity_score: float` and `severity_label` to `WeakMoment`.
- Use severity to gate downstream UX detection severity levels.

### 11.4 Adjacent Moment Merging

- Merge same-pattern moments separated by <= 2 TRs.
- Recompute composite means across the merged span.
- Do not merge across different pattern types.

### 11.5 Synthetic Data Handling

- Add `synthetic: bool` to `WeakMoment`.
- Raise thresholds by 1.0 SD on synthetic data.
- Quarantine synthetic detections in a separate report section.
- Implement session-level statistical gating against the null distribution.

### 11.6 Validation Roadmap

1. **Immediate:** Null distribution characterization from synthetic runs.
2. **Short-term:** Scroll behavior and gaze concordance analysis on existing
   real data.
3. **Medium-term:** Instrumented user studies with interaction logging.
4. **Long-term:** A/B test validation of weak-moment-driven page fixes.

---

## 12. References

1. Braboszcz, C. & Delorme, A. (2011). Lost in thoughts: Neural markers of low alertness during mind wandering. *NeuroImage*, 54(4), 3040-3047.
2. Sweller, J. (1988). Cognitive load during problem solving: Effects on learning. *Cognitive Science*, 12(2), 257-285.
3. Hare, T. A., Camerer, C. F., & Rangel, A. (2009). Self-control in decision-making involves modulation of the vmPFC valuation system. *Science*, 324(5927), 646-648.
4. Hutcherson, C. A., Bushong, B., & Rangel, A. (2015). A neurocomputational model of altruistic choice and its implications. *Neuron*, 87(2), 451-462.
5. Lopez-Persem, A., Bastin, J., Bhatt, M., et al. (2022). Value, confidence, deliberation: a functional partition of the medial prefrontal cortex. *J Neurosci*, 42(28), 5580-5592.
6. Beatty, J. & Lucero-Wagoner, B. (2000). The pupillary system. In *Handbook of Psychophysiology* (2nd ed.), Cambridge University Press.
7. Grier, R. A. (2015). How high is high? A meta-analysis of NASA-TLX global workload scores. *Proc. Human Factors and Ergonomics Society*, 59(1), 1727-1731.
8. Hart, S. G. & Staveland, L. E. (1988). Development of NASA-TLX. In *Human Mental Workload*, North-Holland.
9. Brett, M. (n.d.). Thresholding with random field theory. https://matthew-brett.github.io/teaching/random_fields.html
10. Cureus (2025). Technical report on z-score neurofeedback for cognitive dysfunction. https://assets.cureus.com/uploads/technical_report/pdf/338182/
