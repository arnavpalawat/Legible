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

Permutations (shuffle gate, §5): a permutation reassigns the label letters
over the clickable elements at random and shuffles the order of the
clickable elements among the clickable slots *within each section*. Text
blocks keep their lines and sections keep their order, so the content a
button sits next to is unchanged while its letter and list position move.

Neutralization (removal map, §6): an item's text is replaced by a baseline
(``blank`` -> ``""``, ``placeholder`` -> ``"Button"``/``"Link"``/``"Text"``...)
while its label, role, line and the candidate set stay unchanged.
"""

from __future__ import annotations

import random
import string
from dataclasses import dataclass, field
from typing import Iterable, Literal

from brain.schema import Item, Snapshot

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
    """Items shown to the model: visible ones, in reading order."""
    return [i for i in snapshot.items if i.visible]


def _section_order(snapshot: Snapshot, items: list[Item]) -> list[int | None]:
    """Section keys in display order: snapshot.sections order, then any
    section index only items mention, then None (unsectioned) last."""
    order: list[int | None] = [s.idx for s in snapshot.sections]
    for it in items:
        if it.section_idx not in order and it.section_idx is not None:
            order.append(it.section_idx)
    order.append(None)
    return order


def _grouped(snapshot: Snapshot) -> list[tuple[int | None, list[Item]]]:
    items = rendered_items(snapshot)
    groups: list[tuple[int | None, list[Item]]] = []
    for key in _section_order(snapshot, items):
        members = [i for i in items if i.section_idx == key]
        if members:
            groups.append((key, members))
    return groups


def identity_permutation(snapshot: Snapshot, labels: list[str]) -> Permutation:
    order = [i.ref for _, members in _grouped(snapshot) for i in members]
    clickable = [r for r in order if _item(snapshot, r).clickable]
    if len(clickable) > len(labels):
        raise ValueError(f"{len(clickable)} clickable elements but only {len(labels)} labels")
    return Permutation({r: labels[n] for n, r in enumerate(clickable)}, order, None)


def shuffled_permutation(snapshot: Snapshot, labels: list[str], seed: int) -> Permutation:
    rng = random.Random(seed)
    order: list[str] = []
    for _, members in _grouped(snapshot):
        slots = [n for n, i in enumerate(members) if i.clickable]
        moved = [members[n] for n in slots]
        rng.shuffle(moved)
        out = list(members)
        for n, it in zip(slots, moved):
            out[n] = it
        order.extend(i.ref for i in out)
    clickable = [r for r in order if _item(snapshot, r).clickable]
    if len(clickable) > len(labels):
        raise ValueError(f"{len(clickable)} clickable elements but only {len(labels)} labels")
    pool = list(labels[: len(clickable)])
    rng.shuffle(pool)
    return Permutation(dict(zip(clickable, pool)), order, seed)


def _item(snapshot: Snapshot, ref: str) -> Item:
    for it in snapshot.items:
        if it.ref == ref:
            return it
    raise KeyError(ref)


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
    lines: list[str] = []
    current: object = object()
    for ref in permutation.order:
        it = by_ref[ref]
        if it.section_idx != current:
            current = it.section_idx
            if lines:
                lines.append("")
            if it.section_idx is None:
                lines.append("## Other")
            else:
                lines.append(f"## {names.get(it.section_idx, f'Section {it.section_idx}')}")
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
