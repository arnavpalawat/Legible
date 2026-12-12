"""Map TRIBE timesteps to page sections via scroll position."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from ..utils import ScrollEntry, Section
from ..capture.metadata import scroll_y_at_time

logger = logging.getLogger(__name__)


@dataclass
class TimestepSectionMapping:
    """Mapping from a TRIBE timestep to a page section."""

    timestep: int
    video_time_ms: float
    scroll_y: float
    section_idx: int  # -1 if no section matched
    section_name: str


def map_timesteps_to_sections(
    n_timesteps: int,
    tr_duration_sec: float,
    scroll_log: list[ScrollEntry],
    sections: list[Section],
    video_start_offset_ms: float = 0.0,
) -> list[TimestepSectionMapping]:
    """Map each TRIBE timestep to a page section.

    Args:
        n_timesteps: Number of TRIBE prediction timesteps.
        tr_duration_sec: Duration of one TR in seconds (TRIBE's temporal resolution).
        scroll_log: Scroll position log from capture.
        sections: Detected DOM sections from capture.
        video_start_offset_ms: Offset if video recording started before scroll.

    Returns:
        List of TimestepSectionMapping, one per timestep.
    """
    mappings = []

    for t in range(n_timesteps):
        video_time_ms = video_start_offset_ms + (t * tr_duration_sec * 1000)
        scroll_y = scroll_y_at_time(scroll_log, video_time_ms)

        # Find which section this scroll position falls in
        section_idx = -1
        section_name = "unknown"
        for i, sec in enumerate(sections):
            if sec.top_px <= scroll_y + 400 <= sec.bottom_px:  # +400 = mid-viewport
                section_idx = i
                section_name = sec.name
                break

        # Fallback: find the nearest section
        if section_idx == -1 and sections:
            mid_y = scroll_y + 400
            distances = [abs((s.top_px + s.bottom_px) / 2 - mid_y) for s in sections]
            section_idx = int(np.argmin(distances))
            section_name = sections[section_idx].name

        mappings.append(TimestepSectionMapping(
            timestep=t,
            video_time_ms=video_time_ms,
            scroll_y=scroll_y,
            section_idx=section_idx,
            section_name=section_name,
        ))

    mapped_sections = set(m.section_name for m in mappings)
    logger.info(
        "Mapped %d timesteps to %d unique sections",
        n_timesteps,
        len(mapped_sections),
    )
    return mappings


def estimate_tr_duration(segments) -> float:
    """Estimate TR duration from TRIBE segment metadata.

    Falls back to 1.0 second if segments don't provide timing info.
    """
    if segments and hasattr(segments[0], "duration"):
        durations = [s.duration for s in segments if hasattr(s, "duration")]
        if durations:
            return float(np.median(durations))

    # Default: TRIBE typically uses ~1-2 second TRs
    logger.info("Could not determine TR from segments, defaulting to 1.0s")
    return 1.0
