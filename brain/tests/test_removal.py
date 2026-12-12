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
    edit_by_role,
    find_hero,
    item_noise,
    mean_effect,
    phrases,
    removal_map,
    task_ablation,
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

    # Hooks for variants: per-shuffle (perm.seed; None = unshuffled) bonuses and valid mass.
    def student_bonus(self, seed, task):
        return 3.0

    def extra(self, seed, page, logit, task):
        pass

    def mass(self, seed, page):
        return 0.9

    def score_many(self, jobs):
        out = []
        for j in jobs:
            self.calls += 1
            perm = j.permutation or self.identity(j.snapshot)
            r = render(j.snapshot, j.task, perm, j.neutralize, j.baseline, j.text_override)
            page = r.page_text
            logit = dict(self.BASE)
            if "Students save 50%" in page:
                logit["el:2"] += self.student_bonus(perm.seed, j.task)
            if "saves you 30%" in page:
                logit["el:3"] += 1.5
            for it in j.snapshot.items:
                if it.ref in r.label_of and f'[{r.label_of[it.ref]}] {it.role} "{it.text}"' in page:
                    logit[it.ref] += 1.0
            self.extra(perm.seed, page, logit, j.task)
            lse = math.log(sum(math.exp(v) for v in logit.values()))
            vm = self.mass(perm.seed, page)
            raw = {r.label_of[ref]: v - lse + math.log(vm) for ref, v in logit.items() if ref in r.label_of}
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
    # signal: deterministic scorer -> std 0, so signal iff |effect| > 1 nat (strict)
    assert {e.ref for e in rmap.effects if rmap.is_signal(e.ref)} == {"text:1:2", "text:1:1"}
    assert rmap.noise["text:1:2"].std_err == pytest.approx(0.0)
    assert rmap.noise["text:1:2"].n_used == 5
    # focus and section sums: context + signal only (el:2 own label and el:3 at 1 nat are out)
    assert rmap.effect_focus == pytest.approx(3.0 / 4.5)
    mu = sum(mags) / len(mags)
    sd = math.sqrt(sum((x - mu) ** 2 for x in mags) / len(mags))
    assert rmap.effect_hotspots == sum(x > mu + 2 * sd for x in mags) == 1
    sec = {x.section_idx: x.effect for x in rmap.sections}
    assert sec[1] == pytest.approx(3 + 1.5)  # student note, annual note
    assert sec[0] == pytest.approx(0) and sec[2] == pytest.approx(0)
    signed = {x.section_idx: x.effect for x in rmap.sections_signed}
    assert signed[1] == pytest.approx(-3 + 1.5)
    raw = {x.section_idx: x.effect for x in rmap.sections_raw}
    assert raw[1] == pytest.approx(3 + 1.5 + 1 + 1)  # every item, own label included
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
    # control: below-noise text line of the same role ("text", not the heading), within ±40% length
    assert hero.control_ref == "text:2:0"
    assert hero.control_flipped is False
    h, c = edit_by_role(tried, "hero"), edit_by_role(tried, "control")
    assert h.flips == 5 and h.eligible == 5 and h.k == 5
    assert h.new_choice_counts == {"el:3": 5}
    assert h.delta_margin == hero.delta_margin
    assert c.control["length_matched"] and not c.control["signal"] and c.control["role"] == "text"
    assert c.control["chars"] == len("Copyright 2026 Example Inc.")
    assert c.control["target_chars"] == len("Students save 50% with code STUDENT")
    assert c.flips == 0 and c.delta_margin == pytest.approx(0.0)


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


def test_control_matches_kind_role_noise_and_length(fake_run):
    s, _, _, rmap = fake_run
    target = next(i for i in s.items if i.ref == "text:1:2")
    c = _pick_control(s, rmap, target)
    assert c.kind == "text" and c.role == target.role and c.ref != target.ref
    assert not rmap.is_signal(c.ref)
    assert abs(len(c.text) - len(target.text)) <= 0.4 * len(target.text)


def _add_quiet_line(s, rmap, ref, text, section_idx):
    from dataclasses import replace

    target = next(i for i in s.items if i.ref == "text:1:2")
    s.items.append(replace(target, ref=ref, text=text, section_idx=section_idx, bbox=(0, 450, 10, 10)))
    rmap.effects.append(replace(rmap.by_ref()["text:2:0"], ref=ref, section_idx=section_idx, rank=99))
    rmap.noise[ref] = rmap.noise["text:2:0"]
    return target


LINE_45 = "Prices are shown in US dollars, tax included."  # 45 chars: |Δlen| 10 vs footer's 8


def test_control_prefers_same_section_within_length_band(fake_run):
    s, _, _, rmap = fake_run
    target = _add_quiet_line(s, rmap, "text:1:9", LINE_45, 1)
    assert len(LINE_45) == 45
    # same section and within ±40%: preferred over the closer-length footer line
    assert _pick_control(s, rmap, target).ref == "text:1:9"


def test_control_prefers_same_parent_section(fake_run):
    from brain.schema import SnapshotSection

    s, _, _, rmap = fake_run
    s.sections.append(SnapshotSection(3, "Student FAQ item", (0, 440, 1200, 40), parent=1))
    for sec in s.sections[:3]:
        sec.parent = None
    target = _add_quiet_line(s, rmap, "text:3:0", LINE_45, 3)
    c = _pick_control(s, rmap, target)
    assert c.ref == "text:3:0"  # a child of Pricing counts as the same section as a Pricing line
    from brain.removal import control_match

    m = control_match(s, rmap, target, c, len(target.text))
    assert m["same_section"] and not m["same_innermost_section"]


def test_control_never_heading_for_sentence(fake_run):
    s, _, _, rmap = fake_run
    target = next(i for i in s.items if i.ref == "text:1:2")
    # make the footer line signal: the only remaining below-noise text is the heading
    rmap.noise["text:2:0"].signal = True
    assert _pick_control(s, rmap, target) is None


def test_item_noise_rules():
    # consistent shuffles, baselines agree: signal
    dm, nz = item_noise({"blank": [-2.0] * 5, "placeholder": [-2.0] * 5})
    assert nz.signal and nz.std_err == pytest.approx(0) and dm["blank"] == pytest.approx(-2)
    # mean 1.6 but shuffles disagree: 2 * std_err > |effect| -> noise
    dm, nz = item_noise({"blank": [4.0, -2.0, 4.0, -2.0, 4.0], "placeholder": [4.0, -2.0, 4.0, -2.0, 4.0]})
    assert nz.effect == pytest.approx(1.6) and not nz.signal
    assert nz.std_shuffles == pytest.approx(math.sqrt(9.0 * 5 / 4 * 0.96))
    # baselines disagree: gap 6 -> std_err >= 3 -> |effect| 3 is noise
    dm, nz = item_noise({"blank": [-6.0] * 5, "placeholder": [0.0] * 5})
    assert nz.baseline_gap == pytest.approx(6) and nz.std_err == pytest.approx(3) and not nz.signal
    # low valid-mass shuffles (None) are not used; fewer than 2 used -> never signal
    dm, nz = item_noise({"blank": [-5.0, None, None, None, None], "placeholder": [-5.0, -5.0, None, None, None]})
    assert nz.n_used == 1 and not nz.signal and nz.std_err is None
    assert nz.per_shuffle == [-5.0, None, None, None, None]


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
    assert extras["pairwise"] == [] and extras["hero_edits"] == []
    assert "element_stats" not in extras and "task_ablation" not in extras
    assert extras["low_valid_mass_shuffles"] == [1, 2, 3, 4, 5]
    assert [r["unedited_valid_mass"] for r in extras["shuffles"]] == [pytest.approx(0.9)] * 5
    assert [r.severity for r in result.recommendations][0] == "critical"
    assert result.recommendations[0].metric == "valid_mass: 0.90"


class OneOffShuffle(FakeScorer):
    """Shuffle seed 1 weakens the student note (+1 instead of +3) so its unedited
    choice is annual: that shuffle is not eligible for the hero edit. Shuffle
    seed 2 has valid_mass 0.5: skipped everywhere. Seed 3 with the footer line
    gone has valid_mass 0.5: flagged in the map, skipped for edits."""

    def student_bonus(self, seed, task):
        return 1.0 if seed == 1 else 3.0

    def mass(self, seed, page):
        if seed == 2 or (seed == 3 and "Copyright" not in page):
            return 0.5
        return 0.9


def test_hero_counts_eligible_shuffles_and_skips_low_valid_mass():
    s = make_snapshot()
    sc = OneOffShuffle()
    gate = shuffle_gate(sc, s, TASK, k=5)
    assert [x.choice for x in gate.shuffled] == ["el:3", "el:2", "el:2", "el:2", "el:2"]
    rmap = removal_map(sc, s, TASK, gate, n_pairs=0)
    nz = rmap.noise["text:1:2"]
    assert nz.n_used == 4 and nz.per_shuffle[1] is None  # seed 2 skipped (low valid_mass)
    assert nz.effect == pytest.approx((-1 - 3 - 3 - 3) / 4)
    assert nz.low_valid_mass == 2  # seed 2, both baselines
    assert rmap.noise["text:2:0"].low_valid_mass == 4  # seeds 2 and 3, both baselines; still used for seed 3
    assert rmap.noise["text:2:0"].n_used == 4
    hero, tried = find_hero(sc, s, TASK, gate, rmap, top_n=3)
    h = edit_by_role(tried, "hero")
    assert hero.target_ref == "text:1:2"
    assert h.eligible == 3 and h.k == 5 and h.flips == 3  # seed 1 not eligible, seed 2 low valid_mass
    assert hero.delta_margin == pytest.approx(-3.0)  # mean over eligible shuffles only
    assert not hero.flipped  # 3 flips < ceil(0.8 * 5)
    rec = {r["seed"]: r for r in h.per_shuffle}
    assert not rec[1]["eligible"] and rec[1]["unedited_choice"] == "el:3"
    assert rec[2]["low_valid_mass"] and not rec[2]["eligible"]
    assert rec[3]["flipped"] and rec[3]["edited_choice"] == "el:3"
    recs = build_recommendations(s, TASK, sc.model_id, gate.base, 5, gate.gate.consistent, True, rmap, hero,
                                 tried=tried)
    largest = next(r for r in recs if r.title.startswith("Largest single edit"))
    assert "-3.00 nats" in largest.description and "3 of 3 eligible shuffles (3 of 5 overall)" in largest.description


class TaskSensitive(FakeScorer):
    """The student note only matters when the task mentions students."""

    def student_bonus(self, seed, task):
        return 3.0 if "student" in task.lower() else 0.0

    def extra(self, seed, page, logit, task):
        if "student" in task.lower():
            return
        logit["el:2"] += 3.0  # same unedited choice without the clause


def test_task_ablation_reports_short_task():
    s = make_snapshot()
    sc = TaskSensitive()
    task = "As a student, buy the cheapest plan for a full year of access."
    gate = shuffle_gate(sc, s, task, k=5)
    rmap = removal_map(sc, s, task, gate, n_pairs=0)
    hero, tried = find_hero(sc, s, task, gate, rmap)
    h = edit_by_role(tried, "hero")
    assert hero.flipped and h.flips == 5
    ab = task_ablation(sc, s, TASK, gate, rmap.choice, rmap.runner_up, h)
    assert ab["task"] == TASK and ab["edit"] == hero.edit
    assert ab["unedited"]["choice"] == "el:2" and ab["unedited"]["shuffles_choosing_original"] == 5
    assert ab["hero_edit"]["flips"] == 0 and ab["hero_edit"]["delta_margin"] == pytest.approx(0.0)
    assert ab["full_task_hero_edit"]["flips"] == 5 and ab["full_task_hero_edit"]["flipped"]
    assert len(ab["shuffles"]) == 5 and {r["seed"] for r in ab["shuffles"]} == {p.seed for p in gate.permutations}


def test_recommendation_text_matches_numbers(fake_run):
    s, sc, gate, rmap = fake_run
    hero, tried = find_hero(sc, s, TASK, gate, rmap)
    recs = build_recommendations(s, TASK, sc.model_id, gate.base, 5, 5, True, rmap, hero, tried=tried)
    flip = next(r for r in recs if r.title.startswith("One edit flips"))
    assert f"{hero.delta_margin:+.2f} nats" in flip.description and flip.metric.endswith(f"{hero.delta_margin:+.2f}")
    assert "5 of 5 eligible shuffles (5 of 5 overall)" in flip.description
    assert "'Join annual - $249/yr' in 5" in flip.description  # destination with counts
    c = edit_by_role(tried, "control").control
    assert "similar" not in flip.description
    assert f"{c['chars']} characters vs {c['target_chars']}" in flip.description
    assert f"rank {c['rank']} of {c['of']}" in flip.description and "below the noise threshold" in flip.description
    # below-noise items are not reported as element findings
    pulled = [r for r in recs if " pulls the agent " in r.title]
    assert {r.metric for r in pulled} == {"delta_margin: -3.00", "delta_margin: +1.50"}


def test_write_outputs_extras(tmp_path, fake_run):
    from PIL import Image

    from brain.run import explain, write_outputs

    s, sc, _, _ = fake_run
    shot = tmp_path / "src" / "shot.png"
    shot.parent.mkdir()
    Image.new("RGB", s.page_size, (230, 230, 230)).save(shot)
    s.screenshot_path = str(shot)
    result, extras = explain(sc, s, TASK, k=5, ablate_task="Buy a plan.", log=lambda *_: None)
    out = tmp_path / "out"
    d = json.loads(write_outputs(result, extras, s, out, log=lambda *_: None).read_text())
    assert d["screenshot"] == "screenshot.png" and (out / "screenshot.png").is_file()
    assert (out / "effect_map.png").is_file() and not list(out.glob("effect_map_unsigned_*"))
    el = {e["ref"]: e for e in d["elements"]}
    assert el["text:1:2"]["signal"] is True and el["text:2:0"]["signal"] is False
    for e in d["elements"]:
        assert {"signal", "std_shuffles", "std_err", "baseline_gap", "n_used", "per_shuffle", "effect"} <= set(e)
    assert "element_stats" not in d and "hero_audit" not in d
    assert d["hero"]["flips"] == 5 and d["hero"]["eligible"] == 5 and d["hero"]["k"] == 5
    assert d["hero"]["new_choice_counts"] == {"el:3": 5}
    assert len(d["shuffles"]) == 5 and set(d["shuffles"][0]) >= {
        "seed", "unedited_choice", "unedited_margin", "unedited_valid_mass", "hero", "control"}
    assert d["shuffles"][0]["hero"]["edited_choice"] == "el:3"
    assert d["task_ablation"]["task"] == "Buy a plan."
    assert [x["effect_context_signal"] for x in d["sections_detail"]] == [x["effect"] for x in d["sections"]]
    hero_rows = [e for e in d["hero_edits"] if e["role"] == "hero"]
    assert len(hero_rows) == 1 and hero_rows[0]["delta_margin"] == d["hero"]["delta_margin"]
    assert d["noise_threshold_nats"] == 1.0 and d["cap_nats"] == 8.0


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
        if s0.valid_mass < 0.8:
            continue  # shuffles with a low-valid-mass unperturbed rendering are not used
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


# ---------------------------------------------------------------------------
# Scope (long pages): which items the removal map tests, and saying so
# ---------------------------------------------------------------------------


def _nested_snapshot():
    from brain.schema import Item, Snapshot, SnapshotSection

    sections = [
        SnapshotSection(0, "Header", (0, 0, 1200, 80)),
        SnapshotSection(1, "Plans", (0, 100, 1200, 600)),
        SnapshotSection(2, "Monthly", (20, 200, 500, 400)),
        SnapshotSection(3, "Team", (600, 200, 500, 400)),
        SnapshotSection(4, "FAQ", (0, 800, 1200, 300)),
        SnapshotSection(5, "Footer", (0, 1200, 1200, 100)),
    ]
    I = Item
    items = [
        I("el:0", "element", "link", "Acme Studio", (10, 10, 100, 20), 0, True),
        I("text:0:0", "text", "text", "Acme Studio templates", (200, 10, 300, 20), 0, False),
        I("text:1:0", "text", "heading", "Pick an Acme Studio plan", (20, 120, 400, 40), 1, False),
        I("text:2:0", "text", "price", "$24 per month", (40, 250, 200, 30), 2, False),
        I("el:1", "element", "link", "Get Monthly", (40, 500, 200, 40), 2, True),
        I("text:3:0", "text", "price", "$499 per year", (620, 250, 200, 30), 3, False),
        I("text:3:1", "text", "listitem", "One plan for a group", (620, 300, 200, 30), 3, False),
        I("el:2", "element", "link", "Get Team", (620, 500, 200, 40), 3, True),
        I("text:4:0", "text", "text", "Can my whole group share a seat?", (20, 850, 600, 30), 4, False),
        I("text:4:1", "text", "text", "Acme Studio ships weekly.", (20, 900, 600, 30), 4, False),
        I("text:5:0", "text", "text", "Copyright Acme Studio", (20, 1220, 300, 20), 5, False),
        I("el:3", "element", "link", "Privacy", (400, 1220, 100, 20), 5, True),
    ]
    return Snapshot("nested", "https://example.test", "shot.png", (1200, 1300), sections, items)


TEAM_TASK = "I run a small studio and want one Acme Studio plan that covers the whole group. Get me the checkout link."


def test_scope_auto_is_all_on_small_pages():
    from brain.removal import select_scope

    s = _nested_snapshot()
    sc = select_scope(s, TEAM_TASK, "el:2", "el:1", "auto", max_all=150)
    assert sc.mode == "all" and sc.untested == [] and len(sc.tested) == len(s.items)


def test_scope_local_rule():
    from brain.removal import select_scope

    s = _nested_snapshot()
    sc = select_scope(s, TEAM_TASK, "el:2", "el:1", "local", max_all=150, common_items=3)
    # both cards, the parent section's own lines, and FAQ / feature lines sharing a task word
    assert set(sc.tested) == {"text:1:0", "text:2:0", "el:1", "text:3:0", "text:3:1", "el:2", "text:4:0"}
    assert set(sc.untested) == {"el:0", "text:0:0", "text:4:1", "text:5:0", "el:3"}
    assert set(sc.tested) | set(sc.untested) == {i.ref for i in s.items}
    assert "studio" in sc.common_words and "acme" in sc.common_words  # in > 3 items: too common
    assert "group" in sc.task_words and "whole" not in sc.task_words  # stopword
    assert any("task word" in w and "'group'" in w for w in sc.reasons["text:4:0"])
    assert "choice" in sc.reasons["el:2"] and "runner-up" in sc.reasons["el:1"]
    d = sc.to_dict()
    assert d["n_tested"] == 7 and d["n_untested"] == 5 and d["n_rendered"] == 12
    assert {t["ref"] for t in d["tested"]} == set(sc.tested) and all(t["why"] for t in d["tested"])


def test_scope_parent_cap_skips_page_wide_wrapper():
    from brain.removal import select_scope

    s = _nested_snapshot()
    sc = select_scope(s, "Get the team option", "el:2", "el:1", "local", max_all=3, common_items=3)
    # parent subtree (6 items) > 3: a page-wide wrapper, so only the two cards (and task-word lines)
    assert {"text:2:0", "el:1", "text:3:0", "text:3:1", "el:2"} <= set(sc.tested)
    assert "text:1:0" not in sc.tested  # the wrapper's own heading


def test_scoped_map_reports_untested_and_greys_them(tmp_path):
    from PIL import Image

    from brain.run import explain, write_outputs

    s = make_snapshot()
    sc = FakeScorer()
    shot = tmp_path / "shot.png"
    Image.new("RGB", s.page_size, (230, 230, 230)).save(shot)
    s.screenshot_path = str(shot)
    result, extras = explain(sc, s, TASK, k=5, scope="local", log=lambda *_: None)
    scope = extras["scope"]
    assert scope["mode"] == "local"
    tested = {t["ref"] for t in scope["tested"]}
    assert {e.ref for e in result.elements} == tested
    assert set(scope["untested"]) == {"el:0", "el:1", "text:2:0", "el:5"}  # header and footer
    texts = [r.description for r in result.recommendations]
    assert any("not tested" in t for t in texts)
    assert any(f"of {len(tested)} tested" in t for t in texts)
    d = json.loads(write_outputs(result, extras, s, tmp_path / "out", log=lambda *_: None).read_text())
    assert d["scope"]["n_untested"] == 4
    img = Image.open(tmp_path / "out" / "effect_map.png").convert("RGB")
    assert img.getpixel((40, 15)) != (230, 230, 230)  # untested el:0: greyed
    below = [e for e in d["elements"] if not e["signal"] and not e["own_label"]]
    assert below
    b = below[0]["bbox"]
    assert img.getpixel((int(b[0]) + 3, int(b[1]) + 3)) == (230, 230, 230)  # tested, below noise: untouched


def test_scope_all_matches_unscoped_map(fake_run):
    from brain.removal import select_scope

    s, sc, gate, rmap = fake_run
    scope = select_scope(s, TASK, gate.base.choice, gate.base.runner_up, "all")
    r2 = removal_map(sc, s, TASK, gate, n_pairs=4, scope=scope)
    assert [(e.ref, e.delta_margin) for e in r2.effects] == [(e.ref, e.delta_margin) for e in rmap.effects]
    assert r2.of_n() == str(len(rmap.effects))


def test_scope_local_includes_contrast_neighbourhood():
    from brain.removal import select_scope

    s = _nested_snapshot()
    plain = select_scope(s, TEAM_TASK, "el:2", "el:1", "local", max_all=150, common_items=3)
    assert "el:3" not in plain.tested and "text:5:0" not in plain.tested
    sc = select_scope(s, TEAM_TASK, "el:2", "el:1", "local", max_all=150, common_items=3, contrast="el:3")
    # the contrast ref (footer "Privacy") and its section are tested too, with a reason
    assert {"el:3", "text:5:0"} <= set(sc.tested)
    assert "contrast ref" in sc.reasons["el:3"]
    assert set(plain.tested) <= set(sc.tested)
    assert "contrast ref" in sc.rule
    # a contrast equal to the runner-up adds nothing
    same = select_scope(s, TEAM_TASK, "el:2", "el:1", "local", max_all=150, common_items=3, contrast="el:1")
    assert same.tested == plain.tested and same.rule == plain.rule


def test_explain_scope_contrast_and_edits_together(tmp_path):
    """--scope, --contrast and --edits in one run: the scoped map is measured
    against the contrast ref, and the proposed edit is scored as the hero."""
    from brain.run import explain, write_outputs

    s = make_snapshot()
    sc = FakeScorer()
    edits = {
        "hero": {"description": "drop the student note", "edited_text": "",
                 "edits": [{"find": "Students save 50% with code STUDENT", "replace": "Questions? Ask us"}]},
        "control": {"description": "reword the heading", "edited_text": "",
                    "edits": [{"find": "Choose your plan", "replace": "Pick a plan now"}]},
    }
    result, extras = explain(sc, s, TASK, k=5, scope="local", contrast="el:4", edits=edits,
                             log=lambda *_: None)
    assert extras["contrast"] == "el:4"
    assert extras["scope"]["mode"] == "local"
    assert "el:4" in {t["ref"] for t in extras["scope"]["tested"]}
    assert {e.ref for e in result.elements} == {t["ref"] for t in extras["scope"]["tested"]}
    assert extras["proposed_edits"] == edits and "auto_hero" in extras
    assert result.hero is not None and result.hero.edit == "drop the student note"
    roles = [e["role"] for e in extras["hero_edits"]]
    assert roles[:2] == ["hero", "control"] and all(r not in ("hero", "control") for r in roles[2:])
    assert "timing" in extras and "hero" in extras["timing"]
    from brain.scorer import margin_between

    gate = shuffle_gate(sc, s, TASK, k=5)
    for rec, s0 in zip(extras["shuffles"], gate.shuffled):  # unedited margin is over the contrast ref too
        assert rec["unedited_margin"] == pytest.approx(margin_between(s0, "el:2", "el:4"))
    write_outputs(result, extras, s, tmp_path / "out", log=lambda *_: None)
    assert (tmp_path / "out" / "result.json").exists()


def test_scoped_edit_on_untested_item_does_not_claim_a_rank():
    """--scope local + --edits on an item outside the scope: rank 0 means untested, and the text says so."""
    from brain.run import explain

    s = make_snapshot()
    edits = {"hero": {"description": "reword the footer", "edited_text": "",
                      "edits": [{"find": "Copyright 2026 Example Inc.", "replace": "Copyright Example"}]}}
    result, extras = explain(FakeScorer(), s, TASK, k=5, scope="local", edits=edits, log=lambda *_: None)
    assert "text:2:0" in extras["scope"]["untested"]
    assert result.hero is not None and result.hero.rank == 0
    texts = " ".join(r.description for r in result.recommendations)
    assert "rank 0" not in texts and "ranks 0" not in texts
