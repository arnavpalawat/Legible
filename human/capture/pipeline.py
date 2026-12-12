"""Main capture orchestrator.

``capture_page`` is the single entry point for Layer 1.  It connects a
browser, navigates to the target URL, and runs every extraction step in
sequence, returning a :class:`CaptureResult` with all raw artifacts.
"""

from __future__ import annotations

import logging
from pathlib import Path

from dotenv import load_dotenv

from human.capture.browser import browser_context
from human.capture.crops import capture_screenshot, generate_section_crops
from human.capture.d1_classify import classify_elements
from human.capture.d1_semantic import analyze_sections
from human.capture.elements import extract_interactive_elements
from human.capture.ensemble import classify_with_ensemble
from human.capture.models import CaptureResult
from human.capture.scroll import smooth_scroll
from human.capture.sections import extract_sections
from human.capture.whop_enrich import enrich_from_whop

logger = logging.getLogger(__name__)


async def capture_page(
    url: str,
    output_dir: str | Path,
    store_id: str | None = None,
) -> CaptureResult:
    """Capture all Layer 1 artifacts for *url*.

    Parameters
    ----------
    url:
        The page URL to capture.
    output_dir:
        Directory where screenshots, crops, and video are saved.
    store_id:
        Optional Whop store/company ID.  When provided, elements are
        enriched with Whop funnel data.

    Returns
    -------
    CaptureResult
        Bundle of all outputs: screenshot, video, scroll log, sections,
        elements, and section crops.
    """
    load_dotenv()

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    crops_dir = output / "crops"

    async with browser_context() as (browser, page):
        # 1. Navigate
        logger.info("Navigating to %s", url)
        await page.goto(url, wait_until="domcontentloaded", timeout=60_000)

        # 1b. Wait for SPA hydration
        try:
            await page.wait_for_function(
                """() => {
                    // Next.js
                    if (window.__NEXT_DATA__) return true;
                    // Vue
                    if (document.querySelector('[data-v-]') || document.querySelector('.__vue-app__')) return true;
                    // React
                    if (document.querySelector('[data-reactroot]')) return true;
                    // Generic: DOM stable
                    return document.readyState === 'complete';
                }""",
                timeout=5000,
            )
        except Exception:
            pass  # Timeout is fine -- we tried

        # 2. Extract sections (DOM-only first pass)
        sections = await extract_sections(page)

        # 2b. Visual fallback: if too few sections, take screenshot early and re-run
        screenshot_path_early = None
        if len(sections) < 3:
            page_height = await page.evaluate("() => document.body.scrollHeight")
            if page_height > 2000:
                await page.evaluate("window.scrollTo(0, 0)")
                await page.wait_for_timeout(300)
                screenshot_path_early = await capture_screenshot(page, output)
                sections = await extract_sections(page, screenshot_path=screenshot_path_early)

        # 3. Extract interactive elements
        elements = await extract_interactive_elements(page, sections)

        # 4. Scroll recording (video + scroll log)
        scroll_log, video_path, _sticky_header_px = await smooth_scroll(page, output)

        # 5. Full-page screenshot (skip if already captured for visual fallback)
        if screenshot_path_early is not None:
            screenshot_path = screenshot_path_early
        else:
            await page.evaluate("window.scrollTo(0, 0)")
            await page.wait_for_timeout(300)
            screenshot_path = await capture_screenshot(page, output)

    # --- Steps below don't need the browser ---

    # 6. Generate section crops
    crops = generate_section_crops(screenshot_path, sections, crops_dir)

    # 7. Whop enrichment (if store_id provided)
    whop_store = None
    if store_id:
        from human.capture.whop_client import fetch_store
        whop_store = await fetch_store(store_id)
        if whop_store:
            elements = enrich_from_whop(elements, whop_store)

    # 8. d1 semantic analysis (section-level) — moved before classification
    #    so the ensemble step can access per-section has_pricing flags.
    d1_analyses = await analyze_sections(crops, sections)

    # 9. d1 classification
    elements = await classify_elements(elements, crops, sections)

    # 9b. Ensemble with heuristic signals
    elements = classify_with_ensemble(elements, d1_analyses)

    result = CaptureResult(
        url=url,
        screenshot_path=screenshot_path,
        video_path=video_path,
        scroll_log=scroll_log,
        sections=sections,
        elements=elements,
        crops=crops,
        d1_section_analyses=d1_analyses,
        whop_store=whop_store,
    )

    logger.info(
        "Capture complete: %d sections, %d elements, %d crops, %d scroll entries.",
        len(result.sections),
        len(result.elements),
        len(result.crops),
        len(result.scroll_log),
    )
    return result
