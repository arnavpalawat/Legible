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
function Card({ p }) {
  return (<div className="card">
      <h3>{p.name}</h3>
      <div className="price">{money(p.price)}</div>
      <p className="spec">{p.spec}</p>
    </div>);
}
export function Page() {
  return (<main><a className="low" href="#packs">Shop kits</a>
    <section className="sec" id="packs">
      <h2>Magnetic cable clip packs</h2>
      <div className="grid">{packs.map((p) => <Card key={p.name} p={p} />)}</div>
    </section>
    <table><tbody><tr><th>Pack</th><th>Clips</th><th>Price</th></tr>
    {packs.map((p) => <tr key={p.name}><td>{p.name}</td><td>{p.clips}</td><td>${p.price}</td></tr>)}</tbody></table>
  </main>);
}
"""
CSS = ".card { padding: 0 }\n.price { margin: 4px 0; font-size: 20px; font-weight: 700 }\n"


def tool(variant: str):
    spec = importlib.util.spec_from_file_location(f"apply_{variant}", DEPLOY / f"desktangle-{variant}" / "apply_edits.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tree(tmp: Path) -> Path:
    (tmp / "src" / "routes").mkdir(parents=True)
    (tmp / "src" / "routes" / "index.tsx").write_text(SOURCE)
    (tmp / "src" / "styles.css").write_text(CSS)
    (tmp / "node_modules" / "x").mkdir(parents=True)
    (tmp / "node_modules" / "x" / "i.js").write_text("Shop kits")  # skipped
    return tmp


def test_a_applies_the_planted_problems_to_the_original_source(tmp_path):
    src = tree(tmp_path)
    assert tool("a").main([str(src)]) == 0  # dry run writes nothing
    assert (src / "src" / "routes" / "index.tsx").read_text() == SOURCE
    assert tool("a").main([str(src), "--write"]) == 0
    out = (src / "src" / "routes" / "index.tsx").read_text()
    assert "Learn more" in out and "Shop kits" not in out and "<th>Clips</th>" not in out
    assert "{p.clips}</td>" not in out and "Kraft box · Graphite or Sand" in out and '"Magnetic clips"' in out
    assert "${p.price}" in out  # untouched


def test_b_applies_the_agent_design_to_the_original_source(tmp_path):
    src = tree(tmp_path)
    assert tool("b").main([str(src), "--write"]) == 0
    out = (src / "src" / "routes" / "index.tsx").read_text()
    assert "Shop kits: packs of 6, 12 or 24 clips" in out and "Kraft box · 24 clips" in out
    assert '{p.name === "Studio Kit" && <div className="badge">Best value per clip</div>}' in out
    assert '<div className="clips-big">{`${p.clips} clips`}</div>' in out
    assert '<div className="perclip">{`${money(p.price / p.clips)} per clip`}</div>' in out
    assert out.index('<p className="helper">Need more than 24 clips?') > out.index('<div className="grid">')
    assert out.index('<p className="helper">') < out.index("</section>")
    css = (src / "src" / "styles.css").read_text()
    assert css.startswith(CSS.rstrip("\n")) and ".clips-big{" in css and ".badge{" in css


def test_refuses_when_the_source_is_not_the_original(tmp_path, capsys):
    src = tree(tmp_path)
    (src / "src" / "routes" / "index.tsx").write_text(SOURCE.replace("Shop kits", "Shop packs"))
    assert tool("a").main([str(src), "--write"]) == 2
    assert "Shop kits" in capsys.readouterr().err
    assert "Shop packs" in (src / "src" / "routes" / "index.tsx").read_text()  # nothing written


def test_folders_are_complete():
    for v in ("a", "b"):
        f = DEPLOY / f"desktangle-{v}"
        assert {"edits.json", "apply_edits.py", "tracker.html", "README.md"} <= {p.name for p in f.iterdir()}
        assert f'data-variant="{v}"' in (f / "tracker.html").read_text()
        page = (f / "preview" / "index.html").read_text()
        assert "tracker.js" not in page and "__ADTEST_CONFIG__" not in page
    b = (DEPLOY / "desktangle-b" / "preview" / "index.html").read_text()
    assert "$1.63 per clip" in b and "Best value per clip" in b
    assert json.loads((DEPLOY / "desktangle-b" / "edits.json").read_text())["design"].startswith("adtest/b_design")
