"""Hand-off patch for the store owner: the loop's accepted edits (B) as exact find -> replace text.

    .venv/bin/python -m adtest.polly_patch [--trajectory adtest/loop_run/trajectory.json]
        [--mirror test_output/adtest/mirror] [--out adtest/patches/desktangle-b]

We never write to the live store. Each accepted edit was made and confirmed on our seeded static copy A; for each,
this says where it sits on the page and whether its find text also exists on the live page (then the owner can
apply it as-is) or exists only on A because a planted problem put it there (then the live page already has the
information, or needs the replacement text placed by hand). The planted problems themselves are never for the
live site.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _section(html: str, needle: str) -> str:
    """The nearest enclosing section id or heading before *needle* in the page HTML (best effort)."""
    i = html.find(needle)
    if i < 0:
        return "page script (rendered text)"
    before = html[:i]
    ids = re.findall(r'<section[^>]*?(?:id="([^"]+)")?[^>]*>', before)
    heads = re.findall(r"<h[1-3][^>]*>(.*?)</h[1-3]>", before, flags=re.S)
    sec = next((x for x in reversed(ids) if x), None)
    head = re.sub(r"<[^>]+>", "", heads[-1]).strip() if heads else None
    return ", ".join(x for x in (f"section #{sec}" if sec else None, f"under heading '{head}'" if head else None)
                     if x) or "top of page"


def build(trajectory: dict, seeded_spec: dict, live: dict[str, bytes], a_files: dict[str, bytes]) -> dict:
    live_text = "\n".join(v.decode("utf-8", "replace") for k, v in live.items() if k.endswith((".html", ".js")))
    a_html = a_files.get("index.html", b"").decode("utf-8", "replace")
    edits = []
    for acc in (trajectory.get("history") or {}).get("accepted") or []:
        for e in acc["patch"]:
            on_live = e["find"] in live_text
            already = e["replace"] in live_text
            edits.append({
                "task_id": acc["task_id"], "round": acc.get("round"), "find": e["find"], "replace": e["replace"],
                "count": e.get("count"), "where": _section(a_html, e["find"]),
                "find_on_live_page": on_live, "replace_text_already_on_live_page": already,
                "how": ("apply as-is: the find text is on the live page" if on_live and not already else
                        "nothing to do: the live page already says this" if already else
                        "the find text exists only on our seeded copy (a planted problem removed the original "
                        "wording); on the live page, add the replacement wording at the same place if you want it"),
            })
    return {"store": seeded_spec["base_url"], "seeded_copy": seeded_spec["id"],
            "not_for_live": [{"id": p["id"], "what": p["what"]} for p in seeded_spec["planted"]],
            "edits": edits}


def to_md(p: dict, confirm: list[dict]) -> str:
    L = ["# DeskTangle: the loop's accepted edits (B), for the store owner", "",
         "**Applied by the store owner, never by us.** We only ever served static copies.", "",
         "**The planted problems are NOT for your live site.** They exist only in our seeded copy A:", ""]
    L += [f"- `{x['id']}`: {x['what']}" for x in p["not_for_live"]]
    L += ["", "## Accepted edits (exact find -> replace)", ""]
    if not p["edits"]:
        L.append("The loop accepted no edit, so there is nothing to apply.")
    for i, e in enumerate(p["edits"], 1):
        L += [f"### {i}. {e['where']} (fix for `{e['task_id']}`, round {e['round']})", "",
              "Find:", "", "```", e["find"], "```", "", "Replace with:", "", "```", e["replace"], "```", "",
              f"- Occurrences on the copy: {e['count']}", f"- On your live page: {e['how']}", ""]
    L += ["## Confirm numbers (AI-shopper runs on the copies, small-n check)", "",
          "| task | original fails | fix fails | control fails | p (fix vs original) | accepted |",
          "|---|---|---|---|---|---|"]
    for c in confirm:
        L.append(f"| {c['task_id']} | {c['original']} | {c['fix']} | {c['control']} | {c['p']} | {c['accepted']} |")
    L += ["", "## How to apply in your source", "",
          "Search your store's page source (or the Whop page editor) for each find text and replace it with the "
          "replacement text, in the same element, keeping its styling. The text appears in the rendered page and, "
          "for this React build, also in the page script; change it where your editor stores it, once. Nothing here "
          "changes prices, checkout or any other fact.", ""]
    return "\n".join(L)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m adtest.polly_patch", description=__doc__.split("\n\n")[0])
    ap.add_argument("--trajectory", default="adtest/loop_run/trajectory.json")
    ap.add_argument("--seed", default="loop/seeded/desktangle.json")
    ap.add_argument("--mirror", default="test_output/adtest/mirror", help="the live page as mirrored for the build")
    ap.add_argument("--site", default="adtest/site/build/a", help="seeded copy A as built")
    ap.add_argument("--out", default="adtest/patches/desktangle-b")
    a = ap.parse_args(argv)
    t = json.loads(Path(a.trajectory).read_text())
    s = json.loads(Path(a.seed).read_text())
    rd = lambda d: {str(f.relative_to(d)): f.read_bytes() for f in Path(d).rglob("*") if f.is_file()}  # noqa: E731
    p = build(t, s, rd(a.mirror), rd(a.site))
    confirm = []
    for at in (t.get("history") or {}).get("attempts") or []:
        c = ((at.get("decision") or {}).get("counts")) or {}
        if c:
            fmt = lambda x: f"{x[0]}/{x[1]}" if x else "-"  # noqa: E731
            pf = c.get("p_fix")
            confirm.append({"task_id": at["task_id"], "original": fmt(c.get("original")), "fix": fmt(c.get("fix")),
                            "control": fmt(c.get("control")), "p": f"{pf:.2g}" if isinstance(pf, float) else "-",
                            "accepted": at.get("outcome")})
    p["confirm"] = confirm
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(p, indent=2, ensure_ascii=False) + "\n")
    out.with_suffix(".md").write_text(to_md(p, confirm) + "\n")
    print(f"wrote {out}.md and {out}.json ({len(p['edits'])} edit(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
