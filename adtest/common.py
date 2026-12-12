"""Shared helpers: canonical JSON + hashing, and the analysis "bands" derived from a
human scan (``human/output/scan_result.py`` schema).

Why bands and not every scan section: the scan's sections nest (a page-wide container
holds the hero, the pricing grid holds one section per card) and sit side by side
(cards in a row). A visitor's scroll position can only tell vertical bands apart, so
the unit of analysis is a set of non-overlapping, (nearly) full-width sections, top to
bottom. The same bands are used for the predictions, the in-page logger and the
analysis, so all three talk about the same regions.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
CONTAIN_TOL = 4.0  # px slack when testing vertical containment
SCAN_VIEWPORT = {"w": 1280, "h": 800}  # human.capture.browser's viewport


def canonical_json(obj: Any) -> bytes:
    """Stable bytes for hashing: sorted keys, no whitespace, UTF-8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: str | Path) -> str:
    return sha256_bytes(Path(p).read_bytes())


def png_size(p: str | Path) -> tuple[int, int] | None:
    """(width, height) from a PNG's IHDR chunk, without PIL."""
    try:
        head = Path(p).read_bytes()[:24]
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    w, h = struct.unpack(">II", head[16:24])
    return w, h


def load_scan(path: str | Path) -> dict:
    d = json.loads(Path(path).read_text())
    for key in ("meta", "capture", "gaze"):
        if key not in d:
            raise ValueError(f"{path}: not a scan_result.json (missing {key!r})")
    return d


def page_height(scan: dict, scan_path: str | Path | None = None) -> float:
    """Document height the scan saw: the screenshot's height when it sits next to
    scan_result.json, else the lowest section bottom or last scroll position + viewport."""
    if scan_path is not None:
        shot = scan.get("capture", {}).get("screenshot_path") or "screenshot.png"
        size = png_size(Path(scan_path).parent / Path(shot).name)
        if size:
            return float(size[1])
    bottoms = [s["bbox"]["y"] + s["bbox"]["h"] for s in scan["capture"]["sections"]]
    scrolls = [e["scroll_y"] + SCAN_VIEWPORT["h"] for e in scan["capture"].get("scroll_log", [])]
    return float(max(bottoms + scrolls + [SCAN_VIEWPORT["h"]]))


def _contains(outer: dict, inner: dict) -> bool:
    return (outer["top"] - CONTAIN_TOL <= inner["top"]
            and inner["bottom"] <= outer["bottom"] + CONTAIN_TOL
            and (outer["bottom"] - outer["top"]) > (inner["bottom"] - inner["top"]) + CONTAIN_TOL)


def _side_by_side(a: dict, b: dict) -> bool:
    """Horizontally disjoint and mostly overlapping vertically: cards in a row."""
    h_overlap = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    v_overlap = min(a["bottom"], b["bottom"]) - max(a["top"], b["top"])
    hmin = min(a["bottom"] - a["top"], b["bottom"] - b["top"])
    return h_overlap <= 0 and v_overlap > 0.5 * hmin


def derive_bands(scan: dict) -> list[dict]:
    """Non-overlapping vertical bands, top to bottom, from the scan's sections.

    1. drop cards: sections that sit side by side with another section (a row of
       pricing cards); their parent section stays and covers them;
    2. drop wrappers: a section that vertically contains two or more of the others
       (a page-wide container);
    3. drop nested: a section inside one other section (the outer one is the band);
    4. drop overlaps: walking top to bottom, skip a section that overlaps the previous
       band by more than half of its own height, and clip smaller overlaps.
    Each band keeps the scan section index it came from, so per-section predictions
    (gaze windows, TRIBE section means) attach to it.
    """
    secs = scan["capture"]["sections"]
    if not secs:
        raise ValueError("scan has no sections")
    items = [{"section_idx": s["idx"], "name": s.get("name") or f"Section {s['idx']}",
              "top": float(s["bbox"]["y"]), "bottom": float(s["bbox"]["y"] + s["bbox"]["h"]),
              "x": float(s["bbox"]["x"]), "w": float(s["bbox"]["w"])}
             for s in secs if s["bbox"]["h"] > 0]
    cands = [c for c in items if not any(o is not c and _side_by_side(c, o) for o in items)] or items
    cands = [c for c in cands if sum(1 for o in cands if o is not c and _contains(c, o)) < 2]
    cands = [c for c in cands if not any(o is not c and _contains(o, c) for o in cands)]
    cands.sort(key=lambda c: (c["top"], c["bottom"]))
    bands: list[dict] = []
    for c in cands:
        if bands:
            prev = bands[-1]
            overlap = prev["bottom"] - c["top"]
            if overlap > 0.5 * (c["bottom"] - c["top"]):
                continue
            if overlap > 0:
                c = {**c, "top": prev["bottom"]}
        bands.append(c)
    return [{"band": i, "section_idx": b["section_idx"], "name": b["name"][:80],
             "top": round(b["top"], 1), "bottom": round(b["bottom"], 1)}
            for i, b in enumerate(bands)]


def gaze_for(scan: dict, section_idx: int) -> dict:
    """{window: mean saliency} for one scan section ("1s"/"3s"/"7s"); {} if missing."""
    for g in scan.get("gaze", {}).get("sections", []):
        if g.get("section_idx") == section_idx:
            return {w: v.get("mean") for w, v in g.get("windows", {}).items()}
    return {}


def gaze_cta_for(scan: dict, section_idx: int) -> dict:
    for g in scan.get("gaze", {}).get("sections", []):
        if g.get("section_idx") == section_idx:
            return {w: v.get("gaze_hits_cta") for w, v in g.get("windows", {}).items()}
    return {}


def tribe_for(scan: dict, section_idx: int) -> dict:
    return dict(scan.get("brain", {}).get("section_means", {}).get(str(section_idx), {}))


def find_band(bands: list[dict], key: str) -> dict:
    """A band by index ("2") or by a case-insensitive substring of its name."""
    if key.isdigit():
        for b in bands:
            if b["band"] == int(key):
                return b
        raise KeyError(f"no band {key}")
    hits = [b for b in bands if key.lower() in b["name"].lower()]
    if len(hits) != 1:
        raise KeyError(f"band name {key!r} matches {len(hits)} bands: {[b['name'] for b in bands]}")
    return hits[0]
