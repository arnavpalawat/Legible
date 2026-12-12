"""Phase 4 — Scroll & Dwell Analysis.

Analyzes the Layer 1 scroll log to produce per-section scroll behavior
metrics: dwell time, speed, pauses, revisits, and behavioral signal tags.
"""

from __future__ import annotations

import logging
from dataclasses import replace

import numpy as np

from human.capture.models import ScrollEntry, Section
from human.config import TRIBE_HEIGHT, ScrollBehavior

logger = logging.getLogger(__name__)

# Thresholds from docs/workflows/human-benchmarking.md §4.2
_PAUSE_SPEED_THRESHOLD = 10.0  # px/s — below this counts as paused
_PAUSE_MIN_DURATION = 0.5  # seconds — minimum pause length to count
_QUICK_EXIT_DWELL = 1.0  # seconds — dwell below this + fast speed = quick exit


def analyze_scroll_behavior(
    scroll_log: list[ScrollEntry],
    sections: list[Section],
    viewport_height: int = TRIBE_HEIGHT,
) -> list[ScrollBehavior]:
    """Compute per-section scroll behavior from the scroll log.

    Parameters
    ----------
    scroll_log:
        Scroll samples from Layer 1 capture (100ms intervals).
    sections:
        Page sections with bounding boxes.
    viewport_height:
        Height of the browser viewport in pixels.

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

    if len(times_s) < 2:
        return []

    # Per-interval speed (px/s). Length = N-1.
    dt = np.diff(times_s)
    dt = np.where(dt == 0, 1e-6, dt)  # avoid division by zero
    speed = np.abs(np.diff(positions)) / dt

    # Page-average speed (used for signal thresholds).
    page_avg_speed = float(np.mean(speed)) if len(speed) > 0 else 0.0

    results: list[ScrollBehavior] = []

    for sec in sections:
        sec_top = sec.bbox.y
        sec_bottom = sec.bbox.y + sec.bbox.height

        # For each scroll sample, check if section overlaps viewport.
        # Viewport spans [scroll_y, scroll_y + viewport_height].
        # Section spans [sec_top, sec_bottom].
        # Overlap when: scroll_y < sec_bottom AND scroll_y + viewport_height > sec_top.
        visible = (positions < sec_bottom) & (positions + viewport_height > sec_top)

        if not np.any(visible):
            continue

        # Find visibility intervals (runs of True in `visible`).
        entries = _find_visibility_entries(visible)
        revisit_count = len(entries)

        # Collect per-interval metrics only for visible intervals.
        # For speed array (N-1 elements), interval i corresponds to the
        # transition from sample i to i+1. It's "visible" if either endpoint is.
        visible_intervals = visible[:-1] | visible[1:]
        vis_speeds = speed[visible_intervals]

        if len(vis_speeds) == 0:
            continue

        # Dwell = sum of time intervals where section is visible.
        vis_dt = dt[visible_intervals]
        dwell_sec = float(np.sum(vis_dt))

        mean_speed = float(np.mean(vis_speeds))
        min_speed = float(np.min(vis_speeds))

        # Pause detection: consecutive intervals where speed < threshold.
        pause_count, total_pause_sec = _detect_pauses(
            speed, dt, visible_intervals, _PAUSE_SPEED_THRESHOLD, _PAUSE_MIN_DURATION,
        )

        # Entry/exit times.
        vis_indices = np.where(visible)[0]
        entry_time_sec = float(times_s[vis_indices[0]])
        exit_time_sec = float(times_s[vis_indices[-1]])

        # Behavioral signals.
        signals: list[str] = []
        if page_avg_speed > 0:
            if mean_speed > 2.0 * page_avg_speed:
                signals.append("fast_scroll_through")
            if mean_speed < 0.5 * page_avg_speed:
                signals.append("slow_reading")
        if pause_count > 0:
            signals.append("paused")
        if revisit_count > 1:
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
            revisited=revisit_count > 1,
            revisit_count=revisit_count,
            entry_time_sec=round(entry_time_sec, 3),
            exit_time_sec=round(exit_time_sec, 3),
            signals=signals,
        ))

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


def _detect_pauses(
    speed: np.ndarray,
    dt: np.ndarray,
    visible_mask: np.ndarray,
    threshold: float,
    min_duration: float,
) -> tuple[int, float]:
    """Detect pauses (low-speed intervals) within visible regions.

    Returns (pause_count, total_pause_seconds).
    """
    is_slow = (speed < threshold) & visible_mask
    pause_count = 0
    total_pause_sec = 0.0
    current_pause = 0.0

    for i, slow in enumerate(is_slow):
        if slow:
            current_pause += dt[i]
        else:
            if current_pause >= min_duration:
                pause_count += 1
                total_pause_sec += current_pause
            current_pause = 0.0

    # Handle pause at end of scroll.
    if current_pause >= min_duration:
        pause_count += 1
        total_pause_sec += current_pause

    return pause_count, total_pause_sec
