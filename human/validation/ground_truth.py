"""Ground-truth attention data loaders.

Reads BubbleView click CSVs and webcam fixation logs, produces
smoothed fixation density maps at Foveacast resolution (240x320).
"""

from __future__ import annotations

import csv
import logging
from pathlib import Path

import numpy as np
from numpy.typing import NDArray
from scipy.ndimage import gaussian_filter, zoom

from human.inference.foveacast_runner import FOVEACAST_H, FOVEACAST_W
from human.validation.schemas import FixationDensityMap

logger = logging.getLogger(__name__)

# Time-window cutoffs in milliseconds.
_WINDOW_MS: dict[str, int] = {
    "1s": 1000,
    "3s": 3000,
    "7s": 7000,
}


# ---------------------------------------------------------------------------
# BubbleView click loader
# ---------------------------------------------------------------------------


def load_bubbleview_clicks(csv_path: Path) -> list[tuple[int, int]]:
    """Load (x, y) click coordinates from a BubbleView export CSV.

    Expected columns: participant_id, x, y, timestamp_ms
    Returns a list of (x, y) integer pixel coordinates.
    """
    clicks: list[tuple[int, int]] = []
    with open(csv_path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            x = int(float(row["x"]))
            y = int(float(row["y"]))
            clicks.append((x, y))
    return clicks


def clicks_to_density_map(
    clicks: list[tuple[int, int]],
    original_size: tuple[int, int],
    sigma: float = 25.0,
) -> NDArray[np.float32]:
    """Smooth clicks with a Gaussian kernel and resize to Foveacast resolution.

    Parameters
    ----------
    clicks:
        List of (x, y) pixel coordinates in the original stimulus space.
    original_size:
        (width, height) of the stimulus image.
    sigma:
        Gaussian kernel sigma in pixels (original resolution).

    Returns
    -------
    NDArray[np.float32]
        (240, 320) density map normalized to sum to 1.0.
    """
    orig_w, orig_h = original_size

    # Build a click count map at original resolution.
    click_map = np.zeros((orig_h, orig_w), dtype=np.float64)
    for x, y in clicks:
        # Clamp to image bounds.
        cx = max(0, min(x, orig_w - 1))
        cy = max(0, min(y, orig_h - 1))
        click_map[cy, cx] += 1.0

    # Smooth with Gaussian kernel.
    if sigma > 0:
        density = gaussian_filter(click_map, sigma=sigma)
    else:
        density = click_map

    # Resize to Foveacast resolution using zoom.
    zoom_y = FOVEACAST_H / orig_h
    zoom_x = FOVEACAST_W / orig_w
    density = zoom(density, (zoom_y, zoom_x), order=1)

    # Normalize to sum to 1.
    total = density.sum()
    if total > 0:
        density = density / total

    return density.astype(np.float32)


def build_bubbleview_density(
    csv_path: Path,
    original_size: tuple[int, int],
    sigma: float = 25.0,
    min_clicks: int = 20,
) -> FixationDensityMap | None:
    """Load a BubbleView CSV and return a FixationDensityMap.

    Returns None if the page has fewer than min_clicks.
    """
    clicks = load_bubbleview_clicks(csv_path)
    if len(clicks) < min_clicks:
        logger.warning(
            "Page %s has only %d clicks (min=%d), skipping.",
            csv_path.stem,
            len(clicks),
            min_clicks,
        )
        return None

    # Count unique participants.
    participants: set[str] = set()
    with open(csv_path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            participants.add(row["participant_id"])

    density = clicks_to_density_map(clicks, original_size, sigma=sigma)

    return FixationDensityMap(
        page_id=csv_path.stem,
        window=None,  # BubbleView has no temporal data
        density=density,
        n_fixations=len(clicks),
        n_participants=len(participants),
    )


# ---------------------------------------------------------------------------
# Webcam fixation loader
# ---------------------------------------------------------------------------


def load_webcam_fixations(csv_path: Path) -> list[dict]:
    """Load fixation records from a webcam eye-tracking CSV.

    Expected columns: participant_id, x, y, onset_ms, duration_ms

    Returns a list of dicts with those fields (numeric values as floats).
    """
    fixations: list[dict] = []
    with open(csv_path, newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            fixations.append(
                {
                    "participant_id": row["participant_id"],
                    "x": int(float(row["x"])),
                    "y": int(float(row["y"])),
                    "onset_ms": float(row["onset_ms"]),
                    "duration_ms": float(row["duration_ms"]),
                }
            )
    return fixations


def fixations_to_temporal_density_maps(
    fixations: list[dict],
    original_size: tuple[int, int],
    windows: tuple[str, ...] = ("1s", "3s", "7s"),
    sigma: float = 25.0,
) -> dict[str, NDArray[np.float32]]:
    """Bin fixations by cumulative time window, produce density map per window.

    Each window is cumulative: the "3s" map includes all fixations from
    0-3000 ms, not just 1000-3000 ms.

    Parameters
    ----------
    fixations:
        List of fixation dicts with x, y, onset_ms, duration_ms.
    original_size:
        (width, height) of the stimulus image.
    windows:
        Time window labels to produce maps for.
    sigma:
        Gaussian smoothing sigma in original-resolution pixels.

    Returns
    -------
    dict[str, NDArray[np.float32]]
        Maps from window label to (240, 320) normalized density maps.
    """
    orig_w, orig_h = original_size
    result: dict[str, NDArray[np.float32]] = {}

    for window in windows:
        cutoff_ms = _WINDOW_MS.get(window)
        if cutoff_ms is None:
            logger.warning("Unknown window label %r, skipping.", window)
            continue

        # Filter fixations by onset time (cumulative).
        window_fixations = [
            f for f in fixations if f["onset_ms"] < cutoff_ms
        ]

        # Build fixation map (weighted by duration).
        fix_map = np.zeros((orig_h, orig_w), dtype=np.float64)
        for f in window_fixations:
            cx = max(0, min(f["x"], orig_w - 1))
            cy = max(0, min(f["y"], orig_h - 1))
            fix_map[cy, cx] += f["duration_ms"]

        # Smooth.
        if sigma > 0:
            density = gaussian_filter(fix_map, sigma=sigma)
        else:
            density = fix_map

        # Resize to Foveacast resolution.
        zoom_y = FOVEACAST_H / orig_h
        zoom_x = FOVEACAST_W / orig_w
        density = zoom(density, (zoom_y, zoom_x), order=1)

        # Normalize.
        total = density.sum()
        if total > 0:
            density = density / total

        result[window] = density.astype(np.float32)

    return result


def build_webcam_density(
    csv_path: Path,
    original_size: tuple[int, int],
    windows: tuple[str, ...] = ("1s", "3s", "7s"),
    sigma: float = 25.0,
) -> list[FixationDensityMap]:
    """Load a webcam CSV and return a list of FixationDensityMaps, one per window."""
    fixations = load_webcam_fixations(csv_path)
    if not fixations:
        logger.warning("No fixations found in %s.", csv_path)
        return []

    # Count unique participants.
    participants = {f["participant_id"] for f in fixations}
    n_participants = len(participants)

    density_maps = fixations_to_temporal_density_maps(
        fixations, original_size, windows=windows, sigma=sigma
    )

    results: list[FixationDensityMap] = []
    for window, density in density_maps.items():
        # Count fixations in this window.
        cutoff = _WINDOW_MS.get(window, 0)
        n_fix = sum(1 for f in fixations if f["onset_ms"] < cutoff)

        results.append(
            FixationDensityMap(
                page_id=csv_path.stem,
                window=window,
                density=density,
                n_fixations=n_fix,
                n_participants=n_participants,
            )
        )

    return results
