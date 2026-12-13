"""Freeze a page into a brain ``Snapshot`` (docs/agent-brain.md §2, §3).

Reuses ``human.capture`` for the browser, sections, interactive elements and
the screenshot, so the agent brain map lines up pixel-for-pixel with the human
maps. Adds the one missing piece: a text-block extractor (headings,
paragraphs, list items, price-like text, labels).

Sections nest (a pricing block holds one section per plan card). Every item,
element or text, is assigned to its INNERMOST section: the smallest section
holding it, by the same intersection-area overlap ``human.capture.elements``
uses (``brain.prompt.innermost_section``). ``human.capture`` itself maps
elements to the outer section, so element sections are re-assigned here.
Items are stored in rendered reading order: depth first over the section
tree, and within a section top to bottom, left to right
(``brain.prompt.ordered_items``), so side-by-side cards read card by card.
The parent link of each section is derived from the section boxes
(``brain.prompt.section_parents``) and also written to the JSON as
``parent`` for readers; loading ignores it.

The brain's reading order must not depend on the human segmenter's
thresholds (its minimum section height decides whether a nav bar, footer or
small FAQ block gets a section at all). So every item left outside all
sections is placed by page position among the top-level sections, and each
run of such items between two top-level sections becomes one synthetic
top-level section (``synthetic_sections``): ``header`` above the first,
``footer`` below the last, ``between <A> and <B>`` otherwise. The nav reads
first and the footer last either way.

String stealth browser is used automatically when ``STRING_API_KEY`` is set.
Otherwise ``browser_context`` falls back to local Chromium.

CLI::

    python -m brain.snapshot URL OUT_DIR SNAPSHOT_ID [--url-label LABEL]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

from PIL import Image

from brain.prompt import (
    innermost_section,
    layout_items,
    ordered_items,
    reading_order,
    section_parents,
)
from brain.schema import Item, Snapshot, SnapshotSection
from human.capture.browser import browser_context
from human.capture.crops import capture_screenshot
from human.capture.elements import extract_interactive_elements
from human.capture.models import BoundingBox, InteractiveElement, Section
from human.capture.sections import extract_sections

logger = logging.getLogger(__name__)

TEXT_MAX_CHARS = 200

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
# Text blocks
# ---------------------------------------------------------------------------


async def extract_text_blocks(page: Any, sections: list[Section]) -> list[dict]:
    """Return visible, non-empty, deduplicated text blocks with ``section_idx``
    (the innermost section holding the block).

    Each dict has ``text``, ``role``, ``bbox`` (BoundingBox) and ``section_idx``.
    Blocks inside interactive elements are skipped. Exact duplicates (same text
    at the same place) are dropped; the same text at two places is kept, since
    a repeated price is a real redundancy the removal map must see.
    """
    raw = await page.evaluate(
        _TEXT_BLOCKS_JS, {"interactive": _INTERACTIVE_SELECTOR, "maxChars": TEXT_MAX_CHARS}
    )
    snap_sections = _snapshot_sections(sections)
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
                "section_idx": innermost_section(_box(bbox), snap_sections),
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


def _box(b: BoundingBox) -> tuple[float, float, float, float]:
    return (b.x, b.y, b.width, b.height)


def _snapshot_sections(sections: list[Section]) -> list[SnapshotSection]:
    return [SnapshotSection(idx=s.index, name=s.name, bbox=_bbox_tuple(s.bbox)) for s in sections]


def synthetic_sections(items: list[Item], sections: list[SnapshotSection]) -> list[SnapshotSection]:
    """Give every item with no section a synthetic top-level section.

    Items are placed by page position (``reading_order``: y, then x) among
    the top-level section blocks. Each run of unsectioned items between two
    consecutive blocks becomes one section: ``header`` before the first,
    ``footer`` after the last, ``between <A> and <B>`` otherwise (``page``
    when there are no sections). Sets ``section_idx`` on those items and
    returns the new sections; idx continue after the largest existing one.
    """
    loose = [i for i in items if i.section_idx is None]
    if not loose:
        return []
    roots = layout_items([i for i in items if i.section_idx is not None], sections)
    names = {s.idx: s.name for s in sections}
    seq = [e for _b, e in reading_order([(n.box, n) for n in roots] + [(i.bbox, i) for i in loose])]

    runs: list[tuple[Any, list[Item], Any]] = []  # (block before, items, block after)
    prev: Any = None
    cur: list[Item] = []
    for e in seq:
        if isinstance(e, Item):
            cur.append(e)
            continue
        if cur:
            runs.append((prev, cur, e))
            cur = []
        prev = e
    if cur:
        runs.append((prev, cur, None))

    next_idx = max((s.idx for s in sections), default=-1) + 1
    out: list[SnapshotSection] = []
    for before, run, after in runs:
        if before is None and after is None:
            name = "page"
        elif before is None:
            name = "header"
        elif after is None:
            name = "footer"
        else:
            name = f"between {names.get(before.idx, before.idx)} and {names.get(after.idx, after.idx)}"
        x1 = min(i.bbox[0] for i in run)
        y1 = min(i.bbox[1] for i in run)
        x2 = max(i.bbox[0] + i.bbox[2] for i in run)
        y2 = max(i.bbox[1] + i.bbox[3] for i in run)
        bbox = (round(x1, 2), round(y1, 2), round(x2 - x1, 2), round(y2 - y1, 2))
        out.append(SnapshotSection(idx=next_idx, name=name, bbox=bbox, synthetic=True))
        for i in run:
            i.section_idx = next_idx
        next_idx += 1
    return out


def build_items(
    elements: list[InteractiveElement],
    text_blocks: list[dict],
    sections: list[SnapshotSection] | None = None,
) -> tuple[list[Item], list[SnapshotSection]]:
    """Merge elements and text blocks into reading order and assign refs.

    With ``sections``, every item is (re)assigned to its innermost section,
    items outside every section get a synthetic section
    (``synthetic_sections``), and items are ordered depth first over the
    section tree (module docstring); without, the given ``section_idx``
    values are kept. Elements get ``el:N`` and text blocks ``text:S:N``
    (S = section_idx or ``x`` if unmatched, N = block number within that
    section), both numbered in reading order, 0-based.

    Returns the items and the sections (the given ones plus any synthetic).
    """
    staged: list[Item] = []  # temporary refs until the order is known
    for n, el in enumerate(elements):
        sec = innermost_section(_box(el.bbox), sections) if sections is not None else el.section_idx
        text = el.text if el.text else (el.href or "")
        staged.append(
            Item(
                ref=f"_el{n}",
                kind="element",
                role=_element_role(el),
                text=" ".join(text.split())[:TEXT_MAX_CHARS],
                bbox=_bbox_tuple(el.bbox),
                section_idx=sec,
                clickable=True,
            )
        )
    for n, tb in enumerate(text_blocks):
        sec = innermost_section(_box(tb["bbox"]), sections) if sections is not None else tb["section_idx"]
        staged.append(
            Item(
                ref=f"_tx{n}",
                kind="text",
                role=tb["role"],
                text=tb["text"],
                bbox=_bbox_tuple(tb["bbox"]),
                section_idx=sec,
                clickable=False,
            )
        )
    all_sections = list(sections or [])
    if sections is not None:
        all_sections += synthetic_sections(staged, all_sections)
    ordered = ordered_items(staged, all_sections)

    items: list[Item] = []
    el_n = 0
    text_n: dict[str, int] = {}
    for it in ordered:
        if it.kind == "element":
            it.ref = f"el:{el_n}"
            el_n += 1
        else:
            s = "x" if it.section_idx is None else str(it.section_idx)
            n = text_n.get(s, 0)
            text_n[s] = n + 1
            it.ref = f"text:{s}:{n}"
        items.append(it)
    return items, all_sections


async def capture_snapshot(
    url: str,
    out_dir: str,
    snapshot_id: str,
) -> Snapshot:
    """Capture *url* into a frozen :class:`Snapshot`.

    Saves the full-page screenshot as ``<out_dir>/<snapshot_id>.png``. Uses
    String stealth browser when ``STRING_API_KEY`` is set, otherwise local
    Chromium. Does not write the JSON; call :func:`save_snapshot` for that.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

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

    items, snap_sections = build_items(elements, text_blocks, _snapshot_sections(sections))
    snap = Snapshot(
        snapshot_id=snapshot_id,
        url=url,
        screenshot_path=str(shot),
        page_size=page_size,
        sections=snap_sections,
        items=items,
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
    parents = section_parents(snap.sections)
    for sec in data["sections"]:
        sec["parent"] = parents.get(sec["idx"])  # informational; load derives it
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
            SnapshotSection(
                idx=s["idx"], name=s["name"], bbox=_tuple4(s["bbox"]),
                synthetic=bool(s.get("synthetic", False)),
            )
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
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    snap = asyncio.run(
        capture_snapshot(args.url, args.out_dir, args.snapshot_id)
    )
    if args.url_label:
        snap.url = args.url_label
    out = save_snapshot(snap, Path(args.out_dir) / f"{args.snapshot_id}.json")
    print(f"{out}: {len(snap.items)} items, {len(snap.clickable())} clickable, "
          f"{len(snap.sections)} sections, page {snap.page_size}")


if __name__ == "__main__":
    main()
