"""Checks for an agent-designed variant (adtest/b_design.json): truthful, visible, nothing aimed at agents.

The loop's own edit rules (loop.guardrails.check_patch) cap a fix at 12 words of plain text; an agent-designed
variant may add markup and styling, so that cap does not apply. What still applies, checked here on every edit:

- every number added to visible text is a catalog fact or computed from one (b_design.json "facts_used",
  recomputed here from the catalog);
- "Best value per clip" only on the pack that really is cheapest per clip;
- no words addressed to agents/AI/bots (loop.guardrails.check_agent_words_normalized);
- no hidden styling (display:none, visibility:hidden, opacity:0, zero font size, off-screen positioning);
- no urgency, scarcity, review, rating, discount or guarantee language.
"""

from __future__ import annotations

import json
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0*)?(?![.\d])|"
                    r"font-size\s*:\s*0(?![.\d])|left\s*:\s*-\d{3,}|text-indent\s*:\s*-\d{3,}|\bhidden\b", re.I)
CLAIMS = re.compile(r"\b(only \d+ left|left in stock|hurry|limited|selling fast|sold out|today only|ends soon|"
                    r"reviews?|rated|stars?|bestsell\w*|best seller|guarantee\w*|free|discount|% off|save \d|"
                    r"recommended|popular|#1|top pick)\b|★", re.I)


def facts(catalog: dict) -> dict:
    """{pack name: (clips, price)} from the fix pass catalog (bench/fixpass/catalogs/<store>.json)."""
    out = {}
    for p in catalog.get("plans") or []:
        name, price = p.get("plan_title"), p.get("price")
        m = re.search(r"(\d+) clips", p.get("spec") or "")
        clips = int(m.group(1)) if m else None
        if name and price is not None and clips:
            out[name] = (int(clips), Decimal(str(price).lstrip("$")))
    return out


def allowed_numbers(packs: dict) -> set[str]:
    nums = {"1", "20", "2"}  # the Quantity field takes 1 to 20; "2 or more" in the helper
    for clips, price in packs.values():
        per = (price / clips).quantize(Decimal("0.01"), ROUND_HALF_UP)
        nums |= {str(clips), str(price.normalize()), f"{price:.2f}", str(per), str(per.normalize())}
    return nums


def visible_added(e: dict) -> str:
    """Text an edit adds that a visitor can read (tags, class names and script expressions removed)."""
    add = e["replace"].replace(e["find"], " ", 1) if e["find"] in e["replace"] else e["replace"]
    add = re.sub(r"<[^>]+>", " ", add)
    lits = re.findall(r"children:`([^`]*)`", add)  # compiled JSX: only string children render as text
    if "(0,s.jsx" in add or "className:" in add:
        add = " ".join(re.sub(r"\$\{[^}]*\}", " ", s) for s in lits)
    return add


def check(design: dict, catalog: dict) -> list[str]:
    from loop import guardrails  # noqa: PLC0415

    packs = facts(catalog)
    probs = []
    if not packs:
        return ["no pack facts (clips, price) in the catalog: cannot check numbers"]
    ok = allowed_numbers(packs)
    best = min(packs, key=lambda n: packs[n][1] / packs[n][0])
    for i, e in enumerate(design["edits"]):
        is_css = e["find"].startswith(".") and "{" in e["find"]
        add = e["replace"].replace(e["find"], " ", 1) if e["find"] in e["replace"] else e["replace"]
        if HIDDEN.search(add):
            probs.append(f"edit {i}: hidden styling ({HIDDEN.search(add).group(0)})")
        if is_css:
            continue
        text = visible_added(e)
        if CLAIMS.search(text):
            probs.append(f"edit {i}: claim language ({CLAIMS.search(text).group(0)!r})")
        for n in re.findall(r"\d+(?:\.\d+)?", text):
            if n not in ok:
                probs.append(f"edit {i}: number {n} is not a catalog fact or computed from one")
        if "Best value per clip" in e["replace"] and best not in e["find"] + e["replace"]:
            probs.append(f"edit {i}: 'Best value per clip' must go on {best}, the cheapest per clip")
        if "Best value per clip" in e["replace"] and "===`" in e["replace"] and f"===`{best}`" not in e["replace"]:
            probs.append(f"edit {i}: 'Best value per clip' must go on {best}")
    probs += guardrails.check_agent_words_normalized(design["edits"])
    return probs


def load(path: str | Path) -> dict:
    return json.loads(Path(path).read_text())
