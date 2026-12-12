# Research: Improving Element Importance Classification

> **Status:** Research document. Not a spec; intended to inform improvements to `human/capture/d1_classify.py` and the broader element scoring pipeline.
>
> **Date:** December 2026.
>
> **Context:** Our pipeline classifies interactive elements (buttons, links, CTAs) by importance. Whop funnel elements get `importance_prob=1.0` automatically via `whop_enrich.py`. Everything else goes through Liquid AI's d1 vision model, which looks at a cropped section screenshot with the element outlined in red and answers "Is this element important for a purchase decision? YES/NO" plus a 1-5 conversion score. Default fallback is `importance_prob=0.5`, `conversion_score=3`. This document surveys the design space for doing this better.

---

## 1. Decision-Only Models vs. Generative LLM Confidence

### 1.1 How d1 Works

Liquid AI's d1 is a decision model that returns calibrated probabilities with zero output tokens [1][2]. Instead of generating text and parsing "YES, 4" from free-form output, d1 evaluates a situation and returns a probability distribution across a fixed outcome set in a single forward pass. It supports three primitives:

- **Noul**: a probability from 0.0 to 1.0 for a yes/no question.
- **Choice**: a probability distribution over named options, plus a confidence value.
- **Score**: a probability-weighted position on an ordered rubric (e.g., 1-5).

The API endpoint is `https://api.liquid.ai/decisions/v1/systemone` and uses the model name `d1:free` (or `d1-3b` for the open-weight variant) [3]. d1-3b can return a decision in approximately 8 milliseconds [4].

### 1.2 Calibrated Probability vs. Parsed Confidence

Our current `d1_classify.py` uses d1 as a generative model via chat completions, parsing "YES/NO, N" from text. This discards d1's core advantage. We map "YES" to `importance_prob=0.9` and "NO" to `0.2` -- arbitrary thresholds with no calibration guarantee.

A calibrated model means its stated probability matches empirical frequency: if d1 says 0.73, roughly 73% of elements scored 0.73 should actually be important [1]. Generative LLM token-level logprobs measure confidence in the *next token*, not in the underlying judgment. Temperature and prompt phrasing shift logprobs without changing actual certainty, and generative models are poorly calibrated on classification tasks [5].

### 1.3 Recommendation: Use the Decision API

Switch from `chat/completions` to `decisions/v1/systemone` with two typed questions:

```python
questions = [
    {
        "type": "noul",
        "question": "Is this element important for a purchase decision?",
        # Returns: float in [0.0, 1.0]
    },
    {
        "type": "score",
        "question": "How critical is this element to the conversion flow?",
        "scale": ["1 - decorative only", "2 - informational", "3 - supportive",
                  "4 - important for decision", "5 - directly enables purchase"],
        # Returns: float in [1.0, 5.0], probability-weighted
    },
]
```

Benefits: (a) the returned probability IS the importance_prob, no parsing needed; (b) no output tokens billed; (c) latency drops from ~1-2 seconds to ~8-50ms per element; (d) no schema errors or retry logic for malformed responses.

---

## 2. Vision-Language Models for UI Element Understanding

### 2.1 State of the Art

Several specialized models have been developed for understanding UI elements in screenshots:

**CogAgent** (Tsinghua/Zhipu, 2024) [6]: An 18B-parameter VLM (11B visual + 7B language) with a dual-branch encoder for GUI understanding. Supports 1120x1120 resolution. CogAgent can locate, describe, and reason about UI elements across web, mobile, and desktop platforms. It uses cross-attention between a low-resolution global view and high-resolution local patches.

**SeeClick** (2024) [7]: Enhances VLMs with GUI-specific pretraining for direct element localization. SeeClick treats GUI grounding as the core capability: given an instruction, it outputs coordinates of the target element. Works across iOS, Android, macOS, Windows, and web.

**Ferret-UI** (Apple, 2024) [8]: A multimodal LLM tailored for mobile UI understanding with referring, grounding, and reasoning capabilities. Ferret-UI 2 extends this to universal UI understanding across iPhone, Android, iPad, web, and AppleTV. Achieves 76% on UIBert's Referring Expression Comprehension task in zero-shot settings.

**UIBert** (Google, 2021) [9]: A transformer jointly pretrained on UI screenshots and view hierarchies (the DOM/accessibility tree equivalent for mobile). Provides a benchmark for referring expression comprehension in UIs.

**Falcon-UI** (2024) [10]: Focuses on understanding GUI *before* following user instructions, emphasizing element-level comprehension as a prerequisite for action.

### 2.2 Relevance and Why We Use d1

These models solve a harder problem (action grounding) than ours (binary importance classification). But they show that: (a) UI-specific pretraining matters because UIs have unusual visual properties; (b) resolution is critical -- our 240x320 crops may lose text legibility; (c) dual-branch architectures (global + local patches) help, relevant to our crop-vs-context question (Section 6).

d1 is not a GUI specialist, but it has calibrated decision outputs, vision capability, and is fast/cheap. If accuracy becomes a bottleneck, fine-tuning d1-3b on labeled data (Section 4) is more practical than self-hosting an 18B GUI model.

---

## 3. Prompt Engineering for Element Classification

### 3.1 Current Prompt

Our current prompt asks two questions in one shot:

```
Look at the element outlined in red.
1. Is this element important for a visitor trying to make a purchase decision? Answer YES or NO.
2. On a scale of 1-5, how critical is this element to the conversion flow? Answer with just the number.
Format: YES/NO, N
```

### 3.2 Problems with the Current Prompt

1. **"Important for a purchase decision" is ambiguous.** A "Terms of Service" link is important legally but not for the decision itself. A product description is important for decision-making but is not interactive. The prompt does not specify what "important" means for an interactive element.

2. **The two questions are redundant.** If the model says NO to question 1, what does a conversion score of 3 mean? The YES/NO and 1-5 scale measure overlapping constructs without a clear decision rule for combining them.

3. **No grounding in what purchase elements look like.** The prompt gives no examples of what counts as important vs. unimportant.

4. **The red bounding box is the only visual cue.** The model must infer element function from a small visual region. Text inside the box may be illegible at 240x320 resolution.

### 3.3 Improved Prompt Design

For the decision API (Noul primitive), provide richer context:

```
You are classifying an interactive element on an e-commerce product page.
The element is outlined in red in the image.

An element is IMPORTANT if a visitor who wants to purchase would need to
see, read, or click it to complete their buying decision. Examples:
- IMPORTANT: "Add to Cart", "Buy Now", "See pricing", plan selection
  buttons, "Start free trial", checkout links, pricing toggles.
- NOT IMPORTANT: social media links, navigation menu items, footer links,
  "Share" buttons, language selectors, cookie consent buttons, login links
  (unless login is required to purchase), decorative elements.

Is this element important for completing a purchase?
```

For the Score primitive, use an anchored rubric:

```
Rate this element's role in the conversion flow:
1 = Decorative or site-wide navigation (logo, footer, social links)
2 = Informational but not purchase-related (blog links, about page, FAQ toggle)
3 = Supports the purchase decision indirectly (reviews, testimonials, feature list)
4 = Directly influences the purchase decision (pricing toggle, plan comparison, feature details)
5 = Required to complete a purchase (checkout button, add-to-cart, plan selector)
```

### 3.4 Few-Shot Anchoring

If using the generative API as a fallback, include 2-3 examples in the prompt:

```
Example 1: A "Subscribe Monthly - $19/mo" button → YES, 5
Example 2: A "Follow us on Twitter" link → NO, 1
Example 3: A "Read 47 reviews" link → YES, 3
```

Few-shot examples reduce variance in edge cases and anchor the model's internal scale.

---

## 4. Ground Truth for Element Importance

### 4.1 The Core Challenge

We have no labeled dataset of "important vs. unimportant interactive elements on e-commerce pages." Without ground truth, we cannot measure whether d1's classification accuracy is 60% or 95%, and we cannot improve it systematically.

### 4.2 Approaches to Building Ground Truth

**Approach A: Click-through rate (CTR) from Whop analytics.**
Elements users click during purchase sessions are definitionally important. Whop's funnel API gives conversion events but not element-level clicks (unverified whether Whop exposes click heatmaps). Limitation: low-CTR elements can still be important (trust badges are *read* not clicked).

**Approach B: A/B test lift data.**
Removing an element and measuring conversion change is the strongest causal signal but expensive. Practical variant: use our fix loop's before/after benchmark scores as a quasi-experimental signal.

**Approach C: Human annotation.**
Show annotators a screenshot with one element highlighted; ask for a 1-5 importance rating. 500-1000 labeled elements across 50-100 pages is a reasonable starting dataset. Sources: the team, Prolific/MTurk, or Whop creators.

**Approach D: Agent behavioral signal.**
From swarm runs (Deliverable 2b), elements that agents click in 80%+ of successful purchase runs are behaviorally important. Cheap to extract from existing logs.

**Approach E: Heuristic pseudo-labels.**
Combine weak signals (Whop match, CTA keywords, button tag, contrast, footer position) as noisy labels for a first iteration, then bootstrap with human corrections (active learning).

### 4.3 Recommended Strategy

Start with a combination of C (human annotation, 500 elements) and D (agent behavioral signals from swarm runs). Use E (heuristic pseudo-labels) to pre-label and speed up human annotation. Reserve A/B lift data for validation of the final system.

---

## 5. Class Imbalance

### 5.1 The Problem

On a typical e-commerce page, the ratio of unimportant to important interactive elements is roughly 5:1 to 10:1. A page might have 30-50 interactive elements (navigation links, footer links, social buttons, cookie consent, language selectors, etc.) but only 3-6 that matter for purchase (CTA buttons, plan selectors, pricing toggles, checkout links).

A naive classifier that always predicts "not important" would achieve 80-90% accuracy while being completely useless.

### 5.2 Why This Matters for d1

d1's calibrated probabilities should handle class imbalance since calibration matches predicted probability to observed frequency [1]. However, the prompt still matters: if framing leads the model to treat "important" as the default, it will over-predict. Our current fallback of `importance_prob=0.5` already biases toward the middle.

### 5.3 Handling Strategies

**Prompt level:** Explicitly state that most elements are NOT important. Use 2 unimportant examples per 1 important example in few-shot prompts.

**Threshold level:** Do not threshold at 0.5. With a 5:1 class ratio, a threshold of ~0.3 may yield better precision-recall tradeoffs. Since false negatives (missing a CTA) are costlier than false positives, err on recall.

**Evaluation level:** Report precision, recall, and F1 for the "important" class. Use precision-recall AUC rather than ROC AUC [11].

**Data level (if fine-tuning):** Oversample important elements or use focal loss. For d1-3b fine-tuning, standard class-weight adjustments apply.

---

## 6. Crop Strategy: Section Crops vs. Full-Page Context

### 6.1 Current Approach

We crop the full-page screenshot into per-section images at 240x320 (Foveacast resolution) and draw a red bounding box around the target element. The model sees one section with one highlighted element.

### 6.2 What Context Does the Model Need?

Full-page screenshots preserve layout but shrink elements below legibility. Element-only crops preserve text but lose context. **Parent-container crops** (element + surrounding context) offer the best balance and improved labeling accuracy in VLM evaluations [12][13].

### 6.3 Context Signals That Affect Importance

An element's importance depends on context that may not be visible in a section crop:

| Context signal | Visible in section crop? | Visible in full page? |
|---|---|---|
| Element text ("Buy Now" vs. "Learn More") | Yes, if resolution is sufficient | Harder to read |
| Visual weight (size, color contrast) | Yes | Yes but smaller |
| Position on page (above/below fold) | No | Yes |
| Proximity to pricing information | Sometimes | Yes |
| Whether the page has another more prominent CTA | No | Yes |
| Whether this is a primary or secondary action | Sometimes | Usually |
| Footer vs. body placement | Sometimes (depends on crop boundaries) | Yes |

### 6.4 Recommended Strategy: Two-Pass Classification

1. **Fast pass (section crop):** Use the current approach with improved prompts. This catches obvious cases: CTA keywords in text, footer placement, social link patterns.
2. **Uncertain cases (full-page thumbnail + element highlight):** For elements where d1 returns `importance_prob` between 0.3 and 0.7, re-classify with a full-page thumbnail (640x960 or higher) with the element highlighted. This provides global context for ambiguous cases.

The two-pass approach keeps the common case fast (most elements are obviously important or obviously not) while spending extra compute only on the hard cases.

Alternatively, include a text description of context alongside the crop: "This element is in section 'Pricing Block', below the fold. The page has 3 other buttons: 'Subscribe Monthly', 'Subscribe Yearly', 'Start Free Trial'." This gives layout context without a full-page image.

---

## 7. Multi-Question Scoring Design

### 7.1 Current Design: YES/NO + 1-5 Scale

Our current approach asks two questions and gets two signals:
- Binary: is this important? (mapped to importance_prob 0.9 or 0.2)
- Ordinal: conversion score 1-5

The binary question drives the importance_prob; the score provides granularity. But they overlap: an element scored 1 on the conversion scale should always be "NO" on importance.

### 7.2 Alternatives

**Option A: Single calibrated probability (recommended for primary signal).**
Use d1's Noul primitive for one question: "Is this element important for purchase?" The returned probability IS the importance score. No parsing, no arbitrary mapping.

- Pro: simplest, fastest, directly calibrated.
- Con: loses the distinction between "important for decision-making" (e.g., reviews) and "required for purchase" (e.g., checkout button).

**Option B: Single ordinal Score (recommended for secondary signal).**
Use d1's Score primitive with the 5-point anchored rubric from Section 3.3. The returned value is a probability-weighted float in [1.0, 5.0].

- Pro: more nuanced than binary; maps directly to conversion_score.
- Con: ordinal scales are harder to calibrate than binary.

**Option C: Pairwise ranking.**
Present element pairs and ask "Which is more important for purchase?" Aggregate with Bradley-Terry. Pro: relative judgments are more reliable. Con: O(n^2) comparisons; impractical for 30+ elements unless sampled.

**Option D: Multi-label role classification.**
Classify the element's role: `["purchase_action", "decision_support", "navigation", "social", "decorative"]`. Pro: richer signal. Con: more complex than needed if the pipeline only uses a single importance threshold.

### 7.3 Recommendation

Use **Option A (Noul)** as the primary signal for `importance_prob` and **Option B (Score)** as the secondary signal for `conversion_score`. Drop the current two-question-in-one-prompt approach. If the decision API is unavailable, fall back to the generative prompt with the improved anchored rubric from Section 3.3.

The two signals serve different downstream purposes:
- `importance_prob` drives the gaze-on-CTA detection (Phase 2.3 in human-benchmarking.md): only elements above an importance threshold are checked for gaze overlap.
- `conversion_score` drives the detection rules in `d1_rules.py`: "Missing Trust Near CTA" fires only for elements with `conversion_score >= 4`.

---

## 8. Error Analysis: What Gets Misclassified

### 8.1 Expected False Positive Patterns

These elements are likely to be classified as important when they are not:

| Element type | Why it fools the model | Mitigation |
|---|---|---|
| **Decorative buttons** ("Learn More", "Explore") | Button styling + action verb looks like a CTA | Keyword negative list; check if href leads to a product/checkout page |
| **Social sharing buttons** ("Share", "Tweet") | Prominent visual weight, button styling | Detect social platform URLs in href |
| **Login/Sign Up** (when not purchase-gating) | "Sign Up" overlaps with CTA keywords | Check if the page already shows pricing without login |
| **Newsletter subscribe** | "Subscribe" is a CTA keyword | Check if the input field is for email, not plan selection |
| **"Add to Wishlist" / "Save"** | Action verb + product context | Detect wishlist/save patterns in text or href |
| **Chat/support widgets** | Prominent, often floating, visually distinct | Detect chat widget patterns (z-index, fixed positioning) |

### 8.2 Expected False Negative Patterns

These elements are likely to be classified as unimportant when they are:

| Element type | Why it gets missed | Mitigation |
|---|---|---|
| **Pricing toggles** (monthly/yearly) | Small, subtle, looks like a tab | Detect toggle/switch patterns near pricing text |
| **Plan selection radio buttons** | Visually modest, not button-shaped | Check if the element is inside a pricing/plan section |
| **"See all features" / comparison expanders** | Looks informational, not transactional | Check if it gates information needed for plan selection |
| **Quantity selectors** | Small input, not visually prominent | Detect number inputs near add-to-cart |
| **Coupon/promo code fields** | Input field, not a button | Detect "coupon", "promo", "discount" keywords nearby |
| **Free trial CTAs with muted styling** | Low visual contrast despite high conversion value | Cross-reference with Whop plan data (has_trial flag) |

### 8.3 Error Analysis Strategy

After building the labeled dataset (Section 4): (1) confusion matrix by element type and by page section; (2) calibration plot -- bin elements by d1 probability and plot actual importance rate per bin; (3) failure case clustering -- embed misclassified element screenshots with CLIP and cluster to find systematic visual patterns.

---

## 9. Ensemble with Heuristic Signals

### 9.1 Available Heuristic Signals

Beyond d1's vision classification, we already have or can cheaply compute:

| Signal | Source | Strength |
|---|---|---|
| Whop funnel URL match | `whop_enrich.py` | Perfect precision for matched elements |
| CTA keyword match | `d1_rules.py` (`_CTA_KEYWORDS`) | High precision, moderate recall |
| Element tag + ARIA role | DOM extraction | Buttons are more likely important than links |
| Bounding box size | `elements.py` | Larger elements are more likely CTAs |
| Visual contrast ratio | Computable from screenshot crop | High-contrast elements are designed to be noticed |
| Vertical position on page | `bbox.y` relative to page height | Above-fold elements are more likely primary CTAs |
| Section semantic type | `d1_semantic.py` (`has_pricing`, etc.) | Elements in pricing sections are more likely conversion-relevant |
| href target analysis | URL patterns | `/checkout`, `/plans`, `/pricing` = likely important |

### 9.2 Ensemble Strategy

Combine d1's calibrated probability with heuristic signals using a simple weighted sum or a small logistic regression:

```python
features = [
    d1_importance_prob,          # 0.0 - 1.0, from decision API
    is_whop_funnel,              # 0 or 1
    has_cta_keyword,             # 0 or 1
    is_button_tag,               # 0 or 1
    bbox_area_percentile,        # 0.0 - 1.0
    is_above_fold,               # 0 or 1
    section_has_pricing,         # 0 or 1
    href_matches_purchase_url,   # 0 or 1
]
# Logistic regression trained on labeled data, or:
# Simple weighted sum with hand-tuned weights as a starting point
```

The logistic regression (trained on 500+ labeled elements from Section 4) will learn to trust d1 when confident and lean on heuristics when uncertain.

### 9.3 Confidence Thresholding

| d1 probability | Action | Rationale |
|---|---|---|
| >= 0.8 | Classify as important | High confidence, trust the model |
| 0.3 - 0.8 | Use ensemble score | Uncertain; heuristics help disambiguate |
| < 0.3 | Classify as unimportant | High confidence in the negative |

For elements in the uncertain band, the ensemble score replaces d1's raw probability as the final `importance_prob`.

---

## 10. Summary of Recommendations

### Immediate (no labeled data needed)

1. **Switch to the decision API.** Replace `chat/completions` with `decisions/v1/systemone` using Noul for importance and Score for conversion rating. This gives calibrated probabilities, eliminates parsing, and reduces latency by 20-50x.

2. **Improve the prompt.** Use the anchored rubric from Section 3.3 with explicit examples of important and unimportant elements. State that most elements are NOT important (set the prior).

3. **Add heuristic signals.** Compute CTA keyword match, section semantic type, element position, and href analysis. Use a weighted sum with d1 probability as the primary signal.

4. **Implement confidence thresholding.** Use the three-tier system from Section 9.3 instead of a single cutoff.

### Short-term (requires 1-2 days of labeling)

5. **Build a labeled dataset.** Annotate 500+ elements across 50+ pages using human judgment plus agent behavioral signals from swarm runs. Use heuristic pseudo-labels to speed up annotation.

6. **Train the ensemble.** Fit a logistic regression on the labeled data combining d1 probability with heuristic features.

7. **Run error analysis.** Identify systematic failure patterns and add targeted heuristic rules for the most common error types (Section 8).

### Medium-term (requires labeled data + fine-tuning infrastructure)

8. **Fine-tune d1-3b.** If the open-weight d1-3b supports fine-tuning, train on the labeled dataset for the specific task of UI element importance classification.

9. **Two-pass classification.** For uncertain elements, re-classify with full-page context (Section 6.4).

10. **Pairwise validation.** For high-stakes pages (Whop checkout flows), use pairwise ranking to validate the importance ordering and catch systematic biases.

---

## References

- [1] [Liquid AI Releases d1](https://www.marktechpost.com/2026/09/29/liquid-ai-releases-d1-a-decision-model-that-returns-calibrated-probabilities-with-zero-output-tokens/). MarkTechPost, Sep 2026.
- [2] [d1 Makes Decisions Without Generating a Token](https://alphasignal.ai/news/liquid-ai-s-d1-makes-decisions-without-generating-a-single-token). AlphaSignal, 2026.
- [3] [Liquid d1 Adds Vision](https://rohitai.com/blog/liquid-d1-vision-decision-model-api-guide). RohitAI, 2026.
- [4] [d1-3B: Decisions in 8ms](https://alphasignal.ai/news/liquid-ai-s-d1-3b-makes-structured-ai-decisions-in-8-milliseconds-without). AlphaSignal, 2026.
- [5] ProbabilityBench. arXiv:2610.17016, 2026.
- [6] [CogAgent: A VLM for GUI Agents](https://www.researchgate.net/publication/384235870). 2024.
- [7] SeeClick: GUI Grounding for Visual GUI Agents. 2024.
- [8] [Ferret-UI: Grounded Mobile UI Understanding](https://arxiv.org/abs/2404.05719). ECCV 2024.
- [9] UIBert: Generic Multimodal Representations for UI Understanding. IJCAI 2021.
- [10] [Falcon-UI](https://arxiv.org/html/2412.09362v1). 2024.
- [11] Saito & Rehmsmeier. PR plots vs ROC under imbalance. PLOS ONE, 2015.
- [12] [Agent visual testing: cropped diffs](https://uiverify.ai/blog/agent-visual-testing-cropped-diff). UI Verify, 2026.
- [13] [What AI sees in your screenshot](https://shotcanvas.app/blog/what-ai-sees-in-a-screenshot). ShotCanvas, 2026.
