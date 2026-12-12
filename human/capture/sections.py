"""Section extraction: identify named page regions from the DOM.

Walks the DOM for semantic elements, heading-delimited regions, and divs
with common marketing class/id names.  Returns a sorted list of ``Section``
objects with bounding boxes.
"""

from __future__ import annotations

import logging
from pathlib import Path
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
    "plan",
    "tier",
    "checkout",
    "community",
    "membership",
    "creator",
    "included",
    "access",
]

_MIN_HEIGHT_PX = 150
_MAX_ANCESTOR_CLIMB = 8
_SEMANTIC_CONTAINERS = {"section", "article", "main"}
_MAX_SECTIONS = 15
_MIN_SECTIONS_FOR_TALL_PAGE = 3
_TALL_PAGE_THRESHOLD = 2000


async def _find_section_ancestor(heading_el: Any, min_height: int = 250) -> tuple[Any, dict | None]:
    """Walk up the DOM from a heading to find the enclosing visual section."""
    current = heading_el
    for _ in range(_MAX_ANCESTOR_CLIMB):
        parent_handle = await current.evaluate_handle("el => el.parentElement")
        if parent_handle is None:
            break
        parent_el = parent_handle.as_element()
        if parent_el is None:
            break
        bbox = await parent_el.bounding_box()
        if bbox and bbox["height"] >= min_height:
            return parent_el, bbox
        tag = await parent_el.evaluate("el => el.tagName.toLowerCase()")
        if tag in _SEMANTIC_CONTAINERS:
            return parent_el, bbox
        current = parent_handle
    # Fallback: return the heading's own bbox
    return heading_el, await heading_el.bounding_box()


def _union_bbox(a: BoundingBox, b: BoundingBox) -> BoundingBox:
    """Return the smallest bounding box containing both *a* and *b*."""
    x = min(a.x, b.x)
    y = min(a.y, b.y)
    x2 = max(a.x2, b.x2)
    y2 = max(a.y2, b.y2)
    return BoundingBox(x=x, y=y, width=x2 - x, height=y2 - y)


def _merge_overlapping_sections(sections: list[Section], iou_threshold: float = 0.5) -> list[Section]:
    """Merge section pairs that overlap by more than *iou_threshold* of the smaller's area."""
    merged = True
    while merged:
        merged = False
        for i in range(len(sections)):
            for j in range(i + 1, len(sections)):
                overlap = sections[i].bbox.overlap_area(sections[j].bbox)
                smaller_area = min(sections[i].bbox.area, sections[j].bbox.area)
                larger_area = max(sections[i].bbox.area, sections[j].bbox.area)
                # A section nested inside one at least twice its size (a pricing card inside
                # the pricing section, everything inside a page wrapper) is structure, not a
                # duplicate: merging it would collapse the whole page into one section.
                nested = smaller_area > 0 and overlap / smaller_area >= 0.9 and larger_area >= 2 * smaller_area
                if smaller_area > 0 and overlap / smaller_area > iou_threshold and not nested:
                    merged_bbox = _union_bbox(sections[i].bbox, sections[j].bbox)
                    name = sections[i].name if len(sections[i].name) > len(sections[j].name) else sections[j].name
                    # Keep higher confidence and prefer more specific source
                    confidence = max(sections[i].confidence, sections[j].confidence)
                    source = sections[i].source if sections[i].confidence >= sections[j].confidence else sections[j].source
                    sections[i] = Section(name=name, bbox=merged_bbox, index=0, confidence=confidence, source=source)
                    sections.pop(j)
                    merged = True
                    break
            if merged:
                break
    return sections


def _cap_sections(sections: list[Section], max_count: int = _MAX_SECTIONS) -> list[Section]:
    """Iteratively merge the two closest sections (by vertical gap) until at or below *max_count*."""
    while len(sections) > max_count:
        # Find pair with smallest vertical gap
        min_gap = float("inf")
        merge_idx = 0
        for i in range(len(sections) - 1):
            gap = sections[i + 1].bbox.y - sections[i].bbox.y2
            if gap < min_gap:
                min_gap = gap
                merge_idx = i
        # Merge the closest pair
        a, b = sections[merge_idx], sections[merge_idx + 1]
        merged_bbox = _union_bbox(a.bbox, b.bbox)
        name = a.name if len(a.name) > len(b.name) else b.name
        confidence = max(a.confidence, b.confidence)
        source = a.source if a.confidence >= b.confidence else b.source
        sections[merge_idx] = Section(name=name, bbox=merged_bbox, index=0, confidence=confidence, source=source)
        sections.pop(merge_idx + 1)
    return sections


async def extract_sections(page: Page, screenshot_path: Path | None = None) -> list[Section]:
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
            raw.append({"name": name, "bbox": bbox, "source": "dom_semantic"})

    # --- Heading-delimited regions (with ancestor climbing) ---
    for sel in _HEADING_SELECTORS:
        for el in await page.query_selector_all(sel):
            bbox = await el.bounding_box()
            if bbox is None:
                continue
            text = (await el.inner_text()).strip()[:80]
            name = text or sel
            ancestor_el, ancestor_bbox = await _find_section_ancestor(el, min_height=250)
            raw.append({"name": name, "bbox": ancestor_bbox or bbox, "source": "dom_heading"})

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
                raw.append({"name": name, "bbox": bbox, "source": "dom_class"})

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
                source=item.get("source", "dom_semantic"),
            )
        )

    # --- Overlap merge pass ---
    sections = _merge_overlapping_sections(sections)

    # Sort top-to-bottom.
    sections.sort(key=lambda s: s.bbox.y)

    # --- Max section cap ---
    sections = _cap_sections(sections)

    # Re-assign indices after sort and merge.
    for i, sec in enumerate(sections):
        sec.index = i

    # Fallback: assign generic names where missing.
    for sec in sections:
        if not sec.name or sec.name in _SEMANTIC_SELECTORS:
            sec.name = f"Section {sec.index}"

    # --- Visual fallback for under-segmented tall pages ---
    if len(sections) < _MIN_SECTIONS_FOR_TALL_PAGE and screenshot_path is not None:
        page_height = await page.evaluate("() => document.body.scrollHeight")
        if page_height > _TALL_PAGE_THRESHOLD:
            from human.capture.visual_boundaries import (
                detect_background_boundaries,
                visual_sections_from_boundaries,
            )
            bg_boundaries = detect_background_boundaries(screenshot_path)
            visual_secs = visual_sections_from_boundaries(bg_boundaries, page_height, source="visual_bg")
            # Merge visual sections with existing DOM sections
            all_sections = sections + visual_secs
            all_sections = _merge_overlapping_sections(all_sections)
            all_sections.sort(key=lambda s: s.bbox.y)
            all_sections = _cap_sections(all_sections)
            for i, sec in enumerate(all_sections):
                sec.index = i
            sections = all_sections

    logger.info("Extracted %d sections.", len(sections))
    return sections
