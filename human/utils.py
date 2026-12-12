"""Backward-compatibility re-exports and shared utilities.

Keeps older import paths working while the canonical types live in
``human.types`` and ``human.config``.
"""

from __future__ import annotations

# Re-export the full pipeline entry point.
from human.visualization.report import generate_report, export_json

# Re-export commonly used types.
from human.types import (
    BoundingBox,
    CaptureResult,
    InteractiveElement,
    PageBehaviorCompilation,
    PageDiagnosis,
    Recommendation,
    Section,
    SectionCrop,
    SectionSaliency,
    UnifiedSectionProfile,
)

__all__ = [
    "generate_report",
    "export_json",
    "BoundingBox",
    "CaptureResult",
    "InteractiveElement",
    "PageBehaviorCompilation",
    "PageDiagnosis",
    "Recommendation",
    "Section",
    "SectionCrop",
    "SectionSaliency",
    "UnifiedSectionProfile",
]
