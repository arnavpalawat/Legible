"""Scorer and shuffle gate on Qwen2.5-0.5B (MPS if available).

Model tests are marked ``model``; skip them with ``-m "not model"``.
They skip automatically if the model is not in the local HF cache.
"""

from __future__ import annotations

import math

import pytest

from brain.prompt import pick_label_scheme, prompt_text, render, shuffled_permutation
from brain.scorer import Job, _scored, margin_between
from brain.tests.test_prompt import make_snapshot

MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
CLEAR_TASK = "Open the privacy policy."

model = pytest.mark.model


@pytest.fixture(scope="module")
def scorer():
    pytest.importorskip("torch")
    pytest.importorskip("transformers")
    from huggingface_hub import try_to_load_from_cache

    if not isinstance(try_to_load_from_cache(MODEL, "config.json"), str):
        pytest.skip(f"{MODEL} not in the local HF cache")
    from brain.scorer import Scorer

    return Scorer(MODEL, batch_size=8)


def _clickable_refs(s):
    return {i.ref for i in s.items if i.clickable and i.visible}


@model
def test_label_scheme_is_merged_paren_token(scorer):
    sch = scorer.scheme_for(make_snapshot())
    assert sch.mode == "token" and sch.forced_prefix == "click"
    assert scorer.tokenizer.decode([sch.token_ids["C"]]) == "(C"


@model
def test_score_basic(scorer):
    s = make_snapshot()
    r = scorer.score(s, CLEAR_TASK)
    assert {c.ref for c in r.candidates} == _clickable_refs(s)
    assert math.isclose(sum(c.p for c in r.candidates), 1.0, abs_tol=1e-6)
    assert 0.5 < r.valid_mass <= 1.0 + 1e-6
    assert r.choice == r.candidates[0].ref and r.runner_up == r.candidates[1].ref
    assert r.margin == pytest.approx(r.candidates[0].logp - r.candidates[1].logp)
    assert r.margin >= 0
    ident = scorer.identity(s)
    assert {c.ref: c.label for c in r.candidates} == ident.label_of
    assert r.choice == "el:5"  # "Privacy policy"


@model
def test_bare_letter_after_paren_has_no_mass(scorer):
    """Why we force 'click' and not 'click(': on Qwen the bare-letter split is
    non-canonical and gets almost no probability."""
    s = make_snapshot()
    rd = render(s, CLEAR_TASK, scorer.identity(s))
    lp = scorer._forward_last([prompt_text(scorer.tokenizer, rd, "click(")])[0]
    ids = [scorer.tokenizer.convert_tokens_to_ids(l) for l in rd.label_of.values()]
    assert sum(float(lp[i].exp()) for i in ids) < 0.01


@model
def test_mapping_survives_permutation(scorer):
    s = make_snapshot()
    labels = scorer.scheme_for(s).labels
    perms = [shuffled_permutation(s, labels, k) for k in (11, 12, 13)]
    res = scorer.score_many([Job(s, CLEAR_TASK, p) for p in perms])
    for p, r in zip(perms, res):
        assert {c.ref: c.label for c in r.candidates} == p.label_of
    # the privacy link carries different letters but is still found by ref
    assert len({p.label_of["el:5"] for p in perms}) > 1
    assert sum(r.choice == "el:5" for r in res) >= 2


@model
def test_batched_matches_unbatched(scorer):
    s = make_snapshot()
    labels = scorer.scheme_for(s).labels
    jobs = [
        Job(s, CLEAR_TASK),
        Job(s, CLEAR_TASK, shuffled_permutation(s, labels, 3)),
        Job(s, CLEAR_TASK, neutralize=["text:1:2"], baseline="blank"),  # shorter prompt -> padded
    ]
    batched = scorer.score_many(jobs)
    single = [scorer.score_many([j])[0] for j in jobs]
    for b, u in zip(batched, single):
        assert b.choice == u.choice
        assert b.valid_mass == pytest.approx(u.valid_mass, rel=1e-2)
        for cb, cu in zip(sorted(b.candidates, key=lambda c: c.ref), sorted(u.candidates, key=lambda c: c.ref)):
            assert cb.logp == pytest.approx(cu.logp, abs=2e-2)


@model
def test_neutralization_changes_scores(scorer):
    s = make_snapshot()
    a = scorer.score(s, CLEAR_TASK)
    b = scorer.score(s, CLEAR_TASK, neutralize=["el:5"], baseline="blank")
    assert margin_between(b, "el:5", a.runner_up) < margin_between(a, "el:5", a.runner_up)


@model
def test_sequence_fallback(scorer):
    """Whole-action scoring with two-letter labels (used past 52 options)."""
    s = make_snapshot()
    seq = pick_label_scheme(scorer.tokenizer, 60)
    saved = scorer._schemes
    scorer._schemes = {0: seq, 1: seq, 2: seq}
    try:
        r = scorer.score(s, CLEAR_TASK)
    finally:
        scorer._schemes = saved
    assert {c.ref for c in r.candidates} == _clickable_refs(s)
    assert all(len(c.label) == 2 for c in r.candidates)
    assert 0 < r.valid_mass <= 1.0 + 1e-6
    assert math.isclose(sum(c.p for c in r.candidates), 1.0, abs_tol=1e-6)


@model
def test_gate(scorer):
    from brain.gate import required, shuffle_gate

    s = make_snapshot()
    g = shuffle_gate(scorer, s, CLEAR_TASK, k=5)
    assert g.gate.k == 5 and len(g.permutations) == 5 and len(g.shuffled) == 5
    assert g.gate.consistent == sum(x.choice == g.base.choice for x in g.shuffled)
    assert g.gate.passed == (g.gate.consistent >= required(5))
    assert required(5) == 4 and required(10) == 8
    assert g.gate.passed  # the privacy link is found by content, not letter


def test_scored_helper_renormalizes():
    from brain.prompt import Permutation, Rendered

    rd = Rendered([], "", {"el:1": "A", "el:2": "B"}, Permutation({"el:1": "A", "el:2": "B"}, []))
    sc = _scored(rd, {"A": math.log(0.3), "B": math.log(0.1)})
    assert sc.valid_mass == pytest.approx(0.4)
    assert sc.choice == "el:1" and sc.runner_up == "el:2"
    assert sc.candidates[0].p == pytest.approx(0.75)
    assert sc.margin == pytest.approx(math.log(3))


# ---------------------------------------------------------------------------
# Shared-prefix path: pure helpers (offline) and equality with the reference
# path (model tests, run on Modal via brain/modal_tests.py)
# ---------------------------------------------------------------------------


def test_common_prefix_len():
    from brain.scorer import common_prefix_len

    assert common_prefix_len([1, 2, 3], [1, 2, 4]) == 2
    assert common_prefix_len([1, 2], [1, 2, 3]) == 2
    assert common_prefix_len([], [1]) == 0


def test_build_trie_shares_prefixes_and_reads_every_token():
    from brain.scorer import build_trie

    paths = {"AA": [[9, 1, 5, 7], [9, 3, 5, 8]], "AB": [[9, 1, 6, 7]], "ZZ": [[9, 2, 2, 7]]}
    tokens, parents, reads = build_trie(paths)
    # nodes: (9) (9,1) (9,1,5) (9,3) (9,3,5) (9,1,6) (9,2) (9,2,2)
    assert tokens == [9, 1, 5, 3, 5, 6, 2, 2]
    assert parents == [-1, 0, 1, 0, 3, 1, 0, 6]
    assert reads["AA"] == [[(-1, 9), (0, 1), (1, 5), (2, 7)], [(-1, 9), (0, 3), (3, 5), (4, 8)]]
    assert reads["AB"] == [[(-1, 9), (0, 1), (1, 6), (5, 7)]]
    assert reads["ZZ"] == [[(-1, 9), (0, 2), (6, 2), (7, 7)]]


def test_sequence_spellings_include_bracket_form():
    seq = pick_label_scheme_offline()
    assert seq.action_texts("CS") == ["click(CS)", "click[CS]", "click([CS])"]


def pick_label_scheme_offline():
    from brain.prompt import LabelScheme

    return LabelScheme("sequence", ["AA"], "click(")


def test_pack_segments_mask_matches_definition():
    """Each query token sees cache[:lcp], its own segment's earlier head tokens,
    and (trie nodes) the whole head plus its ancestors; nothing of other segments."""
    from brain.scorer import _Segment, build_trie, pack_segments

    tokens, parents, reads = build_trie({"AA": [[9, 1, 5]], "AB": [[9, 1, 6]], "Z": [[9, 2]]})
    segs = [
        _Segment([11, 12, 13], 4, 3, [], {}),  # token-mode style segment
        _Segment([21, 22] + tokens, 6, 2, parents, reads),  # sequence-mode segment
    ]
    C = 8
    ids, pos, mask, offs = pack_segments(segs, C)
    assert ids == [11, 12, 13, 21, 22] + tokens
    assert offs == [0, 3]
    assert pos[:3] == [4, 5, 6]
    depth = {0: 0, 1: 1, 2: 0}  # nodes (9), (9,1), (9,2)
    assert pos[3:5] == [6, 7] and pos[5:] == [8 + depth[i] for i in range(len(tokens))]
    Q = len(ids)
    assert mask.shape == (Q, C + Q)

    def ancestors(i):
        out = set()
        while i >= 0:
            out.add(i)
            i = parents[i]
        return out

    for q in range(Q):
        want = set()
        if q < 3:
            want |= set(range(4)) | {C + t for t in range(q + 1)}
        else:
            want |= set(range(6))
            local = q - 3
            if local < 2:
                want |= {C + 3 + t for t in range(local + 1)}
            else:
                want |= {C + 3, C + 4} | {C + 5 + a for a in ancestors(local - 2)}
        assert {int(x) for x in mask[q].nonzero().flatten()} == want, q


def _cmp(a, b, tol):
    assert a.choice == b.choice and a.runner_up == b.runner_up
    assert math.log(a.valid_mass) == pytest.approx(math.log(b.valid_mass), abs=tol)
    la = {c.ref: c.logp for c in a.candidates}
    lb = {c.ref: c.logp for c in b.candidates}
    assert la.keys() == lb.keys()
    for r in la:
        assert la[r] == pytest.approx(lb[r], abs=tol), r


def _equality_jobs(s, labels):
    p = shuffled_permutation(s, labels, 3)
    return [
        Job(s, CLEAR_TASK),
        Job(s, CLEAR_TASK, p),
        Job(s, CLEAR_TASK, p, neutralize=["text:1:2"], baseline="blank"),
        Job(s, CLEAR_TASK, p, neutralize=["el:5"], baseline="placeholder"),
        Job(s, CLEAR_TASK, p, text_override={"text:1:2": None}),
        Job(s, CLEAR_TASK, neutralize=["el:0"], baseline="blank"),  # edit near the top: short shared prefix
    ]


@model
@pytest.mark.parametrize("pack", [64, 100000])
def test_shared_prefix_matches_reference_token_mode(scorer, pack):
    """Shared-prefix scoring equals one full forward per job within 1e-3 nats
    (pack 64 forces one job per forward; 100000 packs all jobs of a group together)."""
    s = make_snapshot()
    jobs = _equality_jobs(s, scorer.scheme_for(s).labels)
    scorer.prefix_cache = False
    ref = [scorer.score_many([j])[0] for j in jobs]
    scorer.prefix_cache, scorer.pack_tokens = True, pack
    try:
        new = scorer.score_many(jobs)
    finally:
        scorer.pack_tokens = 3072
    for a, b in zip(new, ref):
        _cmp(a, b, 1e-3)


@model
@pytest.mark.parametrize("pack", [64, 100000])
def test_shared_prefix_matches_reference_sequence_mode(scorer, pack):
    """Sequence mode (two-letter labels, >52 options): the trie forward equals
    teacher-forced whole-action scoring, one forward per candidate, within 1e-3 nats."""
    s = make_snapshot()
    seq = pick_label_scheme(scorer.tokenizer, 60)
    assert seq.mode == "sequence"
    saved = scorer._schemes
    scorer._schemes = {0: seq, 1: seq, 2: seq}
    try:
        jobs = _equality_jobs(s, seq.labels)
        scorer.prefix_cache = False
        ref = [scorer.score_many([j])[0] for j in jobs]
        scorer.prefix_cache, scorer.pack_tokens = True, pack
        new = scorer.score_many(jobs)
    finally:
        scorer._schemes = saved
        scorer.prefix_cache, scorer.pack_tokens = True, 3072
    for a, b in zip(new, ref):
        _cmp(a, b, 1e-3)
