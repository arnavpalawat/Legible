"""Composite timeseries visualization with section boundaries and weak moments.

Produces a 4-line chart (attention, engagement, reward, decision) with:
- Section boundaries as vertical dashed lines
- Weak moment highlights as shaded red regions
- Clean style for dashboard / pitch deck use
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from human.capture.models import Section
from human.config import (
    WEAK_MOMENT_THRESHOLD,
    CompositeName,
    CompositeTimeseries,
    WeakMoment,
)

logger = logging.getLogger(__name__)

# Colours matching the brain surface renders.
_COLORS: dict[CompositeName, str] = {
    "attention": "#E74C3C",   # red-orange
    "engagement": "#27AE60",  # green
    "reward": "#F39C12",      # gold
    "decision": "#8E44AD",    # purple
}


def plot_composite_timeline(
    timeseries: CompositeTimeseries,
    weak_moments: list[WeakMoment],
    sections: list[Section],
    section_assignments: NDArray[np.int32] | None = None,
    output_path: Path | None = None,
    figsize: tuple[float, float] = (14, 5),
) -> Path | None:
    """Plot the 4 composite z-scored timeseries.

    Parameters
    ----------
    timeseries:
        From composites.extract_composites().
    weak_moments:
        From weak_moments.detect_weak_moments().
    sections:
        Page sections for boundary labels.
    section_assignments:
        (T,) section index per timepoint, for boundary placement.
    output_path:
        Where to save. If None, returns None (useful for Streamlit inline).
    figsize:
        Figure size in inches.

    Returns
    -------
    Path to saved PNG, or None if output_path is None.
    """
    import matplotlib.pyplot as plt

    ts = np.asarray(timeseries.timestamps, dtype=np.float32)

    fig, ax = plt.subplots(figsize=figsize)
    fig.patch.set_facecolor("#FAFAFA")
    ax.set_facecolor("#FAFAFA")

    # Plot each composite.
    for name, color in _COLORS.items():
        signal = np.asarray(getattr(timeseries, name), dtype=np.float32)
        ax.plot(ts, signal, color=color, linewidth=1.8, label=name.title(), alpha=0.9)

    # Threshold line.
    ax.axhline(
        y=WEAK_MOMENT_THRESHOLD, color="#BDC3C7", linestyle="--",
        linewidth=0.8, alpha=0.7, label=f"Threshold ({WEAK_MOMENT_THRESHOLD}σ)",
    )
    ax.axhline(y=0, color="#95A5A6", linestyle="-", linewidth=0.5, alpha=0.5)

    # Weak moment highlights.
    for wm in weak_moments:
        ax.axvspan(
            wm.start_s, wm.end_s,
            alpha=0.15, color="#E74C3C", zorder=0,
        )
        # Small label above the region.
        mid = (wm.start_s + wm.end_s) / 2
        ax.text(
            mid, ax.get_ylim()[1] * 0.9,
            wm.pattern.replace("_", " "),
            fontsize=6, ha="center", va="top",
            color="#C0392B", alpha=0.8,
        )

    # Section boundaries.
    if section_assignments is not None and sections:
        sa = np.asarray(section_assignments)
        # Find timepoints where section changes.
        changes = np.where(np.diff(sa) != 0)[0] + 1
        for idx in changes:
            if idx < len(ts):
                ax.axvline(
                    x=ts[idx], color="#7F8C8D", linestyle=":",
                    linewidth=0.7, alpha=0.5,
                )
                sec_idx = int(sa[idx])
                sec_name = next(
                    (s.name for s in sections if s.index == sec_idx),
                    f"§{sec_idx}",
                )
                ax.text(
                    ts[idx], ax.get_ylim()[0] + 0.1,
                    sec_name, fontsize=7, rotation=90,
                    va="bottom", ha="right", color="#7F8C8D",
                )

    ax.set_xlabel("Time (s)", fontsize=10)
    ax.set_ylabel("Z-score (σ)", fontsize=10)
    ax.set_title("Brain Composite Timeseries", fontsize=13, fontweight="bold")
    ax.legend(loc="upper right", fontsize=8, framealpha=0.9)
    ax.tick_params(labelsize=8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    plt.tight_layout()

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(output_path), dpi=150, bbox_inches="tight")
        plt.close(fig)
        logger.info("Saved composite timeline to %s.", output_path)
        return output_path

    plt.close(fig)
    return None


def plot_section_radar(
    section_means: dict[int, dict[CompositeName, float]],
    sections: list[Section],
    output_path: Path | None = None,
) -> Path | None:
    """Radar chart showing composite scores per section.

    One radar polygon per section, overlaid for comparison.
    """
    import matplotlib.pyplot as plt

    if not section_means:
        return None

    composites: list[CompositeName] = ["attention", "engagement", "reward", "decision"]
    angles = np.linspace(0, 2 * np.pi, len(composites), endpoint=False).tolist()
    angles.append(angles[0])  # close the polygon

    fig, ax = plt.subplots(figsize=(6, 6), subplot_kw={"projection": "polar"})
    fig.patch.set_facecolor("#FAFAFA")

    colors = ["#E74C3C", "#27AE60", "#3498DB", "#F39C12", "#8E44AD", "#1ABC9C"]

    for i, (sec_idx, means) in enumerate(sorted(section_means.items())):
        values = [means.get(c, 0.0) for c in composites]
        values.append(values[0])

        sec_name = next(
            (s.name for s in sections if s.index == sec_idx),
            f"Section {sec_idx}",
        )
        color = colors[i % len(colors)]
        ax.plot(angles, values, linewidth=1.5, label=sec_name, color=color)
        ax.fill(angles, values, alpha=0.1, color=color)

    ax.set_xticks(angles[:-1])
    ax.set_xticklabels([c.title() for c in composites], fontsize=9)
    ax.set_title("Section Brain Profiles", fontsize=12, fontweight="bold", pad=20)
    ax.legend(loc="upper right", bbox_to_anchor=(1.3, 1.1), fontsize=8)

    plt.tight_layout()

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(str(output_path), dpi=150, bbox_inches="tight")
        plt.close(fig)
        logger.info("Saved section radar to %s.", output_path)
        return output_path

    plt.close(fig)
    return None
