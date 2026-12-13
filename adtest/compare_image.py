"""A vs B pack section side by side, from the scans' screenshots: adtest/deploy/compare.png.

    .venv/bin/python -m adtest.compare_image
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
LABELS = {"a": "A: seeded copy (planted problems)", "b": "B: agent-designed full fix"}


def crop(v: str) -> Image.Image:
    d = json.loads((ROOT / "adtest" / "scans" / v / "scan_result.json").read_text())
    box = next(s["bbox"] for s in d["capture"]["sections"] if s["name"] == "packs")
    im = Image.open(ROOT / "adtest" / "scans" / v / "screenshot.png").convert("RGB")
    c = im.crop((60, max(0, int(box["y"]) - 20), 1220, min(im.size[1], int(box["y"] + box["h"]) + 280)))
    canvas = Image.new("RGB", (c.size[0], c.size[1] + 40), "white")
    canvas.paste(c, (0, 40))
    ImageDraw.Draw(canvas).text((10, 12), LABELS[v], fill="black")
    return canvas


def main() -> None:
    a, b = crop("a"), crop("b")
    out = Image.new("RGB", (a.size[0] + b.size[0] + 20, max(a.size[1], b.size[1])), "white")
    out.paste(a, (0, 0))
    out.paste(b, (a.size[0] + 20, 0))
    dest = ROOT / "adtest" / "deploy" / "compare.png"
    out.save(dest)
    print(f"wrote {dest} {out.size}")


if __name__ == "__main__":
    main()
