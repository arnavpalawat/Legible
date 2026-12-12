"""Whop funnel enrichment.

Tags page elements with Whop store data: checkout URLs, product metadata,
plan pricing. Three matching strategies:

1. URL match — element href contains a known funnel URL (checkout/product page)
2. Price text match — element text contains a known plan price string
3. Product title match — element text contains a product title

Graceful degradation: if no WhopStore is provided, elements are returned
unchanged.
"""

from __future__ import annotations

import logging
import re
from copy import deepcopy

from human.capture.models import InteractiveElement
from human.capture.whop_client import WhopStore

logger = logging.getLogger(__name__)


def _url_matches(element_href: str | None, funnel_urls: set[str]) -> str | None:
    """Return the matched funnel URL, or None."""
    if not element_href:
        return None
    for url in funnel_urls:
        if url in element_href or element_href in url:
            return url
    return None


def _build_price_lookup(store: WhopStore) -> dict[str, tuple]:
    """Build a map of normalized price strings to (plan, product) tuples.

    Matches formatted prices like "$99/mo", "$99", "99".
    """
    lookup: dict[str, tuple] = {}
    for product in store.products:
        for plan in product.plans:
            price = plan.price.strip()
            if not price:
                continue
            # Store the full price string as-is
            lookup[price.lower()] = (plan, product)
            # Also store just the numeric part for broader matching
            nums = re.findall(r"\d+(?:\.\d+)?", price)
            for n in nums:
                # Only match if it looks like a real price (not "1" or "0")
                if float(n) >= 5:
                    lookup[f"${n}"] = (plan, product)
    return lookup


def _build_title_lookup(store: WhopStore) -> dict[str, "WhopProduct"]:
    """Build a map of lowercased product titles to products."""
    from human.capture.whop_client import WhopProduct  # noqa: F811

    lookup: dict[str, WhopProduct] = {}
    for product in store.products:
        title = product.title.strip().lower()
        if len(title) >= 4:  # skip very short titles to avoid false matches
            lookup[title] = product
    return lookup


def enrich_from_whop(
    elements: list[InteractiveElement],
    store: WhopStore,
) -> list[InteractiveElement]:
    """Return a new list with Whop-enriched metadata.

    Elements whose href matches a known Whop checkout or product URL are
    tagged ``source="whop_funnel"``, ``importance_prob=1.0``,
    ``conversion_score=5``.  Additionally, elements matching by price text
    or product title get Whop metadata fields populated.
    """
    price_lookup = _build_price_lookup(store)
    title_lookup = _build_title_lookup(store)

    enriched: list[InteractiveElement] = []
    for el in elements:
        el = deepcopy(el)

        # Strategy 1: URL match
        matched_url = _url_matches(el.href, store.funnel_urls)
        if matched_url:
            el.source = "whop_funnel"
            el.importance_prob = 1.0
            el.conversion_score = 5.0
            # Find which plan this URL belongs to
            for product in store.products:
                for plan in product.plans:
                    if plan.purchase_url and (
                        plan.purchase_url in matched_url or matched_url in plan.purchase_url
                    ):
                        el.whop_plan_id = plan.plan_id
                        el.whop_product_id = product.product_id
                        el.whop_price = plan.price
                        el.whop_trial_days = plan.trial_days
                        el.whop_member_count = product.member_count
                        break
                if el.whop_plan_id:
                    break

        # Strategy 2: Price text match (only if not already matched)
        if not el.whop_plan_id and el.text:
            text_lower = el.text.strip().lower()
            for price_key, (plan, product) in price_lookup.items():
                if price_key in text_lower:
                    el.whop_plan_id = plan.plan_id
                    el.whop_product_id = product.product_id
                    el.whop_price = plan.price
                    el.whop_trial_days = plan.trial_days
                    el.whop_member_count = product.member_count
                    break

        # Strategy 3: Product title match (only if not already matched)
        if not el.whop_product_id and el.text:
            text_lower = el.text.strip().lower()
            for title, product in title_lookup.items():
                if title in text_lower:
                    el.whop_product_id = product.product_id
                    el.whop_member_count = product.member_count
                    break

        enriched.append(el)

    matched = sum(1 for e in enriched if e.source == "whop_funnel")
    metadata = sum(1 for e in enriched if e.whop_product_id or e.whop_plan_id)
    logger.info(
        "Whop enrichment: %d/%d funnel-matched, %d/%d with metadata.",
        matched, len(enriched), metadata, len(enriched),
    )
    return enriched
