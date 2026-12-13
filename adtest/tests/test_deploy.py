"""The two deploy folders: apply_edits.py on a source tree shaped like DeskTangle's, and the previews."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "adtest" / "deploy"

SOURCE = """const packs = [
  { name: "Clip Set", price: 14, clips: 6, spec: "Kraft box · 6 clips · Graphite or Sand",
    blurb: "A starter set for one monitor or laptop cable run.", inc: ["6 magnetic clips", "2 adhesive mounting plates"] },
  { name: "Desk Kit", price: 24, clips: 12, spec: "Kraft box · 12 clips · Graphite or Sand",
    blurb: "Enough clips to organize a full desk, from charger to keyboard.", inc: ["12 magnetic clips"] },
  { name: "Studio Kit", price: 39, clips: 24, spec: "Kraft box · 24 clips · Graphite or Sand",
    blurb: "For multi-monitor and studio setups with lots of cables.", inc: ["24 magnetic clips"] },
];
export function Page() {
  return (<main><a className="low" href="#packs">Shop kits</a>
    <table><tbody><tr><th>Pack</th><th>Clips</th><th>Price</th></tr>
    {packs.map((p) => <tr key={p.name}><td>{p.name}</td><td>{p.clips}</td><td>${p.price}</td></tr>)}</tbody></table>
  </main>);
}
"""


def tool(variant: str):
    spec = importlib.util.spec_from_file_location(f"apply_{variant}", DEPLOY / f"desktangle-{variant}" / "apply_edits.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tree(tmp: Path) -> Path:
    (tmp / "src" / "routes").mkdir(parents=True)
    (tmp / "src" / "routes" / "index.tsx").write_text(SOURCE)
    (tmp / "node_modules" / "x").mkdir(parents=True)
    (tmp / "node_modules" / "x" / "i.js").write_text("Shop kits")  # skipped
    return tmp


def test_a_and_b_apply_to_the_original_source(tmp_path):
    for v in ("a", "b"):
        src = tree(tmp_path / v)
        assert tool(v).main([str(src)]) == 0  # dry run writes nothing
        assert (src / "src" / "routes" / "index.tsx").read_text() == SOURCE
        assert tool(v).main([str(src), "--write"]) == 0
        out = (src / "src" / "routes" / "index.tsx").read_text()
        assert "Learn more" in out and "Shop kits" not in out and "<th>Clips</th>" not in out
        assert "{p.clips}</td>" not in out and "Kraft box · Graphite or Sand" in out
        assert '"Magnetic clips"' in out and "$${p.price}" not in out and "${p.price}" in out
        added = ["run. 6 magnetic clips.", "keyboard. 12 magnetic clips.", "cables. 24 magnetic clips."]
        assert all((s in out) == (v == "b") for s in added)


def test_refuses_when_the_source_is_not_the_original(tmp_path, capsys):
    src = tree(tmp_path)
    (src / "src" / "routes" / "index.tsx").write_text(SOURCE.replace("Shop kits", "Shop packs"))
    assert tool("a").main([str(src), "--write"]) == 2
    assert "Shop kits" in capsys.readouterr().err
    assert "Shop packs" in (src / "src" / "routes" / "index.tsx").read_text()  # nothing written


def test_folders_are_complete_and_b_is_a_plus_the_accepted_fix():
    traj = json.loads((ROOT / "adtest" / "loop_run" / "trajectory.json").read_text())
    a = json.loads((DEPLOY / "desktangle-a" / "edits.json").read_text())
    b = json.loads((DEPLOY / "desktangle-b" / "edits.json").read_text())
    assert b["edits"][:len(a["edits"])] == a["edits"]
    assert [(e["find"], e["replace"]) for e in b["edits"][len(a["edits"]):]] == \
        [(e["find"], e["replace"]) for e in traj["combined_patch"]]
    for v in ("a", "b"):
        f = DEPLOY / f"desktangle-{v}"
        assert {"edits.json", "apply_edits.py", "tracker.html", "README.md"} <= {p.name for p in f.iterdir()}
        assert f'data-variant="{v}"' in (f / "tracker.html").read_text()
        page = (f / "preview" / "index.html").read_text()
        assert "tracker.js" not in page and "__ADTEST_CONFIG__" not in page and "Learn more" in page
