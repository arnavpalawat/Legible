"""Scroll-derived UX detections.

Uses per-section scroll behavior (Layer 4) to detect problems that
the gaze and brain models can't see: content skipped too fast, sections
revisited (suggesting confusion), and prolonged pauses (hesitation).

These are "prediction" claims — the scroll data comes from a simulated
average viewer, not a real person.
"""

from __future__ import annotations

from human.analysis.detections import UxDetection
from human.config import ScrollBehavior


def detect_fast_skip(
    scroll_behaviors: list[ScrollBehavior],
) -> list[UxDetection]:
    """Section dwell < 1s and speed > 2x page average -> content was skipped."""
    if not scroll_behaviors:
        return []
    speeds = [sb.mean_speed_px_per_sec for sb in scroll_behaviors if sb.mean_speed_px_per_sec > 0]
    if not speeds:
        return []
    avg_speed = sum(speeds) / len(speeds)
    out: list[UxDetection] = []
    for sb in scroll_behaviors:
        if sb.dwell_sec < 1.0 and sb.mean_speed_px_per_sec > 2 * avg_speed:
            out.append(UxDetection(
                detection_id="scroll.fast_skip",
                title="Section scrolled past quickly",
                description=(
                    f"Section {sb.section_idx} had only {sb.dwell_sec:.1f}s of dwell "
                    f"time at {sb.mean_speed_px_per_sec:.0f} px/s "
                    f"(page average: {avg_speed:.0f} px/s). Content here may be missed."
                ),
                severity="warning",
                category="engagement",
                source="scroll",
                section_idx=sb.section_idx,
                metric=f"dwell={sb.dwell_sec:.1f}s, speed={sb.mean_speed_px_per_sec:.0f}px/s, avg={avg_speed:.0f}px/s",
                confidence=0.6,
            ))
    return out


def detect_back_scroll(
    scroll_behaviors: list[ScrollBehavior],
) -> list[UxDetection]:
    """Section revisited 2+ times -> confusion or comparison difficulty."""
    out: list[UxDetection] = []
    for sb in scroll_behaviors:
        if sb.revisit_count >= 2:
            out.append(UxDetection(
                detection_id="scroll.back_scroll",
                title="Section revisited multiple times",
                description=(
                    f"Section {sb.section_idx} was scrolled back to "
                    f"{sb.revisit_count} times, suggesting the viewer needed "
                    "to re-read or compare information."
                ),
                severity="warning" if sb.revisit_count >= 3 else "info",
                category="engagement",
                source="scroll",
                section_idx=sb.section_idx,
                metric=f"revisits={sb.revisit_count}",
                confidence=min(1.0, 0.4 + 0.2 * sb.revisit_count),
            ))
    return out


def detect_prolonged_pause(
    scroll_behaviors: list[ScrollBehavior],
    section_means: dict[int, dict[str, float]] | None = None,
) -> list[UxDetection]:
    """Pause > 3s at a section with below-average reward composite -> hesitation."""
    out: list[UxDetection] = []
    for sb in scroll_behaviors:
        if sb.total_pause_sec < 3.0:
            continue
        # If we have brain data, only flag when reward is below average (< 0)
        if section_means:
            means = section_means.get(sb.section_idx, {})
            reward = means.get("reward", 0.0)
            if reward >= 0:
                continue
        out.append(UxDetection(
            detection_id="scroll.prolonged_pause",
            title="Prolonged pause suggesting hesitation",
            description=(
                f"Section {sb.section_idx} had {sb.total_pause_sec:.1f}s of "
                f"pauses across {sb.pause_count} stops, suggesting the viewer "
                "hesitated or struggled with the content."
            ),
            severity="warning" if sb.total_pause_sec >= 5.0 else "info",
            category="trust",
            source="scroll",
            section_idx=sb.section_idx,
            metric=f"pause_total={sb.total_pause_sec:.1f}s, pause_count={sb.pause_count}",
            confidence=min(1.0, sb.total_pause_sec / 10.0),
        ))
    return out


def detect_all(
    scroll_behaviors: list[ScrollBehavior],
    section_means: dict[int, dict[str, float]] | None = None,
    **_kw,
) -> list[UxDetection]:
    """Run all scroll detections."""
    return (
        detect_fast_skip(scroll_behaviors)
        + detect_back_scroll(scroll_behaviors)
        + detect_prolonged_pause(scroll_behaviors, section_means)
    )
