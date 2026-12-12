"""The agent brain map: removal, not gradients (docs/agent-brain.md §6, §7).

For every rendered item (clickable elements and text blocks) its text is
neutralized with each baseline (``blank``, ``placeholder``) while its label,
role, line and the candidate set stay fixed, then the page is re-scored under
every shuffle from the gate.

    delta_margin[baseline] = mean over shuffles k of
        (logp_k'(choice) - logp_k'(runner_up)) - (logp_k(choice) - logp_k(runner_up))

where choice / runner_up are the unshuffled choice and runner-up (by ref),
k is the unperturbed scoring under shuffle k and k' the neutralized one.
Negative = the item's text supported the choice over the runner-up;
positive = it worked against it. Units: nats.

Ranking uses the item's mean effect over both baselines, by absolute value.

effect_focus    = |top item's effect| / sum of |effect| over all items.
effect_hotspots = number of items with |effect| > mean(|effect|) + 2 * std(|effect|)
                  (population std over all N items). With N <= 5 this can never
                  fire: max z-score of one outlier is (N-1)/sqrt(N).

Hero (§7): minimal-pair edits on the top context items (whole-line removal of a
text block, or one phrase of it), scored over the same shuffles. A flip counts
in shuffle k only if the unedited page chose the original choice under k and
the edited page does not; the hero flips if that holds in >= ceil(0.8 K)
shuffles (the gate's bar). The control is a low-ranked item of the same kind,
in the same section where possible, given the same edit.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from itertools import combinations
from typing import Iterable

from brain.gate import GateRun, required
from brain.prompt import BASELINES, Baseline, Permutation, rendered_items
from brain.schema import (
    BrainRecommendation,
    Hero,
    Item,
    ItemEffect,
    Scored,
    SectionEffect,
    Snapshot,
)
from brain.scorer import Job, Scorer, margin_between

HESITATION_NATS = 1.0  # margin below this (p ratio < e:1) is called hesitation
LOW_VALID_MASS = 0.8  # spec G1


def mean_effect(e: ItemEffect) -> float:
    vals = list(e.delta_margin.values())
    return sum(vals) / len(vals) if vals else 0.0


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
    sections: list[SectionEffect]
    effect_focus: float
    effect_hotspots: int
    hotspot_threshold: float
    base_margins: list[float]  # per shuffle, unperturbed margin of choice vs runner_up
    pairs: list[PairEffect] = field(default_factory=list)

    def by_ref(self) -> dict[str, ItemEffect]:
        return {e.ref: e for e in self.effects}

    def context(self) -> list[ItemEffect]:
        return [e for e in self.effects if not e.own_label]


# ---------------------------------------------------------------------------
# Scoring helpers
# ---------------------------------------------------------------------------


def _deltas(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    choice: str,
    runner_up: str,
    perms: list[Permutation],
    base_margins: list[float],
    variants: list[dict],
) -> list[tuple[float, list[Scored]]]:
    """Score each variant (kwargs for Job: neutralize/baseline/text_override)
    under every shuffle. Returns (mean Δmargin, per-shuffle Scored) per variant."""
    jobs = [Job(snapshot, task, p, **v) for v in variants for p in perms]
    scored = scorer.score_many(jobs)
    out = []
    K = len(perms)
    for n in range(len(variants)):
        chunk = scored[n * K : (n + 1) * K]
        d = [margin_between(s, choice, runner_up) - m0 for s, m0 in zip(chunk, base_margins)]
        out.append((sum(d) / K, chunk))
    return out


# ---------------------------------------------------------------------------
# Removal map
# ---------------------------------------------------------------------------


def removal_map(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    gate: GateRun,
    baselines: Iterable[Baseline] = BASELINES,
    n_pairs: int = 4,
) -> RemovalMap:
    baselines = list(baselines)
    choice, runner_up = gate.base.choice, gate.base.runner_up
    perms = gate.permutations
    base_margins = [margin_between(s, choice, runner_up) for s in gate.shuffled]
    items = rendered_items(snapshot)

    variants = [{"neutralize": [it.ref], "baseline": b} for it in items for b in baselines]
    res = _deltas(scorer, snapshot, task, choice, runner_up, perms, base_margins, variants)
    effects: list[ItemEffect] = []
    for n, it in enumerate(items):
        dm = {b: res[n * len(baselines) + m][0] for m, b in enumerate(baselines)}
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
    total = sum(mags)
    focus = mags[0] / total if total > 0 else 0.0
    mu = total / len(mags) if mags else 0.0
    sd = math.sqrt(sum((x - mu) ** 2 for x in mags) / len(mags)) if mags else 0.0
    thresh = mu + 2 * sd
    hotspots = sum(1 for x in mags if x > thresh) if sd > 0 else 0

    sec_eff: dict[int, float] = {}
    for e in effects:
        if e.section_idx is not None:
            sec_eff[e.section_idx] = sec_eff.get(e.section_idx, 0.0) + abs(mean_effect(e))
    sections = [SectionEffect(s.idx, s.name, sec_eff.get(s.idx, 0.0)) for s in snapshot.sections]

    rmap = RemovalMap(choice, runner_up, effects, sections, focus, hotspots, thresh, base_margins)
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
    res = _deltas(
        scorer, snapshot, task, rmap.choice, rmap.runner_up, gate.permutations, rmap.base_margins, variants
    )
    single = rmap.by_ref()
    out = []
    for n, (a, b_) in enumerate(pairs):
        dm = {b: res[n * len(baselines) + m][0] for m, b in enumerate(baselines)}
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
    delta_margin: float
    flips: int  # shuffles where the edit moved the choice away from the original
    new_choice: str | None


def _edit_variants(item: Item) -> list[tuple[str, dict]]:
    """(description, text_override) minimal-pair edits for one item."""
    out: list[tuple[str, dict]] = []
    if item.clickable:
        out.append((f"remove the text '{item.text}' from {item.role} {item.ref}", {item.ref: ""}))
    else:
        out.append((f"remove '{item.text}'", {item.ref: None}))
    pieces = phrases(item.text)
    if len(pieces) > 1:
        for p in pieces:
            rest = " ".join((item.text.replace(p, "", 1)).split())
            out.append((f"remove '{p}'", {item.ref: rest}))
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


def surface_edits(snapshot: Snapshot, buttons: list[Item], max_len: int = 160) -> list[tuple[str, str, dict]]:
    """'Surface' edits (spec §7 fix shape): take a fact already on the page
    (a text block from another section, e.g. an FAQ answer or a note) and show
    it next to a button by appending it to that button's anchor line.

    Visible to every visitor and made only of the page's own words, so it is a
    real page fix (no hidden text, no new claims). Returns
    (fact ref, description, text_override)."""
    out: list[tuple[str, str, dict]] = []
    for b in buttons:
        anchor = anchor_for(snapshot, b)
        if anchor is None:
            continue
        for f in rendered_items(snapshot):
            if f.clickable or f.section_idx == b.section_idx or f.role == "heading":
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


def _evaluate_edits(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    gate: GateRun,
    rmap: RemovalMap,
    edits: list[tuple[str, str, dict]],  # (ref, description, override)
) -> list[EditResult]:
    if not edits:
        return []
    variants = [{"text_override": ov} for _, _, ov in edits]
    res = _deltas(
        scorer, snapshot, task, rmap.choice, rmap.runner_up, gate.permutations, rmap.base_margins, variants
    )
    out = []
    for (ref, desc, ov), (delta, scored) in zip(edits, res):
        flips = 0
        moved: Counter = Counter()
        for s0, s1 in zip(gate.shuffled, scored):
            if s0.choice == rmap.choice and s1.choice != rmap.choice:
                flips += 1
                moved[s1.choice] += 1
        new = moved.most_common(1)[0][0] if moved else None
        out.append(EditResult(ref, desc, ov, delta, flips, new))
    return out


def _pick_control(snapshot: Snapshot, rmap: RemovalMap, target: Item) -> Item | None:
    """A low-ranked item of the same kind, same section if possible, closest in
    text length. Never the target, the choice or the runner-up."""
    eff = rmap.by_ref()
    n = len(rmap.effects)
    exclude = {target.ref, rmap.choice, rmap.runner_up}
    pool = [
        it
        for it in rendered_items(snapshot)
        if it.ref not in exclude and it.kind == target.kind and it.ref in eff and eff[it.ref].rank > n / 2
    ]
    same = [it for it in pool if it.section_idx == target.section_idx]
    pool = same or pool
    if not pool:
        return None
    return min(pool, key=lambda it: (abs(len(it.text) - len(target.text)), -eff[it.ref].rank))


def find_hero(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    gate: GateRun,
    rmap: RemovalMap,
    top_n: int = 3,
    surface: bool = True,
) -> tuple[Hero | None, list[EditResult]]:
    """Try minimal-pair edits on the top ``top_n`` context items.

    Returns the hero (best flipping edit; if none flips, the edit that cut the
    choice's lead most) and every edit tried.
    """
    by_ref = {it.ref: it for it in snapshot.items}
    targets = [by_ref[e.ref] for e in rmap.context()[:top_n]]
    edits = [(t.ref, d, ov) for t in targets for d, ov in _edit_variants(t)]
    if surface:
        # Show an existing page fact next to the runner-up (or the choice).
        buttons = [by_ref[r] for r in (rmap.runner_up, rmap.choice) if by_ref.get(r) and by_ref[r].clickable]
        edits += surface_edits(snapshot, buttons)
    tried = _evaluate_edits(scorer, snapshot, task, gate, rmap, edits)
    if not tried:
        return None, []
    need = required(len(gate.permutations))
    flipped = [e for e in tried if e.flips >= need]
    best = min(flipped or tried, key=lambda e: e.delta_margin)
    target = by_ref[best.ref]

    control = _pick_control(snapshot, rmap, target)
    control_flipped = None
    if control is not None:
        d, ov = _edit_variants(control)[0]
        if best.edit.startswith("show '"):
            # Matched control for a surface edit: surface the control fact at the same anchor.
            (anchor_ref, anchor_text), = best.override.items()
            base_text = by_ref[anchor_ref].text
            fact = " ".join(control.text.split())
            d = f"show '{fact}' at the same spot (control)"
            ov = {anchor_ref: f"{base_text} · {fact}"}
        (c,) = _evaluate_edits(scorer, snapshot, task, gate, rmap, [(control.ref, d, ov)])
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
    n = len(rmap.effects)
    for e in rmap.effects[:max_items]:
        d = mean_effect(e)
        if abs(d) < 1e-3:
            continue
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
        ctrl = ""
        if hero.control_ref:
            ctrl = (
                f" A similar low-ranked element, {label(hero.control_ref)}, "
                f"{'also flipped it' if hero.control_flipped else 'did not flip it'} with the same edit."
            )
        if hero.flipped:
            recs.append(
                BrainRecommendation(
                    title=f"One edit flips the agent's choice: {hero.edit}",
                    description=(
                        f"On this page and task, this edit moved {name}'s preference from "
                        f"{label(rmap.choice)} to {label(hero.new_choice or '')} by {hero.delta_margin:+.2f} nats "
                        f"({'the largest effect of any element' if hero.rank == 1 else f'rank {hero.rank} of {n} in the removal map'}); "
                        f"it held in at least "
                        f"{required(len(rmap.base_margins))} of {len(rmap.base_margins)} label shuffles.{ctrl}"
                    ),
                    severity="critical",
                    section_idx=target.section_idx if target else None,
                    metric=f"delta_margin: {hero.delta_margin:+.2f}",
                )
            )
        else:
            m0 = sum(rmap.base_margins) / len(rmap.base_margins) if rmap.base_margins else 0.0
            pct = (-hero.delta_margin / m0 * 100) if m0 > 0 else 0.0
            recs.append(
                BrainRecommendation(
                    title=f"Largest single edit: {hero.edit}",
                    description=(
                        f"No single edit flipped {name}'s choice. This one moved the lead of "
                        f"{label(rmap.choice)} over {label(rmap.runner_up)} by {hero.delta_margin:+.2f} nats "
                        f"({'cut' if pct >= 0 else 'raised'} the lead by {abs(pct):.0f}%).{ctrl}"
                    ),
                    severity="info",
                    section_idx=target.section_idx if target else None,
                    metric=f"delta_margin: {hero.delta_margin:+.2f}",
                )
            )
    return recs


def pairs_to_dicts(pairs: list[PairEffect]) -> list[dict]:
    return [asdict(p) for p in pairs]
