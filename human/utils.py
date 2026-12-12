"""Shared helpers for the human benchmarker pipeline."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

logger = logging.getLogger("human_benchmarker")


@dataclass
class Section:
    """A detected DOM section on the page."""

    name: str
    top_px: float
    bottom_px: float
    selector: str = ""


@dataclass
class ScrollEntry:
    """A single entry in the scroll log."""

    timestamp_ms: float
    scroll_y: float


@dataclass
class CaptureResult:
    """Artifacts produced by the capture pipeline."""

    video_path: Path
    screenshot_path: Path
    scroll_log: list[ScrollEntry]
    sections: list[Section]

    def save_metadata(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        with open(directory / "scroll_log.json", "w") as f:
            json.dump([asdict(e) for e in self.scroll_log], f, indent=2)
        with open(directory / "sections.json", "w") as f:
            json.dump([asdict(s) for s in self.sections], f, indent=2)

    @classmethod
    def load_metadata(
        cls, directory: Path, video_path: Path, screenshot_path: Path
    ) -> "CaptureResult":
        with open(directory / "scroll_log.json") as f:
            scroll_log = [ScrollEntry(**e) for e in json.load(f)]
        with open(directory / "sections.json") as f:
            sections = [Section(**s) for s in json.load(f)]
        return cls(
            video_path=video_path,
            screenshot_path=screenshot_path,
            scroll_log=scroll_log,
            sections=sections,
        )


@dataclass
class SectionScore:
    """Engagement score for a single page section."""

    section: Section
    mean_engagement: float
    min_engagement: float
    score: float  # normalized 0-100
    is_weak: bool
    timestep_range: tuple[int, int]  # (start_t, end_t) inclusive


@dataclass
class PageReport:
    """Full engagement report for a page."""

    url: str
    overall_score: float
    section_scores: list[SectionScore]
    engagement_timeline: np.ndarray  # (n_timesteps,)
    weak_sections: list[SectionScore]

    @property
    def n_sections(self) -> int:
        return len(self.section_scores)

    @property
    def n_weak(self) -> int:
        return len(self.weak_sections)


def ensure_output_dirs() -> None:
    """Create output directories if they don't exist."""
    from . import config

    for d in [config.OUTPUT_DIR, config.CAPTURES_DIR, config.PREDICTIONS_DIR, config.REPORTS_DIR]:
        d.mkdir(parents=True, exist_ok=True)
