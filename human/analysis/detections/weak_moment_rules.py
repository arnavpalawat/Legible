"""Weak-moment-derived UX detections.

Converts classified WeakMoment patterns (from human/analysis/weak_moments.py)
into UxDetections for the suggestion layer. These are TRIBE-based and only
fire when tribe_real=True.

Each pattern maps to a shared issue type:
  all_low                      -> attention_hierarchy (critical)
  decision_high_all_others_low -> plans_hard_to_compare (critical)
  reward_low_decision_high     -> trust_missing (warning)
  reward_low_attention_low     -> key_info_hidden (warning)
  attention_low_others_normal  -> attention_hierarchy (info)
  engagement_low_attention_normal -> attention_hierarchy (info)
"""

from __future__ import annotations

from human.analysis.detections import UxDetection
from human.config import WeakMoment

# Pattern -> (detection_id suffix, severity, description template)
_PATTERN_MAP: dict[str, tuple[str, str, str]] = {
    "all_low": (
        "all_low", "critical",
        "All four predicted brain composites suppressed — nothing registers."
    ),
    "decision_high_all_others_low": (
        "cognitive_overload", "critical",
        "Predicted decision network highly active while all other composites are suppressed — cognitive overload."
    ),
    "reward_low_decision_high": (
        "deliberation_no_value", "warning",
        "Predicted decision activity high but reward activity low — deliberating without feeling value."
    ),
    "reward_low_attention_low": (
        "disengaged", "warning",
        "Predicted reward and attention both low — the viewer has mentally checked out."
    ),
    "attention_low_others_normal": (
        "focus_drift", "info",
        "Predicted attention low while other composites are normal — focus has drifted."
    ),
    "engagement_low_attention_normal": (
        "shallow_processing", "info",
        "Predicted visual engagement low while attention is normal — content not being deeply processed."
    ),
}


def detect_all(
    weak_moments: list[WeakMoment],
    *,
    existing_tribe_sections: set[int] | None = None,
    **_kw,
) -> list[UxDetection]:
    """Convert weak moments to UxDetections.

    existing_tribe_sections: set of section_idx values that already have a TRIBE
    detection, to avoid duplicate findings for the same section. If None, no
    deduplication is performed.
    """
    out: list[UxDetection] = []
    seen_sections: set[tuple[str, int | None]] = set()

    for wm in weak_moments:
        info = _PATTERN_MAP.get(wm.pattern)
        if not info:
            continue
        suffix, severity, desc = info

        # Deduplicate: one detection per (pattern, section)
        key = (wm.pattern, wm.section_idx)
        if key in seen_sections:
            continue
        seen_sections.add(key)

        # Skip if this section already has a TRIBE detection (avoid overlap)
        if existing_tribe_sections and wm.section_idx in existing_tribe_sections:
            continue

        duration = wm.end_s - wm.start_s
        composites_str = ", ".join(
            f"{k}={v:+.2f}σ" for k, v in sorted(wm.composites.items())
        )

        out.append(UxDetection(
            detection_id=f"tribe.weak_{suffix}",
            title=f"Weak moment: {desc.split('—')[0].strip() if '—' in desc else desc[:50]}",
            description=(
                f"{desc} Duration: {duration:.1f}s "
                f"(composites: {composites_str})."
            ),
            severity=severity,
            category="engagement",
            source="tribe",
            section_idx=wm.section_idx,
            metric=composites_str,
            confidence=min(1.0, duration / 5.0),
        ))
    return out
