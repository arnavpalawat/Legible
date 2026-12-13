"""Write the two folders the store owner deploys as Whop websites: adtest/deploy/desktangle-{a,b}/.

    .venv/bin/python -m adtest.make_deploy

Each folder has edits.json (exact find -> replace on the ORIGINAL DeskTangle source; B is standalone: the four
planted problems, then the loop's accepted fixes), apply_edits.py, tracker.html, README.md and preview/ (our built
static copy of that variant, adtest/site/build). Refuses unless: A's source edits pass the seeded truthfulness
check, B's extra edits are exactly the loop's accepted patch (adtest/loop_run/trajectory.json), and the preview
text of B differs from A by exactly those sentences.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "adtest" / "deploy"
SEED = ROOT / "loop" / "seeded" / "desktangle.json"
TRAJ = ROOT / "adtest" / "loop_run" / "trajectory.json"
BUILD = ROOT / "adtest" / "site" / "build"
COLLECTOR = "COLLECTOR_URL"  # replaced by the URL `modal deploy adtest/collector.py` prints (workspace-specific)

# The planted problems (loop/seeded/desktangle.json) as they read in the source: the same text the mirror's
# rendered HTML and compiled script carry, written the way it appears once in the React source.
SOURCE_PLANTS = [
    *[{"id": "counts-off-cards", "find": f"Kraft box · {n} clips · Graphite or Sand",
       "replace": "Kraft box · Graphite or Sand", "count": 1} for n in (6, 12, 24)],
    {"id": "compare-without-counts", "find": "<th>Clips</th>", "replace": "", "count": 1},
    {"id": "compare-without-counts", "find": r"<td>\{\s*\w+\.clips\s*\}</td>", "replace": "", "count": 1,
     "regex": True, "note": "the compare table's Clips cell, e.g. <td>{p.clips}</td>"},
    *[{"id": "included-list-without-counts", "find": f"{n} magnetic clips", "replace": "Magnetic clips", "count": 1}
      for n in (6, 12, 24)],
    {"id": "vague-hero-cta", "find": "Shop kits", "replace": "Learn more", "count": 1},
]


HELPER = "Need more than 24 clips? Set Quantity to 2 or more on any pack."


def source_design(design: dict) -> list[dict]:
    """adtest/b_design.json (written against the built page and its compiled script) as source-level edits on the
    ORIGINAL React source: the same visible text, written the way it appears once in the source."""
    css = next(e for e in design["edits"] if e["find"].startswith(".price{"))
    rules = css["replace"][len(css["find"]):]
    return [
        {"id": "hero-names-pack-sizes", "find": "Shop kits", "replace": "Shop kits: packs of 6, 12 or 24 clips",
         "count": 1},
        {"id": "card-clip-count-price-per-clip-badge", "regex": True, "count": 1,
         "find": r'(<h3>\{(\w+)\.name\}</h3>)(\s*)(<div className="price">\{(\w+)\(\2\.price\)\}</div>)',
         "replace": ('{\\2.name === "Studio Kit" && <div className="badge">Best value per clip</div>}\\3\\1\\3'
                     '<div className="clips-big">{`${\\2.clips} clips`}</div>\\3\\4\\3'
                     '<div className="perclip">{`${\\5(\\2.price / \\2.clips)} per clip`}</div>'),
         "note": ("the pack card's name and price, e.g. <h3>{p.name}</h3> <div className=\"price\">{money(p.price)}"
                  "</div>; adds the badge (Studio Kit is the cheapest per clip: $1.63 vs $2.00 and $2.33), the "
                  "clip count headline and the price per clip")},
        {"id": "helper-under-packs", "regex": True, "count": 1,
         "find": r'(<div className="grid">[\s\S]*?</div>)(\s*</section>)',
         "replace": f'\\1\n<p className="helper">{HELPER}</p>\\2',
         "note": "right after the packs grid, inside the packs section"},
        {"id": "styles", "append_css": ".price", "text": rules.replace("}", "}\n").strip(),
         "note": "appended to the stylesheet that styles .price"},
    ]


def checks(seed: dict, traj: dict) -> list[dict]:
    from loop.seeded import desktangle  # noqa: PLC0415

    ids = {p["id"] for p in seed["planted"]}
    assert {e["id"] for e in SOURCE_PLANTS} == ids, "every planted problem, and only those"
    plain = [e for e in SOURCE_PLANTS if not e.get("regex")]
    probs = desktangle.check_truthful({**seed, "planted": [{**p, "edits": [e for e in plain if e["id"] == p["id"]]}
                                                           for p in seed["planted"]]})
    assert not probs, probs
    acc = traj["history"]["accepted"]
    fixes = [{"id": f"loop-fix:{a['task_id']}", "find": e["find"], "replace": e["replace"], "count": 1}
             for a in acc for e in a["patch"]]
    assert [(f["find"], f["replace"]) for f in fixes] == [(e["find"], e["replace"]) for e in traj["combined_patch"]]
    return fixes


def visible(html: str) -> list[str]:
    from loop.guardrails import visible_text  # noqa: PLC0415

    return [ln.strip() for ln in re.split(r"[\n]+", visible_text(html)) if ln.strip()]


def preview(variant: str, dest: Path) -> str:
    """Our built copy of the variant, openable from disk (relative paths, no tracker)."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(BUILD / variant, dest)
    shutil.copytree(BUILD / "_m", dest / "_m")
    for p in dest.rglob("index.html"):
        depth = len(p.relative_to(dest).parts) - 1
        up = "../" * depth
        t = p.read_text()
        t = re.sub(r'<script id="adtest-config".*?</script><script src="/_t/rrweb.js" defer></script>'
                   r'<script src="/_t/tracker.js" defer></script>', "", t, flags=re.S)
        t = t.replace(f'"/_{variant}/', f'"{up}_{variant}/').replace('"/_m/', f'"{up}_m/')
        p.write_text(t)
    return (dest / "index.html").read_text()


README = """# DeskTangle {V}: a Whop website for the ad test

{what}

The ad test sends one ad to this site and another ad to the other one (desktangle-{other}). Applied by you,
never by us; your live store stays as it is.

1. **Copy your repo** (never edit the live store's): `cp -r ~/desktangle ~/desktangle-{v}`
2. **Apply the edits:** `python apply_edits.py ~/desktangle-{v}` (dry run), then
   `python apply_edits.py ~/desktangle-{v} --write`. It refuses and prints the mismatch if any find text is not
   found exactly once; post that output on issue #1.
3. **Add the tracker tag** from `tracker.html` before `</head>` (or at the end of `<body>`), with `COLLECTOR_URL`
   replaced by the URL Krish or you get from `.venv/bin/modal deploy adtest/collector.py`. It shows the visible
   notice "Design study: this page records scrolling, pointer movement and clicks under a random ID. No typing,
   name, email or IP address is stored." with a link to the privacy page.
4. **Deploy as a new Whop website** (a new app/subdomain, e.g. `desktangle-{v}`): `whop apps deploy`. Keep
   checkout unavailable ("Orders are unavailable"), exactly as on your store: nobody may be charged.
5. **Post the URL on issue #1.** Before any ad runs, `adtest/verify_deployed.py` checks that the deployed text
   equals `preview/` and `adtest/launch.sh` refuses if it does not.

`preview/index.html` is our built copy of this variant: open it to see what the deployed page should say.
"""


def main() -> int:
    seed, traj = json.loads(SEED.read_text()), json.loads(TRAJ.read_text())
    fixes = checks(seed, traj)  # the loop's accepted fix: recorded (round 1), not deployed
    design = json.loads((ROOT / "adtest" / "b_design.json").read_text())
    variants = {
        "a": {"what": ("A = your DeskTangle page with the four planted problems of our seeded copy (each only removes "
                       "or vaguens text your page shows): " + "; ".join(p["what"] for p in seed["planted"]) + "."),
              "edits": SOURCE_PLANTS},
        "b": {"what": ("B = the AGENT-DESIGNED FULL FIX (written by Claude on Krish's instruction; not the loop's "
                       "output): your original page, so none of the four planted problems, plus a visible redesign "
                       "of the packs built only from your catalog: the hero link says 'Shop kits: packs of 6, 12 or "
                       "24 clips'; each card shows its clip count as a large headline and its price per clip under "
                       "the price; a 'Best value per clip' badge on the Studio Kit (the cheapest per clip); and a "
                       "line under the packs: '" + HELPER + "'"),
              "edits": source_design(design)},
    }
    texts = {}
    for v, d in variants.items():
        f = OUT / f"desktangle-{v}"
        f.mkdir(parents=True, exist_ok=True)
        (f / "edits.json").write_text(json.dumps({
            "variant": v, "store": seed["base_url"], "what": d["what"], "applies_to": "the ORIGINAL DeskTangle source",
            "planted_problems": [{k: p[k] for k in ("id", "kind", "what")} for p in seed["planted"]],
            "design": "adtest/b_design.json (agent-designed full fix)" if v == "b" else None,
            "loop_round_1_fix_not_deployed": fixes if v == "b" else None,
            "edits": d["edits"]}, indent=2, ensure_ascii=False) + "\n")
        shutil.copyfile(ROOT / "adtest" / "deploy_apply_edits.py", f / "apply_edits.py")
        (f / "tracker.html").write_text(
            f'<script src="{COLLECTOR}/_t/tracker.js" data-variant="{v}" data-endpoint="{COLLECTOR}" defer></script>\n')
        (f / "README.md").write_text(README.format(V=v.upper(), v=v, other="b" if v == "a" else "a", what=d["what"]))
        texts[v] = visible(preview(v, f / "preview"))
    diff = [ln for ln in difflib.unified_diff(texts["a"], texts["b"], lineterm="", n=0)
            if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    (OUT / "preview_diff.txt").write_text("\n".join(diff) + "\n")
    print("\n".join(diff))
    added = " ".join(ln[1:] for ln in diff if ln.startswith("+"))
    want = ["Shop kits: packs of 6, 12 or 24 clips", "Best value per clip", "$1.63 per clip", "24 clips", HELPER,
            "Kraft box · 24 clips · Graphite or Sand"]
    miss = [w for w in want if w not in added]
    if miss:
        print(f"REFUSED: preview B lacks {miss}", file=sys.stderr)
        return 2
    print(f"wrote {OUT}/desktangle-a and desktangle-b")
    return 0


if __name__ == "__main__":
    sys.exit(main())
