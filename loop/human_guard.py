"""Human side of the loop: a guardrail only (docs/rl-loop.md, revision item 3).

An edit may not lower predicted attention on the key information it edits or on the buy button. Computed from
real models only:

- gaze  (Foveacast saliency)  is used only if ``meta.data_quality.gaze == "real_model"`` in BOTH scans;
- brain (TRIBE composites)    is used only if, in BOTH scans, ``meta.tribe_real is True``, ``meta.data_quality.brain
  == "real_model"`` and ``brain.timeseries`` carries the TRIBE series (attention, engagement, reward, decision).
  Synthetic TRIBE is never read, in any decision. A scan without ``meta.data_quality`` counts as not real.

Also here, from the original guardrail list, on the same real-only inputs:
- G2 per-section floor: a section's gaze score may not newly fall below 35 (or fall further if already below).
- G3 window divergence: 3s attention up but 1s or 7s down is a WARNING (recorded, not a rejection).

There is no human score in any decision. ``human_score_hook`` is where #55's real-models-only score plugs in once
it is shown to move with a single page edit and to match real visitors (the ad test). It returns None today.

Scanner: ``scan(store_url, edits) -> scan_result dict | None`` (``edits=[]`` is the unedited page). The real scan
runs on Modal: ``loop.modal_scanner.ModalScanner`` (``--human-scanner modal``) scans static copies of the page with
human/modal_scan.py and real TRIBE (H100), and adds ``capture.text_blocks``. Without it, ``NullScanner`` returns None
and the guardrail reports ``unchecked`` (never ``pass``).
"""

from __future__ import annotations

import math
import re
from typing import Protocol

ATTENTION_DROP_TOLERANCE = 0.05  # relative drop allowed before it counts as "lower" (model output jitter)
SECTION_FLOOR = 35.0
WINDOW = "3s"
_BUY = re.compile(r"\b(buy|join|subscribe|checkout|check out|purchase|get access|get started|enroll|start)\b", re.I)
_PLAN_LINK = re.compile(r"\b(choose|select|pick|get) (this |a |the )?plan\b", re.I)  # counts only on a link (href)
SECTION_X_TOL = 16.0      # px: a section must keep its horizontal place and width between the two scans
SECTION_Y_TOL = 200.0     # px: an edit may push a section down a little (added text), not swap it with another
SECTION_H_RATIO = (0.75, 1.5)


class Scanner(Protocol):
    def scan(self, store_url: str, edits: list[dict]) -> dict | None: ...


class NullScanner:
    """No human scan available: the guardrail is recorded as unchecked."""

    def scan(self, store_url: str, edits: list[dict]) -> dict | None:
        return None


TRIBE_SERIES = ("attention", "engagement", "reward", "decision")


def _tribe_ok(scan: dict) -> bool:
    """Brain data counts only from a real TRIBE run: meta.tribe_real is True, data_quality.brain is real_model,
    and the scan carries the TRIBE time series (non-empty, with timestamps)."""
    meta = scan.get("meta") or {}
    ts = (scan.get("brain") or {}).get("timeseries") or {}
    def finite(xs) -> bool:
        try:
            return isinstance(xs, list) and len(xs) > 0 and all(_num(x) is not None for x in xs)
        except (TypeError, ValueError):
            return False

    series_ok = isinstance(ts, dict) and finite(ts.get("timestamps")) and all(
        finite(ts.get(k)) and len(ts[k]) == len(ts["timestamps"]) for k in TRIBE_SERIES)
    return meta.get("tribe_real") is True and (meta.get("data_quality") or {}).get("brain") == "real_model" \
        and series_ok


def real_layers(scan: dict | None) -> dict[str, bool]:
    scan = scan or {}
    dq = (scan.get("meta") or {}).get("data_quality") or {}
    return {"gaze": dq.get("gaze") == "real_model", "brain": _tribe_ok(scan)}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip().lower()


def _elements(scan: dict) -> list[dict]:
    return ((scan.get("capture") or {}).get("elements")) or []


def _text_blocks(scan: dict) -> list[dict]:
    """Visible text blocks with their section (loop.modal_scanner adds them: the capture's elements are only the
    interactive ones, so edited body text such as a plan card's description is found here)."""
    blocks = (scan.get("capture") or {}).get("text_blocks")
    return blocks if isinstance(blocks, list) else []


def _located(scan: dict, needle: str) -> set[int]:
    """Sections of the elements / visible text blocks whose text contains the whole *needle*."""
    return {int(el["section_idx"]) for el in _elements(scan) + _text_blocks(scan)
            if el.get("section_idx") is not None and needle in _norm(el.get("text", ""))}


def key_sections(scan: dict, edits: list[dict], fields: tuple[str, ...] = ("find", "replace")) -> set[int]:
    """Sections holding the edited text: an element or visible text block containing a whole find/replace text."""
    out: set[int] = set()
    for n in {_norm(e.get(k, "")) for e in edits for k in fields} - {""}:
        out |= _located(scan, n)
    return out


def unlocated(before: dict, after: dict, edits: list[dict]) -> list[str]:
    """Edits not found where they must be: each find text in the unedited scan, each replace text in the edited
    one (so the edited scan really shows the edit)."""
    out = []
    for e in edits:
        found = {}
        for k, scan, which in (("find", before, "unedited"), ("replace", after, "edited")):
            n = _norm(e.get(k, ""))
            if n:
                found[k] = _located(scan, n)
                if not found[k]:
                    out.append(f"{k} text {n[:50]!r} not found in the {which} scan")
        # the replacement must show up where the original text was (same section), not only somewhere else
        if found.get("find") and found.get("replace") and not (found["find"] & found["replace"]):
            out.append(f"replace text {_norm(e.get('replace', ''))[:50]!r} is not in the section(s) the find text "
                       f"was in ({sorted(found['find'])} vs {sorted(found['replace'])})")
    return out


def _section_boxes(scan: dict) -> dict[int, tuple[float, float, float, float]]:
    out = {}
    for s in ((scan.get("capture") or {}).get("sections") or []):
        try:
            b = s["bbox"]
            out[int(s["idx"])] = (_num(b["x"]), _num(b["y"]), _num(b["w"]), _num(b["h"]))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def section_mismatch(before: dict, after: dict) -> str | None:
    """Sections are compared by index, so both scans must have the same sections in the same places. Returns the
    problem, or None. Scans without capture.sections on both sides (hand-made fixtures) are not compared."""
    sb, sa = _section_boxes(before), _section_boxes(after)
    if not sb and not sa:
        return None
    if set(sb) != set(sa):
        return f"the scans have different sections ({sorted(sb)} vs {sorted(sa)})"
    for i in sorted(sb):
        (xb, yb, wb, hb), (xa, ya, wa, ha) = sb[i], sa[i]
        if abs(xb - xa) > SECTION_X_TOL or abs(wb - wa) > SECTION_X_TOL or abs(yb - ya) > SECTION_Y_TOL \
                or hb <= 0 or not SECTION_H_RATIO[0] <= ha / hb <= SECTION_H_RATIO[1]:
            return f"section {i} moved or changed size between the scans"
    return None


def buy_sections(scan: dict) -> set[int]:
    """Sections holding the buy button: a checkout/plan link, a Whop plan element, or a buy-worded button."""
    out = set()
    for el in _elements(scan):
        if el.get("section_idx") is None:
            continue
        href = el.get("href") or ""
        if ("checkout" in href or "/plans/" in href or el.get("whop_plan_id")
                or (el.get("tag") in ("button", "a") and _BUY.search(el.get("text") or ""))
                or (el.get("tag") == "a" and href and _PLAN_LINK.search(el.get("text") or ""))):
            out.add(int(el["section_idx"]))
    return out


def _num(x) -> float:
    """A finite number, else ValueError (NaN/inf/bool are not measurements: the section counts as unmeasured)."""
    if isinstance(x, bool):
        raise ValueError("bool")
    v = float(x)
    if not math.isfinite(v):
        raise ValueError("not finite")
    return v


def _gaze(scan: dict) -> dict[int, dict]:
    return {int(s["section_idx"]): s for s in ((scan.get("gaze") or {}).get("sections") or [])
            if s.get("section_idx") is not None}


def _win(sec: dict | None, window: str, key: str) -> float | None:
    try:
        return _num(sec["windows"][window][key])
    except (KeyError, TypeError, ValueError):
        return None


def _brain_attention(scan: dict) -> dict[int, float]:
    out = {}
    for k, v in ((scan.get("brain") or {}).get("section_means") or {}).items():
        try:
            out[int(k)] = _num(v["attention"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _dropped(before: float | None, after: float | None) -> bool:
    if before is None or after is None:
        return False
    return after < before - abs(before) * ATTENTION_DROP_TOLERANCE


def _section_scores(scan: dict) -> dict[int, float]:
    out = {}
    for s in ((scan.get("scores") or {}).get("per_section") or []):
        try:
            out[int(s["section_idx"])] = _num(s["gaze_score"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def check(before: dict | None, after: dict | None, edits: list[dict]) -> dict:
    """Compare the unedited and edited scans. Returns {"status": "pass" | "violation" | "unchecked",
    "violations": [...], "warnings": [...], "layers_used": {...}, "sections": {"key": [...], "buy": [...]}}."""
    if not before or not after:
        return {"status": "unchecked", "violations": [], "warnings": ["no human scan available"],
                "layers_used": {"gaze": False, "brain": False}, "sections": {}}
    rb, ra = real_layers(before), real_layers(after)
    use = {"gaze": rb["gaze"] and ra["gaze"], "brain": rb["brain"] and ra["brain"]}
    # the find text where it was before, the replace text where it is after
    key = key_sections(before, edits, ("find",)) | key_sections(after, edits, ("replace",))
    buy = buy_sections(before) | buy_sections(after)
    violations, warnings = [], []
    if not (use["gaze"] or use["brain"]):
        return {"status": "unchecked", "violations": [], "layers_used": use,
                "warnings": ["no real-model layer in both scans (synthetic or missing data is ignored)"],
                "sections": {"key": sorted(key), "buy": sorted(buy)}}
    mismatch = section_mismatch(before, after)
    if mismatch:  # section i before is not section i after: no per-section comparison is meaningful
        return {"status": "unchecked", "violations": [], "layers_used": use, "warnings": [mismatch],
                "sections": {"key": sorted(key), "buy": sorted(buy)}}
    measured: set[tuple[str, int]] = set()  # (what, section) with a real before AND after value

    if use["gaze"]:
        gb, ga = _gaze(before), _gaze(after)
        for what, idxs, metric in (("key", key, "mean"), ("buy", buy, "cta_mean")):
            for idx in sorted(idxs):
                b, a = _win(gb.get(idx), WINDOW, metric), _win(ga.get(idx), WINDOW, metric)
                if b is None or a is None:
                    continue
                if metric == "cta_mean" and b == 0.0:
                    # human.analysis.saliency writes cta_mean = 0.0 when it found no CTA in the section: no
                    # measurement (a CTA that was measured before and is 0.0 after counts as a drop below)
                    continue
                measured.add((what, idx))
                if _dropped(b, a):
                    violations.append(f"predicted gaze on the {'buy button' if what == 'buy' else 'edited key information'}"
                                      f" (section {idx}) dropped")
        # G2: per-section floor on the real gaze score
        sb, sa = _section_scores(before), _section_scores(after)
        for idx, a in sorted(sa.items()):
            b = sb.get(idx)
            if a < SECTION_FLOOR and (b is None or a < b):
                violations.append(f"section {idx} gaze score {a:.0f} is below the floor {SECTION_FLOOR:.0f} (G2)")
        # G3: window divergence (warning)
        for idx in sorted(set(gb) & set(ga)):
            d = {w: (_win(ga[idx], w, "mean") or 0.0) - (_win(gb[idx], w, "mean") or 0.0) for w in ("1s", "3s", "7s")}
            if d["3s"] > 0.05 and (d["1s"] < -0.03 or d["7s"] < -0.03):
                warnings.append(f"section {idx}: 3s attention rose while 1s/7s fell (G3 divergence)")

    if use["brain"]:
        bb, ba = _brain_attention(before), _brain_attention(after)
        for idx in sorted(key | buy):
            if bb.get(idx) is None or ba.get(idx) is None:
                continue
            measured |= {(w, idx) for w, s in (("key", key), ("buy", buy)) if idx in s}
            if _dropped(bb[idx], ba[idx]):
                what = "buy button" if idx in buy else "edited key information"
                violations.append(f"predicted brain attention on the {what} (section {idx}) dropped (real TRIBE)")

    # A pass needs evidence: the edited text and the buy button were both located, and every located section
    # has a real-model value before and after. Anything less is "unchecked", never "pass".
    unmeasured = sorted({("key", i) for i in key} | {("buy", i) for i in buy})
    unmeasured = [x for x in unmeasured if x not in measured]
    missing = unlocated(before, after, edits)
    warnings += missing
    if not key:
        warnings.append("could not locate the edited text in the scan")
    if not buy:
        warnings.append("could not locate the buy button in the scan")
    if unmeasured:
        warnings.append(f"no real-model measurement for {unmeasured}")
    status = "violation" if violations else ("pass" if key and buy and not unmeasured and not missing else "unchecked")
    return {"status": status, "violations": violations, "warnings": warnings,
            "layers_used": use, "sections": {"key": sorted(key), "buy": sorted(buy)}}


def human_score_hook(before: dict | None, after: dict | None) -> float | None:
    """#55 HOOK - NOT USED YET. The real-models-only human score from issue #55 plugs in here once it is shown
    to move with a single page edit and to match real visitors (the ad test). Until then it returns None, and
    nothing in the loop reads a human score for any decision."""
    return None
