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

    Vectorized via ``np.interp`` — no Python-level loop.
    """
    T = len(timestamps)
    speeds = np.zeros(T, dtype=np.float32)

    if not scroll_log or T == 0:
        return speeds

    # Build scroll log arrays once.
    log_times = np.array([e.timestamp_ms for e in scroll_log], dtype=np.float64)
    log_positions = np.array([e.scroll_y for e in scroll_log], dtype=np.float64)

    # Stimulus time for each TRIBE timestep.
    stim_times = np.asarray(timestamps, dtype=np.float64) - hemodynamic_delay
    t_start_ms = (stim_times - 0.5) * 1000.0
    t_end_ms = (stim_times + 0.5) * 1000.0

    # Vectorized interpolation of scroll position.
    y_start = np.interp(t_start_ms, log_times, log_positions)
    y_end = np.interp(t_end_ms, log_times, log_positions)

    return np.abs(y_end - y_start).astype(np.float32)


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
