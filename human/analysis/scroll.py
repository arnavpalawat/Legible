"""Phase 4 — Scroll & Dwell Analysis.

Analyzes the Layer 1 scroll log to produce per-section scroll behavior
metrics: dwell time, speed, pauses, revisits, and behavioral signal tags.

Enhanced with tiered pause detection, structured revisit events, dwell
normalization, z-score speed, layout-shift detection, and short-section
confidence flags.
"""

from __future__ import annotations

import logging

import numpy as np

from human.capture.models import PauseEvent, RevisitEvent, ScrollEntry, Section
from human.config import TRIBE_HEIGHT, ScrollBehavior

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Pause tier definitions
# ---------------------------------------------------------------------------

PAUSE_TIERS = {
    "micro":    {"speed_max": 15, "duration_min_ms": 150, "duration_max_ms": 400},
    "reading":  {"speed_max": 10, "duration_min_ms": 400, "duration_max_ms": 3000},
    "extended": {"speed_max":  5, "duration_min_ms": 3000, "duration_max_ms": None},
}

# Minimum consecutive sub-threshold samples to filter single-sample jitter.
_MIN_PAUSE_SAMPLES = 3

# Thresholds for quick-exit detection.
_QUICK_EXIT_DWELL = 1.0  # seconds

# Short-section threshold for low-confidence speed flag.
_SHORT_SECTION_HEIGHT = 200  # px

# Layout-shift threshold.
_LAYOUT_SHIFT_THRESHOLD = 50  # px


def analyze_scroll_behavior(
    scroll_log: list[ScrollEntry],
    sections: list[Section],
    viewport_height: int = TRIBE_HEIGHT,
    scroll_speed: float = 200.0,
    sticky_header_px: int = 0,
) -> list[ScrollBehavior]:
    """Compute per-section scroll behavior from the scroll log.

    Parameters
    ----------
    scroll_log:
        Scroll samples from Layer 1 capture (50ms intervals at 20Hz).
    sections:
        Page sections with bounding boxes.
    viewport_height:
        Height of the browser viewport in pixels.
    scroll_speed:
        Nominal scroll speed in px/s for expected-dwell baseline.
    sticky_header_px:
        Height of detected sticky/fixed header in pixels.

    Returns
    -------
    One ScrollBehavior per section that was visible during the scroll.
    Sections never visible are omitted.
    """
    if not scroll_log or not sections:
        return []

    # Convert to arrays for fast math.
    times_s = np.array([e.timestamp_ms / 1000.0 for e in scroll_log], dtype=np.float64)
    positions = np.array([e.scroll_y for e in scroll_log], dtype=np.float64)

    # Extract scroll_height values for layout-shift detection.
    scroll_heights = np.array(
        [e.scroll_height if e.scroll_height is not None else 0.0 for e in scroll_log],
        dtype=np.float64,
    )

    if len(times_s) < 2:
        return []

    # Per-interval speed (px/s). Length = N-1.
    dt = np.diff(times_s)
    dt = np.where(dt == 0, 1e-6, dt)  # avoid division by zero
    speed = np.abs(np.diff(positions)) / dt

    # Layout-shift detection: intervals where scroll_height jumps > threshold.
    scroll_height_diffs = np.abs(np.diff(scroll_heights))
    layout_shifted_intervals = scroll_height_diffs > _LAYOUT_SHIFT_THRESHOLD

    # Effective viewport height accounting for sticky header.
    effective_vh = max(viewport_height - sticky_header_px, 1)

    # Page-average speed (excluding layout-shifted intervals).
    non_shifted_mask = ~layout_shifted_intervals
    if np.any(non_shifted_mask):
        page_avg_speed = float(np.mean(speed[non_shifted_mask]))
    else:
        page_avg_speed = float(np.mean(speed)) if len(speed) > 0 else 0.0

    results: list[ScrollBehavior] = []

    for sec in sections:
        sec_top = sec.bbox.y
        sec_bottom = sec.bbox.y + sec.bbox.height
        sec_height = sec.bbox.height

        # For each scroll sample, check if section overlaps viewport.
        # Viewport spans [scroll_y + sticky_header_px, scroll_y + viewport_height].
        # Section spans [sec_top, sec_bottom].
        visible = (positions + effective_vh > sec_top) & (positions + sticky_header_px < sec_bottom)

        if not np.any(visible):
            continue

        # Find visibility intervals (runs of True in `visible`).
        entries = _find_visibility_entries(visible)

        # Collect per-interval metrics only for visible intervals.
        visible_intervals = visible[:-1] | visible[1:]

        # Exclude layout-shifted intervals from speed calculations.
        clean_intervals = visible_intervals & non_shifted_mask
        vis_speeds = speed[clean_intervals] if np.any(clean_intervals) else speed[visible_intervals]

        if len(vis_speeds) == 0:
            continue

        # Dwell = sum of time intervals where section is visible.
        vis_dt = dt[visible_intervals]
        dwell_sec = float(np.sum(vis_dt))

        mean_speed = float(np.mean(vis_speeds))
        min_speed = float(np.min(vis_speeds))

        # Tiered pause detection.
        pause_events = _detect_pauses_tiered(
            speed, dt, times_s, visible_intervals, non_shifted_mask, sec.index,
        )

        # Backward-compatible pause metrics from events.
        reading_or_extended = [p for p in pause_events if p.tier in ("reading", "extended")]
        pause_count = len(reading_or_extended)
        total_pause_sec = sum(p.duration_ms / 1000.0 for p in reading_or_extended)

        # Structured revisit detection.
        revisit_events = _detect_revisits(
            entries, times_s, positions, sec_top, sec_bottom, sec.index,
        )

        # Backward-compatible revisit metrics.
        meaningful_revisits = [r for r in revisit_events if r.is_meaningful]
        revisited = len(meaningful_revisits) > 0
        revisit_count = len(entries)

        # Entry/exit times.
        vis_indices = np.where(visible)[0]
        entry_time_sec = float(times_s[vis_indices[0]])
        exit_time_sec = float(times_s[vis_indices[-1]])

        # Dwell normalization.
        expected_dwell = (sec_height + effective_vh) / scroll_speed
        excess_dwell = dwell_sec - expected_dwell

        height_ratio = sec_height / effective_vh if effective_vh > 0 else 0.0
        height_normalized_dwell = dwell_sec / height_ratio if height_ratio > 0 else 0.0

        # Short-section confidence flag.
        low_confidence_speed = sec_height < _SHORT_SECTION_HEIGHT

        # Layout-shift flag for this section.
        section_shifted_intervals = visible_intervals & layout_shifted_intervals
        layout_shift_detected = bool(np.any(section_shifted_intervals))

        # Behavioral signals.
        signals: list[str] = []
        if page_avg_speed > 0:
            if mean_speed > 2.0 * page_avg_speed:
                signals.append("fast_scroll_through")
            if mean_speed < 0.5 * page_avg_speed:
                signals.append("slow_reading")
        if pause_count > 0:
            signals.append("paused")
        if revisited:
            signals.append("revisited")
        if dwell_sec < _QUICK_EXIT_DWELL and page_avg_speed > 0 and mean_speed > page_avg_speed:
            signals.append("quick_exit")

        results.append(ScrollBehavior(
            section_idx=sec.index,
            dwell_sec=round(dwell_sec, 3),
            mean_speed_px_per_sec=round(mean_speed, 1),
            min_speed_px_per_sec=round(min_speed, 1),
            paused=pause_count > 0,
            pause_count=pause_count,
            total_pause_sec=round(total_pause_sec, 3),
            revisited=revisited,
            revisit_count=revisit_count,
            entry_time_sec=round(entry_time_sec, 3),
            exit_time_sec=round(exit_time_sec, 3),
            signals=signals,
            excess_dwell_sec=round(excess_dwell, 3),
            height_normalized_dwell=round(height_normalized_dwell, 3),
            z_speed=0.0,  # filled in second pass below
            low_confidence_speed=low_confidence_speed,
            pause_events=pause_events,
            revisit_events=revisit_events,
            layout_shift_detected=layout_shift_detected,
            sticky_header_px=sticky_header_px,
        ))

    # Second pass: z-score speed normalization across all sections.
    if results:
        all_speeds = [r.mean_speed_px_per_sec for r in results]
        page_mean = float(np.mean(all_speeds))
        page_std = float(np.std(all_speeds))
        for r in results:
            if page_std > 0:
                r.z_speed = round((r.mean_speed_px_per_sec - page_mean) / page_std, 3)
            else:
                r.z_speed = 0.0

    n_with_signals = sum(1 for r in results if r.signals)
    logger.info(
        "Scroll analysis: %d sections visible, %d with behavioral signals.",
        len(results), n_with_signals,
    )
    return results


def _find_visibility_entries(visible: np.ndarray) -> list[tuple[int, int]]:
    """Find contiguous runs of True (visibility intervals).

    Returns list of (start_idx, end_idx) for each run.
    Each run represents one "entry" of the section into the viewport.
    """
    entries: list[tuple[int, int]] = []
    in_run = False
    start = 0
    for i, v in enumerate(visible):
        if v and not in_run:
            start = i
            in_run = True
        elif not v and in_run:
            entries.append((start, i - 1))
            in_run = False
    if in_run:
        entries.append((start, len(visible) - 1))
    return entries


def _detect_pauses_tiered(
    speed: np.ndarray,
    dt: np.ndarray,
    times_s: np.ndarray,
    visible_mask: np.ndarray,
    non_shifted_mask: np.ndarray,
    section_idx: int,
) -> list[PauseEvent]:
    """Detect pauses with tiered classification: micro, reading, extended.

    Requires at least _MIN_PAUSE_SAMPLES consecutive sub-threshold samples
    to filter single-sample jitter.
    """
    # Use the most permissive speed threshold for initial detection.
    max_speed_threshold = max(tier["speed_max"] for tier in PAUSE_TIERS.values())

    is_slow = (speed < max_speed_threshold) & visible_mask & non_shifted_mask
    events: list[PauseEvent] = []

    # Scan for consecutive slow intervals.
    run_start: int | None = None
    run_speeds: list[float] = []
    run_dts: list[float] = []

    for i in range(len(is_slow)):
        if is_slow[i]:
            if run_start is None:
                run_start = i
                run_speeds = []
                run_dts = []
            run_speeds.append(float(speed[i]))
            run_dts.append(float(dt[i]))
        else:
            if run_start is not None:
                events.extend(_classify_pause_run(
                    run_start, run_speeds, run_dts, times_s, section_idx,
                ))
                run_start = None

    # Handle run at end.
    if run_start is not None:
        events.extend(_classify_pause_run(
            run_start, run_speeds, run_dts, times_s, section_idx,
        ))

    return events


def _classify_pause_run(
    run_start: int,
    run_speeds: list[float],
    run_dts: list[float],
    times_s: np.ndarray,
    section_idx: int,
) -> list[PauseEvent]:
    """Classify a run of slow samples into a tier."""
    n_samples = len(run_speeds)
    if n_samples < _MIN_PAUSE_SAMPLES:
        return []

    duration_ms = int(sum(run_dts) * 1000)
    mean_speed = float(np.mean(run_speeds))

    start_ms = int(times_s[run_start] * 1000)
    end_ms = start_ms + duration_ms

    # Determine tier by checking from most specific (extended) to least (micro).
    tier: str | None = None
    for tier_name in ("extended", "reading", "micro"):
        t = PAUSE_TIERS[tier_name]
        if mean_speed <= t["speed_max"] and duration_ms >= t["duration_min_ms"]:
            if t["duration_max_ms"] is None or duration_ms < t["duration_max_ms"]:
                tier = tier_name
                break

    # If duration exceeds micro max but speed is too high for reading, still classify.
    if tier is None:
        # Check if it qualifies as micro despite duration.
        micro = PAUSE_TIERS["micro"]
        if mean_speed <= micro["speed_max"] and duration_ms >= micro["duration_min_ms"]:
            tier = "micro"

    if tier is None:
        return []

    return [PauseEvent(
        start_ms=start_ms,
        end_ms=end_ms,
        duration_ms=duration_ms,
        mean_speed=round(mean_speed, 2),
        tier=tier,
        section_idx=section_idx,
    )]


def _detect_revisits(
    entries: list[tuple[int, int]],
    times_s: np.ndarray,
    positions: np.ndarray,
    sec_top: float,
    sec_bottom: float,
    section_idx: int,
) -> list[RevisitEvent]:
    """Detect structured revisit events with noise filtering.

    For each visibility re-entry after the first, compute gap metrics
    and classify the backtrack type.
    """
    if len(entries) < 2:
        return []

    events: list[RevisitEvent] = []

    for visit_num in range(1, len(entries)):
        prev_exit_idx = entries[visit_num - 1][1]
        curr_entry_idx = entries[visit_num][0]
        curr_exit_idx = entries[visit_num][1]

        # Gap time.
        gap_ms = int((times_s[curr_entry_idx] - times_s[prev_exit_idx]) * 1000)

        # Gap distance: max scroll distance from section during the gap.
        if curr_entry_idx > prev_exit_idx:
            gap_positions = positions[prev_exit_idx:curr_entry_idx + 1]
            # Distance from section center during gap.
            sec_center = (sec_top + sec_bottom) / 2.0
            gap_px = int(np.max(np.abs(gap_positions - sec_center)))
        else:
            gap_px = 0

        # Dwell on this revisit.
        if curr_exit_idx >= curr_entry_idx:
            dwell_on_revisit_ms = int(
                (times_s[curr_exit_idx] - times_s[curr_entry_idx]) * 1000
            )
        else:
            dwell_on_revisit_ms = 0

        # Classify backtrack type.
        backtrack_type = _classify_backtrack(
            positions, prev_exit_idx, curr_entry_idx, curr_exit_idx,
        )

        # Meaningful filter.
        is_meaningful = (
            dwell_on_revisit_ms > 300
            and gap_px > 100
            and gap_ms > 500
        )

        events.append(RevisitEvent(
            section_idx=section_idx,
            visit_number=visit_num + 1,  # 1-indexed: first revisit = visit 2
            gap_ms=gap_ms,
            gap_px=gap_px,
            dwell_on_revisit_ms=dwell_on_revisit_ms,
            backtrack_type=backtrack_type,
            is_meaningful=is_meaningful,
        ))

    return events


def _classify_backtrack(
    positions: np.ndarray,
    prev_exit_idx: int,
    curr_entry_idx: int,
    curr_exit_idx: int,
) -> str:
    """Classify backtrack type based on scroll direction after revisit.

    - "simple": scroll reversed to revisit, then continued forward.
    - "continued": scroll reversed to revisit, then continued backward.
    - "full": scroll reversed, dwelled, then returned to original position.
    """
    if curr_exit_idx <= curr_entry_idx:
        return "simple"

    exit_pos = positions[prev_exit_idx]
    revisit_pos = positions[curr_entry_idx]
    after_revisit_pos = positions[curr_exit_idx]

    # Was scroll direction reversed for the revisit?
    went_back = revisit_pos < exit_pos

    if went_back:
        if after_revisit_pos >= exit_pos:
            return "full"  # returned to original position or beyond
        elif after_revisit_pos > revisit_pos:
            return "simple"  # continued forward after brief backtrack
        else:
            return "continued"  # continued backward
    else:
        # Forward revisit (section appeared again from above).
        if after_revisit_pos <= exit_pos:
            return "full"
        elif after_revisit_pos < revisit_pos:
            return "simple"
        else:
            return "continued"
