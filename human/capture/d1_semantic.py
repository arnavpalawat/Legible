"""Section-level semantic analysis via Liquid D1 vision model.

For each section crop, asks D1 a structured multi-question prompt about
content presence, dark patterns, tone, and readability issues.  Results
populate :class:`D1SectionAnalysis` dataclasses.

Graceful degradation: without ``LIQUID_API_KEY``, all sections get neutral
defaults (booleans False, empty lists).
"""

from __future__ import annotations

import base64
import io
import json
import logging
import os

import httpx
from PIL import Image

from human.capture.models import D1SectionAnalysis, Section, SectionCrop

logger = logging.getLogger(__name__)

LIQUID_API_BASE = "https://api.liquid.ai/v1"

_PROMPT = """\
Analyze this webpage section image. Answer each question with the exact JSON format below.

{
  "has_value_prop": true/false,
  "has_trust_signal": true/false,
  "has_social_proof": true/false,
  "has_pricing": true/false,
  "has_shipping_info": true/false,
  "has_return_policy": true/false,
  "dark_patterns": ["list of dark pattern names found, e.g. confirmshaming, hidden costs, fake urgency"],
  "tone": "one word: professional, casual, aggressive, neutral, or urgent",
  "readability_issues": ["list of issues, e.g. text too small, low contrast, wall of text"],
  "contrast_issues": ["list of issues, e.g. light text on light background"],
  "option_count": number of selectable product options visible,
  "recommendation_block_count": number of recommendation/cross-sell blocks visible
}

Definitions:
- value_prop: a clear statement of what the product/service does and why it matters
- trust_signal: guarantees, security badges, certifications, refund policies
- social_proof: reviews, ratings, testimonials, user counts, "trusted by" statements
- dark_patterns: confirmshaming, hidden costs, fake urgency/countdown, forced continuity, misdirection, roach motel

Return ONLY the JSON object, no other text."""


def _liquid_api_key() -> str | None:
    return os.environ.get("LIQUID_API_KEY")


def _crop_to_data_url(crop_path) -> str:
    img = Image.open(crop_path)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/png;base64,{b64}"


def _parse_response(text: str, section_idx: int) -> D1SectionAnalysis:
    """Parse D1's JSON response into a D1SectionAnalysis."""
    # Strip markdown code fences if present
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("D1 semantic: failed to parse JSON for section %d", section_idx)
        return D1SectionAnalysis(section_idx=section_idx)

    return D1SectionAnalysis(
        section_idx=section_idx,
        has_value_prop=bool(data.get("has_value_prop", False)),
        has_trust_signal=bool(data.get("has_trust_signal", False)),
        has_social_proof=bool(data.get("has_social_proof", False)),
        has_pricing=bool(data.get("has_pricing", False)),
        has_shipping_info=bool(data.get("has_shipping_info", False)),
        has_return_policy=bool(data.get("has_return_policy", False)),
        dark_patterns=data.get("dark_patterns", []) or [],
        tone=str(data.get("tone", "")),
        readability_issues=data.get("readability_issues", []) or [],
        contrast_issues=data.get("contrast_issues", []) or [],
        option_count=int(data.get("option_count", 0)),
        recommendation_block_count=int(data.get("recommendation_block_count", 0)),
    )


async def _analyze_single(
    client: httpx.AsyncClient,
    api_key: str,
    crop: SectionCrop,
) -> D1SectionAnalysis:
    """Call D1 to analyze one section crop."""
    data_url = _crop_to_data_url(crop.crop_path)

    payload = {
        "model": "liquid/d1-3b",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": _PROMPT},
                ],
            }
        ],
        "max_tokens": 500,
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
    text = resp.json()["choices"][0]["message"]["content"]
    return _parse_response(text, crop.section_idx)


async def analyze_sections(
    crops: list[SectionCrop],
    sections: list[Section],
) -> list[D1SectionAnalysis]:
    """Run D1 semantic analysis on all section crops.

    Returns one :class:`D1SectionAnalysis` per crop.  Without the API key,
    returns neutral defaults for every section.
    """
    api_key = _liquid_api_key()
    if not api_key:
        logger.warning(
            "LIQUID_API_KEY not set; using neutral defaults for D1 semantic analysis."
        )
        return [D1SectionAnalysis(section_idx=c.section_idx) for c in crops]

    results: list[D1SectionAnalysis] = []
    async with httpx.AsyncClient() as client:
        for crop in crops:
            try:
                analysis = await _analyze_single(client, api_key, crop)
                results.append(analysis)
            except Exception:
                logger.warning(
                    "D1 semantic analysis failed for section %d; using defaults.",
                    crop.section_idx,
                    exc_info=True,
                )
                results.append(D1SectionAnalysis(section_idx=crop.section_idx))

    logger.info("D1 semantic: analyzed %d sections.", len(results))
    return results
