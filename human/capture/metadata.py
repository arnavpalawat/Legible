"""DOM section extraction and scroll-to-time mapping."""

from __future__ import annotations

import logging

from ..utils import ScrollEntry, Section

logger = logging.getLogger(__name__)


async def extract_sections(page) -> list[Section]:
    """Extract semantic sections from the page DOM.

    Queries for section-like elements and returns their positions
    relative to the full page.

    Args:
        page: Playwright Page object (must be at scroll position 0).

    Returns:
        List of Section objects sorted by vertical position.
    """
    raw_sections = await page.evaluate("""() => {
        // Look for semantic elements that define page sections
        const selectors = [
            'section',
            '[role="region"]',
            'article',
            'header',
            'footer',
            'nav',
            'main > div',
            '.section',
            '[class*="section"]',
            '[class*="hero"]',
            '[class*="banner"]',
            '[class*="cta"]',
            '[class*="pricing"]',
            '[class*="testimonial"]',
            '[class*="review"]',
            '[class*="faq"]',
            '[class*="footer"]',
        ];

        const seen = new Set();
        const results = [];

        for (const selector of selectors) {
            for (const el of document.querySelectorAll(selector)) {
                // Avoid duplicates
                if (seen.has(el)) continue;
                seen.add(el);

                const rect = el.getBoundingClientRect();
                const top = rect.top + window.scrollY;
                const bottom = rect.bottom + window.scrollY;
                const height = bottom - top;

                // Skip tiny elements (< 50px tall) and hidden elements
                if (height < 50 || rect.width === 0) continue;

                // Build a human-readable name
                const tag = el.tagName.toLowerCase();
                const id = el.id ? `#${el.id}` : '';
                const cls = el.className && typeof el.className === 'string'
                    ? '.' + el.className.split(' ').filter(Boolean)[0]
                    : '';
                const heading = el.querySelector('h1, h2, h3');
                const headingText = heading
                    ? heading.textContent.trim().slice(0, 40)
                    : '';
                const name = headingText || `${tag}${id}${cls}`;

                const cssSelector = el.id
                    ? `#${el.id}`
                    : `${tag}${cls}`;

                results.push({
                    name: name,
                    top_px: Math.round(top),
                    bottom_px: Math.round(bottom),
                    selector: cssSelector,
                });
            }
        }

        // Sort by vertical position
        results.sort((a, b) => a.top_px - b.top_px);
        return results;
    }""")

    sections = [Section(**s) for s in raw_sections]

    # Deduplicate overlapping sections — keep the one with the heading name
    deduped = _deduplicate_sections(sections)

    if not deduped:
        # Fallback: divide the page into equal chunks
        page_height = await page.evaluate("document.documentElement.scrollHeight")
        chunk_height = max(500, page_height // 5)
        for i, top in enumerate(range(0, int(page_height), chunk_height)):
            bottom = min(top + chunk_height, int(page_height))
            deduped.append(Section(
                name=f"Section {i + 1}",
                top_px=top,
                bottom_px=bottom,
            ))

    logger.info("Extracted %d sections (from %d raw)", len(deduped), len(sections))
    return deduped


def _deduplicate_sections(sections: list[Section]) -> list[Section]:
    """Remove sections that are largely overlapping, keeping the more specific one."""
    if not sections:
        return []

    result = [sections[0]]
    for s in sections[1:]:
        prev = result[-1]
        # If this section overlaps >80% with the previous, skip it
        overlap_top = max(prev.top_px, s.top_px)
        overlap_bottom = min(prev.bottom_px, s.bottom_px)
        overlap = max(0, overlap_bottom - overlap_top)
        smaller_height = min(prev.bottom_px - prev.top_px, s.bottom_px - s.top_px)

        if smaller_height > 0 and overlap / smaller_height > 0.8:
            # Keep the one with a more descriptive name (not tag-based)
            if not s.name.startswith(("div", "section", "main")) and prev.name.startswith(
                ("div", "section", "main")
            ):
                result[-1] = s
            continue

        result.append(s)

    return result


def scroll_y_at_time(scroll_log: list[ScrollEntry], time_ms: float) -> float:
    """Interpolate scroll position at a given time from the scroll log."""
    if not scroll_log:
        return 0.0

    if time_ms <= scroll_log[0].timestamp_ms:
        return scroll_log[0].scroll_y
    if time_ms >= scroll_log[-1].timestamp_ms:
        return scroll_log[-1].scroll_y

    # Binary search for the bracket
    lo, hi = 0, len(scroll_log) - 1
    while lo < hi - 1:
        mid = (lo + hi) // 2
        if scroll_log[mid].timestamp_ms <= time_ms:
            lo = mid
        else:
            hi = mid

    # Linear interpolation
    t0, y0 = scroll_log[lo].timestamp_ms, scroll_log[lo].scroll_y
    t1, y1 = scroll_log[hi].timestamp_ms, scroll_log[hi].scroll_y
    if t1 == t0:
        return y0
    frac = (time_ms - t0) / (t1 - t0)
    return y0 + frac * (y1 - y0)
