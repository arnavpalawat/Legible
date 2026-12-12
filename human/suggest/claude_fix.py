"""AI-powered diagnosis and fix suggestions via Claude API.

Enriches UnifiedSectionProfile objects with Claude-generated diagnoses
and fix hints.  Three-layer fallback:

1. Claude API (Sonnet) — rich, contextual diagnoses
2. Retry once on transient failure
3. Rule-based fallback from behavior_profile.py
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict

from human.config import (
    PageBehaviorCompilation,
    SectionScores,
    UnifiedSectionProfile,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# System prompt for Claude diagnosis
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """\
You are analyzing a store page section's user behavior data. The data includes:
- Gaze prediction (where the eye goes at 1s/3s/7s viewing windows)
- Brain composite scores (attention, engagement, reward, decision from cortical modeling)
- Scroll behavior (dwell time, speed, pauses, revisits)
- Composite scores (gaze_score, brain_score, scroll_score, overall_score)

Write a 1-2 sentence diagnosis explaining what's happening for the user at this section.
Be specific about which signals indicate the problem.
Do not claim to read minds or predict purchases. These are model predictions, not certainties.

Then provide 2-4 actionable fix hints as a JSON array of strings.

Respond ONLY with valid JSON:
{
  "diagnosis": "...",
  "fix_hints": ["...", "..."]
}
"""

_USER_TEMPLATE = """\
Section: {section_name} (index {section_idx})

Gaze data: {gaze_json}

Brain data: {brain_json}

Scroll data: {scroll_json}

Scores: gaze={gaze_score}, brain={brain_score}, scroll={scroll_score}, overall={overall_score}
Is weak: {is_weak}
"""


# ---------------------------------------------------------------------------
# Claude API call
# ---------------------------------------------------------------------------


def _call_claude(section: UnifiedSectionProfile) -> tuple[str, list[str]] | None:
    """Call Claude API for a single section. Returns (diagnosis, fix_hints) or None."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None

    try:
        import anthropic
    except ImportError:
        logger.warning("anthropic SDK not installed — skipping Claude diagnosis.")
        return None

    prompt = _USER_TEMPLATE.format(
        section_name=section.section_name,
        section_idx=section.section_idx,
        gaze_json=json.dumps(section.gaze, default=str),
        brain_json=json.dumps(section.brain, default=str),
        scroll_json=json.dumps(section.scroll, default=str),
        gaze_score=section.scores.gaze_score,
        brain_score=section.scores.brain_score,
        scroll_score=section.scores.scroll_score,
        overall_score=section.scores.overall_score,
        is_weak=section.scores.is_weak,
    )

    client = anthropic.Anthropic(api_key=api_key)

    try:
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=300,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": prompt}],
        )
        text = response.content[0].text.strip()
        parsed = json.loads(text)
        return parsed.get("diagnosis", ""), parsed.get("fix_hints", [])
    except Exception as e:
        logger.warning("Claude API call failed for section %d: %s", section.section_idx, e)
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def enrich_with_claude_diagnoses(
    compilation: PageBehaviorCompilation,
    max_sections: int = 20,
) -> PageBehaviorCompilation:
    """Enrich section profiles with Claude-generated diagnoses.

    Falls back to the existing rule-based diagnosis if the API is unavailable
    or returns an error.

    Parameters
    ----------
    compilation:
        The compiled behavior report from Phase 5.
    max_sections:
        Maximum sections to send to Claude (cost control).

    Returns
    -------
    The same PageBehaviorCompilation with updated diagnosis and fix_hints
    on each section profile.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        logger.info("No ANTHROPIC_API_KEY — keeping rule-based diagnoses.")
        return compilation

    enriched = 0
    for profile in compilation.section_profiles[:max_sections]:
        # Try Claude API (with one retry).
        result = _call_claude(profile)
        if result is None:
            result = _call_claude(profile)  # retry once

        if result is not None:
            diagnosis, hints = result
            if diagnosis:
                profile.diagnosis = diagnosis
            if hints:
                profile.fix_hints = hints
            enriched += 1

    logger.info("Claude enriched %d / %d section diagnoses.", enriched, len(compilation.section_profiles))
    return compilation


def generate_page_summary(compilation: PageBehaviorCompilation) -> str:
    """Generate a Claude-powered page-level summary.

    Falls back to the existing behavior_summary if API unavailable.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return compilation.behavior_summary

    try:
        import anthropic
    except ImportError:
        return compilation.behavior_summary

    # Build a compact representation of section scores.
    section_data = []
    for p in compilation.section_profiles:
        section_data.append({
            "name": p.section_name,
            "overall": p.scores.overall_score,
            "gaze": p.scores.gaze_score,
            "brain": p.scores.brain_score,
            "scroll": p.scores.scroll_score,
            "is_weak": p.scores.is_weak,
            "diagnosis": p.diagnosis,
        })

    prompt = (
        f"Page: {compilation.url}\n"
        f"Appeal: {compilation.appeal_score}, Flow: {compilation.flow_score}, "
        f"Human Score: {compilation.human_score}\n"
        f"Weak sections: {compilation.n_weak_sections}/{compilation.n_sections}\n"
        f"Best: {compilation.best_section}, Worst: {compilation.worst_section}\n\n"
        f"Section data:\n{json.dumps(section_data, indent=2)}\n\n"
        "Write a 2-3 sentence summary of this page's behavioral performance. "
        "Highlight the strongest and weakest signals. Be specific. "
        "Do not claim certainty — these are model predictions."
    )

    client = anthropic.Anthropic(api_key=api_key)
    try:
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=200,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.content[0].text.strip()
    except Exception as e:
        logger.warning("Claude summary failed: %s", e)
        return compilation.behavior_summary
