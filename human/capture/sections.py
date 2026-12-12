"""Section extraction: identify named page regions from the DOM.

Walks the DOM for semantic elements, heading-delimited regions, and divs
with common marketing class/id names.  Returns a sorted list of ``Section``
objects with bounding boxes.
"""

from __future__ import annotations

import logging
from typing import Any

from playwright.async_api import Page

from human.capture.models import BoundingBox, Section

logger = logging.getLogger(__name__)

# Semantic elements that are always considered sections.
_SEMANTIC_SELECTORS = ["section", "main", "article", "header", "footer", "nav"]

# Headings that delimit implicit sections.
_HEADING_SELECTORS = ["h1", "h2", "h3"]

# Common class/id substrings for marketing sections.
_COMMON_NAMES = [
    "hero",
    "pricing",
    "faq",
    "testimonial",
    "feature",
    "benefit",
    "cta",
    "footer",
    "header",
    "about",
    "review",
    "comparison",
    "guarantee",
    "social-proof",
    "banner",
]

_MIN_HEIGHT_PX = 50


async def extract_sections(page: Page) -> list[Section]:
    """Return page sections sorted top-to-bottom, with duplicate/tiny ones removed."""
    raw: list[dict[str, Any]] = []

    # --- Semantic elements ---
    for sel in _SEMANTIC_SELECTORS:
        for el in await page.query_selector_all(sel):
            bbox = await el.bounding_box()
            if bbox is None:
                continue
            name = (
                await el.get_attribute("aria-label")
                or await el.get_attribute("id")
                or sel
            )
            raw.append({"name": name, "bbox": bbox})

    # --- Heading-delimited regions ---
    for sel in _HEADING_SELECTORS:
        for el in await page.query_selector_all(sel):
            bbox = await el.bounding_box()
            if bbox is None:
                continue
            text = (await el.inner_text()).strip()[:80]
            name = text or sel
            # Use the heading's parent as the section bbox if possible.
            parent = await el.evaluate_handle("el => el.parentElement")
            parent_bbox = await parent.as_element().bounding_box() if parent else None
            raw.append({"name": name, "bbox": parent_bbox or bbox})

    # --- Divs with common class/id names ---
    for keyword in _COMMON_NAMES:
        # CSS attribute selectors: class or id containing the keyword.
        for selector in [
            f'div[class*="{keyword}"]',
            f'div[id*="{keyword}"]',
        ]:
            for el in await page.query_selector_all(selector):
                bbox = await el.bounding_box()
                if bbox is None:
                    continue
                name = (
                    await el.get_attribute("aria-label")
                    or await el.get_attribute("id")
                    or keyword
                )
                raw.append({"name": name, "bbox": bbox})

    # --- Deduplicate and filter ---
    seen_keys: set[tuple[float, float, float, float]] = set()
    sections: list[Section] = []
    for item in raw:
        b = item["bbox"]
        if b["height"] < _MIN_HEIGHT_PX:
            continue
        key = (round(b["x"], 1), round(b["y"], 1), round(b["width"], 1), round(b["height"], 1))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        sections.append(
            Section(
                name=item["name"],
                bbox=BoundingBox(
                    x=b["x"], y=b["y"], width=b["width"], height=b["height"]
                ),
                index=0,  # assigned after sort
            )
        )

    # Sort top-to-bottom.
    sections.sort(key=lambda s: s.bbox.y)
    for i, sec in enumerate(sections):
        sec.index = i

    # Fallback: assign generic names where missing.
    for sec in sections:
        if not sec.name or sec.name in _SEMANTIC_SELECTORS:
            sec.name = f"Section {sec.index}"

    logger.info("Extracted %d sections.", len(sections))
    return sections
