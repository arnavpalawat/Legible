"""The suggestion contract shared by the human side and the agent side.

Each side runs its own pipeline and emits Findings (a problem one side measured, at a spot on the page).
Only this package is shared: it merges findings about the same spot and the same issue into ONE
Suggestion, which says who it affects (human, agent or both) and keeps each side's evidence separate.
See docs/suggestions.md.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Literal

SCHEMA_VERSION = "1.0"

Side = Literal["human", "agent"]
Severity = Literal["critical", "warning", "info"]
# How the evidence was produced, so the UI words it honestly (project-context §7):
#   prediction   - a model's prediction about people (Foveacast gaze, TRIBE brain response). Not measured on real people.
#   behavior     - what an agent actually did in benchmark runs (Claude, any closed model).
#   intervention - we changed the page and measured the change (brain removal/edit test on Qwen, or a before/after rerun).
#   heuristic    - a rule checked the page's structure (counts, positions), no model of people or agents.
Claim = Literal["heuristic", "prediction", "behavior", "intervention"]

# Shared issue types. Both sides map their own detections onto these; merging only joins findings of the same type.
IssueType = Literal[
    "cta_unclear",            # the action to take, or which button is which, isn't clear
    "plans_hard_to_compare",  # plans / variants are hard to tell apart or compare
    "price_unclear",          # price, billing period or total is unclear or far from the action
    "key_info_hidden",        # information needed for the decision is missing, hidden or not noticed
    "trust_missing",          # trust signals (reviews, guarantees, refunds) missing or unseen near the decision
    "checkout_friction",      # too many steps or detours between choosing and checkout
    "attention_hierarchy",    # visual hierarchy pulls attention away from what matters
    "agent_access",           # agents can't reach the store's data or actions at all (no tools, tool errors)
    "other",
]
ISSUE_TYPES: tuple[str, ...] = IssueType.__args__  # type: ignore[attr-defined]


@dataclass
class Anchor:
    """Where on the page. Both sides use page CSS pixels: x, y, width, height from the top-left of the full page."""

    page_url: str
    bbox: tuple[float, float, float, float] | None = None  # None = page-level
    section_name: str = ""
    element_text: str = ""  # visible text of the element, if the finding is about one element

    @classmethod
    def from_dict(cls, d: dict) -> "Anchor":
        bbox = d.get("bbox")
        return cls(
            page_url=d["page_url"],
            bbox=tuple(bbox) if bbox else None,  # type: ignore[arg-type]
            section_name=d.get("section_name", ""),
            element_text=d.get("element_text", ""),
        )


@dataclass
class Finding:
    """One problem one side found. Each side builds these in its own code; nothing here reads the other side's data."""

    finding_id: str  # stable, side-prefixed, e.g. "human:foveacast.banner_blindness:3" or "agent:wrong_plan:glowup/cheapest"
    side: Side
    issue: str  # one of ISSUE_TYPES
    title: str  # short headline, the side's own words
    detail: str  # what was seen, one or two sentences
    severity: Severity
    claim: Claim
    source: str  # producer, e.g. "foveacast", "tribe", "d1_rule", "bench", "brain"
    anchor: Anchor
    evidence: dict = field(default_factory=dict)  # side-specific numbers; the UI shows `summary`, the rest is for drill-down
    summary: str = ""  # one line the UI shows as this side's evidence, e.g. "Claude picked the wrong plan in 6 of 10 runs"
    fix: str = ""  # this side's own concrete fix, if it has one (a visible page change)
    confidence: float = 1.0  # 0-1

    @classmethod
    def from_dict(cls, d: dict) -> "Finding":
        d = dict(d)
        d["anchor"] = Anchor.from_dict(d["anchor"])
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Verification:
    """A before/after check of the fix: rate of the problem on the original page, with the fix, and with a control edit."""

    metric: str  # e.g. "wrong-plan rate, Claude Sonnet 5.5, browser"
    before: float
    after: float
    control: float | None = None
    n: int = 0  # runs per variant


@dataclass
class Suggestion:
    suggestion_id: str
    issue: str
    title: str
    fix: str  # the ONE visible page change to make
    affects: list[Side]  # ["human"], ["agent"] or ["human", "agent"]
    severity: Severity
    priority: int  # 0-100, higher first
    anchor: Anchor
    why: dict[str, list[str]] = field(default_factory=dict)  # side -> evidence summaries, kept separate
    finding_ids: list[str] = field(default_factory=list)
    verified: Verification | None = None


@dataclass
class SuggestionReport:
    page_url: str
    generated_at: str
    suggestions: list[Suggestion] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)  # every input finding, for drill-down
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "SuggestionReport":
        def sugg(x: dict) -> Suggestion:
            x = dict(x)
            x["anchor"] = Anchor.from_dict(x["anchor"])
            x["verified"] = Verification(**x["verified"]) if x.get("verified") else None
            return Suggestion(**{k: v for k, v in x.items() if k in Suggestion.__dataclass_fields__})

        return cls(page_url=d["page_url"], generated_at=d.get("generated_at", ""),
                   suggestions=[sugg(x) for x in d.get("suggestions", [])],
                   findings=[Finding.from_dict(x) for x in d.get("findings", [])],
                   schema_version=d.get("schema_version", SCHEMA_VERSION))
