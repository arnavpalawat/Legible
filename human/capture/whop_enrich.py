"""Whop funnel enrichment.

Calls the Whop API to fetch plan checkout URLs and product page URLs, then
matches them against element hrefs.  Matched elements are tagged as
``source="whop_funnel"`` with maximum importance.

Graceful degradation: if the Whop API is unreachable or the key is missing,
elements are returned unchanged with a logged warning.
"""

from __future__ import annotations

import logging
import os
from copy import deepcopy

import httpx

from human.capture.models import InteractiveElement

logger = logging.getLogger(__name__)

WHOP_API_BASE = "https://api.whop.com/api/v1"


def _whop_api_key() -> str | None:
    return os.environ.get("WHOP_API_KEY")


async def _fetch_funnel_urls(store_id: str, client: httpx.AsyncClient) -> set[str]:
    """Fetch known funnel URLs (plan checkout links and product pages)."""
    urls: set[str] = set()
    headers = {
        "Authorization": f"Bearer {_whop_api_key()}",
        "Accept": "application/json",
    }

    # Fetch plans — each has a purchase_url.
    try:
        resp = await client.get(
            f"{WHOP_API_BASE}/plans",
            headers=headers,
            params={"company_id": store_id},
            timeout=10.0,
        )
        resp.raise_for_status()
        for plan in resp.json().get("data", []):
            purchase_url = plan.get("purchase_url")
            if purchase_url:
                urls.add(purchase_url)
    except Exception:
        logger.warning("Failed to fetch Whop plans.", exc_info=True)

    # Fetch products — each has a page URL.
    try:
        resp = await client.get(
            f"{WHOP_API_BASE}/products",
            headers=headers,
            params={"company_id": store_id},
            timeout=10.0,
        )
        resp.raise_for_status()
        for product in resp.json().get("data", []):
            page_url = product.get("page_url") or product.get("url")
            if page_url:
                urls.add(page_url)
    except Exception:
        logger.warning("Failed to fetch Whop products.", exc_info=True)

    return urls


def _url_matches(element_href: str | None, funnel_urls: set[str]) -> bool:
    """Check whether an element's href matches any known funnel URL.

    Uses substring matching so that query-param variations still match.
    """
    if not element_href:
        return False
    for url in funnel_urls:
        if url in element_href or element_href in url:
            return True
    return False


async def enrich_from_whop(
    elements: list[InteractiveElement],
    store_id: str,
) -> list[InteractiveElement]:
    """Return a new list with Whop-funnel elements promoted.

    Elements whose href matches a known Whop checkout or product URL are
    tagged ``source="whop_funnel"``, ``importance_prob=1.0``,
    ``conversion_score=5``.  Other elements are returned unchanged.

    If the Whop API key is missing or the API call fails, elements are
    returned as-is.
    """
    api_key = _whop_api_key()
    if not api_key:
        logger.warning("WHOP_API_KEY not set; skipping Whop enrichment.")
        return elements

    async with httpx.AsyncClient() as client:
        funnel_urls = await _fetch_funnel_urls(store_id, client)

    if not funnel_urls:
        logger.info("No funnel URLs found for store %s.", store_id)
        return elements

    logger.info("Found %d funnel URLs for store %s.", len(funnel_urls), store_id)

    enriched: list[InteractiveElement] = []
    for el in elements:
        el = deepcopy(el)
        if _url_matches(el.href, funnel_urls):
            el.source = "whop_funnel"
            el.importance_prob = 1.0
            el.conversion_score = 5
        enriched.append(el)

    matched = sum(1 for e in enriched if e.source == "whop_funnel")
    logger.info("Whop enrichment matched %d / %d elements.", matched, len(enriched))
    return enriched
