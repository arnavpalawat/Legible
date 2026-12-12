"""Merge findings from both sides into one ranked list of suggestions.

Two findings become one suggestion when they are on the same page, have the same issue type, and point at the
same spot: same element text, overlapping boxes, or one box's center inside the other (an element inside a
section). A page-level finding (no box, no element) joins the single located group of its issue on that page,
if there is exactly one; otherwise it stands alone. Each side's evidence stays separate in `why`.

One cross-issue join (RELATED): people find plans hard to compare in a section, and an AI shopper picked the
wrong plan inside that section because a deciding fact was hidden or the buttons were identical. That is one
problem with one fix (show what differs on each plan), so the agent group joins the human one.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from suggest.schema import ISSUE_TYPES, Anchor, Finding, Suggestion, SuggestionReport, Verification

# Neutral headline and default fix per issue, used when a group has findings from both sides or no side gave a fix.
ISSUE_TEXT: dict[str, tuple[str, str]] = {
    "cta_unclear": ("The next step isn't clear", "Label each action with what it does and what it's for, e.g. the plan name on each buy button."),
    "plans_hard_to_compare": ("Plans are hard to tell apart", "Put the deciding difference (who it's for, what's included) at the top of each plan, in the same place on every card."),
    "price_unclear": ("The price isn't clear", "Show the full price and billing period next to the buy button, e.g. the yearly total beside a per-month price."),
    "key_info_hidden": ("Key information is easy to miss", "Move the fact people need to decide into visible text near the choice, not behind a toggle or below the fold."),
    "trust_missing": ("Trust signals are missing near the decision", "Put reviews, guarantees or refund terms next to the buy button."),
    "checkout_friction": ("Too many steps to check out", "Cut the steps between choosing a plan and the checkout link."),
    "attention_hierarchy": ("Attention goes to the wrong place", "Make the main choice and action the most prominent things on the page."),
    "agent_access": ("AI shoppers can't reach the store", "Connect a store MCP so agents can list products and get checkout links."),
    "other": ("Issue", ""),
}

_SEV = {"critical": 3, "warning": 2, "info": 1}
_SEV_NAME = {3: "critical", 2: "warning", 1: "info"}
_CLAIM_RANK = {"intervention": 3, "behavior": 2, "prediction": 1, "heuristic": 0}


def page_key(url: str) -> str:
    """Same page regardless of scheme, www, trailing slash, query or fragment."""
    try:
        p = urlsplit(url if "//" in url else "//" + url)
        port_n = p.port
    except ValueError:  # malformed URL: compare it as plain text rather than crash
        return url.strip().lower().rstrip("/")
    host = (p.hostname or "").removeprefix("www.")
    port = f":{port_n}" if port_n and port_n not in (80, 443) else ""
    return host + port + (p.path.rstrip("/") or "")


def _norm_text(t: str) -> str:
    return re.sub(r"\s+", " ", t).strip().lower()


def _located(a: Anchor) -> bool:
    return a.bbox is not None or bool(_norm_text(a.element_text))


def _center_in(inner, outer) -> bool:
    cx, cy = inner[0] + inner[2] / 2, inner[1] + inner[3] / 2
    return outer[0] <= cx <= outer[0] + outer[2] and outer[1] <= cy <= outer[1] + outer[3]


def _iou(a, b) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a[2] * a[3] + b[2] * b[3] - inter
    return inter / union if union > 0 else 0.0


def overlaps(a: Anchor, b: Anchor, iou: float = 0.2) -> bool:
    """Same element: same text, or boxes that overlap a lot."""
    ta, tb = _norm_text(a.element_text), _norm_text(b.element_text)
    if ta and ta == tb:
        return True
    return a.bbox is not None and b.bbox is not None and _iou(a.bbox, b.bbox) >= iou


def contains(a: Anchor, b: Anchor) -> bool:
    """One box's center inside the other (e.g. a button inside a section)."""
    return a.bbox is not None and b.bbox is not None and (_center_in(a.bbox, b.bbox) or _center_in(b.bbox, a.bbox))


def same_spot(a: Anchor, b: Anchor, iou: float = 0.2) -> bool:
    return overlaps(a, b, iou) or contains(a, b)


def _groups(findings: list[Finding]) -> list[list[Finding]]:
    by_key: dict[tuple[str, str], list[Finding]] = {}
    for f in findings:
        by_key.setdefault((page_key(f.anchor.page_url), f.issue), []).append(f)
    out: list[list[Finding]] = []
    for fs in by_key.values():
        located = [f for f in fs if _located(f.anchor)]
        loose = [f for f in fs if not _located(f.anchor)]
        parent = list(range(len(located)))

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        n = len(located)
        for i in range(n):
            for j in range(i + 1, n):
                if overlaps(located[i].anchor, located[j].anchor):
                    parent[find(i)] = find(j)
        # Containment (a section around a button) joins two groups only when each is the other's ONLY containment
        # neighbour, so one big box can't bridge two different buttons into one suggestion.
        roots = sorted({find(i) for i in range(n)})
        members = {r: [i for i in range(n) if find(i) == r] for r in roots}
        neigh = {r: {q for q in roots if q != r and any(contains(located[i].anchor, located[j].anchor)
                                                         for i in members[r] for j in members[q])} for r in roots}
        for r in roots:
            if len(neigh[r]) == 1:
                (q,) = neigh[r]
                if neigh[q] == {r}:
                    parent[find(r)] = find(q)
        clusters: dict[int, list[Finding]] = {}
        for i, f in enumerate(located):
            clusters.setdefault(find(i), []).append(f)
        groups = list(clusters.values())
        if len(groups) == 1:
            groups[0].extend(loose)
        elif loose:
            groups.append(loose)  # page-level findings of this issue, together
        out.extend(groups)
    return out


def _best_anchor(fs: list[Finding]) -> Anchor:
    def key(f: Finding):
        a = f.anchor
        area = a.bbox[2] * a.bbox[3] if a.bbox else float("inf")
        return (0 if _norm_text(a.element_text) else 1, 0 if a.bbox else 1, area)

    return min(fs, key=key).anchor


def _strength(f: Finding):
    return (_CLAIM_RANK.get(f.claim, 0), _SEV.get(f.severity, 0), f.confidence)


def _verification(fs: list[Finding]) -> Verification | None:
    for f in sorted(fs, key=_strength, reverse=True):
        v = f.evidence.get("verification") if isinstance(f.evidence, dict) else None
        if v:
            return Verification(**{k: v[k] for k in ("metric", "before", "after", "control", "n") if k in v})
    return None


def _priority(fs: list[Finding], sides: list[str], verified: Verification | None) -> int:
    p = 20 * max(_SEV.get(f.severity, 1) for f in fs)
    if len(sides) == 2:
        p += 20  # both humans and agents hit it
    if any(f.claim in ("behavior", "intervention") for f in fs):
        p += 10  # measured, not only predicted
    p += min(10, 2 * (len(fs) - 1))
    if (verified and verified.control is not None and verified.after < verified.before
            and verified.before - verified.control < (verified.before - verified.after) / 2):
        p += 10  # the fix was tested, worked, and a same-size control edit didn't do as well
    return min(100, p)


def to_suggestion(fs: list[Finding], idx: int) -> Suggestion:
    fs = sorted(fs, key=_strength, reverse=True)
    issue = fs[0].issue
    sides = sorted({f.side for f in fs}, key=["human", "agent"].index)
    headline, default_fix = ISSUE_TEXT.get(issue, ISSUE_TEXT["other"])
    title = headline if len(sides) == 2 or issue == "other" and not fs[0].title else fs[0].title
    fix = next((f.fix for f in fs if f.fix), default_fix)
    why: dict[str, list[str]] = {}
    for f in fs:
        why.setdefault(f.side, []).append(f.summary or f.title)
    verified = _verification(fs)
    return Suggestion(
        suggestion_id=f"s{idx}:{issue}",
        issue=issue,
        title=title,
        fix=fix,
        affects=sides,  # type: ignore[arg-type]
        severity=_SEV_NAME[max(_SEV.get(f.severity, 1) for f in fs)],  # type: ignore[arg-type]
        priority=_priority(fs, sides, verified),
        anchor=_best_anchor(fs),
        why=why,
        finding_ids=[f.finding_id for f in fs],
        verified=verified,
    )


# human issue -> agent issues that are the same problem when the agent's spot lies inside the human's section.
RELATED: dict[str, set[str]] = {"plans_hard_to_compare": {"key_info_hidden", "cta_unclear"}}


def _join_related(groups: list[list[Finding]]) -> list[list[Finding]]:
    """Join agent-only groups into the one human-only group of a RELATED issue whose box contains them."""
    def only(g, side):
        return all(f.side == side for f in g)

    def center_in_any(inner_g, outer_g):
        return any(i.anchor.bbox and o.anchor.bbox and _center_in(i.anchor.bbox, o.anchor.bbox)
                   for i in inner_g for o in outer_g)

    humans = [g for g in groups if only(g, "human") and g[0].issue in RELATED]
    joined: set[int] = set()
    for ai, ag in enumerate(groups):
        if not only(ag, "agent"):
            continue
        hosts = [h for h in humans if ag[0].issue in RELATED[h[0].issue]
                 and page_key(h[0].anchor.page_url) == page_key(ag[0].anchor.page_url) and center_in_any(ag, h)]
        if len(hosts) == 1:  # exactly one human section around it, so no big box bridges two sections
            hosts[0].extend(ag)
            joined.add(ai)
    return [g for i, g in enumerate(groups) if i not in joined]


def merge(findings: list[Finding]) -> list[Suggestion]:
    bad = sorted({f.issue for f in findings} - set(ISSUE_TYPES))
    if bad:
        raise ValueError(f"unknown issue types: {bad}; use one of {ISSUE_TYPES}")
    groups = sorted(_join_related(_groups(findings)), key=lambda g: min(f.finding_id for f in g))
    sugg = [to_suggestion(g, i) for i, g in enumerate(groups)]
    sugg.sort(key=lambda s: (-s.priority, s.suggestion_id))
    return sugg


def build_report(page_url: str, human: list[Finding], agent: list[Finding]) -> SuggestionReport:
    """One report per page. The two lists come from each side's own pipeline."""
    findings = [f for f in human + agent if page_key(f.anchor.page_url) == page_key(page_url)]
    return SuggestionReport(
        page_url=page_url,
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        suggestions=merge(findings),
        findings=findings,
    )
