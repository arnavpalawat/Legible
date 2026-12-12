# TRIBE v2 Detectable Problems

Brain-composite detections that require TRIBE v2 running on GPU. These use the four composites extracted from TRIBE's 20,484 cortical vertices:

- **Attention** — DAN + VAN + control networks (focused + stimulus-driven + executive attention)
- **Engagement** — Visual cortex V1-V4, MT/MST, FFC, PHA (sensory processing intensity)
- **Reward** — vmPFC/OFC valuation circuit (cortical proxy for subcortical reward)
- **Decision** — DLPFC + ACC (executive control + conflict monitoring)

## TRIBE-Only Detections

### 1. Decision Conflict (Choice Paralysis)

**Signal:** High ACC + high DLPFC + low vmPFC/Reward.

The brain is working hard to decide (conflict monitoring active, executive control engaged) but not experiencing value from any option. This is the neural fingerprint of being stuck — not just "too many options" visually, but the subjective experience of paralysis.

**Fix direction:** Reduce options, highlight a recommended choice, add comparison table.

### 2. Trust Deficit

**Signal:** High anterior insula + DLPFC + suppressed vmPFC.

The brain is processing perceived unfairness or risk while deliberating, without experiencing reward. The page triggers "something is wrong" circuitry without activating trust.

**Fix direction:** Add trust signals near CTA, show refund policy, add security badges, include verifiable social proof.

### 3. Reward Anticipation Failure

**Signal:** Flat vmPFC/OFC during product image/video viewing.

The product presentation fails to trigger anticipatory reward — the dopamine-mediated "I want this" response that precedes purchase intent. High-quality professional product photos activate reward centers more strongly than low-quality images.

**Fix direction:** Upgrade product imagery, add lifestyle context, show product in use, add video.

### 4. Cognitive Overload Spike

**Signal:** Sudden DLPFC spike + Engagement drop + ACC elevation.

The brain hits its processing ceiling at a specific scroll position and starts disengaging. This triple signature pinpoints the *exact moment* overload occurs — far more actionable than "this page is cluttered."

**Fix direction:** Simplify the section where the spike occurs, reduce information density, break into progressive disclosure.

### 5. Attention Network Exhaustion

**Signal:** DAN+VAN high at scroll start, decays faster than expected over page duration.

Attention is a depletable resource. If the page front-loads attentional demands (complex hero, animations, auto-playing video), users arrive at below-fold conversion content with depleted attention budgets. Different from positional scroll decay — this is *neural resource depletion*.

**Fix direction:** Reduce above-fold complexity, move conversion-critical content higher, add visual breathing room.

### 6. Emotional Flatline

**Signal:** Visual cortex (Engagement composite) at baseline throughout the page scroll.

The page generates no visual engagement or arousal response. The brain isn't finding anything worth processing deeply. Research shows emotionally engaging pages generate ~79% purchase intent vs 21% for flat pages.

**Fix direction:** Add visual interest, improve imagery, introduce design variation between sections, use color and contrast strategically.

### 7. Price Pain Response

**Signal:** Insula spike when price scrolls into view + no proportional vmPFC increase.

The "pain of paying" is not being offset by perceived value. The vmPFC encodes willingness-to-pay; the insula mediates price-related pain. The balance between them predicts purchase probability.

**Fix direction:** Reframe value proposition near price, add price anchoring, show savings, add guarantee near price.

### 8. Anchoring Failure

**Signal:** No vmPFC/striatum response to crossed-out original price.

A "was $99, now $49" display that generates no vmPFC/striatum response means the anchor is being ignored — possibly because it lacks credibility or is visually disconnected from the sale price.

**Fix direction:** Make original price more prominent, place anchor immediately adjacent to sale price, add specificity ("regular price for new members").

### 9. Fake Urgency Detection

**Signal:** ACC + anterior insula activation but no vmPFC reward signal.

Genuine urgency triggers ACC (time pressure) + vmPFC (fear of missing value). Fake urgency triggers ACC (conflict) + insula (unfairness detection) with no reward. The brain distinguishes real from manufactured urgency at a neurological level.

**Fix direction:** Remove fake countdown timers, replace with genuine scarcity signals, or remove urgency entirely.

### 10. Auto-Scroll (Engagement Without Attention)

**Signal:** Visual cortex active but DAN/VAN dropped.

The user is *seeing* content (visual processing continues) but not *attending* to it (directed attention disengaged). This is the neural signature of mindless scrolling — the user hasn't bounced, but they're not shopping either.

**Fix direction:** Break the scroll pattern with a pattern interrupt, change section layout, insert interactive element, add a question or poll.

### 11. Reward Decay on Product Lists

**Signal:** vmPFC high for first 2-3 products, drops sharply with each additional product.

The reward system is habituating — each additional option provides diminishing pleasure. This pinpoints the exact number of products at which reward decay begins, giving a data-driven answer to "how many products should we show?"

**Fix direction:** Limit visible products to the pre-decay count, use "load more" for the rest, or improve differentiation between products.

### 12. Visual Expectation Violation

**Signal:** Unexpected visual cortex spike mid-page where the user should be in stable evaluation mode.

Something visually incongruent appeared — a sudden style change, inconsistent imagery, or layout break. Mid-funnel novelty signals typically indicate design inconsistency that breaks the trust-building visual rhythm.

**Fix direction:** Audit visual consistency across sections — typography, spacing, color palette, image treatment.

### 13. Post-CTA Hesitation

**Signal:** DLPFC spikes at CTA but no vmPFC resolution within 2-3 seconds.

The neural equivalent of cursor hovering over the button without clicking. The page brought the user to the decision point but hasn't provided sufficient information or reassurance to tip the decision. Precisely identifies where last-mile conversion fails.

**Fix direction:** Add reassurance text near CTA ("cancel anytime", "30-day guarantee"), show trust badges, reduce perceived risk.

### 14. Default Mode Network Intrusion

**Signal:** DMN activation increases during product page viewing.

The user's mind is wandering — they've fully disengaged from the shopping task. Distinct from low engagement (calm browsing) — DMN intrusion specifically means the brain switched from "doing" to "daydreaming."

**Fix direction:** Major page redesign needed. Content is not holding goal-directed attention. Consider entirely different page structure or content strategy.

### 15. Audio-Visual Conflict

**Signal:** Auditory and visual cortex competing rather than reinforcing.

TRIBE v2 is trimodal (video + audio + text). If a page has background music, auto-playing video, or hover sounds, TRIBE detects when the audio and visual streams fight for processing resources.

**Fix direction:** Remove auto-playing audio, ensure video audio complements visual content, or mute by default.

### 16. Section-Transition Disorientation

**Signal:** VAN spikes at section boundaries.

The ventral attention network handles unexpected/reorienting stimuli. VAN spikes at section transitions mean layout changes are forcing the brain to reorient, breaking reading flow. Catches jarring background color shifts, layout width changes, inconsistent typography between sections.

**Fix direction:** Smooth section transitions, maintain consistent layout grid, use gradual visual changes.

## Cross-Model Composites (TRIBE + Foveacast + D1)

These require all three models working together.

### 1. "Looks Good, Doesn't Convert"

- **Foveacast:** Strong saliency on product imagery, good visual hierarchy
- **TRIBE:** High Engagement + high Reward — but high Decision conflict (ACC+DLPFC) that never resolves
- **D1:** Identifies the missing information (no sizing guide, unclear shipping, absent reviews) causing the unresolvable conflict

This is the most valuable composite diagnosis. The page is beautiful and desirable, but something is *missing* that prevents the brain from closing the decision. The three models triangulate exactly what.

### 2. "Information Present but Invisible" (enhanced)

- **D1:** Trust signals, shipping info, return policy *exist* on the page
- **Foveacast:** These elements receive zero saliency at any time window
- **TRIBE:** Confirms high trust-deficit signature (insula + DLPFC without vmPFC)

The fix is repositioning existing information, not creating new content.

### 3. Dark Pattern Impact Scoring

- **D1:** Detects the *presence* of dark patterns (fake urgency, confirmshaming, hidden costs)
- **TRIBE:** Measures the *neural impact* — genuine urgency (ACC + vmPFC) vs manipulation detection (insula + DLPFC)

Provides an objective "does the brain buy it?" score for each manipulative element.

### 4. Optimal Page Length

- **Foveacast:** Saliency decay rate over page length
- **TRIBE:** Attention network exhaustion timing + DMN intrusion onset
- **D1:** Semantic content of sections where decay/exhaustion begins

Together: "this page loses users after the third feature section, at which point the brain switches to default mode."

### 5. Mobile vs Desktop Conversion Gap

- **Foveacast:** Compare saliency maps — different viewports create entirely different attention hierarchies
- **D1:** Elements semantically important but below mobile fold
- **TRIBE:** Compare neural response profiles at mobile vs desktop scroll speeds

Identifies exactly which elements are responsible for the mobile-desktop conversion gap.

## Detection Count

| Source | Count |
|--------|-------|
| TRIBE-only | 16 |
| Cross-model (requires TRIBE) | 5 |
| **Total TRIBE detections** | **21** |

Combined with the 36 Foveacast + D1 detections in the README, Legible can detect **57 distinct UX/conversion problems** across the full stack.
