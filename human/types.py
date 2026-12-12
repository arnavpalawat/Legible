"""Shared data types for the Human Benchmarking pipeline.

Canonical import path for all data models. Re-exports from capture/models.py
(Layer 1) and config.py (Layers 2–5) so downstream code can do:

    from human.types import Section, SectionSaliency, PageBehaviorCompilation
"""

from __future__ import annotations

# Layer 1 — Capture models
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

# Layer 2 — Foveacast types
from human.inference.foveacast_runner import TimeWindow

# Layer 3 — TRIBE + Brain types
from human.config import (
    AtlasInfo,
    AtlasName,
    BuyingSignal,
    CompositeName,
    CompositeTimeseries,
    ElementAttribution,
    EmotionTag,
    PageBehaviorReport,
    SectionBehaviorProfile,
    TribePrediction,
    WeakMoment,
    WeakMomentPattern,
)

# Layer 4 — Scroll types
from human.config import ScrollBehavior, ScrollSignal

# Layer 5 — Compilation types
from human.config import (
    PageBehaviorCompilation,
    SectionScores,
    UnifiedSectionProfile,
)

# Layer 2 analysis types
from human.analysis.saliency import SectionSaliency, WindowResult

# Recommendations
from human.analysis.recommendations import PageDiagnosis, Recommendation

__all__ = [
    # Layer 1
    "BoundingBox",
    "CaptureResult",
    "D1SectionAnalysis",
    "InteractiveElement",
    "PauseEvent",
    "RevisitEvent",
    "ScrollEntry",
    "Section",
    "SectionCrop",
    # Layer 2
    "TimeWindow",
    "SectionSaliency",
    "WindowResult",
    # Layer 3
    "AtlasInfo",
    "AtlasName",
    "BuyingSignal",
    "CompositeName",
    "CompositeTimeseries",
    "ElementAttribution",
    "EmotionTag",
    "PageBehaviorReport",
    "SectionBehaviorProfile",
    "TribePrediction",
    "WeakMoment",
    "WeakMomentPattern",
    # Layer 4
    "ScrollBehavior",
    "ScrollSignal",
    # Layer 5
    "PageBehaviorCompilation",
    "SectionScores",
    "UnifiedSectionProfile",
    # Recommendations
    "PageDiagnosis",
    "Recommendation",
]
