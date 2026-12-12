"""UX problem detection registry.

Each detection module exposes a ``detect_all()`` function that returns a list
of :class:`UxDetection` instances.  The integration layer
(:func:`human.analysis.recommendations.diagnose_page_v2`) collects results
from all modules and merges them into the final :class:`PageDiagnosis`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Literal

# Sources that can produce a detection.
DetectionSource = Literal[
    "foveacast", "d1_rule", "d1_semantic", "cross_model",
    "tribe", "tribe_cross", "scroll",
]


@dataclass
class UxDetection:
    """A single detected UX problem.

    Fields
    ------
    detection_id : str
        Stable machine key, e.g. ``"foveacast.banner_blindness"``.
    title : str
        Human-readable headline shown in the report.
    description : str
        Explanation of the problem and suggested fix direction.
    severity : {"critical", "warning", "info"}
        Urgency level for sorting and display.
    category : str
        Grouping key (e.g. ``"visual_hierarchy"``, ``"trust"``, ``"engagement"``).
    source : DetectionSource
        Which model/module produced this detection.
    section_idx : int | None
        Index of the affected section, or ``None`` for page-level issues.
    metric : str
        Supporting metric string, e.g. ``"entropy=0.85, focus_ratio=0.72"``.
    confidence : float
        0–1 confidence in the detection (1 = certain).
    """

    detection_id: str
    title: str
    description: str
    severity: Literal["critical", "warning", "info"]
    category: str
    source: DetectionSource
    section_idx: int | None = None
    metric: str = ""
    confidence: float = 1.0


# Type alias for detection functions used by the registry.
DetectionFn = Callable[..., list[UxDetection]]
