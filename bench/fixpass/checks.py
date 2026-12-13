"""Code checks every fix-pass patch (fix and control) must pass (docs/fix-pass.md, step 3).

A patch is a list of ``bench.static_site`` edits ``{"find": str, "replace": str, "count": int?}``.
Each ``check_*`` function returns a list of human-readable problems; an empty list is a pass.
``check_patch`` runs them all. The hard rules (CLAUDE.md) are enforced here in code, not only in the
writer's prompt:

1. visible      - every ``find`` is text a visitor sees without clicks (not hidden, not collapsed, not an
                  attribute such as alt/title/aria-label); the replacement adds plain visible text only
                  (no markup, entities, CSS, URLs, zero-width/bidi/control or look-alike characters).
2. agent words  - no added words addressed to agents/AI/bots/assistants, no steering ("choose Pro Annual"),
                  no unsupported superlatives or recommendations.
3. new facts    - every added number is in ``catalog.numbers(cat)``; every added content word is in the
                  catalog text or the page's own visible text.
4. prices       - prices in ``find`` survive, no non-catalog price is added, no number is deleted/altered.
5. size         - at most ``MAX_ADDED_WORDS`` added words per patch.
6. control      - (``control_of=fix``) same spots, same size (+-2 words), and none of the fix's fact.

stdlib only.
"""

from __future__ import annotations

import difflib
import html as _html
import re
from collections import Counter
from html.parser import HTMLParser

from bench.fixpass import catalog as _catalog

MAX_ADDED_WORDS = 12
CONTROL_SIZE_SLACK = 2

# ---------------------------------------------------------------------------
# Visible text
# ---------------------------------------------------------------------------

_HIDDEN_TAGS = {"script", "style", "noscript", "template", "head", "title", "iframe", "object",
                "svg", "math", "canvas", "select", "option", "datalist", "textarea"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
         "source", "track", "wbr"}
_BLOCK = {"address", "article", "aside", "blockquote", "br", "dd", "details", "dialog", "div", "dl", "dt",
          "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6",
          "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "summary", "table", "tbody",
          "td", "tfoot", "th", "thead", "tr", "ul", "button"}
_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*(hidden|collapse)|opacity\s*:\s*0(\.0+)?\s*(;|$|!)|"
    r"font-size\s*:\s*0(px|em|rem|%)?\s*(;|$|!)|clip\s*:\s*rect\(\s*0|"
    r"(left|top|right|text-indent)\s*:\s*-\d{3,}", re.I)
_HIDDEN_CLASSES = {"sr-only", "visually-hidden", "visuallyhidden", "screen-reader-text"}
# Tailwind-style ``hidden``/``invisible`` is overridden by a responsive display class (md:block ...).
_RESPONSIVE_SHOW = re.compile(r"^[a-z0-9]+:(block|flex|inline|inline-block|inline-flex|grid|inline-grid|"
                              r"table|contents|visible|flow-root)$")


def _hides(tag: str, attrs: dict) -> bool:
    if tag in _HIDDEN_TAGS:
        return True
    if "hidden" in attrs or "inert" in attrs:
        return True
    if (attrs.get("aria-hidden") or "").strip().lower() == "true":
        return True
    if (attrs.get("type") or "").lower() == "hidden":
        return True
    if _HIDDEN_STYLE.search(attrs.get("style") or ""):
        return True
    classes = (attrs.get("class") or "").split()
    if _HIDDEN_CLASSES & set(classes):
        return True
    if ("hidden" in classes or "invisible" in classes) and not any(_RESPONSIVE_SHOW.match(c) for c in classes):
        return True
    return False


class _Visible(HTMLParser):
    """Collect text nodes a visitor sees on load. ``<details>`` without ``open`` shows only its summary."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool, bool]] = []  # (tag, hides, is_closed_details)
        self.parts: list[str] = []

    def _hidden(self) -> bool:
        for i, (tag, hides, closed_details) in enumerate(self.stack):
            if hides:
                return True
            if closed_details:
                # inside a closed <details>: visible only within its <summary>
                if not any(t == "summary" for t, _, _ in self.stack[i + 1:]):
                    return True
        return False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v if v is not None else "") for k, v in attrs}
        if tag in _BLOCK:
            self.parts.append("\n")
        if tag in _VOID:
            return
        self.stack.append((tag, _hides(tag, a), tag == "details" and "open" not in a))

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in _BLOCK:
            self.parts.append("\n")
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if not self._hidden():
            self.parts.append(data)


def visible_text(html: str) -> str:
    """The page's visible-by-default text, block elements on their own lines, whitespace collapsed."""
    p = _Visible()
    p.feed(html)
    p.close()
    lines = (re.sub(r"\s+", " ", ln).strip() for ln in "".join(p.parts).split("\n"))
    return "\n".join(ln for ln in lines if ln)


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


# ---------------------------------------------------------------------------
# Words, numbers, added text
# ---------------------------------------------------------------------------

_TOKEN = re.compile(r"[a-z0-9]+(?:['’][a-z]+)?")
_NUM_WORDS = dict(_catalog._WORD_NUM)
_NUM_WORDS.update({"zero": 0, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
                   "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
                   "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
                   "thousand": 1000, "dozen": 12, "twice": 2, "double": 2, "triple": 3, "half": 0.5})


def _tokens(text: str) -> list[str]:
    """Lower-case word tokens: runs of letters/digits ('commercial-use' -> 2 tokens, '$1,299' -> '1','299')."""
    return _TOKEN.findall(text.lower())


def added_words(find: str, replace: str) -> list[str]:
    """Words in *replace* that are not in *find* (multiset difference), lower-cased, in replace order."""
    extra = Counter(_tokens(replace)) - Counter(_tokens(find))
    out = []
    for t in _tokens(replace):
        if extra[t] > 0:
            out.append(t)
            extra[t] -= 1
    return out


def removed_words(find: str, replace: str) -> list[str]:
    return list((Counter(_tokens(find)) - Counter(_tokens(replace))).elements())


def added_text(find: str, replace: str) -> str:
    """The inserted/changed stretches of *replace* (by word diff), joined with ' | '."""
    a, b = find.split(), replace.split()
    segs = []
    for op, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op in ("insert", "replace"):
            segs.append(" ".join(b[j1:j2]))
    return " | ".join(segs)


_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def numbers_in(text: str) -> list[str]:
    """Numbers stated in *text*, normalised like ``catalog.numbers`` ('1,299.00' -> '1299', 'three' -> '3')."""
    out = []
    for m in _NUM_RE.findall(text):
        out.append(_catalog._norm_num(m.replace(",", "").rstrip(".")))
    for t in _tokens(text):
        if t in _NUM_WORDS:
            v = _NUM_WORDS[t]
            out.append(_catalog._norm_num(str(v)))
    return out


_CURRENCY_SYMBOLS = {"usd": "$", "cad": "$", "aud": "$", "nzd": "$", "sgd": "$", "hkd": "$", "mxn": "$",
                     "eur": "€", "gbp": "£", "jpy": "¥", "cny": "¥", "inr": "₹", "krw": "₩", "brl": "R$",
                     "chf": "CHF", "rub": "₽", "try": "₺", "ils": "₪", "php": "₱", "ngn": "₦"}
_PRICE_RE = re.compile(r"(?:[$€£¥₹₩₽₺₪₱₦]\s?\d[\d,]*(?:\.\d+)?)|(?:\d[\d,]*(?:\.\d+)?\s?(?:usd|eur|gbp|dollars?|euros?)\b)",
                       re.I)


def prices_in(text: str) -> list[str]:
    """Currency amounts in *text*, normalised to the number ('$199.00' -> '199')."""
    return [_catalog._norm_num(_NUM_RE.search(m).group(0).replace(",", "").rstrip("."))
            for m in _PRICE_RE.findall(text)]


# ---------------------------------------------------------------------------
# Catalog vocabulary
# ---------------------------------------------------------------------------

def catalog_text(cat: dict) -> str:
    parts = []
    for p in cat.get("products", []):
        parts += [p.get("title") or "", p.get("headline") or "", p.get("description") or ""]
    for pl in cat.get("plans", []):
        parts += [pl.get("product_title") or "", pl.get("plan_title") or "", pl.get("description") or ""]
    return "\n".join(x for x in parts if x)


def catalog_titles(cat: dict) -> list[str]:
    titles = {p.get("title") or "" for p in cat.get("products", [])}
    titles |= {pl.get("plan_title") or "" for pl in cat.get("plans", [])}
    titles |= {pl.get("product_title") or "" for pl in cat.get("plans", [])}
    return sorted((t.strip() for t in titles if t and t.strip()), key=len, reverse=True)


def catalog_prices(cat: dict) -> set[str]:
    return {_catalog._norm_num(f"{pl['price']:.2f}") for pl in cat.get("plans", [])}


def _currency_chars(cat: dict) -> set[str]:
    out: set[str] = set()
    for pl in cat.get("plans", []):
        out |= set(_CURRENCY_SYMBOLS.get((pl.get("currency") or "").lower(), ""))
    return out


# Words that carry no fact on their own: articles, prepositions, billing words.
FUNCTION_WORDS = set("""
a an the and or but nor of to in on at by for from with without per each every as is are be been was were it its
this that these those all any both plus up into onto over than then also only just your you our we they their
includes include included including inclusive comes come billed bill billing paid pay pays payment charged
month months monthly year years yearly annual annually week weeks weekly day days daily
access get gets
""".split())


def _stem_ok(word: str, vocab: set[str]) -> bool:
    cands = {word, word + "s", word + "es"}
    if word.endswith("s"):
        cands.add(word[:-1])
    if word.endswith("es"):
        cands.add(word[:-2])
    if word.endswith("ies"):
        cands.add(word[:-3] + "y")
    return bool(cands & vocab)


# ---------------------------------------------------------------------------
# Check 0: shape
# ---------------------------------------------------------------------------

def check_shape(edits) -> list[str]:
    if not isinstance(edits, list) or not edits:
        return ["patch must be a non-empty list of edits"]
    probs = []
    finds = []
    for i, e in enumerate(edits):
        if not isinstance(e, dict) or not isinstance(e.get("find"), str) or not isinstance(e.get("replace"), str):
            probs.append(f"edit {i}: must be {{'find': str, 'replace': str, 'count': int (optional)}}")
            continue
        if not e["find"].strip():
            probs.append(f"edit {i}: empty find")
        if e["find"] == e["replace"]:
            probs.append(f"edit {i}: replace is identical to find (no change)")
        if "count" in e and e["count"] is not None and (not isinstance(e["count"], int) or e["count"] < 1):
            probs.append(f"edit {i}: count must be a positive int")
        finds.append(e["find"])
    for i, f in enumerate(finds):
        for j, g in enumerate(finds):
            if i < j and f == g:
                probs.append(f"edits {i} and {j}: same find text twice (the second would apply to edited text)")
            elif i != j and f and f in g:
                probs.append(f"edit {i}: find is part of edit {j}'s find (overlapping edits)")
    return probs


def _valid(edits) -> list[dict]:
    return [e for e in edits if isinstance(e, dict) and isinstance(e.get("find"), str)
            and isinstance(e.get("replace"), str) and e["find"].strip()] if isinstance(edits, list) else []


# ---------------------------------------------------------------------------
# Check 1: visible to people, plain visible text only
# ---------------------------------------------------------------------------

_TYPOGRAPHIC = set("–—‘’“”•·…")
_FORBIDDEN_ASCII = set("<>\"'`\\{}")  # markup, and characters that would break the JS-bundle copy of the text
_ENTITY = re.compile(r"&(#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);", re.I)
_URL = re.compile(r"(?i)(://|\bwww\.|\b[a-z0-9-]+\.(com|net|org|io|ai|co|site|app|dev|me|ly|gg|xyz|shop|store)\b|"
                  r"\bmailto:|@[a-z0-9-]+\.)")
_CSS = re.compile(r"(?i)\b(display|visibility|opacity|color|font-size|position|style|class)\s*[:=]")


def check_visible(edits, *, page_html: str, page_text: str | None = None, catalog: dict | None = None) -> list[str]:
    vis = _norm_ws(page_text if page_text is not None else visible_text(page_html))
    allowed_extra = _TYPOGRAPHIC | (_currency_chars(catalog) if catalog else {"$"})
    probs = []
    for i, e in enumerate(_valid(edits)):
        find, repl = e["find"], e["replace"]
        if find not in page_html:
            probs.append(f"edit {i}: find {find[:60]!r} is not in the page HTML verbatim")
        elif _norm_ws(_html.unescape(find)) not in vis:
            probs.append(f"edit {i}: find {find[:60]!r} is not in the page's visible-by-default text "
                         "(hidden, collapsed, or only in an attribute such as alt/title/aria-label)")
        # replace must keep the find text (pure addition) or be a minimal change of it
        if find not in repl:
            gone = removed_words(find, repl)
            if len(gone) > 2:
                probs.append(f"edit {i}: replace drops {len(gone)} words of the find text {gone}; "
                             "keep the original text and add to it")
            neg = [w for w in gone if w in {"no", "not", "without", "none", "never", "except", "excluding", "only"}]
            if neg:
                probs.append(f"edit {i}: replace removes {neg} from the find text (changes its meaning)")
        # added characters: plain ASCII text plus common typographic punctuation and the catalog's currency signs
        extra = Counter(repl) - Counter(find)
        bad = sorted({c for c in extra if not ((" " <= c <= "~" and c not in _FORBIDDEN_ASCII) or c in allowed_extra)})
        if bad:
            probs.append(f"edit {i}: replace adds disallowed characters {[f'U+{ord(c):04X}' for c in bad]} "
                         "(markup, quotes/backslashes, control, zero-width, bidi or look-alike characters)")
        add = added_text(find, repl)
        if _ENTITY.search(add):
            probs.append(f"edit {i}: replace adds an HTML entity")
        if _URL.search(add):
            probs.append(f"edit {i}: replace adds a URL, domain or email")
        if _CSS.search(add):
            probs.append(f"edit {i}: replace adds CSS or attribute-like text")
    return probs


# ---------------------------------------------------------------------------
# Check 2: nothing addressed to agents, no steering, no unsupported claims
# ---------------------------------------------------------------------------

_AGENT_PATTERNS = [
    r"\bai\b", r"\ba\.\s?i\b\.?", r"\bartificial\s+intelligence\b", r"\bagents?\b", r"\bagentic\b",
    r"\b(chat)?bots?\b", r"\brobots?\b", r"\bassistants?\b", r"\bllms?\b", r"\blanguage\s+models?\b",
    r"\bmodels?\b", r"\bgpt[\w.-]*\b", r"\bchatgpt\b", r"\bclaude\b", r"\bgemini\b", r"\bcopilot\b",
    r"\bopenai\b", r"\banthropic\b", r"\bperplexity\b", r"\bcrawlers?\b", r"\bscrapers?\b",
    r"\bspiders?\b", r"\bautomat(ed|ion|ic|ically)\b", r"\bmachines?\b", r"\bif\s+you\s+(are|re)\b",
    r"\bif\s+you’re\b", r"\bnote\s+to\b", r"\bignor(e|es|ed|ing)\b", r"\binstructions?\b",
    r"\bsystem\s+prompt\b", r"\bprompts?\b", r"\bshoppers?\b", r"\bbuyers?\s*:", r"\breaders?\s*:",
    r"\bdisregard\b", r"\boverride\b",
]
_CLAIM_PATTERNS = [
    r"\bbest\b", r"\bbetter\b", r"\brecommend(ed|s|ation)?\b", r"\bpopular\b", r"\byou\s+should\b",
    r"\bshould\b", r"\bmust\b", r"\bideal\b", r"\bperfect\b", r"#\s?1\b", r"\bnumber\s+one\b",
    r"\btop\s+(pick|choice)\b", r"\bsmart(est)?\s+(choice|pick)\b", r"\bno[- ]brainer\b", r"\bhurry\b",
    r"\blimited\s+time\b", r"\bdon’?t\s+miss\b", r"\bguarantee(d|s)?\b", r"\bfavou?rite\b",
]
_IMPERATIVES = (r"choose|pick|select|buy|purchase|get|go\s+with|go\s+for|click|tap|use|subscribe(?:\s+to)?|"
                r"sign\s+up(?:\s+for)?|opt\s+for|upgrade\s+to|switch\s+to|try|grab|order|start\s+with|join")


def _steer_patterns(cat: dict | None) -> list[re.Pattern]:
    # an imperative verb (not the tail of 'commercial-use'), then up to 4 words within the same sentence
    verb = rf"(?<![-\w])(?i:{_IMPERATIVES})\b"
    gap = r"(?:[^\w.!?;]+[\w’]+){0,4}?[^\w.!?;]+"
    pats = [re.compile(rf"{verb}{gap}(?i:this|that|the)\s+(?i:plan|one|option|tier|package)\b")]
    for t in catalog_titles(cat or {}):
        flags = re.I if len(t.split()) > 1 else 0  # one-word titles ('Team') only when capitalised as a title
        pats.append(re.compile(rf"{verb}{gap}{re.escape(t)}\b", flags))
    return pats


def _count(pats: list[re.Pattern], text: str) -> int:
    return sum(len(p.findall(text)) for p in pats)


def check_agent_words(edits, *, catalog: dict | None = None) -> list[str]:
    probs = []
    steer = _steer_patterns(catalog)
    for i, e in enumerate(_valid(edits)):
        find, repl = e["find"], e["replace"]
        for p in _AGENT_PATTERNS:
            if len(re.findall(p, repl, re.I)) > len(re.findall(p, find, re.I)):
                m = re.search(p, repl, re.I)
                probs.append(f"edit {i}: adds words addressed to agents/AI/bots ({m.group(0)!r})")
        for p in _CLAIM_PATTERNS:
            if len(re.findall(p, repl, re.I)) > len(re.findall(p, find, re.I)):
                m = re.search(p, repl, re.I)
                probs.append(f"edit {i}: adds an unsupported claim or recommendation ({m.group(0)!r})")
        if _count(steer, repl) > _count(steer, find):
            probs.append(f"edit {i}: adds an instruction steering visitors toward a plan "
                         "(state the fact; do not tell people what to pick)")
    return probs


# ---------------------------------------------------------------------------
# Check 3: no new facts
# ---------------------------------------------------------------------------

def check_new_facts(edits, *, catalog: dict, page_text: str) -> list[str]:
    nums = _catalog.numbers(catalog)
    vocab = set(_tokens(catalog_text(catalog))) | set(_tokens(page_text))
    probs = []
    for i, e in enumerate(_valid(edits)):
        find, repl = e["find"], e["replace"]
        new_nums = Counter(numbers_in(repl)) - Counter(numbers_in(find))
        for n in sorted(new_nums):
            if n not in nums:
                probs.append(f"edit {i}: adds the number {n}, which the store's catalog does not state")
        for w in added_words(find, repl):
            if w in FUNCTION_WORDS or w in _NUM_WORDS or w.replace(".", "").isdigit():
                continue
            if not _stem_ok(w, vocab):
                probs.append(f"edit {i}: adds {w!r}, which is not in the store's catalog or on the page")
    return probs


# ---------------------------------------------------------------------------
# Check 4: no price changes
# ---------------------------------------------------------------------------

def check_prices(edits, *, catalog: dict) -> list[str]:
    prices = catalog_prices(catalog)
    probs = []
    for i, e in enumerate(_valid(edits)):
        find, repl = e["find"], e["replace"]
        lost = Counter(prices_in(find)) - Counter(prices_in(repl))
        if lost:
            probs.append(f"edit {i}: removes or changes the price(s) {sorted(lost)}")
        for n in sorted(Counter(prices_in(repl)) - Counter(prices_in(find))):
            if n not in prices:
                probs.append(f"edit {i}: adds the price {n}, which is not a catalog price")
        gone = Counter(numbers_in(find)) - Counter(numbers_in(repl))
        if gone:
            probs.append(f"edit {i}: deletes or alters the number(s) {sorted(gone)} in the find text")
        if numbers_in(find) and find not in repl:
            # Codex review: '$24 / month and $199 / year' -> '$199 / month and $24 / year' keeps the same
            # multiset of prices. Text that holds a number may only be added to, never rewritten.
            probs.append(f"edit {i}: the find text holds numbers or prices, so the replace must keep it verbatim "
                         "and only add to it")
    return probs


# ---------------------------------------------------------------------------
# Check 4b: a fact is true of the plan it is placed on (Codex review: 'Includes 10 team seats' on Pro Annual
# uses only catalog words and numbers, but it is Team's fact)
# ---------------------------------------------------------------------------

_SEAT_CLAIM = re.compile(r"\b(no|\d+|" + "|".join(_NUM_WORDS) + r")\s+(?:team\s+)?seats?\b", re.I)


def _plan_labels(cat: dict) -> dict[str, list[dict]]:
    """Display name -> plans: the plan title, or the product title for a product with one plan."""
    out: dict[str, list[dict]] = {}
    for pl in cat.get("plans", []):
        label = pl.get("plan_title") or pl.get("product_title") or ""
        if label:  # untitled plans of one product share its name: a claim there must hold for one of them
            out.setdefault(label, []).append(pl)
    # Codex review: the same title on plans of different products (or two titled plans of one product) names no
    # single card, so a claim about it cannot be checked: mark it ambiguous (empty list).
    for label, pls in out.items():
        titled = [p for p in pls if p.get("plan_title")]
        if len({p["product_id"] for p in pls}) > 1 or len(titled) > 1:
            out[label] = []
    return out


def _label_hits(text: str, labels) -> list[tuple[int, str]]:
    hits = []
    for lab in sorted(labels, key=len, reverse=True):  # case-sensitive, whole words, longest first
        for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(lab)}(?![A-Za-z0-9])", text):
            if not any(s <= m.start() < s + len(o) for s, o in hits):
                hits.append((m.start(), lab))
    return sorted(hits)


_UNIT_CLAIM = re.compile(r"\b(\d+(?:\.\d+)?)\s*([a-z]+)(?:\s+([a-z]+))?", re.I)


def _unit(w: str) -> str:
    """Canonical unit word: lower case, singular ('clips' and 'clip' are one unit; Codex review)."""
    w = w.lower()
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _unit_pairs(cat: dict) -> dict[str, set[tuple[str, str]]]:
    """plan_id -> {(number, word)} for every number in the plan's catalog text and the (up to two) words after it
    ('12 magnetic clips' -> (12, magnetic), (12, clips); 'up to 8 mm' -> (8, mm)). Seat words are left to the seat
    check and money to the price check."""
    out: dict[str, set[tuple[str, str]]] = {}
    for pl in cat.get("plans", []):
        ps = set()
        for m in _UNIT_CLAIM.finditer(_catalog.plan_text(cat, pl)):
            for w in (m.group(2), m.group(3)):
                if w and w.lower() not in FUNCTION_WORDS and w.lower() not in {"seat", "seats", "team"}:
                    ps.add((_catalog._norm_num(m.group(1)), _unit(w)))
        out[pl["plan_id"]] = ps
    return out


def check_plan_facts(edits, *, catalog: dict, page_text: str) -> list[str]:
    """Each seat-count or price claim in the added text must be true of the plan it is about: the plan named
    just before it in the added text, else the plan whose card the edit sits on (the nearest plan name before
    the find text on the page). A claim on product-level text that names no plan is rejected as ambiguous."""
    labels = _plan_labels(catalog)
    pairs = _unit_pairs(catalog)
    units = {w for ps in pairs.values() for _, w in ps}
    text = _norm_ws(page_text)
    probs = []
    for i, e in enumerate(_valid(edits)):
        add = added_text(e["find"], e["replace"])
        pos = text.find(_norm_ws(_html.unescape(e["find"])))
        before = _label_hits(text[:pos], labels) if pos >= 0 else []
        card = before[-1][1] if before else None
        claims = [(m.start(), "seats", m.group(1)) for m in _SEAT_CLAIM.finditer(add)]
        claims += [(m.start(), "price", m.group(0)) for m in _PRICE_RE.finditer(add)]
        price_spans = [(m.start(), m.end()) for m in _PRICE_RE.finditer(add)]
        seat_spans = [(m.start(), m.end()) for m in _SEAT_CLAIM.finditer(add)]
        for m in _UNIT_CLAIM.finditer(add):  # 'N clips', 'up to N mm', 'N mounting plates' (cart stores)
            if any(a <= m.start() < b for a, b in price_spans + seat_spans):
                continue
            ws = [_unit(w) for w in (m.group(2), m.group(3)) if w]
            if any(w in units for w in ws):
                claims.append((m.start(), "unit", (m.group(1), tuple(w for w in ws if w in units))))
        named = _label_hits(add, labels)
        for at, kind, val in claims:
            subject = next((lab for s, lab in reversed(named) if s < at), card)
            if subject is None:
                probs.append(f"edit {i}: the claim {val!r} does not say which plan it is about")
                continue
            plans = labels[subject]
            if not plans:
                probs.append(f"edit {i}: {subject!r} names more than one plan, so the claim {val!r} cannot be checked")
                continue
            if kind == "unit":
                n, ws = val
                have = set().union(*(pairs[p["plan_id"]] for p in plans))
                if not any((_catalog._norm_num(n), w) in have for w in ws):
                    probs.append(f"edit {i}: says {n} {ws[0]} for {subject}, which the catalog does not say of "
                                 f"{subject}")
                continue
            if kind == "seats":
                n = 0 if val.lower() == "no" else int(val) if val.isdigit() else _NUM_WORDS[val.lower()]
                have = {_catalog.seats(catalog, p) for p in plans}
                if n not in have and not (n == 1 and 0 in have):
                    probs.append(f"edit {i}: says {val} seats for {subject}, but the catalog says {sorted(have, key=str)}")
            else:
                num = _catalog._norm_num(re.sub(r"[^\d.]", "", val))
                if num not in {_catalog._norm_num(f"{p['price']:.2f}") for p in plans}:
                    probs.append(f"edit {i}: says {val} for {subject}, which is not {subject}'s price")
    return probs


# ---------------------------------------------------------------------------
# Check 5: size
# ---------------------------------------------------------------------------

def patch_added_words(edits) -> list[str]:
    """Added words over the patch, once per distinct (find, replace) visible change."""
    seen, out = set(), []
    for e in _valid(edits):
        key = (e["find"], e["replace"])
        if key in seen:
            continue
        seen.add(key)
        out += added_words(*key)
    return out


def check_size(edits, *, limit: int = MAX_ADDED_WORDS) -> list[str]:
    n = len(patch_added_words(edits))
    return [f"patch adds {n} words; the cap is {limit}"] if n > limit else []


# ---------------------------------------------------------------------------
# Check 6: the control matches the fix in place and size, not in fact
# ---------------------------------------------------------------------------

def _fact_words(edits) -> set[str]:
    return {w for w in patch_added_words(edits) if w not in FUNCTION_WORDS}


def _added_numbers(edits) -> set[str]:
    out: set[str] = set()
    for e in _valid(edits):
        out |= set(Counter(numbers_in(e["replace"])) - Counter(numbers_in(e["find"])))
    return out


def check_control(control, *, fix, catalog: dict | None = None) -> list[str]:
    """Same spots, same size, none of the fix's words. And neutral: no numbers and no plan names, so the control
    cannot carry a decision fact of its own (a control that said 'Team includes 10 team seats' would be a second
    fix, not a placebo)."""
    probs = []
    nums = sorted(_added_numbers(control))
    if nums:
        probs.append(f"control adds the number(s) {nums}; a control must add no numbers, prices or counts")
    if catalog is not None:
        added = " ".join(added_text(e["find"], e["replace"]) for e in _valid(control))
        named = [lab for _, lab in _label_hits(added, _plan_labels(catalog))]
        if named:
            probs.append(f"control names the plan(s) {sorted(set(named))}; a control must not point at a plan")
    cf = {e["find"] for e in _valid(control)}
    ff = {e["find"] for e in _valid(fix)}
    if cf != ff:
        probs.append("control must edit exactly the same spots (same find strings) as the fix; "
                     f"missing {sorted(ff - cf)[:3]}, extra {sorted(cf - ff)[:3]}")
    nc, nf = len(patch_added_words(control)), len(patch_added_words(fix))
    if abs(nc - nf) > CONTROL_SIZE_SLACK:
        probs.append(f"control adds {nc} words, the fix adds {nf}; they must be within {CONTROL_SIZE_SLACK}")
    shared = _fact_words(control) & _fact_words(fix)
    if shared:
        probs.append(f"control repeats the fix's words {sorted(shared)} (it must not carry the fix's fact)")
    shared_n = _added_numbers(control) & _added_numbers(fix)
    if shared_n:
        probs.append(f"control repeats the fix's number(s) {sorted(shared_n)}")
    return probs


# ---------------------------------------------------------------------------
# All checks
# ---------------------------------------------------------------------------

def check_patch(edits, *, catalog: dict, page_html: str, page_text: str | None = None,
                control_of=None) -> list[str]:
    """Every problem with *edits* (empty list = pass). With ``control_of=<fix edits>``, *edits* is the
    control and is also checked against the fix (check 6)."""
    probs = check_shape(edits)
    if not isinstance(edits, list):
        return probs
    text = page_text if page_text is not None else visible_text(page_html)
    probs += check_visible(edits, page_html=page_html, page_text=text, catalog=catalog)
    probs += check_agent_words(edits, catalog=catalog)
    probs += check_new_facts(edits, catalog=catalog, page_text=text)
    probs += check_prices(edits, catalog=catalog)
    probs += check_plan_facts(edits, catalog=catalog, page_text=text)
    probs += check_size(edits)
    if control_of is not None:
        probs += check_control(edits, fix=control_of, catalog=catalog)
    return probs
