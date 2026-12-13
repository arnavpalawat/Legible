"""Comprehensive pytest fixtures for the human benchmarking pipeline test suite.

Provides reusable fixtures covering every layer of the pipeline:
capture models, brain/composite signals, gaze heatmaps, scroll behavior,
compilation outputs, data quality tiers, and temporary file artifacts.

Factories are imported from ``tests.factories`` (assumed to exist).
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import numpy as np
import pytest

# ---------------------------------------------------------------------------
# Factory imports (assume tests/factories.py provides these helpers)
# ---------------------------------------------------------------------------
from tests.factories import (
    make_bbox,
    make_capture_result,
    make_composite_timeseries,
    make_heatmap,
    make_scroll_log,
    make_section,
    make_sections_grid,
    make_tribe_prediction,
)

# ---------------------------------------------------------------------------
# Project model imports
# ---------------------------------------------------------------------------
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
    COMPOSITE_PARCELS,
    COMPOSITE_SUB_PARCELS,
    FSAVERAGE5_TOTAL_VERTICES,
    FSAVERAGE5_VERTICES_PER_HEMI,
    AtlasInfo,
    CompositeTimeseries,
    DataQuality,
    DataQualityInfo,
    PageBehaviorCompilation,
    SectionScores,
    SubCompositeTimeseries,
    TribePrediction,
    UnifiedSectionProfile,
    WeakMomentPattern,
)


# ===================================================================
# 1. Basic fixtures
# ===================================================================


@pytest.fixture
def sample_bbox() -> BoundingBox:
    """Standard 100x200 bounding box at origin."""
    return make_bbox(x=0, y=0, width=100, height=200)


@pytest.fixture
def sample_sections(request) -> list[Section]:
    """Parametrizable section grid.

    Use ``@pytest.mark.parametrize("sample_sections", [3, 7], indirect=True)``
    to override the default count. Falls back to 5 sections.
    """
    n = getattr(request, "param", 5)
    return make_sections_grid(n=n, page_width=1280, section_height=300)


@pytest.fixture
def sample_elements() -> list[InteractiveElement]:
    """A realistic mix of buttons, links, and inputs spread across sections."""
    return [
        InteractiveElement(
            tag="button",
            text="Get Started",
            href=None,
            bbox=BoundingBox(x=500, y=180, width=200, height=50),
            section_idx=0,
            source="detected",
            importance_prob=0.9,
            conversion_score=4.5,
        ),
        InteractiveElement(
            tag="a",
            text="Learn More",
            href="/features",
            bbox=BoundingBox(x=500, y=250, width=160, height=40),
            section_idx=0,
            source="detected",
            importance_prob=0.5,
            conversion_score=2.0,
        ),
        InteractiveElement(
            tag="a",
            text="$19/mo",
            href="/checkout/plan_456",
            bbox=BoundingBox(x=300, y=750, width=140, height=40),
            section_idx=2,
            source="whop_funnel",
            importance_prob=0.85,
            conversion_score=4.8,
            whop_plan_id="plan_456",
            whop_price="$19/mo",
        ),
        InteractiveElement(
            tag="input",
            text="Subscribe Now",
            href=None,
            bbox=BoundingBox(x=600, y=760, width=180, height=45),
            section_idx=2,
            source="detected",
            importance_prob=0.8,
            conversion_score=4.2,
        ),
        InteractiveElement(
            tag="a",
            text="Terms",
            href="/terms",
            bbox=BoundingBox(x=600, y=1400, width=80, height=30),
            section_idx=4,
            source="detected",
            importance_prob=0.05,
            conversion_score=1.0,
        ),
    ]


@pytest.fixture
def sample_scroll_log() -> list[ScrollEntry]:
    """30 seconds of linear scrolling at ~50 px/s over a 1500 px page."""
    return make_scroll_log(duration_s=30, scroll_height=1500, interval_ms=100)


@pytest.fixture
def sample_capture_result(
    tmp_path: Path,
    sample_sections: list[Section],
    sample_elements: list[InteractiveElement],
    sample_scroll_log: list[ScrollEntry],
) -> CaptureResult:
    """Fully-populated CaptureResult with all fields set."""
    screenshot = tmp_path / "screenshot.png"
    _write_minimal_png(screenshot)
    video = tmp_path / "scroll.mp4"
    _write_minimal_mp4(video)

    crops: list[SectionCrop] = []
    crops_dir = tmp_path / "crops"
    crops_dir.mkdir()
    for sec in sample_sections:
        crop_path = crops_dir / f"crop_{sec.index:03d}.png"
        _write_minimal_png(crop_path)
        crops.append(
            SectionCrop(
                crop_path=crop_path,
                section_idx=sec.index,
                original_bbox=sec.bbox,
                scale_x=240 / sec.bbox.width,
                scale_y=320 / sec.bbox.height,
            )
        )

    d1_analyses = [
        D1SectionAnalysis(
            section_idx=i,
            has_value_prop=(i == 0),
            has_pricing=(i == 2),
            has_trust_signal=(i == 3),
        )
        for i in range(len(sample_sections))
    ]

    return make_capture_result(
        url="https://example.com/store",
        screenshot_path=screenshot,
        video_path=video,
        scroll_log=sample_scroll_log,
        sections=sample_sections,
        elements=sample_elements,
        crops=crops,
        d1_section_analyses=d1_analyses,
    )


# ===================================================================
# 2. Brain / composite fixtures
# ===================================================================


@pytest.fixture(scope="session")
def sample_tribe_prediction() -> TribePrediction:
    """60 seconds of synthetic TRIBE vertices with normal-range activations."""
    return make_tribe_prediction(T=60)


@pytest.fixture(scope="session")
def sample_atlas_info() -> AtlasInfo:
    """HCP-MMP1 atlas with deterministic vertex-to-parcel assignments."""
    rng = np.random.default_rng(42)
    all_labels = sorted(
        set(p for parcels in COMPOSITE_PARCELS.values() for p in parcels)
    )
    # Add a background label at index 0
    labels = ["???"] + all_labels
    n_parcels = len(labels)
    vertex_labels_lh = rng.integers(0, n_parcels, size=FSAVERAGE5_VERTICES_PER_HEMI).astype(np.int32)
    vertex_labels_rh = rng.integers(0, n_parcels, size=FSAVERAGE5_VERTICES_PER_HEMI).astype(np.int32)
    return AtlasInfo(
        name="hcp_mmp1",
        n_parcels=n_parcels,
        labels=labels,
        vertex_labels_lh=vertex_labels_lh,
        vertex_labels_rh=vertex_labels_rh,
    )


@pytest.fixture
def sample_composites_normal() -> CompositeTimeseries:
    """60-second composites with normal-range fluctuations (mean ~0, std ~1)."""
    return _make_composites(T=60, pattern="normal")


@pytest.fixture
def sample_composites_all_low() -> CompositeTimeseries:
    """60-second composites all below threshold (z ~ -2)."""
    return _make_composites(T=60, pattern="all_low")


@pytest.fixture
def sample_composites_reward_drop() -> CompositeTimeseries:
    """60-second composites where reward dips at t=20-30."""
    return _make_composites(T=60, pattern="reward_drop")


@pytest.fixture
def sample_composites_overload() -> CompositeTimeseries:
    """60-second composites: high decision, low everything else."""
    return _make_composites(T=60, pattern="overload")


@pytest.fixture
def sample_sub_composites() -> SubCompositeTimeseries:
    """60-second sub-composite timeseries with normal-range signals."""
    T = 60
    rng = np.random.default_rng(99)
    ts = np.arange(T, dtype=np.float32)
    return SubCompositeTimeseries(
        dan=rng.standard_normal(T).astype(np.float32),
        van=rng.standard_normal(T).astype(np.float32),
        dmn=rng.standard_normal(T).astype(np.float32),
        visual=rng.standard_normal(T).astype(np.float32),
        vmpfc_ofc=rng.standard_normal(T).astype(np.float32),
        subcortical_proxy=rng.standard_normal(T).astype(np.float32),
        dlpfc=rng.standard_normal(T).astype(np.float32),
        cingulate_medial=rng.standard_normal(T).astype(np.float32),
        timestamps=ts,
        laterality=None,
    )


# ===================================================================
# 3. Gaze fixtures
# ===================================================================


@pytest.fixture(scope="session")
def sample_heatmap_uniform() -> np.ndarray:
    """240x320 uniform heatmap (every pixel equal)."""
    return make_heatmap(height=240, width=320, pattern="uniform")


@pytest.fixture(scope="session")
def sample_heatmap_center() -> np.ndarray:
    """240x320 center-focused Gaussian heatmap."""
    return make_heatmap(height=240, width=320, pattern="center")


@pytest.fixture(scope="session")
def sample_heatmap_cta() -> np.ndarray:
    """240x320 heatmap with hot spot in the CTA region (bottom-center)."""
    return make_heatmap(height=240, width=320, pattern="cta")


@pytest.fixture
def fake_foveacast_runner(sample_heatmap_center: np.ndarray) -> MagicMock:
    """Mock Foveacast runner whose predict() returns a synthetic heatmap."""
    runner = MagicMock()
    runner.predict = MagicMock(return_value=sample_heatmap_center.copy())
    runner.model_name = "foveacast-mock"
    runner.device = "cpu"
    return runner


# ===================================================================
# 4. Scroll fixtures
# ===================================================================


@pytest.fixture
def sample_scroll_linear() -> list[ScrollEntry]:
    """30 seconds of steady, linear scrolling."""
    return make_scroll_log(duration_s=30, scroll_height=1500, interval_ms=100)


@pytest.fixture
def sample_scroll_with_pauses() -> tuple[list[ScrollEntry], list[PauseEvent]]:
    """Scroll log with three embedded pause events at different tiers."""
    entries = make_scroll_log(duration_s=30, scroll_height=1500, interval_ms=100)
    pauses = [
        PauseEvent(
            start_ms=5000, end_ms=5400, duration_ms=400,
            mean_speed=5.0, tier="micro", section_idx=0,
        ),
        PauseEvent(
            start_ms=12000, end_ms=14000, duration_ms=2000,
            mean_speed=2.0, tier="reading", section_idx=1,
        ),
        PauseEvent(
            start_ms=22000, end_ms=27000, duration_ms=5000,
            mean_speed=0.5, tier="extended", section_idx=3,
        ),
    ]
    return entries, pauses


@pytest.fixture
def sample_scroll_with_revisits() -> tuple[list[ScrollEntry], list[RevisitEvent]]:
    """Scroll log with revisit events indicating section re-entries."""
    entries = make_scroll_log(duration_s=40, scroll_height=2000, interval_ms=100)
    revisits = [
        RevisitEvent(
            section_idx=1, visit_number=2, gap_ms=4000, gap_px=600,
            dwell_on_revisit_ms=3000, backtrack_type="simple", is_meaningful=True,
        ),
        RevisitEvent(
            section_idx=0, visit_number=2, gap_ms=8000, gap_px=1200,
            dwell_on_revisit_ms=5000, backtrack_type="full", is_meaningful=True,
        ),
        RevisitEvent(
            section_idx=3, visit_number=2, gap_ms=1000, gap_px=100,
            dwell_on_revisit_ms=400, backtrack_type="simple", is_meaningful=False,
        ),
    ]
    return entries, revisits


@pytest.fixture
def sample_scroll_behavior() -> ScrollBehavior:
    """A single section's ScrollBehavior dataclass with realistic values."""
    from human.capture.models import ScrollBehavior

    return ScrollBehavior(
        section_idx=1,
        dwell_sec=4.5,
        mean_speed_px_per_sec=120.0,
        min_speed_px_per_sec=5.0,
        paused=True,
        pause_count=2,
        total_pause_sec=1.8,
        revisited=False,
        revisit_count=0,
        entry_time_sec=3.0,
        exit_time_sec=7.5,
        signals=["slow_reading", "paused"],
        excess_dwell_sec=1.2,
        height_normalized_dwell=1.5,
        z_speed=-0.8,
        low_confidence_speed=False,
        pause_events=[
            PauseEvent(
                start_ms=3500, end_ms=4200, duration_ms=700,
                mean_speed=4.0, tier="reading", section_idx=1,
            ),
            PauseEvent(
                start_ms=5800, end_ms=6300, duration_ms=500,
                mean_speed=6.0, tier="micro", section_idx=1,
            ),
        ],
        revisit_events=[],
    )


# ===================================================================
# 5. Compilation fixtures
# ===================================================================


@pytest.fixture
def sample_section_scores() -> SectionScores:
    """A representative SectionScores with moderate values."""
    return SectionScores(
        gaze_score=65.0,
        brain_score=55.0,
        scroll_score=70.0,
        overall_score=62.0,
        is_weak=False,
        gaze_confidence=0.9,
        brain_confidence=0.8,
        scroll_confidence=1.0,
        section_type="pricing",
        fusion_weights={"gaze": 0.35, "brain": 0.35, "scroll": 0.30},
    )


@pytest.fixture
def sample_unified_profile(sample_section_scores: SectionScores) -> UnifiedSectionProfile:
    """A fully-populated UnifiedSectionProfile for section index 1."""
    return UnifiedSectionProfile(
        section_idx=1,
        section_name="Features",
        section_bbox={"top_px": 400, "bottom_px": 700},
        gaze={
            "mean_saliency": 0.45,
            "max_saliency": 0.82,
            "cta_hit": True,
            "appeal": 0.6,
            "clarity": 0.7,
        },
        brain={
            "attention": 0.3,
            "engagement": -0.2,
            "reward": 0.1,
            "decision": -0.5,
            "signal": "curiosity",
            "emotion": "calm_trust",
            "weak_moments": [],
        },
        scroll={
            "dwell_sec": 4.5,
            "mean_speed": 120.0,
            "paused": True,
            "pause_count": 2,
            "revisited": False,
            "signals": ["slow_reading", "paused"],
        },
        scores=sample_section_scores,
        diagnosis="Moderate engagement with slow reading pattern. Brain composites suggest curiosity.",
        fix_hints=["Add a clearer value proposition", "Reduce text density"],
    )


@pytest.fixture
def sample_compilation(
    sample_unified_profile: UnifiedSectionProfile,
) -> PageBehaviorCompilation:
    """A complete PageBehaviorCompilation with realistic field values."""
    profiles = [sample_unified_profile]
    # Create additional profiles for sections 0 and 2
    hero_scores = SectionScores(
        gaze_score=80.0, brain_score=70.0, scroll_score=60.0,
        overall_score=71.0, is_weak=False,
    )
    hero = UnifiedSectionProfile(
        section_idx=0, section_name="Hero",
        section_bbox={"top_px": 0, "bottom_px": 400},
        gaze={"mean_saliency": 0.7, "cta_hit": True},
        brain={"attention": 0.8, "engagement": 0.5, "reward": 0.3, "decision": -0.1},
        scroll={"dwell_sec": 3.0, "signals": []},
        scores=hero_scores,
        diagnosis="Strong first impression with high visual appeal.",
    )
    weak_scores = SectionScores(
        gaze_score=25.0, brain_score=20.0, scroll_score=30.0,
        overall_score=24.0, is_weak=True,
    )
    weak = UnifiedSectionProfile(
        section_idx=2, section_name="Pricing",
        section_bbox={"top_px": 700, "bottom_px": 1050},
        gaze={"mean_saliency": 0.15, "cta_hit": False},
        brain={"attention": -1.5, "engagement": -1.8, "reward": -2.0, "decision": 1.5},
        scroll={"dwell_sec": 1.0, "signals": ["fast_scroll_through"]},
        scores=weak_scores,
        diagnosis="Pricing section triggers cognitive overload. Users scroll past quickly.",
    )
    profiles = [hero, sample_unified_profile, weak]

    return PageBehaviorCompilation(
        url="https://example.com/store",
        appeal_score=72.0,
        flow_score=58.0,
        human_score=0.4 * 72.0 + 0.6 * 58.0,
        n_sections=3,
        n_weak_sections=1,
        worst_section="Pricing",
        best_section="Hero",
        behavior_summary=(
            "The page starts strong with an appealing hero, but loses users at the "
            "pricing section due to cognitive overload. The features section shows "
            "moderate curiosity but could benefit from clearer value propositions."
        ),
        section_profiles=profiles,
        flow_components={
            "smoothness": 0.6,
            "momentum": 0.5,
            "recovery": 0.3,
            "cta_proximity": 0.7,
        },
        score_partial=False,
        fusion_metadata={"normalization": "z_score", "weight_strategy": "type_adaptive"},
    )


# ===================================================================
# 6. Quality fixtures
# ===================================================================


@pytest.fixture
def data_quality_real() -> DataQualityInfo:
    """All layers sourced from real models."""
    return DataQualityInfo(
        gaze=DataQuality.REAL_MODEL,
        brain=DataQuality.REAL_MODEL,
        scroll=DataQuality.REAL_MODEL,
    )


@pytest.fixture
def data_quality_synthetic() -> DataQualityInfo:
    """All layers sourced from synthetic calibrated data."""
    return DataQualityInfo(
        gaze=DataQuality.SYNTHETIC_CALIBRATED,
        brain=DataQuality.SYNTHETIC_CALIBRATED,
        scroll=DataQuality.SYNTHETIC_CALIBRATED,
    )


@pytest.fixture
def data_quality_random() -> DataQualityInfo:
    """All layers sourced from synthetic random data (lowest quality)."""
    return DataQualityInfo(
        gaze=DataQuality.SYNTHETIC_RANDOM,
        brain=DataQuality.SYNTHETIC_RANDOM,
        scroll=DataQuality.SYNTHETIC_RANDOM,
    )


# ===================================================================
# 7. Parametrize helpers
# ===================================================================

_ALL_COMPOSITE_PATTERNS = [
    "normal",
    "all_low",
    "reward_drop",
    "overload",
    "attention_drift",
    "engagement_low",
]

_ALL_WEAK_MOMENT_PATTERNS: list[WeakMomentPattern] = [
    "all_low",
    "reward_low_decision_high",
    "reward_low_attention_low",
    "attention_low_others_normal",
    "engagement_low_attention_normal",
    "decision_high_all_others_low",
]


@pytest.fixture(params=_ALL_COMPOSITE_PATTERNS)
def all_composite_patterns(request) -> CompositeTimeseries:
    """Parametrized fixture yielding CompositeTimeseries for every pattern.

    Tests decorated with this fixture run once per pattern.
    """
    return _make_composites(T=60, pattern=request.param)


@pytest.fixture(params=_ALL_WEAK_MOMENT_PATTERNS)
def all_weak_moment_patterns(request) -> WeakMomentPattern:
    """Parametrized fixture yielding each WeakMomentPattern value."""
    return request.param


# ===================================================================
# 8. tmp_path based fixtures
# ===================================================================


@pytest.fixture
def output_dir(tmp_path: Path) -> Path:
    """Creates a standard output directory structure for pipeline artifacts."""
    base = tmp_path / "pipeline_output"
    base.mkdir()
    (base / "crops").mkdir()
    (base / "heatmaps").mkdir()
    (base / "reports").mkdir()
    return base


@pytest.fixture
def sample_screenshot(tmp_path: Path) -> Path:
    """Creates a minimal but valid PNG file and returns its path."""
    p = tmp_path / "screenshot.png"
    _write_minimal_png(p)
    return p


@pytest.fixture
def sample_video(tmp_path: Path) -> Path:
    """Creates a fake MP4 file (valid header, no real frames) and returns its path."""
    p = tmp_path / "scroll_recording.mp4"
    _write_minimal_mp4(p)
    return p


@pytest.fixture
def sample_crops_dir(tmp_path: Path) -> Path:
    """Creates a directory with five numbered crop PNG files."""
    crops = tmp_path / "crops"
    crops.mkdir()
    for i in range(5):
        _write_minimal_png(crops / f"crop_{i:03d}.png")
    return crops


# ===================================================================
# Internal helpers (not fixtures)
# ===================================================================


def _write_minimal_png(path: Path) -> None:
    """Write the smallest valid 1x1 red PNG to *path*."""
    # Minimal 1x1 RGBA PNG (67 bytes).  Good enough for path-existence checks
    # without pulling in Pillow as a hard test dependency.
    import zlib

    def _chunk(chunk_type: bytes, data: bytes) -> bytes:
        c = chunk_type + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)  # 1x1 RGB
    ihdr = _chunk(b"IHDR", ihdr_data)
    raw_row = b"\x00\xff\x00\x00"  # filter-byte + R G B
    idat = _chunk(b"IDAT", zlib.compress(raw_row))
    iend = _chunk(b"IEND", b"")
    path.write_bytes(sig + ihdr + idat + iend)


def _write_minimal_mp4(path: Path) -> None:
    """Write a minimal ftyp box so the file is recognized as MP4."""
    # ftyp box: 20 bytes total
    ftyp = struct.pack(">I", 20) + b"ftyp" + b"isom" + struct.pack(">I", 0) + b"isom"
    path.write_bytes(ftyp)


def _make_composites(T: int, pattern: str) -> CompositeTimeseries:
    """Build a CompositeTimeseries matching the named pattern.

    Patterns
    --------
    normal          Standard z-scored fluctuations around zero.
    all_low         All composites suppressed (z ~ -2).
    reward_drop     Normal except reward dips to -2.5 from t=20 to t=30.
    overload        Decision high (+2), all others low (-1.5).
    attention_drift Attention decays linearly from +1 to -2 over 60s.
    engagement_low  Engagement stays at -2, others normal.
    """
    rng = np.random.default_rng(hash(pattern) % (2**31))
    ts = np.arange(T, dtype=np.float32)

    if pattern == "normal":
        att = rng.standard_normal(T).astype(np.float32)
        eng = rng.standard_normal(T).astype(np.float32)
        rew = rng.standard_normal(T).astype(np.float32)
        dec = rng.standard_normal(T).astype(np.float32)

    elif pattern == "all_low":
        att = (rng.standard_normal(T) * 0.3 - 2.0).astype(np.float32)
        eng = (rng.standard_normal(T) * 0.3 - 2.0).astype(np.float32)
        rew = (rng.standard_normal(T) * 0.3 - 2.0).astype(np.float32)
        dec = (rng.standard_normal(T) * 0.3 - 2.0).astype(np.float32)

    elif pattern == "reward_drop":
        att = rng.standard_normal(T).astype(np.float32)
        eng = rng.standard_normal(T).astype(np.float32)
        rew = rng.standard_normal(T).astype(np.float32)
        dec = rng.standard_normal(T).astype(np.float32)
        # Inject reward dip at t=20..30
        drop_start, drop_end = 20, min(30, T)
        rew[drop_start:drop_end] = -2.5 + rng.standard_normal(drop_end - drop_start).astype(np.float32) * 0.2

    elif pattern == "overload":
        att = (rng.standard_normal(T) * 0.3 - 1.5).astype(np.float32)
        eng = (rng.standard_normal(T) * 0.3 - 1.5).astype(np.float32)
        rew = (rng.standard_normal(T) * 0.3 - 1.5).astype(np.float32)
        dec = (rng.standard_normal(T) * 0.3 + 2.0).astype(np.float32)

    elif pattern == "attention_drift":
        att = (np.linspace(1.0, -2.0, T) + rng.standard_normal(T) * 0.2).astype(np.float32)
        eng = rng.standard_normal(T).astype(np.float32)
        rew = rng.standard_normal(T).astype(np.float32)
        dec = rng.standard_normal(T).astype(np.float32)

    elif pattern == "engagement_low":
        att = rng.standard_normal(T).astype(np.float32)
        eng = (rng.standard_normal(T) * 0.3 - 2.0).astype(np.float32)
        rew = rng.standard_normal(T).astype(np.float32)
        dec = rng.standard_normal(T).astype(np.float32)

    else:
        raise ValueError(f"Unknown composite pattern: {pattern!r}")

    return make_composite_timeseries(
        attention=att, engagement=eng, reward=rew, decision=dec, timestamps=ts,
    )


# ===================================================================
# Lazy import guard: ScrollBehavior lives in capture.models but is used
# in scroll fixtures above.  We import it at module level for type
# checking convenience.
# ===================================================================

from human.capture.models import ScrollBehavior as ScrollBehavior  # noqa: E402, F811
