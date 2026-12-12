"""Map TRIBE timesteps to page sections via the scroll log.

For each TRIBE timepoint (1 per second, offset by hemodynamic delay), we
interpolate the scroll position from the Layer 1 scroll log and determine
which page section is at the viewport center.
"""

from __future__ import annotations

import logging

import numpy as np
from numpy.typing import NDArray

from human.capture.models import ScrollEntry, Section
from human.config import HEMODYNAMIC_DELAY, TRIBE_HEIGHT, TribePrediction

logger = logging.getLogger(__name__)


def map_timesteps_to_sections(
    preds: TribePrediction,
    scroll_log: list[ScrollEntry],
    sections: list[Section],
) -> NDArray[np.int32]:
    """Assign each TRIBE timepoint to the section visible at viewport center.

    Parameters
    ----------
    preds:
        TRIBE prediction (we use timestamps which include hemodynamic delay).
    scroll_log:
        From Layer 1 capture — scroll_y at each timestamp_ms.
    sections:
        Page sections with bounding boxes.

    Returns
    -------
    (T,) int32 array of section indices. -1 if no section matches.
    """
    timestamps = np.asarray(preds.timestamps, dtype=np.float32)
    T = len(timestamps)
    assignments = np.full(T, -1, dtype=np.int32)

    if not scroll_log or not sections:
        logger.warning("Empty scroll log or sections — all assignments are -1.")
        return assignments

    # Sort sections by vertical position.
    sorted_sections = sorted(sections, key=lambda s: s.bbox.y)

    for i, t_s in enumerate(timestamps):
        # Convert TRIBE timestamp (which includes hemodynamic delay) back to
        # stimulus time.
        stim_time_s = t_s - HEMODYNAMIC_DELAY
        stim_time_ms = int(stim_time_s * 1000)

        # Interpolate scroll position at stimulus time.
        scroll_y = _interpolate_scroll(scroll_log, stim_time_ms)

        # Viewport center in page coordinates.
        viewport_center_y = scroll_y + TRIBE_HEIGHT / 2.0

        # Find which section contains the viewport center.
        assignments[i] = _find_section_at_y(sorted_sections, viewport_center_y)

    n_mapped = int((assignments >= 0).sum())
    logger.info(
        "Mapped %d/%d timepoints to sections (%d unique sections).",
        n_mapped, T, len(np.unique(assignments[assignments >= 0])),
    )
    return assignments


def _interpolate_scroll(log: list[ScrollEntry], t_ms: int) -> float:
    """Linearly interpolate scroll_y at time t_ms."""
    if not log:
        return 0.0
    if t_ms <= log[0].timestamp_ms:
        return log[0].scroll_y
    if t_ms >= log[-1].timestamp_ms:
        return log[-1].scroll_y

    for i in range(len(log) - 1):
        if log[i].timestamp_ms <= t_ms <= log[i + 1].timestamp_ms:
            dt = log[i + 1].timestamp_ms - log[i].timestamp_ms
            if dt == 0:
                return log[i].scroll_y
            frac = (t_ms - log[i].timestamp_ms) / dt
            return log[i].scroll_y + frac * (log[i + 1].scroll_y - log[i].scroll_y)

    return log[-1].scroll_y


def _find_section_at_y(sections: list[Section], y: float) -> int:
    """Return the index of the section containing y, or -1."""
    for sec in sections:
        if sec.bbox.y <= y <= sec.bbox.y + sec.bbox.height:
            return sec.index
    # If y is between sections, snap to the nearest one.
    if sections:
        closest = min(sections, key=lambda s: abs(s.bbox.y + s.bbox.height / 2 - y))
        # Only snap if within a reasonable distance (half a viewport).
        dist = abs(closest.bbox.y + closest.bbox.height / 2 - y)
        if dist < 600:  # ~75% of viewport height
            return closest.index
    return -1
