"""The agent brain map: removal, not gradients (docs/agent-brain.md §6, §7).

For every rendered item (clickable elements and text blocks) its text is
neutralized with each baseline (``blank``, ``placeholder``) while its label,
role, line and the candidate set stay fixed, then the page is re-scored under
every shuffle from the gate.

    d[k, b] = (logp_k'(choice) - logp_k'(runner_up)) - (logp_k(choice) - logp_k(runner_up))
    delta_margin[b] = mean over used shuffles k of d[k, b]

where choice / runner_up are the unshuffled choice and runner-up (by ref),
k is the unperturbed scoring under shuffle k and k' the neutralized one.
Negative = the item's text supported the choice over the runner-up;
positive = it worked against it. Units: nats. A shuffle is *used* only if the
unperturbed rendering under it kept valid_mass >= 0.8 (§4). Neutralized
renderings are not filtered (neutralizing the chosen element's own text often
sends mass off the option list, which is the effect being measured); each
item records how many of its neutralized renderings fell below 0.8
(``low_valid_mass``).

An item's effect is the mean over baselines (= mean over used shuffles of the
per-shuffle baseline mean d_k). Noise per item:

    std_shuffles = sample std of d_k over used shuffles
    baseline_gap = |delta_margin[blank] - delta_margin[placeholder]|
    std_err      = sqrt(std_shuffles**2 / n_used + (baseline_gap / 2)**2)
    signal       = n_used >= 2 and |effect| > max(threshold_nats, 2 * std_err)

threshold_nats defaults to 1.0 (a 1-nat move = odds change of e:1).

Ranking uses |effect|. Section sums (``sections[].effect``) and effect_focus
use only *context* items (not the choice's own label) that are signal:

effect_focus    = |top context signal item| / sum of |effect| over context signal items.
effect_hotspots = number of items with |effect| > mean(|effect|) + 2 * std(|effect|)
                  (population std over all N items). With N <= 5 this can never
                  fire: max z-score of one outlier is (N-1)/sqrt(N).

Scope (``select_scope``). Long real pages (hundreds of items) cannot afford a
removal per item per baseline per shuffle, so the map can be scoped. Mode
``all`` tests every rendered item. Mode ``local`` tests: the items in the
innermost sections of the choice and the runner-up, every item under their
parent sections (sibling plan cards included), and any item anywhere whose
text shares a content word with the task (words in more than
``COMMON_WORD_ITEMS`` items, like the brand name, are skipped as too common).
``auto`` (default) = ``all`` up to ``SCOPE_MAX_ALL`` rendered items, else
``local``. Every untested item is listed in ``scope.untested``; ranks,
focus, hotspots, controls and surface-edit facts are over tested items only,
and the text says "of N tested".

Hero (§7): minimal-pair edits on the top context items (whole-line removal of a
text block, or one phrase of it) plus surface edits, scored over the same
shuffles. A shuffle is *eligible* for an edit if the unedited page chose the
original choice under it and both renderings kept valid_mass >= 0.8. Each
edit's Δ is the mean margin change over its eligible shuffles; that one number
is used everywhere (hero, hero_edits, recommendation text). A flip counts in
an eligible shuffle if the edited page chooses something else; the edit flips
if flips >= ceil(0.8 K) (the gate's bar, counted against all K). The control
is a below-noise item of the same kind and role, closest in length to the
edited text (within ±40% if any exist), same parent section preferred, given
the same edit.
"""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter
from dataclasses import asdict, dataclass, field
from itertools import combinations
from typing import Iterable

from brain.gate import GateRun, required
from brain.prompt import BASELINES, Baseline, Permutation, rendered_items, section_parents
from brain.schema import (
    BrainRecommendation,
    Hero,
    Item,
    ItemEffect,
    Scored,
    SectionEffect,
    ShuffleGate,
    Snapshot,
)
from brain.scorer import Job, Scorer, margin_between

HESITATION_NATS = 1.0  # margin below this (p ratio < e:1) is called hesitation
LOW_VALID_MASS = 0.8  # spec G1
NOISE_NATS = 1.0  # an item is signal only if |effect| exceeds this (and 2 * std_err)
SCOPE_MAX_ALL = 150  # auto scope tests every item on pages up to this many rendered items
COMMON_WORD_ITEMS = 10  # a task word in more items than this is too common to pick items by

_STOP = set("""
a an and any are as at be been but by can could do does for from get give go got had has have i i'll im
in into is it its just let like me my myself need of on one or our out over please so some that the their
them then there these they this those to up us use using want was way we what when where which who whole
will with would you your all also find show buy make take one""".split())


def _words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9']+", (text or "").lower()):
        w = w.strip("'")
        if w.endswith("'s"):
            w = w[:-2]
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if len(w) >= 3 and w not in _STOP:
            out.add(w)
    return out


@dataclass
class Scope:
    """Which items the removal map tests (see module docstring)."""

    mode: str  # "all" | "local"
    requested: str  # "auto" | "all" | "local"
    rule: str
    tested: list[str]  # refs, rendered order
    untested: list[str]
    reasons: dict[str, list[str]] = field(default_factory=dict)  # tested ref -> why it is in scope
    task_words: list[str] = field(default_factory=list)  # words used to pick items
    common_words: list[str] = field(default_factory=list)  # task words skipped as too common

    @property
    def local(self) -> bool:
        return self.mode != "all"

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("reasons")
        d["n_rendered"] = len(self.tested) + len(self.untested)
        d["n_tested"] = len(self.tested)
        d["n_untested"] = len(self.untested)
        d["tested"] = [{"ref": r, "why": self.reasons.get(r, [])} for r in self.tested]
        return d


def select_scope(
    snapshot: Snapshot,
    task: str,
    choice: str,
    runner_up: str,
    mode: str = "auto",
    max_all: int = SCOPE_MAX_ALL,
    common_items: int = COMMON_WORD_ITEMS,
    contrast: str | None = None,
) -> Scope:
    """``contrast`` (with ``--contrast``): the ref the map's Δ is measured against;
    in ``local`` mode its neighbourhood is tested too, like the runner-up's."""
    items = rendered_items(snapshot)
    refs = [it.ref for it in items]
    if mode not in ("auto", "all", "local"):
        raise ValueError(f"unknown scope {mode!r}")
    if mode == "all" or (mode == "auto" and len(items) <= max_all):
        why = "every rendered item" + (f" (page has {len(items)} <= {max_all})" if mode == "auto" else "")
        return Scope("all", mode, why, refs, [], {r: ["all"] for r in refs})

    by_ref = {it.ref: it for it in items}
    names = {s.idx: s.name for s in snapshot.sections}
    parents = section_parents(snapshot.sections)
    kids: dict[int, list[int]] = {}
    for c, par in parents.items():
        if par is not None:
            kids.setdefault(par, []).append(c)

    def subtree(idx: int) -> set[int]:
        out, stack = set(), [idx]
        while stack:
            i = stack.pop()
            if i not in out:
                out.add(i)
                stack.extend(kids.get(i, []))
        return out

    reasons: dict[str, list[str]] = {}

    def add(ref: str, why: str) -> None:
        reasons.setdefault(ref, [])
        if why not in reasons[ref]:
            reasons[ref].append(why)

    anchors = [(choice, "choice"), (runner_up, "runner-up")]
    if contrast and contrast not in (choice, runner_up):
        anchors.append((contrast, "contrast ref"))
    for ref, who in anchors:
        it = by_ref.get(ref)
        if it is None:
            continue
        add(ref, who)
        sec = it.section_idx
        if sec is None:
            continue
        for other in items:
            if other.section_idx == sec:
                add(other.ref, f"in the {who}'s section {sec} ({names.get(sec, '')!r})")
        par = parents.get(sec)
        if par is None:
            continue
        sub = subtree(par)
        under = [o for o in items if o.section_idx in sub]
        if len(under) > max_all:  # a page-wide wrapper, not a card group: adds nothing
            continue
        for o in under:
            add(o.ref, f"under the {who}'s parent section {par} ({names.get(par, '')!r})")

    tw = _words(task)
    df = Counter(w for it in items for w in _words(it.text) if w in tw)
    common = sorted(w for w in tw if df[w] > common_items)
    use = {w for w in tw if 0 < df[w] <= common_items}
    for it in items:
        hit = sorted(_words(it.text) & use)
        if hit:
            add(it.ref, "shares task word(s) " + ", ".join(repr(w) for w in hit))

    tested = [r for r in refs if r in reasons]
    untested = [r for r in refs if r not in reasons]
    extra = " (and the contrast ref's)" if len(anchors) > 2 else ""
    rule = (
        f"local (page has {len(items)} rendered items > {max_all}): the choice's and the runner-up's "
        f"innermost sections{extra}, every item under their parent sections (none from a parent whose subtree "
        f"exceeds {max_all} items: a page-wide wrapper), and any item sharing a content word with the task "
        f"(words in more than {common_items} items skipped as too common)"
    )
    return Scope("local", mode, rule, tested, untested, reasons, sorted(use), common)



def mean_effect(e: ItemEffect) -> float:
    vals = list(e.delta_margin.values())
    return sum(vals) / len(vals) if vals else 0.0


@dataclass
class ItemNoise:
    effect: float  # mean over baselines and used shuffles (= mean_effect)
    per_shuffle: list[float | None]  # baseline-mean d_k per shuffle; None = not used (low valid_mass)
    n_used: int
    std_shuffles: float | None  # sample std of d_k over used shuffles (None if n_used < 2)
    baseline_gap: float  # |blank - placeholder|
    std_err: float | None  # None if n_used < 2
    signal: bool
    low_valid_mass: int = 0  # neutralized renderings (all baselines x shuffles) with valid_mass < 0.8


@dataclass
class PairEffect:
    refs: tuple[str, str]
    delta_margin: dict[str, float]  # baseline -> mean Δ with both neutralized
    sum_of_singles: dict[str, float]  # baseline -> Δ_i + Δ_j
    interaction: dict[str, float]  # pair - sum_of_singles (redundancy shows here)


@dataclass
class RemovalMap:
    choice: str
    runner_up: str
    effects: list[ItemEffect]  # ranked, rank 1 = largest |mean effect|
    sections: list[SectionEffect]  # context + signal items only (the headline)
    effect_focus: float
    effect_hotspots: int
    hotspot_threshold: float
    base_margins: list[float]  # per shuffle, unperturbed margin of choice vs runner_up
    pairs: list[PairEffect] = field(default_factory=list)
    noise: dict[str, ItemNoise] = field(default_factory=dict)
    threshold_nats: float = NOISE_NATS
    sections_raw: list[SectionEffect] = field(default_factory=list)  # every item, |effect| summed
    sections_signed: list[SectionEffect] = field(default_factory=list)  # context + signal, signed sum
    base_valid: list[bool] = field(default_factory=list)  # per shuffle: unperturbed valid_mass ok
    scope: Scope | None = None  # None = every rendered item tested

    def of_n(self) -> str:
        """'N' or 'N tested' for rank text."""
        n = len(self.effects)
        return f"{n} tested" if self.scope is not None and self.scope.local else f"{n}"

    def by_ref(self) -> dict[str, ItemEffect]:
        return {e.ref: e for e in self.effects}

    def context(self) -> list[ItemEffect]:
        return [e for e in self.effects if not e.own_label]

    def is_signal(self, ref: str) -> bool:
        n = self.noise.get(ref)
        return bool(n and n.signal)

    def context_signal(self) -> list[ItemEffect]:
        return [e for e in self.context() if self.is_signal(e.ref)]


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------


def _score_variants(
    scorer: Scorer, snapshot: Snapshot, task: str, perms: list[Permutation], variants: list[dict]
) -> list[list[Scored]]:
    """Score each variant (kwargs for Job: neutralize/baseline/text_override)
    under every shuffle. Returns one list of K Scored per variant."""
    jobs = [Job(snapshot, task, p, **v) for v in variants for p in perms]
    scored = scorer.score_many(jobs)
    K = len(perms)
    return [scored[n * K : (n + 1) * K] for n in range(len(variants))]


def _shuffle_deltas(
    chunk: list[Scored], choice: str, runner_up: str, base_margins: list[float], base_ok: list[bool],
) -> list[float | None]:
    """Per-shuffle margin change; None where the unperturbed rendering had low valid_mass."""
    return [
        (margin_between(s, choice, runner_up) - m0) if ok else None
        for s, m0, ok in zip(chunk, base_margins, base_ok)
    ]


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def item_noise(
    per_baseline: dict[str, list[float | None]], threshold_nats: float = NOISE_NATS
) -> tuple[dict[str, float], ItemNoise]:
    """Per-baseline mean Δ and the noise record from per-shuffle deltas."""
    K = len(next(iter(per_baseline.values()), []))
    used = [k for k in range(K) if all(v[k] is not None for v in per_baseline.values())]
    dm = {b: _mean([v[k] for k in used]) for b, v in per_baseline.items()}  # type: ignore[misc]
    per_shuffle: list[float | None] = [None] * K
    for k in used:
        per_shuffle[k] = _mean([v[k] for v in per_baseline.values()])  # type: ignore[misc]
    d = [x for x in per_shuffle if x is not None]
    effect = _mean(d)
    vals = list(dm.values())
    gap = (max(vals) - min(vals)) if len(vals) > 1 else 0.0
    if len(d) >= 2:
        sd = statistics.stdev(d)
        se = math.sqrt(sd**2 / len(d) + (gap / 2) ** 2)
        signal = abs(effect) > max(threshold_nats, 2 * se)
    else:
        sd = se = None
        signal = False
    return dm, ItemNoise(effect, per_shuffle, len(d), sd, gap, se, signal)


# ---------------------------------------------------------------------------
# Removal map
# ---------------------------------------------------------------------------


def _section_sums(snapshot: Snapshot, effects: list[ItemEffect], keep, signed: bool = False) -> list[SectionEffect]:
    sec: dict[int, float] = {}
    for e in effects:
        if e.section_idx is not None and keep(e):
            v = mean_effect(e)
            sec[e.section_idx] = sec.get(e.section_idx, 0.0) + (v if signed else abs(v))
    return [SectionEffect(s.idx, s.name, sec.get(s.idx, 0.0)) for s in snapshot.sections]


def removal_map(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    gate: GateRun,
    baselines: Iterable[Baseline] = BASELINES,
    n_pairs: int = 4,
    threshold_nats: float = NOISE_NATS,
    min_valid_mass: float = LOW_VALID_MASS,
    scope: Scope | None = None,
    contrast: str | None = None,
) -> RemovalMap:
    """``contrast``: measure every Δ as the lead of the choice over this ref instead
    of over the runner-up (e.g. the right answer, to ask what kept the model off it)."""
    baselines = list(baselines)
    choice, runner_up = gate.base.choice, contrast or gate.base.runner_up
    perms = gate.permutations
    base_margins = [margin_between(s, choice, runner_up) for s in gate.shuffled]
    base_ok = [s.valid_mass >= min_valid_mass for s in gate.shuffled]
    items = rendered_items(snapshot)
    if scope is not None:
        keep = set(scope.tested)
        items = [it for it in items if it.ref in keep]

    variants = [{"neutralize": [it.ref], "baseline": b} for it in items for b in baselines]
    chunks = _score_variants(scorer, snapshot, task, perms, variants)
    effects: list[ItemEffect] = []
    noise: dict[str, ItemNoise] = {}
    for n, it in enumerate(items):
        mine = [chunks[n * len(baselines) + m] for m in range(len(baselines))]
        per_b = {b: _shuffle_deltas(mine[m], choice, runner_up, base_margins, base_ok) for m, b in enumerate(baselines)}
        dm, noise[it.ref] = item_noise(per_b, threshold_nats)
        noise[it.ref].low_valid_mass = sum(1 for ch in mine for x in ch if x.valid_mass < min_valid_mass)
        effects.append(
            ItemEffect(
                ref=it.ref,
                kind=it.kind,
                section_idx=it.section_idx,
                bbox=tuple(it.bbox),
                delta_margin=dm,
                own_label=it.ref == choice,
            )
        )
    effects.sort(key=lambda e: abs(mean_effect(e)), reverse=True)
    for r, e in enumerate(effects, 1):
        e.rank = r

    mags = [abs(mean_effect(e)) for e in effects]
    mu = sum(mags) / len(mags) if mags else 0.0
    sd = math.sqrt(sum((x - mu) ** 2 for x in mags) / len(mags)) if mags else 0.0
    thresh = mu + 2 * sd
    hotspots = sum(1 for x in mags if x > thresh) if sd > 0 else 0

    def ctx_signal(e: ItemEffect) -> bool:
        return not e.own_label and noise[e.ref].signal

    cs = [abs(mean_effect(e)) for e in effects if ctx_signal(e)]  # already sorted by |effect|
    focus = cs[0] / sum(cs) if cs and sum(cs) > 0 else 0.0

    rmap = RemovalMap(
        choice, runner_up, effects,
        sections=_section_sums(snapshot, effects, ctx_signal),
        effect_focus=focus,
        effect_hotspots=hotspots,
        hotspot_threshold=thresh,
        base_margins=base_margins,
        noise=noise,
        threshold_nats=threshold_nats,
        sections_raw=_section_sums(snapshot, effects, lambda e: True),
        sections_signed=_section_sums(snapshot, effects, ctx_signal, signed=True),
        base_valid=base_ok,
        scope=scope,
    )
    if n_pairs >= 2:
        rmap.pairs = pairwise(scorer, snapshot, task, gate, rmap, baselines, n_pairs)
    return rmap


def pairwise(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    gate: GateRun,
    rmap: RemovalMap,
    baselines: list[Baseline],
    n_top: int = 4,
) -> list[PairEffect]:
    """Neutralize the top ``n_top`` items two at a time (§6 redundancy)."""
    top = [e.ref for e in rmap.effects[:n_top]]
    pairs = list(combinations(top, 2))
    if not pairs:
        return []
    variants = [{"neutralize": list(p), "baseline": b} for p in pairs for b in baselines]
    chunks = _score_variants(scorer, snapshot, task, gate.permutations, variants)
    base_ok = rmap.base_valid or [True] * len(rmap.base_margins)
    single = rmap.by_ref()
    out = []
    for n, (a, b_) in enumerate(pairs):
        per_b = {
            b: _shuffle_deltas(chunks[n * len(baselines) + m], rmap.choice, rmap.runner_up, rmap.base_margins,
                               base_ok)
            for m, b in enumerate(baselines)
        }
        dm, _ = item_noise(per_b, rmap.threshold_nats)
        ss = {b: single[a].delta_margin[b] + single[b_].delta_margin[b] for b in baselines}
        out.append(PairEffect((a, b_), dm, ss, {b: dm[b] - ss[b] for b in baselines}))
    return out


# ---------------------------------------------------------------------------
# Hero minimal pair (§7)
# ---------------------------------------------------------------------------


_SPLIT = re.compile(r"(?<=[.!?])\s+|\s+[|·•–—]\s+|\s+-\s+")


def phrases(text: str) -> list[str]:
    """Sentence/phrase pieces of a text, for minimal-pair edits."""
    parts = [p.strip() for p in _SPLIT.split(text or "") if p and p.strip()]
    return [p for p in parts if len(p) >= 3]


@dataclass
class EditResult:
    ref: str
    edit: str
    override: dict
    delta_margin: float  # mean margin change over eligible shuffles (see delta_basis)
    flips: int  # eligible shuffles where the edited page chose something else
    new_choice: str | None  # most common destination among the flips
    eligible: int = 0  # shuffles: unedited choice == original, both valid_mass >= 0.8
    k: int = 0
    new_choice_counts: dict[str, int] = field(default_factory=dict)
    delta_basis: str = "eligible"  # "eligible" | "valid" (no eligible shuffle) | "none"
    edited_text: str = ""  # the text the edit removes or surfaces (for length matching)
    per_shuffle: list[dict] = field(default_factory=list)
    role: str = ""  # "hero" | "control" | ""
    control: dict | None = None  # for role == "control": how it was matched

    def summary(self) -> dict:
        d = asdict(self)
        d.pop("per_shuffle")
        d["of"] = self.k
        return d


def _edit_variants(item: Item) -> list[tuple[str, dict, str]]:
    """(description, text_override, edited text) minimal-pair edits for one item."""
    out: list[tuple[str, dict, str]] = []
    if item.clickable:
        out.append((f"remove the text '{item.text}' from {item.role} {item.ref}", {item.ref: ""}, item.text))
    else:
        out.append((f"remove '{item.text}'", {item.ref: None}, item.text))
    pieces = phrases(item.text)
    if len(pieces) > 1:
        for p in pieces:
            rest = " ".join((item.text.replace(p, "", 1)).split())
            out.append((f"remove '{p}'", {item.ref: rest}, p))
    return out


def _center(b: tuple[float, float, float, float]) -> tuple[float, float]:
    return (b[0] + b[2] / 2, b[1] + b[3] / 2)


def anchor_for(snapshot: Snapshot, button: Item) -> Item | None:
    """The text line a visitor reads with this button: the nearest visible
    non-clickable item in the same section (e.g. the plan card's price)."""
    bx, by = _center(button.bbox)
    pool = [
        it for it in rendered_items(snapshot)
        if not it.clickable and it.section_idx == button.section_idx and it.text.strip()
    ]
    if not pool:
        return None
    return min(pool, key=lambda it: math.dist(_center(it.bbox), (bx, by)))


def surface_edits(
    snapshot: Snapshot, buttons: list[Item], max_len: int = 160, facts: set[str] | None = None
) -> list[tuple[str, str, dict]]:
    """'Surface' edits (spec §7 fix shape): take a fact already on the page
    (a text block from another section, e.g. an FAQ answer or a note) and show
    it next to a button by appending it to that button's anchor line.

    Visible to every visitor and made only of the page's own words, so it is a
    real page fix (no hidden text, no new claims). ``facts``: if given, only
    these refs may be surfaced (the removal map's tested items). Returns
    (fact ref, description, text_override)."""
    out: list[tuple[str, str, dict]] = []
    for b in buttons:
        anchor = anchor_for(snapshot, b)
        if anchor is None:
            continue
        for f in rendered_items(snapshot):
            if f.clickable or f.section_idx == b.section_idx or f.role == "heading":
                continue
            if facts is not None and f.ref not in facts:
                continue
            fact = " ".join(f.text.split())
            if not (12 <= len(fact) <= max_len):
                continue
            out.append((
                f.ref,
                f"show '{fact}' next to '{b.text}' (after '{anchor.text}')",
                {anchor.ref: f"{anchor.text} · {fact}"},
            ))
    return out


def _surfaced_fact(desc: str) -> str:
    m = re.match(r"show '(.*)' (next to|at the same spot)", desc)
    return m.group(1) if m else ""


def evaluate_edits(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    gate: GateRun,
    choice: str,
    runner_up: str,
    edits: list[tuple[str, str, dict]],  # (ref, description, override)
    min_valid_mass: float = LOW_VALID_MASS,
    edited_texts: list[str] | None = None,
) -> list[EditResult]:
    """Score edits under the gate's shuffles; flips and Δ over eligible shuffles.

    ``gate.shuffled`` is the unedited scoring under each shuffle (for the task
    being scored); ``choice``/``runner_up`` are the original refs."""
    if not edits:
        return []
    chunks = _score_variants(scorer, snapshot, task, gate.permutations, [{"text_override": ov} for _, _, ov in edits])
    K = len(gate.permutations)
    out = []
    for n, ((ref, desc, ov), scored) in enumerate(zip(edits, chunks)):
        recs: list[dict] = []
        elig_d: list[float] = []
        valid_d: list[float] = []
        moved: Counter = Counter()
        for p, s0, s1 in zip(gate.permutations, gate.shuffled, scored):
            m0 = margin_between(s0, choice, runner_up)
            m1 = margin_between(s1, choice, runner_up)
            ok = s0.valid_mass >= min_valid_mass and s1.valid_mass >= min_valid_mass
            eligible = ok and s0.choice == choice
            flipped = eligible and s1.choice != choice
            if ok:
                valid_d.append(m1 - m0)
            if eligible:
                elig_d.append(m1 - m0)
            if flipped:
                moved[s1.choice] += 1
            recs.append({
                "seed": p.seed,
                "unedited_choice": s0.choice, "unedited_margin": m0, "unedited_valid_mass": s0.valid_mass,
                "edited_choice": s1.choice, "edited_margin": m1, "edited_valid_mass": s1.valid_mass,
                "low_valid_mass": not ok, "eligible": eligible, "flipped": flipped,
            })
        if elig_d:
            delta, basis = _mean(elig_d), "eligible"
        elif valid_d:
            delta, basis = _mean(valid_d), "valid"
        else:
            delta, basis = 0.0, "none"
        text = edited_texts[n] if edited_texts else _surfaced_fact(desc)
        out.append(EditResult(
            ref, desc, ov, delta, sum(moved.values()),
            moved.most_common(1)[0][0] if moved else None,
            eligible=len(elig_d), k=K, new_choice_counts=dict(moved.most_common()), delta_basis=basis,
            edited_text=text, per_shuffle=recs,
        ))
    return out


def _is_heading(it: Item) -> bool:
    return it.role == "heading"


def _section_group(snapshot: Snapshot):
    """idx -> the enclosing (parent) section, or the section itself if it has none.

    Items sit in their innermost section (a plan card, one FAQ item), so the
    control's "same section" preference compares parents: another FAQ item
    counts as the same section as the FAQ line it controls for."""
    parents = {s.idx: s.parent for s in snapshot.sections}
    if not any(p is not None for p in parents.values()):
        from brain.prompt import section_parents

        parents = section_parents(snapshot.sections)

    def group(idx: int | None) -> int | None:
        if idx is None:
            return None
        p = parents.get(idx)
        return p if p is not None else idx

    return group


def _pick_control(
    snapshot: Snapshot, rmap: RemovalMap, target: Item, target_len: int | None = None
) -> Item | None:
    """Matched control for a hero edit on ``target``.

    Pool: items of the same kind whose removal effect is below the noise
    threshold (not signal); if the map has no noise records, the lowest-ranked
    half. Same role as the target if any exist, else the same heading/non-heading
    class (never a heading for a sentence). Prefer text within ±40% of the
    edited text's length; among those prefer the same parent section (see
    ``_section_group``), then the closest length. Never the target, the choice
    or the runner-up."""
    eff = rmap.by_ref()
    group = _section_group(snapshot)
    tg = group(target.section_idx)
    n = len(rmap.effects)
    tl = target_len if target_len is not None else len(target.text)
    exclude = {target.ref, rmap.choice, rmap.runner_up}
    same_kind = [
        it for it in rendered_items(snapshot)
        if it.ref not in exclude and it.kind == target.kind and it.ref in eff and it.text.strip()
    ]
    if rmap.noise:
        quiet = [it for it in same_kind if not rmap.is_signal(it.ref)]
    else:
        quiet = [it for it in same_kind if eff[it.ref].rank > n / 2]
    pool = [it for it in quiet if it.role == target.role] or [
        it for it in quiet if _is_heading(it) == _is_heading(target)
    ]
    if not pool:
        return None
    near = [it for it in pool if abs(len(it.text) - tl) <= 0.4 * tl]
    if near:
        return min(near, key=lambda it: (group(it.section_idx) != tg, abs(len(it.text) - tl),
                                         -eff[it.ref].rank))
    return min(pool, key=lambda it: (abs(len(it.text) - tl), group(it.section_idx) != tg,
                                     -eff[it.ref].rank))


def control_match(snapshot: Snapshot, rmap: RemovalMap, target: Item, control: Item, target_len: int) -> dict:
    """How the control was matched, for result.json and the recommendation text."""
    e = rmap.by_ref()[control.ref]
    group = _section_group(snapshot)
    chars = len(control.text)
    return {
        "ref": control.ref,
        "text": control.text,
        "chars": chars,
        "target_chars": target_len,
        "length_ratio": chars / target_len if target_len else None,
        "length_matched": abs(chars - target_len) <= 0.4 * target_len,
        "rank": e.rank,
        "of": len(rmap.effects),
        "of_tested_only": rmap.scope is not None and rmap.scope.local,
        "effect": mean_effect(e),
        "signal": rmap.is_signal(control.ref),
        "same_section": group(control.section_idx) == group(target.section_idx),  # same parent section
        "same_innermost_section": control.section_idx == target.section_idx,
        "role": control.role,
        "target_role": target.role,
    }


def find_hero(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    gate: GateRun,
    rmap: RemovalMap,
    top_n: int = 3,
    surface: bool = True,
    min_valid_mass: float = LOW_VALID_MASS,
) -> tuple[Hero | None, list[EditResult]]:
    """Try minimal-pair edits on the top ``top_n`` context items.

    Returns the hero (best flipping edit; if none flips, the edit that cut the
    choice's lead most) and every edit tried. The hero's EditResult has
    role "hero", the control's role "control".
    """
    by_ref = {it.ref: it for it in snapshot.items}
    targets = [by_ref[e.ref] for e in rmap.context()[:top_n]]
    edits: list[tuple[str, str, dict]] = []
    texts: list[str] = []
    for t in targets:
        for d, ov, txt in _edit_variants(t):
            edits.append((t.ref, d, ov))
            texts.append(txt)
    if surface:
        # Show an existing page fact next to the runner-up (or the choice).
        buttons = [by_ref[r] for r in (rmap.runner_up, rmap.choice) if by_ref.get(r) and by_ref[r].clickable]
        facts = set(rmap.scope.tested) if rmap.scope is not None and rmap.scope.local else None
        for ref, d, ov in surface_edits(snapshot, buttons, facts=facts):
            edits.append((ref, d, ov))
            texts.append(_surfaced_fact(d))
    tried = evaluate_edits(scorer, snapshot, task, gate, rmap.choice, rmap.runner_up, edits, min_valid_mass, texts)
    if not tried:
        return None, []
    need = required(len(gate.permutations))
    flipped = [e for e in tried if e.flips >= need]
    best = min(flipped or tried, key=lambda e: e.delta_margin)
    best.role = "hero"
    target = by_ref[best.ref]
    tlen = len(best.edited_text or target.text)

    control = _pick_control(snapshot, rmap, target, tlen)
    control_flipped = None
    if control is not None:
        d, ov, txt = _edit_variants(control)[0]
        if best.edit.startswith("show '"):
            # Matched control for a surface edit: surface the control fact at the same anchor.
            (anchor_ref, anchor_text), = best.override.items()
            base_text = by_ref[anchor_ref].text
            fact = " ".join(control.text.split())
            d = f"show '{fact}' at the same spot (control)"
            ov = {anchor_ref: f"{base_text} · {fact}"}
            txt = fact
        (c,) = evaluate_edits(scorer, snapshot, task, gate, rmap.choice, rmap.runner_up,
                              [(control.ref, d, ov)], min_valid_mass, [txt])
        c.role = "control"
        c.control = control_match(snapshot, rmap, target, control, tlen)
        control_flipped = c.flips >= need
        tried.append(c)

    hero = Hero(
        edit=best.edit,
        target_ref=best.ref,
        flipped=best.flips >= need,
        new_choice=best.new_choice if best.flips >= need else None,
        delta_margin=best.delta_margin,
        rank=rmap.by_ref()[best.ref].rank,
        control_ref=control.ref if control else None,
        control_flipped=control_flipped,
    )
    return hero, tried


def edit_by_role(tried: list[EditResult], role: str) -> EditResult | None:
    return next((e for e in tried if e.role == role), None)


def task_ablation(
    scorer: Scorer,
    snapshot: Snapshot,
    short_task: str,
    gate: GateRun,
    choice: str,
    runner_up: str,
    edit: EditResult,
    min_valid_mass: float = LOW_VALID_MASS,
) -> dict:
    """Re-run one edit (the hero) with a shorter task, same shuffles, same
    original choice/runner-up refs. Says whether the task clause matters."""
    base = scorer.score(snapshot, short_task)
    shuffled = scorer.score_many([Job(snapshot, short_task, p) for p in gate.permutations])
    K = len(gate.permutations)
    consistent = sum(1 for s in shuffled if s.choice == choice)
    short_gate = GateRun(ShuffleGate(K, consistent, consistent >= required(K)), base, gate.permutations, shuffled)
    (r,) = evaluate_edits(scorer, snapshot, short_task, short_gate, choice, runner_up,
                          [(edit.ref, edit.edit, edit.override)], min_valid_mass, [edit.edited_text])
    need = required(K)
    return {
        "task": short_task,
        "edit": edit.edit,
        "unedited": {
            "choice": base.choice,
            "runner_up": base.runner_up,
            "margin": base.margin,
            "valid_mass": base.valid_mass,
            "margin_choice_vs_runner_up": margin_between(base, choice, runner_up),
            "shuffles_choosing_original": consistent,
            "k": K,
        },
        "hero_edit": {
            "delta_margin": r.delta_margin,
            "delta_basis": r.delta_basis,
            "flips": r.flips,
            "eligible": r.eligible,
            "k": K,
            "flipped": r.flips >= need,
            "new_choice": r.new_choice,
            "new_choice_counts": r.new_choice_counts,
        },
        "full_task_hero_edit": {
            "delta_margin": edit.delta_margin, "flips": edit.flips, "eligible": edit.eligible, "k": edit.k,
            "flipped": edit.flips >= need,
        },
        "shuffles": r.per_shuffle,
    }


# ---------------------------------------------------------------------------
# Recommendations (§2: same shape as human Recommendation)
# ---------------------------------------------------------------------------


def _short(text: str, n: int = 60) -> str:
    t = " ".join((text or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def _model_name(model: str) -> str:
    return model.rsplit("/", 1)[-1]


def build_recommendations(
    snapshot: Snapshot,
    task: str,
    model: str,
    base: Scored,
    gate_k: int,
    gate_consistent: int,
    gate_passed: bool,
    rmap: RemovalMap | None,
    hero: Hero | None,
    max_items: int = 3,
    min_valid_mass: float = LOW_VALID_MASS,
    tried: list[EditResult] | None = None,
) -> list[BrainRecommendation]:
    items = {it.ref: it for it in snapshot.items}
    name = _model_name(model)
    recs: list[BrainRecommendation] = []

    def label(ref: str) -> str:
        it = items.get(ref)
        return f"'{_short(it.text)}'" if it else ref

    if base.valid_mass < min_valid_mass:
        recs.append(
            BrainRecommendation(
                title="The model is not choosing among this page's options",
                description=(
                    f"Only {base.valid_mass:.0%} of {name}'s next-action probability went to a valid "
                    "element ID for this task, so this step is not explained."
                ),
                severity="critical",
                metric=f"valid_mass: {base.valid_mass:.2f}",
            )
        )
    if not gate_passed:
        recs.append(
            BrainRecommendation(
                title="The choice follows button labels or position, not content",
                description=(
                    f"{name}'s choice stayed on the same element in only {gate_consistent} of {gate_k} "
                    "shuffles of the ID letters and element order, so no element-level explanation is given."
                ),
                severity="warning",
                metric=f"shuffle_gate: {gate_consistent}/{gate_k}",
            )
        )
        return recs

    choice_it = items.get(base.choice)
    if base.margin < HESITATION_NATS:
        recs.append(
            BrainRecommendation(
                title=f"Agent hesitates between {label(base.choice)} and {label(base.runner_up)}",
                description=(
                    f"On this task {name} prefers {label(base.choice)} over {label(base.runner_up)} "
                    f"by only {base.margin:.2f} nats (p {base.candidates[0].p:.2f} vs "
                    f"{base.candidates[1].p if len(base.candidates) > 1 else 0:.2f})."
                ),
                severity="warning",
                section_idx=choice_it.section_idx if choice_it else None,
                metric=f"hesitation_margin: {base.margin:.2f}",
            )
        )

    if rmap is None:
        return recs
    n = rmap.of_n()
    if rmap.scope is not None and rmap.scope.local:
        sc = rmap.scope
        recs.append(
            BrainRecommendation(
                title=f"Removal map covers {len(sc.tested)} of {len(sc.tested) + len(sc.untested)} page items",
                description=(
                    f"Only items near the choice and the runner-up, or sharing a word with the task, were tested "
                    f"({sc.rule}). {len(sc.untested)} items were not tested and are greyed out on the map; "
                    "they are not evidence of no effect."
                ),
                severity="info",
                metric=f"scope: {len(sc.tested)}/{len(sc.tested) + len(sc.untested)}",
            )
        )
    shown = 0
    for e in rmap.effects:
        if shown >= max_items:
            break
        if rmap.noise and not rmap.is_signal(e.ref):
            continue  # below the noise threshold: not reported
        d = mean_effect(e)
        if abs(d) < 1e-3:
            continue
        shown += 1
        if e.own_label:
            recs.append(
                BrainRecommendation(
                    title="The chosen element's own text drives the choice",
                    description=(
                        f"Neutralizing the text of {label(e.ref)} itself moved {name}'s preference for it "
                        f"over {label(rmap.runner_up)} by {d:+.2f} nats (rank {e.rank} of {n})."
                    ),
                    severity="info",
                    section_idx=e.section_idx,
                    metric=f"delta_margin: {d:+.2f}",
                )
            )
            continue
        direction = "toward" if d < 0 else "away from"
        recs.append(
            BrainRecommendation(
                title=f"{label(e.ref)} pulls the agent {direction} {label(rmap.choice)}",
                description=(
                    f"On this page and task, neutralizing {label(e.ref)} changed {name}'s preference for "
                    f"{label(rmap.choice)} over {label(rmap.runner_up)} by {d:+.2f} nats, rank {e.rank} of {n} "
                    f"(blank {e.delta_margin.get('blank', 0):+.2f}, placeholder "
                    f"{e.delta_margin.get('placeholder', 0):+.2f}; averaged over the label shuffles)."
                ),
                severity="warning" if e.rank == 1 or abs(d) > rmap.hotspot_threshold else "info",
                section_idx=e.section_idx,
                metric=f"delta_margin: {d:+.2f}",
            )
        )

    if hero is not None:
        target = items.get(hero.target_ref)
        h = edit_by_role(tried or [], "hero")
        c = edit_by_role(tried or [], "control")
        K = len(rmap.base_margins)
        ctrl = ""
        if c is not None and c.control and c.control.get("proposed"):
            # A proposed matched control (brain.run --edits): its own edit, not "the same edit elsewhere".
            ctrl = (
                f" Control: {c.edit} ({len(c.edited_text)} characters vs {len(h.edited_text) if h else '?'}) "
                f"moved the lead by {c.delta_margin:+.2f} nats and flipped the choice in {c.flips} of "
                f"{c.eligible} eligible shuffles."
            )
        elif hero.control_ref and c is not None and c.control:
            m = c.control
            matched = "length-matched " if m["length_matched"] else ""
            ctrl = (
                f" Control: the same edit on {label(hero.control_ref)}, a {matched}{m['role']} line "
                f"({m['chars']} characters vs {m['target_chars']} for the edited text; "
                f"{'same' if m['same_section'] else 'different'} page section; removal-map rank {m['rank']} of "
                f"{n}, effect {m['effect']:+.2f} nats, "
                f"{'above' if m['signal'] else 'below'} the noise threshold) moved the lead by "
                f"{c.delta_margin:+.2f} nats and flipped the choice in {c.flips} of {c.eligible} eligible "
                f"shuffles."
            )
        elif hero.control_ref:
            ctrl = (
                f" Control: the same edit on {label(hero.control_ref)} "
                f"{'also flipped it' if hero.control_flipped else 'did not flip it'}."
            )
        held = ""
        if h is not None:
            held = (f"it flipped the choice in {h.flips} of {h.eligible} eligible shuffles "
                    f"({h.flips} of {h.k} overall)")
        else:
            held = f"it held in at least {required(K)} of {K} label shuffles"
        rank_txt = (f"the edited item ranks {hero.rank} of {n} in the removal map" if hero.rank
                    else "the edited item was not tested in the removal map (outside its scope)")
        if hero.flipped:
            if h is not None and h.new_choice_counts:
                dest = ", ".join(f"{label(r)} in {k}" for r, k in h.new_choice_counts.items())
                dest = f"{label(hero.new_choice or '')} (destinations: {dest})"
            else:
                dest = label(hero.new_choice or "")
            recs.append(
                BrainRecommendation(
                    title=f"One edit flips the agent's choice: {hero.edit}",
                    description=(
                        f"On this page and task, this edit moved {name}'s preference from "
                        f"{label(rmap.choice)} to {dest}; the lead of {label(rmap.choice)} over "
                        f"{label(rmap.runner_up)} changed by {hero.delta_margin:+.2f} nats (mean over eligible "
                        f"shuffles); {held}; {rank_txt}.{ctrl}"
                    ),
                    severity="critical",
                    section_idx=target.section_idx if target else None,
                    metric=f"delta_margin: {hero.delta_margin:+.2f}",
                )
            )
        else:
            if h is not None:
                m0s = [r["unedited_margin"] for r in h.per_shuffle if r["eligible"]]
            else:
                m0s = list(rmap.base_margins)
            m0 = sum(m0s) / len(m0s) if m0s else 0.0
            pct = (-hero.delta_margin / m0 * 100) if m0 > 0 else 0.0
            recs.append(
                BrainRecommendation(
                    title=f"Largest single edit: {hero.edit}",
                    description=(
                        f"No single edit flipped {name}'s choice. This one moved the lead of "
                        f"{label(rmap.choice)} over {label(rmap.runner_up)} by {hero.delta_margin:+.2f} nats "
                        f"({'cut' if pct >= 0 else 'raised'} the lead by {abs(pct):.0f}%; {held}).{ctrl}"
                    ),
                    severity="info",
                    section_idx=target.section_idx if target else None,
                    metric=f"delta_margin: {hero.delta_margin:+.2f}",
                )
            )
    return recs


def pairs_to_dicts(pairs: list[PairEffect]) -> list[dict]:
    return [asdict(p) for p in pairs]
