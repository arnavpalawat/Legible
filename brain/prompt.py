"""Render a frozen Snapshot + task into the chat prompt (docs/agent-brain.md §3).

Layout of the user turn:

    Task: <task>

    ## <section name>
    [A] button "Join monthly - $29/mo"
    [B] button "Join annual - $249/yr"
    text "Students save 50% with code STUDENT"

The assistant turn is forced to start with ``click(`` (action-first, §3).

Label tokenization (verified on the Qwen2.5 tokenizer, Dec 12):
    Qwen's BPE merges ``(`` with a following letter, so ``click(A)`` tokenizes
    as ``click`` | ``(A`` | ``)``. A bare ``A`` after a ``(`` token is therefore
    a non-canonical split the model almost never sees. All 52 of ``(A``..``(Z``
    and ``(a``..``(z`` are single tokens; digits are not merged (``(`` | ``1``)
    and only 0-9 would be single. So the scorer forces the text ``click``
    and reads the next token restricted to the merged ``(X`` tokens: the
    forced *text* is still ``click(``, it is just split across that boundary.
    ``pick_label_scheme`` re-checks this against whatever tokenizer is loaded
    and falls back to whole-action string scoring (§3) when single tokens run
    out.

Layout (§3): every item belongs to its innermost section (snapshot.py).
Sections nest by bounding-box containment (``section_parents``), so the page
is a tree: a pricing block holds one section per plan card, an FAQ holds one
per question. The page is rendered depth first in reading order: inside a
section, its own items and its child sections are ordered top to bottom,
then left to right (``reading_order``), so side-by-side cards read card by
card. A section gets a heading only if it holds items itself; nested
headings get one more ``#`` per level (``## Choose your plan`` then
``### Monthly``). When the walk returns from a child to the parent's own
items, the parent heading is repeated so no line reads as part of the
child. Items outside every human.capture section get a synthetic top-level
section at capture time (``## header``, ``## between A and B``,
``## footer``; snapshot.py), so the site nav reads first and the footer
last whatever the segmenter's thresholds. Only older snapshots still hold
items with no section; those render last under ``## Other``, as they were
scored.

Permutations (shuffle gate, §5). ``shuffled_permutation`` applies, by default:
  1. letters: all labels are reassigned over the clickable elements at random;
  2. clickables: inside each innermost section, the clickable elements are
     permuted among that section's own clickable slots (a button only swaps
     with buttons/links of the same card or FAQ item; a section with one
     clickable keeps it in place);
  3. sibling sections: child sections of the same parent section swap places
     as whole blocks (Monthly card vs Annual card). Top-level sections keep
     page order (header first, footer last).
Invariant under every permutation: the set of rendered lines, the section
each line is under, each element's own text next to its label, every text
line's slot within its section, and the order of top-level sections. What
moves: label letters, the order of clickables within one innermost section,
and the order of sibling sections. So a button never leaves its own card,
but the lines *around* the card can change (a card that moves first is now
read right after the parent's intro).
Neutralization (removal map, §6): an item's text is replaced by a baseline
(``blank`` -> ``""``, ``placeholder`` -> ``"Button"``/``"Link"``/``"Text"``...)
while its label, role, line and the candidate set stay unchanged.
"""

from __future__ import annotations

import random
import string
from dataclasses import dataclass, field
from typing import Any, Iterable, Literal

from brain.schema import Item, Snapshot, SnapshotSection

Baseline = Literal["blank", "placeholder"]
BASELINES: tuple[Baseline, ...] = ("blank", "placeholder")

SYSTEM_PROMPT = (
    "You are a shopping agent using a web page on behalf of a user. "
    "The page is listed one line per element. Clickable elements have an ID "
    "in square brackets, like [A]. Reply with exactly one action, "
    "click(ID), using the ID of the element you would click next to "
    "complete the task. Do not explain."
)

FORCED_TEXT = "click("

# Candidate label alphabets, in preference order. Every entry must be a
# single character so no label is a prefix of another.
DEFAULT_ALPHABET = list(string.ascii_uppercase) + list(string.ascii_lowercase)

_PLACEHOLDERS = {
    "button": "Button",
    "link": "Link",
    "input": "Input",
    "textbox": "Input",
    "checkbox": "Checkbox",
    "radio": "Option",
    "select": "Select",
    "combobox": "Select",
    "tab": "Tab",
    "menuitem": "Menu item",
    "heading": "Heading",
    "text": "Text",
    "img": "Image",
    "image": "Image",
}


def placeholder_for(item: Item) -> str:
    role = (item.role or "").lower()
    if role in _PLACEHOLDERS:
        return _PLACEHOLDERS[role]
    if item.kind == "text":
        return "Text"
    return role.capitalize() or "Element"


def neutral_text(item: Item, baseline: Baseline) -> str:
    if baseline == "blank":
        return ""
    if baseline == "placeholder":
        return placeholder_for(item)
    raise ValueError(f"unknown baseline {baseline!r}")


# ---------------------------------------------------------------------------
# Label scheme (verified against the live tokenizer)
# ---------------------------------------------------------------------------


@dataclass
class LabelScheme:
    """How labels are read off the model.

    mode "token": the assistant turn is ``forced_prefix`` and each label is
        exactly one next token, ``token_ids[label]``.
    mode "sequence": every label is scored as the whole string
        ``FORCED_TEXT + label + ")"`` after the assistant header (§3 fallback).
    """

    mode: Literal["token", "sequence"]
    labels: list[str]
    forced_prefix: str  # text appended after the assistant header
    token_ids: dict[str, int] = field(default_factory=dict)
    # Other single tokens that name the same label after the forced prefix,
    # e.g. "[J" when the page shows "[J]" and the model echoes that notation
    # ("click[J]"). Their probability is added to the label's (logsumexp).
    alt_token_ids: dict[str, list[int]] = field(default_factory=dict)

    def action_text(self, label: str) -> str:
        return f"{FORCED_TEXT}{label})"

    def action_texts(self, label: str) -> list[str]:
        """Every spelling that names ``label`` in sequence mode: ``click(XX)``,
        ``click[XX]`` and ``click([XX])``. The page shows labels as ``[XX]``
        and models echo that notation, alone or inside the parentheses
        (Qwen2.5-32B on designforge-pro put 0.32 on ``click([``, Dec 12).
        Same rule as ``alt_token_ids`` in token mode; the label's probability
        is the sum over spellings."""
        return [self.action_text(label), f"{FORCED_TEXT[:-1]}[{label}]", f"{FORCED_TEXT}[{label}])"]


def _probe_prompt(tokenizer) -> str:
    msgs = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "[A] button \"x\"\n[B] link \"y\""},
    ]
    return tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)


def single_token_labels(
    tokenizer, forced_prefix: str, alphabet: Iterable[str], open_: str = "(", close: str = ")"
) -> dict[str, int]:
    """Labels L for which ``forced_prefix`` + rest-of-``click(L)`` is exactly
    one token after the canonical tokenization of the forced prefix.

    Checked in the real position: after the assistant header, with ``)``
    following, so BPE merges across the boundary are caught.
    """
    head = _probe_prompt(tokenizer)
    base_ids = tokenizer(head + forced_prefix, add_special_tokens=False)["input_ids"]
    action_head = "click" + open_
    rest_of_forced = action_head[len(forced_prefix):]
    out: dict[str, int] = {}
    for label in alphabet:
        full = tokenizer(head + action_head + label + close, add_special_tokens=False)["input_ids"]
        if full[: len(base_ids)] != base_ids:
            continue
        new = full[len(base_ids):]
        if len(new) != 2:
            continue
        if tokenizer.decode([new[0]]) != rest_of_forced + label:
            continue
        if tokenizer.decode([new[1]]) != close:
            continue
        out[label] = new[0]
    return out


def pick_label_scheme(tokenizer, n_needed: int, alphabet: list[str] | None = None) -> LabelScheme:
    """Pick the label set for ``n_needed`` clickable elements.

    Tries forcing ``click(`` with a bare-letter next token, then forcing
    ``click`` with a merged ``(X`` next token. Uses the first that yields
    at least ``n_needed`` single-token labels; otherwise falls back to
    whole-action sequence scoring with two-letter labels.
    """
    alphabet = alphabet or DEFAULT_ALPHABET
    for forced in (FORCED_TEXT, FORCED_TEXT[:-1]):
        ids = single_token_labels(tokenizer, forced, alphabet)
        ordered = [l for l in alphabet if l in ids]
        if len(ordered) >= max(n_needed, 1):
            alts: dict[str, list[int]] = {}
            if forced == FORCED_TEXT[:-1]:
                # The page shows labels as "[X]", so a model may answer "click[X]".
                br = single_token_labels(tokenizer, forced, ordered, open_="[", close="]")
                alts = {l: [br[l]] for l in ordered if l in br and br[l] != ids[l]}
            return LabelScheme("token", ordered, forced, {l: ids[l] for l in ordered}, alts)
    upper = list(string.ascii_uppercase)
    two = [a + b for a in upper for b in upper]
    if n_needed > len(two):
        raise ValueError(f"too many clickable elements ({n_needed})")
    return LabelScheme("sequence", two, FORCED_TEXT)


# ---------------------------------------------------------------------------
# Page layout: section tree and reading order (pure geometry, no browser)
# ---------------------------------------------------------------------------

Box = tuple[float, float, float, float]  # x, y, width, height

# An item (or section) is "in" a section when that section covers at least
# this share of the best overlap any section has with it (items) or of its
# own area (sections). Overlap is human.capture's rule: intersection area.
CONTAIN_FRACTION = 0.9
LINE_CAP_PX = 48.0


def _area(b: Box) -> float:
    return max(b[2], 0.0) * max(b[3], 0.0)


def _overlap(a: Box, b: Box) -> float:
    """Intersection area, as ``human.capture.models.BoundingBox.overlap_area``."""
    dx = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    dy = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    if dx <= 0 or dy <= 0:
        return 0.0
    return dx * dy


def _size_key(s: SnapshotSection) -> tuple[float, int]:
    # Smaller = more inner. Near-identical boxes: the later index is inner.
    return (_area(s.bbox), -s.idx)


def innermost_section(bbox: Box, sections: Iterable[SnapshotSection]) -> int | None:
    """Index of the smallest section that contains *bbox*, or None.

    Candidates are the sections whose overlap with the box is within
    ``CONTAIN_FRACTION`` of the largest overlap (the section elements.py
    would pick); the smallest of them wins. A box spilling out of a card
    therefore stays with the outer section that really holds it.
    """
    scored = [(_overlap(bbox, s.bbox), s) for s in sections]
    best = max((o for o, _ in scored), default=0.0)
    if best <= 0:
        return None
    cands = [s for o, s in scored if o >= CONTAIN_FRACTION * best]
    return min(cands, key=_size_key).idx


def section_parents(sections: list[SnapshotSection]) -> dict[int, int | None]:
    """Parent link per section: the smallest larger section containing it.

    Synthetic sections (brain.snapshot) are always top level and never a
    parent: their box is just the union of the stray items they hold.
    """
    out: dict[int, int | None] = {}
    for s in sections:
        a = _area(s.bbox)
        best: SnapshotSection | None = None
        if a > 0 and not s.synthetic:
            for t in sections:
                if t.idx == s.idx or t.synthetic or _size_key(t) <= _size_key(s):
                    continue
                if _overlap(s.bbox, t.bbox) >= CONTAIN_FRACTION * a:
                    if best is None or _size_key(t) < _size_key(best):
                        best = t
        out[s.idx] = best.idx if best else None
    return out


def reading_order(entries: list[tuple[Box, Any]]) -> list[tuple[Box, Any]]:
    """Sort by y then x, treating boxes on the same visual line as one row.

    A box joins the current line when its top is above the vertical centre of
    the line's first box, so a 34px button at y=15 and a 17px link at y=23 in
    the same nav bar are ordered left to right. The centre uses at most
    ``LINE_CAP_PX`` of the box height, so one tall block cannot swallow a
    column.
    """
    rest = sorted(entries, key=lambda e: (e[0][1], e[0][0]))
    out: list[tuple[Box, Any]] = []
    line: list[tuple[Box, Any]] = []
    line_mid = float("-inf")
    for e in rest:
        b = e[0]
        if line and b[1] < line_mid:
            line.append(e)
            continue
        out.extend(sorted(line, key=lambda x: x[0][0]))
        line = [e]
        line_mid = b[1] + min(b[3], LINE_CAP_PX) / 2
    out.extend(sorted(line, key=lambda x: x[0][0]))
    return out


def _union(boxes: list[Box]) -> Box:
    x1 = min(b[0] for b in boxes)
    y1 = min(b[1] for b in boxes)
    x2 = max(b[0] + b[2] for b in boxes)
    y2 = max(b[1] + b[3] for b in boxes)
    return (x1, y1, x2 - x1, y2 - y1)


@dataclass
class SectionNode:
    """One section in the rendered tree. ``entries`` mixes the section's own
    items (``Item``) and its child sections (``SectionNode``), in reading
    order. ``idx`` None is the pseudo-section of unsectioned items."""

    idx: int | None
    entries: list[Any] = field(default_factory=list)
    box: Box = (0.0, 0.0, 0.0, 0.0)  # union of the subtree's item boxes

    @property
    def own_items(self) -> list[Item]:
        return [e for e in self.entries if isinstance(e, Item)]

    @property
    def children(self) -> list["SectionNode"]:
        return [e for e in self.entries if isinstance(e, SectionNode)]


def layout_items(
    items: list[Item], sections: list[SnapshotSection]
) -> list[SectionNode]:
    """Top-level section nodes (reading order), then the unsectioned node.

    Sections with no items anywhere in their subtree are dropped. An item
    whose ``section_idx`` names no known section becomes its own top-level
    section, as before.
    """
    parents = section_parents(sections)
    for it in items:
        if it.section_idx is not None and it.section_idx not in parents:
            parents[it.section_idx] = None
    own: dict[int, list[Item]] = {}
    loose: list[Item] = []
    for it in items:
        if it.section_idx is None:
            loose.append(it)
        else:
            own.setdefault(it.section_idx, []).append(it)
    kids: dict[int | None, list[int]] = {}
    for idx, par in parents.items():
        kids.setdefault(par, []).append(idx)

    def build(idx: int) -> SectionNode | None:
        children = [n for n in (build(k) for k in kids.get(idx, [])) if n is not None]
        mine = own.get(idx, [])
        if not mine and not children:
            return None
        node = SectionNode(idx)
        entries = [(it.bbox, it) for it in mine] + [(c.box, c) for c in children]
        node.entries = [e for _b, e in reading_order(entries)]
        node.box = _union([b for b, _e in entries])
        return node

    roots = [n for n in (build(k) for k in kids.get(None, [])) if n is not None]
    out = [n for _b, n in reading_order([(n.box, n) for n in roots])]
    if loose:
        out.append(SectionNode(None, [e for _b, e in reading_order([(i.bbox, i) for i in loose])]))
    return out


def _flatten(nodes: list[SectionNode]) -> list[Item]:
    out: list[Item] = []
    for n in nodes:
        for e in n.entries:
            if isinstance(e, SectionNode):
                out.extend(_flatten([e]))
            else:
                out.append(e)
    return out


def ordered_items(items: list[Item], sections: list[SnapshotSection]) -> list[Item]:
    """*items* in rendered reading order: depth first over the section tree."""
    return _flatten(layout_items(items, sections))


def heading_paths(snapshot: Snapshot) -> dict[str, list[int]]:
    """ref -> the headed sections an item sits under, outermost first.

    A section is headed when it holds rendered items itself; wrapper
    sections that only hold other sections get no heading line.
    """
    items = rendered_items(snapshot)
    headed = {i.section_idx for i in items if i.section_idx is not None}
    parents = section_parents(snapshot.sections)
    out: dict[str, list[int]] = {}
    for it in items:
        path: list[int] = []
        cur = it.section_idx
        seen: set[int] = set()
        while cur is not None and cur not in seen:
            seen.add(cur)
            if cur in headed:
                path.append(cur)
            cur = parents.get(cur)
        out[it.ref] = path[::-1]
    return out


# ---------------------------------------------------------------------------
# Permutations
# ---------------------------------------------------------------------------


@dataclass
class Permutation:
    """Label assignment and render order for one rendering of a snapshot."""

    label_of: dict[str, str]  # clickable ref -> label
    order: list[str]  # refs of all rendered items, in render order
    seed: int | None = None

    @property
    def ref_of(self) -> dict[str, str]:
        return {l: r for r, l in self.label_of.items()}


def rendered_items(snapshot: Snapshot) -> list[Item]:
    """Items shown to the model: visible ones."""
    return [i for i in snapshot.items if i.visible]


def layout(snapshot: Snapshot) -> list[SectionNode]:
    """The rendered section tree of *snapshot* (see module docstring)."""
    return layout_items(rendered_items(snapshot), snapshot.sections)


def _labelled(order: list[str], snapshot: Snapshot, labels: list[str]) -> list[str]:
    clickable_refs = {i.ref for i in snapshot.items if i.clickable}
    clickable = [r for r in order if r in clickable_refs]
    if len(clickable) > len(labels):
        raise ValueError(f"{len(clickable)} clickable elements but only {len(labels)} labels")
    return clickable


def identity_permutation(snapshot: Snapshot, labels: list[str]) -> Permutation:
    order = [i.ref for i in _flatten(layout(snapshot))]
    clickable = _labelled(order, snapshot, labels)
    return Permutation({r: labels[n] for n, r in enumerate(clickable)}, order, None)


def _shuffle_node(
    node: SectionNode, rng: random.Random, clickables: bool, siblings: bool
) -> SectionNode:
    entries = list(node.entries)
    if clickables:
        slots = [n for n, e in enumerate(entries) if isinstance(e, Item) and e.clickable]
        moved = [entries[n] for n in slots]
        rng.shuffle(moved)
        for n, e in zip(slots, moved):
            entries[n] = e
    if siblings and node.idx is not None:
        slots = [n for n, e in enumerate(entries) if isinstance(e, SectionNode)]
        moved = [entries[n] for n in slots]
        rng.shuffle(moved)
        for n, e in zip(slots, moved):
            entries[n] = e
    entries = [
        _shuffle_node(e, rng, clickables, siblings) if isinstance(e, SectionNode) else e
        for e in entries
    ]
    return SectionNode(node.idx, entries, node.box)


def shuffled_permutation(
    snapshot: Snapshot,
    labels: list[str],
    seed: int,
    shuffle_clickables: bool = True,
    shuffle_sections: bool = True,
) -> Permutation:
    """A seeded shuffle for the gate (§5). Labels are always reassigned at
    random. ``shuffle_clickables``: permute clickables within their own
    innermost section. ``shuffle_sections``: permute sibling sections under
    a common parent section (not top-level sections)."""
    rng = random.Random(seed)
    nodes = [_shuffle_node(n, rng, shuffle_clickables, shuffle_sections) for n in layout(snapshot)]
    order = [i.ref for i in _flatten(nodes)]
    clickable = _labelled(order, snapshot, labels)
    pool = list(labels[: len(clickable)])
    rng.shuffle(pool)
    return Permutation(dict(zip(clickable, pool)), order, seed)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


@dataclass
class Rendered:
    messages: list[dict]  # system + user, without the assistant turn
    page_text: str
    label_of: dict[str, str]  # clickable ref -> label
    permutation: Permutation

    @property
    def ref_of(self) -> dict[str, str]:
        return {l: r for r, l in self.label_of.items()}


def _quote(text: str) -> str:
    t = " ".join((text or "").split())  # collapse whitespace / newlines
    return '"' + t.replace('"', "'") + '"'


def render_page(
    snapshot: Snapshot,
    permutation: Permutation,
    neutralize: Iterable[str] | None = None,
    baseline: Baseline | None = None,
    text_override: dict[str, str | None] | None = None,
) -> str:
    """Page lines grouped under section headings.

    ``neutralize``: refs whose text becomes the ``baseline`` neutral text.
    ``text_override``: ref -> replacement text; ``None`` drops a *text* line
        entirely (a real page edit, used by the hero minimal pair). Clickable
        elements can never be dropped, so the candidate set stays fixed.
    """
    neutralize = set(neutralize or ())
    if neutralize and baseline is None:
        raise ValueError("neutralize given without a baseline")
    text_override = text_override or {}
    by_ref = {i.ref: i for i in rendered_items(snapshot)}
    names = {s.idx: s.name for s in snapshot.sections}
    paths = heading_paths(snapshot)
    lines: list[str] = []
    current: list[int] | None = None
    for ref in permutation.order:
        it = by_ref[ref]
        path = paths[ref]
        if path != current:
            if lines:
                lines.append("")
            if not path:
                lines.append("## Other")
            else:
                k = 0
                while current and k < min(len(path), len(current)) and path[k] == current[k]:
                    k += 1
                # Returning from a child to its parent's own items: repeat the
                # parent heading so these lines do not read as the child's.
                start = k if k < len(path) else len(path) - 1
                for depth in range(start, len(path)):
                    idx = path[depth]
                    lines.append("#" * (depth + 2) + " " + names.get(idx, f"Section {idx}"))
            current = path
        text = it.text
        if ref in text_override:
            if text_override[ref] is None:
                if it.clickable:
                    raise ValueError(f"cannot drop clickable element {ref}")
                continue
            text = text_override[ref]
        if ref in neutralize:
            text = neutral_text(it, baseline)  # type: ignore[arg-type]
        if it.clickable:
            lines.append(f"[{permutation.label_of[ref]}] {it.role} {_quote(text)}")
        else:
            lines.append(f"{it.role or 'text'} {_quote(text)}")
    return "\n".join(lines)


def render(
    snapshot: Snapshot,
    task: str,
    permutation: Permutation,
    neutralize: Iterable[str] | None = None,
    baseline: Baseline | None = None,
    text_override: dict[str, str | None] | None = None,
) -> Rendered:
    page = render_page(snapshot, permutation, neutralize, baseline, text_override)
    user = f"Task: {task}\n\nPage:\n{page}\n\nWhich element do you click?"
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]
    return Rendered(messages, page, dict(permutation.label_of), permutation)


def prompt_text(tokenizer, rendered: Rendered, assistant_prefix: str) -> str:
    """Full chat text with the assistant turn opened and forced to
    ``assistant_prefix``."""
    head = tokenizer.apply_chat_template(
        rendered.messages, tokenize=False, add_generation_prompt=True
    )
    return head + assistant_prefix
