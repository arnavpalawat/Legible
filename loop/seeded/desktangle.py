"""A = a seeded copy of DeskTangle Supply (spec: loop/seeded/desktangle.json).

    .venv/bin/python -m loop.seeded.desktangle            # build A, check every planted edit, print a summary
    .venv/bin/python -m loop.seeded.desktangle --out DIR  # also write A's files to DIR (for looking at)

A is the live page mirrored read-only with ``bench.static_site._mirror_live`` (HTML plus every same-origin bundle
and image; GETs only), with each planted problem's edits applied by ``bench.static_site.apply_edits`` (exact
occurrence counts, so a change to the live page fails loudly instead of silently giving a different A).

Truthfulness is checked in code (``check_truthful``) on every build: a planted edit may only take text away or
swap words for the spec's short list of vague words. It may not add a digit, a price, a percentage, or any other
word, so it cannot add a claim, urgency or a fake fact. Styling and layout are untouched except where the planted
text itself is removed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

_WORD = re.compile(r"[A-Za-z]+|\d+")
_cache: dict[str, dict[str, bytes]] = {}


def words(text: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(text)]


def check_truthful(spec: dict) -> list[str]:
    """Problems with the planted edits ([] = fine). Each edit's replacement may only use words of its find text,
    plus the spec's vague words; never a digit, '$' or '%' that the find did not have."""
    probs = []
    vague = {w.lower() for w in spec.get("vague_words", [])}
    for p in spec["planted"]:
        if not p.get("what") or not p.get("why_realistic") or "breaks_tasks" not in p:
            probs.append(f"{p.get('id')}: every planted problem needs what, why_realistic and breaks_tasks")
        if p.get("kind") not in ("hide", "remove", "reorder", "vaguen"):
            probs.append(f"{p.get('id')}: kind must be hide/remove/reorder/vaguen, not {p.get('kind')!r}")
        for e in p["edits"]:
            have, new = set(words(e["find"])), words(e["replace"])
            extra = [w for w in new if w not in have and w not in vague]
            if extra:
                probs.append(f"{p['id']}: {e['find'][:40]!r} -> {e['replace'][:40]!r} adds {extra}")
            if any(w.isdigit() and w not in have for w in new):
                probs.append(f"{p['id']}: adds a number")
            for sym in ("$", "%"):
                if e["replace"].count(sym) > e["find"].count(sym):
                    probs.append(f"{p['id']}: adds {sym!r}")
            if len(e["replace"]) > len(e["find"]) + 4:
                probs.append(f"{p['id']}: replacement is longer than its find text ({e['find'][:40]!r})")
    return probs


def planted_edits(spec: dict) -> list[dict]:
    return [dict(e) for p in spec["planted"] for e in p["edits"]]


def files_sha256(files: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for k in sorted(files):
        h.update(k.encode() + b"\0" + hashlib.sha256(files[k]).digest())
    return h.hexdigest()


def seeded_files(spec: dict, base: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """A's files. *base* (a mirror of the live page) skips the network, for tests."""
    from bench import static_site  # noqa: PLC0415

    probs = check_truthful(spec)
    if probs:
        raise ValueError("planted edits fail the truthfulness check: " + "; ".join(probs))
    key = spec["id"]
    if base is None and key in _cache:
        return dict(_cache[key])
    live = base if base is not None else static_site._mirror_live(spec["base_url"])
    out, _ = static_site.apply_edits(live, planted_edits(spec))
    if base is None:
        _cache[key] = dict(out)
    return dict(out)


def main(argv: list[str] | None = None) -> int:
    from bench import static_site  # noqa: PLC0415
    from loop import seeded  # noqa: PLC0415

    ap = argparse.ArgumentParser(prog="python -m loop.seeded.desktangle")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args(argv)
    s = seeded.spec("desktangle-seeded")
    live = static_site._mirror_live(s["base_url"])
    _, report = static_site.apply_edits(live, planted_edits(s))
    out = seeded_files(s, base=live)
    print(f"live copy {files_sha256(live)[:16]}  A {files_sha256(out)[:16]}  ({len(out)} files)")
    for p in s["planted"]:
        print(f"  {p['id']} ({p['kind']}): breaks {p['breaks_tasks'] or 'no agent task (human-facing)'}")
    for r in report:
        print(f"    {r['find'][:50]!r} -> {r['replace'][:30]!r}: {r['replaced']}x in {sorted(r['files'])}")
    if a.out:
        for k, v in out.items():
            p = a.out / k
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(v)
        (a.out / "seed.json").write_text(json.dumps({"live_sha256": files_sha256(live), "a_sha256": files_sha256(out),
                                                     "report": report}, indent=1) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
