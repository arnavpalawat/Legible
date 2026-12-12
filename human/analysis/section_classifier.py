"""Heuristic section-type classifier.

Classifies sections into semantic types (hero, pricing, cta, etc.) based on
heading keywords, element signals, and vertical position.  Used by the score
fusion module to apply section-type weighting during behavior compilation.
"""

from __future__ import annotations

import re

from human.capture.models import InteractiveElement, Section

# Valid section types returned by the classifier.
SECTION_TYPES = frozenset(
    ["hero", "social_proof", "pricing", "cta", "features", "faq", "footer", "default"]
)

# ---------------------------------------------------------------------------
# Keyword patterns (case-insensitive)
# ---------------------------------------------------------------------------

_PATTERNS: dict[str, list[str]] = {
    "hero": ["hero", "banner", "above-fold", "above fold", "landing"],
    "pricing": ["pricing", "plans", "price", "subscribe"],
    "social_proof": ["review", "testimonial", "trust", "member", "customer"],
    "cta": ["join", "start", "signup", "sign up", "get started", "buy"],
    "faq": ["faq", "question", "help", "support"],
    "footer": ["footer", "copyright", "legal"],
    "features": ["feature", "benefit", "what you get"],
}

_PRICE_RE = re.compile(r"\$\d")
_QUESTION_RE = re.compile(r"\?")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def classify_section_type(
    section: Section,
    elements: list[InteractiveElement],
    total_sections: int = 0,
) -> str:
    """Return one of :data:`SECTION_TYPES` for *section*.

    Parameters
    ----------
    section:
        The section to classify.
    elements:
        All interactive elements on the page (filtered internally to this
        section by ``section_idx``).
    total_sections:
        Total number of sections on the page.  Used for positional heuristics
        (e.g. first section = hero candidate).
    """
    name_lower = section.name.lower() if section.name else ""
    sec_elements = [e for e in elements if e.section_idx == section.index]

    # --- Keyword matching (highest priority) ---
    for stype, keywords in _PATTERNS.items():
        for kw in keywords:
            if kw in name_lower:
                return stype

    # --- Element-signal heuristics ---
    # Pricing: contains dollar-amount patterns in element text.
    for el in sec_elements:
        if _PRICE_RE.search(el.text or ""):
            return "pricing"

    # CTA: contains a high-conversion-score button.
    for el in sec_elements:
        if el.conversion_score >= 4 and el.tag == "button":
            return "cta"

    # FAQ: contains question marks in element text.
    question_count = sum(
        1 for el in sec_elements if _QUESTION_RE.search(el.text or "")
    )
    if question_count >= 2:
        return "faq"

    # --- Positional heuristics (lowest priority) ---
    if section.index == 0:
        return "hero"

    if total_sections > 0 and section.index == total_sections - 1:
        # Last section: footer candidate if name is empty or generic.
        if not name_lower or name_lower in ("", "section", "bottom"):
            return "footer"

    return "default"
