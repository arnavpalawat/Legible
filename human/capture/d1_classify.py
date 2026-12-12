"""Liquid AI d1 classification of interactive elements.

For each element NOT already tagged as ``"whop_funnel"``, we ask the d1
vision model two questions:
1. Is this element important for a purchase decision?  (Noul -> importance_prob)
2. How critical is this element to the conversion flow?  (Score -> conversion_score)

The element's section crop is annotated with a red bounding box around the
element before being sent.

Classification path priority:
1. Decision API (``decisions/v1/systemone``) -- returns calibrated Noul
   probability and probability-weighted Score float.  Source = ``"d1_decision"``.
2. Generative fallback (``chat/completions``) -- improved prompt with anchored
   rubric and few-shot examples.  Source = ``"d1_classified"``.
3. Defaults (no API key) -- ``importance_prob=0.5``, ``conversion_score=3.0``.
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
LIQUID_DECISION_API = "https://api.liquid.ai/decisions/v1/systemone"

# ---------------------------------------------------------------------------
# Prompt constants
# ---------------------------------------------------------------------------

_NOUL_QUESTION = (
    "You are classifying an interactive element on an e-commerce product page. "
    "The element is outlined in red in the image. "
    "An element is IMPORTANT if a visitor who wants to purchase would need to "
    "see, read, or click it to complete their buying decision. Examples: "
    "IMPORTANT: 'Add to Cart', 'Buy Now', pricing toggles, plan selectors, checkout links. "
    "NOT IMPORTANT: social media links, navigation, footer links, 'Share' buttons, "
    "language selectors, cookie consent, decorative elements. "
    "Most elements on a page are NOT important. "
    "Is this element important for completing a purchase?"
)

_SCORE_SCALE = [
    "1 - Decorative or site-wide navigation (logo, footer, social links)",
    "2 - Informational but not purchase-related (blog links, about page, FAQ toggle)",
    "3 - Supports the purchase decision indirectly (reviews, testimonials, feature list)",
    "4 - Directly influences the purchase decision (pricing toggle, plan comparison)",
    "5 - Required to complete a purchase (checkout button, add-to-cart, plan selector)",
]

_GENERATIVE_PROMPT = (
    "Look at the element outlined in red on this e-commerce product page.\n\n"
    "TASK: Classify this element for purchase importance.\n\n"
    "RUBRIC:\n"
    "1 - Decorative or site-wide navigation (logo, footer, social links)\n"
    "2 - Informational but not purchase-related (blog links, about page, FAQ toggle)\n"
    "3 - Supports the purchase decision indirectly (reviews, testimonials, feature list)\n"
    "4 - Directly influences the purchase decision (pricing toggle, plan comparison)\n"
    "5 - Required to complete a purchase (checkout button, add-to-cart, plan selector)\n\n"
    "EXAMPLES:\n"
    "- 'Add to Cart' button -> YES, 5\n"
    "- '$19/mo pricing toggle' -> YES, 4\n"
    "- 'Follow us on Twitter' link -> NO, 1\n\n"
    "Is this element important for a purchase decision? Answer YES or NO.\n"
    "How critical is it on the 1-5 scale above? Answer with just the number.\n"
    "Format: YES/NO, N"
)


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


# ---------------------------------------------------------------------------
# Decision API path (primary)
# ---------------------------------------------------------------------------

async def _classify_single_decision(
    client: httpx.AsyncClient,
    api_key: str,
    annotated_png: bytes,
) -> tuple[float, float]:
    """Call the decision API with Noul + Score questions.

    Returns ``(importance_prob, conversion_score)`` where
    ``importance_prob`` is a calibrated float in [0, 1] and
    ``conversion_score`` is a probability-weighted float in [1.0, 5.0].
    """
    data_url = _image_to_data_url(annotated_png)

    payload = {
        "model": "liquid/d1-3b",
        "image": data_url,
        "questions": [
            {
                "type": "noul",
                "question": _NOUL_QUESTION,
            },
            {
                "type": "score",
                "question": "Rate this element's role in the conversion flow:",
                "scale": _SCORE_SCALE,
            },
        ],
    }

    resp = await client.post(
        LIQUID_DECISION_API,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=30.0,
    )
    resp.raise_for_status()
    data = resp.json()

    # Extract structured answers.
    answers = data.get("answers", data.get("results", []))
    importance_prob = 0.5
    conversion_score = 3.0

    for answer in answers:
        q_type = answer.get("type", "")
        if q_type == "noul":
            importance_prob = float(answer.get("probability", 0.5))
        elif q_type == "score":
            conversion_score = float(answer.get("value", 3.0))
            conversion_score = max(1.0, min(5.0, conversion_score))

    return importance_prob, conversion_score


# ---------------------------------------------------------------------------
# Generative fallback path
# ---------------------------------------------------------------------------

async def _classify_single_generative(
    client: httpx.AsyncClient,
    api_key: str,
    annotated_png: bytes,
) -> tuple[float, float]:
    """Call the generative chat/completions API as fallback.

    Returns ``(importance_prob, conversion_score)`` with the improved
    anchored rubric prompt.
    """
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
                        "text": _GENERATIVE_PROMPT,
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

    score = 3.0  # default
    if len(parts) >= 2:
        try:
            score = float(parts[1])
            score = max(1.0, min(5.0, score))
        except ValueError:
            pass

    return importance_prob, score


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

async def classify_elements(
    elements: list[InteractiveElement],
    crops: list[SectionCrop],
    sections: list[Section],
) -> list[InteractiveElement]:
    """Classify untagged elements using Liquid d1 vision.

    Elements already tagged ``"whop_funnel"`` are left untouched.

    Tries the decision API first; falls back to the generative API if the
    decision endpoint is unreachable. If the Liquid API is completely
    unavailable, untagged elements get default scores.
    """
    api_key = _liquid_api_key()
    use_api = api_key is not None

    if not use_api:
        logger.warning(
            "LIQUID_API_KEY not set; using default scores for d1 classification."
        )

    # Track whether the decision API is available.  After the first
    # failure we stop trying and fall back to generative for the rest
    # of the page.
    decision_api_available = True

    result: list[InteractiveElement] = []

    async with httpx.AsyncClient() as client:
        for el in elements:
            el = deepcopy(el)

            if el.source == "whop_funnel":
                result.append(el)
                continue

            crop = _find_crop_for_element(el, crops)
            if crop is None:
                el.source = "d1_classified"
                el.importance_prob = 0.5
                el.conversion_score = 3.0
                result.append(el)
                continue

            section = sections[crop.section_idx] if crop.section_idx < len(sections) else None
            if section is None:
                el.source = "d1_classified"
                el.importance_prob = 0.5
                el.conversion_score = 3.0
                result.append(el)
                continue

            if use_api:
                annotated = _annotate_crop(
                    crop.crop_path,
                    el.bbox,
                    section.bbox,
                    crop.scale_x,
                    crop.scale_y,
                )

                # Try decision API first.
                if decision_api_available:
                    try:
                        prob, score = await _classify_single_decision(
                            client, api_key, annotated,
                        )
                        el.source = "d1_decision"
                        el.importance_prob = prob
                        el.conversion_score = score
                        result.append(el)
                        continue
                    except Exception:
                        logger.info(
                            "Decision API unavailable; falling back to generative.",
                            exc_info=True,
                        )
                        decision_api_available = False

                # Generative fallback.
                try:
                    prob, score = await _classify_single_generative(
                        client, api_key, annotated,
                    )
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
                    el.conversion_score = 3.0
            else:
                el.source = "d1_classified"
                el.importance_prob = 0.5
                el.conversion_score = 3.0

            result.append(el)

    classified = sum(
        1 for e in result if e.source in ("d1_classified", "d1_decision")
    )
    logger.info("d1 classified %d elements.", classified)
    return result
