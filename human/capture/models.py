"""Data models for the capture pipeline.

Every downstream module imports from here. Keep this file free of heavy
dependencies — only stdlib + typing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


@dataclass(frozen=True)
class BoundingBox:
    """Axis-aligned bounding box in page coordinates (pixels)."""

    x: float
    y: float
    width: float
    height: float

    @property
    def x2(self) -> float:
        return self.x + self.width

    @property
    def y2(self) -> float:
        return self.y + self.height

    @property
    def area(self) -> float:
        return self.width * self.height

    def overlaps(self, other: BoundingBox) -> bool:
        """Return True if this box overlaps *other* at all."""
        return not (
            self.x2 <= other.x
            or other.x2 <= self.x
            or self.y2 <= other.y
            or other.y2 <= self.y
        )

    def overlap_area(self, other: BoundingBox) -> float:
        """Return the area of intersection, or 0 if disjoint."""
        dx = min(self.x2, other.x2) - max(self.x, other.x)
        dy = min(self.y2, other.y2) - max(self.y, other.y)
        if dx <= 0 or dy <= 0:
            return 0.0
        return dx * dy


@dataclass
class Section:
    """A named region of the page (semantic section, heading block, etc.)."""

    name: str
    bbox: BoundingBox
    index: int  # vertical order, 0-based
    confidence: float = 1.0  # 0-1, how confident the detection is
    source: str = "dom_semantic"  # "dom_semantic", "dom_heading", "dom_class", "visual_bg", "visual_whitespace"
    section_type: str = "default"  # heuristic type: hero, pricing, cta, etc.


@dataclass
class InteractiveElement:
    """A clickable / actionable element on the page."""

    tag: str  # e.g. "button", "a", "input"
    text: str  # visible text content
    href: str | None  # for links
    bbox: BoundingBox
    section_idx: int | None  # index into sections list, or None if unmatched
    source: Literal["detected", "whop_funnel", "d1_classified", "d1_decision", "d1_ensemble"] = "detected"
    importance_prob: float = 0.0  # 0-1
    conversion_score: float = 0.0  # 1.0-5.0 (0.0 means unscored)
    # Whop API metadata (populated by whop_enrich when store data is available)
    whop_product_id: str | None = None
    whop_plan_id: str | None = None
    whop_price: str | None = None  # e.g. "$99/mo"
    whop_trial_days: int | None = None
    whop_member_count: int | None = None


@dataclass(frozen=True)
class SectionCrop:
    """A per-section image crop sized for Foveacast (240x320)."""

    crop_path: Path
    section_idx: int
    original_bbox: BoundingBox
    scale_x: float  # crop_width / original_width
    scale_y: float  # crop_height / original_height


@dataclass(frozen=True)
class ScrollEntry:
    """A single scroll-position sample."""

    timestamp_ms: int
    scroll_y: float
    scroll_height: float | None = None


@dataclass(frozen=True)
class PauseEvent:
    """A detected pause during scrolling, classified by tier."""

    start_ms: int
    end_ms: int
    duration_ms: int
    mean_speed: float  # px/s during the pause window
    tier: str  # "micro", "reading", "extended"
    section_idx: int | None = None


@dataclass(frozen=True)
class RevisitEvent:
    """A structured revisit event for a page section."""

    section_idx: int
    visit_number: int  # 2, 3, etc.
    gap_ms: int  # time between exit and re-entry
    gap_px: int  # max scroll distance from section during gap
    dwell_on_revisit_ms: int  # how long section was in viewport this time
    backtrack_type: str  # "simple", "continued", "full"
    is_meaningful: bool  # passes all noise filters


@dataclass
class D1SectionAnalysis:
    """Section-level semantic analysis from D1 vision model."""

    section_idx: int
    has_value_prop: bool = False
    has_trust_signal: bool = False
    has_social_proof: bool = False
    has_pricing: bool = False
    has_shipping_info: bool = False
    has_return_policy: bool = False
    dark_patterns: list[str] = field(default_factory=list)
    tone: str = ""
    readability_issues: list[str] = field(default_factory=list)
    contrast_issues: list[str] = field(default_factory=list)
    option_count: int = 0
    recommendation_block_count: int = 0


@dataclass
class CaptureResult:
    """Bundle of all Layer 1 outputs for a single page."""

    url: str
    screenshot_path: Path
    video_path: Path | None
    scroll_log: list[ScrollEntry] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    elements: list[InteractiveElement] = field(default_factory=list)
    crops: list[SectionCrop] = field(default_factory=list)
    d1_section_analyses: list[D1SectionAnalysis] = field(default_factory=list)
    whop_store: Any = None  # WhopStore from whop_client, or None
