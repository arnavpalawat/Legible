"""Foveacast-based UX detections.

All 12 rules use existing :class:`WindowResult` and :class:`SectionSaliency`
metrics — no additional model calls required.
"""

from __future__ import annotations

from human.analysis.detections import UxDetection
from human.analysis.saliency import SectionSaliency, WindowResult
from human.capture.models import InteractiveElement, Section

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_CTA_KEYWORDS = {"buy", "add to cart", "checkout", "subscribe", "sign up",
                 "get started", "start", "order", "join", "enroll", "book"}

_TRUST_KEYWORDS = {"guarantee", "refund", "secure", "ssl", "privacy",
                   "verified", "certified", "trusted", "money back",
                   "free shipping", "free returns", "badge", "shield"}

_SOCIAL_PROOF_KEYWORDS = {"review", "reviews", "testimonial", "rating",
                          "stars", "customer", "clients", "users", "loved by"}


def _w(sal: SectionSaliency, window: str) -> WindowResult | None:
    return sal.windows.get(window)


def _is_cta(el: InteractiveElement) -> bool:
    txt = el.text.lower().strip()
    return el.tag in ("button", "a") and any(k in txt for k in _CTA_KEYWORDS)


def _has_keyword(el: InteractiveElement, keywords: set[str]) -> bool:
    txt = el.text.lower()
    return any(k in txt for k in keywords)


def _section_elements(elements: list[InteractiveElement], idx: int) -> list[InteractiveElement]:
    return [e for e in elements if e.section_idx == idx]


# ---------------------------------------------------------------------------
# Detection functions
# ---------------------------------------------------------------------------


def detect_fz_pattern_violation(
    sections: list[Section],
    saliency: list[SectionSaliency],
    **_kw,
) -> list[UxDetection]:
    """F/Z-Pattern Violation — scattered attention with no clear scan path."""
    out: list[UxDetection] = []
    for sal in saliency:
        w1 = _w(sal, "1s")
        if not w1:
            continue
        if w1.entropy > 0.8 and w1.focus_ratio > 0.6 and w1.hotspot_count < 2:
            out.append(UxDetection(
                detection_id="foveacast.fz_pattern_violation",
                title="F/Z-Pattern Violation",
                description=(
                    "First-glance attention is scattered without following a "
                    "natural F or Z reading pattern. Users have no clear scan "
                    "path. Restructure the layout with a strong left-aligned "
                    "headline and visual hierarchy."
                ),
                severity="warning",
                category="visual_hierarchy",
                source="foveacast",
                section_idx=sal.section_idx,
                metric=f"entropy={w1.entropy:.2f}, focus_ratio={w1.focus_ratio:.2f}, hotspots={w1.hotspot_count}",
            ))
    return out


def detect_banner_blindness(
    sections: list[Section],
    saliency: list[SectionSaliency],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Banner Blindness — wide/short regions at zero saliency despite content."""
    out: list[UxDetection] = []
    for sal in saliency:
        sec = next((s for s in sections if s.index == sal.section_idx), None)
        if not sec:
            continue
        # Wide and short = banner-like
        if sec.bbox.width > 0 and sec.bbox.height / sec.bbox.width < 0.15:
            w1 = _w(sal, "1s")
            w3 = _w(sal, "3s")
            if w1 and w3 and w1.mean < 0.02 and w3.mean < 0.02:
                has_content = bool(_section_elements(elements, sal.section_idx))
                if has_content:
                    out.append(UxDetection(
                        detection_id="foveacast.banner_blindness",
                        title="Banner Blindness",
                        description=(
                            "This banner-shaped region contains interactive "
                            "content but receives zero gaze attention. Users "
                            "have learned to ignore banner-like layouts. "
                            "Integrate the content into the page flow instead."
                        ),
                        severity="warning",
                        category="visual_hierarchy",
                        source="foveacast",
                        section_idx=sal.section_idx,
                        metric=f"1s_mean={w1.mean:.4f}, 3s_mean={w3.mean:.4f}",
                    ))
    return out


def detect_delayed_cta_discovery(
    sections: list[Section],
    saliency: list[SectionSaliency],
    **_kw,
) -> list[UxDetection]:
    """Delayed CTA Discovery — CTA only seen at 7s, missed at 1s and 3s."""
    out: list[UxDetection] = []
    for sal in saliency:
        w1 = _w(sal, "1s")
        w3 = _w(sal, "3s")
        w7 = _w(sal, "7s")
        if not (w1 and w3 and w7):
            continue
        if not w1.gaze_hits_cta and not w3.gaze_hits_cta and w7.gaze_hits_cta:
            out.append(UxDetection(
                detection_id="foveacast.delayed_cta_discovery",
                title="Delayed CTA Discovery",
                description=(
                    "The call-to-action is only noticed after 7 seconds of "
                    "viewing. Most users won't look that long. Make the CTA "
                    "more visually prominent — increase size, contrast, or "
                    "reposition it into the natural scan path."
                ),
                severity="critical",
                category="cta",
                source="foveacast",
                section_idx=sal.section_idx,
                metric="cta_seen_at=7s_only",
            ))
    return out


def detect_hero_image_dominance(
    sections: list[Section],
    saliency: list[SectionSaliency],
    **_kw,
) -> list[UxDetection]:
    """Hero Image Dominance — hero captures all attention, CTA gets none."""
    out: list[UxDetection] = []
    # Only check the first section (hero)
    hero_sal = next((s for s in saliency if s.section_idx == 0), None)
    if not hero_sal:
        return out
    w1 = _w(hero_sal, "1s")
    if not w1:
        return out
    if w1.mean > 0.3 and w1.cta_mean < 0.02:
        out.append(UxDetection(
            detection_id="foveacast.hero_image_dominance",
            title="Hero Image Dominance",
            description=(
                "The hero section commands strong attention but the CTA "
                "within it receives almost none. The hero image is "
                "overpowering the call-to-action. Reduce hero visual "
                "weight or overlay the CTA on a contrasting area."
            ),
            severity="critical",
            category="cta",
            source="foveacast",
            section_idx=0,
            metric=f"section_mean={w1.mean:.3f}, cta_mean={w1.cta_mean:.4f}",
        ))
    return out


def detect_price_cta_path_fragmentation(
    sections: list[Section],
    saliency: list[SectionSaliency],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Price-to-CTA Path Fragmentation — high entropy between price and CTA."""
    out: list[UxDetection] = []
    for sal in saliency:
        sec_els = _section_elements(elements, sal.section_idx)
        has_price = any("$" in e.text or "price" in e.text.lower() for e in sec_els)
        has_cta = any(_is_cta(e) for e in sec_els)
        if not (has_price and has_cta):
            continue
        w3 = _w(sal, "3s")
        if w3 and w3.entropy > 0.75 and w3.hotspot_count >= 3:
            out.append(UxDetection(
                detection_id="foveacast.price_cta_path_fragmentation",
                title="Price-to-CTA Path Fragmentation",
                description=(
                    "Attention between the price and CTA is fragmented — the "
                    "eye doesn't flow naturally from price to action. Place "
                    "the CTA immediately adjacent to the price, remove "
                    "competing visual elements between them."
                ),
                severity="warning",
                category="cta",
                source="foveacast",
                section_idx=sal.section_idx,
                metric=f"entropy={w3.entropy:.2f}, hotspots={w3.hotspot_count}",
            ))
    return out


def detect_trust_signal_invisibility(
    sections: list[Section],
    saliency: list[SectionSaliency],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Trust Signal Invisibility — trust elements get zero gaze."""
    out: list[UxDetection] = []
    for sal in saliency:
        sec_els = _section_elements(elements, sal.section_idx)
        trust_els = [e for e in sec_els if _has_keyword(e, _TRUST_KEYWORDS)]
        if not trust_els:
            continue
        w3 = _w(sal, "3s")
        if w3 and w3.mean < 0.03:
            out.append(UxDetection(
                detection_id="foveacast.trust_signal_invisibility",
                title="Trust Signal Invisibility",
                description=(
                    "Trust signals (guarantees, security badges, etc.) exist "
                    "in this section but receive no gaze attention. Move them "
                    "closer to the CTA or increase their visual prominence."
                ),
                severity="warning",
                category="trust",
                source="foveacast",
                section_idx=sal.section_idx,
                metric=f"trust_elements={len(trust_els)}, 3s_mean={w3.mean:.4f}",
            ))
    return out


def detect_mobile_fold_misallocation(
    sections: list[Section],
    saliency: list[SectionSaliency],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Mobile Fold Misallocation — above-fold saliency on non-interactive regions."""
    out: list[UxDetection] = []
    hero_sal = next((s for s in saliency if s.section_idx == 0), None)
    if not hero_sal:
        return out
    w1 = _w(hero_sal, "1s")
    if not w1:
        return out
    sec_els = _section_elements(elements, 0)
    interactive_count = len(sec_els)
    # High saliency but nothing to click
    if w1.mean > 0.2 and interactive_count == 0:
        out.append(UxDetection(
            detection_id="foveacast.mobile_fold_misallocation",
            title="Mobile Fold Misallocation",
            description=(
                "The above-fold area attracts strong gaze but contains "
                "no interactive elements. This prime real estate should "
                "include a CTA or key conversion element."
            ),
            severity="warning",
            category="first_impression",
            source="foveacast",
            section_idx=0,
            metric=f"1s_mean={w1.mean:.3f}, interactive_elements=0",
        ))
    return out


def detect_competing_focal_points(
    sections: list[Section],
    saliency: list[SectionSaliency],
    **_kw,
) -> list[UxDetection]:
    """Competing Focal Points — multiple equal-strength hotspots at first glance."""
    out: list[UxDetection] = []
    for sal in saliency:
        w1 = _w(sal, "1s")
        if not w1:
            continue
        if w1.hotspot_count >= 3 and w1.focus_ratio > 0.5:
            out.append(UxDetection(
                detection_id="foveacast.competing_focal_points",
                title="Competing Focal Points",
                description=(
                    "Multiple visual elements compete for first-glance "
                    "attention with similar intensity. The eye has no clear "
                    "entry point. Establish a single dominant visual element "
                    "and de-emphasize the rest."
                ),
                severity="warning",
                category="visual_hierarchy",
                source="foveacast",
                section_idx=sal.section_idx,
                metric=f"hotspots={w1.hotspot_count}, focus_ratio={w1.focus_ratio:.2f}",
            ))
    return out


def detect_social_proof_burial(
    sections: list[Section],
    saliency: list[SectionSaliency],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Social Proof Burial — reviews/testimonials only visible at 7s."""
    out: list[UxDetection] = []
    for sal in saliency:
        sec_els = _section_elements(elements, sal.section_idx)
        has_social = any(_has_keyword(e, _SOCIAL_PROOF_KEYWORDS) for e in sec_els)
        if not has_social:
            continue
        w1 = _w(sal, "1s")
        w3 = _w(sal, "3s")
        w7 = _w(sal, "7s")
        if w1 and w3 and w7:
            if w1.mean < 0.03 and w3.mean < 0.05 and w7.mean > 0.1:
                out.append(UxDetection(
                    detection_id="foveacast.social_proof_burial",
                    title="Social Proof Burial",
                    description=(
                        "Reviews and testimonials in this section are only "
                        "noticed after 7 seconds. Most visitors won't see "
                        "them. Move social proof higher or make it more "
                        "visually prominent."
                    ),
                    severity="warning",
                    category="trust",
                    source="foveacast",
                    section_idx=sal.section_idx,
                    metric=f"1s={w1.mean:.4f}, 3s={w3.mean:.4f}, 7s={w7.mean:.4f}",
                ))
    return out


def detect_scroll_decay(
    sections: list[Section],
    saliency: list[SectionSaliency],
    **_kw,
) -> list[UxDetection]:
    """Scroll Decay Rate — last section saliency < 10% of first."""
    out: list[UxDetection] = []
    if len(saliency) < 3:
        return out
    sorted_sal = sorted(saliency, key=lambda s: s.section_idx)
    first = _w(sorted_sal[0], "3s")
    last = _w(sorted_sal[-1], "3s")
    if first and last and first.mean > 0.01:
        ratio = last.mean / first.mean
        if ratio < 0.1:
            out.append(UxDetection(
                detection_id="foveacast.scroll_decay",
                title="Severe Scroll Decay",
                description=(
                    "Attention at the bottom of the page is less than 10% of "
                    "the top. Users are disengaging as they scroll. Shorten "
                    "the page, add pattern interrupts, or move critical "
                    "content higher."
                ),
                severity="critical",
                category="engagement",
                source="foveacast",
                section_idx=sorted_sal[-1].section_idx,
                metric=f"first_mean={first.mean:.4f}, last_mean={last.mean:.4f}, ratio={ratio:.2f}",
            ))
    return out


def detect_microcopy_blindness(
    sections: list[Section],
    saliency: list[SectionSaliency],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Microcopy Blindness — small text elements near CTA get zero saliency."""
    out: list[UxDetection] = []
    for sal in saliency:
        sec_els = _section_elements(elements, sal.section_idx)
        ctas = [e for e in sec_els if _is_cta(e)]
        if not ctas:
            continue
        # Find small non-CTA elements (likely microcopy: "cancel anytime", etc.)
        small_els = [
            e for e in sec_els
            if not _is_cta(e) and e.bbox.height < 30 and e.bbox.width < 200
        ]
        if not small_els:
            continue
        w3 = _w(sal, "3s")
        if w3 and w3.mean < 0.05:
            out.append(UxDetection(
                detection_id="foveacast.microcopy_blindness",
                title="Microcopy Blindness",
                description=(
                    "Small text near the CTA (like 'cancel anytime' or "
                    "'free shipping') receives no visual attention. This "
                    "reassurance text may be too small or low-contrast to "
                    "read. Increase size or add visual emphasis."
                ),
                severity="info",
                category="cta",
                source="foveacast",
                section_idx=sal.section_idx,
                metric=f"small_elements={len(small_els)}, 3s_mean={w3.mean:.4f}",
            ))
    return out


def detect_navigation_trap(
    sections: list[Section],
    saliency: list[SectionSaliency],
    **_kw,
) -> list[UxDetection]:
    """Navigation Trap — nav section captures > 30% of 1s page saliency."""
    out: list[UxDetection] = []
    if not saliency:
        return out
    # Sum all 1s means across sections
    total_1s = sum((_w(s, "1s").mean if _w(s, "1s") else 0) for s in saliency)
    if total_1s < 0.01:
        return out
    # Check the first section (usually nav/header)
    nav_sal = next((s for s in saliency if s.section_idx == 0), None)
    if not nav_sal:
        return out
    w1 = _w(nav_sal, "1s")
    if w1 and w1.mean / total_1s > 0.3:
        out.append(UxDetection(
            detection_id="foveacast.navigation_trap",
            title="Navigation Trap",
            description=(
                "The navigation/header area captures over 30% of "
                "first-glance attention, starving below-the-fold content. "
                "Simplify the nav or reduce its visual prominence."
            ),
            severity="info",
            category="structure",
            source="foveacast",
            section_idx=0,
            metric=f"nav_share={w1.mean / total_1s:.0%}",
        ))
    return out


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

_ALL_DETECTORS = [
    detect_fz_pattern_violation,
    detect_banner_blindness,
    detect_delayed_cta_discovery,
    detect_hero_image_dominance,
    detect_price_cta_path_fragmentation,
    detect_trust_signal_invisibility,
    detect_mobile_fold_misallocation,
    detect_competing_focal_points,
    detect_social_proof_burial,
    detect_scroll_decay,
    detect_microcopy_blindness,
    detect_navigation_trap,
]


def detect_all(
    sections: list[Section],
    elements: list[InteractiveElement],
    saliency: list[SectionSaliency],
) -> list[UxDetection]:
    """Run all Foveacast-based detections and return combined results."""
    results: list[UxDetection] = []
    for fn in _ALL_DETECTORS:
        results.extend(fn(
            sections=sections,
            saliency=saliency,
            elements=elements,
        ))
    return results
