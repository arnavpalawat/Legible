"""Interactive element extraction.

Finds buttons, links, submit inputs, and CTA-marked elements.  Each element
is mapped to its containing section by bounding-box overlap.
"""

from __future__ import annotations

import logging

from playwright.async_api import Page

from human.capture.models import BoundingBox, InteractiveElement, Section

logger = logging.getLogger(__name__)

_INTERACTIVE_SELECTOR = 'button, a, [role="button"], input[type="submit"], [data-cta]'


def _map_to_section(
    bbox: BoundingBox, sections: list[Section]
) -> int | None:
    """Return the index of the section with the greatest overlap, or None."""
    best_idx: int | None = None
    best_area = 0.0
    for sec in sections:
        area = bbox.overlap_area(sec.bbox)
        if area > best_area:
            best_area = area
            best_idx = sec.index
    return best_idx


async def extract_interactive_elements(
    page: Page,
    sections: list[Section],
) -> list[InteractiveElement]:
    """Return interactive elements found on *page*, each mapped to a section."""
    elements: list[InteractiveElement] = []

    for handle in await page.query_selector_all(_INTERACTIVE_SELECTOR):
        bbox_raw = await handle.bounding_box()
        if bbox_raw is None:
            continue

        # Skip invisible / zero-area elements.
        if bbox_raw["width"] <= 0 or bbox_raw["height"] <= 0:
            continue

        bbox = BoundingBox(
            x=bbox_raw["x"],
            y=bbox_raw["y"],
            width=bbox_raw["width"],
            height=bbox_raw["height"],
        )

        tag = await handle.evaluate("el => el.tagName.toLowerCase()")
        text = (await handle.inner_text()).strip()[:200] if tag != "input" else (
            await handle.get_attribute("value") or ""
        )
        href = await handle.get_attribute("href")

        section_idx = _map_to_section(bbox, sections)

        elements.append(
            InteractiveElement(
                tag=tag,
                text=text,
                href=href,
                bbox=bbox,
                section_idx=section_idx,
                source="detected",
                importance_prob=0.0,
                conversion_score=0,
            )
        )

    logger.info("Extracted %d interactive elements.", len(elements))
    return elements
