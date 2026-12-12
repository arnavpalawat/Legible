"""Engagement timeline visualization."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from ..config import FIGURE_DPI
from ..utils import PageReport

logger = logging.getLogger(__name__)


def plot_timeline_plotly(report: PageReport, tr_duration_sec: float = 1.0):
    """Interactive engagement timeline using Plotly.

    Shows engagement over time with colored bands for each section
    and red highlights for weak sections.
    """
    import plotly.graph_objects as go

    n_timesteps = len(report.engagement_timeline)
    times = np.arange(n_timesteps) * tr_duration_sec

    fig = go.Figure()

    # Section background bands
    colors = ["rgba(200,200,200,0.15)", "rgba(180,180,220,0.15)"]
    for i, ss in enumerate(report.section_scores):
        t_start = ss.timestep_range[0] * tr_duration_sec
        t_end = ss.timestep_range[1] * tr_duration_sec
        fill_color = "rgba(255,100,100,0.2)" if ss.is_weak else colors[i % 2]
        fig.add_vrect(
            x0=t_start,
            x1=t_end,
            fillcolor=fill_color,
            line_width=0,
            annotation_text=f"{ss.section.name[:20]} ({ss.score:.0f})",
            annotation_position="top left",
            annotation_font_size=9,
        )

    # Engagement line
    fig.add_trace(go.Scatter(
        x=times,
        y=report.engagement_timeline,
        mode="lines",
        name="Engagement",
        line=dict(color="#2563eb", width=2),
        hovertemplate="Time: %{x:.1f}s<br>Engagement: %{y:.3f}<extra></extra>",
    ))

    fig.update_layout(
        title=f"Neural Engagement Timeline — Score: {report.overall_score:.0f}/100",
        xaxis_title="Time (seconds)",
        yaxis_title="Predicted Engagement",
        template="plotly_white",
        height=400,
        margin=dict(t=80, b=40),
    )

    return fig


def plot_timeline_matplotlib(
    report: PageReport,
    tr_duration_sec: float = 1.0,
    output_path: str | Path | None = None,
):
    """Static engagement timeline using matplotlib.

    Fallback for environments without Plotly or for image export.
    """
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    n_timesteps = len(report.engagement_timeline)
    times = np.arange(n_timesteps) * tr_duration_sec

    fig, ax = plt.subplots(figsize=(12, 4))

    # Section background bands
    colors = ["#f0f0f0", "#e8e8f0"]
    for i, ss in enumerate(report.section_scores):
        t_start = ss.timestep_range[0] * tr_duration_sec
        t_end = ss.timestep_range[1] * tr_duration_sec
        color = "#ffe0e0" if ss.is_weak else colors[i % 2]
        rect = Rectangle(
            (t_start, ax.get_ylim()[0] if ax.get_ylim()[0] != 0 else 0),
            t_end - t_start,
            1e6,  # tall enough
            color=color,
            alpha=0.5,
            zorder=0,
        )
        ax.add_patch(rect)
        mid = (t_start + t_end) / 2
        ax.text(
            mid,
            report.engagement_timeline.max() * 0.95,
            f"{ss.section.name[:15]}\n({ss.score:.0f})",
            ha="center",
            va="top",
            fontsize=7,
            alpha=0.7,
        )

    # Engagement line
    ax.plot(times, report.engagement_timeline, color="#2563eb", linewidth=1.5)
    ax.set_xlabel("Time (seconds)")
    ax.set_ylabel("Predicted Engagement")
    ax.set_title(f"Neural Engagement Timeline — Score: {report.overall_score:.0f}/100")
    ax.set_xlim(times[0], times[-1])
    ax.set_ylim(
        report.engagement_timeline.min() * 0.9,
        report.engagement_timeline.max() * 1.1,
    )

    plt.tight_layout()

    if output_path:
        fig.savefig(output_path, dpi=FIGURE_DPI, bbox_inches="tight")
        logger.info("Timeline saved to %s", output_path)

    return fig
