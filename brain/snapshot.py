"""Freeze a page into a brain ``Snapshot`` (docs/agent-brain.md §2, §3).

Reuses ``human.capture`` for the browser, sections, interactive elements and
the screenshot, so the agent brain map lines up pixel-for-pixel with the human
maps. Adds the one missing piece: a text-block extractor (headings,
paragraphs, list items, price-like text, labels), mapped to ``section_idx`` by
bounding-box overlap exactly like ``human.capture.elements``.

String (paid stealth browser) is opt-in here: it is used only when
``use_string=True`` or ``BRAIN_USE_STRING=1``. Otherwise ``STRING_API_KEY`` is
hidden while the browser starts, so ``browser_context`` falls back to local
Chromium.

CLI::

    python -m brain.snapshot URL OUT_DIR SNAPSHOT_ID [--url-label LABEL]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterator

from PIL import Image

from brain.schema import Item, Snapshot, SnapshotSection
from human.capture.browser import browser_context
from human.capture.crops import capture_screenshot
from human.capture.elements import _map_to_section, extract_interactive_elements
from human.capture.models import BoundingBox, InteractiveElement, Section
from human.capture.sections import extract_sections

logger = logging.getLogger(__name__)

TEXT_MAX_CHARS = 200
_LINE_CAP_PX = 48.0
STRING_OPT_IN_ENV = "BRAIN_USE_STRING"

# Must match human.capture.elements._INTERACTIVE_SELECTOR, so text inside an
# element we already captured is not captured twice.
_INTERACTIVE_SELECTOR = 'button, a, [role="button"], input[type="submit"], [data-cta]'

# Runs in the page. Returns visible text blocks in page coordinates.
# Every visible text node outside an interactive element is assigned to its
# "owner": the nearest ancestor that is not display:inline. Text nodes with the
# same owner form one block, so "Students save <b>50%</b>" stays one line and a
# card's heading, price and bullets stay separate. The bbox is the union of the
# text's own rects (not the owner's box, which may be a large container).
_TEXT_BLOCKS_JS = r"""
({interactive, maxChars}) => {
  const PRICE_RE = /([$\u00a3\u20ac]\s?\d)|(\d+(\.\d+)?\s?(USD|EUR|GBP))|(\d+\s?%\s?off)|(\/\s?(mo|month|yr|year)\b)/i;
  const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'svg']);
  const norm = s => s.replace(/\s+/g, ' ').trim();
  const owners = new Map();  // owner element -> {nodes: [], rects: []}
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n;
  while ((n = walker.nextNode())) {
    if (!n.nodeValue || !n.nodeValue.trim()) continue;
    const p = n.parentElement;
    if (!p || SKIP.has(p.tagName) || p.closest(interactive)) continue;
    if (p.checkVisibility && !p.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})) continue;
    let owner = p;
    while (owner.parentElement && owner !== document.body &&
           getComputedStyle(owner).display === 'inline') {
      owner = owner.parentElement;
    }
    const range = document.createRange();
    range.selectNodeContents(n);
    const rects = Array.from(range.getClientRects()).filter(r => r.width > 0 && r.height > 0);
    if (!rects.length) continue;
    if (!owners.has(owner)) owners.set(owner, {nodes: [], rects: []});
    const o = owners.get(owner);
    o.nodes.push(n.nodeValue);
    o.rects.push(...rects);
  }
  const out = [];
  for (const [owner, o] of owners) {
    const text = norm(o.nodes.join(' '));
    if (!text) continue;
    let x1 = Infinity, y1 = Infinity, x2 = -Infinity, y2 = -Infinity;
    for (const r of o.rects) {
      x1 = Math.min(x1, r.left); y1 = Math.min(y1, r.top);
      x2 = Math.max(x2, r.right); y2 = Math.max(y2, r.bottom);
    }
    if (x2 - x1 < 2 || y2 - y1 < 2) continue;  // screen-reader-only text
    const tag = owner.tagName.toLowerCase();
    let role = 'text';
    if (owner.closest('h1,h2,h3,h4,h5,h6,[role="heading"]')) role = 'heading';
    else if (owner.closest('li,dt,dd')) role = 'listitem';
    else if (owner.closest('label,legend,caption')) role = 'label';
    else if (owner.closest('th,td')) role = 'cell';
    if (role !== 'heading' && text.length <= 60 && PRICE_RE.test(text)) role = 'price';
    out.push({
      text: text.length > maxChars ? text.slice(0, maxChars - 1).trimEnd() + '\u2026' : text,
      role,
      x: x1 + window.scrollX, y: y1 + window.scrollY,
      width: x2 - x1, height: y2 - y1,
    });
  }
  return out;
}
"""


# ---------------------------------------------------------------------------
# Browser selection (String is opt-in)
# ---------------------------------------------------------------------------


def string_enabled(use_string: bool | None = None) -> bool:
    """True only when String was explicitly requested."""
    if use_string is not None:
        return use_string
    return os.environ.get(STRING_OPT_IN_ENV, "").strip().lower() in {"1", "true", "yes"}


@contextmanager
def _string_env(use_string: bool) -> Iterator[None]:
    """Hide ``STRING_API_KEY`` unless String is enabled; restore it on exit."""
    if use_string:
        if not os.environ.get("STRING_API_KEY"):
            logger.warning("String requested but STRING_API_KEY is unset; using local Chromium.")
        yield
        return
    saved = os.environ.pop("STRING_API_KEY", None)
    try:
        yield
    finally:
        if saved is not None:
            os.environ["STRING_API_KEY"] = saved


# ---------------------------------------------------------------------------
# Text blocks
# ---------------------------------------------------------------------------


async def extract_text_blocks(page: Any, sections: list[Section]) -> list[dict]:
    """Return visible, non-empty, deduplicated text blocks with ``section_idx``.

    Each dict has ``text``, ``role``, ``bbox`` (BoundingBox) and ``section_idx``.
    Blocks inside interactive elements are skipped. Exact duplicates (same text
    at the same place) are dropped; the same text at two places is kept, since
    a repeated price is a real redundancy the removal map must see.
    """
    raw = await page.evaluate(
        _TEXT_BLOCKS_JS, {"interactive": _INTERACTIVE_SELECTOR, "maxChars": TEXT_MAX_CHARS}
    )
    seen: set[tuple[str, int, int]] = set()
    blocks: list[dict] = []
    for b in raw:
        key = (b["text"], round(b["x"]), round(b["y"]))
        if key in seen:
            continue
        seen.add(key)
        bbox = BoundingBox(x=b["x"], y=b["y"], width=b["width"], height=b["height"])
        blocks.append(
            {
                "text": b["text"],
                "role": b["role"],
                "bbox": bbox,
                "section_idx": _map_to_section(bbox, sections),
            }
        )
    logger.info("Extracted %d text blocks.", len(blocks))
    return blocks


# ---------------------------------------------------------------------------
# Building the snapshot
# ---------------------------------------------------------------------------


def _element_role(el: InteractiveElement) -> str:
    if el.tag == "a":
        return "link"
    if el.tag == "input":
        return "input"
    return "button"


def _bbox_tuple(b: BoundingBox) -> tuple[float, float, float, float]:
    return (round(b.x, 2), round(b.y, 2), round(b.width, 2), round(b.height, 2))


def _reading_order(boxes: list[tuple[BoundingBox, str, Any]]) -> list[tuple[BoundingBox, str, Any]]:
    """Sort by y then x, treating boxes on the same visual line as one row.

    A box joins the current line when its top is above the vertical centre of
    the line's first box, so a 34px button at y=15 and a 17px link at y=23 in
    the same nav bar are ordered left to right.
    """
    rest = sorted(boxes, key=lambda b: (b[0].y, b[0].x))
    out: list[tuple[BoundingBox, str, Any]] = []
    line: list[tuple[BoundingBox, str, Any]] = []
    line_mid = float("-inf")
    for entry in rest:
        b = entry[0]
        if line and b.y < line_mid:
            line.append(entry)
            continue
        out.extend(sorted(line, key=lambda e: e[0].x))
        line = [entry]
        # Cap so one tall block (a long paragraph) cannot swallow a column.
        line_mid = b.y + min(b.height, _LINE_CAP_PX) / 2
    out.extend(sorted(line, key=lambda e: e[0].x))
    return out


def build_items(
    elements: list[InteractiveElement], text_blocks: list[dict]
) -> list[Item]:
    """Merge elements and text blocks into reading order and assign refs.

    Reading order: sort by y, then x. Elements get ``el:N`` and text blocks
    ``text:S:N`` (S = section_idx or ``x`` if unmatched, N = block number within
    that section), both numbered in reading order, 0-based.
    """
    pending: list[tuple[BoundingBox, str, Any]] = []
    for el in elements:
        pending.append((el.bbox, "element", el))
    for tb in text_blocks:
        pending.append((tb["bbox"], "text", tb))
    ordered = [(kind, obj) for _b, kind, obj in _reading_order(pending)]

    items: list[Item] = []
    el_n = 0
    text_n: dict[str, int] = {}
    for kind, obj in ordered:
        if kind == "element":
            text = obj.text if obj.text else (obj.href or "")
            items.append(
                Item(
                    ref=f"el:{el_n}",
                    kind="element",
                    role=_element_role(obj),
                    text=" ".join(text.split())[:TEXT_MAX_CHARS],
                    bbox=_bbox_tuple(obj.bbox),
                    section_idx=obj.section_idx,
                    clickable=True,
                )
            )
            el_n += 1
        else:
            s = "x" if obj["section_idx"] is None else str(obj["section_idx"])
            n = text_n.get(s, 0)
            text_n[s] = n + 1
            items.append(
                Item(
                    ref=f"text:{s}:{n}",
                    kind="text",
                    role=obj["role"],
                    text=obj["text"],
                    bbox=_bbox_tuple(obj["bbox"]),
                    section_idx=obj["section_idx"],
                    clickable=False,
                )
            )
    return items


async def capture_snapshot(
    url: str,
    out_dir: str,
    snapshot_id: str,
    use_string: bool | None = None,
) -> Snapshot:
    """Capture *url* into a frozen :class:`Snapshot`.

    Saves the full-page screenshot as ``<out_dir>/<snapshot_id>.png``. Uses
    local Chromium unless String is explicitly enabled (see module docstring).
    Does not write the JSON; call :func:`save_snapshot` for that.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    use = string_enabled(use_string)

    with _string_env(use):
        async with browser_context() as (_browser, page):
            await page.goto(url, wait_until="networkidle", timeout=60_000)
            # Element boxes are viewport-relative; at scroll 0 they are page coords.
            await page.evaluate("window.scrollTo(0, 0)")
            sections = await extract_sections(page)
            elements = await extract_interactive_elements(page, sections)
            text_blocks = await extract_text_blocks(page, sections)
            tmp_shot = await capture_screenshot(page, out / f".{snapshot_id}.tmp")

    shot = out / f"{snapshot_id}.png"
    tmp_shot.replace(shot)
    tmp_shot.parent.rmdir()
    with Image.open(shot) as img:
        page_size = (int(img.width), int(img.height))

    snap = Snapshot(
        snapshot_id=snapshot_id,
        url=url,
        screenshot_path=str(shot),
        page_size=page_size,
        sections=[
            SnapshotSection(idx=s.index, name=s.name, bbox=_bbox_tuple(s.bbox))
            for s in sections
        ],
        items=build_items(elements, text_blocks),
    )
    logger.info(
        "Snapshot %s: %d sections, %d items (%d clickable).",
        snapshot_id, len(snap.sections), len(snap.items), len(snap.clickable()),
    )
    return snap


# ---------------------------------------------------------------------------
# JSON round trip
# ---------------------------------------------------------------------------


def save_snapshot(snap: Snapshot, path: str | Path) -> Path:
    """Write *snap* as JSON.

    ``screenshot_path`` is stored relative to the JSON file when the screenshot
    sits under the JSON's directory, so committed fixtures stay portable.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(snap)
    shot = Path(snap.screenshot_path)
    try:
        data["screenshot_path"] = str(shot.resolve().relative_to(path.parent.resolve()))
    except ValueError:
        data["screenshot_path"] = str(shot)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return path


def _tuple4(v: Any) -> tuple[float, float, float, float]:
    return (float(v[0]), float(v[1]), float(v[2]), float(v[3]))


def load_snapshot(path: str | Path) -> Snapshot:
    """Read a JSON snapshot. A relative screenshot path is resolved against the JSON's directory."""
    path = Path(path)
    data = json.loads(path.read_text())
    shot = Path(data["screenshot_path"])
    if not shot.is_absolute():
        shot = (path.parent / shot).resolve()
    return Snapshot(
        snapshot_id=data["snapshot_id"],
        url=data["url"],
        screenshot_path=str(shot),
        page_size=(int(data["page_size"][0]), int(data["page_size"][1])),
        sections=[
            SnapshotSection(idx=s["idx"], name=s["name"], bbox=_tuple4(s["bbox"]))
            for s in data["sections"]
        ],
        items=[
            Item(
                ref=i["ref"],
                kind=i["kind"],
                role=i["role"],
                text=i["text"],
                bbox=_tuple4(i["bbox"]),
                section_idx=i["section_idx"],
                clickable=i["clickable"],
                visible=i.get("visible", True),
            )
            for i in data["items"]
        ],
    )


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Capture a page into a brain Snapshot JSON.")
    ap.add_argument("url")
    ap.add_argument("out_dir")
    ap.add_argument("snapshot_id")
    ap.add_argument("--url-label", help="store this instead of the URL (e.g. to avoid local paths)")
    ap.add_argument("--string", action="store_true", help="use the String browser (costs money)")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    snap = asyncio.run(
        capture_snapshot(args.url, args.out_dir, args.snapshot_id, use_string=args.string or None)
    )
    if args.url_label:
        snap.url = args.url_label
    out = save_snapshot(snap, Path(args.out_dir) / f"{args.snapshot_id}.json")
    print(f"{out}: {len(snap.items)} items, {len(snap.clickable())} clickable, "
          f"{len(snap.sections)} sections, page {snap.page_size}")


if __name__ == "__main__":
    main()
