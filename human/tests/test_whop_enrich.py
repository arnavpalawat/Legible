"""Tests for Whop funnel enrichment."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from human.capture.models import BoundingBox, InteractiveElement
from human.capture.whop_enrich import enrich_from_whop


def _make_element(href: str | None = None, text: str = "Click") -> InteractiveElement:
    return InteractiveElement(
        tag="a",
        text=text,
        href=href,
        bbox=BoundingBox(x=0, y=0, width=100, height=40),
        section_idx=0,
    )


def _make_httpx_response(json_data: dict) -> MagicMock:
    """Create a mock httpx.Response with sync .json() and .raise_for_status()."""
    resp = MagicMock()
    resp.json.return_value = json_data
    resp.raise_for_status.return_value = None
    return resp


@pytest.mark.asyncio
async def test_no_api_key_returns_unchanged():
    """Without WHOP_API_KEY, elements are returned unchanged."""
    elements = [_make_element(href="/checkout/plan_1")]
    with patch.dict("os.environ", {}, clear=True):
        result = await enrich_from_whop(elements, "store_123")
    assert result[0].source == "detected"


@pytest.mark.asyncio
async def test_matching_href_gets_whop_funnel():
    """Elements with hrefs matching funnel URLs get whop_funnel tagging."""
    plans_response = _make_httpx_response({
        "data": [{"purchase_url": "https://whop.com/checkout/plan_1"}],
    })
    products_response = _make_httpx_response({"data": []})

    async def mock_get(url, **kwargs):
        if "plans" in url:
            return plans_response
        return products_response

    with patch.dict("os.environ", {"WHOP_API_KEY": "test_key"}):
        with patch("human.capture.whop_enrich.httpx.AsyncClient") as MockClient:
            client_instance = AsyncMock()
            client_instance.get = AsyncMock(side_effect=mock_get)
            client_instance.__aenter__ = AsyncMock(return_value=client_instance)
            client_instance.__aexit__ = AsyncMock(return_value=False)
            MockClient.return_value = client_instance

            elements = [
                _make_element(href="https://whop.com/checkout/plan_1", text="Buy"),
                _make_element(href="/about", text="About"),
            ]
            result = await enrich_from_whop(elements, "store_123")

    assert result[0].source == "whop_funnel"
    assert result[0].importance_prob == 1.0
    assert result[0].conversion_score == 5
    # Non-matching element stays as detected.
    assert result[1].source == "detected"


@pytest.mark.asyncio
async def test_api_failure_returns_unchanged():
    """If the Whop API fails, elements are returned unchanged."""
    with patch.dict("os.environ", {"WHOP_API_KEY": "test_key"}):
        with patch("human.capture.whop_enrich.httpx.AsyncClient") as MockClient:
            client_instance = AsyncMock()
            client_instance.get = AsyncMock(side_effect=Exception("API down"))
            client_instance.__aenter__ = AsyncMock(return_value=client_instance)
            client_instance.__aexit__ = AsyncMock(return_value=False)
            MockClient.return_value = client_instance

            elements = [_make_element(href="/checkout")]
            result = await enrich_from_whop(elements, "store_123")

    assert result[0].source == "detected"


@pytest.mark.asyncio
async def test_does_not_mutate_original():
    """Original elements are not mutated."""
    plans_response = _make_httpx_response({"data": [{"purchase_url": "/checkout/plan_1"}]})
    products_response = _make_httpx_response({"data": []})

    async def mock_get(url, **kwargs):
        if "plans" in url:
            return plans_response
        return products_response

    original = _make_element(href="/checkout/plan_1")

    with patch.dict("os.environ", {"WHOP_API_KEY": "test_key"}):
        with patch("human.capture.whop_enrich.httpx.AsyncClient") as MockClient:
            client_instance = AsyncMock()
            client_instance.get = AsyncMock(side_effect=mock_get)
            client_instance.__aenter__ = AsyncMock(return_value=client_instance)
            client_instance.__aexit__ = AsyncMock(return_value=False)
            MockClient.return_value = client_instance

            await enrich_from_whop([original], "store_123")

    assert original.source == "detected"
