"""Shared contract for the agent brain (docs/agent-brain.md v2).

Every brain module imports from here. stdlib only.

Flow: Snapshot (frozen page) -> scorer (option odds, margin) -> shuffle gate
-> removal map (delta_margin per item) -> BrainResult (JSON + cool PNG).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

ItemKind = Literal["element", "text"]


@dataclass
class Item:
    """One line the model reads: a clickable element or a text block."""

    ref: str  # stable id, e.g. "el:3" or "text:2:1" (section 2, block 1)
    kind: ItemKind
    role: str  # "button", "link", "input", "heading", "text", ...
    text: str
    bbox: tuple[float, float, float, float]  # x, y, width, height (page px)
    section_idx: int | None
    clickable: bool  # True only for kind == "element"
    visible: bool = True


@dataclass
class SnapshotSection:
    idx: int
    name: str
    bbox: tuple[float, float, float, float]
    parent: int | None = None  # enclosing section idx (e.g. a plan card's pricing section)
    # Made by brain.snapshot for items outside every human.capture section
    # ("header", "between A and B", "footer"). Always top level, never a parent.
    synthetic: bool = False


@dataclass
class Snapshot:
    """A frozen page. Built from human.capture's CaptureResult + text blocks."""

    snapshot_id: str
    url: str
    screenshot_path: str
    page_size: tuple[int, int]  # width, height of the screenshot in px
    sections: list[SnapshotSection]
    items: list[Item]  # in reading order (top to bottom)

    def clickable(self) -> list[Item]:
        return [i for i in self.items if i.clickable]


@dataclass
class Candidate:
    ref: str
    label: str  # the single-token ID shown to the model, e.g. "C"
    logp: float  # log-prob over valid labels (renormalized)
    p: float


@dataclass
class Scored:
    """Result of one forward pass on one rendering of the page."""

    candidates: list[Candidate]  # sorted, best first
    valid_mass: float  # raw prob mass on valid labels before renormalizing
    choice: str  # ref
    runner_up: str  # ref
    margin: float  # logp(choice) - logp(runner_up), nats


@dataclass
class ShuffleGate:
    k: int
    consistent: int  # shuffles whose choice is the same content (ref)
    passed: bool


@dataclass
class ItemEffect:
    ref: str
    kind: ItemKind
    section_idx: int | None
    bbox: tuple[float, float, float, float]
    delta_margin: dict[str, float]  # baseline name -> mean change in margin (nats)
    own_label: bool  # True if this is the chosen element itself
    rank: int = 0  # 1 = largest |effect|
    signal: bool = False  # |effect| above the noise threshold (see removal.py)
    std_err: float = 0.0
    std_shuffles: float = 0.0
    baseline_gap: float = 0.0  # |blank - placeholder|
    n_used: int = 0  # shuffles used
    low_valid_mass: int = 0  # neutralized renderings with valid_mass < 0.8


@dataclass
class SectionEffect:
    section_idx: int
    section_name: str
    effect: float  # sum of |effect| over the section's CONTEXT items that are signal (own label excluded)


@dataclass
class Hero:
    edit: str
    target_ref: str
    flipped: bool
    new_choice: str | None
    delta_margin: float
    rank: int
    control_ref: str | None
    control_flipped: bool | None
    flips: int = 0
    eligible: int = 0  # shuffles whose unedited choice was the original choice
    k: int = 0
    new_choice_counts: dict = field(default_factory=dict)


@dataclass
class BrainRecommendation:
    """Mirrors human.analysis.recommendations.Recommendation."""

    title: str
    description: str
    severity: Literal["critical", "warning", "info"]
    category: str = "agent_decision"
    section_idx: int | None = None
    metric: str = ""


@dataclass
class BrainResult:
    snapshot_id: str
    url: str
    screenshot: str
    task: str
    model: str
    map_type: str = "agent_brain"
    choice: str = ""
    runner_up: str = ""
    valid_mass: float = 0.0
    hesitation_margin: float = 0.0
    shuffle_gate: ShuffleGate | None = None
    candidates: list[Candidate] = field(default_factory=list)
    elements: list[ItemEffect] = field(default_factory=list)
    sections: list[SectionEffect] = field(default_factory=list)
    effect_focus: float = 0.0  # top item's share of total |effect|
    effect_hotspots: int = 0  # items whose |effect| is well above the rest
    hero: Hero | None = None
    transfer: dict = field(default_factory=dict)
    recommendations: list[BrainRecommendation] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
