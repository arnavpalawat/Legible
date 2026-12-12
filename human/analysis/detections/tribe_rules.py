"""TRIBE v2 brain-composite UX detections.

All 16 rules use the four composite signals (Attention, Engagement, Reward,
Decision) extracted from TRIBE v2's 20,484 cortical vertices.  Composites
are z-scored: 0 = average, positive = above, negative = below.

Thresholds align with consumer_behavior.py:
    _HIGH =  0.5σ    (above average)
    _MOD  = -0.3σ    (roughly average)
    _LOW  = -1.0σ    (well below average)

These detections run on real GPU data or synthetic fallback — the detection
quality is marked via confidence (1.0 for real, 0.5 for synthetic).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from human.analysis.detections import UxDetection
from human.capture.models import InteractiveElement, Section
from human.config import (
    CompositeTimeseries,
    PageBehaviorReport,
    SectionBehaviorProfile,
    WeakMoment,
)

# ---------------------------------------------------------------------------
# Thresholds (match consumer_behavior.py)
# ---------------------------------------------------------------------------

_HIGH = 0.5
_MOD = -0.3
_LOW = -1.0

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sec_means(
    section_means: dict[int, dict[str, float]], idx: int
) -> dict[str, float] | None:
    return section_means.get(idx)


def _get_section_timeseries(
    timeseries: CompositeTimeseries,
    section_assignments: np.ndarray,
    section_idx: int,
) -> dict[str, np.ndarray] | None:
    """Extract the composite arrays for timesteps assigned to a section."""
    mask = section_assignments == section_idx
    if mask.sum() < 2:
        return None
    return {
        "attention": np.asarray(timeseries.attention)[mask],
        "engagement": np.asarray(timeseries.engagement)[mask],
        "reward": np.asarray(timeseries.reward)[mask],
        "decision": np.asarray(timeseries.decision)[mask],
        "timestamps": np.asarray(timeseries.timestamps)[mask],
    }


def _has_spike(arr: np.ndarray, threshold: float = 1.5) -> bool:
    """True if any value exceeds threshold σ above the section mean."""
    if len(arr) < 3:
        return False
    return bool(np.max(arr) - np.mean(arr) > threshold)


def _decay_rate(arr: np.ndarray) -> float:
    """Linear decay rate (slope) normalized to array length. Negative = decaying."""
    if len(arr) < 3:
        return 0.0
    x = np.arange(len(arr), dtype=np.float64)
    slope = np.polyfit(x, arr.astype(np.float64), 1)[0]
    return float(slope)


# ---------------------------------------------------------------------------
# Detection functions
# ---------------------------------------------------------------------------


def detect_decision_conflict(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    **_kw,
) -> list[UxDetection]:
    """#1 Decision Conflict (Choice Paralysis) — High Decision + Low Reward."""
    out: list[UxDetection] = []
    for sec in sections:
        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        dec, rew = m.get("decision", 0), m.get("reward", 0)
        if dec > _HIGH and rew < _LOW:
            out.append(UxDetection(
                detection_id="tribe.decision_conflict",
                title="Decision Conflict (Choice Paralysis)",
                description=(
                    f"Section '{sec.name}' shows high executive deliberation "
                    "(DLPFC+ACC) with suppressed reward — the brain is working hard "
                    "to decide but finding no value in the options. Reduce choices, "
                    "highlight a recommended option, or add a comparison table."
                ),
                severity="critical",
                category="decision",
                source="tribe",
                section_idx=sec.index,
                metric=f"decision={dec:.2f}σ, reward={rew:.2f}σ",
            ))
    return out


def detect_trust_deficit(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    **_kw,
) -> list[UxDetection]:
    """#2 Trust Deficit — High Decision + Low Reward + moderate Attention."""
    out: list[UxDetection] = []
    for sec in sections:
        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        dec = m.get("decision", 0)
        rew = m.get("reward", 0)
        att = m.get("attention", 0)
        # Decision active (deliberating risk), reward suppressed (no value),
        # attention moderate+ (still engaged enough to evaluate)
        if dec > _HIGH and rew < _MOD and att > _MOD:
            out.append(UxDetection(
                detection_id="tribe.trust_deficit",
                title="Trust Deficit",
                description=(
                    f"Section '{sec.name}' triggers risk-assessment circuitry "
                    "(DLPFC) without reward activation — the brain perceives "
                    "something is wrong. Add trust signals: refund policy, "
                    "security badges, verifiable social proof."
                ),
                severity="critical",
                category="trust",
                source="tribe",
                section_idx=sec.index,
                metric=f"decision={dec:.2f}σ, reward={rew:.2f}σ, attention={att:.2f}σ",
            ))
    return out


def detect_reward_anticipation_failure(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    report: PageBehaviorReport | None = None,
    **_kw,
) -> list[UxDetection]:
    """#3 Reward Anticipation Failure — Flat Reward during product viewing."""
    out: list[UxDetection] = []
    for sec in sections:
        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        rew = m.get("reward", 0)
        eng = m.get("engagement", 0)
        # Visual engagement present but no reward response
        if eng > _MOD and abs(rew) < 0.3:
            out.append(UxDetection(
                detection_id="tribe.reward_anticipation_failure",
                title="Reward Anticipation Failure",
                description=(
                    f"Section '{sec.name}' is being visually processed but fails "
                    "to trigger anticipatory reward — the 'I want this' response "
                    "is absent. Upgrade product imagery, add lifestyle context, "
                    "show the product in use."
                ),
                severity="warning",
                category="reward",
                source="tribe",
                section_idx=sec.index,
                metric=f"reward={rew:.2f}σ, engagement={eng:.2f}σ",
            ))
    return out


def detect_cognitive_overload_spike(
    sections: list[Section],
    timeseries: CompositeTimeseries,
    section_assignments: np.ndarray,
    **_kw,
) -> list[UxDetection]:
    """#4 Cognitive Overload Spike — Sudden Decision spike + Engagement drop."""
    out: list[UxDetection] = []
    for sec in sections:
        ts = _get_section_timeseries(timeseries, section_assignments, sec.index)
        if not ts:
            continue
        dec_spike = _has_spike(ts["decision"], threshold=1.5)
        eng_drop = _decay_rate(ts["engagement"]) < -0.1
        dec_mean = float(np.mean(ts["decision"]))
        if dec_spike and eng_drop and dec_mean > _HIGH:
            out.append(UxDetection(
                detection_id="tribe.cognitive_overload_spike",
                title="Cognitive Overload Spike",
                description=(
                    f"Section '{sec.name}' shows a sudden DLPFC spike with "
                    "dropping visual engagement — the brain hit its processing "
                    "ceiling. Simplify this section: reduce information density, "
                    "break content into progressive disclosure."
                ),
                severity="critical",
                category="decision",
                source="tribe",
                section_idx=sec.index,
                metric=f"decision_mean={dec_mean:.2f}σ, engagement_slope={_decay_rate(ts['engagement']):.3f}",
            ))
    return out


def detect_attention_exhaustion(
    sections: list[Section],
    timeseries: CompositeTimeseries,
    section_assignments: np.ndarray,
    **_kw,
) -> list[UxDetection]:
    """#5 Attention Network Exhaustion — Attention decays faster than expected."""
    out: list[UxDetection] = []
    att = np.asarray(timeseries.attention)
    if len(att) < 6:
        return out

    # Check if attention decays across the full page
    first_third = att[:len(att)//3]
    last_third = att[-len(att)//3:]
    if len(first_third) < 2 or len(last_third) < 2:
        return out

    first_mean = float(np.mean(first_third))
    last_mean = float(np.mean(last_third))

    if first_mean > _HIGH and last_mean < _MOD:
        # Find which section the decay starts in
        decay_section = None
        unique_secs = sorted(set(section_assignments[section_assignments >= 0]))
        for si in unique_secs:
            sec_ts = _get_section_timeseries(timeseries, section_assignments, si)
            if sec_ts and float(np.mean(sec_ts["attention"])) < _MOD:
                decay_section = si
                break

        out.append(UxDetection(
            detection_id="tribe.attention_exhaustion",
            title="Attention Network Exhaustion",
            description=(
                "Attention networks are strong at page start but deplete "
                "significantly by page end — this is neural resource depletion, "
                "not just scroll decay. Reduce above-fold complexity, move "
                "conversion content higher, add visual breathing room."
            ),
            severity="critical",
            category="attention",
            source="tribe",
            section_idx=decay_section,
            metric=f"first_third_att={first_mean:.2f}σ, last_third_att={last_mean:.2f}σ",
        ))
    return out


def detect_emotional_flatline(
    sections: list[Section],
    timeseries: CompositeTimeseries,
    **_kw,
) -> list[UxDetection]:
    """#6 Emotional Flatline — Engagement at baseline throughout."""
    out: list[UxDetection] = []
    eng = np.asarray(timeseries.engagement)
    if len(eng) < 4:
        return out

    eng_std = float(np.std(eng))
    eng_mean = float(np.mean(eng))

    # Flat = low variance AND near zero mean
    if eng_std < 0.4 and abs(eng_mean) < 0.3:
        out.append(UxDetection(
            detection_id="tribe.emotional_flatline",
            title="Emotional Flatline",
            description=(
                "Visual cortex engagement is flat throughout the entire page — "
                "nothing triggers a visual arousal response. Research shows "
                "emotionally engaging pages generate ~79% purchase intent vs "
                "21% for flat pages. Add visual interest, improve imagery, "
                "use color and contrast strategically."
            ),
            severity="critical",
            category="engagement",
            source="tribe",
            metric=f"engagement_mean={eng_mean:.2f}σ, engagement_std={eng_std:.2f}",
        ))
    return out


def detect_price_pain(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """#7 Price Pain Response — Decision spike at price with no Reward increase."""
    out: list[UxDetection] = []
    for sec in sections:
        # Check if this section has pricing elements
        sec_els = [e for e in elements if e.section_idx == sec.index]
        has_price = any("$" in e.text or "price" in e.text.lower() for e in sec_els)
        if not has_price:
            continue

        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        dec = m.get("decision", 0)
        rew = m.get("reward", 0)
        # Decision spike (processing price) without reward offset
        if dec > _MOD and rew < _MOD:
            out.append(UxDetection(
                detection_id="tribe.price_pain",
                title="Price Pain Response",
                description=(
                    f"Section '{sec.name}' shows the 'pain of paying' — "
                    "decision circuitry activates at the price point without "
                    "proportional reward. Reframe value proposition near price, "
                    "add price anchoring, show savings, add guarantee."
                ),
                severity="critical",
                category="reward",
                source="tribe",
                section_idx=sec.index,
                metric=f"decision={dec:.2f}σ, reward={rew:.2f}σ",
            ))
    return out


def detect_anchoring_failure(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """#8 Anchoring Failure — No Reward response to crossed-out prices."""
    out: list[UxDetection] = []
    _ANCHOR_PATTERNS = {"was ", "originally", "regular price", "compare at",
                        "msrp", "retail", "list price"}
    for sec in sections:
        sec_els = [e for e in elements if e.section_idx == sec.index]
        has_anchor = any(
            any(p in e.text.lower() for p in _ANCHOR_PATTERNS)
            for e in sec_els
        )
        if not has_anchor:
            continue

        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        rew = m.get("reward", 0)
        if abs(rew) < 0.3:  # flat reward = anchor ignored
            out.append(UxDetection(
                detection_id="tribe.anchoring_failure",
                title="Anchoring Failure",
                description=(
                    f"Section '{sec.name}' has price anchoring (crossed-out "
                    "original price) but generates no reward response — the "
                    "anchor is being ignored. Make original price more prominent, "
                    "place it immediately adjacent to sale price."
                ),
                severity="warning",
                category="reward",
                source="tribe",
                section_idx=sec.index,
                metric=f"reward={rew:.2f}σ",
            ))
    return out


def detect_fake_urgency(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """#9 Fake Urgency Detection — Decision active + no Reward = manipulation detected."""
    out: list[UxDetection] = []
    _URGENCY_KEYWORDS = {"limited", "hurry", "only", "left", "countdown",
                         "expires", "last chance", "act now", "ending soon"}
    for sec in sections:
        sec_els = [e for e in elements if e.section_idx == sec.index]
        has_urgency = any(
            any(k in e.text.lower() for k in _URGENCY_KEYWORDS)
            for e in sec_els
        )
        if not has_urgency:
            continue

        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        dec = m.get("decision", 0)
        rew = m.get("reward", 0)
        # Genuine urgency: dec > HIGH AND rew > HIGH
        # Fake urgency: dec > MOD AND rew < MOD (conflict without value)
        if dec > _MOD and rew < _MOD:
            out.append(UxDetection(
                detection_id="tribe.fake_urgency",
                title="Fake Urgency Detected",
                description=(
                    f"Section '{sec.name}' has urgency elements that trigger "
                    "conflict monitoring (ACC) without reward — the brain "
                    "distinguishes real from manufactured urgency. Remove fake "
                    "countdown timers or replace with genuine scarcity signals."
                ),
                severity="critical",
                category="trust",
                source="tribe",
                section_idx=sec.index,
                metric=f"decision={dec:.2f}σ, reward={rew:.2f}σ",
            ))
    return out


def detect_auto_scroll(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    **_kw,
) -> list[UxDetection]:
    """#10 Auto-Scroll — Engagement active but Attention dropped."""
    out: list[UxDetection] = []
    for sec in sections:
        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        eng = m.get("engagement", 0)
        att = m.get("attention", 0)
        # Seeing (visual cortex active) but not attending (DAN/VAN dropped)
        if eng > _MOD and att < _LOW:
            out.append(UxDetection(
                detection_id="tribe.auto_scroll",
                title="Auto-Scroll (Mindless Scrolling)",
                description=(
                    f"Section '{sec.name}' shows visual processing without "
                    "directed attention — the neural signature of mindless "
                    "scrolling. Break the scroll pattern: change section layout, "
                    "insert an interactive element, add a question or poll."
                ),
                severity="warning",
                category="attention",
                source="tribe",
                section_idx=sec.index,
                metric=f"engagement={eng:.2f}σ, attention={att:.2f}σ",
            ))
    return out


def detect_reward_decay(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    **_kw,
) -> list[UxDetection]:
    """#11 Reward Decay on Product Lists — Reward habituates across sections."""
    out: list[UxDetection] = []
    sorted_secs = sorted(sections, key=lambda s: s.index)
    if len(sorted_secs) < 3:
        return out

    rewards = []
    for sec in sorted_secs:
        m = _sec_means(section_means, sec.index)
        if m:
            rewards.append((sec.index, m.get("reward", 0)))

    if len(rewards) < 3:
        return out

    # Check if reward peaks early then drops
    peak_idx = max(range(len(rewards)), key=lambda i: rewards[i][1])
    if peak_idx <= 1 and len(rewards) > peak_idx + 2:
        post_peak = [r[1] for r in rewards[peak_idx + 1:]]
        if all(r < rewards[peak_idx][1] * 0.3 for r in post_peak) and rewards[peak_idx][1] > _HIGH:
            decay_start_sec = rewards[peak_idx + 1][0]
            out.append(UxDetection(
                detection_id="tribe.reward_decay",
                title="Reward Decay on Product Lists",
                description=(
                    f"Reward response peaks at section {rewards[peak_idx][0]} "
                    f"then drops sharply — the reward system is habituating. "
                    "Limit visible products to the pre-decay count, use "
                    "'load more', or improve differentiation between products."
                ),
                severity="warning",
                category="reward",
                source="tribe",
                section_idx=decay_start_sec,
                metric=f"peak_reward={rewards[peak_idx][1]:.2f}σ at section {rewards[peak_idx][0]}",
            ))
    return out


def detect_visual_expectation_violation(
    sections: list[Section],
    timeseries: CompositeTimeseries,
    section_assignments: np.ndarray,
    **_kw,
) -> list[UxDetection]:
    """#12 Visual Expectation Violation — Unexpected engagement spike mid-page."""
    out: list[UxDetection] = []
    eng = np.asarray(timeseries.engagement)
    if len(eng) < 6:
        return out

    # Look for spikes in the middle third of the page
    mid_start = len(eng) // 3
    mid_end = 2 * len(eng) // 3
    mid_eng = eng[mid_start:mid_end]

    if len(mid_eng) < 3:
        return out

    overall_mean = float(np.mean(eng))
    overall_std = float(np.std(eng))
    if overall_std < 0.1:
        return out

    for i, val in enumerate(mid_eng):
        if float(val) > overall_mean + 2.0 * overall_std:
            # Find which section this falls in
            global_idx = mid_start + i
            sec_idx = int(section_assignments[global_idx]) if global_idx < len(section_assignments) else -1
            if sec_idx < 0:
                continue
            sec = next((s for s in sections if s.index == sec_idx), None)
            sec_name = sec.name if sec else f"Section {sec_idx}"
            out.append(UxDetection(
                detection_id="tribe.visual_expectation_violation",
                title="Visual Expectation Violation",
                description=(
                    f"Unexpected visual cortex spike in '{sec_name}' during "
                    "mid-page viewing — something visually incongruent appeared. "
                    "Audit visual consistency: typography, spacing, color palette, "
                    "image treatment across sections."
                ),
                severity="warning",
                category="engagement",
                source="tribe",
                section_idx=sec_idx,
                metric=f"engagement_spike={float(val):.2f}σ vs mean={overall_mean:.2f}σ",
            ))
            break  # only flag first spike
    return out


def detect_post_cta_hesitation(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """#13 Post-CTA Hesitation — High Decision at CTA section without Reward resolution."""
    out: list[UxDetection] = []
    _CTA_KEYWORDS = {"buy", "add to cart", "checkout", "subscribe", "sign up",
                     "get started", "order", "join", "enroll", "book"}
    for sec in sections:
        sec_els = [e for e in elements if e.section_idx == sec.index]
        has_cta = any(
            e.tag in ("button", "a") and any(k in e.text.lower() for k in _CTA_KEYWORDS)
            for e in sec_els
        )
        if not has_cta:
            continue

        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        dec = m.get("decision", 0)
        rew = m.get("reward", 0)
        if dec > _HIGH and rew < _MOD:
            out.append(UxDetection(
                detection_id="tribe.post_cta_hesitation",
                title="Post-CTA Hesitation",
                description=(
                    f"Section '{sec.name}' shows high deliberation at the CTA "
                    "without reward resolution — the neural equivalent of cursor "
                    "hovering. Add reassurance text near CTA ('cancel anytime', "
                    "'30-day guarantee'), show trust badges, reduce perceived risk."
                ),
                severity="critical",
                category="cta",
                source="tribe",
                section_idx=sec.index,
                metric=f"decision={dec:.2f}σ, reward={rew:.2f}σ",
            ))
    return out


def detect_dmn_intrusion(
    sections: list[Section],
    section_means: dict[int, dict[str, float]],
    **_kw,
) -> list[UxDetection]:
    """#14 Default Mode Network Intrusion — All composites near baseline (mind wandering).

    DMN intrusion manifests as suppressed task-positive networks. With 4
    composites we detect: low attention + low engagement + near-zero reward
    + low decision — the brain switched from 'doing' to 'daydreaming'.
    """
    out: list[UxDetection] = []
    for sec in sections:
        m = _sec_means(section_means, sec.index)
        if not m:
            continue
        att = m.get("attention", 0)
        eng = m.get("engagement", 0)
        rew = m.get("reward", 0)
        dec = m.get("decision", 0)
        # All task-positive networks suppressed = DMN active
        if att < _LOW and eng < _LOW and abs(rew) < 0.3 and dec < _MOD:
            out.append(UxDetection(
                detection_id="tribe.dmn_intrusion",
                title="Default Mode Network Intrusion",
                description=(
                    f"Section '{sec.name}' shows all task-positive networks "
                    "suppressed — the user's mind is wandering. This is not just "
                    "low engagement but active disengagement. Major page redesign "
                    "needed: entirely different content strategy."
                ),
                severity="critical",
                category="engagement",
                source="tribe",
                section_idx=sec.index,
                metric=f"att={att:.2f}σ, eng={eng:.2f}σ, rew={rew:.2f}σ, dec={dec:.2f}σ",
            ))
    return out


def detect_audio_visual_conflict(
    sections: list[Section],
    timeseries: CompositeTimeseries,
    section_assignments: np.ndarray,
    **_kw,
) -> list[UxDetection]:
    """#15 Audio-Visual Conflict — Engagement oscillation suggesting resource competition.

    When audio and visual cortex compete, engagement (visual cortex) shows
    high-frequency oscillation rather than steady activation.
    """
    out: list[UxDetection] = []
    for sec in sections:
        ts = _get_section_timeseries(timeseries, section_assignments, sec.index)
        if not ts or len(ts["engagement"]) < 5:
            continue

        eng = ts["engagement"]
        # Count sign changes in the derivative as a proxy for oscillation
        diff = np.diff(eng)
        sign_changes = np.sum(np.abs(np.diff(np.sign(diff))) > 0)
        osc_rate = sign_changes / max(1, len(diff) - 1)

        # High oscillation rate + moderate overall engagement
        if osc_rate > 0.6 and float(np.std(eng)) > 0.5:
            out.append(UxDetection(
                detection_id="tribe.audio_visual_conflict",
                title="Audio-Visual Conflict",
                description=(
                    f"Section '{sec.name}' shows rapid engagement oscillation — "
                    "auditory and visual cortex may be competing for processing "
                    "resources. Remove auto-playing audio, ensure video audio "
                    "complements visual content, or mute by default."
                ),
                severity="warning",
                category="engagement",
                source="tribe",
                section_idx=sec.index,
                metric=f"oscillation_rate={osc_rate:.2f}, engagement_std={float(np.std(eng)):.2f}",
            ))
    return out


def detect_section_transition_disorientation(
    sections: list[Section],
    timeseries: CompositeTimeseries,
    section_assignments: np.ndarray,
    **_kw,
) -> list[UxDetection]:
    """#16 Section-Transition Disorientation — Attention spikes at section boundaries."""
    out: list[UxDetection] = []
    att = np.asarray(timeseries.attention)
    assignments = np.asarray(section_assignments)

    if len(att) < 4:
        return out

    att_mean = float(np.mean(att))
    att_std = float(np.std(att))
    if att_std < 0.1:
        return out

    # Find section boundaries
    boundary_spikes = 0
    boundary_count = 0
    for i in range(1, len(assignments)):
        if assignments[i] != assignments[i - 1] and assignments[i] >= 0:
            boundary_count += 1
            # Check if attention spikes at this boundary (±1 timestep)
            window = att[max(0, i - 1):min(len(att), i + 2)]
            if float(np.max(window)) > att_mean + 1.5 * att_std:
                boundary_spikes += 1

    if boundary_count >= 2 and boundary_spikes / boundary_count > 0.5:
        out.append(UxDetection(
            detection_id="tribe.section_transition_disorientation",
            title="Section-Transition Disorientation",
            description=(
                f"{boundary_spikes}/{boundary_count} section transitions cause "
                "attention spikes — layout changes are forcing the brain to "
                "reorient, breaking reading flow. Smooth section transitions, "
                "maintain a consistent layout grid, use gradual visual changes."
            ),
            severity="warning",
            category="visual_hierarchy",
            source="tribe",
            metric=f"boundary_spikes={boundary_spikes}/{boundary_count}",
        ))
    return out


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

_ALL_DETECTORS = [
    detect_decision_conflict,
    detect_trust_deficit,
    detect_reward_anticipation_failure,
    detect_cognitive_overload_spike,
    detect_attention_exhaustion,
    detect_emotional_flatline,
    detect_price_pain,
    detect_anchoring_failure,
    detect_fake_urgency,
    detect_auto_scroll,
    detect_reward_decay,
    detect_visual_expectation_violation,
    detect_post_cta_hesitation,
    detect_dmn_intrusion,
    detect_audio_visual_conflict,
    detect_section_transition_disorientation,
]


def detect_all(
    sections: list[Section],
    elements: list[InteractiveElement],
    timeseries: CompositeTimeseries,
    section_means: dict[int, dict[str, float]],
    section_assignments: np.ndarray,
    report: PageBehaviorReport | None = None,
    real_tribe: bool = True,
) -> list[UxDetection]:
    """Run all 16 TRIBE-based detections.

    Parameters
    ----------
    real_tribe : bool
        If False (synthetic data), all detections get confidence=0.5.
    """
    results: list[UxDetection] = []
    kwargs = dict(
        sections=sections,
        elements=elements,
        timeseries=timeseries,
        section_means=section_means,
        section_assignments=section_assignments,
        report=report,
    )
    for fn in _ALL_DETECTORS:
        results.extend(fn(**kwargs))

    if not real_tribe:
        for det in results:
            det.confidence = 0.5

    return results
