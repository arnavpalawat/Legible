"""Rule-based recommendations from Foveacast saliency analysis.

Scores visual hierarchy, attention flow, content density, engagement
trends, layout balance, and CTA visibility — not just CTA alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from human.analysis.saliency import SectionSaliency
from human.capture.models import D1SectionAnalysis, InteractiveElement, Section
from human.config import CompositeTimeseries, PageBehaviorReport


Severity = Literal["critical", "warning", "info"]


@dataclass
class Recommendation:
    """A single actionable recommendation."""

    title: str
    description: str
    severity: Severity
    category: str = ""  # e.g. "visual_hierarchy", "engagement", "layout"
    section_idx: int | None = None  # None = page-level
    metric: str = ""  # e.g. "appeal_score: 0.51"


@dataclass
class PageDiagnosis:
    """Full diagnosis for a page."""

    url: str
    overall_score: float  # 0-100
    grade: str  # A/B/C/D/F
    summary: str
    scores: dict[str, float] = field(default_factory=dict)  # category → 0-100
    recommendations: list[Recommendation] = field(default_factory=list)


def _grade(score: float) -> str:
    if score >= 80:
        return "A"
    if score >= 65:
        return "B"
    if score >= 50:
        return "C"
    if score >= 35:
        return "D"
    return "F"


def diagnose_page(
    url: str,
    sections: list[Section],
    elements: list[InteractiveElement],
    saliency_results: list[SectionSaliency],
) -> PageDiagnosis:
    """Generate a full diagnosis with recommendations."""
    recs: list[Recommendation] = []

    # =====================================================================
    # 1. PAGE STRUCTURE
    # =====================================================================

    structure_score = 100.0

    if len(sections) < 3:
        recs.append(Recommendation(
            title="Page lacks distinct content sections",
            description=(
                f"Only {len(sections)} section(s) detected. Well-converting pages "
                "typically have 5-8 sections: hero, features, social proof, pricing, "
                "FAQ, footer CTA. Add structured content blocks."
            ),
            severity="critical",
            category="structure",
            metric=f"sections: {len(sections)}",
        ))
        structure_score -= 30
    elif len(sections) < 5:
        recs.append(Recommendation(
            title="Page could use more content sections",
            description=(
                f"{len(sections)} sections detected. Consider adding testimonials, "
                "feature highlights, or a comparison table to build trust."
            ),
            severity="info",
            category="structure",
            metric=f"sections: {len(sections)}",
        ))
        structure_score -= 10

    # Unmapped elements
    unmapped = [e for e in elements if e.section_idx is None]
    if len(unmapped) > len(elements) * 0.5 and len(elements) > 3:
        recs.append(Recommendation(
            title="Many elements outside page sections",
            description=(
                f"{len(unmapped)}/{len(elements)} clickable elements aren't inside "
                "a detected section. Use semantic HTML (<section>, <main>) for "
                "better structure and accessibility."
            ),
            severity="warning",
            category="structure",
            metric=f"unmapped: {len(unmapped)}/{len(elements)}",
        ))
        structure_score -= 15

    # Very few interactive elements
    if len(elements) < 3:
        recs.append(Recommendation(
            title="Very few interactive elements",
            description=(
                f"Only {len(elements)} clickable elements found. Visitors need "
                "clear navigation, CTAs, and links to explore products."
            ),
            severity="warning",
            category="structure",
            metric=f"elements: {len(elements)}",
        ))
        structure_score -= 15

    # =====================================================================
    # 2. VISUAL HIERARCHY (clarity, focus, hotspots)
    # =====================================================================

    hierarchy_score = 100.0
    clarity_values = []
    focus_values = []

    for result in saliency_results:
        sec = next((s for s in sections if s.index == result.section_idx), None)
        sec_name = sec.name if sec else f"Section {result.section_idx}"

        # Clarity score
        if result.clarity_score < 0.3:
            recs.append(Recommendation(
                title=f'"{sec_name}" has no clear visual focal point',
                description=(
                    f"Clarity score: {result.clarity_score:.0%}. Attention is spread "
                    "too evenly — nothing stands out. Add a dominant visual element: "
                    "a large heading, hero image, or prominent product photo."
                ),
                severity="warning",
                category="visual_hierarchy",
                section_idx=result.section_idx,
                metric=f"clarity: {result.clarity_score:.3f}",
            ))
            hierarchy_score -= 8

        clarity_values.append(result.clarity_score)

        # Too many hotspots (competing focal points)
        for w, wr in result.windows.items():
            if wr.hotspot_count > 5 and w == "3s":
                recs.append(Recommendation(
                    title=f'"{sec_name}" has too many competing focal points',
                    description=(
                        f"{wr.hotspot_count} distinct attention hotspots at 3s. "
                        "The eye is pulled in too many directions. Reduce visual "
                        "clutter: fewer images, more whitespace, clearer grouping."
                    ),
                    severity="warning",
                    category="visual_hierarchy",
                    section_idx=result.section_idx,
                    metric=f"hotspots_3s: {wr.hotspot_count}",
                ))
                hierarchy_score -= 5

        # Low appeal
        if result.appeal_score < 0.4:
            recs.append(Recommendation(
                title=f'"{sec_name}" has very low visual appeal',
                description=(
                    f"Appeal: {result.appeal_score:.0%}. This section doesn't draw "
                    "the eye. Add a hero image, bolder typography, or more contrast."
                ),
                severity="critical",
                category="visual_hierarchy",
                section_idx=result.section_idx,
                metric=f"appeal: {result.appeal_score:.3f}",
            ))
            hierarchy_score -= 12
        elif result.appeal_score < 0.55:
            recs.append(Recommendation(
                title=f'"{sec_name}" has below-average visual appeal',
                description=(
                    f"Appeal: {result.appeal_score:.0%}. Add visual hierarchy — "
                    "larger headings, supporting images, whitespace framing."
                ),
                severity="warning",
                category="visual_hierarchy",
                section_idx=result.section_idx,
                metric=f"appeal: {result.appeal_score:.3f}",
            ))
            hierarchy_score -= 5

        # Visually empty
        all_means = [wr.mean for wr in result.windows.values()]
        avg_mean = sum(all_means) / len(all_means) if all_means else 0
        if avg_mean < 0.02:
            recs.append(Recommendation(
                title=f'"{sec_name}" is visually blank',
                description=(
                    f"Average saliency: {avg_mean:.4f}. Nothing catches the eye — "
                    "likely a plain background or placeholder. Add real content."
                ),
                severity="critical",
                category="visual_hierarchy",
                section_idx=result.section_idx,
                metric=f"avg_saliency: {avg_mean:.4f}",
            ))
            hierarchy_score -= 15

    # =====================================================================
    # 3. ENGAGEMENT & ATTENTION RETENTION
    # =====================================================================

    engagement_score = 100.0
    declining_count = 0
    growing_count = 0

    for result in saliency_results:
        sec = next((s for s in sections if s.index == result.section_idx), None)
        sec_name = sec.name if sec else f"Section {result.section_idx}"

        # Attention retention (1s → 7s)
        if result.engagement_trend == "declining":
            declining_count += 1
            w1 = result.windows.get("1s")
            w7 = result.windows.get("7s")
            if w1 and w7 and w1.mean > 0.01:
                drop = 1 - (w7.mean / w1.mean)
                if drop > 0.7:
                    recs.append(Recommendation(
                        title=f'"{sec_name}" loses {drop:.0%} of attention by 7s',
                        description=(
                            "Visitors look once and disengage. The content doesn't "
                            "reward continued viewing. Add: bullet points, icons, "
                            "progressive disclosure, or interactive elements."
                        ),
                        severity="warning",
                        category="engagement",
                        section_idx=result.section_idx,
                        metric=f"retention: {result.attention_retention:.2f}",
                    ))
                    engagement_score -= 8
        elif result.engagement_trend == "growing":
            growing_count += 1

        # Visual complexity too high (cluttered) — only flag top-level sections
        is_top_level = sec and sec.bbox.height > 300
        if result.visual_complexity > 0.95 and is_top_level:
            recs.append(Recommendation(
                title=f'"{sec_name}" is visually cluttered',
                description=(
                    f"Complexity: {result.visual_complexity:.0%}. Attention is "
                    "scattered uniformly — the section has too many competing "
                    "elements. Simplify: fewer items per row, more whitespace, "
                    "or group related elements together."
                ),
                severity="warning",
                category="engagement",
                section_idx=result.section_idx,
                metric=f"complexity: {result.visual_complexity:.3f}",
            ))
            engagement_score -= 3

        # Visual complexity too low (boring/empty)
        if result.visual_complexity < 0.3 and avg_mean > 0.01 and is_top_level:
            recs.append(Recommendation(
                title=f'"{sec_name}" may be too simple or sparse',
                description=(
                    f"Complexity: {result.visual_complexity:.0%}. Very little "
                    "visual variety. Consider adding supporting elements: icons, "
                    "images, or complementary text."
                ),
                severity="info",
                category="engagement",
                section_idx=result.section_idx,
                metric=f"complexity: {result.visual_complexity:.3f}",
            ))

    # Page-level engagement trend
    if declining_count > len(saliency_results) * 0.6 and len(saliency_results) > 2:
        recs.append(Recommendation(
            title="Most sections lose attention over time",
            description=(
                f"{declining_count}/{len(saliency_results)} sections show declining "
                "engagement from 1s to 7s. The page may feel repetitive or lack "
                "enough depth to hold interest. Vary section layouts and add "
                "interactive/discovery elements."
            ),
            severity="warning",
            category="engagement",
            metric=f"declining_sections: {declining_count}/{len(saliency_results)}",
        ))
        engagement_score -= 10

    # =====================================================================
    # 4. LAYOUT & SPATIAL BALANCE
    # =====================================================================

    layout_score = 100.0

    for result in saliency_results:
        sec = next((s for s in sections if s.index == result.section_idx), None)
        sec_name = sec.name if sec else f"Section {result.section_idx}"

        w3 = result.windows.get("3s")
        if not w3:
            continue

        # Left-right imbalance — only flag large sections
        is_large = sec and sec.bbox.height > 300
        if is_large and (w3.left_right_balance < 0.15 or w3.left_right_balance > 0.85):
            side = "left" if w3.left_right_balance < 0.15 else "right"
            recs.append(Recommendation(
                title=f'"{sec_name}" gaze is heavily skewed {side}',
                description=(
                    f"At 3s, {w3.left_right_balance:.0%} of attention is on the right "
                    f"side. The {('right' if side == 'left' else 'left')} side is being "
                    "ignored. Balance the layout or use directional cues."
                ),
                severity="info",
                category="layout",
                section_idx=result.section_idx,
                metric=f"lr_balance_3s: {w3.left_right_balance:.3f}",
            ))
            layout_score -= 3

        # Edge attention (content may be cut off or pushed to margins)
        if is_large and w3.edge_attention > w3.center_attention * 2.0 and w3.edge_attention > 0.08:
            recs.append(Recommendation(
                title=f'"{sec_name}" has more edge attention than center',
                description=(
                    "Visitors are looking at the edges more than the center. This "
                    "can mean important content is pushed to margins, or the center "
                    "is empty. Bring key content to the center of the section."
                ),
                severity="warning",
                category="layout",
                section_idx=result.section_idx,
                metric=f"edge: {w3.edge_attention:.4f} vs center: {w3.center_attention:.4f}",
            ))
            layout_score -= 5

        # Top-heavy attention (nothing interesting below fold of section)
        if is_large and w3.top_half_ratio > 0.85:
            recs.append(Recommendation(
                title=f'"{sec_name}" bottom half gets no attention',
                description=(
                    f"{w3.top_half_ratio:.0%} of gaze is in the top half. "
                    "Content below is being skipped. Either the section is too "
                    "tall, or the bottom content lacks visual weight. Consider "
                    "shortening the section or adding visual anchors lower down."
                ),
                severity="info",
                category="layout",
                section_idx=result.section_idx,
                metric=f"top_half_ratio_3s: {w3.top_half_ratio:.3f}",
            ))
            layout_score -= 3

    # Banner check
    banner_sections = [s for s in sections if "banner" in s.name.lower() or "hero" in s.name.lower()]
    for bs in banner_sections:
        if bs.bbox.height < 250:
            banner_sal = next(
                (r for r in saliency_results if r.section_idx == bs.index), None
            )
            if banner_sal and banner_sal.appeal_score < 0.6:
                recs.append(Recommendation(
                    title="Hero/banner area is underutilized",
                    description=(
                        "The hero is small and low-appeal. This is the first thing "
                        "visitors see. Add: bold hero image + 5-8 word headline + "
                        "CTA button + value proposition."
                    ),
                    severity="critical",
                    category="layout",
                    section_idx=bs.index,
                    metric=f"banner_height: {bs.bbox.height:.0f}px",
                ))
                layout_score -= 15

    # =====================================================================
    # 5. FIRST IMPRESSION (1s window specifically)
    # =====================================================================

    first_impression_score = 100.0

    # Check the first 2 sections (above fold) for 1s performance
    above_fold = [
        r for r in saliency_results
        if any(s.index == r.section_idx and s.bbox.y < 800 for s in sections)
    ]

    if above_fold:
        first_section = above_fold[0]
        w1 = first_section.windows.get("1s")
        if w1:
            # Very low first-glance saliency
            if w1.mean < 0.03:
                recs.append(Recommendation(
                    title="Weak first impression — above-fold content doesn't grab attention",
                    description=(
                        f"At 1s, the first section has only {w1.mean:.4f} mean saliency. "
                        "Visitors may not find anything to focus on immediately. "
                        "Make the above-fold hero bold and unmissable."
                    ),
                    severity="critical",
                    category="first_impression",
                    section_idx=first_section.section_idx,
                    metric=f"1s_mean: {w1.mean:.4f}",
                ))
                first_impression_score -= 25

            # Focus ratio at 1s — is there a clear entry point?
            if w1.focus_ratio > 0.6:
                recs.append(Recommendation(
                    title="No clear visual entry point at first glance",
                    description=(
                        f"At 1s, attention is spread across {w1.focus_ratio:.0%} of the "
                        "section. Good pages have a single strong focal point that "
                        "captures attention immediately (focus_ratio < 30%). Add a "
                        "dominant headline, image, or CTA."
                    ),
                    severity="warning",
                    category="first_impression",
                    section_idx=first_section.section_idx,
                    metric=f"focus_ratio_1s: {w1.focus_ratio:.3f}",
                ))
                first_impression_score -= 10

    # =====================================================================
    # 6. CTA VISIBILITY (kept but deprioritized)
    # =====================================================================

    cta_score = 100.0

    ctas = [e for e in elements if e.conversion_score >= 4.0]
    join_buttons = [
        e for e in elements
        if any(kw in e.text.lower() for kw in ("join", "buy", "subscribe", "get started", "sign up", "add to cart"))
    ]
    if not ctas and not join_buttons:
        recs.append(Recommendation(
            title="No strong call-to-action detected",
            description=(
                "No high-importance CTA found. Ensure your primary action "
                "(Join/Buy/Subscribe) is a large, contrasting button above the fold."
            ),
            severity="warning",
            category="cta",
            metric="cta_count: 0",
        ))
        cta_score -= 20

    for result in saliency_results:
        sec = next((s for s in sections if s.index == result.section_idx), None)
        sec_name = sec.name if sec else f"Section {result.section_idx}"

        section_has_cta = any(
            e.section_idx == result.section_idx and e.conversion_score > 0
            for e in elements
        )
        any_cta_hit = any(w.gaze_hits_cta for w in result.windows.values())
        if section_has_cta and not any_cta_hit:
            recs.append(Recommendation(
                title=f'CTA in "{sec_name}" is invisible to gaze',
                description=(
                    "The CTA doesn't get enough visual attention at any time window. "
                    "Make it larger, use contrasting colors, and position it in the "
                    "natural gaze path."
                ),
                severity="warning",
                category="cta",
                section_idx=result.section_idx,
                metric="gaze_hits_cta: false (all windows)",
            ))
            cta_score -= 10

    # =====================================================================
    # 7. CONTENT FLOW (section-to-section progression)
    # =====================================================================

    flow_score = 100.0

    if len(saliency_results) >= 3:
        # Check if appeal scores vary too much (inconsistent quality)
        appeals = [r.appeal_score for r in saliency_results]
        appeal_std = float(__import__("numpy").std(appeals))
        appeal_mean = float(__import__("numpy").mean(appeals))

        if appeal_std > 0.15 and appeal_mean > 0.3:
            recs.append(Recommendation(
                title="Inconsistent visual quality across sections",
                description=(
                    f"Appeal scores range from {min(appeals):.0%} to {max(appeals):.0%} "
                    f"(std={appeal_std:.2f}). Some sections are polished while others "
                    "feel neglected. Bring lower-performing sections up to match the "
                    "best ones for a cohesive experience."
                ),
                severity="info",
                category="flow",
                metric=f"appeal_std: {appeal_std:.3f}",
            ))
            flow_score -= 10

        # Check if attention drops off dramatically in later sections
        first_half_appeal = sum(appeals[: len(appeals) // 2]) / max(1, len(appeals) // 2)
        second_half_appeal = sum(appeals[len(appeals) // 2 :]) / max(1, len(appeals) - len(appeals) // 2)
        if first_half_appeal > 0.1 and second_half_appeal < first_half_appeal * 0.6:
            recs.append(Recommendation(
                title="Page appeal drops off in later sections",
                description=(
                    f"First-half avg appeal: {first_half_appeal:.0%}, second-half: "
                    f"{second_half_appeal:.0%}. Visitors who scroll may lose interest. "
                    "Add a mid-page visual anchor: testimonials, a comparison table, "
                    "or a second CTA."
                ),
                severity="warning",
                category="flow",
                metric=f"first_half: {first_half_appeal:.3f}, second_half: {second_half_appeal:.3f}",
            ))
            flow_score -= 10

    # =====================================================================
    # COMPOSITE SCORING
    # =====================================================================

    scores = {
        "Structure": max(0, structure_score),
        "Visual Hierarchy": max(0, hierarchy_score),
        "Engagement": max(0, engagement_score),
        "Layout": max(0, layout_score),
        "First Impression": max(0, first_impression_score),
        "CTA": max(0, cta_score),
        "Flow": max(0, flow_score),
    }

    # Weighted overall
    weights = {
        "Structure": 0.10,
        "Visual Hierarchy": 0.25,
        "Engagement": 0.20,
        "Layout": 0.15,
        "First Impression": 0.15,
        "CTA": 0.10,
        "Flow": 0.05,
    }
    overall = sum(scores[k] * weights[k] for k in scores)
    overall = max(0.0, min(100.0, overall))

    grade = _grade(overall)

    # Summary
    critical_count = sum(1 for r in recs if r.severity == "critical")
    warning_count = sum(1 for r in recs if r.severity == "warning")
    weakest = min(scores, key=scores.get)

    if critical_count == 0 and warning_count == 0:
        summary = "Page looks solid — good visual hierarchy and engagement across sections."
    elif critical_count >= 3:
        summary = (
            f"Significant issues found. Weakest area: {weakest} "
            f"({scores[weakest]:.0f}/100). Visitors likely bounce before converting."
        )
    elif critical_count >= 1:
        summary = (
            f"Some critical issues to fix. Weakest area: {weakest} "
            f"({scores[weakest]:.0f}/100). Addressing these would improve conversions."
        )
    else:
        summary = (
            f"Decent page with room to improve. Weakest area: {weakest} "
            f"({scores[weakest]:.0f}/100)."
        )

    # Sort: critical → warning → info
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    recs.sort(key=lambda r: severity_order.get(r.severity, 3))

    return PageDiagnosis(
        url=url,
        overall_score=round(overall, 1),
        grade=grade,
        summary=summary,
        scores=scores,
        recommendations=recs,
    )


def _detection_to_recommendation(det) -> Recommendation:
    """Convert a UxDetection into a Recommendation."""
    return Recommendation(
        title=det.title,
        description=det.description,
        severity=det.severity,
        category=det.category,
        section_idx=det.section_idx,
        metric=det.metric,
    )


def diagnose_page_v2(
    url: str,
    sections: list[Section],
    elements: list[InteractiveElement],
    saliency_results: list[SectionSaliency],
    d1_analyses: list[D1SectionAnalysis] | None = None,
    *,
    tribe_timeseries: CompositeTimeseries | None = None,
    tribe_section_means: dict[int, dict[str, float]] | None = None,
    tribe_section_assignments: np.ndarray | None = None,
    tribe_report: PageBehaviorReport | None = None,
    tribe_real: bool = False,
) -> PageDiagnosis:
    """Enhanced diagnosis integrating all detection modules.

    Runs the base ``diagnose_page`` for core scoring, then appends detections
    from foveacast_rules, d1_rules, cross_model, tribe_rules, and
    tribe_cross_model modules.
    """
    from human.analysis.detections import (
        cross_model,
        d1_rules,
        foveacast_rules,
        tribe_cross_model,
        tribe_rules,
    )

    # Base diagnosis
    diagnosis = diagnose_page(url, sections, elements, saliency_results)

    # Collect existing titles to avoid duplicates
    existing_titles = {r.title for r in diagnosis.recommendations}

    def _add(dets):
        for det in dets:
            if det.title not in existing_titles:
                diagnosis.recommendations.append(_detection_to_recommendation(det))
                existing_titles.add(det.title)

    # Foveacast detections
    _add(foveacast_rules.detect_all(sections, elements, saliency_results))

    # D1 rule-based detections
    _add(d1_rules.detect_all(sections, elements, saliency_results))

    # Cross-model detections (Foveacast + D1)
    if d1_analyses:
        _add(cross_model.detect_all(
            sections, elements, saliency_results, d1_analyses,
        ))

    # TRIBE v2 brain-composite detections
    has_tribe = (
        tribe_timeseries is not None
        and tribe_section_means is not None
        and tribe_section_assignments is not None
    )
    if has_tribe:
        _add(tribe_rules.detect_all(
            sections=sections,
            elements=elements,
            timeseries=tribe_timeseries,
            section_means=tribe_section_means,
            section_assignments=tribe_section_assignments,
            report=tribe_report,
            real_tribe=tribe_real,
        ))

        # TRIBE cross-model detections (TRIBE + Foveacast + D1)
        if d1_analyses:
            _add(tribe_cross_model.detect_all(
                sections=sections,
                elements=elements,
                saliency=saliency_results,
                d1_analyses=d1_analyses,
                timeseries=tribe_timeseries,
                section_means=tribe_section_means,
                section_assignments=tribe_section_assignments,
                real_tribe=tribe_real,
            ))

    # Re-sort by severity
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    diagnosis.recommendations.sort(
        key=lambda r: severity_order.get(r.severity, 3),
    )

    return diagnosis
