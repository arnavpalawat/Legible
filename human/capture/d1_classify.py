"""Liquid AI d1 classification of interactive elements.

For each element NOT already tagged as ``"whop_funnel"``, we ask the d1
vision model two questions:
1. Is this element important for a purchase decision?  (boolean -> importance_prob)
2. How critical is this element to the conversion flow?  (1-5 -> conversion_score)

The element's section crop is annotated with a red bounding box around the
element before being sent.

Graceful degradation: if the Liquid API is unavailable, all untagged elements
get ``importance_prob=0.5``, ``conversion_score=3``.
"""

from __future__ import annotations

import base64
import io
import logging
import os
from copy import deepcopy
from pathlib import Path

from PIL import Image, ImageDraw

import httpx

from human.capture.models import (
    BoundingBox,
    InteractiveElement,
    Section,
    SectionCrop,
)

logger = logging.getLogger(__name__)

LIQUID_API_BASE = "https://api.liquid.ai/v1"


def _liquid_api_key() -> str | None:
    return os.environ.get("LIQUID_API_KEY")


def _annotate_crop(
    crop_path: Path,
    element_bbox: BoundingBox,
    section_bbox: BoundingBox,
    scale_x: float,
    scale_y: float,
) -> bytes:
    """Draw a red rectangle on the crop around *element_bbox* and return PNG bytes."""
    img = Image.open(crop_path).copy()
    draw = ImageDraw.Draw(img)

    # Element bbox in crop coordinates.
    x1 = (element_bbox.x - section_bbox.x) * scale_x
    y1 = (element_bbox.y - section_bbox.y) * scale_y
    x2 = x1 + element_bbox.width * scale_x
    y2 = y1 + element_bbox.height * scale_y

    draw.rectangle([x1, y1, x2, y2], outline="red", width=3)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _image_to_data_url(png_bytes: bytes) -> str:
    b64 = base64.b64encode(png_bytes).decode()
    return f"data:image/png;base64,{b64}"


async def _classify_single(
    client: httpx.AsyncClient,
    api_key: str,
    annotated_png: bytes,
) -> tuple[float, int]:
    """Call d1 to classify one element. Returns (importance_prob, conversion_score)."""
    data_url = _image_to_data_url(annotated_png)

    payload = {
        "model": "liquid/d1-3b",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {"url": data_url},
                    },
                    {
                        "type": "text",
                        "text": (
                            "Look at the element outlined in red.\n"
                            "1. Is this element important for a visitor trying "
                            "to make a purchase decision? Answer YES or NO.\n"
                            "2. On a scale of 1-5, how critical is this element "
                            "to the conversion flow? Answer with just the number.\n"
                            "Format: YES/NO, N"
                        ),
                    },
                ],
            }
        ],
        "max_tokens": 20,
        "temperature": 0.0,
    }

    resp = await client.post(
        f"{LIQUID_API_BASE}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30.0,
    )
    resp.raise_for_status()
    text = resp.json()["choices"][0]["message"]["content"].strip()

    # Parse "YES, 4" or "NO, 2" etc.
    parts = [p.strip().upper() for p in text.split(",")]
    is_important = parts[0].startswith("YES") if parts else False
    importance_prob = 0.9 if is_important else 0.2

    score = 3  # default
    if len(parts) >= 2:
        try:
            score = int(parts[1])
            score = max(1, min(5, score))
        except ValueError:
            pass

    return importance_prob, score


def _find_crop_for_element(
    element: InteractiveElement,
    crops: list[SectionCrop],
) -> SectionCrop | None:
    """Find the crop whose section contains this element."""
    if element.section_idx is None:
        return None
    for crop in crops:
        if crop.section_idx == element.section_idx:
            return crop
    return None


async def classify_elements(
    elements: list[InteractiveElement],
    crops: list[SectionCrop],
    sections: list[Section],
) -> list[InteractiveElement]:
    """Classify untagged elements using Liquid d1 vision.

    Elements already tagged ``"whop_funnel"`` are left untouched.
    If the Liquid API is unavailable, untagged elements get default scores.
    """
    api_key = _liquid_api_key()
    use_api = api_key is not None

    if not use_api:
        logger.warning(
            "LIQUID_API_KEY not set; using default scores for d1 classification."
        )

    result: list[InteractiveElement] = []

    async with httpx.AsyncClient() as client:
        for el in elements:
            el = deepcopy(el)

            if el.source == "whop_funnel":
                result.append(el)
                continue

            crop = _find_crop_for_element(el, crops)
            if crop is None:
                # No crop available — use defaults.
                el.source = "d1_classified"
                el.importance_prob = 0.5
                el.conversion_score = 3
                result.append(el)
                continue

            section = sections[crop.section_idx] if crop.section_idx < len(sections) else None
            if section is None:
                el.source = "d1_classified"
                el.importance_prob = 0.5
                el.conversion_score = 3
                result.append(el)
                continue

            if use_api:
                try:
                    annotated = _annotate_crop(
                        crop.crop_path,
                        el.bbox,
                        section.bbox,
                        crop.scale_x,
                        crop.scale_y,
                    )
                    prob, score = await _classify_single(client, api_key, annotated)
                    el.source = "d1_classified"
                    el.importance_prob = prob
                    el.conversion_score = score
                except Exception:
                    logger.warning(
                        "d1 classification failed for element '%s'; using defaults.",
                        el.text[:40],
                        exc_info=True,
                    )
                    el.source = "d1_classified"
                    el.importance_prob = 0.5
                    el.conversion_score = 3
            else:
                el.source = "d1_classified"
                el.importance_prob = 0.5
                el.conversion_score = 3

            result.append(el)

    classified = sum(1 for e in result if e.source == "d1_classified")
    logger.info("d1 classified %d elements.", classified)
    return result
