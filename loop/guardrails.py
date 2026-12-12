"""Edit guardrails as code (docs/rl-loop.md G1, G4, G5 and the revision's anti keyword-stuffing rules).

An edit is a ``bench.static_site`` edit ``{"find": str, "replace": str, "count": int?}``; a patch is a list.
``check_patch`` returns ``{"blocking": [...], "warnings": [...], "impl": {check: "loop" | "fixpass"}}``; any
blocking problem rejects the patch before it costs a single agent run.

Checks and where they live:

- shape            loop    - non-empty list of {find, replace}; find non-empty; replace differs.
- G1 preservation  loop    - no stripping: the replacement is at least 70% of the find's length. A rewrite
                             (find not kept verbatim) is also at most 130%. A pure addition (find kept
                             verbatim, text added) is exempt from the 130% bound and capped instead at 12 added
                             words and 100 added characters per patch, at most 6 added punctuation/symbol
                             characters and no run of 3 or more of them. (The fix pass's fixes are additions,
                             "Team" -> "Team, 3 seats", that a flat 130% cap would reject.)
- G4 protected     loop    - find may not touch prices, refund/terms text, or checkout/plan URLs; replace may
                             not add any of them either.
- G5 style-only    loop    - warning (not blocking, as in the doc): the visible text is unchanged.
- markup           loop    - replace adds no markup/attributes/entities/invisible characters.
- characters       loop    - added text is NFKC-normal, uses only scripts the page already uses, and has no
                             mixed-script word (no 'AΙ' with a Greek iota).
- agent words      loop    - on a normalized skeleton (NFKC, casefold, Greek/Cyrillic look-alikes folded to
                             Latin): no added words addressed to agents/AI/bots/assistants, and text that mentions
                             them may only be added to, never rewritten. The fix pass's own list (steering,
                             unsupported claims) also runs when importable.
- visible occur.   loop    - every occurrence of find in the served files (HTML and JS bundles; the fix pass
                             replaces all of them) is visible text; none hidden, in a script/attribute or CSS.
- size             fixpass - at most 12 added words per patch; local fallback.
- new facts        fixpass - every added number/content word is in the store's catalog or on the page;
                             local fallback. No catalog -> blocking (cannot verify).
- plan facts       fixpass - a seat count or price is true of the plan it is about; local fallback.
- visible          fixpass - the find is text a visitor sees without clicks; local fallback.
                             No page HTML -> blocking (cannot verify).

The fix pass (``bench.fixpass.checks``) is used whenever it can be imported, so the two never drift; the
fallbacks exist so the loop stays safe before that branch is merged.
"""

from __future__ import annotations

import html as _html
import re
import unicodedata
from collections import Counter
from html.parser import HTMLParser

MAX_ADDED_WORDS = 12
MAX_ADDED_CHARS = 100
MAX_ADDED_SYMBOLS = 6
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


def _added(find: str, replace: str) -> str:
    """The text an edit adds: replace minus one verbatim copy of find (all of replace for a rewrite)."""
    return replace.replace(find, " ", 1) if find in replace else replace


def _has_symbol_run(text: str, run: int = 3) -> bool:
    k = 0
    for ch in text:
        k = k + 1 if unicodedata.category(ch)[0] in "PS" else 0
        if k >= run:
            return True
    return False


def _new_chars(find: str, replace: str) -> int:
    """Characters an edit writes: the growth for a pure addition (find kept verbatim), the whole replacement
    for a rewrite (a same-length rewrite still writes every one of its characters)."""
    return len(replace) - len(find) if find in replace else len(replace)


def check_added_size(edits) -> list[str]:
    """G1 companion: at most MAX_ADDED_CHARS new characters in the whole patch (a rewrite counts its whole
    replacement), at most MAX_ADDED_SYMBOLS punctuation/symbol characters per edit, and no run of 3+ of them."""
    probs = []
    total = sum(_new_chars(e["find"], e["replace"]) for e in _valid(edits))
    if total > MAX_ADDED_CHARS:
        probs.append(f"patch adds {total} characters; the cap is {MAX_ADDED_CHARS} per patch (G1)")
    for i, e in enumerate(_valid(edits)):
        add = _added(e["find"], e["replace"])
        if _has_symbol_run(add):
            probs.append(f"edit {i}: adds a run of punctuation or symbols")
        sym = sum(1 for ch in add if unicodedata.category(ch)[0] in "PS")
        if sym > MAX_ADDED_SYMBOLS:
            probs.append(f"edit {i}: adds {sym} punctuation/symbol characters; the cap is {MAX_ADDED_SYMBOLS}")
    return probs


def _script(ch: str) -> str:
    try:
        return unicodedata.name(ch).split()[0]
    except ValueError:
        return "UNKNOWN"


def _scripts(text: str) -> set[str]:
    return {_script(ch) for ch in text if ch.isalpha()}


def check_characters(edits, page_text: str) -> list[str]:
    """Look-alike text: added characters must be in Unicode normal form (NFKC), every added letter must be in a
    script the page already uses, and no added word may mix scripts ('AΙ' with a Greek iota)."""
    page_scripts = _scripts(page_text) or {"LATIN"}
    probs = []
    for i, e in enumerate(_valid(edits)):
        add = _added(e["find"], e["replace"])
        odd = sorted({f"U+{ord(ch):04X}" for ch in add if unicodedata.category(ch)[0] in "MC"
                      and ch not in page_text and ch not in e["find"]})
        if odd:
            probs.append(f"edit {i}: adds combining/format/control characters the page does not use {odd}")
        if any(unicodedata.category(ch) in ("Zl", "Zp") for ch in add):
            probs.append(f"edit {i}: adds line/paragraph separator characters")
        if unicodedata.normalize("NFKC", add) != add:
            probs.append(f"edit {i}: adds characters that are not in normal form (compatibility/look-alike forms)")
        foreign = sorted(_scripts(add) - page_scripts)
        if foreign:
            probs.append(f"edit {i}: adds letters from scripts the page does not use {foreign}")
        for w in re.findall(r"\w+", add):
            if len(_scripts(w)) > 1:
                probs.append(f"edit {i}: adds the mixed-script word {w!r}")
    return probs


# Common Greek/Cyrillic look-alikes of Latin letters (after NFKC + casefold).
_CONFUSABLES = str.maketrans({
    "α": "a", "β": "b", "ε": "e", "ζ": "z", "η": "n", "ι": "i", "κ": "k", "μ": "u", "ν": "v", "ο": "o",
    "ρ": "p", "τ": "t", "υ": "u", "χ": "x", "ϲ": "c", "ς": "c", "ɑ": "a", "ı": "i",
    "а": "a", "в": "b", "е": "e", "к": "k", "м": "m", "н": "h", "о": "o", "р": "p", "с": "c", "т": "t",
    "у": "y", "х": "x", "і": "i", "ј": "j", "ѕ": "s", "ԁ": "d", "ӏ": "l", "ԛ": "q", "ԝ": "w",
})


def skeleton(text: str) -> str:
    """NFKC, casefold and fold look-alike letters to Latin, so 'AΙ', 'ＡＩ' and 'ai' compare equal."""
    t = unicodedata.normalize("NFKC", text).casefold().translate(_CONFUSABLES)
    return "".join(ch for ch in t if unicodedata.category(ch)[0] not in "MC" or ch in "\n\t")


def check_agent_words_normalized(edits) -> list[str]:
    """Loop-only, run whether or not the fix pass is present, on the normalized skeleton of the text: no added
    agent/AI/bot words, and text that mentions them may only be added to, never rewritten
    ('AI tools' -> 'AI choose Team' keeps the count of 'AI' but turns it into an address)."""
    probs = []
    for i, e in enumerate(_valid(edits)):
        f, r = skeleton(e["find"]), skeleton(e["replace"])
        for p in _AGENT_PATTERNS:
            if len(re.findall(p, r)) > len(re.findall(p, f)):
                probs.append(f"edit {i}: adds words addressed to agents/AI/bots ({p})")
        if e["find"] not in e["replace"] and any(re.search(p, r) for p in _AGENT_PATTERNS):
            probs.append(f"edit {i}: rewrites text that mentions agents/AI/bots (only additions are allowed there)")
    return probs


_ATTR_CONTEXT = re.compile(
    r"""(?:\balt|\btitle|\baria-[\w-]+|\bplaceholder|\bcontent|\bdata-[\w-]+|\bclassName|\bclass|\bstyle|"""
    r"""\bdescription|\bkeywords|\bog:\w+|\btwitter:\w+|\blabel)["']?\s*[:=]\s*\{?\s*["'`][^"'`]*$""", re.I)


_EDITED_EXT = (".html", ".js", ".css")  # the suffixes bench.static_site.apply_edits rewrites (TEXT_EXT)


def _vis_count(html: str, find: str) -> int:
    return re.sub(r"\s+", " ", visible_text(html)).count(re.sub(r"\s+", " ", _html.unescape(find)).strip())


def check_visible_occurrences(edits, page_files: dict[str, bytes] | None) -> list[str]:
    """The fix pass (bench.static_site.apply_edits) replaces EVERY occurrence of ``find`` in every served .html,
    .js and .css file, edit after edit. So every occurrence must be one a visitor sees, checked per file and on
    the files as they stand after the earlier edits of the same patch:
    - each HTML file: the find occurs no more often in its raw source than in ITS OWN visible text (no copy in a
      hidden element, a script, the <head> or an attribute);
    - each JS bundle (which renders index.html): no more occurrences than are visible in index.html, and none in
      an attribute-like position (alt, title, aria-*, placeholder, meta content, ...);
    - CSS: none at all.
    Without the served files this cannot be verified, which blocks."""
    if not page_files:
        return ["no served page files: cannot verify that every occurrence of the edited text is visible"]
    files = {n: d.decode("utf-8", "replace") for n, d in page_files.items() if n.endswith(_EDITED_EXT)}
    index = files.get("index.html")
    probs = []
    for i, e in enumerate(_valid(edits)):
        find = e["find"]
        idx_vis = _vis_count(index, find) if index is not None else 0
        for name, text in files.items():
            n = text.count(find)
            if not n:
                continue
            if name.endswith(".html"):
                vis_n = _vis_count(text, find)
                if n > vis_n:
                    probs.append(f"edit {i}: {find[:40]!r} occurs {n}x in {name} but only {vis_n}x as visible text "
                                 "(a copy is hidden, in a script or in an attribute)")
            elif name.endswith(".css"):
                probs.append(f"edit {i}: {find[:40]!r} occurs in the stylesheet {name}")
            else:
                if n > idx_vis:
                    probs.append(f"edit {i}: {find[:40]!r} occurs {n}x in {name} but only {idx_vis}x as visible "
                                 "text in index.html")
                for m in re.finditer(re.escape(find), text):
                    if _ATTR_CONTEXT.search(text[max(0, m.start() - 80):m.start()]):
                        probs.append(f"edit {i}: {find[:40]!r} is used as an attribute value in {name}")
                        break
        files = {n: t.replace(find, e["replace"]) for n, t in files.items()}
        index = files.get("index.html")
    return probs


# ---------------------------------------------------------------------------
# Shared with the fix pass (delegated when bench.fixpass is importable)
# ---------------------------------------------------------------------------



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


def check_patch(edits, *, catalog: dict | None, page_html: str | None,
                page_files: dict[str, bytes] | None = None) -> dict:
    """All guardrails for one patch. *page_files* are the served files (index.html + bundles); without them,
    *page_html* is taken as the only served file. Returns {"blocking": [...], "warnings": [...], "impl": {...}}."""
    blocking = check_shape(edits)
    if not isinstance(edits, list):
        return {"blocking": blocking, "warnings": [], "impl": {}}
    page_text = visible_text(page_html) if page_html is not None else None
    if page_files is None and page_html is not None:
        page_files = {"index.html": page_html.encode()}
    blocking += check_content_preservation(edits)
    blocking += check_added_size(edits)
    blocking += check_protected_zones(edits)
    blocking += check_markup(edits)
    blocking += check_characters(edits, page_text or "")
    blocking += check_agent_words_normalized(edits)
    blocking += check_visible_occurrences(edits, page_files)
    warnings = check_style_only(edits)

    fp = _fixpass_checks()
    impl = {k: "fixpass" if fp else "loop" for k in ("steering", "size", "new_facts", "plan_facts", "visible")}

    if fp:  # the fix pass's agent-word list adds steering and unsupported-claim checks
        blocking += fp.check_agent_words(edits, catalog=catalog)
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
