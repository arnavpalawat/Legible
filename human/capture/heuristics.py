"""Heuristic feature signals for interactive element classification.

Each function computes a cheap, deterministic signal for one element and
returns a float in [0.0, 1.0].  These are combined with the d1 model
output in ``ensemble.py`` to produce the final importance probability.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from human.capture.models import D1SectionAnalysis, InteractiveElement

# Reuse the canonical CTA keyword set from d1_rules.
_CTA_KEYWORDS = {
    "buy", "add to cart", "checkout", "subscribe", "sign up",
    "get started", "start", "order", "join", "enroll", "book",
}

_PURCHASE_URL_PATTERNS = re.compile(
    r"/(checkout|plans|pricing|subscribe|cart|buy)(/|$|\?)", re.IGNORECASE
)


# ---------------------------------------------------------------------------
# Individual heuristic signals
# ---------------------------------------------------------------------------

def has_cta_keyword(el: InteractiveElement) -> float:
    """Return 1.0 if the element text contains a CTA keyword, else 0.0."""
    text = el.text.lower()
    return 1.0 if any(kw in text for kw in _CTA_KEYWORDS) else 0.0


def is_button_tag(el: InteractiveElement) -> float:
    """Return 1.0 if the element is a button or input, else 0.0."""
    return 1.0 if el.tag in ("button", "input") else 0.0


def bbox_area_percentile(
    el: InteractiveElement,
    all_elements: list[InteractiveElement],
) -> float:
    """Compute the percentile rank of *el*'s bbox area among all elements.

    Larger elements are more likely to be primary CTAs.
    Returns a float in [0.0, 1.0].
    """
    if len(all_elements) <= 1:
        return 0.5

    areas = sorted(e.bbox.area for e in all_elements)
    target = el.bbox.area
    # Count how many elements have a strictly smaller area.
    rank = sum(1 for a in areas if a < target)
    return rank / (len(areas) - 1)


def is_above_fold(el: InteractiveElement, viewport_height: float = 800.0) -> float:
    """Return 1.0 if the element's top edge is above the fold, else 0.0."""
    return 1.0 if el.bbox.y < viewport_height else 0.0


def section_has_pricing(
    el: InteractiveElement,
    d1_analyses: list[D1SectionAnalysis],
) -> float:
    """Return 1.0 if the element's section has pricing, else 0.0."""
    if el.section_idx is None:
        return 0.0
    for analysis in d1_analyses:
        if analysis.section_idx == el.section_idx:
            return 1.0 if analysis.has_pricing else 0.0
    return 0.0


def href_matches_purchase_url(el: InteractiveElement) -> float:
    """Return 1.0 if the element's href matches a purchase URL pattern."""
    if not el.href:
        return 0.0
    return 1.0 if _PURCHASE_URL_PATTERNS.search(el.href) else 0.0


# ---------------------------------------------------------------------------
# Combined feature computation
# ---------------------------------------------------------------------------

def compute_heuristic_features(
    el: InteractiveElement,
    all_elements: list[InteractiveElement],
    d1_analyses: list[D1SectionAnalysis],
) -> dict[str, float]:
    """Compute all heuristic features for one element.

    Returns a dict mapping feature names to float values in [0.0, 1.0].
    """
    return {
        "has_cta_keyword": has_cta_keyword(el),
        "is_button_tag": is_button_tag(el),
        "bbox_area_percentile": bbox_area_percentile(el, all_elements),
        "is_above_fold": is_above_fold(el),
        "section_has_pricing": section_has_pricing(el, d1_analyses),
        "href_matches_purchase_url": href_matches_purchase_url(el),
    }
