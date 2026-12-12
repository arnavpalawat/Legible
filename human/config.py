"""Configuration constants for the Human Benchmarking pipeline.

Layer 1 (Capture) and Layer 2 (Foveacast) constants live in their own modules.
This file holds Layer 3 (TRIBE v2 brain composites) and cross-layer settings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

# ---------------------------------------------------------------------------
# TRIBE v2 inference
# ---------------------------------------------------------------------------

TRIBE_CHECKPOINT = "facebook/tribev2"
TRIBE_DEVICE = "cuda"
TRIBE_FPS = 30
TRIBE_WIDTH = 1280
TRIBE_HEIGHT = 800
TRIBE_TR = 1.0  # repetition time — 1 fMRI volume per second

# ---------------------------------------------------------------------------
# Atlas & parcellation
# ---------------------------------------------------------------------------

AtlasName = Literal["hcp_mmp1", "schaefer_400"]

ATLAS_PREFER: AtlasName = "hcp_mmp1"
ATLAS_CACHE_DIR = Path.home() / ".cache" / "legible" / "atlases"

# fsaverage5 has 10,242 vertices per hemisphere = 20,484 total
FSAVERAGE5_VERTICES_PER_HEMI = 10_242
FSAVERAGE5_TOTAL_VERTICES = 20_484

# ---------------------------------------------------------------------------
# Composite definitions — HCP-MMP1 parcels
# ---------------------------------------------------------------------------

CompositeName = Literal["attention", "engagement", "reward", "decision"]

# Maps each composite to the HCP-MMP1 parcel labels that define it.
# These are bilateral — atlas loader will resolve L_ and R_ prefixes.
COMPOSITE_PARCELS: dict[CompositeName, list[str]] = {
    "attention": [
        "FEF", "LIPv", "LIPd", "VIP", "MIP",
        "7Am", "7Pm", "TPOJ1", "TPOJ2", "TPOJ3",
        "PFm", "46",
    ],
    "engagement": [
        "V1", "V2", "V3", "V4", "MT", "MST",
        "FFC", "PHA1", "PHA2", "PHA3", "VVC",
    ],
    "reward": [
        "10r", "10v", "10d", "OFC", "pOFC",
        "11l", "13l", "25", "s32", "p32", "9m",
    ],
    "decision": [
        "46", "p9-46v", "a9-46v", "8C", "8Av",
        "33pr", "p24pr", "d32",
    ],
}

# ---------------------------------------------------------------------------
# Signal processing
# ---------------------------------------------------------------------------

SMOOTHING_SIGMA = 2.0  # Gaussian smoothing σ in seconds
HEMODYNAMIC_DELAY = 5.0  # fMRI BOLD response lag in seconds

# ---------------------------------------------------------------------------
# Weak moment detection
# ---------------------------------------------------------------------------

WEAK_MOMENT_THRESHOLD = -1.5  # z-score threshold (was -1.0; reduces false rate from 16% to 6.7%)
WEAK_MOMENT_HIGH_THRESHOLD = 1.0  # positive z-score for pattern classification (was 0.5 hardcoded)
WEAK_MOMENT_MOD_THRESHOLD = -0.5  # moderate below-average threshold (was -0.3 hardcoded)
WEAK_MOMENT_MIN_DURATION = 3.0  # minimum consecutive seconds below threshold (was 2.0)
WEAK_MOMENT_DECISION_SPIKE_MIN_DURATION = 2.0  # retained shorter minimum for brief cognitive events
WEAK_MOMENT_MERGE_GAP = 2.0  # merge same-pattern moments separated by <= 2s
WEAK_MOMENT_MAX_SEVERITY_DURATION = 15.0  # soft cap for duration severity normalization
WEAK_MOMENT_SYNTHETIC_THRESHOLD_OFFSET = 1.0  # raise thresholds by this on synthetic data

# ---------------------------------------------------------------------------
# Brain-related data models
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TribePrediction:
    """Output from TRIBE v2 inference."""

    vertices: object  # ndarray (T, 20484) float32
    timestamps: object  # ndarray (T,) float32 — seconds, includes hemodynamic delay offset
    tr: float = TRIBE_TR


@dataclass
class AtlasInfo:
    """Loaded atlas with parcel labels and vertex assignments."""

    name: AtlasName
    n_parcels: int
    labels: list[str]  # parcel names
    vertex_labels_lh: object  # ndarray (10242,) int32
    vertex_labels_rh: object  # ndarray (10242,) int32


@dataclass(frozen=True)
class CompositeTimeseries:
    """Extracted and smoothed composite signals."""

    attention: object  # ndarray (T,) float32 — z-scored
    engagement: object  # ndarray (T,) float32
    reward: object  # ndarray (T,) float32
    decision: object  # ndarray (T,) float32
    timestamps: object  # ndarray (T,) float32


# ---------------------------------------------------------------------------
# Consumer behavior signals derived from composites
# ---------------------------------------------------------------------------

BuyingSignal = Literal[
    "desire",           # high reward + high attention → want what they see
    "trust",            # high engagement + moderate reward + low decision → comfortable
    "friction",         # high decision + low reward → struggling to evaluate
    "urgency",          # all composites elevated → ready to act
    "boredom",          # all composites suppressed → nothing landing
    "cognitive_overload",  # high decision, rest low → too much complexity
    "curiosity",        # high attention + high engagement + low decision → exploring
    "skepticism",       # high decision + low reward + moderate attention → evaluating critically
]

EmotionTag = Literal[
    "excitement", "calm_trust", "confusion", "anxiety",
    "delight", "indifference", "anticipation", "frustration",
]


@dataclass
class SectionBehaviorProfile:
    """Consumer behavior interpretation for one page section."""

    section_idx: int
    section_name: str

    # Primary buying signal and strength (0-1)
    primary_signal: str  # BuyingSignal
    signal_strength: float

    # Emotional tone
    emotion: str  # EmotionTag
    emotion_confidence: float  # 0-1

    # Element-level attributions
    element_attributions: list[ElementAttribution]

    # Composite z-scores for this section
    composites: dict[str, float]

    # Actionable interpretation
    interpretation: str  # 2-3 sentence human-readable explanation
    buying_impact: str  # "positive", "neutral", "negative"
    recommendation: str  # what to change


@dataclass
class ElementAttribution:
    """What a specific visual element contributes to brain response."""

    element_type: str  # "color", "headline", "image", "button", "copy", "whitespace"
    element_text: str  # visible text or description
    section_idx: int
    attributed_signal: str  # which BuyingSignal this element drives
    valence: str  # "positive", "neutral", "negative"
    explanation: str  # why this element triggers this response


@dataclass
class PageBehaviorReport:
    """Full consumer behavior analysis for a page."""

    url: str
    overall_buying_readiness: float  # 0-100
    dominant_emotion: str
    conversion_friction_score: float  # 0-100 (0=no friction, 100=maximum friction)
    sections: list[SectionBehaviorProfile]
    journey_narrative: str  # paragraph describing the emotional journey through the page
    top_recommendations: list[str]  # top 3-5 actionable changes


WeakMomentPattern = Literal[
    "all_low",
    "reward_low_decision_high",
    "reward_low_attention_low",
    "attention_low_others_normal",
    "engagement_low_attention_normal",
    "decision_high_all_others_low",
]


@dataclass(frozen=True)
class WeakMoment:
    """A detected period of poor brain response."""

    pattern: WeakMomentPattern
    start_s: float
    end_s: float
    section_idx: int | None  # which page section, if mapped
    diagnosis: str  # human-readable explanation
    composites: dict[CompositeName, float] = field(default_factory=dict)  # mean z-scores during the moment
    severity_score: float = 0.0  # 0.0 to 1.0
    severity_label: Literal["mild", "moderate", "severe"] = "mild"
    synthetic: bool = False  # True if detected on synthetic data
    confidence_label: Literal["tentative", "confirmed"] = "confirmed"  # based on duration


# ---------------------------------------------------------------------------
# Scroll & dwell analysis (Phase 4)
# ---------------------------------------------------------------------------

ScrollSignal = Literal[
    "fast_scroll_through",   # mean_speed > 2× page average
    "slow_reading",          # mean_speed < 0.5× page average
    "paused",                # speed < 10 px/s for > 0.5s
    "revisited",             # section entered viewport 2+ times
    "quick_exit",            # dwell < 1s and speed > page average
]


@dataclass
class ScrollBehavior:
    """Per-section scroll behavior metrics."""

    section_idx: int
    dwell_sec: float
    mean_speed_px_per_sec: float
    min_speed_px_per_sec: float
    paused: bool
    pause_count: int
    total_pause_sec: float
    revisited: bool
    revisit_count: int
    entry_time_sec: float
    exit_time_sec: float
    signals: list[str] = field(default_factory=list)  # ScrollSignal tags


# ---------------------------------------------------------------------------
# Behavior compilation (Phase 5)
# ---------------------------------------------------------------------------


@dataclass
class SectionScores:
    """Composite scores for a single page section."""

    gaze_score: float  # 0-100 from Foveacast saliency
    brain_score: float  # 0-100 from TRIBE composites
    scroll_score: float  # 0-100 from scroll behavior
    overall_score: float  # weighted combination
    is_weak: bool  # overall < 40


@dataclass
class UnifiedSectionProfile:
    """Merged behavior profile for one page section (Phase 5 output)."""

    section_idx: int
    section_name: str
    section_bbox: dict  # {"top_px": int, "bottom_px": int}

    gaze: dict  # saliency values, CTA detection, appeal/clarity
    brain: dict  # composite z-scores, signal, emotion, weak moments
    scroll: dict  # dwell, speed, pauses, revisits, signals

    scores: SectionScores
    diagnosis: str  # 1-2 sentence merged diagnosis
    fix_hints: list[str] = field(default_factory=list)


@dataclass
class PageBehaviorCompilation:
    """Full compiled behavior report for a page (Phase 5 output)."""

    url: str
    appeal_score: float  # 0-100 first-impression quality
    flow_score: float  # 0-100 how well page flows
    human_score: float  # 0.4 * appeal + 0.6 * flow
    n_sections: int
    n_weak_sections: int
    worst_section: str
    best_section: str
    behavior_summary: str
    section_profiles: list[UnifiedSectionProfile] = field(default_factory=list)
