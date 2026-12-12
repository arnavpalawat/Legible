"""Transfer to closed models (docs/agent-brain.md §8). Behavior only.

We cannot read Claude's internals, so we measure what it does: the same page,
the same task and the same edits the Qwen brain found, N samples each, and
count which element it clicks. Each sample uses a different label shuffle so
letter/position bias averages out. The claim this supports is "the edit that
moved Qwen also moved Claude's choice from X% to Y%", never "Claude's brain".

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
    client, model: str, snapshot: Snapshot, task: str, n: int, text_override: dict | None = None
) -> dict:
    """Sample n times (seeds 0..n-1, seed 0 = unshuffled); count clicks by ref."""
    n_click = len(snapshot.clickable())
    labels = LABELS[:n_click]
    perms = [identity_permutation(snapshot, labels)] + [
        shuffled_permutation(snapshot, labels, seed) for seed in range(1, n)
    ]
    rendered = [render(snapshot, task, p, text_override=text_override) for p in perms]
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


def run_transfer(result: dict, snapshot: Snapshot, model: str, n: int) -> dict:
    """Original page, the hero edit and its matched control (from a brain.run result.json)."""
    client = _client()
    task = result["task"]
    variants: dict[str, dict | None] = {"original": None}
    hero = result.get("hero") or {}
    edits = {e["ref"]: e for e in result.get("hero_edits", [])}
    if hero.get("target_ref") in edits and "override" in edits[hero["target_ref"]]:
        hero_edit = next(e for e in result["hero_edits"]
                         if e["ref"] == hero["target_ref"] and e["edit"] == hero["edit"])
        variants["hero"] = hero_edit["override"]
    if hero.get("control_ref") in edits and "override" in edits[hero["control_ref"]]:
        variants["control"] = edits[hero["control_ref"]]["override"]
    out = {"model": model, "task": task, "qwen_choice": result.get("choice"),
           "hero_edit": hero.get("edit"), "variants": {}}
    for name, ov in variants.items():
        out["variants"][name] = choice_frequency(client, model, snapshot, task, n, ov)
        out["variants"][name]["override"] = ov
    orig = out["variants"]["original"]["counts"]
    base = max(orig, key=orig.get) if orig else None
    out["claude_choice"] = base
    for v in out["variants"].values():
        v["share_of_original_choice"] = (v["counts"].get(base, 0) / v["n"]) if base else None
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
        print(f"{name:8s} {v['share_of_original_choice']!s:>5} on {out['claude_choice']}  {v['counts']}  invalid {v['invalid']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
