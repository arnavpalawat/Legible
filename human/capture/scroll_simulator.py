"""Section-type-conditioned scroll profile simulator.

Generates synthetic ``list[ScrollEntry]`` with non-uniform velocity
profiles based on section type.  When fed to ``analyze_scroll_behavior()``
the resulting metrics naturally produce diverse scroll signals (pauses,
slow reading, fast scroll-through, revisits) instead of the constant-
velocity profile from a simple linear ramp.

Section type detection uses case-insensitive substring matching on
``Section.name`` and section height heuristics.
"""

from __future__ import annotations

import logging

import numpy as np

from human.capture.models import ScrollEntry, Section

logger = logging.getLogger(__name__)

# Speed profiles: (log_mean_px_per_s, log_std)
_SPEED_PROFILES: dict[str, tuple[float, float]] = {
    "hero": (np.log(300), 0.3),
    "header": (np.log(300), 0.3),
    "pricing": (np.log(80), 0.4),
    "plan": (np.log(80), 0.4),
    "text_heavy": (np.log(100), 0.3),
    "default": (np.log(150), 0.3),
}

# Pause profiles: (min_pauses, max_pauses)
_PAUSE_COUNTS: dict[str, tuple[int, int]] = {
    "pricing": (1, 3),
    "plan": (1, 3),
    "text_heavy": (0, 2),
}

_ABANDONMENT_PROB = 0.10
_REVISIT_PROB = 0.15
_SAMPLE_INTERVAL_MS = 50  # 20 Hz scroll sampling


def _classify_scroll_section(section: Section) -> str:
    """Classify a section for scroll speed selection."""
    name_lower = section.name.lower()
    for key in ("hero", "header", "pricing", "plan"):
        if key in name_lower:
            return key
    if section.bbox.height > 600:
        return "text_heavy"
    return "default"


def simulate_scroll_profile(
    sections: list[Section],
    viewport_height: int = 800,
    seed: int | None = None,
) -> list[ScrollEntry]:
    """Generate a synthetic scroll log with section-type-conditioned velocity.

    Parameters
    ----------
    sections:
        Page sections with bounding boxes.
    viewport_height:
        Browser viewport height in pixels.
    seed:
        RNG seed for reproducibility.

    Returns
    -------
    list[ScrollEntry] ordered by timestamp, suitable for
    ``analyze_scroll_behavior()``.
    """
    if not sections:
        return []

    rng = np.random.default_rng(seed)
    entries: list[ScrollEntry] = []

    # Total page height from last section's bottom.
    sorted_sections = sorted(sections, key=lambda s: s.bbox.y)
    page_height = max(
        s.bbox.y + s.bbox.height for s in sorted_sections
    )
    max_scroll = max(0.0, page_height - viewport_height)

    # Check for partial abandonment.
    abandon = rng.random() < _ABANDONMENT_PROB
    abandon_frac = rng.uniform(0.6, 0.8) if abandon else 1.0
    abandon_scroll = max_scroll * abandon_frac

    current_scroll = 0.0
    current_time_ms = 0
    abandoned = False

    # Initial entry at top of page.
    entries.append(ScrollEntry(
        timestamp_ms=current_time_ms,
        scroll_y=current_scroll,
    ))

    for sec in sorted_sections:
        if abandoned:
            break

        sec_type = _classify_scroll_section(sec)
        log_mean, log_std = _SPEED_PROFILES.get(sec_type, _SPEED_PROFILES["default"])

        # Sample speed for this section (px/s).
        speed = float(rng.lognormal(log_mean, log_std))
        speed = max(20.0, min(speed, 2000.0))  # clamp

        # Target scroll: bottom of this section minus viewport.
        target_scroll = max(0.0, sec.bbox.y + sec.bbox.height - viewport_height)
        target_scroll = min(target_scroll, max_scroll)

        if target_scroll <= current_scroll:
            continue

        # Check abandonment.
        if target_scroll > abandon_scroll:
            target_scroll = abandon_scroll
            abandoned = True

        # Scroll to target at the sampled speed.
        distance = target_scroll - current_scroll
        duration_ms = max(_SAMPLE_INTERVAL_MS, int(distance / speed * 1000))
        n_samples = max(1, duration_ms // _SAMPLE_INTERVAL_MS)

        for i in range(1, n_samples + 1):
            frac = i / n_samples
            scroll_y = current_scroll + distance * frac
            current_time_ms += _SAMPLE_INTERVAL_MS
            entries.append(ScrollEntry(
                timestamp_ms=current_time_ms,
                scroll_y=round(scroll_y, 1),

            ))

        current_scroll = target_scroll
        current_time_ms = entries[-1].timestamp_ms

        # Stochastic pauses for certain section types.
        pause_range = _PAUSE_COUNTS.get(sec_type)
        if pause_range is not None:
            n_pauses = rng.integers(pause_range[0], pause_range[1] + 1)
            for _ in range(n_pauses):
                pause_duration_ms = int(rng.uniform(300, 2000))
                n_pause_samples = max(1, pause_duration_ms // _SAMPLE_INTERVAL_MS)
                for _ in range(n_pause_samples):
                    current_time_ms += _SAMPLE_INTERVAL_MS
                    entries.append(ScrollEntry(
                        timestamp_ms=current_time_ms,
                        scroll_y=round(current_scroll, 1),
        
                    ))

    # Revisit: 15% chance of back-scrolling to a random earlier section.
    if not abandoned and len(sorted_sections) > 2 and rng.random() < _REVISIT_PROB:
        revisit_idx = rng.integers(0, len(sorted_sections) - 1)
        revisit_sec = sorted_sections[revisit_idx]
        revisit_scroll = max(0.0, revisit_sec.bbox.y - viewport_height * 0.3)

        # Scroll back quickly.
        distance = abs(current_scroll - revisit_scroll)
        back_speed = 500.0  # fast back-scroll
        duration_ms = max(_SAMPLE_INTERVAL_MS, int(distance / back_speed * 1000))
        n_samples = max(1, duration_ms // _SAMPLE_INTERVAL_MS)

        for i in range(1, n_samples + 1):
            frac = i / n_samples
            scroll_y = current_scroll + (revisit_scroll - current_scroll) * frac
            current_time_ms += _SAMPLE_INTERVAL_MS
            entries.append(ScrollEntry(
                timestamp_ms=current_time_ms,
                scroll_y=round(scroll_y, 1),

            ))

        current_scroll = revisit_scroll

        # Dwell on revisited section.
        dwell_ms = int(rng.uniform(500, 3000))
        n_dwell = max(1, dwell_ms // _SAMPLE_INTERVAL_MS)
        for _ in range(n_dwell):
            current_time_ms += _SAMPLE_INTERVAL_MS
            entries.append(ScrollEntry(
                timestamp_ms=current_time_ms,
                scroll_y=round(current_scroll, 1),

            ))

    logger.info(
        "Simulated scroll profile: %d entries, %.1fs duration, abandoned=%s",
        len(entries),
        entries[-1].timestamp_ms / 1000 if entries else 0,
        abandoned,
    )
    return entries
