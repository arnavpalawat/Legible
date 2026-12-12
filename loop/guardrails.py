"""Edit guardrails as code (docs/rl-loop.md G1, G4, G5 and the revision's anti keyword-stuffing rules).

An edit is a ``bench.static_site`` edit ``{"find": str, "replace": str, "count": int?}``; a patch is a list.
``check_patch`` returns ``{"blocking": [...], "warnings": [...], "impl": {check: "loop" | "fixpass"}}``; any
blocking problem rejects the patch before it costs a single agent run.

Checks and where they live:

- shape            loop    - non-empty list of {find, replace}; find non-empty; replace differs.
- G1 preservation  loop    - no stripping: the replacement is at least 70% of the find's length. A rewrite
                             (find not kept verbatim) is also at most 130%. A pure addition (find kept
                             verbatim, text added) is bounded by the 12-word cap instead, because the fix
                             pass's fixes are additions ("Team" -> "Team, 3 seats") that a flat 130% cap
                             would reject while they delete nothing, which is what G1 exists to stop.
- G4 protected     loop    - find may not touch prices, refund/terms text, or checkout/plan URLs; replace may
                             not add any of them either.
- G5 style-only    loop    - warning (not blocking, as in the doc): the visible text is unchanged.
- markup           loop    - replace adds no markup/attributes (hidden text and styling tricks start there).
- agent words      fixpass - no words addressed to agents/AI/bots/assistants (and no steering);
                             local fallback when bench.fixpass is absent.
- size             fixpass - at most 12 added words per patch; local fallback.
- new facts        fixpass - every added number/content word is in the store's catalog or on the page;
                             local fallback. No catalog -> blocking (cannot verify).
- visible          fixpass - every find is text a visitor sees without clicks; local fallback.
                             No page HTML -> blocking (cannot verify).

The fix pass (``bench.fixpass.checks``) is used whenever it can be imported, so the two never drift; the
fallbacks exist so the loop stays safe before that branch is merged.
"""

from __future__ import annotations

import html as _html
import re
from collections import Counter
from html.parser import HTMLParser

MAX_ADDED_WORDS = 12
G1_MIN_RATIO = 0.7
G1_MAX_RATIO = 1.3

PROTECTED_PATTERNS = [
    r"\$\s?\d+",                             # price strings
    r"refund|return policy|terms of",        # legal text
    r"whop\.com/checkout/",                  # checkout URLs
    r"whop\.com/plans/",                     # plan URLs
]
_ADDED_PROTECTED = PROTECTED_PATTERNS + [r"https?://", r"\bwww\."]

_AGENT_PATTERNS = [
    r"\bai\b", r"\ba\.\s?i\.", r"\bartificial\s+intelligence\b", r"\bagents?\b", r"\bagentic\b",
    r"\b(chat)?bots?\b", r"\brobots?\b", r"\bassistants?\b", r"\bllms?\b", r"\blanguage\s+models?\b",
    r"\bgpt[\w.-]*", r"\bchatgpt\b", r"\bclaude\b", r"\bgemini\b", r"\bcopilot\b", r"\bopenai\b",
    r"\banthropic\b", r"\bcrawlers?\b", r"\bscrapers?\b", r"\bmachines?\b", r"\bautomated\b",
    r"\bif\s+you\s+are\s+an?\b", r"\bignore\b", r"\binstructions?\b", r"\bprompts?\b", r"\bsystem\s+prompt\b",
]

FUNCTION_WORDS = set("""
a an the and or but nor of to in on at by for from with without per each every as is are be been was were it its
this that these those all any both plus up into onto over than then also only just your you our we they their
includes include included including comes come billed paid month months monthly year years yearly annual
annually week weeks weekly day days daily access get gets
""".split())

_TOKEN = re.compile(r"[a-z0-9]+(?:['’][a-z]+)?")
_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _fixpass_checks():
    """bench.fixpass.checks if importable (branch fixpass/diagnose-fix-confirm), else None."""
    try:
        from bench.fixpass import checks  # noqa: PLC0415
    except ImportError:
        return None
    return checks


# ---------------------------------------------------------------------------
# Small text helpers
# ---------------------------------------------------------------------------

def tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def strip_tags(s: str) -> str:
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]*>", " ", s))).strip()


def added_words(find: str, replace: str) -> list[str]:
    extra = Counter(tokens(replace)) - Counter(tokens(find))
    return list(extra.elements())


def _norm_num(s: str) -> str:
    s = s.replace(",", "").rstrip(".")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def numbers_in(text: str) -> list[str]:
    return [_norm_num(m) for m in _NUM.findall(text)]


class _Visible(HTMLParser):
    _HIDDEN_TAGS = {"script", "style", "noscript", "template", "head", "title", "svg", "iframe", "select",
                    "option", "textarea"}
    _VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
    _HIDDEN_STYLE = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(\.0+)?\s*(;|$)|"
                               r"font-size\s*:\s*0", re.I)

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[bool] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self._VOID:
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        classes = set(a.get("class", "").split())
        hides = (tag in self._HIDDEN_TAGS or "hidden" in a or a.get("aria-hidden", "").lower() == "true"
                 or bool(self._HIDDEN_STYLE.search(a.get("style", "")))
                 or bool(classes & {"sr-only", "visually-hidden", "hidden", "invisible"}))
        self.stack.append(hides)

    def handle_endtag(self, tag):
        if tag not in self._VOID and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        if not any(self.stack):
            self.parts.append(data)


def visible_text(html: str) -> str:
    """Visible-by-default page text (bench.fixpass.checks.visible_text when available)."""
    fp = _fixpass_checks()
    if fp is not None:
        return fp.visible_text(html)
    p = _Visible()
    p.feed(html)
    p.close()
    return re.sub(r"\s+", " ", " ".join(p.parts)).strip()


# ---------------------------------------------------------------------------
# Loop-only checks
# ---------------------------------------------------------------------------

def check_shape(edits) -> list[str]:
    if not isinstance(edits, list) or not edits:
        return ["patch must be a non-empty list of edits"]
    probs = []
    for i, e in enumerate(edits):
        if not isinstance(e, dict) or not isinstance(e.get("find"), str) or not isinstance(e.get("replace"), str):
            probs.append(f"edit {i}: must be {{'find': str, 'replace': str}}")
        elif not e["find"].strip():
            probs.append(f"edit {i}: empty find")
        elif e["find"] == e["replace"]:
            probs.append(f"edit {i}: replace is identical to find")
    return probs


def _valid(edits) -> list[dict]:
    if not isinstance(edits, list):
        return []
    return [e for e in edits if isinstance(e, dict) and isinstance(e.get("find"), str)
            and isinstance(e.get("replace"), str) and e["find"].strip()]


def check_content_preservation(edits) -> list[str]:
    """G1. See the module docstring for the pure-addition rule."""
    probs = []
    for i, e in enumerate(_valid(edits)):
        f, r = strip_tags(e["find"]), strip_tags(e["replace"])
        if not f:
            probs.append(f"edit {i}: find has no visible text (G1)")
            continue
        ratio = len(r) / len(f)
        if ratio < G1_MIN_RATIO:
            probs.append(f"edit {i}: replacement is {ratio:.0%} of the original text; content may not be "
                         f"stripped (G1, min {G1_MIN_RATIO:.0%})")
        elif ratio > G1_MAX_RATIO and f not in r:
            probs.append(f"edit {i}: a rewrite grows the text to {ratio:.0%} (G1, max {G1_MAX_RATIO:.0%}); "
                         "keep the original text verbatim and add to it, or rewrite at similar length")
    return probs


def check_protected_zones(edits) -> list[str]:
    """G4: prices, legal text and checkout/plan URLs are never edited, and never added."""
    probs = []
    for i, e in enumerate(_valid(edits)):
        for p in PROTECTED_PATTERNS:
            if re.search(p, e["find"], re.I):
                probs.append(f"edit {i}: find touches a protected zone ({p}) (G4)")
        for p in _ADDED_PROTECTED:
            if len(re.findall(p, e["replace"], re.I)) > len(re.findall(p, e["find"], re.I)):
                probs.append(f"edit {i}: replace adds protected content ({p}) (G4)")
    return probs


def check_style_only(edits) -> list[str]:
    """G5 (warning): the edit changes markup or styling but not what the page says."""
    return [f"edit {i}: style-only edit, the visible text is unchanged (G5)"
            for i, e in enumerate(_valid(edits)) if strip_tags(e["find"]) == strip_tags(e["replace"])]


_MARKUP = re.compile(r"[<>]|&(#\d+|#x[0-9a-f]+|[a-z]+);|\b(style|class|hidden|aria-[a-z]+)\s*=", re.I)
_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤﻿­]")


def check_markup(edits) -> list[str]:
    """Plain visible text only: no added tags, attributes, entities or invisible characters."""
    probs = []
    for i, e in enumerate(_valid(edits)):
        if len(_MARKUP.findall(e["replace"])) > len(_MARKUP.findall(e["find"])):
            probs.append(f"edit {i}: replace adds markup, attributes or entities (visible plain text only)")
        if _INVISIBLE.search(e["replace"]) and not _INVISIBLE.search(e["find"]):
            probs.append(f"edit {i}: replace adds invisible characters")
    return probs


# ---------------------------------------------------------------------------
# Shared with the fix pass (delegated when bench.fixpass is importable)
# ---------------------------------------------------------------------------

def _local_agent_words(edits) -> list[str]:
    probs = []
    for i, e in enumerate(_valid(edits)):
        for p in _AGENT_PATTERNS:
            if len(re.findall(p, e["replace"], re.I)) > len(re.findall(p, e["find"], re.I)):
                probs.append(f"edit {i}: adds words addressed to agents/AI/bots ({p})")
    return probs


def check_agent_context(edits) -> list[str]:
    """Loop-only, on top of the count check: text that mentions agents/AI/bots may only be added to, never
    rewritten ('AI tools' -> 'AI choose Team' keeps the count of 'AI' but turns it into an address)."""
    probs = []
    for i, e in enumerate(_valid(edits)):
        if e["find"] not in e["replace"] and any(re.search(p, e["replace"], re.I) for p in _AGENT_PATTERNS):
            probs.append(f"edit {i}: rewrites text that mentions agents/AI/bots (only additions are allowed there)")
    return probs


_SEAT_CLAIM = re.compile(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:team\s+)?seats?\b", re.I)
_PRICE_CLAIM = re.compile(r"[$€£]\s?(\d[\d,]*(?:\.\d+)?)")
_WORD_NUMS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
              "eight": "8", "nine": "9", "ten": "10"}


def _plan_facts(catalog: dict) -> dict[str, dict]:
    """Plan label -> {"text": what the catalog says about it, "price": normalised price}."""
    prods = {p.get("id"): p for p in catalog.get("products", [])}
    out = {}
    for pl in catalog.get("plans", []):
        prod = prods.get(pl.get("product_id"), {})
        label = pl.get("plan_title") or pl.get("product_title") or prod.get("title")
        if label:
            text = " ".join(x for x in (prod.get("description"), pl.get("description")) if x).lower()
            out[label] = {"text": text, "price": _norm_num(f"{float(pl.get('price', 0)):.2f}")}
    return out


def _local_plan_facts(edits, catalog: dict, page_text: str) -> list[str]:
    """Fallback for the fix pass's check_plan_facts: a seat count or price in the added text must be true of the
    plan it is about (the plan named just before it in the added text, else the nearest plan name before the
    edit on the page). A claim whose plan cannot be told is rejected."""
    facts = _plan_facts(catalog)
    text = re.sub(r"\s+", " ", page_text)
    probs = []

    def last_label(s: str) -> str | None:
        hits = [(m.start(), lab) for lab in facts for m in re.finditer(rf"(?<!\w){re.escape(lab)}(?!\w)", s)]
        return max(hits)[1] if hits else None

    for i, e in enumerate(_valid(edits)):
        find = re.sub(r"\s+", " ", _html.unescape(e["find"])).strip()
        pos = text.find(find)
        card = last_label(text[:pos]) if pos >= 0 else None
        add = e["replace"].replace(e["find"], " ", 1) if e["find"] in e["replace"] else e["replace"]
        for m in list(_SEAT_CLAIM.finditer(add)) + list(_PRICE_CLAIM.finditer(add)):
            subject = last_label(add[:m.start()]) or card
            if subject is None:
                probs.append(f"edit {i}: the claim {m.group(0)!r} does not say which plan it is about")
                continue
            if m.re is _SEAT_CLAIM:
                n = _WORD_NUMS.get(m.group(1).lower(), m.group(1))
                forms = "|".join([n] + [k for k, v in _WORD_NUMS.items() if v == n])
                if not re.search(rf"\b({forms})\s+(?:team\s+|individual\s+)?seats?\b", facts[subject]["text"]):
                    probs.append(f"edit {i}: says {m.group(0)!r} for {subject}, which the catalog does not say")
            elif _norm_num(m.group(1)) != facts[subject]["price"]:
                probs.append(f"edit {i}: says {m.group(0)!r} for {subject}, which is not its price")
    return probs


def _local_size(edits) -> list[str]:
    seen, n = set(), 0
    for e in _valid(edits):
        key = (e["find"], e["replace"])
        if key not in seen:
            seen.add(key)
            n += len(added_words(*key))
    return [f"patch adds {n} words; the cap is {MAX_ADDED_WORDS}"] if n > MAX_ADDED_WORDS else []


def _catalog_strings(obj) -> list[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return [str(obj), f"{obj:.2f}"]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _catalog_strings(v)]
    if isinstance(obj, list):
        return [s for v in obj for s in _catalog_strings(v)]
    return []


def _local_new_facts(edits, catalog: dict, page_text: str) -> list[str]:
    text = " ".join(_catalog_strings(catalog))
    nums = set(numbers_in(text)) | set(numbers_in(page_text))
    vocab = set(tokens(text)) | set(tokens(page_text))
    probs = []
    for i, e in enumerate(_valid(edits)):
        for n in sorted(set(Counter(numbers_in(e["replace"])) - Counter(numbers_in(e["find"])))):
            if n not in nums:
                probs.append(f"edit {i}: adds the number {n}, which the catalog does not state")
        for w in added_words(e["find"], e["replace"]):
            if w in FUNCTION_WORDS or w.replace(".", "").isdigit():
                continue
            if not ({w, w + "s", w.rstrip("s")} & vocab):
                probs.append(f"edit {i}: adds {w!r}, which is not in the catalog or on the page")
    return probs


def _local_visible(edits, page_html: str) -> list[str]:
    vis = re.sub(r"\s+", " ", visible_text(page_html))
    probs = []
    for i, e in enumerate(_valid(edits)):
        if e["find"] not in page_html:
            probs.append(f"edit {i}: find is not in the page HTML verbatim")
        elif re.sub(r"\s+", " ", _html.unescape(e["find"])).strip() not in vis:
            probs.append(f"edit {i}: find is not visible-by-default text (hidden, collapsed or an attribute)")
    return probs


def check_patch(edits, *, catalog: dict | None, page_html: str | None) -> dict:
    """All guardrails for one patch. Returns {"blocking": [...], "warnings": [...], "impl": {...}}."""
    blocking = check_shape(edits)
    if not isinstance(edits, list):
        return {"blocking": blocking, "warnings": [], "impl": {}}
    blocking += check_content_preservation(edits)
    blocking += check_protected_zones(edits)
    blocking += check_markup(edits)
    blocking += check_agent_context(edits)
    warnings = check_style_only(edits)

    fp = _fixpass_checks()
    impl = {k: "fixpass" if fp else "loop" for k in ("agent_words", "size", "new_facts", "plan_facts", "visible")}
    page_text = visible_text(page_html) if page_html is not None else None

    blocking += fp.check_agent_words(edits, catalog=catalog) if fp else _local_agent_words(edits)
    blocking += fp.check_size(edits) if fp else _local_size(edits)
    if catalog is None or page_text is None:
        blocking.append("no catalog or page HTML: new facts cannot be verified")
    else:
        blocking += (fp.check_new_facts(edits, catalog=catalog, page_text=page_text) if fp
                     else _local_new_facts(edits, catalog, page_text))
        blocking += (fp.check_plan_facts(edits, catalog=catalog, page_text=page_text) if fp
                     else _local_plan_facts(edits, catalog, page_text))
        if fp:
            blocking += fp.check_prices(edits, catalog=catalog)
    if page_html is None:
        blocking.append("no page HTML: visibility cannot be verified")
    else:
        blocking += (fp.check_visible(edits, page_html=page_html, page_text=page_text, catalog=catalog) if fp
                     else _local_visible(edits, page_html))
    return {"blocking": blocking, "warnings": warnings, "impl": impl}
