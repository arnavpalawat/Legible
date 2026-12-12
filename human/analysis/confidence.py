"""Scroll-speed-based per-timestep confidence estimation for TRIBE composites.

Fast scrolling blurs the visual stimulus, making TRIBE predictions less
reliable. This module derives a confidence weight in [0, 1] for each TRIBE
timestep based on the scroll speed during the corresponding stimulus window.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from human.capture.models import ScrollEntry
from human.config import (
    CONFIDENCE_SPEED_CENTER,
    CONFIDENCE_SPEED_SCALE,
    HEMODYNAMIC_DELAY,
)


def compute_scroll_speeds(
    scroll_log: list[ScrollEntry],
    timestamps: NDArray[np.float32],
    hemodynamic_delay: float = HEMODYNAMIC_DELAY,
) -> NDArray[np.float32]:
    """Per-TRIBE-timestep scroll speed in px/s.

    For each TRIBE timestamp, computes the average scroll speed
    during the 1-second TR window centered on stimulus_time = t - delay.
    """
    from human.analysis.section_mapper import interpolate_scroll

    T = len(timestamps)
    speeds = np.zeros(T, dtype=np.float32)

    if not scroll_log or T == 0:
        return speeds

    for i, t_s in enumerate(timestamps):
        stim_time_s = t_s - hemodynamic_delay
        # Sample scroll position at start and end of a 1s window.
        t_start_ms = int((stim_time_s - 0.5) * 1000)
        t_end_ms = int((stim_time_s + 0.5) * 1000)

        y_start = interpolate_scroll(scroll_log, t_start_ms)
        y_end = interpolate_scroll(scroll_log, t_end_ms)

        # Speed = absolute displacement over 1 second.
        speeds[i] = abs(y_end - y_start)

    return speeds


def estimate_timestep_confidence(
    scroll_speeds: NDArray[np.float32],
    speed_center: float = CONFIDENCE_SPEED_CENTER,
    speed_scale: float = CONFIDENCE_SPEED_SCALE,
) -> NDArray[np.float32]:
    """Heuristic confidence in [0, 1] per timestep based on scroll speed.

    Uses a sigmoid: conf = 1 / (1 + exp((speed - center) / scale)).
    Low speed (content stable) -> high confidence.
    High speed (content blurred) -> low confidence.
    """
    speeds = np.asarray(scroll_speeds, dtype=np.float64)
    # Clip the exponent to avoid overflow.
    exponent = np.clip((speeds - speed_center) / speed_scale, -500.0, 500.0)
    confidence = 1.0 / (1.0 + np.exp(exponent))
    return confidence.astype(np.float32)
