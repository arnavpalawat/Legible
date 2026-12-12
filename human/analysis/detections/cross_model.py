"""Cross-model UX detections (Foveacast + D1 combined).

These detections require outputs from both models working together to
diagnose problems neither could find alone.
"""

from __future__ import annotations

from human.analysis.detections import UxDetection
from human.analysis.saliency import SectionSaliency
from human.capture.models import D1SectionAnalysis, InteractiveElement, Section


def _w(sal: SectionSaliency, window: str):
    return sal.windows.get(window)


def detect_information_present_but_invisible(
    sections: list[Section],
    saliency: list[SectionSaliency],
    d1_analyses: list[D1SectionAnalysis],
    **_kw,
) -> list[UxDetection]:
    """Information Present but Invisible — D1 says content exists, Foveacast shows zero gaze.

    The fix is repositioning existing information, not creating new content.
    """
    out: list[UxDetection] = []
    d1_map = {a.section_idx: a for a in d1_analyses}

    for sal in saliency:
        d1 = d1_map.get(sal.section_idx)
        if not d1:
            continue
        w3 = _w(sal, "3s")
        if not w3 or w3.mean > 0.05:
            continue  # section is visible

        # D1 says important content exists but Foveacast shows no one sees it
        invisible_content = []
        if d1.has_trust_signal:
            invisible_content.append("trust signals")
        if d1.has_shipping_info:
            invisible_content.append("shipping info")
        if d1.has_return_policy:
            invisible_content.append("return policy")
        if d1.has_social_proof:
            invisible_content.append("social proof")

        if invisible_content:
            out.append(UxDetection(
                detection_id="cross_model.info_present_but_invisible",
                title="Information Present but Invisible",
                description=(
                    f"This section contains {', '.join(invisible_content)} "
                    "according to semantic analysis, but gaze tracking shows "
                    "users never look at it. Reposition this content to a "
                    "more visible location — near the CTA or above the fold."
                ),
                severity="critical",
                category="visual_hierarchy",
                source="cross_model",
                section_idx=sal.section_idx,
                metric=f"3s_mean={w3.mean:.4f}, invisible=[{', '.join(invisible_content)}]",
                confidence=0.85,
            ))
    return out


def detect_optimal_page_length(
    sections: list[Section],
    saliency: list[SectionSaliency],
    d1_analyses: list[D1SectionAnalysis],
    **_kw,
) -> list[UxDetection]:
    """Optimal Page Length — saliency decay point vs D1 content past that point.

    Identifies where the page loses users and what valuable content sits
    below the attention cliff.
    """
    out: list[UxDetection] = []
    if len(saliency) < 3:
        return out

    sorted_sal = sorted(saliency, key=lambda s: s.section_idx)
    d1_map = {a.section_idx: a for a in d1_analyses}

    # Find the first section where 3s mean drops below 20% of section 0
    first_w3 = _w(sorted_sal[0], "3s")
    if not first_w3 or first_w3.mean < 0.01:
        return out

    threshold = first_w3.mean * 0.2
    decay_idx = None
    for sal in sorted_sal[1:]:
        w3 = _w(sal, "3s")
        if w3 and w3.mean < threshold:
            decay_idx = sal.section_idx
            break

    if decay_idx is None:
        return out

    # Check what D1 found in sections past the decay point
    wasted_content = []
    for sal in sorted_sal:
        if sal.section_idx < decay_idx:
            continue
        d1 = d1_map.get(sal.section_idx)
        if not d1:
            continue
        if d1.has_value_prop:
            wasted_content.append("value proposition")
        if d1.has_pricing:
            wasted_content.append("pricing")
        if d1.has_trust_signal:
            wasted_content.append("trust signals")
        if d1.has_social_proof:
            wasted_content.append("social proof")

    if wasted_content:
        # Deduplicate
        wasted_content = list(dict.fromkeys(wasted_content))
        out.append(UxDetection(
            detection_id="cross_model.optimal_page_length",
            title="Content Past Attention Cliff",
            description=(
                f"Users stop paying attention after section {decay_idx}, "
                f"but {', '.join(wasted_content)} appear below that point. "
                "Either shorten the page by moving this content higher, or "
                "add pattern interrupts to sustain attention."
            ),
            severity="warning",
            category="engagement",
            source="cross_model",
            section_idx=decay_idx,
            metric=f"decay_at_section={decay_idx}, wasted=[{', '.join(wasted_content)}]",
            confidence=0.8,
        ))
    return out


def detect_dark_pattern_impact(
    sections: list[Section],
    saliency: list[SectionSaliency],
    d1_analyses: list[D1SectionAnalysis],
    **_kw,
) -> list[UxDetection]:
    """Dark Pattern Impact — D1 detects dark patterns, Foveacast measures their gaze impact."""
    out: list[UxDetection] = []
    d1_map = {a.section_idx: a for a in d1_analyses}

    for sal in saliency:
        d1 = d1_map.get(sal.section_idx)
        if not d1 or not d1.dark_patterns:
            continue
        w3 = _w(sal, "3s")
        if not w3:
            continue

        # Dark patterns that attract attention are actively manipulating
        if w3.mean > 0.15:
            out.append(UxDetection(
                detection_id="cross_model.dark_pattern_impact",
                title="Dark Pattern Attracting Attention",
                description=(
                    f"Dark patterns detected ({', '.join(d1.dark_patterns)}) "
                    "in a high-attention area. These manipulative elements "
                    "are successfully capturing user gaze, which may "
                    "increase short-term conversions but damages trust "
                    "and long-term retention. Remove or replace them."
                ),
                severity="critical",
                category="trust",
                source="cross_model",
                section_idx=sal.section_idx,
                metric=f"3s_mean={w3.mean:.3f}, patterns={d1.dark_patterns}",
                confidence=0.9,
            ))
    return out


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

_ALL_DETECTORS = [
    detect_information_present_but_invisible,
    detect_optimal_page_length,
    detect_dark_pattern_impact,
]


def detect_all(
    sections: list[Section],
    elements: list[InteractiveElement],
    saliency: list[SectionSaliency],
    d1_analyses: list[D1SectionAnalysis],
) -> list[UxDetection]:
    """Run all cross-model detections and return combined results."""
    results: list[UxDetection] = []
    for fn in _ALL_DETECTORS:
        results.extend(fn(
            sections=sections,
            saliency=saliency,
            elements=elements,
            d1_analyses=d1_analyses,
        ))
    return results
