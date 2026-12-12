"""AI-powered fix suggestions for low-engagement sections (stretch goal)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from ..utils import SectionScore

logger = logging.getLogger(__name__)


@dataclass
class FixSuggestion:
    """A suggested fix for a weak section."""

    section_name: str
    score: float
    problem: str
    suggestion: str
    priority: str  # "high", "medium", "low"


def suggest_fixes(
    weak_sections: list[SectionScore],
    page_url: str,
    page_html_snippets: dict[str, str] | None = None,
) -> list[FixSuggestion]:
    """Generate fix suggestions for weak sections using Claude.

    Args:
        weak_sections: Sections flagged as low-engagement.
        page_url: The analyzed page URL.
        page_html_snippets: Optional dict of section_name → HTML content.

    Returns:
        List of FixSuggestion objects.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        logger.warning("ANTHROPIC_API_KEY not set — skipping AI suggestions.")
        return []

    import anthropic

    client = anthropic.Anthropic(api_key=api_key)

    sections_desc = []
    for ss in weak_sections:
        desc = f"- **{ss.section.name}** (score: {ss.score:.0f}/100, engagement: {ss.mean_engagement:.3f})"
        if page_html_snippets and ss.section.name in page_html_snippets:
            desc += f"\n  HTML snippet: ```{page_html_snippets[ss.section.name][:500]}```"
        sections_desc.append(desc)

    prompt = f"""You are an ecommerce UX expert. A neural engagement model (TRIBE v2)
predicted that the following sections of an ecommerce page have low visual engagement —
meaning the predicted cortical response of an average viewer drops in these areas.

Page URL: {page_url}

Weak sections:
{chr(10).join(sections_desc)}

For each section, provide:
1. A brief diagnosis of why engagement might be low (based on common ecommerce UX issues)
2. A specific, actionable fix suggestion
3. Priority (high/medium/low)

Important: These are predictions from a neural model, not eye-tracking or mind-reading.
Frame suggestions as "likely to improve visual engagement" not "guaranteed to increase sales."

Respond in JSON format: [{{"section_name": "...", "problem": "...", "suggestion": "...", "priority": "..."}}]"""

    response = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=1500,
        messages=[{"role": "user", "content": prompt}],
    )

    # Parse response
    import json

    text = response.content[0].text
    # Find JSON in response
    start = text.find("[")
    end = text.rfind("]") + 1
    if start == -1 or end == 0:
        logger.warning("Could not parse AI suggestions response.")
        return []

    suggestions_data = json.loads(text[start:end])
    suggestions = []
    for item in suggestions_data:
        # Find matching section score
        score = 0.0
        for ss in weak_sections:
            if ss.section.name == item.get("section_name", ""):
                score = ss.score
                break

        suggestions.append(FixSuggestion(
            section_name=item.get("section_name", "unknown"),
            score=score,
            problem=item.get("problem", ""),
            suggestion=item.get("suggestion", ""),
            priority=item.get("priority", "medium"),
        ))

    logger.info("Generated %d fix suggestions", len(suggestions))
    return suggestions
