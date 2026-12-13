"""Comprehensive factory functions for generating test data.

Provides deterministic and randomized builders for every dataclass used
in the human benchmarking pipeline (Layers 1-5).  All factories accept
keyword overrides so callers can pin exactly the fields they care about
while getting sensible defaults for everything else.

Usage::

    from tests.factories import make_bbox, make_capture_result, make_compilation
    bbox = make_bbox(x=10, y=20, width=100, height=50)
    result = make_capture_result(url="https://example.com", n_sections=4)
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any, Literal, Sequence

import numpy as np

from human.capture.models import (
    BoundingBox,
    CaptureResult,
    D1SectionAnalysis,
    InteractiveElement,
    PauseEvent,
    RevisitEvent,
    ScrollEntry,
    Section,
    SectionCrop,
)
from human.config import (
    AtlasInfo,
    CompositeTimeseries,
    DataQuality,
    DataQualityInfo,
    PageBehaviorCompilation,
    SectionScores,
    SubCompositeTimeseries,
    TribePrediction,
    UnifiedSectionProfile,
    WeakMoment,
    ScrollBehavior,
    TRIBE_TR,
    FSAVERAGE5_TOTAL_VERTICES,
    FSAVERAGE5_VERTICES_PER_HEMI,
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

_RNG = np.random.default_rng(42)


def _rng() -> np.random.Generator:
    """Return the module-level reproducible RNG."""
    return _RNG


def _coalesce(value: Any, default: Any) -> Any:
    """Return *value* if it is not None, else *default*."""
    return value if value is not None else default


# ===================================================================
# Numpy array helpers
# ===================================================================


def make_zscore_signal(
    T: int = 30,
    mean: float = 0.0,
    std: float = 1.0,
    *,
    seed: int | None = None,
) -> np.ndarray:
    """Generate a z-scored signal of length *T*.

    Returns an ``(T,)`` float32 array drawn from ``N(mean, std)``.
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()
    return rng.normal(loc=mean, scale=std, size=T).astype(np.float32)


def make_timestamps(T: int = 30, tr: float = TRIBE_TR) -> np.ndarray:
    """Generate evenly spaced timestamps ``[0, tr, 2*tr, ...]``.

    Returns an ``(T,)`` float32 array.
    """
    return (np.arange(T, dtype=np.float32) * tr)


# ===================================================================
# Synthetic heatmap generators
# ===================================================================

HeatmapPattern = Literal[
    "uniform",
    "center_focused",
    "top_left",
    "cta_hit",
    "scattered",
]


def make_heatmap(
    height: int = 320,
    width: int = 240,
    pattern: HeatmapPattern = "uniform",
    *,
    seed: int | None = None,
) -> np.ndarray:
    """Generate a synthetic saliency heatmap of shape ``(height, width)``.

    Parameters
    ----------
    pattern
        ``"uniform"``
            All values drawn from U(0, 1).
        ``"center_focused"``
            Gaussian blob in the centre; values in [0, 1].
        ``"top_left"``
            High saliency in the upper-left quadrant.
        ``"cta_hit"``
            Narrow bright spot at (0.6*h, 0.5*w) mimicking a CTA button.
        ``"scattered"``
            Several random hot-spots on a low background.
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()
    hmap = np.zeros((height, width), dtype=np.float32)

    if pattern == "uniform":
        hmap = rng.uniform(0, 1, size=(height, width)).astype(np.float32)

    elif pattern == "center_focused":
        yy, xx = np.mgrid[0:height, 0:width]
        cy, cx = height / 2, width / 2
        sigma_y, sigma_x = height / 4, width / 4
        hmap = np.exp(
            -(((yy - cy) ** 2) / (2 * sigma_y**2) + ((xx - cx) ** 2) / (2 * sigma_x**2))
        ).astype(np.float32)

    elif pattern == "top_left":
        yy, xx = np.mgrid[0:height, 0:width]
        sigma_y, sigma_x = height / 3, width / 3
        hmap = np.exp(
            -((yy**2) / (2 * sigma_y**2) + (xx**2) / (2 * sigma_x**2))
        ).astype(np.float32)

    elif pattern == "cta_hit":
        yy, xx = np.mgrid[0:height, 0:width]
        cy, cx = int(0.6 * height), int(0.5 * width)
        sigma = min(height, width) / 10
        hmap = np.exp(
            -(((yy - cy) ** 2 + (xx - cx) ** 2) / (2 * sigma**2))
        ).astype(np.float32)

    elif pattern == "scattered":
        n_spots = rng.integers(3, 8)
        for _ in range(n_spots):
            cy = rng.integers(0, height)
            cx = rng.integers(0, width)
            sigma = rng.uniform(min(height, width) / 20, min(height, width) / 8)
            yy, xx = np.mgrid[0:height, 0:width]
            spot = np.exp(
                -(((yy - cy) ** 2 + (xx - cx) ** 2) / (2 * sigma**2))
            )
            hmap = np.maximum(hmap, spot.astype(np.float32))

    else:
        raise ValueError(f"Unknown heatmap pattern: {pattern!r}")

    # Normalize to [0, 1]
    vmax = hmap.max()
    if vmax > 0:
        hmap /= vmax
    return hmap


# ===================================================================
# BoundingBox factories
# ===================================================================


def make_bbox(
    x: float = 0.0,
    y: float = 0.0,
    width: float = 200.0,
    height: float = 100.0,
) -> BoundingBox:
    """Create a ``BoundingBox`` with explicit coordinates."""
    return BoundingBox(x=x, y=y, width=width, height=height)


def make_random_bbox(
    *,
    max_x: float = 1280.0,
    max_y: float = 4000.0,
    min_size: float = 50.0,
    max_width: float = 600.0,
    max_height: float = 400.0,
    seed: int | None = None,
) -> BoundingBox:
    """Create a randomly positioned ``BoundingBox`` within page bounds.

    The box is guaranteed to fit entirely within ``(0..max_x, 0..max_y)``.
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()
    w = float(rng.uniform(min_size, max_width))
    h = float(rng.uniform(min_size, max_height))
    x = float(rng.uniform(0, max(0, max_x - w)))
    y = float(rng.uniform(0, max(0, max_y - h)))
    return BoundingBox(x=x, y=y, width=w, height=h)


def make_overlapping_bboxes(
    *,
    n: int = 2,
    base_x: float = 100.0,
    base_y: float = 100.0,
    width: float = 200.0,
    height: float = 100.0,
    overlap_px: float = 50.0,
) -> list[BoundingBox]:
    """Create *n* boxes that overlap each other by *overlap_px* pixels.

    Boxes are stacked vertically, each shifted down by
    ``(height - overlap_px)`` so they share an overlap strip.
    """
    boxes: list[BoundingBox] = []
    step = height - overlap_px
    for i in range(n):
        boxes.append(
            BoundingBox(
                x=base_x,
                y=base_y + i * step,
                width=width,
                height=height,
            )
        )
    return boxes


def make_non_overlapping_bboxes(
    *,
    n: int = 3,
    x: float = 0.0,
    start_y: float = 0.0,
    width: float = 1280.0,
    height: float = 400.0,
    gap: float = 0.0,
) -> list[BoundingBox]:
    """Create *n* boxes stacked vertically with no overlap.

    Each box has the same *width* and *height*, separated by *gap* pixels.
    """
    boxes: list[BoundingBox] = []
    for i in range(n):
        boxes.append(
            BoundingBox(
                x=x,
                y=start_y + i * (height + gap),
                width=width,
                height=height,
            )
        )
    return boxes


# ===================================================================
# Section factories
# ===================================================================

_SECTION_NAMES = [
    "hero",
    "features",
    "pricing",
    "testimonials",
    "faq",
    "footer",
    "about",
    "cta-banner",
    "stats",
    "comparison",
    "gallery",
    "integrations",
]

_SECTION_TYPES = [
    "hero",
    "pricing",
    "cta",
    "social_proof",
    "features",
    "default",
]


def make_section(
    name: str | None = None,
    bbox: BoundingBox | None = None,
    index: int = 0,
    confidence: float = 1.0,
    source: str = "dom_semantic",
    section_type: str | None = None,
) -> Section:
    """Create a single ``Section``.

    If *name* is ``None`` a name is chosen from a built-in list based on
    *index*.  If *bbox* is ``None`` a reasonable default is generated
    from the *index* (stacked vertically, 400 px tall, full page width).
    """
    if name is None:
        name = _SECTION_NAMES[index % len(_SECTION_NAMES)]
    if bbox is None:
        bbox = BoundingBox(x=0, y=index * 400, width=1280, height=400)
    if section_type is None:
        section_type = _SECTION_TYPES[index % len(_SECTION_TYPES)]
    return Section(
        name=name,
        bbox=bbox,
        index=index,
        confidence=confidence,
        source=source,
        section_type=section_type,
    )


def make_sections_grid(
    n: int = 4,
    page_height: float | None = None,
    viewport_width: float = 1280.0,
    *,
    gap: float = 0.0,
    names: Sequence[str] | None = None,
) -> list[Section]:
    """Generate *n* non-overlapping ``Section`` objects stacked vertically.

    If *page_height* is given, section heights are computed to fill it
    (minus gaps).  Otherwise each section is 400 px tall.

    *names* overrides the auto-generated section names (must have length
    >= *n* if provided).
    """
    if page_height is not None:
        total_gap = gap * max(0, n - 1)
        section_h = (page_height - total_gap) / n
    else:
        section_h = 400.0

    sections: list[Section] = []
    for i in range(n):
        sec_name = names[i] if names is not None else _SECTION_NAMES[i % len(_SECTION_NAMES)]
        bbox = BoundingBox(
            x=0,
            y=i * (section_h + gap),
            width=viewport_width,
            height=section_h,
        )
        sections.append(
            Section(
                name=sec_name,
                bbox=bbox,
                index=i,
                confidence=1.0,
                source="dom_semantic",
                section_type=_SECTION_TYPES[i % len(_SECTION_TYPES)],
            )
        )
    return sections


# ===================================================================
# InteractiveElement factories
# ===================================================================


def make_element(
    tag: str = "button",
    text: str = "Click Me",
    bbox: BoundingBox | None = None,
    section_idx: int | None = 0,
    *,
    href: str | None = None,
    source: str = "detected",
    importance_prob: float = 0.5,
    conversion_score: float = 3.0,
    whop_product_id: str | None = None,
    whop_plan_id: str | None = None,
    whop_price: str | None = None,
    whop_trial_days: int | None = None,
    whop_member_count: int | None = None,
) -> InteractiveElement:
    """Create a generic ``InteractiveElement``."""
    if bbox is None:
        bbox = BoundingBox(x=100, y=200, width=160, height=40)
    return InteractiveElement(
        tag=tag,
        text=text,
        href=href,
        bbox=bbox,
        section_idx=section_idx,
        source=source,
        importance_prob=importance_prob,
        conversion_score=conversion_score,
        whop_product_id=whop_product_id,
        whop_plan_id=whop_plan_id,
        whop_price=whop_price,
        whop_trial_days=whop_trial_days,
        whop_member_count=whop_member_count,
    )


def make_cta_button(
    section_idx: int = 0,
    bbox: BoundingBox | None = None,
    *,
    text: str = "Get Started",
    importance_prob: float = 0.9,
    conversion_score: float = 4.5,
) -> InteractiveElement:
    """Create a high-importance CTA button element."""
    if bbox is None:
        bbox = BoundingBox(x=540, y=350, width=200, height=50)
    return InteractiveElement(
        tag="button",
        text=text,
        href=None,
        bbox=bbox,
        section_idx=section_idx,
        source="d1_classified",
        importance_prob=importance_prob,
        conversion_score=conversion_score,
    )


def make_link(
    text: str = "Learn more",
    href: str = "https://example.com/learn",
    section_idx: int = 0,
    bbox: BoundingBox | None = None,
    *,
    importance_prob: float = 0.3,
    conversion_score: float = 2.0,
) -> InteractiveElement:
    """Create an anchor link element."""
    if bbox is None:
        bbox = BoundingBox(x=100, y=250, width=120, height=20)
    return InteractiveElement(
        tag="a",
        text=text,
        href=href,
        bbox=bbox,
        section_idx=section_idx,
        source="detected",
        importance_prob=importance_prob,
        conversion_score=conversion_score,
    )


def make_whop_element(
    product_id: str = "prod_abc123",
    plan_id: str = "plan_xyz789",
    price: str = "$29/mo",
    *,
    section_idx: int = 2,
    bbox: BoundingBox | None = None,
    text: str = "Subscribe Now",
    trial_days: int | None = 7,
    member_count: int | None = 150,
    importance_prob: float = 0.95,
    conversion_score: float = 5.0,
) -> InteractiveElement:
    """Create an ``InteractiveElement`` with Whop store metadata."""
    if bbox is None:
        bbox = BoundingBox(x=440, y=900, width=240, height=50)
    return InteractiveElement(
        tag="button",
        text=text,
        href=None,
        bbox=bbox,
        section_idx=section_idx,
        source="whop_funnel",
        importance_prob=importance_prob,
        conversion_score=conversion_score,
        whop_product_id=product_id,
        whop_plan_id=plan_id,
        whop_price=price,
        whop_trial_days=trial_days,
        whop_member_count=member_count,
    )


# ===================================================================
# ScrollEntry factories
# ===================================================================


def make_scroll_entry(
    ts_ms: int = 0,
    scroll_y: float = 0.0,
    *,
    scroll_height: float | None = 4000.0,
) -> ScrollEntry:
    """Create a single ``ScrollEntry``."""
    return ScrollEntry(
        timestamp_ms=ts_ms,
        scroll_y=scroll_y,
        scroll_height=scroll_height,
    )


ScrollPattern = Literal[
    "linear",
    "fast_start",
    "slow_read",
    "paused",
    "revisit",
]


def make_scroll_log(
    n_entries: int = 60,
    page_height: float = 4000.0,
    duration_ms: int = 30_000,
    pattern: ScrollPattern = "linear",
    *,
    seed: int | None = None,
) -> list[ScrollEntry]:
    """Generate a realistic scroll log with *n_entries* samples.

    Parameters
    ----------
    pattern
        ``"linear"``
            Constant speed from top to bottom.
        ``"fast_start"``
            Quick initial scroll (hero skip), then slow.
        ``"slow_read"``
            Very slow, steady scroll throughout.
        ``"paused"``
            Normal scroll with 2-3 pauses (zero speed).
        ``"revisit"``
            Scroll down 70 %, then back up 30 %, then down again.
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()

    timestamps = np.linspace(0, duration_ms, n_entries, dtype=np.int64)
    t_norm = np.linspace(0, 1, n_entries)

    if pattern == "linear":
        positions = t_norm * page_height

    elif pattern == "fast_start":
        # Exponential ease-out: covers 60 % of page in first 20 % of time.
        positions = page_height * (1.0 - np.exp(-3.0 * t_norm))
        positions = positions / positions[-1] * page_height

    elif pattern == "slow_read":
        # Only reaches 50 % of page by end.
        positions = t_norm * page_height * 0.5

    elif pattern == "paused":
        positions = t_norm * page_height
        # Insert 2-3 pauses (plateau regions).
        n_pauses = rng.integers(2, 4)
        for _ in range(n_pauses):
            pause_start = rng.integers(n_entries // 5, 4 * n_entries // 5)
            pause_len = rng.integers(3, max(4, n_entries // 8))
            pause_end = min(pause_start + pause_len, n_entries)
            pause_val = positions[pause_start]
            positions[pause_start:pause_end] = pause_val

    elif pattern == "revisit":
        # Down to 70 %, back to 40 %, then down to 100 %.
        seg1 = int(n_entries * 0.4)
        seg2 = int(n_entries * 0.6)
        seg3 = n_entries

        p1 = np.linspace(0, 0.7, seg1) * page_height
        p2 = np.linspace(0.7, 0.4, seg2 - seg1) * page_height
        p3 = np.linspace(0.4, 1.0, seg3 - seg2) * page_height
        positions = np.concatenate([p1, p2, p3])

    else:
        raise ValueError(f"Unknown scroll pattern: {pattern!r}")

    # Add small noise for realism.
    noise = rng.normal(0, 2.0, size=n_entries)
    positions = np.clip(positions + noise, 0, page_height)

    entries: list[ScrollEntry] = []
    for i in range(n_entries):
        entries.append(
            ScrollEntry(
                timestamp_ms=int(timestamps[i]),
                scroll_y=float(positions[i]),
                scroll_height=page_height,
            )
        )
    return entries


# ===================================================================
# PauseEvent / RevisitEvent factories
# ===================================================================


def make_pause_event(
    tier: str = "reading",
    *,
    start_ms: int = 5000,
    end_ms: int | None = None,
    duration_ms: int | None = None,
    mean_speed: float = 5.0,
    section_idx: int | None = 1,
) -> PauseEvent:
    """Create a ``PauseEvent``.

    ``tier`` should be one of ``"micro"``, ``"reading"``, ``"extended"``.
    If *end_ms* is not given, it is derived from *start_ms* + *duration_ms*
    (default duration depends on tier).
    """
    _tier_defaults = {
        "micro": 300,
        "reading": 1500,
        "extended": 5000,
    }
    if duration_ms is None:
        duration_ms = _tier_defaults.get(tier, 1500)
    if end_ms is None:
        end_ms = start_ms + duration_ms
    return PauseEvent(
        start_ms=start_ms,
        end_ms=end_ms,
        duration_ms=duration_ms,
        mean_speed=mean_speed,
        tier=tier,
        section_idx=section_idx,
    )


def make_revisit_event(
    section_idx: int = 1,
    visit_number: int = 2,
    *,
    gap_ms: int = 3000,
    gap_px: int = 800,
    dwell_on_revisit_ms: int = 2000,
    backtrack_type: str = "simple",
    is_meaningful: bool = True,
) -> RevisitEvent:
    """Create a ``RevisitEvent``."""
    return RevisitEvent(
        section_idx=section_idx,
        visit_number=visit_number,
        gap_ms=gap_ms,
        gap_px=gap_px,
        dwell_on_revisit_ms=dwell_on_revisit_ms,
        backtrack_type=backtrack_type,
        is_meaningful=is_meaningful,
    )


# ===================================================================
# SectionCrop factory
# ===================================================================


def make_section_crop(
    section_idx: int = 0,
    bbox: BoundingBox | None = None,
    path: str | Path = "/tmp/crops/section_0.png",
    *,
    scale_x: float | None = None,
    scale_y: float | None = None,
) -> SectionCrop:
    """Create a ``SectionCrop``.

    If *scale_x* / *scale_y* are ``None``, they are computed from the
    bbox dimensions relative to the standard Foveacast input size
    (240 x 320).
    """
    if bbox is None:
        bbox = BoundingBox(x=0, y=section_idx * 400, width=1280, height=400)
    if scale_x is None:
        scale_x = 240.0 / bbox.width if bbox.width > 0 else 1.0
    if scale_y is None:
        scale_y = 320.0 / bbox.height if bbox.height > 0 else 1.0
    return SectionCrop(
        crop_path=Path(path),
        section_idx=section_idx,
        original_bbox=bbox,
        scale_x=scale_x,
        scale_y=scale_y,
    )


# ===================================================================
# D1SectionAnalysis factory
# ===================================================================


def make_d1_analysis(
    section_idx: int = 0,
    *,
    has_value_prop: bool = False,
    has_trust_signal: bool = False,
    has_social_proof: bool = False,
    has_pricing: bool = False,
    has_shipping_info: bool = False,
    has_return_policy: bool = False,
    dark_patterns: list[str] | None = None,
    tone: str = "professional",
    readability_issues: list[str] | None = None,
    contrast_issues: list[str] | None = None,
    option_count: int = 0,
    recommendation_block_count: int = 0,
) -> D1SectionAnalysis:
    """Create a ``D1SectionAnalysis`` for a given section."""
    return D1SectionAnalysis(
        section_idx=section_idx,
        has_value_prop=has_value_prop,
        has_trust_signal=has_trust_signal,
        has_social_proof=has_social_proof,
        has_pricing=has_pricing,
        has_shipping_info=has_shipping_info,
        has_return_policy=has_return_policy,
        dark_patterns=dark_patterns if dark_patterns is not None else [],
        tone=tone,
        readability_issues=readability_issues if readability_issues is not None else [],
        contrast_issues=contrast_issues if contrast_issues is not None else [],
        option_count=option_count,
        recommendation_block_count=recommendation_block_count,
    )


# ===================================================================
# CaptureResult factory
# ===================================================================


def make_capture_result(
    url: str = "https://example.com/product",
    n_sections: int = 4,
    *,
    screenshot_path: str | Path = "/tmp/screenshots/page.png",
    video_path: str | Path | None = "/tmp/recordings/page.webm",
    scroll_pattern: ScrollPattern = "linear",
    scroll_entries: int = 60,
    page_height: float = 4000.0,
    duration_ms: int = 30_000,
    include_elements: bool = True,
    include_crops: bool = True,
    include_d1: bool = True,
    whop_store: Any = None,
    seed: int | None = None,
) -> CaptureResult:
    """Build a full ``CaptureResult`` bundle.

    Generates *n_sections* sections, a scroll log, elements per section,
    crops, and D1 analyses.  Set the ``include_*`` flags to ``False``
    to leave those lists empty.
    """
    sections = make_sections_grid(n=n_sections, page_height=page_height)

    scroll_log = make_scroll_log(
        n_entries=scroll_entries,
        page_height=page_height,
        duration_ms=duration_ms,
        pattern=scroll_pattern,
        seed=seed,
    )

    elements: list[InteractiveElement] = []
    if include_elements:
        for sec in sections:
            # One CTA button per section.
            btn_bbox = BoundingBox(
                x=sec.bbox.x + sec.bbox.width * 0.4,
                y=sec.bbox.y + sec.bbox.height * 0.7,
                width=200,
                height=45,
            )
            elements.append(make_cta_button(section_idx=sec.index, bbox=btn_bbox))

            # One link per section.
            link_bbox = BoundingBox(
                x=sec.bbox.x + 50,
                y=sec.bbox.y + sec.bbox.height * 0.5,
                width=140,
                height=20,
            )
            elements.append(
                make_link(
                    text=f"Learn about {sec.name}",
                    href=f"{url}#{sec.name}",
                    section_idx=sec.index,
                    bbox=link_bbox,
                )
            )

    crops: list[SectionCrop] = []
    if include_crops:
        for sec in sections:
            crops.append(
                make_section_crop(
                    section_idx=sec.index,
                    bbox=sec.bbox,
                    path=f"/tmp/crops/section_{sec.index}.png",
                )
            )

    d1_analyses: list[D1SectionAnalysis] = []
    if include_d1:
        for sec in sections:
            d1_analyses.append(
                make_d1_analysis(
                    section_idx=sec.index,
                    has_value_prop=(sec.index == 0),
                    has_pricing=(sec.section_type == "pricing"),
                    has_trust_signal=(sec.section_type == "social_proof"),
                    tone="professional",
                )
            )

    return CaptureResult(
        url=url,
        screenshot_path=Path(screenshot_path),
        video_path=Path(video_path) if video_path is not None else None,
        scroll_log=scroll_log,
        sections=sections,
        elements=elements,
        crops=crops,
        d1_section_analyses=d1_analyses,
        whop_store=whop_store,
    )


# ===================================================================
# TribePrediction factory
# ===================================================================

TribePredictionPattern = Literal[
    "normal",
    "attention_drop",
    "reward_spike",
]


def make_tribe_prediction(
    T: int = 30,
    n_vertices: int = FSAVERAGE5_TOTAL_VERTICES,
    pattern: TribePredictionPattern = "normal",
    *,
    tr: float = TRIBE_TR,
    seed: int | None = None,
) -> TribePrediction:
    """Create a ``TribePrediction`` with synthetic vertex activations.

    Parameters
    ----------
    pattern
        ``"normal"``
            Standard random noise around 0.
        ``"attention_drop"``
            Attention-related vertices (first quarter) decay over time.
        ``"reward_spike"``
            Reward-related vertices (third quarter) spike at T/2.
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()
    vertices = rng.normal(0, 1, size=(T, n_vertices)).astype(np.float32)

    if pattern == "attention_drop":
        # Simulate an attention drop: first quarter of vertices decay.
        quarter = n_vertices // 4
        decay = np.linspace(1.0, -2.0, T, dtype=np.float32)
        vertices[:, :quarter] += decay[:, np.newaxis]

    elif pattern == "reward_spike":
        # Simulate a reward spike at mid-point.
        quarter = n_vertices // 4
        spike = np.zeros(T, dtype=np.float32)
        mid = T // 2
        spike_width = max(1, T // 10)
        spike[max(0, mid - spike_width) : mid + spike_width] = 3.0
        vertices[:, 2 * quarter : 3 * quarter] += spike[:, np.newaxis]

    elif pattern != "normal":
        raise ValueError(f"Unknown TRIBE pattern: {pattern!r}")

    timestamps = make_timestamps(T, tr)
    return TribePrediction(vertices=vertices, timestamps=timestamps, tr=tr)


# ===================================================================
# AtlasInfo factory
# ===================================================================


def make_atlas_info(
    name: str = "hcp_mmp1",
    n_parcels: int = 180,
    *,
    labels: list[str] | None = None,
    seed: int | None = None,
) -> AtlasInfo:
    """Create an ``AtlasInfo`` with synthetic vertex label arrays.

    If *labels* is ``None``, generates ``["parcel_0", "parcel_1", ...]``.
    Vertex labels are random integers in ``[0, n_parcels)``.
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()

    if labels is None:
        labels = [f"parcel_{i}" for i in range(n_parcels)]

    vertex_labels_lh = rng.integers(
        0, n_parcels, size=(FSAVERAGE5_VERTICES_PER_HEMI,), dtype=np.int32
    )
    vertex_labels_rh = rng.integers(
        0, n_parcels, size=(FSAVERAGE5_VERTICES_PER_HEMI,), dtype=np.int32
    )

    return AtlasInfo(
        name=name,
        n_parcels=n_parcels,
        labels=labels,
        vertex_labels_lh=vertex_labels_lh,
        vertex_labels_rh=vertex_labels_rh,
    )


# ===================================================================
# CompositeTimeseries factory
# ===================================================================

CompositePattern = Literal[
    "normal",
    "all_low",
    "reward_drop",
    "overload",
    "attention_drift",
    "engagement_low",
]


def make_composite_timeseries(
    T: int = 30,
    tr: float = TRIBE_TR,
    pattern: CompositePattern = "normal",
    *,
    seed: int | None = None,
) -> CompositeTimeseries:
    """Create a ``CompositeTimeseries`` with shaped z-score signals.

    Parameters
    ----------
    pattern
        ``"normal"``
            All composites are random noise around z = 0.
        ``"all_low"``
            All composites below -1.5 (severe disengagement).
        ``"reward_drop"``
            Reward dips to -2 at mid-point; others normal.
        ``"overload"``
            Decision high (+2), all others suppressed (-1).
        ``"attention_drift"``
            Attention linearly drops from +1 to -2; others normal.
        ``"engagement_low"``
            Engagement stays at -1.5; others moderate.
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()
    timestamps = make_timestamps(T, tr)

    def _noise(T: int) -> np.ndarray:
        return rng.normal(0, 0.3, size=T).astype(np.float32)

    if pattern == "normal":
        attention = rng.normal(0, 1, T).astype(np.float32)
        engagement = rng.normal(0, 1, T).astype(np.float32)
        reward = rng.normal(0, 1, T).astype(np.float32)
        decision = rng.normal(0, 1, T).astype(np.float32)

    elif pattern == "all_low":
        attention = (np.full(T, -2.0) + _noise(T)).astype(np.float32)
        engagement = (np.full(T, -2.0) + _noise(T)).astype(np.float32)
        reward = (np.full(T, -2.0) + _noise(T)).astype(np.float32)
        decision = (np.full(T, -1.8) + _noise(T)).astype(np.float32)

    elif pattern == "reward_drop":
        attention = rng.normal(0, 0.5, T).astype(np.float32)
        engagement = rng.normal(0, 0.5, T).astype(np.float32)
        decision = rng.normal(0, 0.5, T).astype(np.float32)
        reward = rng.normal(0, 0.5, T).astype(np.float32)
        mid = T // 2
        dip_width = max(1, T // 6)
        reward[max(0, mid - dip_width) : mid + dip_width] = -2.0

    elif pattern == "overload":
        attention = (np.full(T, -1.0) + _noise(T)).astype(np.float32)
        engagement = (np.full(T, -1.0) + _noise(T)).astype(np.float32)
        reward = (np.full(T, -1.0) + _noise(T)).astype(np.float32)
        decision = (np.full(T, 2.0) + _noise(T)).astype(np.float32)

    elif pattern == "attention_drift":
        attention = (np.linspace(1.0, -2.0, T) + _noise(T)).astype(np.float32)
        engagement = rng.normal(0, 0.5, T).astype(np.float32)
        reward = rng.normal(0, 0.5, T).astype(np.float32)
        decision = rng.normal(0, 0.5, T).astype(np.float32)

    elif pattern == "engagement_low":
        attention = rng.normal(0, 0.5, T).astype(np.float32)
        engagement = (np.full(T, -1.5) + _noise(T)).astype(np.float32)
        reward = rng.normal(-0.3, 0.5, T).astype(np.float32)
        decision = rng.normal(0, 0.5, T).astype(np.float32)

    else:
        raise ValueError(f"Unknown composite pattern: {pattern!r}")

    return CompositeTimeseries(
        attention=attention,
        engagement=engagement,
        reward=reward,
        decision=decision,
        timestamps=timestamps,
    )


# ===================================================================
# SubCompositeTimeseries factory
# ===================================================================


def make_sub_composite_timeseries(
    T: int = 30,
    tr: float = TRIBE_TR,
    *,
    seed: int | None = None,
) -> SubCompositeTimeseries:
    """Create a ``SubCompositeTimeseries`` with random z-scored signals.

    Each of the 8 sub-composites is independently sampled from N(0, 1).
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()
    timestamps = make_timestamps(T, tr)

    def _sig() -> np.ndarray:
        return rng.normal(0, 1, T).astype(np.float32)

    return SubCompositeTimeseries(
        dan=_sig(),
        van=_sig(),
        dmn=_sig(),
        visual=_sig(),
        vmpfc_ofc=_sig(),
        subcortical_proxy=_sig(),
        dlpfc=_sig(),
        cingulate_medial=_sig(),
        timestamps=timestamps,
        laterality=None,
    )


# ===================================================================
# WeakMoment factory
# ===================================================================

_WEAK_DIAGNOSES: dict[str, str] = {
    "all_low": "All composites are suppressed — nothing on the page is engaging the viewer.",
    "reward_low_decision_high": "Viewer is thinking hard but not feeling rewarded — likely evaluating with friction.",
    "reward_low_attention_low": "Viewer has lost both interest and reward — the content is not landing.",
    "attention_low_others_normal": "Attention has drifted while other composites remain normal — visual salience is low.",
    "engagement_low_attention_normal": "Viewer is looking but not deeply engaged — surface-level scanning.",
    "decision_high_all_others_low": "High cognitive load with no payoff — likely confusion or overwhelm.",
}


def make_weak_moment(
    pattern: str = "all_low",
    start_s: float = 5.0,
    end_s: float = 10.0,
    *,
    section_idx: int | None = 1,
    diagnosis: str | None = None,
    composites: dict[str, float] | None = None,
    severity_score: float | None = None,
    severity_label: str | None = None,
    synthetic: bool = False,
    confidence_label: str | None = None,
) -> WeakMoment:
    """Create a ``WeakMoment``.

    Sensible defaults for *diagnosis*, *composites*, *severity_score*,
    and *severity_label* are derived from *pattern* when not provided.
    """
    if diagnosis is None:
        diagnosis = _WEAK_DIAGNOSES.get(
            pattern,
            f"Weak moment detected with pattern '{pattern}'.",
        )

    if composites is None:
        _pattern_composites: dict[str, dict[str, float]] = {
            "all_low": {"attention": -2.0, "engagement": -1.8, "reward": -2.1, "decision": -1.5},
            "reward_low_decision_high": {"attention": 0.1, "engagement": 0.0, "reward": -2.0, "decision": 1.8},
            "reward_low_attention_low": {"attention": -1.8, "engagement": -0.3, "reward": -2.0, "decision": 0.2},
            "attention_low_others_normal": {"attention": -2.0, "engagement": 0.1, "reward": 0.0, "decision": 0.2},
            "engagement_low_attention_normal": {"attention": 0.5, "engagement": -1.8, "reward": -0.2, "decision": 0.0},
            "decision_high_all_others_low": {"attention": -1.2, "engagement": -1.0, "reward": -1.5, "decision": 2.5},
        }
        composites = _pattern_composites.get(
            pattern,
            {"attention": -1.0, "engagement": -1.0, "reward": -1.0, "decision": -1.0},
        )

    duration = end_s - start_s
    if severity_score is None:
        # Heuristic: longer moments are more severe.
        severity_score = min(1.0, duration / 15.0)
    if severity_label is None:
        if severity_score < 0.33:
            severity_label = "mild"
        elif severity_score < 0.66:
            severity_label = "moderate"
        else:
            severity_label = "severe"
    if confidence_label is None:
        confidence_label = "confirmed" if duration >= 3.0 else "tentative"

    return WeakMoment(
        pattern=pattern,
        start_s=start_s,
        end_s=end_s,
        section_idx=section_idx,
        diagnosis=diagnosis,
        composites=composites,
        severity_score=severity_score,
        severity_label=severity_label,
        synthetic=synthetic,
        confidence_label=confidence_label,
    )


# ===================================================================
# ScrollBehavior factory
# ===================================================================


def make_scroll_behavior(
    section_idx: int = 0,
    dwell_sec: float = 3.5,
    *,
    mean_speed: float = 150.0,
    min_speed: float = 10.0,
    paused: bool = False,
    pause_count: int = 0,
    total_pause_sec: float = 0.0,
    revisited: bool = False,
    revisit_count: int = 0,
    entry_time_sec: float = 0.0,
    exit_time_sec: float | None = None,
    signals: list[str] | None = None,
    excess_dwell_sec: float = 0.0,
    height_normalized_dwell: float = 1.0,
    z_speed: float = 0.0,
    low_confidence_speed: bool = False,
    pause_events: list[PauseEvent] | None = None,
    revisit_events: list[RevisitEvent] | None = None,
    layout_shift_detected: bool = False,
    sticky_header_px: int = 0,
) -> ScrollBehavior:
    """Create a ``ScrollBehavior`` for one section."""
    if exit_time_sec is None:
        exit_time_sec = entry_time_sec + dwell_sec
    return ScrollBehavior(
        section_idx=section_idx,
        dwell_sec=dwell_sec,
        mean_speed_px_per_sec=mean_speed,
        min_speed_px_per_sec=min_speed,
        paused=paused,
        pause_count=pause_count,
        total_pause_sec=total_pause_sec,
        revisited=revisited,
        revisit_count=revisit_count,
        entry_time_sec=entry_time_sec,
        exit_time_sec=exit_time_sec,
        signals=signals if signals is not None else [],
        excess_dwell_sec=excess_dwell_sec,
        height_normalized_dwell=height_normalized_dwell,
        z_speed=z_speed,
        low_confidence_speed=low_confidence_speed,
        pause_events=pause_events if pause_events is not None else [],
        revisit_events=revisit_events if revisit_events is not None else [],
        layout_shift_detected=layout_shift_detected,
        sticky_header_px=sticky_header_px,
    )


# ===================================================================
# SectionScores factory
# ===================================================================


def make_section_scores(
    gaze: float = 65.0,
    brain: float = 55.0,
    scroll: float = 70.0,
    overall: float | None = None,
    is_weak: bool | None = None,
    *,
    gaze_confidence: float = 1.0,
    brain_confidence: float = 1.0,
    scroll_confidence: float = 1.0,
    section_type: str = "default",
    fusion_weights: dict | None = None,
) -> SectionScores:
    """Create ``SectionScores``.

    If *overall* is ``None``, it is computed as the mean of gaze, brain,
    and scroll.  If *is_weak* is ``None``, it is ``True`` when
    ``overall < 40``.
    """
    if overall is None:
        overall = (gaze + brain + scroll) / 3.0
    if is_weak is None:
        is_weak = overall < 40.0
    return SectionScores(
        gaze_score=gaze,
        brain_score=brain,
        scroll_score=scroll,
        overall_score=overall,
        is_weak=is_weak,
        gaze_confidence=gaze_confidence,
        brain_confidence=brain_confidence,
        scroll_confidence=scroll_confidence,
        section_type=section_type,
        fusion_weights=fusion_weights if fusion_weights is not None else {},
    )


# ===================================================================
# UnifiedSectionProfile factory
# ===================================================================


def make_unified_profile(
    section_idx: int = 0,
    *,
    section_name: str | None = None,
    section_bbox: dict | None = None,
    gaze: dict | None = None,
    brain: dict | None = None,
    scroll: dict | None = None,
    scores: SectionScores | None = None,
    diagnosis: str | None = None,
    fix_hints: list[str] | None = None,
) -> UnifiedSectionProfile:
    """Create a ``UnifiedSectionProfile``.

    Provides complete defaults for every nested dict so callers only
    need to override what they care about.
    """
    if section_name is None:
        section_name = _SECTION_NAMES[section_idx % len(_SECTION_NAMES)]
    if section_bbox is None:
        section_bbox = {
            "top_px": section_idx * 400,
            "bottom_px": (section_idx + 1) * 400,
        }
    if gaze is None:
        gaze = {
            "mean_saliency": 0.45,
            "max_saliency": 0.82,
            "cta_hit": True,
            "appeal_score": 65.0,
            "clarity_score": 70.0,
        }
    if brain is None:
        brain = {
            "attention_z": 0.3,
            "engagement_z": 0.1,
            "reward_z": -0.2,
            "decision_z": 0.5,
            "primary_signal": "curiosity",
            "emotion": "calm_trust",
            "weak_moments": [],
        }
    if scroll is None:
        scroll = {
            "dwell_sec": 3.5,
            "mean_speed": 150.0,
            "paused": False,
            "revisited": False,
            "signals": [],
        }
    if scores is None:
        scores = make_section_scores()
    if diagnosis is None:
        diagnosis = f"Section {section_idx} ({section_name}) shows moderate engagement across all channels."
    if fix_hints is None:
        fix_hints = []

    return UnifiedSectionProfile(
        section_idx=section_idx,
        section_name=section_name,
        section_bbox=section_bbox,
        gaze=gaze,
        brain=brain,
        scroll=scroll,
        scores=scores,
        diagnosis=diagnosis,
        fix_hints=fix_hints,
    )


# ===================================================================
# PageBehaviorCompilation factory
# ===================================================================


def make_compilation(
    url: str = "https://example.com/product",
    n_sections: int = 4,
    *,
    appeal_score: float = 62.0,
    flow_score: float = 58.0,
    human_score: float | None = None,
    n_weak_sections: int | None = None,
    worst_section: str | None = None,
    best_section: str | None = None,
    behavior_summary: str | None = None,
    section_profiles: list[UnifiedSectionProfile] | None = None,
    flow_components: dict | None = None,
    score_partial: bool = False,
    fusion_metadata: dict | None = None,
) -> PageBehaviorCompilation:
    """Build a full ``PageBehaviorCompilation``.

    When *section_profiles* is ``None``, generates *n_sections* profiles
    with varying scores (the first section is the best, and one section
    is made weak for realism).
    """
    if section_profiles is None:
        section_profiles = []
        for i in range(n_sections):
            # Make section 0 the best, and the last section weak.
            is_last = (i == n_sections - 1)
            gaze_s = 80.0 - i * 10 if not is_last else 25.0
            brain_s = 70.0 - i * 8 if not is_last else 20.0
            scroll_s = 75.0 - i * 5 if not is_last else 30.0
            sc = make_section_scores(gaze=gaze_s, brain=brain_s, scroll=scroll_s)
            section_profiles.append(
                make_unified_profile(section_idx=i, scores=sc)
            )

    if human_score is None:
        human_score = round(0.4 * appeal_score + 0.6 * flow_score, 1)

    if n_weak_sections is None:
        n_weak_sections = sum(1 for p in section_profiles if p.scores.is_weak)

    names = [p.section_name for p in section_profiles]
    overall_scores = [p.scores.overall_score for p in section_profiles]

    if worst_section is None:
        if names:
            worst_idx = int(np.argmin(overall_scores))
            worst_section = names[worst_idx]
        else:
            worst_section = "unknown"

    if best_section is None:
        if names:
            best_idx = int(np.argmax(overall_scores))
            best_section = names[best_idx]
        else:
            best_section = "unknown"

    if behavior_summary is None:
        behavior_summary = (
            f"Page has {n_sections} sections with {n_weak_sections} weak. "
            f"Best: {best_section}, Worst: {worst_section}."
        )

    return PageBehaviorCompilation(
        url=url,
        appeal_score=appeal_score,
        flow_score=flow_score,
        human_score=human_score,
        n_sections=n_sections,
        n_weak_sections=n_weak_sections,
        worst_section=worst_section,
        best_section=best_section,
        behavior_summary=behavior_summary,
        section_profiles=section_profiles,
        flow_components=flow_components if flow_components is not None else {},
        score_partial=score_partial,
        fusion_metadata=fusion_metadata if fusion_metadata is not None else {},
    )


# ===================================================================
# DataQualityInfo factory
# ===================================================================


def make_data_quality_info(
    gaze: DataQuality | str = DataQuality.REAL_MODEL,
    brain: DataQuality | str = DataQuality.REAL_MODEL,
    scroll: DataQuality | str = DataQuality.REAL_MODEL,
) -> DataQualityInfo:
    """Create a ``DataQualityInfo``.

    Accepts either ``DataQuality`` enum values or their string names.
    """
    if isinstance(gaze, str):
        gaze = DataQuality(gaze)
    if isinstance(brain, str):
        brain = DataQuality(brain)
    if isinstance(scroll, str):
        scroll = DataQuality(scroll)
    return DataQualityInfo(gaze=gaze, brain=brain, scroll=scroll)


# ===================================================================
# Batch / convenience builders
# ===================================================================


def make_scroll_behaviors_for_sections(
    sections: list[Section],
    *,
    base_dwell: float = 3.0,
    seed: int | None = None,
) -> list[ScrollBehavior]:
    """Generate one ``ScrollBehavior`` per section with varied metrics.

    Dwell time varies around *base_dwell* and speed varies realistically.
    """
    rng = np.random.default_rng(seed) if seed is not None else _rng()
    behaviors: list[ScrollBehavior] = []
    cum_time = 0.0
    for sec in sections:
        dwell = float(rng.uniform(base_dwell * 0.5, base_dwell * 2.0))
        speed = float(rng.uniform(50, 400))
        paused = bool(rng.random() < 0.3)
        revisited = bool(rng.random() < 0.2)
        behaviors.append(
            make_scroll_behavior(
                section_idx=sec.index,
                dwell_sec=dwell,
                mean_speed=speed,
                min_speed=float(rng.uniform(0, speed * 0.3)),
                paused=paused,
                pause_count=int(rng.integers(1, 3)) if paused else 0,
                total_pause_sec=float(rng.uniform(0.3, 2.0)) if paused else 0.0,
                revisited=revisited,
                revisit_count=int(rng.integers(1, 3)) if revisited else 0,
                entry_time_sec=cum_time,
                exit_time_sec=cum_time + dwell,
            )
        )
        cum_time += dwell
    return behaviors


def make_unified_profiles_for_sections(
    sections: list[Section],
    *,
    seed: int | None = None,
) -> list[UnifiedSectionProfile]:
    """Generate one ``UnifiedSectionProfile`` per section with varied scores."""
    rng = np.random.default_rng(seed) if seed is not None else _rng()
    profiles: list[UnifiedSectionProfile] = []
    for sec in sections:
        gaze_s = float(rng.uniform(20, 95))
        brain_s = float(rng.uniform(20, 90))
        scroll_s = float(rng.uniform(25, 90))
        sc = make_section_scores(gaze=gaze_s, brain=brain_s, scroll=scroll_s)
        profiles.append(
            make_unified_profile(
                section_idx=sec.index,
                section_name=sec.name,
                section_bbox={
                    "top_px": int(sec.bbox.y),
                    "bottom_px": int(sec.bbox.y2),
                },
                scores=sc,
            )
        )
    return profiles


def make_weak_moments_for_pattern(
    pattern: str,
    *,
    n: int = 3,
    start_s: float = 2.0,
    gap_s: float = 5.0,
    duration_s: float = 4.0,
) -> list[WeakMoment]:
    """Generate *n* consecutive ``WeakMoment`` objects of the same pattern.

    Useful for testing aggregation / merge logic.
    """
    moments: list[WeakMoment] = []
    for i in range(n):
        s = start_s + i * (duration_s + gap_s)
        moments.append(
            make_weak_moment(
                pattern=pattern,
                start_s=s,
                end_s=s + duration_s,
                section_idx=i,
            )
        )
    return moments


def make_full_pipeline_bundle(
    url: str = "https://example.com/product",
    n_sections: int = 4,
    T: int = 30,
    *,
    scroll_pattern: ScrollPattern = "linear",
    composite_pattern: CompositePattern = "normal",
    seed: int | None = None,
) -> dict[str, Any]:
    """Generate a complete set of test data spanning all pipeline layers.

    Returns a dict with keys::

        capture_result    : CaptureResult
        tribe_prediction  : TribePrediction
        atlas_info        : AtlasInfo
        composites        : CompositeTimeseries
        sub_composites    : SubCompositeTimeseries
        scroll_behaviors  : list[ScrollBehavior]
        weak_moments      : list[WeakMoment]
        compilation       : PageBehaviorCompilation
        data_quality      : DataQualityInfo
    """
    capture = make_capture_result(
        url=url,
        n_sections=n_sections,
        scroll_pattern=scroll_pattern,
        seed=seed,
    )
    tribe = make_tribe_prediction(T=T, seed=seed)
    atlas = make_atlas_info(seed=seed)
    composites = make_composite_timeseries(T=T, pattern=composite_pattern, seed=seed)
    sub_composites = make_sub_composite_timeseries(T=T, seed=seed)
    scroll_behaviors = make_scroll_behaviors_for_sections(
        capture.sections, seed=seed
    )
    weak_moments = [
        make_weak_moment(pattern="all_low", start_s=5.0, end_s=10.0, section_idx=0),
    ]
    compilation = make_compilation(url=url, n_sections=n_sections)
    data_quality = make_data_quality_info()

    return {
        "capture_result": capture,
        "tribe_prediction": tribe,
        "atlas_info": atlas,
        "composites": composites,
        "sub_composites": sub_composites,
        "scroll_behaviors": scroll_behaviors,
        "weak_moments": weak_moments,
        "compilation": compilation,
        "data_quality": data_quality,
    }
