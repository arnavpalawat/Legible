"""Tests for d1 classification."""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from human.capture.d1_classify import classify_elements
from human.capture.models import BoundingBox, InteractiveElement, Section, SectionCrop


def _make_element(
    source: str = "detected",
    section_idx: int = 0,
) -> InteractiveElement:
    return InteractiveElement(
        tag="button",
        text="Buy Now",
        href=None,
        bbox=BoundingBox(x=100, y=50, width=120, height=40),
        section_idx=section_idx,
        source=source,
    )


@pytest.mark.asyncio
async def test_no_api_key_uses_defaults(sample_sections, sample_crops):
    """Without LIQUID_API_KEY, untagged elements get default scores."""
    elements = [_make_element()]

    with patch.dict("os.environ", {}, clear=True):
        result = await classify_elements(elements, sample_crops, sample_sections)

    assert result[0].source == "d1_classified"
    assert result[0].importance_prob == 0.5
    assert result[0].conversion_score == 3


@pytest.mark.asyncio
async def test_whop_funnel_elements_untouched(sample_sections, sample_crops):
    """Elements already tagged whop_funnel are not reclassified."""
    el = _make_element(source="whop_funnel")
    el.importance_prob = 1.0
    el.conversion_score = 5

    with patch.dict("os.environ", {}, clear=True):
        result = await classify_elements([el], sample_crops, sample_sections)

    assert result[0].source == "whop_funnel"
    assert result[0].importance_prob == 1.0
    assert result[0].conversion_score == 5


@pytest.mark.asyncio
async def test_api_success(sample_sections, sample_crops):
    """When API is available, elements get classified scores."""
    api_response = {
        "choices": [{"message": {"content": "YES, 4"}}]
    }
    mock_resp = MagicMock()
    mock_resp.json.return_value = api_response
    mock_resp.raise_for_status = MagicMock()

    with patch.dict("os.environ", {"LIQUID_API_KEY": "test_key"}):
        with patch("human.capture.d1_classify.httpx.AsyncClient") as MockClient:
            client_instance = AsyncMock()
            client_instance.post = AsyncMock(return_value=mock_resp)
            client_instance.__aenter__ = AsyncMock(return_value=client_instance)
            client_instance.__aexit__ = AsyncMock(return_value=False)
            MockClient.return_value = client_instance

            elements = [_make_element()]
            result = await classify_elements(elements, sample_crops, sample_sections)

    assert result[0].source == "d1_classified"
    assert result[0].importance_prob == 0.9  # YES -> 0.9
    assert result[0].conversion_score == 4


@pytest.mark.asyncio
async def test_api_no_response(sample_sections, sample_crops):
    """When API returns NO, importance_prob is low."""
    api_response = {
        "choices": [{"message": {"content": "NO, 2"}}]
    }
    mock_resp = MagicMock()
    mock_resp.json.return_value = api_response
    mock_resp.raise_for_status = MagicMock()

    with patch.dict("os.environ", {"LIQUID_API_KEY": "test_key"}):
        with patch("human.capture.d1_classify.httpx.AsyncClient") as MockClient:
            client_instance = AsyncMock()
            client_instance.post = AsyncMock(return_value=mock_resp)
            client_instance.__aenter__ = AsyncMock(return_value=client_instance)
            client_instance.__aexit__ = AsyncMock(return_value=False)
            MockClient.return_value = client_instance

            elements = [_make_element()]
            result = await classify_elements(elements, sample_crops, sample_sections)

    assert result[0].importance_prob == 0.2  # NO -> 0.2
    assert result[0].conversion_score == 2


@pytest.mark.asyncio
async def test_api_failure_falls_back(sample_sections, sample_crops):
    """When API call raises, element gets default scores."""
    with patch.dict("os.environ", {"LIQUID_API_KEY": "test_key"}):
        with patch("human.capture.d1_classify.httpx.AsyncClient") as MockClient:
            client_instance = AsyncMock()
            client_instance.post = AsyncMock(side_effect=Exception("timeout"))
            client_instance.__aenter__ = AsyncMock(return_value=client_instance)
            client_instance.__aexit__ = AsyncMock(return_value=False)
            MockClient.return_value = client_instance

            elements = [_make_element()]
            result = await classify_elements(elements, sample_crops, sample_sections)

    assert result[0].source == "d1_classified"
    assert result[0].importance_prob == 0.5
    assert result[0].conversion_score == 3


@pytest.mark.asyncio
async def test_no_crop_for_element(sample_sections):
    """Element with no matching crop gets default scores."""
    el = _make_element(section_idx=99)  # No crop for index 99

    with patch.dict("os.environ", {}, clear=True):
        result = await classify_elements([el], [], sample_sections)

    assert result[0].source == "d1_classified"
    assert result[0].importance_prob == 0.5
