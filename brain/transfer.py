"""Transfer to closed models (docs/agent-brain.md §8). Behavior only.

We cannot read Claude's internals, so we measure what it does: the same page,
the same task and the same edits the Qwen brain found, N samples each, and
count which element it clicks. Each sample uses a different label shuffle so
letter/position bias averages out. The claim this supports is "the edit that
moved Qwen also moved Claude's choice from X% to Y%", never "Claude's brain".

Variants (spec §8, "the same top-5 edits"): the original page, the hero edit,
its matched control, and the top-5 context items of the removal map by |Δ|
(signal items first), each neutralized with the blank baseline exactly as
Qwen saw it. For the top-5 we report directional agreement: an item agrees if
removing it moves Claude's (choice - runner-up) click share the same way it
moved Qwen's margin (Qwen's choice and runner-up, by ref).

    python -m brain.transfer --result test_output/brain_7b/result.json \
        --snapshot brain/fixtures/plans_snapshot.json --n 10 --out transfer.json

Credentials: `ant auth login`, or ANTHROPIC_API_KEY (in the environment or
.env.local). Sampling parameters are not sent: current Claude models reject
temperature, so variation comes from the model's default sampling.
"""

from __future__ import annotations

import argparse
import json
import re
import string
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from brain.prompt import render, shuffled_permutation, identity_permutation
from brain.schema import Snapshot

DEFAULT_MODEL = "claude-opus-5-5"
LABELS = list(string.ascii_uppercase) + list(string.ascii_lowercase)
_ACTION = re.compile(r"click\s*[(\[]\s*([A-Za-z]{1,2})\s*[)\]]")


def parse_label(text: str) -> str | None:
    m = _ACTION.search(text or "")
    return m.group(1) if m else None


def _client():
    import os

    import anthropic

    env = Path(__file__).resolve().parent.parent / ".env.local"
    if "ANTHROPIC_API_KEY" not in os.environ and env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("ANTHROPIC_API_KEY="):
                os.environ["ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip().strip('"')
    return anthropic.Anthropic()


def ask(client, model: str, messages: list[dict]) -> str:
    """One sample. Server-side refusal fallback is on (re-runs a declined request on another model)."""
    system = next(m["content"] for m in messages if m["role"] == "system")
    user = [m for m in messages if m["role"] != "system"]
    resp = client.beta.messages.create(
        model=model,
        max_tokens=2000,
        system=system,
        messages=user,
        output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if resp.stop_reason == "refusal":
        return ""
    return "".join(b.text for b in resp.content if b.type == "text")


def choice_frequency(
    client, model: str, snapshot: Snapshot, task: str, n: int, text_override: dict | None = None,
    neutralize: list[str] | None = None, baseline: str | None = None,
) -> dict:
    """Sample n times (seeds 0..n-1, seed 0 = unshuffled); count clicks by ref."""
    n_click = len(snapshot.clickable())
    labels = LABELS[:n_click]
    perms = [identity_permutation(snapshot, labels)] + [
        shuffled_permutation(snapshot, labels, seed) for seed in range(1, n)
    ]
    rendered = [render(snapshot, task, p, neutralize, baseline, text_override) for p in perms]
    with ThreadPoolExecutor(max_workers=5) as pool:
        replies = list(pool.map(lambda r: ask(client, model, r.messages), rendered))
    counts: Counter = Counter()
    invalid = 0
    for r, reply in zip(rendered, replies):
        lab = parse_label(reply)
        ref = r.ref_of.get(lab) if lab else None
        if ref is None:
            invalid += 1
        else:
            counts[ref] += 1
    return {"n": n, "invalid": invalid, "counts": dict(counts.most_common()),
            "raw": replies}


def _hero_and_control_overrides(result: dict) -> tuple[dict | None, dict | None]:
    hero = result.get("hero") or {}
    rows = result.get("hero_edits", [])
    h = next((e for e in rows if e.get("role") == "hero"), None) or next(
        (e for e in rows if e["ref"] == hero.get("target_ref") and e["edit"] == hero.get("edit")), None)
    c = next((e for e in rows if e.get("role") == "control"), None) or next(
        (e for e in rows if e["ref"] == hero.get("control_ref")), None)
    return (h or {}).get("override"), (c or {}).get("override")


def _mean_delta(el: dict) -> float:
    v = list(el.get("delta_margin", {}).values())
    return sum(v) / len(v) if v else 0.0


def top_context_items(result: dict, n: int = 5) -> list[dict]:
    """The removal map's top-n context items (not the choice's own label) by
    |mean Δ|, signal items first when the result carries ``signal``."""
    ctx = [e for e in result.get("elements", []) if not e.get("own_label")]
    ctx.sort(key=lambda e: (not e.get("signal", True), -abs(_mean_delta(e))))
    return ctx[:n]


def plan_variants(result: dict, n_top: int = 5) -> dict[str, dict]:
    """name -> render kwargs (text_override / neutralize / baseline) plus Qwen's Δ."""
    variants: dict[str, dict] = {"original": {}}
    hero_ov, ctrl_ov = _hero_and_control_overrides(result)
    if hero_ov is not None:
        variants["hero"] = {"text_override": hero_ov}
    if ctrl_ov is not None:
        variants["control"] = {"text_override": ctrl_ov}
    for el in top_context_items(result, n_top):
        variants[f"remove:{el['ref']}"] = {
            "neutralize": [el["ref"]], "baseline": "blank",
            "qwen_delta": el["delta_margin"].get("blank", _mean_delta(el)),
        }
    return variants


def _lead(v: dict, choice: str | None, runner_up: str | None) -> float:
    c = v["counts"]
    return (c.get(choice, 0) - c.get(runner_up, 0)) / v["n"]


def run_transfer(result: dict, snapshot: Snapshot, model: str, n: int, client=None, n_top: int = 5) -> dict:
    """Original page, the hero edit, its matched control and the top-5 context
    removals (from a brain.run result.json), n samples each."""
    client = client if client is not None else _client()
    task = result["task"]
    choice, runner_up = result.get("choice"), result.get("runner_up")
    hero = result.get("hero") or {}
    out = {"model": model, "task": task, "qwen_choice": choice, "qwen_runner_up": runner_up,
           "hero_edit": hero.get("edit"), "variants": {}}
    for name, kw in plan_variants(result, n_top).items():
        qd = kw.pop("qwen_delta", None)
        v = choice_frequency(client, model, snapshot, task, n, kw.get("text_override"),
                             kw.get("neutralize"), kw.get("baseline"))
        v.update(kw)
        if qd is not None:
            v["qwen_delta"] = qd
        out["variants"][name] = v
    orig = out["variants"]["original"]["counts"]
    base = max(orig, key=orig.get) if orig else None
    out["claude_choice"] = base
    for v in out["variants"].values():
        v["share_of_original_choice"] = (v["counts"].get(base, 0) / v["n"]) if base else None
        v["share_of_qwen_choice"] = v["counts"].get(choice, 0) / v["n"]
    # Directional agreement on the top-5 removals: Claude's (qwen choice - runner-up)
    # click share moves the same way as Qwen's margin did.
    lead0 = _lead(out["variants"]["original"], choice, runner_up)
    agree = ties = 0
    rows = []
    for name, v in out["variants"].items():
        if "qwen_delta" not in v:
            continue
        moved = _lead(v, choice, runner_up) - lead0
        same = moved != 0 and (moved > 0) == (v["qwen_delta"] > 0)
        agree += same
        ties += moved == 0
        rows.append({"variant": name, "qwen_delta": v["qwen_delta"], "claude_lead_change": moved, "agree": same})
    out["agreement"] = {"agree": agree, "of": len(rows), "no_change": ties, "samples": n, "items": rows}
    return out


def main(argv: list[str] | None = None) -> int:
    from brain.run import load

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--result", required=True, help="result.json from brain.run")
    ap.add_argument("--snapshot", required=True)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    res = json.loads(Path(a.result).read_text())
    out = run_transfer(res, load(a.snapshot), a.model, a.n)
    Path(a.out).write_text(json.dumps(out, indent=2))
    for name, v in out["variants"].items():
        print(f"{name:18s} {v['share_of_original_choice']!s:>5} on {out['claude_choice']}  {v['counts']}  invalid {v['invalid']}")
    ag = out["agreement"]
    print(f"directional agreement: {ag['agree']} of {ag['of']} top context edits ({ag['no_change']} no change)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
