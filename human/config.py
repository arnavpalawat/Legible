"""Configuration constants for the Human Benchmarking pipeline.

Layer 1 (Capture) and Layer 2 (Foveacast) constants live in their own modules.
This file holds Layer 3 (TRIBE v2 brain composites) and cross-layer settings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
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
SubCompositeName = Literal[
    "dan", "van",                   # attention sub-composites
    "dmn", "visual",                # engagement sub-composites
    "vmpfc_ofc", "subcortical_proxy",  # reward sub-composites
    "dlpfc", "cingulate_medial",    # decision sub-composites
]

# ---------------------------------------------------------------------------
# Sub-composite parcel definitions (research-grounded, HCP-MMP1)
# ---------------------------------------------------------------------------

# Each composite is built from sub-composites; the main COMPOSITE_PARCELS
# is derived as the union of all sub-parcels per composite (flattened).
COMPOSITE_SUB_PARCELS: dict[CompositeName, dict[str, list[str]]] = {
    "attention": {
        "dan": [
            "FEF", "PEF", "LIPv", "LIPd", "VIP", "MIP",
            "7Am", "7Pm", "7PL", "IPS1", "V6A", "V7",
        ],
        "van": ["TPOJ1", "TPOJ2", "PFm", "IFJa", "IFJp", "IFSa"],
    },
    "engagement": {
        "dmn": [
            "10r", "10v", "9m", "d32", "p32", "POS1", "POS2",
            "v23ab", "d23ab", "31pv", "31pd", "PGi", "PGs",
            "TGd", "TE1a",
        ],
        "visual": ["V3", "V4", "V8", "FFC", "VVC", "PIT", "MT", "MST"],
    },
    "reward": {
        "vmpfc_ofc": [
            "10r", "10v", "OFC", "pOFC", "11l", "13l", "25", "s32", "p32",
        ],
        "subcortical_proxy": ["AVI", "AAIC", "PoI1", "a24", "p24"],
    },
    "decision": {
        "dlpfc": [
            "46", "p9-46v", "a9-46v", "9-46d", "i6-8", "s6-8", "8Ad", "8BL",
        ],
        "cingulate_medial": ["a32pr", "p32pr", "SCEF", "6ma", "8BM"],
    },
}

# Main COMPOSITE_PARCELS: union of all sub-parcels per composite.
COMPOSITE_PARCELS: dict[CompositeName, list[str]] = {
    comp: sorted(set(p for subs in sub_dict.values() for p in subs))
    for comp, sub_dict in COMPOSITE_SUB_PARCELS.items()
}

# ---------------------------------------------------------------------------
# DAN correction for engagement (mind-wandering discount)
# ---------------------------------------------------------------------------

DAN_CORRECTION_THRESHOLD: float = -0.5   # z-score units
DAN_CORRECTION_WEIGHT: float = 0.5       # discount factor applied to DMN when DAN is low

# ---------------------------------------------------------------------------
# Signal processing
# ---------------------------------------------------------------------------

SMOOTHING_SIGMA = 2.0  # Gaussian smoothing σ in seconds
HEMODYNAMIC_DELAY = 5.0  # fMRI BOLD response lag in seconds

# Signal processing — smoothing method
SMOOTHING_METHOD: Literal["gaussian", "savgol"] = "savgol"
SAVGOL_WINDOW = 5          # window length in TRs (must be odd, >= 5)
SAVGOL_POLYORDER = 2       # polynomial order for Savitzky-Golay

# Confidence estimation
CONFIDENCE_SPEED_CENTER = 300.0   # px/s — sigmoid midpoint
CONFIDENCE_SPEED_SCALE = 50.0     # px/s — sigmoid steepness

# SNR quality gate
SNR_MIN_F_RATIO = 1.5  # below this, flag composite as unreliable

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
    confidence: object = None  # ndarray (T,) float32 in [0, 1], or None


@dataclass(frozen=True)
class SubCompositeTimeseries:
    """Sub-composite z-scored timeseries for all 8 sub-scores."""

    # Attention sub-composites
    dan: object  # ndarray (T,) float32
    van: object  # ndarray (T,) float32

    # Engagement sub-composites
    dmn: object  # ndarray (T,) float32 — DAN-corrected
    visual: object  # ndarray (T,) float32

    # Reward sub-composites
    vmpfc_ofc: object  # ndarray (T,) float32
    subcortical_proxy: object  # ndarray (T,) float32

    # Decision sub-composites
    dlpfc: object  # ndarray (T,) float32
    cingulate_medial: object  # ndarray (T,) float32

    timestamps: object  # ndarray (T,) float32

    # Optional laterality indices per composite (L-R)/(L+R)
    laterality: dict[str, object] | None = None  # {composite_name: ndarray (T,)}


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

    # Dwell normalization (Strategy C + A)
    excess_dwell_sec: float = 0.0  # actual - expected dwell
    height_normalized_dwell: float = 0.0  # dwell / (section_height / viewport_height)

    # Speed normalization
    z_speed: float = 0.0  # (section_speed - page_mean) / page_std
    low_confidence_speed: bool = False  # True if section < 200 px tall

    # Tiered pause events (replaces single bool)
    pause_events: list = field(default_factory=list)  # list[PauseEvent]

    # Structured revisit events (replaces single bool)
    revisit_events: list = field(default_factory=list)  # list[RevisitEvent]

    # Confound flags
    layout_shift_detected: bool = False  # True if section bbox shifted > 50 px
    sticky_header_px: int = 0  # height of detected sticky header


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
    # New fields (backward-compatible defaults)
    gaze_confidence: float = 1.0
    brain_confidence: float = 1.0
    scroll_confidence: float = 1.0
    section_type: str = "default"
    fusion_weights: dict = field(default_factory=dict)  # actual weights used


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
    # New fields (backward-compatible defaults)
    flow_components: dict = field(default_factory=dict)  # smoothness, momentum, recovery, cta_proximity
    score_partial: bool = False  # True when brain layer was unavailable
    fusion_metadata: dict = field(default_factory=dict)  # normalization params, weight rationale


# ---------------------------------------------------------------------------
# Data quality tracking (Plan 10 — synthetic-real data gap)
# ---------------------------------------------------------------------------


class DataQuality(Enum):
    """Quality tier for a pipeline layer's data source."""

    REAL_MODEL = "real_model"
    SYNTHETIC_CALIBRATED = "synthetic_calibrated"
    SYNTHETIC_RANDOM = "synthetic_random"
    MISSING = "missing"


QUALITY_WEIGHTS: dict[DataQuality, float] = {
    DataQuality.REAL_MODEL: 1.0,
    DataQuality.SYNTHETIC_CALIBRATED: 0.3,
    DataQuality.SYNTHETIC_RANDOM: 0.0,
    DataQuality.MISSING: 0.0,
}


@dataclass
class DataQualityInfo:
    """Per-layer data quality classification for a scan."""

    gaze: DataQuality = DataQuality.MISSING
    brain: DataQuality = DataQuality.MISSING
    scroll: DataQuality = DataQuality.MISSING
