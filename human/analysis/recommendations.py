"""Rule-based recommendations from Foveacast saliency analysis.

Analyzes gaze patterns, CTA visibility, section engagement, and element
placement to generate actionable fix suggestions for store pages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from human.analysis.saliency import SectionSaliency
from human.capture.models import InteractiveElement, Section


Severity = Literal["critical", "warning", "info"]


@dataclass
class Recommendation:
    """A single actionable recommendation."""

    title: str
    description: str
    severity: Severity
    section_idx: int | None = None  # None = page-level
    metric: str = ""  # e.g. "appeal_score: 0.51"


@dataclass
class PageDiagnosis:
    """Full diagnosis for a page."""

    url: str
    overall_score: float  # 0-100
    grade: str  # A/B/C/D/F
    summary: str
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

    # --- Page-level checks ---

    # 1. Too few sections detected
    if len(sections) < 3:
        recs.append(Recommendation(
            title="Page lacks distinct content sections",
            description=(
                f"Only {len(sections)} section(s) detected. Well-converting pages "
                "typically have 5-8 distinct sections: hero, features/benefits, "
                "social proof, pricing, FAQ, and footer CTA. Add more structured "
                "content blocks with clear visual separation."
            ),
            severity="critical",
            metric=f"sections_detected: {len(sections)}",
        ))

    # 2. No CTA found in any section
    ctas = [e for e in elements if e.conversion_score >= 4]
    join_buttons = [e for e in elements if "join" in e.text.lower() or "buy" in e.text.lower()]
    if not ctas and not join_buttons:
        recs.append(Recommendation(
            title="No strong call-to-action detected",
            description=(
                "No high-importance conversion element found. Ensure your primary "
                "CTA (Join/Buy/Subscribe) is a large, contrasting button above "
                "the fold with clear value-driven text."
            ),
            severity="critical",
            metric="cta_count: 0",
        ))

    # 3. Many unmapped elements (not in any section)
    unmapped = [e for e in elements if e.section_idx is None]
    if len(unmapped) > len(elements) * 0.5 and len(elements) > 3:
        recs.append(Recommendation(
            title="Most interactive elements are outside detected sections",
            description=(
                f"{len(unmapped)} of {len(elements)} clickable elements couldn't be "
                "mapped to a page section. This suggests the page layout doesn't use "
                "semantic HTML sections. Use <section>, <main>, <article> tags and "
                "heading-delimited regions for better structure."
            ),
            severity="warning",
            metric=f"unmapped_elements: {len(unmapped)}/{len(elements)}",
        ))

    # --- Per-section saliency checks ---

    for result in saliency_results:
        sec = next((s for s in sections if s.index == result.section_idx), None)
        sec_name = sec.name if sec else f"Section {result.section_idx}"

        # 4. Low appeal score
        if result.appeal_score < 0.4:
            recs.append(Recommendation(
                title=f'"{sec_name}" has very low visual appeal',
                description=(
                    f"Appeal score is {result.appeal_score:.0%}. This section doesn't "
                    "draw the eye effectively. Consider: adding a hero image or "
                    "illustration, using bolder typography, increasing color contrast, "
                    "or adding a clear focal point."
                ),
                severity="critical",
                section_idx=result.section_idx,
                metric=f"appeal_score: {result.appeal_score:.3f}",
            ))
        elif result.appeal_score < 0.6:
            recs.append(Recommendation(
                title=f'"{sec_name}" has below-average visual appeal',
                description=(
                    f"Appeal score is {result.appeal_score:.0%}. The section gets "
                    "some visual attention but could be stronger. Try adding more "
                    "visual hierarchy — larger headings, supporting images, or "
                    "whitespace to frame key content."
                ),
                severity="warning",
                section_idx=result.section_idx,
                metric=f"appeal_score: {result.appeal_score:.3f}",
            ))

        # 5. CTA not getting gaze attention
        any_cta_hit = any(w.gaze_hits_cta for w in result.windows.values())
        section_has_cta = any(
            e.section_idx == result.section_idx
            and e.conversion_score > 0
            for e in elements
        )
        if section_has_cta and not any_cta_hit:
            recs.append(Recommendation(
                title=f'CTA in "{sec_name}" is not attracting gaze',
                description=(
                    "The call-to-action button in this section doesn't receive "
                    "enough visual attention in any time window (1s, 3s, or 7s). "
                    "Make the CTA larger, use a contrasting color (e.g. bright "
                    "button on dark background), position it in the natural gaze "
                    "path (center or slightly right), and reduce competing elements."
                ),
                severity="critical",
                section_idx=result.section_idx,
                metric="gaze_hits_cta: false (all windows)",
            ))

        # 6. Attention drops off quickly (1s high, 7s very low)
        w1 = result.windows.get("1s")
        w7 = result.windows.get("7s")
        if w1 and w7 and w1.mean > 0.01:
            retention = w7.mean / w1.mean if w1.mean > 0 else 0
            if retention < 0.3:
                recs.append(Recommendation(
                    title=f'"{sec_name}" loses attention quickly',
                    description=(
                        f"Gaze attention drops {(1 - retention):.0%} from 1s to 7s. "
                        "Visitors look once but don't stay engaged. Add "
                        "scannable content: bullet points, icons, short paragraphs, "
                        "or progressive disclosure to maintain interest."
                    ),
                    severity="warning",
                    section_idx=result.section_idx,
                    metric=f"attention_retention: {retention:.2f}",
                ))

        # 7. Very low mean saliency (nothing draws the eye)
        all_means = [w.mean for w in result.windows.values()]
        avg_mean = sum(all_means) / len(all_means) if all_means else 0
        if avg_mean < 0.03:
            recs.append(Recommendation(
                title=f'"{sec_name}" is visually empty or monotone',
                description=(
                    f"Average saliency across all windows is only {avg_mean:.4f}. "
                    "Nothing in this section catches the eye. This often means "
                    "the section is blank, all one color, or uses very low-contrast "
                    "elements. Add a hero image, banner, or high-contrast text."
                ),
                severity="critical",
                section_idx=result.section_idx,
                metric=f"avg_saliency: {avg_mean:.4f}",
            ))

    # 8. Banner section with no image (common Whop issue)
    banner_sections = [s for s in sections if "banner" in s.name.lower()]
    for bs in banner_sections:
        # Check if the banner is very short (likely a plain color or placeholder)
        if bs.bbox.height < 250:
            # Check saliency — if the banner has gaze but no content, it's wasted
            banner_sal = next(
                (r for r in saliency_results if r.section_idx == bs.index), None
            )
            if banner_sal and banner_sal.appeal_score < 0.6:
                recs.append(Recommendation(
                    title="Banner/hero area is underutilized",
                    description=(
                        "The banner section is small and has low visual appeal. "
                        "This is prime real estate — the first thing visitors see. "
                        "Add a compelling hero image, tagline, and value proposition. "
                        "Best banners: bold image + 5-8 word headline + CTA button."
                    ),
                    severity="critical",
                    section_idx=bs.index,
                    metric=f"banner_height: {bs.bbox.height:.0f}px",
                ))

    # --- Compute overall score ---
    if saliency_results:
        avg_appeal = sum(r.appeal_score for r in saliency_results) / len(saliency_results)
    else:
        avg_appeal = 0.0

    # Penalize for critical issues
    critical_count = sum(1 for r in recs if r.severity == "critical")
    warning_count = sum(1 for r in recs if r.severity == "warning")

    overall = avg_appeal * 100
    overall -= critical_count * 10
    overall -= warning_count * 3
    overall = max(0.0, min(100.0, overall))

    grade = _grade(overall)

    # Summary
    if critical_count == 0 and warning_count == 0:
        summary = "Page looks solid — good visual hierarchy and gaze engagement."
    elif critical_count >= 3:
        summary = (
            "Page has significant visual engagement issues. Visitors are likely "
            "bouncing before finding the value proposition or CTA."
        )
    elif critical_count >= 1:
        summary = (
            "Page has some critical gaze issues that hurt conversion. "
            "Fixing the top recommendations would improve first impressions."
        )
    else:
        summary = "Page is decent but could improve visual hierarchy and CTA placement."

    # Sort: critical first, then warning, then info
    severity_order = {"critical": 0, "warning": 1, "info": 2}
    recs.sort(key=lambda r: severity_order.get(r.severity, 3))

    return PageDiagnosis(
        url=url,
        overall_score=round(overall, 1),
        grade=grade,
        summary=summary,
        recommendations=recs,
    )
