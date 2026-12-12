"""Cross-model detections requiring TRIBE v2 + Foveacast + D1.

These 5 detections combine brain composites, gaze saliency, and semantic
analysis to diagnose problems no single model can find alone.
"""

from __future__ import annotations

import numpy as np

from human.analysis.detections import UxDetection
from human.analysis.saliency import SectionSaliency
from human.capture.models import D1SectionAnalysis, InteractiveElement, Section
from human.config import CompositeTimeseries

# Thresholds matching consumer_behavior.py
_HIGH = 0.5
_MOD = -0.3
_LOW = -1.0


def _w(sal: SectionSaliency, window: str):
    return sal.windows.get(window)


def detect_looks_good_doesnt_convert(
    sections: list[Section],
    saliency: list[SectionSaliency],
    section_means: dict[int, dict[str, float]],
    d1_analyses: list[D1SectionAnalysis],
    **_kw,
) -> list[UxDetection]:
    """'Looks Good, Doesn't Convert' — Strong gaze + high reward + unresolved decision.

    The page is beautiful and desirable, but something is *missing* that
    prevents the brain from closing the decision. The three models
    triangulate exactly what.
    """
    out: list[UxDetection] = []
    d1_map = {a.section_idx: a for a in d1_analyses}

    for sal in saliency:
        m = section_means.get(sal.section_idx)
        d1 = d1_map.get(sal.section_idx)
        if not m:
            continue

        # Foveacast: good visual attention
        w3 = _w(sal, "3s")
        if not w3 or w3.mean < 0.1:
            continue

        # TRIBE: high engagement + reward but unresolved decision
        eng = m.get("engagement", 0)
        rew = m.get("reward", 0)
        dec = m.get("decision", 0)

        if eng > _MOD and rew > _MOD and dec > _HIGH:
            # D1: identify what's missing
            missing = []
            if d1:
                if not d1.has_trust_signal:
                    missing.append("trust signals")
                if not d1.has_social_proof:
                    missing.append("social proof")
                if not d1.has_shipping_info:
                    missing.append("shipping info")
                if not d1.has_return_policy:
                    missing.append("return policy")

            sec = next((s for s in sections if s.index == sal.section_idx), None)
            sec_name = sec.name if sec else f"Section {sal.section_idx}"
            missing_str = f" Missing: {', '.join(missing)}." if missing else ""

            out.append(UxDetection(
                detection_id="tribe_cross.looks_good_doesnt_convert",
                title="Looks Good, Doesn't Convert",
                description=(
                    f"Section '{sec_name}' attracts strong visual attention "
                    "and reward response, but the decision network stays "
                    "unresolved — something is preventing purchase commitment."
                    f"{missing_str} Add the missing information near the CTA."
                ),
                severity="critical",
                category="decision",
                source="tribe_cross",
                section_idx=sal.section_idx,
                metric=(
                    f"3s_mean={w3.mean:.3f}, eng={eng:.2f}σ, "
                    f"rew={rew:.2f}σ, dec={dec:.2f}σ"
                ),
                confidence=0.9,
            ))
    return out


def detect_info_present_invisible_brain_confirmed(
    sections: list[Section],
    saliency: list[SectionSaliency],
    section_means: dict[int, dict[str, float]],
    d1_analyses: list[D1SectionAnalysis],
    **_kw,
) -> list[UxDetection]:
    """'Information Present but Invisible' (enhanced) — D1 says content exists,
    Foveacast shows zero gaze, TRIBE confirms trust deficit.

    The base cross_model version doesn't have TRIBE confirmation.
    """
    out: list[UxDetection] = []
    d1_map = {a.section_idx: a for a in d1_analyses}

    for sal in saliency:
        d1 = d1_map.get(sal.section_idx)
        m = section_means.get(sal.section_idx)
        if not d1 or not m:
            continue

        w3 = _w(sal, "3s")
        if not w3 or w3.mean > 0.05:
            continue  # section IS visible

        # D1: important content exists
        invisible = []
        if d1.has_trust_signal:
            invisible.append("trust signals")
        if d1.has_shipping_info:
            invisible.append("shipping info")
        if d1.has_return_policy:
            invisible.append("return policy")
        if not invisible:
            continue

        # TRIBE: confirms trust deficit pattern (high decision, low reward)
        dec = m.get("decision", 0)
        rew = m.get("reward", 0)
        brain_confirms = dec > _MOD and rew < _MOD

        if brain_confirms:
            out.append(UxDetection(
                detection_id="tribe_cross.info_invisible_brain_confirmed",
                title="Information Present but Invisible (Brain Confirmed)",
                description=(
                    f"This section has {', '.join(invisible)} but gaze tracking "
                    "shows users never see them, AND brain data confirms a "
                    "trust-deficit signature. Reposition this content to a "
                    "visible location near the CTA."
                ),
                severity="critical",
                category="trust",
                source="tribe_cross",
                section_idx=sal.section_idx,
                metric=(
                    f"3s_mean={w3.mean:.4f}, decision={dec:.2f}σ, "
                    f"reward={rew:.2f}σ, invisible=[{', '.join(invisible)}]"
                ),
                confidence=0.95,
            ))
    return out


def detect_dark_pattern_brain_impact(
    sections: list[Section],
    saliency: list[SectionSaliency],
    section_means: dict[int, dict[str, float]],
    d1_analyses: list[D1SectionAnalysis],
    **_kw,
) -> list[UxDetection]:
    """Dark Pattern Impact Scoring — D1 detects dark patterns, TRIBE measures neural impact.

    Genuine urgency: ACC + vmPFC (time pressure + fear of missing value).
    Manipulation detection: ACC + insula (conflict + unfairness) without reward.
    """
    out: list[UxDetection] = []
    d1_map = {a.section_idx: a for a in d1_analyses}

    for sal in saliency:
        d1 = d1_map.get(sal.section_idx)
        m = section_means.get(sal.section_idx)
        if not d1 or not d1.dark_patterns or not m:
            continue

        dec = m.get("decision", 0)
        rew = m.get("reward", 0)

        if dec > _MOD and rew < _MOD:
            # Brain detects manipulation — conflict without value
            impact = "manipulation_detected"
            severity = "critical"
        elif dec > _MOD and rew > _MOD:
            # Brain responds as genuine urgency
            impact = "genuine_urgency"
            severity = "info"
        else:
            impact = "no_neural_impact"
            severity = "info"

        sec = next((s for s in sections if s.index == sal.section_idx), None)
        sec_name = sec.name if sec else f"Section {sal.section_idx}"

        out.append(UxDetection(
            detection_id="tribe_cross.dark_pattern_brain_impact",
            title=f"Dark Pattern Brain Impact: {impact.replace('_', ' ').title()}",
            description=(
                f"Section '{sec_name}' has dark patterns ({', '.join(d1.dark_patterns)}) "
                f"and the brain response is: {impact.replace('_', ' ')}. "
                + ("The brain sees through the manipulation — remove or replace "
                   "these elements." if impact == "manipulation_detected"
                   else "The urgency may be working, but verify it's genuine."
                   if impact == "genuine_urgency"
                   else "No significant neural response to these patterns.")
            ),
            severity=severity,
            category="trust",
            source="tribe_cross",
            section_idx=sal.section_idx,
            metric=f"decision={dec:.2f}σ, reward={rew:.2f}σ, patterns={d1.dark_patterns}, impact={impact}",
            confidence=0.85,
        ))
    return out


def detect_optimal_page_length_brain(
    sections: list[Section],
    saliency: list[SectionSaliency],
    timeseries: CompositeTimeseries,
    section_assignments: np.ndarray,
    section_means: dict[int, dict[str, float]],
    d1_analyses: list[D1SectionAnalysis],
    **_kw,
) -> list[UxDetection]:
    """Optimal Page Length (enhanced) — Foveacast decay + TRIBE exhaustion + D1 content.

    Combines gaze saliency decay rate, attention network exhaustion timing,
    and semantic content analysis to pinpoint where and why to shorten.
    """
    out: list[UxDetection] = []
    if len(saliency) < 3:
        return out

    sorted_sal = sorted(saliency, key=lambda s: s.section_idx)
    d1_map = {a.section_idx: a for a in d1_analyses}
    att = np.asarray(timeseries.attention)

    # Find the gaze decay point (Foveacast)
    first_w3 = _w(sorted_sal[0], "3s")
    if not first_w3 or first_w3.mean < 0.01:
        return out

    gaze_decay_idx = None
    for sal in sorted_sal[1:]:
        w3 = _w(sal, "3s")
        if w3 and w3.mean < first_w3.mean * 0.2:
            gaze_decay_idx = sal.section_idx
            break

    # Find attention exhaustion point (TRIBE)
    att_exhaust_idx = None
    for sec in sorted(sections, key=lambda s: s.index):
        m = _sec_means(section_means, sec.index)
        if m and m.get("attention", 0) < _LOW:
            att_exhaust_idx = sec.index
            break

    # Pick the earlier of the two cutoff points
    cutoff = None
    if gaze_decay_idx is not None and att_exhaust_idx is not None:
        cutoff = min(gaze_decay_idx, att_exhaust_idx)
    elif gaze_decay_idx is not None:
        cutoff = gaze_decay_idx
    elif att_exhaust_idx is not None:
        cutoff = att_exhaust_idx

    if cutoff is None:
        return out

    # What valuable content is past the cutoff? (D1)
    wasted = []
    for sec in sections:
        if sec.index < cutoff:
            continue
        d1 = d1_map.get(sec.index)
        if not d1:
            continue
        if d1.has_value_prop:
            wasted.append("value proposition")
        if d1.has_pricing:
            wasted.append("pricing")
        if d1.has_trust_signal:
            wasted.append("trust signals")
        if d1.has_social_proof:
            wasted.append("social proof")

    wasted = list(dict.fromkeys(wasted))
    if wasted:
        out.append(UxDetection(
            detection_id="tribe_cross.optimal_page_length",
            title="Optimal Page Length Exceeded",
            description=(
                f"Both gaze tracking and brain data show users disengage "
                f"after section {cutoff}. Important content past that point: "
                f"{', '.join(wasted)}. Move this content higher or shorten "
                "the page."
            ),
            severity="warning",
            category="engagement",
            source="tribe_cross",
            section_idx=cutoff,
            metric=(
                f"gaze_decay={gaze_decay_idx}, att_exhaust={att_exhaust_idx}, "
                f"wasted=[{', '.join(wasted)}]"
            ),
            confidence=0.85,
        ))
    return out


# Note: Mobile vs Desktop Conversion Gap is deferred — it requires running
# the full pipeline twice at different viewports, which is an orchestration
# concern beyond individual detection rules.


def _sec_means(sm, idx):
    return sm.get(idx)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

_ALL_DETECTORS = [
    detect_looks_good_doesnt_convert,
    detect_info_present_invisible_brain_confirmed,
    detect_dark_pattern_brain_impact,
    detect_optimal_page_length_brain,
]


def detect_all(
    sections: list[Section],
    elements: list[InteractiveElement],
    saliency: list[SectionSaliency],
    d1_analyses: list[D1SectionAnalysis],
    timeseries: CompositeTimeseries,
    section_means: dict[int, dict[str, float]],
    section_assignments: np.ndarray,
    real_tribe: bool = True,
) -> list[UxDetection]:
    """Run all TRIBE cross-model detections.

    Parameters
    ----------
    real_tribe : bool
        If False (synthetic TRIBE data), detections get confidence *= 0.5.
    """
    results: list[UxDetection] = []
    kwargs = dict(
        sections=sections,
        elements=elements,
        saliency=saliency,
        d1_analyses=d1_analyses,
        timeseries=timeseries,
        section_means=section_means,
        section_assignments=section_assignments,
    )
    for fn in _ALL_DETECTORS:
        results.extend(fn(**kwargs))

    if not real_tribe:
        for det in results:
            det.confidence *= 0.5

    return results
