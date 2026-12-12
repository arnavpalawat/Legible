"""Removal map, pairwise, hero and recommendations.

Logic tests use a deterministic fake scorer whose preferences are a known
function of the rendered page text, so the expected effects are exact. One
end-to-end test (marked ``model``) runs the real pipeline on Qwen2.5-0.5B.
"""

from __future__ import annotations

import json
import math
from itertools import combinations

import pytest

from brain.gate import GateRun, required, shuffle_gate
from brain.prompt import DEFAULT_ALPHABET, LabelScheme, identity_permutation, render
from brain.removal import (
    _pick_control,
    build_recommendations,
    find_hero,
    mean_effect,
    phrases,
    removal_map,
)
from brain.scorer import Job, _scored
from brain.tests.test_prompt import make_snapshot

MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
TASK = "Buy the cheapest plan for a full year of access."
model = pytest.mark.model


class FakeScorer:
    """Label-blind scorer. Base log-odds per element, plus text-driven bonuses:

    - "Students save 50%" present -> +3 on el:2 (monthly)
    - "saves you 30%" present     -> +1.5 on el:3 (annual)
    - an element's own text present -> +1 on it
    Annual (el:3) starts ahead, so with everything present monthly (el:2) wins
    by 1+3+1 vs 2+1.5+1 -> margin 0.5; removing the student note flips to annual.
    """

    model_id = "fake/Fake-0.1B"

    BASE = {"el:0": -2.0, "el:1": -2.0, "el:2": 1.0, "el:3": 2.0, "el:4": -1.0, "el:5": -3.0}

    def __init__(self):
        self.calls = 0

    def scheme_for(self, snapshot):
        return LabelScheme("token", DEFAULT_ALPHABET, "click")

    def identity(self, snapshot):
        return identity_permutation(snapshot, DEFAULT_ALPHABET)

    def score(self, snapshot, task, permutation=None, neutralize=None, baseline=None, text_override=None):
        return self.score_many([Job(snapshot, task, permutation, neutralize, baseline, text_override)])[0]

    def score_many(self, jobs):
        out = []
        for j in jobs:
            self.calls += 1
            perm = j.permutation or self.identity(j.snapshot)
            r = render(j.snapshot, j.task, perm, j.neutralize, j.baseline, j.text_override)
            page = r.page_text
            logit = dict(self.BASE)
            if "Students save 50%" in page:
                logit["el:2"] += 3.0
            if "saves you 30%" in page:
                logit["el:3"] += 1.5
            for it in j.snapshot.items:
                if it.ref in r.label_of and f'[{r.label_of[it.ref]}] {it.role} "{it.text}"' in page:
                    logit[it.ref] += 1.0
            lse = math.log(sum(math.exp(v) for v in logit.values()))
            raw = {r.label_of[ref]: v - lse + math.log(0.9) for ref, v in logit.items() if ref in r.label_of}
            out.append(_scored(r, raw))
        return out


@pytest.fixture
def fake_run():
    s = make_snapshot()
    sc = FakeScorer()
    gate = shuffle_gate(sc, s, TASK, k=5)
    rmap = removal_map(sc, s, TASK, gate, n_pairs=4)
    return s, sc, gate, rmap


def test_gate_with_fake(fake_run):
    s, sc, gate, _ = fake_run
    assert gate.base.choice == "el:2" and gate.base.runner_up == "el:3"
    assert gate.base.margin == pytest.approx(0.5)
    assert gate.base.valid_mass == pytest.approx(0.9)
    assert gate.gate.passed and gate.gate.consistent == 5


def test_removal_effects_exact(fake_run):
    s, _, _, rmap = fake_run
    eff = rmap.by_ref()
    visible = [i.ref for i in s.items if i.visible]
    assert set(eff) == set(visible)
    for e in rmap.effects:
        assert set(e.delta_margin) == {"blank", "placeholder"}
    # student note supports monthly: removing it costs 3 nats
    assert eff["text:1:2"].delta_margin == {"blank": pytest.approx(-3.0), "placeholder": pytest.approx(-3.0)}
    # annual note works against monthly: removing it adds 1.5 nats
    assert mean_effect(eff["text:1:1"]) == pytest.approx(1.5)
    # own label of the choice: -1; runner-up's own text: +1; unrelated: 0
    assert mean_effect(eff["el:2"]) == pytest.approx(-1.0)
    assert eff["el:2"].own_label and sum(e.own_label for e in rmap.effects) == 1
    assert mean_effect(eff["el:3"]) == pytest.approx(1.0)
    assert mean_effect(eff["text:2:0"]) == pytest.approx(0.0)
    assert mean_effect(eff["el:5"]) == pytest.approx(0.0)


def test_rank_focus_hotspots_sections(fake_run):
    s, _, _, rmap = fake_run
    assert [e.rank for e in rmap.effects] == list(range(1, len(rmap.effects) + 1))
    mags = [abs(mean_effect(e)) for e in rmap.effects]
    assert mags == sorted(mags, reverse=True)
    assert rmap.effects[0].ref == "text:1:2"
    assert rmap.effect_focus == pytest.approx(3.0 / sum(mags))
    mu = sum(mags) / len(mags)
    sd = math.sqrt(sum((x - mu) ** 2 for x in mags) / len(mags))
    assert rmap.effect_hotspots == sum(x > mu + 2 * sd for x in mags) == 1
    sec = {x.section_idx: x.effect for x in rmap.sections}
    assert sec[1] == pytest.approx(3 + 1.5 + 1 + 1)  # student, annual note, el:2, el:3
    assert sec[0] == pytest.approx(0) and sec[2] == pytest.approx(0)
    assert [x.section_name for x in rmap.sections] == ["Header", "Pricing", "Footer"]


def test_pairwise_top4(fake_run):
    _, _, _, rmap = fake_run
    top = [e.ref for e in rmap.effects[:4]]
    assert [p.refs for p in rmap.pairs] == list(combinations(top, 2))
    for p in rmap.pairs:
        for b in ("blank", "placeholder"):
            assert p.interaction[b] == pytest.approx(p.delta_margin[b] - p.sum_of_singles[b])
            assert p.interaction[b] == pytest.approx(0.0)  # fake scorer is additive


def test_hero_flip_and_control(fake_run):
    s, sc, gate, rmap = fake_run
    hero, tried = find_hero(sc, s, TASK, gate, rmap, top_n=3)
    assert hero is not None
    assert hero.target_ref == "text:1:2"
    assert hero.flipped and hero.new_choice == "el:3"
    assert hero.delta_margin == pytest.approx(-3.0)
    assert hero.rank == 1
    assert hero.edit == "remove 'Students save 50% with code STUDENT'"
    # control: a low-ranked text block in the same section, same edit, no flip
    assert hero.control_ref == "text:1:0"
    assert hero.control_flipped is False
    assert any(t.ref == "text:1:2" and t.flips == 5 for t in tried)


def test_hero_no_flip_reports_margin_move():
    s = make_snapshot()
    s.items[6].text = "Students save 50% with code STUDENT"
    sc = FakeScorer()
    sc.BASE = dict(FakeScorer.BASE, **{"el:2": 4.0})  # monthly leads without the note too
    gate = shuffle_gate(sc, s, TASK, k=5)
    rmap = removal_map(sc, s, TASK, gate, n_pairs=0)
    hero, _ = find_hero(sc, s, TASK, gate, rmap)
    assert not hero.flipped and hero.new_choice is None
    assert hero.delta_margin == pytest.approx(-3.0)
    recs = build_recommendations(s, TASK, sc.model_id, gate.base, 5, gate.gate.consistent, True, rmap, hero)
    assert any("cut the lead by" in r.description for r in recs)


def test_phrase_edits():
    assert phrases("Students save 50%. Use code STUDENT at checkout!") == [
        "Students save 50%.",
        "Use code STUDENT at checkout!",
    ]
    assert phrases("Annual · billed yearly") == ["Annual", "billed yearly"]
    assert phrases("Single phrase") == ["Single phrase"]


def test_control_same_kind_and_section(fake_run):
    s, _, _, rmap = fake_run
    target = next(i for i in s.items if i.ref == "text:1:2")
    c = _pick_control(s, rmap, target)
    assert c.kind == "text" and c.section_idx == 1 and c.ref != target.ref
    assert rmap.by_ref()[c.ref].rank > len(rmap.effects) / 2


def test_recommendations(fake_run):
    s, sc, gate, rmap = fake_run
    hero, _ = find_hero(sc, s, TASK, gate, rmap)
    recs = build_recommendations(s, TASK, sc.model_id, gate.base, 5, 5, True, rmap, hero)
    for r in recs:
        assert r.severity in ("critical", "warning", "info") and r.category == "agent_decision"
        assert "mind" not in r.description.lower() and "saw" not in r.description.lower()
    titles = " | ".join(r.title for r in recs)
    assert "hesitates" in titles
    flip = [r for r in recs if r.title.startswith("One edit flips")]
    assert flip and flip[0].severity == "critical" and flip[0].section_idx == 1
    assert flip[0].metric == "delta_margin: -3.00"
    # failed gate: only the gate finding, nothing element-level
    bad = build_recommendations(s, TASK, sc.model_id, gate.base, 5, 2, False, None, None)
    assert [r.metric for r in bad] == ["shuffle_gate: 2/5"]


def test_explain_and_write_with_fake(tmp_path, fake_run):
    from brain.run import _snapshot_from_dict, explain, write_outputs
    from dataclasses import asdict

    s, sc, _, _ = fake_run
    result, extras = explain(sc, s, TASK, k=5, log=lambda *_: None)
    path = write_outputs(result, extras, s, tmp_path, log=lambda *_: None)
    d = json.loads(path.read_text())
    assert d["map_type"] == "agent_brain" and d["choice"] == "el:2"
    assert d["shuffle_gate"] == {"k": 5, "consistent": 5, "passed": True}
    assert d["hero"]["flipped"] is True and len(d["elements"]) == 10
    assert len(d["pairwise"]) == 6 and d["hero_edits"]
    # snapshot JSON round trip used when brain.snapshot is unavailable
    assert _snapshot_from_dict(json.loads(json.dumps(asdict(s)))) == s


def test_low_valid_mass_is_not_explained(fake_run):
    from brain.run import explain

    s, sc, _, _ = fake_run  # fake valid_mass is 0.9
    result, extras = explain(sc, s, TASK, k=5, min_valid_mass=0.95, log=lambda *_: None)
    assert result.shuffle_gate.passed and result.elements == [] and result.hero is None
    assert extras == {"pairwise": [], "hero_edits": []}
    assert [r.severity for r in result.recommendations][0] == "critical"
    assert result.recommendations[0].metric == "valid_mass: 0.90"


# ---------------------------------------------------------------------------
# Real model
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def scorer():
    pytest.importorskip("torch")
    from huggingface_hub import try_to_load_from_cache

    if not isinstance(try_to_load_from_cache(MODEL, "config.json"), str):
        pytest.skip(f"{MODEL} not in the local HF cache")
    from brain.scorer import Scorer

    return Scorer(MODEL, batch_size=8)


@model
def test_pipeline_on_qwen(scorer, tmp_path):
    from brain.run import explain, write_outputs

    s = make_snapshot()
    result, extras = explain(scorer, s, "Open the privacy policy.", k=5, n_pairs=3, log=lambda *_: None)
    assert result.choice == "el:5" and result.shuffle_gate.passed
    assert result.valid_mass > 0.8
    refs = {e.ref for e in result.elements}
    assert refs == {i.ref for i in s.items if i.visible}
    assert [e.rank for e in result.elements] == list(range(1, len(refs) + 1))
    own = [e for e in result.elements if e.own_label]
    assert len(own) == 1 and own[0].ref == "el:5"
    # neutralizing the chosen link's own text should cut its lead
    assert mean_effect(own[0]) < 0
    assert len(extras["pairwise"]) == 3
    assert result.hero is not None and result.hero.target_ref != "el:5"
    assert 0 < result.effect_focus <= 1
    d = json.loads(write_outputs(result, extras, s, tmp_path, log=lambda *_: None).read_text())
    assert d["model"] == MODEL and d["recommendations"]


@model
def test_removal_delta_matches_manual(scorer):
    """Δ for one item equals the hand-computed shuffle average."""
    from brain.scorer import margin_between

    s = make_snapshot()
    task = "Open the privacy policy."
    gate = shuffle_gate(scorer, s, task, k=5)
    if not gate.gate.passed:
        pytest.skip("gate failed on this backend")
    rmap = removal_map(scorer, s, task, gate, baselines=["blank"], n_pairs=0)
    c, ru = gate.base.choice, gate.base.runner_up
    manual = []
    for p, s0 in zip(gate.permutations, gate.shuffled):
        s1 = scorer.score(s, task, p, neutralize=["text:2:0"], baseline="blank")
        manual.append(margin_between(s1, c, ru) - margin_between(s0, c, ru))
    got = rmap.by_ref()["text:2:0"].delta_margin["blank"]
    assert got == pytest.approx(sum(manual) / len(manual), abs=2e-2)


@model
def test_gate_fail_path(scorer, tmp_path):
    from brain.run import explain, write_outputs

    s = make_snapshot()
    result, extras = explain(scorer, s, TASK, k=5, log=lambda *_: None)
    if result.shuffle_gate.passed:
        pytest.skip("gate passed for this task on this backend")
    assert result.elements == [] and result.hero is None
    assert any(r.metric.startswith("shuffle_gate") for r in result.recommendations)
    d = json.loads(write_outputs(result, extras, s, tmp_path, log=lambda *_: None).read_text())
    assert d["shuffle_gate"]["passed"] is False and d["hero"] is None


def test_surface_edits_use_page_facts_next_to_button():
    from brain.removal import anchor_for, surface_edits

    s = make_snapshot()
    button = next(i for i in s.items if i.ref == "el:3")
    anchor = anchor_for(s, button)
    assert anchor is not None and not anchor.clickable and anchor.section_idx == button.section_idx
    edits = surface_edits(s, [button])
    assert edits
    page_texts = {" ".join(i.text.split()) for i in s.items}
    for fact_ref, desc, ov in edits:
        (ref, new), = ov.items()
        assert ref == anchor.ref
        fact = new.split(" · ", 1)[1]
        assert fact in page_texts  # only the page's own words
        assert next(i for i in s.items if i.ref == fact_ref).section_idx != button.section_idx
