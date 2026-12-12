"""Shared Whop API client for the human capture pipeline.

Fetches store metadata, products with plans, and reviews. Mirrors the
TypeScript client in mcp/src/whop.ts.

Graceful degradation: returns None when WHOP_API_KEY is unset or the
API is unreachable.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass, field

import httpx

logger = logging.getLogger(__name__)

BASE = "https://api.whop.com/api/v1"
VERSION = "2026-12-09-3"
MAX_PAGES = 10
CONCURRENCY = 5


def _api_key() -> str | None:
    return os.environ.get("WHOP_API_KEY")


def _headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "Api-Version-Date": VERSION,
        "Accept": "application/json",
    }


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class WhopPlan:
    plan_id: str
    product_id: str
    title: str | None
    price: str
    billing_type: str
    billing_period_days: int | None
    trial_days: int | None
    purchase_url: str


@dataclass
class WhopProduct:
    product_id: str
    title: str
    description: str | None
    member_count: int
    avg_rating: float | None
    review_count: int
    plans: list[WhopPlan] = field(default_factory=list)


@dataclass
class WhopStore:
    company_id: str
    name: str
    route: str
    description: str | None
    target_audience: str | None
    products: list[WhopProduct] = field(default_factory=list)
    reviews: list[dict] = field(default_factory=list)
    funnel_urls: set[str] = field(default_factory=set)


# ---------------------------------------------------------------------------
# API calls
# ---------------------------------------------------------------------------


async def _get_json(
    client: httpx.AsyncClient,
    path: str,
    headers: dict[str, str],
    params: dict[str, str] | None = None,
) -> dict:
    resp = await client.get(f"{BASE}{path}", headers=headers, params=params, timeout=15.0)
    resp.raise_for_status()
    return resp.json()


async def _list_all(
    client: httpx.AsyncClient,
    path: str,
    headers: dict[str, str],
    params: dict[str, str],
) -> list[dict]:
    """Paginate through a Whop list endpoint (up to MAX_PAGES pages)."""
    out: list[dict] = []
    after: str | None = None
    for _ in range(MAX_PAGES):
        p = {"first": "100", **params}
        if after:
            p["after"] = after
        data = await _get_json(client, path, headers, p)
        out.extend(data.get("data", []))
        page_info = data.get("page_info", {})
        if not page_info.get("has_next_page") or not page_info.get("end_cursor"):
            break
        after = page_info["end_cursor"]
    return out


async def _fetch_company(
    client: httpx.AsyncClient, store_id: str, headers: dict[str, str],
) -> dict | None:
    try:
        data = await _get_json(client, f"/companies/{store_id}", headers)
        return data
    except Exception:
        logger.warning("Failed to fetch Whop company %s.", store_id, exc_info=True)
        return None


async def _fetch_products(
    client: httpx.AsyncClient, company_id: str, headers: dict[str, str],
) -> list[dict]:
    try:
        return await _list_all(client, "/products", headers, {"account_id": company_id})
    except Exception:
        logger.warning("Failed to fetch Whop products.", exc_info=True)
        return []


async def _fetch_variants(
    client: httpx.AsyncClient, product_id: str, headers: dict[str, str],
) -> list[dict]:
    try:
        return await _list_all(client, "/variants", headers, {"product_ids": product_id})
    except Exception:
        logger.warning("Failed to fetch variants for product %s.", product_id, exc_info=True)
        return []


async def _fetch_reviews(
    client: httpx.AsyncClient, product_id: str, headers: dict[str, str],
) -> list[dict]:
    try:
        data = await _get_json(client, "/reviews", headers, {
            "product_id": product_id, "first": "20", "order": "stars",
        })
        return data.get("data", [])
    except Exception:
        logger.warning("Failed to fetch reviews for product %s.", product_id, exc_info=True)
        return []


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


async def fetch_store(store_id: str) -> WhopStore | None:
    """Fetch a complete Whop store snapshot: company + products + plans + reviews.

    Returns None if WHOP_API_KEY is unset or the company fetch fails.
    Individual product/plan/review failures are logged and skipped.
    """
    api_key = _api_key()
    if not api_key:
        logger.info("WHOP_API_KEY not set; skipping Whop store fetch.")
        return None

    headers = _headers(api_key)

    async with httpx.AsyncClient() as client:
        company = await _fetch_company(client, store_id, headers)
        if not company:
            return None

        company_id = company.get("id", store_id)
        raw_products = await _fetch_products(client, company_id, headers)

        # Fetch variants and reviews in parallel, bounded concurrency.
        sem = asyncio.Semaphore(CONCURRENCY)

        async def fetch_product_details(prod: dict) -> WhopProduct:
            async with sem:
                pid = prod["id"]
                raw_variants, raw_reviews = await asyncio.gather(
                    _fetch_variants(client, pid, headers),
                    _fetch_reviews(client, pid, headers),
                )
            plans = []
            for v in raw_variants:
                plans.append(WhopPlan(
                    plan_id=v["id"],
                    product_id=pid,
                    title=v.get("title"),
                    price=v.get("formatted_price", ""),
                    billing_type=v.get("billing_type", ""),
                    billing_period_days=v.get("billing_period"),
                    trial_days=v.get("trial_period_days"),
                    purchase_url=v.get("purchase_url", ""),
                ))
            rating = prod.get("average_review_rating")
            return WhopProduct(
                product_id=pid,
                title=prod.get("title", ""),
                description=prod.get("description"),
                member_count=prod.get("member_count", 0),
                avg_rating=float(rating) if rating is not None else None,
                review_count=prod.get("published_reviews_count", 0),
                plans=plans,
            ), raw_reviews

        tasks = [fetch_product_details(p) for p in raw_products]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        products: list[WhopProduct] = []
        all_reviews: list[dict] = []
        funnel_urls: set[str] = set()

        for r in results:
            if isinstance(r, Exception):
                logger.warning("Product detail fetch failed: %s", r)
                continue
            product, reviews = r
            products.append(product)
            all_reviews.extend(reviews)
            for plan in product.plans:
                if plan.purchase_url:
                    funnel_urls.add(plan.purchase_url)

    store = WhopStore(
        company_id=company_id,
        name=company.get("title", ""),
        route=company.get("route", store_id),
        description=company.get("description"),
        target_audience=company.get("target_audience"),
        products=products,
        reviews=all_reviews[:20],
        funnel_urls=funnel_urls,
    )

    logger.info(
        "Fetched Whop store %s: %d products, %d plans, %d reviews, %d funnel URLs.",
        store.name, len(products),
        sum(len(p.plans) for p in products),
        len(all_reviews), len(funnel_urls),
    )
    return store
