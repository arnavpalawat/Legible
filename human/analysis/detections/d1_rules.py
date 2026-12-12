"""D1 rule-based UX detections.

All 10 rules use existing section and element data — no additional API calls.
They analyse structural and semantic patterns from the capture pipeline.
"""

from __future__ import annotations

from human.analysis.detections import UxDetection
from human.analysis.saliency import SectionSaliency
from human.capture.models import InteractiveElement, Section

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_CTA_KEYWORDS = {"buy", "add to cart", "checkout", "subscribe", "sign up",
                 "get started", "start", "order", "join", "enroll", "book"}

_TRUST_KEYWORDS = {"guarantee", "refund", "secure", "ssl", "privacy",
                   "verified", "certified", "trusted", "money back",
                   "free shipping", "free returns"}


def _section_elements(elements: list[InteractiveElement], idx: int) -> list[InteractiveElement]:
    return [e for e in elements if e.section_idx == idx]


def _is_cta(el: InteractiveElement) -> bool:
    txt = el.text.lower().strip()
    return el.tag in ("button", "a") and any(k in txt for k in _CTA_KEYWORDS)


# ---------------------------------------------------------------------------
# Detection functions
# ---------------------------------------------------------------------------


def detect_choice_overload(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Choice Overload — too many selectable elements in one section."""
    out: list[UxDetection] = []
    for sec in sections:
        sec_els = _section_elements(elements, sec.index)
        clickable = [e for e in sec_els if e.tag in ("button", "a", "select", "input")]
        if len(clickable) >= 7:
            out.append(UxDetection(
                detection_id="d1_rule.choice_overload",
                title="Choice Overload",
                description=(
                    f"Section '{sec.name}' has {len(clickable)} interactive "
                    "elements. Research shows more than 5-6 options causes "
                    "decision paralysis. Reduce visible choices, use "
                    "progressive disclosure, or highlight a recommended option."
                ),
                severity="warning",
                category="engagement",
                source="d1_rule",
                section_idx=sec.index,
                metric=f"interactive_count={len(clickable)}",
            ))
    return out


def detect_checkout_friction(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Checkout Friction — form inputs or account-creation patterns."""
    out: list[UxDetection] = []
    _FRICTION_KEYWORDS = {"create account", "sign up", "register", "password",
                          "confirm password", "username"}
    for sec in sections:
        sec_els = _section_elements(elements, sec.index)
        form_inputs = [e for e in sec_els if e.tag == "input"]
        friction_els = [e for e in sec_els
                        if any(k in e.text.lower() for k in _FRICTION_KEYWORDS)]
        if len(form_inputs) >= 4 or friction_els:
            out.append(UxDetection(
                detection_id="d1_rule.checkout_friction",
                title="Checkout Friction",
                description=(
                    "This section requires excessive form inputs or account "
                    "creation. Each additional field reduces conversion by "
                    "~7%. Offer guest checkout and minimize required fields."
                ),
                severity="critical",
                category="flow",
                source="d1_rule",
                section_idx=sec.index,
                metric=f"form_inputs={len(form_inputs)}, friction_patterns={len(friction_els)}",
            ))
    return out


def detect_accessibility_violations(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Accessibility Violations — touch targets below 44px minimum."""
    out: list[UxDetection] = []
    small_targets = [
        e for e in elements
        if e.tag in ("button", "a", "input", "select")
        and (e.bbox.width < 44 or e.bbox.height < 44)
    ]
    if small_targets:
        out.append(UxDetection(
            detection_id="d1_rule.accessibility_violations",
            title="Small Touch Targets",
            description=(
                f"{len(small_targets)} interactive elements are smaller "
                "than the 44×44px minimum recommended by WCAG. This makes "
                "them hard to tap on mobile. Increase their size."
            ),
            severity="warning",
            category="layout",
            source="d1_rule",
            metric=f"undersized_elements={len(small_targets)}",
        ))
    return out


def detect_typography_readability(
    sections: list[Section],
    **_kw,
) -> list[UxDetection]:
    """Typography Readability — sections likely exceeding 75-char line length."""
    out: list[UxDetection] = []
    for sec in sections:
        # At ~8px per character, 75 chars ≈ 600px. Full-width sections
        # on 1280px viewport without padding will exceed this.
        if sec.bbox.width > 900:
            out.append(UxDetection(
                detection_id="d1_rule.typography_readability",
                title="Excessive Line Length",
                description=(
                    f"Section '{sec.name}' spans {sec.bbox.width:.0f}px wide, "
                    "likely exceeding the 75-character optimal line length. "
                    "Long lines reduce reading speed by 20%. Add max-width "
                    "constraints or use a multi-column layout."
                ),
                severity="info",
                category="layout",
                source="d1_rule",
                section_idx=sec.index,
                metric=f"section_width={sec.bbox.width:.0f}px",
            ))
    return out


def detect_product_variant_confusion(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Product Variant Confusion — variant links navigating away from the page."""
    out: list[UxDetection] = []
    for sec in sections:
        sec_els = _section_elements(elements, sec.index)
        variant_links = [
            e for e in sec_els
            if e.tag == "a" and e.href
            and any(p in e.href for p in ("variant=", "color=", "size=", "/product/", "option="))
        ]
        if len(variant_links) >= 3:
            out.append(UxDetection(
                detection_id="d1_rule.product_variant_confusion",
                title="Product Variant Confusion",
                description=(
                    f"Section '{sec.name}' has {len(variant_links)} variant "
                    "links that navigate to different pages. This breaks the "
                    "purchase flow. Use in-page variant selectors instead."
                ),
                severity="warning",
                category="flow",
                source="d1_rule",
                section_idx=sec.index,
                metric=f"variant_links={len(variant_links)}",
            ))
    return out


def detect_cross_sell_overload(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Cross-Sell Overload — too many recommendation sections."""
    _REC_KEYWORDS = {"recommended", "you may also", "similar", "related",
                     "customers also", "frequently bought", "more like"}
    rec_sections = []
    for sec in sections:
        if any(k in sec.name.lower() for k in _REC_KEYWORDS):
            rec_sections.append(sec)
            continue
        sec_els = _section_elements(elements, sec.index)
        if any(any(k in e.text.lower() for k in _REC_KEYWORDS) for e in sec_els):
            rec_sections.append(sec)

    if len(rec_sections) >= 3:
        return [UxDetection(
            detection_id="d1_rule.cross_sell_overload",
            title="Cross-Sell Overload",
            description=(
                f"{len(rec_sections)} recommendation/cross-sell sections "
                "detected. Excessive cross-selling dilutes purchase intent "
                "and causes decision fatigue. Limit to 1-2 recommendation "
                "blocks."
            ),
            severity="warning",
            category="engagement",
            source="d1_rule",
            metric=f"rec_sections={len(rec_sections)}",
        )]
    return []


def detect_pricing_confusion(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Pricing Confusion — pricing sections with too many plan options."""
    out: list[UxDetection] = []
    _PRICE_KEYWORDS = {"price", "pricing", "plan", "tier", "package",
                       "/mo", "/yr", "monthly", "annually"}
    for sec in sections:
        sec_els = _section_elements(elements, sec.index)
        price_els = [e for e in sec_els
                     if any(k in e.text.lower() for k in _PRICE_KEYWORDS)
                     or "$" in e.text]
        if len(price_els) >= 6:
            out.append(UxDetection(
                detection_id="d1_rule.pricing_confusion",
                title="Pricing Confusion",
                description=(
                    f"Section '{sec.name}' has {len(price_els)} pricing-related "
                    "elements. Too many pricing options overwhelm buyers. "
                    "Highlight a recommended plan, limit visible tiers to 3-4."
                ),
                severity="warning",
                category="engagement",
                source="d1_rule",
                section_idx=sec.index,
                metric=f"price_elements={len(price_els)}",
            ))
    return out


def detect_missing_trust_near_cta(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Missing Trust Signals — no trust elements near high-score CTAs."""
    out: list[UxDetection] = []
    ctas = [e for e in elements if _is_cta(e) and e.conversion_score >= 4.0]
    if not ctas:
        return out

    trust_els = [e for e in elements
                 if any(k in e.text.lower() for k in _TRUST_KEYWORDS)]

    for cta in ctas:
        nearby_trust = [
            t for t in trust_els
            if abs(t.bbox.y - cta.bbox.y) < 200
        ]
        if not nearby_trust:
            out.append(UxDetection(
                detection_id="d1_rule.missing_trust_near_cta",
                title="Missing Trust Near CTA",
                description=(
                    f"High-value CTA '{cta.text[:40]}' has no trust signals "
                    "within 200px. Adding guarantees, security badges, or "
                    "social proof near the CTA increases conversion by 10-30%."
                ),
                severity="warning",
                category="trust",
                source="d1_rule",
                section_idx=cta.section_idx,
                metric=f"cta_score={cta.conversion_score}, nearby_trust=0",
            ))
    return out


def detect_orphaned_product_context(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Orphaned Product Context — image sections with no adjacent text elements."""
    out: list[UxDetection] = []
    _IMAGE_KEYWORDS = {"gallery", "image", "photo", "product image", "carousel"}
    for sec in sections:
        is_image_section = any(k in sec.name.lower() for k in _IMAGE_KEYWORDS)
        if not is_image_section:
            continue
        sec_els = _section_elements(elements, sec.index)
        # If no text-bearing elements, context is missing
        text_els = [e for e in sec_els if len(e.text.strip()) > 10]
        if not text_els:
            out.append(UxDetection(
                detection_id="d1_rule.orphaned_product_context",
                title="Orphaned Product Context",
                description=(
                    f"Image section '{sec.name}' has no accompanying text. "
                    "Product images without descriptions, prices, or names "
                    "lose 40% of their conversion impact. Add context near "
                    "the imagery."
                ),
                severity="info",
                category="structure",
                source="d1_rule",
                section_idx=sec.index,
                metric="text_elements=0",
            ))
    return out


def detect_layout_shift_risk(
    sections: list[Section],
    elements: list[InteractiveElement],
    **_kw,
) -> list[UxDetection]:
    """Layout Shift Risk — image elements without explicit dimensions."""
    # This checks for elements that are likely images without size constraints.
    # In a real DOM check we'd look for width/height attributes; here we
    # approximate by looking for img-like elements with unusual bbox patterns.
    out: list[UxDetection] = []
    img_els = [e for e in elements if e.tag == "img"]
    # Heuristic: images with width=0 or height=0 likely lack explicit dimensions
    no_dim = [e for e in img_els if e.bbox.width < 2 or e.bbox.height < 2]
    if no_dim:
        out.append(UxDetection(
            detection_id="d1_rule.layout_shift_risk",
            title="Layout Shift Risk",
            description=(
                f"{len(no_dim)} image elements may lack explicit dimensions, "
                "causing Cumulative Layout Shift (CLS) as they load. Add "
                "width and height attributes or use CSS aspect-ratio."
            ),
            severity="info",
            category="layout",
            source="d1_rule",
            metric=f"images_without_dims={len(no_dim)}",
        ))
    return out


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

_ALL_DETECTORS = [
    detect_choice_overload,
    detect_checkout_friction,
    detect_accessibility_violations,
    detect_typography_readability,
    detect_product_variant_confusion,
    detect_cross_sell_overload,
    detect_pricing_confusion,
    detect_missing_trust_near_cta,
    detect_orphaned_product_context,
    detect_layout_shift_risk,
]


def detect_all(
    sections: list[Section],
    elements: list[InteractiveElement],
    saliency: list[SectionSaliency] | None = None,
) -> list[UxDetection]:
    """Run all D1 rule-based detections and return combined results."""
    results: list[UxDetection] = []
    for fn in _ALL_DETECTORS:
        results.extend(fn(
            sections=sections,
            elements=elements,
            saliency=saliency,
        ))
    return results
