"""Explain one decision end to end (docs/agent-brain.md §11 steps 2-5).

    python -m brain.run --snapshot snap.json --task "..." \
        --model Qwen/Qwen2.5-0.5B-Instruct --k 5 --out out/

score -> shuffle gate -> removal map (+ pairwise) -> hero -> result.json.
If the gate fails or valid_mass is below --min-valid-mass (default 0.8, §4),
result.json is still written with the scores and gate info, and the removal
map and hero are skipped. If ``brain.viz.render_effect_map`` exists,
one cool-palette PNG per baseline is written too (effect_map_<baseline>.png).

result.json is ``BrainResult.to_dict()`` plus two keys the schema has no
field for: ``pairwise`` (§6 redundancy check) and ``hero_edits`` (every
minimal-pair edit tried, with its flip count over the shuffles).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from brain.gate import shuffle_gate
from brain.removal import LOW_VALID_MASS, build_recommendations, find_hero, pairs_to_dicts, removal_map
from brain.schema import BrainResult, Item, Snapshot, SnapshotSection
from brain.scorer import DEFAULT_MODEL, Scorer


def _snapshot_from_dict(d: dict) -> Snapshot:
    def t4(v):
        return tuple(float(x) for x in v)

    return Snapshot(
        snapshot_id=d["snapshot_id"],
        url=d.get("url", ""),
        screenshot_path=d.get("screenshot_path", ""),
        page_size=tuple(int(x) for x in d.get("page_size", (0, 0))),
        sections=[SnapshotSection(s["idx"], s["name"], t4(s["bbox"])) for s in d.get("sections", [])],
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


def explain(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    k: int = 5,
    seed: int = 0,
    n_pairs: int = 4,
    hero_top_n: int = 3,
    min_valid_mass: float = LOW_VALID_MASS,
    log=print,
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
    extras: dict = {"pairwise": [], "hero_edits": []}
    rmap = hero = None
    explained = gate.gate.passed and base.valid_mass >= min_valid_mass
    if not explained:
        log("not explained: " + ("gate failed" if not gate.gate.passed else
                                 f"valid_mass {base.valid_mass:.3f} < {min_valid_mass}"))
    if explained:
        rmap = removal_map(scorer, snapshot, task, gate, n_pairs=n_pairs)
        log(f"removal map: {len(rmap.effects)} items, focus {rmap.effect_focus:.2f}, "
            f"hotspots {rmap.effect_hotspots} ({time.perf_counter() - t0:.1f}s)")
        result.elements = rmap.effects
        result.sections = rmap.sections
        result.effect_focus = rmap.effect_focus
        result.effect_hotspots = rmap.effect_hotspots
        extras["pairwise"] = pairs_to_dicts(rmap.pairs)
        hero, tried = find_hero(scorer, snapshot, task, gate, rmap, top_n=hero_top_n)
        result.hero = hero
        extras["hero_edits"] = [
            {"ref": e.ref, "edit": e.edit, "override": e.override, "delta_margin": e.delta_margin, "flips": e.flips,
             "of": len(gate.permutations), "new_choice": e.new_choice}
            for e in tried
        ]
        if hero:
            log(f"hero: {hero.edit!r} flipped={hero.flipped} Δ={hero.delta_margin:+.3f} rank {hero.rank} "
                f"control {hero.control_ref} flipped={hero.control_flipped} ({time.perf_counter() - t0:.1f}s)")
    result.recommendations = build_recommendations(
        snapshot, task, scorer.model_id, base, k, gate.gate.consistent, gate.gate.passed, rmap, hero,
        min_valid_mass=min_valid_mass,
    )
    return result, extras


def write_outputs(result: BrainResult, extras: dict, snapshot: Snapshot, out: Path, log=print) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    d = result.to_dict()
    d.update(extras)
    path = out / "result.json"
    path.write_text(json.dumps(d, indent=2))
    log(f"wrote {path}")
    try:
        from brain.viz import render_effect_map  # type: ignore[attr-defined]
    except Exception:
        render_effect_map = None
    if render_effect_map is not None and result.elements:
        for baseline in result.elements[0].delta_margin:
            png = out / f"effect_map_{baseline}.png"
            try:
                render_effect_map(
                    snapshot, result.elements, baseline, png,
                    chosen_ref=result.choice, runner_up_ref=result.runner_up,
                    include_own_label=False,
                )
                log(f"wrote {png}")
            except Exception as e:  # the PNG is optional; never lose result.json over it
                log(f"effect map PNG ({baseline}) skipped: {e!r}")
    return path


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
    ap.add_argument("--device", default=None)
    ap.add_argument("--dtype", default="float32", choices=["float32", "bfloat16", "float16"])
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    snapshot = load(a.snapshot)
    scorer = Scorer(a.model, device=a.device, dtype=a.dtype, batch_size=a.batch_size)
    print(f"model {a.model} on {scorer.device}; label scheme {scorer.scheme_for(snapshot).mode}")
    result, extras = explain(
        scorer, snapshot, a.task, k=a.k, seed=a.seed, n_pairs=a.pairs, min_valid_mass=a.min_valid_mass
    )
    write_outputs(result, extras, snapshot, Path(a.out))
    n = sum(b for b, _ in scorer.forward_times)
    secs = sum(t for _, t in scorer.forward_times)
    print(f"{n} renderings scored in {secs:.1f}s ({secs / max(n, 1) * 1000:.0f} ms each)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
