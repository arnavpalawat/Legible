"""Explain one decision end to end (docs/agent-brain.md §11 steps 2-5).

    python -m brain.run --snapshot snap.json --task "..." \
        --model Qwen/Qwen2.5-0.5B-Instruct --k 5 --out out/

score -> shuffle gate -> removal map (+ pairwise) -> hero (+ task ablation)
-> result.json + effect_map.png. If the gate fails or valid_mass is below
--min-valid-mass (default 0.8, §4), result.json is still written with the
scores and gate info, and the removal map and hero are skipped.

effect_map.png is the SIGNED map (§6) on an absolute nats scale: blue = the
item's text supports the choice, amber = works against it, saturating at
--cap-nats (default 8); items below the noise threshold are left uncolored;
a legend strip is appended under the page. --unsigned-maps also writes the
old max-normalized cool maps (effect_map_unsigned_<baseline>.png).

The screenshot is copied next to result.json and ``screenshot`` is that
relative file name.

result.json is ``BrainResult.to_dict()`` plus keys the schema has no field for:

- elements[].{effect, signal, std_shuffles, std_err, baseline_gap, n_used,
  per_shuffle}: per-item noise (brain.removal.item_noise).
- hero.{flips, eligible, k, new_choice_counts, delta_basis}: the hero audit.
- ``noise_threshold_nats``, ``cap_nats``.
- ``sections_detail``: per section, the headline (context + signal, |Δ|
  summed), the signed context+signal sum, and the raw sum over all items.
- ``pairwise`` (§6 redundancy), ``hero_edits`` (every edit tried; summary).
- ``shuffles``: per shuffle seed, the unedited choice/margin/valid_mass and
  the hero and control edits' edited choice/margin/valid_mass.
- ``task_ablation`` (with --ablate-task): the hero edit re-run on a shorter task.
- ``scope`` (when the map ran): which items the removal map tested and which
  it did not, with the rule and each tested item's reason
  (``brain.removal.select_scope``; ``--scope auto|all|local``). Untested items
  are greyed out on effect_map.png, distinct from below-noise (uncolored).
- ``timing``: seconds per stage and query tokens computed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from dataclasses import asdict
from pathlib import Path

from brain.gate import shuffle_gate
from brain.removal import (
    LOW_VALID_MASS,
    NOISE_NATS,
    SCOPE_MAX_ALL,
    select_scope,
    build_recommendations,
    edit_by_role,
    find_hero,
    pairs_to_dicts,
    removal_map,
    task_ablation,
)
from brain.schema import BrainResult, Hero, Item, Snapshot, SnapshotSection
from brain.scorer import DEFAULT_MODEL, Scorer


def _snapshot_from_dict(d: dict) -> Snapshot:
    def t4(v):
        return tuple(float(x) for x in v)

    return Snapshot(
        snapshot_id=d["snapshot_id"],
        url=d.get("url", ""),
        screenshot_path=d.get("screenshot_path", ""),
        page_size=tuple(int(x) for x in d.get("page_size", (0, 0))),
        sections=[SnapshotSection(s["idx"], s["name"], t4(s["bbox"]), s.get("parent"),
                                  bool(s.get("synthetic", False)))
                  for s in d.get("sections", [])],
        items=[
            Item(
                ref=i["ref"],
                kind=i["kind"],
                role=i.get("role", ""),
                text=i.get("text", ""),
                bbox=t4(i["bbox"]),
                section_idx=i.get("section_idx"),
                clickable=bool(i.get("clickable", i["kind"] == "element")),
                visible=bool(i.get("visible", True)),
            )
            for i in d["items"]
        ],
    )


def load(path: str | Path) -> Snapshot:
    try:
        from brain.snapshot import load_snapshot  # type: ignore[attr-defined]
    except Exception:
        load_snapshot = None
    if load_snapshot is not None:
        return load_snapshot(path)
    return _snapshot_from_dict(json.loads(Path(path).read_text()))


CAP_NATS = 8.0  # the signed map saturates here


def _shuffle_records(gate, hero_edit, control_edit, contrast: str | None = None) -> list[dict]:
    """Per-shuffle audit: unedited scoring plus the hero and control edits.
    ``unedited_margin`` is logp(choice) - logp(runner_up) for the unshuffled
    choice and runner-up (by ref) under that shuffle; with ``contrast``, the
    margin is over that ref instead, matching the edited margins."""
    from brain.scorer import margin_between

    c, ru = gate.base.choice, contrast or gate.base.runner_up
    out = []
    for n, (p, s0) in enumerate(zip(gate.permutations, gate.shuffled)):
        rec = {
            "seed": p.seed,
            "unedited_choice": s0.choice,
            "unedited_runner_up": s0.runner_up,
            "unedited_margin": margin_between(s0, c, ru),
            "unedited_valid_mass": s0.valid_mass,
        }
        for name, e in (("hero", hero_edit), ("control", control_edit)):
            if e is None:
                continue
            r = e.per_shuffle[n]
            rec[name] = {
                "edited_choice": r["edited_choice"],
                "edited_margin": r["edited_margin"],
                "edited_valid_mass": r["edited_valid_mass"],
                "eligible": r["eligible"],
                "flipped": r["flipped"],
                "low_valid_mass": r["low_valid_mass"],
            }
        out.append(rec)
    return out


def resolve_edit(snapshot: Snapshot, spec: dict) -> tuple[str, dict, str]:
    """A proposed page edit -> (target ref, text_override, edited text).

    ``spec["edits"]`` is a list of ``{"find", "replace"}`` text replacements, the
    same format ``bench.static_site`` applies to the real page, so the open model
    and the Claude rerun see the same edit. Each must match at least one item."""
    override: dict[str, str] = {}
    target = ""
    for e in spec["edits"]:
        hits = [it for it in snapshot.items if e["find"] in it.text]
        if not hits:
            raise ValueError(f"edit {e['find'][:60]!r} matches no snapshot item")
        for it in hits:
            override[it.ref] = override.get(it.ref, it.text).replace(e["find"], e["replace"])
            target = target or it.ref
    return target, override, spec.get("edited_text", "")


def evaluate_proposed(scorer: Scorer, snapshot: Snapshot, task: str, gate, rmap, edits: dict,
                      min_valid_mass: float = LOW_VALID_MASS):
    """Score a proposed fix and its matched control (``{"hero": spec, "control": spec}``)
    over the gate's shuffles, exactly as the automatic hero search scores its edits."""
    from brain.gate import required
    from brain.removal import evaluate_edits

    rows = []
    for role in ("hero", "control"):
        spec = edits.get(role)
        if not spec:
            continue
        ref, ov, txt = resolve_edit(snapshot, spec)
        (r,) = evaluate_edits(scorer, snapshot, task, gate, rmap.choice, rmap.runner_up,
                              [(ref, spec["description"], ov)], min_valid_mass, [txt])
        r.role = role
        rows.append(r)
    need = required(len(gate.permutations))
    h = next((r for r in rows if r.role == "hero"), None)
    c = next((r for r in rows if r.role == "control"), None)
    if h is None:
        return None, rows
    ranks = rmap.by_ref()
    hero = Hero(
        edit=h.edit, target_ref=h.ref, flipped=h.flips >= need,
        new_choice=h.new_choice if h.flips >= need else None, delta_margin=h.delta_margin,
        rank=ranks[h.ref].rank if h.ref in ranks else 0,
        control_ref=c.ref if c else None, control_flipped=(c.flips >= need) if c else None,
    )
    if c is not None:
        c.control = {"proposed": True, "ref": c.ref, "description": c.edit, "edited_text": c.edited_text,
                     "target_chars": len(h.edited_text), "chars": len(c.edited_text),
                     "delta_margin": c.delta_margin, "flips": c.flips, "eligible": c.eligible}
    return hero, rows


def explain(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    k: int = 5,
    seed: int = 0,
    n_pairs: int = 4,
    hero_top_n: int = 3,
    min_valid_mass: float = LOW_VALID_MASS,
    threshold_nats: float = NOISE_NATS,
    ablate_task: str | None = None,
    edits: dict | None = None,
    contrast: str | None = None,
    log=print,
    scope: str = "auto",
    scope_max_all: int = SCOPE_MAX_ALL,
) -> tuple[BrainResult, dict]:
    """Run the whole pipeline. Returns (result, extras for result.json).

    The removal map and hero run only if the gate passes and valid_mass is at
    least ``min_valid_mass`` (§4: a low valid_mass step is discarded).
    """
    t0 = time.perf_counter()
    gate = shuffle_gate(scorer, snapshot, task, k=k, seed=seed)
    base = gate.base
    log(
        f"choice {base.choice} runner-up {base.runner_up} margin {base.margin:.3f} "
        f"valid_mass {base.valid_mass:.3f} gate {gate.gate.consistent}/{k} "
        f"{'pass' if gate.gate.passed else 'FAIL'} ({time.perf_counter() - t0:.1f}s)"
    )
    low_vm = [p.seed for p, s in zip(gate.permutations, gate.shuffled) if s.valid_mass < min_valid_mass]
    if low_vm:
        log(f"shuffles with valid_mass < {min_valid_mass} (skipped in deltas): seeds {low_vm}")
    result = BrainResult(
        snapshot_id=snapshot.snapshot_id,
        url=snapshot.url,
        screenshot=snapshot.screenshot_path,
        task=task,
        model=scorer.model_id,
        choice=base.choice,
        runner_up=base.runner_up,
        valid_mass=base.valid_mass,
        hesitation_margin=base.margin,
        shuffle_gate=gate.gate,
        candidates=base.candidates,
    )
    extras: dict = {
        "noise_threshold_nats": threshold_nats,
        "min_valid_mass": min_valid_mass,
        "low_valid_mass_shuffles": low_vm,
        "pairwise": [],
        "hero_edits": [],
        "shuffles": _shuffle_records(gate, None, None, contrast),
    }
    rmap = hero = None
    tried: list = []
    explained = gate.gate.passed and base.valid_mass >= min_valid_mass
    if not explained:
        log("not explained: " + ("gate failed" if not gate.gate.passed else
                                 f"valid_mass {base.valid_mass:.3f} < {min_valid_mass}"))
    timing = {"gate": time.perf_counter() - t0}
    extras["timing"] = timing
    if explained:
        sc = select_scope(snapshot, task, base.choice, base.runner_up, scope, scope_max_all, contrast=contrast)
        extras["scope"] = sc.to_dict()
        log(f"scope {sc.mode}: testing {len(sc.tested)} of {len(sc.tested) + len(sc.untested)} items"
            + (f" (task words {sc.task_words}, skipped as common {sc.common_words})" if sc.local else ""))
        t1 = time.perf_counter()
        rmap = removal_map(scorer, snapshot, task, gate, n_pairs=n_pairs, threshold_nats=threshold_nats,
                           min_valid_mass=min_valid_mass, scope=sc, contrast=contrast)
        timing["removal_map_and_pairs"] = time.perf_counter() - t1
        if contrast:
            extras["contrast"] = contrast  # every Δ (map, hero, control) is the lead of choice over this ref
        n_sig = len(rmap.context_signal())
        log(f"removal map: {len(rmap.effects)} items, {n_sig} context items above noise, "
            f"focus {rmap.effect_focus:.2f}, hotspots {rmap.effect_hotspots} ({time.perf_counter() - t0:.1f}s)")
        result.elements = rmap.effects
        result.sections = rmap.sections
        result.effect_focus = rmap.effect_focus
        result.effect_hotspots = rmap.effect_hotspots
        extras["element_stats"] = {ref: asdict(nz) for ref, nz in rmap.noise.items()}
        extras["sections_detail"] = [
            {"section_idx": a.section_idx, "section_name": a.section_name,
             "effect_context_signal": a.effect, "effect_context_signal_signed": b.effect,
             "effect_all_items_raw": c.effect}
            for a, b, c in zip(rmap.sections, rmap.sections_signed, rmap.sections_raw)
        ]
        extras["pairwise"] = pairs_to_dicts(rmap.pairs)
        t1 = time.perf_counter()
        hero, tried = find_hero(scorer, snapshot, task, gate, rmap, top_n=hero_top_n,
                                min_valid_mass=min_valid_mass)
        if edits:
            auto = hero
            hero, proposed = evaluate_proposed(scorer, snapshot, task, gate, rmap, edits, min_valid_mass)
            for e in tried:  # the search's own best edit stays on record, under its own role names
                e.role = {"hero": "auto_hero", "control": "auto_control"}.get(e.role, e.role)
            tried = proposed + tried
            extras["auto_hero"] = asdict(auto) if auto else None
            extras["proposed_edits"] = edits
        timing["hero"] = time.perf_counter() - t1
        result.hero = hero
        extras["hero_edits"] = [e.summary() for e in tried]
        h, c = edit_by_role(tried, "hero"), edit_by_role(tried, "control")
        extras["shuffles"] = _shuffle_records(gate, h, c, contrast)
        if hero and h:
            extras["hero_audit"] = {
                "flips": h.flips, "eligible": h.eligible, "k": h.k,
                "new_choice_counts": h.new_choice_counts, "delta_basis": h.delta_basis,
            }
            log(f"hero: {hero.edit!r} flipped={hero.flipped} ({h.flips}/{h.eligible} eligible, {h.flips}/{h.k}) "
                f"Δ={hero.delta_margin:+.3f} rank {hero.rank} control {hero.control_ref} "
                f"flipped={hero.control_flipped}" + (f" Δ={c.delta_margin:+.3f}" if c else "")
                + f" ({time.perf_counter() - t0:.1f}s)")
            if ablate_task:
                ab = task_ablation(scorer, snapshot, ablate_task, gate, rmap.choice, rmap.runner_up, h,
                                   min_valid_mass)
                extras["task_ablation"] = ab
                he = ab["hero_edit"]
                log(f"task ablation {ablate_task!r}: unedited choice {ab['unedited']['choice']} "
                    f"({ab['unedited']['shuffles_choosing_original']}/{k} shuffles on the original choice); "
                    f"hero edit Δ={he['delta_margin']:+.3f} flips {he['flips']}/{he['eligible']} eligible "
                    f"({time.perf_counter() - t0:.1f}s)")
    timing["total"] = time.perf_counter() - t0
    timing["query_tokens_computed"] = getattr(scorer, "tokens_computed", None)
    result.recommendations = build_recommendations(
        snapshot, task, scorer.model_id, base, k, gate.gate.consistent, gate.gate.passed, rmap, hero,
        min_valid_mass=min_valid_mass, tried=tried,
    )
    return result, extras


def _merge_extras(d: dict, extras: dict) -> dict:
    """Fold per-element and hero extras into their entries; the rest at top level."""
    extras = dict(extras)
    stats = extras.pop("element_stats", None) or {}
    for el in d.get("elements", []):
        st = stats.get(el["ref"])
        if st:
            el.update(st)
    audit = extras.pop("hero_audit", None)
    if audit and d.get("hero"):
        d["hero"].update(audit)
    d.update(extras)
    return d


def _copy_screenshot(snapshot: Snapshot, out: Path, log=print) -> str:
    """Copy the screenshot next to result.json; return its name relative to it."""
    src = Path(snapshot.screenshot_path) if snapshot.screenshot_path else None
    if src is None or not src.is_file():
        log(f"screenshot {snapshot.screenshot_path!r} not found; result.json screenshot left empty")
        return ""
    dst = out / f"screenshot{src.suffix or '.png'}"
    if src.resolve() != dst.resolve():
        shutil.copyfile(src, dst)
    return dst.name


def write_outputs(
    result: BrainResult,
    extras: dict,
    snapshot: Snapshot,
    out: Path,
    log=print,
    cap_nats: float = CAP_NATS,
    unsigned_maps: bool = False,
) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    d = _merge_extras(result.to_dict(), extras)
    d["screenshot"] = _copy_screenshot(snapshot, out, log)
    d["cap_nats"] = cap_nats
    path = out / "result.json"
    path.write_text(json.dumps(d, indent=2))
    log(f"wrote {path}")
    if not result.elements:
        return path
    from brain.viz import render_effect_map, render_signed_effect_map

    signal = {e["ref"]: bool(e.get("signal")) for e in d["elements"]}
    untested = set((extras.get("scope") or {}).get("untested", []))
    labels = {it.ref: it.text for it in snapshot.items}
    png = out / "effect_map.png"
    try:
        render_signed_effect_map(
            snapshot, result.elements, None, png,
            chosen_ref=result.choice, runner_up_ref=extras.get("contrast") or result.runner_up,
            include_own_label=False, cap_nats=cap_nats, signal=signal, legend=True,
            choice_label=labels.get(result.choice, result.choice),
            threshold_nats=extras.get("noise_threshold_nats", NOISE_NATS),
            k=result.shuffle_gate.k if result.shuffle_gate else None,
            untested=untested,
        )
        log(f"wrote {png}")
    except Exception as e:  # the PNG is optional; never lose result.json over it
        log(f"effect map PNG skipped: {e!r}")
    if unsigned_maps:
        for baseline in result.elements[0].delta_margin:
            png = out / f"effect_map_unsigned_{baseline}.png"
            try:
                render_effect_map(
                    snapshot, result.elements, baseline, png,
                    chosen_ref=result.choice, runner_up_ref=extras.get("contrast") or result.runner_up,
                    include_own_label=False,
                )
                log(f"wrote {png}")
            except Exception as e:
                log(f"unsigned effect map PNG ({baseline}) skipped: {e!r}")
    return path


def diagnose(scorer: Scorer, snapshot: Snapshot, task: str, steps: int = 8, top: int = 8, log=print) -> list[dict]:
    """Where does the next-action mass go? Greedy-decode ``steps`` tokens from
    the unedited prompt (no forced prefix) and log the top tokens at each step.
    For checking a low valid_mass; not part of the result."""
    import torch

    from brain.prompt import prompt_text, render

    r = render(snapshot, task, scorer.identity(snapshot))
    ids = scorer.tokenizer(prompt_text(scorer.tokenizer, r, ""), add_special_tokens=False)["input_ids"]
    out = []
    for _ in range(steps):
        lp = scorer._forward_ids([ids], [len(ids) - 1])[0]
        p, t = torch.topk(lp.exp(), top)
        row = [(scorer.tokenizer.decode([int(i)]), float(x)) for x, i in zip(p, t)]
        log("  " + "  ".join(f"{tok!r}:{x:.3f}" for tok, x in row))
        out.append({"top": row})
        ids = ids + [int(t[0])]
    log("greedy: " + repr(scorer.tokenizer.decode(ids[-steps:])))
    return out


def check_prefix(scorer: Scorer, snapshot: Snapshot, task: str, log=print,
                 backends: tuple[str, ...] = ("", "efficient", "math", "cudnn")) -> dict:
    """Score a few renderings of the real page with the shared-prefix path
    under each SDPA kernel in ``backends`` ("" = PyTorch's default) and with
    the reference (``exact_heads``: each job's own prompt as a plain causal
    forward; only the label tokens use the mask), and log the largest
    |difference| in top-5 candidate log-prob and in log valid_mass."""
    import math

    from brain.gate import make_shuffles
    from brain.removal import select_scope
    from brain.scorer import Job

    p = make_shuffles(scorer, snapshot, 1)[0]
    saved = (scorer.prefix_cache, scorer.attn_backend)
    scorer.attn_backend = None
    base = scorer.score(snapshot, task)
    sc = select_scope(snapshot, task, base.choice, base.runner_up, "local", 0)
    near = [r for r in sc.tested if r != base.choice][:2]
    jobs = [Job(snapshot, task), Job(snapshot, task, p)] + [
        Job(snapshot, task, p, neutralize=[r], baseline="blank") for r in near]
    rows = []
    try:
        scorer.prefix_cache, scorer.exact_heads = True, True
        ref = scorer.score_many(jobs)  # each job's own head, plain causal forward
        scorer.exact_heads = False
        for be in backends:
            scorer.attn_backend = be or None
            try:
                got = scorer.score_many(jobs)
            except Exception as e:  # a pinned kernel may not support the mask
                log(json.dumps({"backend": be or "default", "error": repr(e)[:300]}))
                continue
            for j, a, b in zip(jobs, got, ref):
                la = {c.ref: c.logp for c in a.candidates}
                row = {
                    "backend": be or "default",
                    "job": f"perm={'id' if j.permutation is None else j.permutation.seed} neutralize={j.neutralize}",
                    "valid_mass": [a.valid_mass, b.valid_mass], "margin": [a.margin, b.margin],
                    "max_abs_dlogp_top5": max(abs(c.logp - la[c.ref]) for c in b.candidates[:5]),
                    "abs_dlog_valid_mass": abs(math.log(a.valid_mass) - math.log(b.valid_mass)),
                }
                log(json.dumps(row))
                rows.append(row)
    finally:
        (scorer.prefix_cache, scorer.attn_backend), scorer.exact_heads = saved, False
    return {"rows": rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Agent brain: explain one decision on a frozen snapshot.")
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--pairs", type=int, default=4, help="pairwise removals among the top N (0 = off)")
    ap.add_argument("--min-valid-mass", type=float, default=LOW_VALID_MASS,
                    help="skip the explanation below this valid_mass (spec G1: 0.8)")
    ap.add_argument("--noise-nats", type=float, default=NOISE_NATS,
                    help="an item is signal only if |effect| > max(this, 2 * std_err)")
    ap.add_argument("--cap-nats", type=float, default=CAP_NATS, help="signed map colour saturates here")
    ap.add_argument("--ablate-task", default=None,
                    help="also run the hero edit with this shorter task (does the task clause matter?)")
    ap.add_argument("--edits", default=None,
                    help='JSON file {"hero": {...}, "control": {...}}: a proposed fix and its matched control, '
                         'each {"description", "edited_text", "edits": [{"find", "replace"}]}; scored as the hero')
    ap.add_argument("--contrast", default=None,
                    help="measure the removal map and edits as the lead of the choice over this ref (e.g. the "
                         "right answer) instead of over the runner-up")
    ap.add_argument("--unsigned-maps", action="store_true",
                    help="also write the max-normalized unsigned maps (not the default)")
    ap.add_argument("--scope", default="auto", choices=["auto", "all", "local"],
                    help="removal map items: all, or local (near the choice/runner-up + task words); "
                         f"auto = all up to --scope-max-all rendered items")
    ap.add_argument("--scope-max-all", type=int, default=SCOPE_MAX_ALL)
    ap.add_argument("--no-prefix-cache", action="store_true",
                    help="score every rendering with a full forward (reference path; slow on long pages)")
    ap.add_argument("--pack-tokens", type=int, default=3072, help="query tokens per packed forward")
    ap.add_argument("--attn-backend", default=None,
                    help="pin the SDPA kernel: efficient, math, flash, cudnn (comma list); default PyTorch's choice")
    ap.add_argument("--diagnose", type=int, default=0,
                    help="only greedy-decode this many tokens from the unedited prompt and log the top tokens")
    ap.add_argument("--check-prefix", action="store_true",
                    help="only compare shared-prefix vs reference scoring on this page and exit")
    ap.add_argument("--device", default=None)
    ap.add_argument("--dtype", default="float32", choices=["float32", "bfloat16", "float16"])
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    snapshot = load(a.snapshot)
    scorer = Scorer(a.model, device=a.device, dtype=a.dtype, batch_size=a.batch_size,
                    prefix_cache=not a.no_prefix_cache, pack_tokens=a.pack_tokens,
                    attn_backend=a.attn_backend)
    print(f"model {a.model} on {scorer.device}; label scheme {scorer.scheme_for(snapshot).mode}")
    if a.check_prefix:
        check_prefix(scorer, snapshot, a.task)
        return 0
    if a.diagnose:
        diagnose(scorer, snapshot, a.task, a.diagnose)
        return 0
    result, extras = explain(
        scorer, snapshot, a.task, k=a.k, seed=a.seed, n_pairs=a.pairs, min_valid_mass=a.min_valid_mass,
        threshold_nats=a.noise_nats, ablate_task=a.ablate_task, scope=a.scope, scope_max_all=a.scope_max_all,
        edits=json.loads(Path(a.edits).read_text()) if a.edits else None, contrast=a.contrast,
    )
    write_outputs(result, extras, snapshot, Path(a.out), cap_nats=a.cap_nats, unsigned_maps=a.unsigned_maps)
    n = sum(b for b, _ in scorer.forward_times)
    secs = sum(t for _, t in scorer.forward_times)
    print(f"{n} renderings scored in {secs:.1f}s ({secs / max(n, 1) * 1000:.0f} ms each); "
          f"{scorer.tokens_computed} query tokens computed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
