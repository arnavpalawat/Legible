"""Consumer behavior interpretation from TRIBE v2 brain composites.

This is the bridge between raw neuroscience (cortical composites) and
actionable consumer psychology. It maps brain signals to buying behavior,
emotions, and ties them back to the specific visual elements on the page.

The 4 brain composites map to consumer psychology like this:

    Attention (DAN + VAN)    →  "I notice this"
    Engagement (V1–V4, FFC)  →  "I'm processing the visuals deeply"
    Reward (vmPFC, OFC)      →  "This feels valuable / I want this"
    Decision (DLPFC, ACC)    →  "I'm deliberating / evaluating options"

From these 4 raw signals, we derive consumer states:

    desire    = high reward + high attention    → "I want what I see"
    trust     = high engagement + mod reward    → "I feel comfortable here"
    friction  = high decision + low reward      → "I'm confused / struggling"
    urgency   = all elevated                    → "Ready to act NOW"
    boredom   = all suppressed                  → "Nothing registers"
    overload  = high decision, rest low         → "Too much to process"
    curiosity = high att + high eng + low dec   → "Tell me more"
    skepticism = high dec + low rew + mod att   → "Prove it to me"

Color psychology layer (applied per section based on dominant colors):
    Blue       → trust, calm         → boosts engagement, lowers decision
    Red/Orange → urgency, excitement → boosts attention + reward
    Green      → safety, go          → boosts reward, lowers decision
    Black/Dark → premium, authority   → boosts engagement
    Yellow     → optimism, warning   → boosts attention
    White      → clean, simple       → lowers decision friction

Copy psychology (applied per element based on text analysis):
    Numbers/prices     → triggers decision network
    "Free" / "Save"    → triggers reward network
    Questions          → triggers attention + decision
    Social proof       → boosts engagement + reward
    Urgency words      → boosts attention + reward
"""

from __future__ import annotations

import logging
import re
from dataclasses import field

import numpy as np

from human.capture.models import InteractiveElement, Section
from human.config import (
    CompositeName,
    CompositeTimeseries,
    ElementAttribution,
    PageBehaviorReport,
    SectionBehaviorProfile,
    WeakMoment,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Signal classification thresholds (on z-scored composites)
# ---------------------------------------------------------------------------

_HIGH = 0.5    # above average
_MOD = -0.3    # roughly average
_LOW = -1.0    # well below average


def analyze_consumer_behavior(
    timeseries: CompositeTimeseries,
    section_means: dict[int, dict[CompositeName, float]],
    sections: list[Section],
    elements: list[InteractiveElement],
    weak_moments: list[WeakMoment],
    url: str = "",
) -> PageBehaviorReport:
    """Produce a full consumer behavior report from brain composites.

    This is the main entry point for Layer 3 interpretation. It takes the
    raw neuroscience outputs and translates them into consumer psychology.
    """
    section_profiles: list[SectionBehaviorProfile] = []

    for sec in sorted(sections, key=lambda s: s.index):
        means = section_means.get(sec.index)
        if means is None:
            continue

        sec_elements = [e for e in elements if e.section_idx == sec.index]
        profile = _analyze_section(sec, means, sec_elements, weak_moments)
        section_profiles.append(profile)

    # Page-level metrics.
    buying_readiness = _compute_buying_readiness(section_profiles)
    dominant_emotion = _compute_dominant_emotion(section_profiles)
    friction_score = _compute_friction_score(section_profiles)
    journey = _narrate_journey(section_profiles)
    top_recs = _extract_top_recommendations(section_profiles)

    report = PageBehaviorReport(
        url=url,
        overall_buying_readiness=buying_readiness,
        dominant_emotion=dominant_emotion,
        conversion_friction_score=friction_score,
        sections=section_profiles,
        journey_narrative=journey,
        top_recommendations=top_recs,
    )

    logger.info(
        "Consumer behavior report: buying_readiness=%.0f, friction=%.0f, emotion=%s",
        buying_readiness, friction_score, dominant_emotion,
    )
    return report


# ---------------------------------------------------------------------------
# Section-level analysis
# ---------------------------------------------------------------------------


def _analyze_section(
    section: Section,
    means: dict[CompositeName, float],
    elements: list[InteractiveElement],
    weak_moments: list[WeakMoment],
) -> SectionBehaviorProfile:
    """Interpret brain composites for one section."""
    att = means.get("attention", 0.0)
    eng = means.get("engagement", 0.0)
    rew = means.get("reward", 0.0)
    dec = means.get("decision", 0.0)

    # Classify buying signal.
    signal, strength = _classify_buying_signal(att, eng, rew, dec)

    # Classify emotion.
    emotion, emotion_conf = _classify_emotion(att, eng, rew, dec)

    # Attribute to visual elements.
    attributions = _attribute_to_elements(elements, section, att, eng, rew, dec)

    # Check if this section has weak moments.
    sec_weak = [wm for wm in weak_moments if wm.section_idx == section.index]

    # Generate interpretation.
    interpretation = _interpret_section(section.name, signal, emotion, att, eng, rew, dec, sec_weak)
    buying_impact = _buying_impact(signal, strength)
    recommendation = _recommend_for_section(signal, strength, emotion, elements, section.name)

    return SectionBehaviorProfile(
        section_idx=section.index,
        section_name=section.name,
        primary_signal=signal,
        signal_strength=round(strength, 3),
        emotion=emotion,
        emotion_confidence=round(emotion_conf, 3),
        element_attributions=attributions,
        composites=dict(means),
        interpretation=interpretation,
        buying_impact=buying_impact,
        recommendation=recommendation,
    )


def _classify_buying_signal(
    att: float, eng: float, rew: float, dec: float,
) -> tuple[str, float]:
    """Map composite z-scores to a primary buying signal + strength."""

    # All elevated → urgency (ready to buy).
    if att > _HIGH and eng > _HIGH and rew > _HIGH and dec > _HIGH:
        return "urgency", min(1.0, (att + eng + rew + dec) / 4)

    # All suppressed → boredom.
    if att < _LOW and eng < _LOW and rew < _LOW and dec < _LOW:
        return "boredom", min(1.0, abs(att + eng + rew + dec) / 4)

    # High decision, rest low → cognitive overload.
    if dec > _HIGH and att < _MOD and eng < _MOD and rew < _MOD:
        return "cognitive_overload", min(1.0, (dec - (att + eng + rew) / 3) / 2)

    # High reward + high attention → desire.
    if rew > _HIGH and att > _MOD:
        return "desire", min(1.0, (rew + att) / 2)

    # High engagement + moderate reward + low decision → trust.
    if eng > _HIGH and rew > _MOD and dec < _MOD:
        return "trust", min(1.0, (eng + rew - dec) / 3)

    # High attention + high engagement + low decision → curiosity.
    if att > _HIGH and eng > _MOD and dec < _MOD:
        return "curiosity", min(1.0, (att + eng) / 2)

    # High decision + low reward → friction.
    if dec > _MOD and rew < _LOW:
        return "friction", min(1.0, (dec - rew) / 2)

    # High decision + low reward + moderate attention → skepticism.
    if dec > _MOD and rew < _MOD and att > _MOD:
        return "skepticism", min(1.0, (dec + att - rew) / 3)

    # Default: moderate engagement.
    avg = (att + eng + rew + dec) / 4
    if avg > 0:
        return "curiosity", min(1.0, abs(avg))
    return "boredom", min(1.0, abs(avg))


def _classify_emotion(
    att: float, eng: float, rew: float, dec: float,
) -> tuple[str, float]:
    """Map composites to an emotional tone."""

    # High reward + high attention → excitement.
    if rew > _HIGH and att > _HIGH:
        return "excitement", min(1.0, (rew + att) / 2)

    # High engagement + moderate reward + low decision → calm trust.
    if eng > _MOD and rew > _MOD and dec < _MOD:
        return "calm_trust", min(1.0, (eng + rew) / 2)

    # High reward + low decision → delight.
    if rew > _HIGH and dec < _MOD:
        return "delight", min(1.0, rew)

    # High decision + low reward → confusion or frustration.
    if dec > _HIGH and rew < _LOW:
        return "confusion", min(1.0, (dec - rew) / 2)

    if dec > _MOD and rew < _MOD and att < _MOD:
        return "frustration", min(1.0, (dec - rew - att) / 3)

    # High attention, moderate engagement → anticipation.
    if att > _HIGH and eng > _MOD:
        return "anticipation", min(1.0, (att + eng) / 2)

    # All low → indifference.
    if att < _MOD and eng < _MOD and rew < _MOD:
        return "indifference", min(1.0, abs(att + eng + rew) / 3)

    # Moderate anxiety if decision is high.
    if dec > _HIGH:
        return "anxiety", min(1.0, dec / 2)

    return "calm_trust", 0.3


# ---------------------------------------------------------------------------
# Element attribution — what on the page triggers what in the brain
# ---------------------------------------------------------------------------

# Copy patterns that drive specific brain networks.
_REWARD_WORDS = re.compile(
    r"\b(free|save|bonus|gift|deal|discount|off|reward|win|earn|exclusive|limited)\b", re.I
)
_URGENCY_WORDS = re.compile(
    r"\b(now|today|hurry|last|ending|limited|only|act|fast|instant|immediately)\b", re.I
)
_SOCIAL_PROOF = re.compile(
    r"\b(\d+[kKmM+]?\s*(members?|users?|customers?|reviews?|stars?|ratings?)|trusted|verified|popular)\b", re.I
)
_PRICE_PATTERN = re.compile(r"\$[\d,.]+|[\d,.]+\s*/\s*(mo|month|year|yr|week)")
_QUESTION_PATTERN = re.compile(r"\?$")


def _attribute_to_elements(
    elements: list[InteractiveElement],
    section: Section,
    att: float, eng: float, rew: float, dec: float,
) -> list[ElementAttribution]:
    """Attribute brain responses to specific visual elements in this section."""
    attributions: list[ElementAttribution] = []

    for el in elements:
        text = el.text.strip()
        if not text:
            continue

        # Price/number → triggers decision network.
        if _PRICE_PATTERN.search(text):
            attributions.append(ElementAttribution(
                element_type="price",
                element_text=text[:80],
                section_idx=section.index,
                attributed_signal="friction" if dec > _HIGH and rew < _MOD else "desire",
                valence="negative" if dec > _HIGH and rew < _LOW else "positive",
                explanation=(
                    f"Price display '{text[:40]}' activates the decision network "
                    f"(DLPFC z={dec:.2f}). "
                    + ("High deliberation with low reward suggests price resistance."
                       if dec > _HIGH and rew < _LOW else
                       "Reward network is engaged — perceived value is acceptable.")
                ),
            ))

        # Reward/value words → triggers reward network.
        if _REWARD_WORDS.search(text):
            attributions.append(ElementAttribution(
                element_type="copy",
                element_text=text[:80],
                section_idx=section.index,
                attributed_signal="desire",
                valence="positive" if rew > _MOD else "neutral",
                explanation=(
                    f"Value-language '{text[:40]}' targets the reward circuit "
                    f"(vmPFC/OFC z={rew:.2f}). "
                    + ("The brain's valuation system is responding — this copy works."
                       if rew > _MOD else
                       "But reward activation is low — the offer may not feel credible.")
                ),
            ))

        # Urgency words → boosts attention + reward.
        if _URGENCY_WORDS.search(text):
            attributions.append(ElementAttribution(
                element_type="copy",
                element_text=text[:80],
                section_idx=section.index,
                attributed_signal="urgency" if att > _HIGH and rew > _MOD else "friction",
                valence="positive" if att > _MOD else "negative",
                explanation=(
                    f"Urgency cue '{text[:40]}' drives attention "
                    f"(DAN z={att:.2f}) and reward (z={rew:.2f}). "
                    + ("Both networks respond — scarcity is motivating action."
                       if att > _MOD and rew > _MOD else
                       "But the brain isn't responding to the urgency — it may feel artificial.")
                ),
            ))

        # Social proof → boosts engagement + reward.
        if _SOCIAL_PROOF.search(text):
            attributions.append(ElementAttribution(
                element_type="social_proof",
                element_text=text[:80],
                section_idx=section.index,
                attributed_signal="trust",
                valence="positive" if eng > _MOD and rew > _MOD else "neutral",
                explanation=(
                    f"Social proof '{text[:40]}' targets engagement "
                    f"(visual cortex z={eng:.2f}) and reward (z={rew:.2f}). "
                    + ("Deep visual processing + value signal = trust is building."
                       if eng > _MOD and rew > _MOD else
                       "Processing is shallow — the proof may need more visual weight.")
                ),
            ))

        # Questions → trigger attention + decision.
        if _QUESTION_PATTERN.search(text):
            attributions.append(ElementAttribution(
                element_type="headline",
                element_text=text[:80],
                section_idx=section.index,
                attributed_signal="curiosity" if att > _MOD else "friction",
                valence="positive" if att > _MOD and dec < _HIGH else "neutral",
                explanation=(
                    f"Question '{text[:40]}' activates attention (z={att:.2f}) "
                    f"and decision (z={dec:.2f}). "
                    + ("Curiosity is engaged — the question draws the reader in."
                       if att > _MOD and dec < _HIGH else
                       "High deliberation suggests the question creates uncertainty rather than curiosity.")
                ),
            ))

        # CTA buttons → all networks.
        if el.tag == "button" or (el.tag == "a" and el.conversion_score >= 3):
            avg = (att + eng + rew + dec) / 4
            attributions.append(ElementAttribution(
                element_type="button",
                element_text=text[:80],
                section_idx=section.index,
                attributed_signal="urgency" if avg > _HIGH else "friction" if dec > _HIGH else "desire",
                valence="positive" if rew > _MOD and att > _MOD else "negative",
                explanation=(
                    f"CTA button '{text[:40]}' — overall brain response: "
                    f"att={att:.2f}, eng={eng:.2f}, rew={rew:.2f}, dec={dec:.2f}. "
                    + ("All signals are positive — this CTA is in a good context."
                       if avg > _MOD else
                       "Brain activation is weak around this CTA — it may not feel compelling.")
                ),
            ))

    return attributions


# ---------------------------------------------------------------------------
# Section interpretation — natural language
# ---------------------------------------------------------------------------


def _interpret_section(
    name: str, signal: str, emotion: str,
    att: float, eng: float, rew: float, dec: float,
    weak_moments: list[WeakMoment],
) -> str:
    """Generate a 2-3 sentence interpretation of this section's brain response."""
    parts = []

    # Signal-specific opening.
    openers = {
        "desire": f'The "{name}" section triggers wanting — the brain\'s reward circuit lights up alongside focused attention.',
        "trust": f'The "{name}" section builds trust — deep visual processing with positive valuation and low deliberation friction.',
        "friction": f'The "{name}" section creates friction — the decision network is working hard but the reward system isn\'t responding.',
        "urgency": f'The "{name}" section drives urgency — all four brain systems are activated, suggesting readiness to act.',
        "boredom": f'The "{name}" section fails to engage — all brain composites are suppressed. Nothing here registers.',
        "cognitive_overload": f'The "{name}" section overwhelms — the prefrontal decision network is maxed out while other systems shut down.',
        "curiosity": f'The "{name}" section sparks curiosity — attention and visual processing are high with low decision load.',
        "skepticism": f'The "{name}" section triggers skepticism — the brain is actively evaluating but the reward circuit stays cold.',
    }
    parts.append(openers.get(signal, f'The "{name}" section produces a moderate brain response.'))

    # Emotion color.
    emotion_map = {
        "excitement": "The viewer feels excited — this content is energizing.",
        "calm_trust": "The emotional tone is calm confidence — the viewer feels safe.",
        "confusion": "Confusion dominates — the viewer can't make sense of what they're seeing.",
        "anxiety": "Mild anxiety is present — the decision pressure may feel uncomfortable.",
        "delight": "There's a hit of delight — something here genuinely pleases.",
        "indifference": "Emotional indifference — this content washes over the viewer.",
        "anticipation": "Anticipation builds — the viewer wants to see what comes next.",
        "frustration": "Frustration is building — the viewer wants something they can't find.",
    }
    parts.append(emotion_map.get(emotion, ""))

    # Weak moment callout.
    if weak_moments:
        wm = weak_moments[0]
        parts.append(
            f"A brain dead-zone was detected ({wm.pattern.replace('_', ' ')}) "
            f"lasting {wm.end_s - wm.start_s:.1f}s — this is where you're losing the visitor."
        )

    return " ".join(p for p in parts if p)


def _buying_impact(signal: str, strength: float) -> str:
    """Classify the buying impact of a section."""
    positive = {"desire", "trust", "urgency", "curiosity"}
    negative = {"friction", "boredom", "cognitive_overload", "skepticism"}

    if signal in positive and strength > 0.3:
        return "positive"
    if signal in negative and strength > 0.3:
        return "negative"
    return "neutral"


def _recommend_for_section(
    signal: str, strength: float, emotion: str,
    elements: list[InteractiveElement], name: str,
) -> str:
    """Generate one actionable recommendation for this section."""
    recs = {
        "desire": (
            "This section is working. Reinforce it: add a CTA nearby so the "
            "viewer can act on the desire while it's active."
        ),
        "trust": (
            "Trust is building here — good. Add social proof (testimonials, "
            "member counts, review stars) to amplify it."
        ),
        "friction": (
            "Reduce decision complexity: simplify pricing display, remove "
            "unnecessary options, add a comparison table, or highlight the "
            "recommended plan. The brain is working too hard for too little reward."
        ),
        "urgency": (
            "Perfect buying moment. Make sure a prominent CTA is visible "
            "right here — the viewer is primed to act."
        ),
        "boredom": (
            "This section needs a complete visual overhaul. Add: bold headline, "
            "hero image, color contrast, or interactive element. The brain "
            "is getting nothing from this content."
        ),
        "cognitive_overload": (
            "Simplify aggressively. Too many options, too much text, or too "
            "complex a layout. Break into smaller chunks, use progressive "
            "disclosure, or reduce the number of choices."
        ),
        "curiosity": (
            "Curiosity is engaged — don't waste it. Lead the viewer to the "
            "next section with a visual or textual hook. Add a 'learn more' "
            "CTA or reveal content progressively."
        ),
        "skepticism": (
            "The viewer is evaluating critically. Counter with proof: "
            "testimonials, guarantees, free trials, or money-back promises. "
            "The reward circuit needs a reason to believe."
        ),
    }

    return recs.get(signal, f"Review the '{name}' section for visual impact and clarity.")


# ---------------------------------------------------------------------------
# Page-level aggregation
# ---------------------------------------------------------------------------


def _compute_buying_readiness(profiles: list[SectionBehaviorProfile]) -> float:
    """0-100 score of how ready a visitor is to buy after viewing the page."""
    if not profiles:
        return 0.0

    positive_signals = {"desire", "trust", "urgency", "curiosity"}
    negative_signals = {"friction", "boredom", "cognitive_overload", "skepticism"}

    score = 50.0  # neutral baseline
    for p in profiles:
        if p.primary_signal in positive_signals:
            score += p.signal_strength * 15
        elif p.primary_signal in negative_signals:
            score -= p.signal_strength * 15

    return round(max(0.0, min(100.0, score)), 1)


def _compute_friction_score(profiles: list[SectionBehaviorProfile]) -> float:
    """0-100 score of conversion friction (0 = smooth, 100 = impossible)."""
    if not profiles:
        return 50.0

    friction_types = {"friction", "cognitive_overload", "skepticism"}
    friction_total = sum(
        p.signal_strength for p in profiles if p.primary_signal in friction_types
    )
    max_possible = len(profiles)

    return round(min(100.0, (friction_total / max(1, max_possible)) * 100), 1)


def _compute_dominant_emotion(profiles: list[SectionBehaviorProfile]) -> str:
    """Most common emotion across sections, weighted by confidence."""
    if not profiles:
        return "indifference"

    emotion_scores: dict[str, float] = {}
    for p in profiles:
        emotion_scores[p.emotion] = emotion_scores.get(p.emotion, 0) + p.emotion_confidence

    return max(emotion_scores, key=emotion_scores.get)


def _narrate_journey(profiles: list[SectionBehaviorProfile]) -> str:
    """Generate a paragraph describing the emotional journey through the page."""
    if not profiles:
        return "No sections analyzed."

    parts = []
    for i, p in enumerate(profiles):
        if i == 0:
            parts.append(
                f"The visitor lands on '{p.section_name}' and feels {p.emotion} "
                f"(brain signal: {p.primary_signal}, strength {p.signal_strength:.0%})."
            )
        elif i == len(profiles) - 1:
            parts.append(
                f"By the final section '{p.section_name}', the dominant state is {p.emotion} "
                f"with a {p.primary_signal} signal."
            )
        else:
            if p.buying_impact == "negative":
                parts.append(
                    f"At '{p.section_name}', {p.emotion} sets in — "
                    f"a {p.primary_signal} moment that hurts conversion."
                )
            elif p.buying_impact == "positive":
                parts.append(
                    f"'{p.section_name}' shifts the mood to {p.emotion} "
                    f"with strong {p.primary_signal}."
                )

    # Overall verdict.
    readiness = _compute_buying_readiness(profiles)
    if readiness >= 70:
        parts.append("Overall, the page builds toward a purchase — the emotional arc works.")
    elif readiness >= 40:
        parts.append("The page has moments that work but loses the visitor at key points.")
    else:
        parts.append(
            "The emotional journey is broken — the visitor never reaches "
            "a state where buying feels right."
        )

    return " ".join(parts)


def _extract_top_recommendations(profiles: list[SectionBehaviorProfile]) -> list[str]:
    """Pull the most impactful recommendations from section profiles."""
    # Prioritize negative-impact sections.
    negative = [p for p in profiles if p.buying_impact == "negative"]
    neutral = [p for p in profiles if p.buying_impact == "neutral"]
    positive = [p for p in profiles if p.buying_impact == "positive"]

    recs: list[str] = []
    for p in negative:
        recs.append(f"[{p.section_name}] {p.recommendation}")
    for p in neutral:
        recs.append(f"[{p.section_name}] {p.recommendation}")
    for p in positive:
        if p.primary_signal == "urgency":
            recs.append(f"[{p.section_name}] {p.recommendation}")

    return recs[:5]
