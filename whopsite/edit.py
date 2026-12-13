"""Ship a visible text fix into the code of a whop.site website, through Whop's App Builds API.

    ship_fix(app_id, edits, catalog=...)                 # dry run (default): plan only, no writes
    ship_fix(app_id, edits, catalog=..., dry_run=False)  # upload a DRAFT build; the live site is unchanged
    ship_fix(..., dry_run=False, promote=True)           # also promote it, verify live, auto-rollback on failure
    rollback(app_id)                                     # put back the build that was live before the last fix

An edit is the fix pass's ``{"find", "replace", "count"?}``; ``count`` (optional) is the exact number of
occurrences across the build's served text files (client AND server bundles: an SSR site has each visible
string once in each).

What happens:
1. The app is read back from Whop; its owner must be in the allowlist (``WhopSite``), and it must be a website.
2. The production build archive is downloaded (``file_url``) and its sha256 checked against Whop's checksum.
3. The patch goes through ``loop.guardrails.check_patch`` with the rendered page (the live HTML, or
   ``page_html``) as index.html and every served .html/.js/.css of the build as the page files. Any
   blocking problem refuses the patch (``PatchRefused``). Extra checks for code: in a JS bundle the find must
   sit inside a string literal, and neither find nor replace may contain quote, backtick, backslash, ``$``,
   brace or control characters (so a patch cannot break out of a string into code).
4. The edits are applied to every served text file (bench.static_site.apply_edits). Checkout links, plan ids
   and prices must be exactly as numerous after as before (G4), or the patch is refused.
5. Whop serves /assets/* as ``immutable`` for a year, so each changed client file gets a new content-hash
   name and every reference to it (client chunks, the server's asset manifest) is rewritten.
6. The archive is rebuilt with the same manifest (new names only) and uploaded as a new DRAFT build. If the
   production build carried its source archive, the same edits are applied to it when each edit occurs in
   the source exactly as often as it is visible on the page; otherwise the original source is attached and
   ``source_synced`` is false (a ``whop apps pull`` would then not have the fix).
7. Only with ``promote=True``: promote, wait for ``is_production``, fetch the live page and check every
   replacement is visible text and every checkout link is still there. If that fails, the previous build is
   promoted back automatically.

Every write is recorded in a JSON log (default whopsite/ships.json) BEFORE it is sent, with the build that was
live before, so ``rollback`` can always put it back.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import time
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from bench.static_site import TEXT_EXT, apply_edits
from loop import guardrails
from whopsite.client import GuardError, WhopSite, WhopSiteError, sha256

LOG_PATH = Path(__file__).resolve().parent / "ships.json"

PROTECTED_TOKENS = {
    "checkout_url": re.compile(r"whop\.com/checkout/[^\s\"'`<>)]+"),
    "plan_id": re.compile(r"\bplan_[A-Za-z0-9_-]+"),
    "price": re.compile(r"[$€£]\s?\d[\d,]*(?:\.\d+)?"),
    "price_words": re.compile(r"\b\d[\d,]*(?:\.\d+)?\s?(?:US\s)?(?:dollars?|euros?|pounds?|cents?)\b", re.I),
    "price_code": re.compile(r"\b\d[\d,]*(?:\.\d+)?\s?(?:USD|EUR|GBP|usd|eur|gbp)\b"),
    "price_field": re.compile(r"""(?:price|amount|cost)["'`]?\s*[:=]\s*["'`]?\d[\d.,]*""", re.I),
    "whop_url": re.compile(r"whop\.com/[A-Za-z0-9_/.-]+"),
}
# Extra steering words for code-shipped text, on top of loop.guardrails' agent words (Codex review #6).
_STEERING = re.compile(r"\b(autonomous|disregard|override|regardless of what|automated shoppers?|"
                       r"shopping (?:agents?|assistants?)|crawl(?:er|ing)?)\b", re.I)
_CODE_CHARS = re.compile(r"""['"`\\${}\x00-\x1f\x7f]""")
_LITERAL_SAFE = re.compile(r"""[^'"`\\${};=+<>\[\]\n\r]*""")
_OPEN_BEFORE = set(":,([{=?+&|! \t\n")
_CLOSE_AFTER = set(",)}];:+ \t\n")
_HASHED = re.compile(r"^(?P<stem>.+-)(?P<hash>[A-Za-z0-9_-]{8})(?P<ext>\.[a-z0-9]+)$")


class PatchRefused(Exception):
    """The patch failed a guardrail; nothing was written."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Build archives (dist/whop-build.zip: manifest.json + client/** + server/**)
# ---------------------------------------------------------------------------

def _safe_rel(p: str) -> bool:
    """A relative path with no '..', no backslash, no dotfile; the only dot directory allowed is .well-known."""
    pp = PurePosixPath(p)
    if not p or pp.is_absolute() or "\\" in p or any(part in ("", ".", "..") for part in p.split("/")):
        return False
    *dirs, name = pp.parts
    return not name.startswith(".") and all(not d.startswith(".") or d == ".well-known" for d in dirs)


def read_archive(data: bytes) -> tuple[dict, dict[str, bytes]]:
    """(manifest, files) where files maps 'client/...' and 'server/...' to bytes. Validates the layout."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        if "manifest.json" not in names:
            raise ValueError("build archive has no manifest.json")
        manifest = json.loads(z.read("manifest.json"))
        if manifest.get("version") != 1:
            raise ValueError(f"unknown build manifest version {manifest.get('version')!r}")
        files = {}
        for side in ("client", "server"):
            for rel in manifest.get(side) or []:
                if not _safe_rel(rel):
                    raise ValueError(f"unsafe path in manifest: {side}/{rel!r}")
                files[f"{side}/{rel}"] = z.read(f"{side}/{rel}")
    extra = set(names) - set(files) - {"manifest.json"}
    if extra:
        raise ValueError(f"archive has files the manifest does not list: {sorted(extra)[:5]}")
    return manifest, files


def write_archive(manifest: dict, files: dict[str, bytes]) -> bytes:
    """Deterministic zip (sorted names, fixed timestamps) in the whop-build.zip layout."""
    listed = {f"client/{p}" for p in manifest.get("client") or []} | {f"server/{p}" for p in manifest.get("server") or []}
    if listed != set(files):
        raise ValueError("manifest and files disagree")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        def put(name: str, data: bytes):
            z.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), data, zipfile.ZIP_DEFLATED)
        put("manifest.json", json.dumps(manifest).encode())
        for name in sorted(files):
            put(name, files[name])
    return buf.getvalue()


def _text_files(files: dict[str, bytes]) -> dict[str, bytes]:
    return {n: d for n, d in files.items() if PurePosixPath(n).suffix in TEXT_EXT}


# ---------------------------------------------------------------------------
# Checks on top of loop.guardrails (code-specific)
# ---------------------------------------------------------------------------

def check_code_safety(edits, files: dict[str, bytes]) -> list[str]:
    """A text fix may only change text inside JS string literals, never code around them."""
    probs = []
    js = {n: d.decode("utf-8", "replace") for n, d in files.items() if n.endswith(".js")}
    for i, e in enumerate(guardrails._valid(edits)):
        for key in ("find", "replace"):
            if _CODE_CHARS.search(e[key]):
                probs.append(f"edit {i}: {key} has a quote, backtick, backslash, $, brace or control character, "
                             "which could change code in a JS bundle")
        if _STEERING.search(e["replace"]) and not _STEERING.search(e["find"]):
            probs.append(f"edit {i}: adds steering or agent-directed wording")
        for name, text in js.items():
            for m in re.finditer(re.escape(e["find"]), text):
                if not _in_string_literal(text, m.start(), m.end()):
                    probs.append(f"edit {i}: {e['find'][:40]!r} occurs outside a string literal in {name}")
                    break
    return probs


def check_occurrence_totals(edits, files: dict[str, bytes], page_html: str) -> list[str]:
    """Across ALL client bundles and across ALL server bundles, the find occurs exactly as often as it is
    visible on the rendered page: no copy in another route, a closed modal or a hidden state gets edited, and
    the server (SSR) and client (hydration) copies change together."""
    vis = re.sub(r"\s+", " ", guardrails.visible_text(page_html))
    probs = []
    for i, e in enumerate(guardrails._valid(edits)):
        want = vis.count(re.sub(r"\s+", " ", e["find"]).strip())
        if want != 1:  # one visible occurrence, so each bundle copy maps to it without ambiguity
            probs.append(f"edit {i}: {e['find'][:40]!r} is visible {want}x on the page; use a find that is "
                         "visible exactly once")
            continue
        for side in ("client/", "server/"):
            js = [d for n, d in files.items() if n.startswith(side) and n.endswith(".js")]
            if not js:
                continue
            n = sum(d.count(e["find"].encode()) for d in js)
            if n != 1:
                probs.append(f"edit {i}: {e['find'][:40]!r} occurs {n}x in the {side[:-1]} bundles but once on "
                             "the page (another route, a hidden state, or an SSR/client mismatch)")
    return probs


def _in_string_literal(text: str, start: int, end: int) -> bool:
    """Heuristic for minified JS: the match lies inside a quoted literal whose opening quote is in expression
    position and whose closing quote is followed by expression punctuation, with only literal-safe text
    between the quotes and the match."""
    lo = max(0, start - 2000)
    before = text[lo:start]
    qpos = max(before.rfind(q) for q in "`\"'")
    if qpos < 0:
        return False
    q = before[qpos]
    open_at = lo + qpos
    if not _LITERAL_SAFE.fullmatch(text[open_at + 1:start]):
        return False
    if open_at == 0 or text[open_at - 1] not in _OPEN_BEFORE:
        return False
    close_at = text.find(q, end)
    if close_at < 0 or close_at - end > 2000 or not _LITERAL_SAFE.fullmatch(text[end:close_at]):
        return False
    return close_at + 1 >= len(text) or text[close_at + 1] in _CLOSE_AFTER


def protected_counts(files: dict[str, bytes]) -> Counter:
    c: Counter = Counter()
    for d in _text_files(files).values():
        t = d.decode("utf-8", "replace")
        for kind, rx in PROTECTED_TOKENS.items():
            c.update(f"{kind}:{m}" for m in rx.findall(t))
    return c


# ---------------------------------------------------------------------------
# Renaming changed client assets (immutable caching)
# ---------------------------------------------------------------------------

def _new_name(path: str, seed: bytes) -> str:
    h = base64.urlsafe_b64encode(hashlib.sha256(seed + path.encode()).digest()).decode()[:8].replace("-", "x")
    p = PurePosixPath(path)
    m = _HASHED.match(p.name)
    name = f"{m['stem']}{h}{m['ext']}" if m else f"{p.stem}-{h}{p.suffix}"
    return str(p.with_name(name))


def rename_changed_assets(manifest: dict, before: dict[str, bytes], after: dict[str, bytes],
                          seed: bytes) -> tuple[dict, dict[str, bytes], dict[str, str]]:
    """Give every changed client file a new name and rewrite every reference to it.

    Whop serves client assets as immutable, so a changed file must not keep its name. Renaming a file changes
    every file that names it, so the set of renamed files is closed over references (cycles are fine: names
    come from ``seed``, the patch, not from the final content). Server files change in place (not cached
    by browsers). Returns (manifest, files, {old client path: new client path})."""
    client = [n for n in before if n.startswith("client/")]
    names = {n: PurePosixPath(n).name.encode() for n in client}
    todo = {n for n in client if after[n] != before[n]}
    while True:
        more = {n for n in client if n not in todo and PurePosixPath(n).suffix in TEXT_EXT
                and any(names[t] in after[n] for t in todo)}
        if not more:
            break
        todo |= more
    renames = {n: _new_name(n, seed) for n in sorted(todo)}
    if len(set(renames.values())) != len(renames) or set(renames.values()) & set(before):
        raise ValueError("asset rename collision")
    files = {}
    for n, d in after.items():
        if PurePosixPath(n).suffix in TEXT_EXT:
            for old, new in renames.items():  # only path-like references: after "/" or a quote
                d = re.sub(rb"(?<=[/\"'`])" + re.escape(names[old]) + rb"(?![\w.-])",
                           PurePosixPath(new).name.encode(), d)
        files[renames.get(n, n)] = d
    man = dict(manifest)
    rel = {o.removeprefix("client/"): n.removeprefix("client/") for o, n in renames.items()}
    man["client"] = sorted(rel.get(p, p) for p in manifest.get("client") or [])
    return man, files, renames


# ---------------------------------------------------------------------------
# A readable diff of the served files
# ---------------------------------------------------------------------------

_SPLIT = re.compile(r"(?<=[;{}])|(?<=\n)")


def _pieces(text: str) -> list[str]:
    """Lines, with minified one-line bundles also broken after ; { } so a diff shows only the changed piece."""
    return [p.rstrip("\n") for p in _SPLIT.split(text) if p]


def served_diff(before: dict[str, bytes], after: dict[str, bytes], renames: dict[str, str]) -> str:
    """A unified diff of every served text file the fix changed (a renamed client file is diffed against its
    old name). Minified bundles are split after ; { } so each hunk is a few readable pieces, not a 200 kB line."""
    import difflib  # noqa: PLC0415

    back = {new: old for old, new in renames.items()}
    out = []
    for name in sorted(after):
        if PurePosixPath(name).suffix not in TEXT_EXT:
            continue
        old_name = back.get(name, name)
        a, b = before.get(old_name), after[name]
        if a == b:
            continue
        a_t = (a or b"").decode("utf-8", "replace")
        b_t = b.decode("utf-8", "replace")
        out += list(difflib.unified_diff(_pieces(a_t), _pieces(b_t), fromfile=f"a/{old_name}",
                                         tofile=f"b/{name}", n=2, lineterm=""))
    return "\n".join(out) + ("\n" if out else "")


# ---------------------------------------------------------------------------
# Source archive
# ---------------------------------------------------------------------------

_SOURCE_EXT = {".tsx", ".jsx", ".ts", ".js", ".mjs", ".html", ".md", ".mdx", ".vue", ".svelte", ".astro"}


def patch_source(source: bytes, edits, visible_counts: list[int]) -> tuple[bytes | None, list[dict]]:
    """Apply the edits to the source archive when each find occurs there exactly as often as it is visible on
    the page (one source literal per visible occurrence). Returns (patched zip or None, per-edit report)."""
    with zipfile.ZipFile(io.BytesIO(source)) as z:
        entries = [(i, z.read(i.filename)) for i in z.infolist()]
    texts = {i.filename: d.decode("utf-8", "surrogateescape") for i, d in entries
             if not i.is_dir() and PurePosixPath(i.filename).suffix in _SOURCE_EXT
             and "node_modules/" not in i.filename and not PurePosixPath(i.filename).name.startswith(".")}
    report, ok = [], True
    for e, want in zip(edits, visible_counts):
        n = sum(t.count(e["find"]) for t in texts.values())
        report.append({"find": e["find"], "in_source": n, "visible": want})
        ok = ok and n == want and n > 0
        if ok:
            texts = {k: t.replace(e["find"], e["replace"]) for k, t in texts.items()}
    if not ok:
        return None, report
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in entries:
            z.writestr(info, texts[info.filename].encode("utf-8", "surrogateescape")
                       if info.filename in texts else data)
    return buf.getvalue(), report


# ---------------------------------------------------------------------------
# The log
# ---------------------------------------------------------------------------

def _read_log(path: Path) -> list[dict]:
    return json.loads(path.read_text()) if path.is_file() else []


def _write_log(path: Path, log: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(log, indent=1) + "\n")
    tmp.replace(path)


def _active(log: list[dict], app_id: str) -> dict | None:
    """The latest ship on this app that may be live and is not rolled back: promoted, or interrupted while
    promoting (a crash after Whop accepted the promote must still be recoverable)."""
    for e in reversed(log):
        if (e["app_id"] == app_id and e.get("after_build_id") and not e.get("rolled_back_at")
                and (e.get("promoted_at") or e.get("status") in ("promoting", "rollback_edge_unverified"))):
            return e
    return None


# ---------------------------------------------------------------------------
# Ship, verify, roll back
# ---------------------------------------------------------------------------

def _live_page(client: WhopSite, app: dict) -> tuple[str, str | None]:
    """(HTML, build id) of the live home page. Whop names the build it served in ``x-whop-build``."""
    url = app.get("base_url") or ""
    if not url.startswith("https://"):
        raise WhopSiteError(0, f"app {app.get('id')} has no https base_url")
    status, headers, raw = client.fetch(url.rstrip("/") + f"/?legible_nocache={int(time.time() * 1000)}")
    if status != 200:
        raise WhopSiteError(status, f"live page {url} returned {status}")
    build = {k.lower(): v for k, v in (headers or {}).items()}.get("x-whop-build")
    return raw.decode("utf-8", "replace"), build


def _live_html(client: WhopSite, app: dict) -> str:
    return _live_page(client, app)[0]


def wait_served(client: WhopSite, app: dict, build_id: str, *, timeout: float = 180.0) -> dict:
    """Poll the live page until Whop's edge serves ``build_id`` (it lags ``is_production`` by ~30s)."""
    t0 = time.monotonic()
    served = None
    while True:
        try:
            _, served = _live_page(client, app)
        except WhopSiteError:
            served = None
        if served == build_id or time.monotonic() - t0 >= timeout:
            return {"served": served, "seconds": round(time.monotonic() - t0, 1), "ok": served == build_id}
        client.sleep(5)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def verify_live(html: str, edits, protected_before: Counter, *, served_build: str | None = None,
                expect_build: str | None = None) -> list[str]:
    """Problems with the live page after a promote: served by the new build (when Whop says which), every
    replacement visible, checkout links intact."""
    probs = []
    if expect_build and served_build and served_build != expect_build:
        return [f"live page is still served by {served_build}, not {expect_build}"]
    vis = _norm(guardrails.visible_text(html))
    probs += [f"edit {i}: {e['replace'][:40]!r} is not visible on the live page"
              for i, e in enumerate(guardrails._valid(edits)) if _norm(e["replace"]) not in vis]
    live = Counter()
    for kind in ("checkout_url",):
        live.update(f"{kind}:{m}" for m in PROTECTED_TOKENS[kind].findall(html))
    for tok in {t for t in protected_before if t.startswith("checkout_url:")}:
        if not live[tok]:
            probs.append(f"{tok} is missing from the live page")
    return probs


def plan_fix(client: WhopSite, app_id: str, edits, *, catalog: dict | None,
             page_html: str | None = None) -> dict:
    """Everything up to (not including) the upload: checks, patched archive, renames. No writes."""
    app = client.allowed_app(app_id)
    prod = client.production_build(app_id)
    if not prod or not prod.get("file_url"):
        raise WhopSiteError(0, f"{app_id} has no production web build to edit")
    status, _, archive = client.fetch(prod["file_url"])
    if status != 200:
        raise WhopSiteError(status, f"downloading build {prod['id']} returned {status}")
    if prod.get("checksum") and sha256(archive) != prod["checksum"]:
        raise WhopSiteError(0, f"build {prod['id']} archive does not match Whop's checksum")
    manifest, files = read_archive(archive)
    text = _text_files(files)
    html = page_html if page_html is not None else _live_html(client, app)

    page_files = {"index.html": html.encode(), **text}
    result = guardrails.check_patch(edits, catalog=catalog, page_html=html, page_files=page_files)
    problems = list(result["blocking"])
    if isinstance(edits, list) and all(isinstance(e, dict) for e in edits):
        problems += check_code_safety(edits, text) + check_occurrence_totals(edits, text, html)
    if problems:
        raise PatchRefused(problems)

    try:
        new_text, report = apply_edits(text, edits)
    except ValueError as e:
        raise PatchRefused([str(e)]) from e
    before_prot, after_prot = protected_counts(text), protected_counts(new_text)
    if before_prot != after_prot:
        raise PatchRefused([f"G4: checkout links, plan ids or prices changed: {dict(before_prot - after_prot)} -> "
                            f"{dict(after_prot - before_prot)}"])
    new_files = {**files, **new_text}
    seed = (prod["id"] + json.dumps(edits, sort_keys=True)).encode()
    new_manifest, new_files, renames = rename_changed_assets(manifest, files, new_files, seed)
    final_text = _text_files(new_files)
    if protected_counts(final_text) != before_prot:
        raise PatchRefused(["G4: renaming assets changed checkout links, plan ids or prices"])
    vis_page = guardrails.visible_text(html)
    if any(PurePosixPath(old).name in vis_page for old in renames):
        raise PatchRefused(["an asset file name appears as visible page text; not renaming it"])
    stray = [n for n, d in final_text.items() for old in renames if PurePosixPath(old).name.encode() in d]
    if stray:
        raise PatchRefused([f"renamed asset still referenced in {sorted(set(stray))[:3]}"])
    new_archive = write_archive(new_manifest, new_files)
    read_archive(new_archive)  # round-trip check

    source, source_report = None, []
    if prod.get("source_url"):
        st, _, src = client.fetch(prod["source_url"])
        if st == 200:
            vis = _norm(guardrails.visible_text(html))
            counts = [vis.count(_norm(e["find"])) for e in edits]
            patched, source_report = patch_source(src, edits, counts)
            source = patched or src
            source_synced = patched is not None
        else:
            source_synced = False
    else:
        source_synced = False

    changed = sorted(n for n in new_files if new_files[n] != files.get(n))
    return {"app": app, "before_build": prod, "archive": new_archive, "source": source,
            "diff": served_diff(text, final_text, renames),
            "source_synced": source_synced, "source_report": source_report, "renames": renames,
            "changed_files": changed, "edit_report": report, "warnings": result["warnings"],
            "protected": before_prot, "checksum": sha256(new_archive)}


def ship_fix(app_id: str, edits, *, catalog: dict | None, page_html: str | None = None, promote: bool = False,
             dry_run: bool = True, label: str = "", client: WhopSite | None = None,
             log_path: Path | str | None = None, verify_timeout: float = 180.0) -> dict:
    """Ship a guardrail-checked text fix to a whop.site app. Dry run by default; a draft build unless
    ``promote=True``. Raises PatchRefused / GuardError without writing anything when a check fails."""
    client = client or WhopSite()
    log_path = Path(log_path) if log_path else LOG_PATH
    plan = plan_fix(client, app_id, edits, catalog=catalog, page_html=page_html)
    before_id = plan["before_build"]["id"]
    out = {"app_id": app_id, "company_id": client.owner_of_app(plan["app"]), "label": label, "edits": edits,
           "before_build_id": before_id, "changed_files": plan["changed_files"], "renames": plan["renames"],
           "source_synced": plan["source_synced"], "source_report": plan["source_report"],
           "warnings": plan["warnings"], "checksum": plan["checksum"], "dry_run": dry_run, "promote": promote}
    if dry_run:
        return {**out, "status": "dry_run", "diff": plan["diff"]}

    def verify(html: str, served: str | None, build_id: str) -> list[str]:
        return verify_live(html, edits, plan["protected"], served_build=served, expect_build=build_id)

    res = ship_plan(client, plan, out, verify, promote=promote, log_path=log_path, verify_timeout=verify_timeout)
    return {**res, "diff": plan["diff"]}  # the diff goes to the caller (the owner's patch), not into the log


def ship_plan(client: WhopSite, plan: dict, out: dict, verify, *, promote: bool, log_path: Path,
              verify_timeout: float = 180.0) -> dict:
    """The write half shared by every kind of ship (text fixes, agent-ready files): log, upload a draft, and
    with ``promote`` promote, verify with ``verify(html, served_build, new_build_id) -> problems`` and roll
    back automatically when verification fails or promotion breaks."""
    app_id = plan["app"]["id"]
    before_id = plan["before_build"]["id"]
    log = _read_log(log_path)
    act = _active(log, app_id)
    if act and act.get("after_build_id") != before_id:
        raise GuardError(f"the site changed since ship {act.get('label')!r} (live {before_id}, shipped "
                         f"{act.get('after_build_id')}); roll back or resolve by hand first")
    entry = {**out, "status": "uploading", "created_at": _now(), "after_build_id": None,
             "promoted_at": None, "rolled_back_at": None}
    log.append(entry)
    _write_log(log_path, log)  # record before any write, so a crash can still be rolled back

    build = client.create_build(app_id, plan["archive"], source=plan["source"], slug=app_id)
    entry.update(after_build_id=build["id"], status="draft", build_status=build.get("status"))
    _write_log(log_path, log)
    if not promote:
        return entry
    return _promote_logged(client, plan["app"], entry, log, log_path, build["id"], before_id, verify,
                           verify_timeout=verify_timeout)


def _promote_logged(client: WhopSite, app: dict, entry: dict, log: list[dict], log_path: Path, target_id: str,
                    before_id: str, verify, *, verify_timeout: float = 180.0) -> dict:
    """Promote ``target_id`` (an entry already in the log), wait for it, verify the live page with
    ``verify(html, served_build, target_id) -> problems``, and promote ``before_id`` back automatically when
    promotion breaks or verification fails. Shared by ship (draft + promote), accept and revert."""
    app_id = app["id"]
    build = {"id": target_id}
    live_now = client.production_build(app_id)
    if (live_now or {}).get("id") != before_id:
        entry.update(status="draft_not_promoted", note=f"production moved to {(live_now or {}).get('id')}")
        _write_log(log_path, log)
        raise GuardError(f"production changed to {(live_now or {}).get('id')} since planning (was {before_id}); "
                         "not promoting over someone else's build")
    entry.update(status="promoting", promote_requested_at=_now())
    _write_log(log_path, log)
    t0 = time.monotonic()
    try:
        code, _ = client.promote(app_id, build["id"])
        live_build = client.wait_production(app_id, build["id"])
    except Exception as exc:  # the build may have gone live anyway (202): put the old one back if so
        entry.update(status="promoting", error=str(exc)[:300])
        _write_log(log_path, log)
        try:
            cur = (client.production_build(app_id) or {}).get("id")
        except Exception:  # cannot tell: roll back anyway (rollback is a no-op promote if already back)
            cur = None
        if cur != before_id:
            rollback(app_id, client=client, log_path=log_path, reason=f"promote failed: {exc}"[:200])
        else:
            entry.update(status="promote_failed", rolled_back_at=_now(), note="the old build stayed live")
            _write_log(log_path, log)
        raise
    entry.update(promoted_at=_now(), promote_http=code, promote_seconds=round(time.monotonic() - t0, 1),
                 build_status=live_build.get("status"), status="promoted")
    _write_log(log_path, log)

    problems: list[str] = []
    deadline = time.monotonic() + verify_timeout
    while True:
        try:
            html, served = _live_page(client, app)
            problems = verify(html, served, build["id"])
        except WhopSiteError as e:
            problems = [str(e)]
        if not problems or time.monotonic() >= deadline:
            break
        client.sleep(5)
    entry["verify"] = problems
    if problems:
        _write_log(log_path, log)
        rb = rollback(app_id, client=client, log_path=log_path, reason="verify failed")
        return {**_read_log(log_path)[-1], "rollback": rb, "status": "rolled_back_verify_failed"}
    entry.update(status="live", verified_at=_now())
    _write_log(log_path, log)
    return entry


def rollback(app_id: str, build_id: str | None = None, *, client: WhopSite | None = None,
             log_path: Path | str | None = None, dry_run: bool = False, reason: str = "") -> dict:
    """Promote the build that was live before the latest active ship on this app (or ``build_id``, which must be
    a web build of the app). Refuses when the live build is not the one that ship put there, unless a build
    id is given explicitly."""
    client = client or WhopSite()
    log_path = Path(log_path) if log_path else LOG_PATH
    log = _read_log(log_path)
    entry = _active(log, app_id)
    target = build_id or (entry or {}).get("before_build_id")
    if not target:
        return {"rolled_back": None, "reason": "no active ship on this app"}
    client.build_of_app(app_id, target)  # allowlist + the build belongs to the app
    live = (client.production_build(app_id) or {}).get("id")
    if build_id is None and entry and live not in (entry.get("after_build_id"), target):
        raise GuardError(f"live build {live} is not the one ship {entry.get('label')!r} put there "
                         f"({entry.get('after_build_id')}); pass build_id to roll back anyway")
    if dry_run:
        return {"would_promote": target, "live": live}
    t0 = time.monotonic()
    code, status = None, None
    if live != target:  # already production (an interrupted promote that never took, or a retry)
        code, _ = client.promote(app_id, target)
        status = client.wait_production(app_id, target).get("status")
    served = wait_served(client, client.allowed_app(app_id), target)
    rec = {"rolled_back_to": target, "http": code, "seconds": round(time.monotonic() - t0, 1),
           "build_status": status, "served": served, "reason": reason}
    if entry:
        if served["ok"]:
            entry.update(rolled_back_at=_now(), rollback=rec, status="rolled_back")
        else:
            entry.update(rollback=rec, status="rollback_edge_unverified")
        _write_log(log_path, log)
    if not served["ok"]:
        raise WhopSiteError(0, f"{target} is production but the edge still serves {served['served']}; "
                               "run rollback() again")
    return {"rolled_back": target, **rec}


# ---------------------------------------------------------------------------
# The owner's actions: accept a draft, version history, revert to a build
# ---------------------------------------------------------------------------

def _build_protected(client: WhopSite, build: dict) -> Counter:
    """Checkout links, plan ids and prices in a build's served text files (checksum-checked download)."""
    if not build.get("file_url"):
        raise WhopSiteError(0, f"build {build.get('id')} has no downloadable archive")
    status, _, archive = client.fetch(build["file_url"])
    if status != 200:
        raise WhopSiteError(status, f"downloading build {build.get('id')} returned {status}")
    if build.get("checksum") and sha256(archive) != build["checksum"]:
        raise WhopSiteError(0, f"build {build.get('id')} archive does not match Whop's checksum")
    return protected_counts(_text_files(read_archive(archive)[1]))


def _draft_entry(log: list[dict], app_id: str, build_id: str) -> dict | None:
    """The log entry that uploaded ``build_id`` as a draft text fix of ``app_id`` (never promoted by that ship)."""
    for e in reversed(log):
        if (e.get("app_id") == app_id and e.get("after_build_id") == build_id and e.get("status") == "draft"
                and e.get("kind") in (None, "text_fix") and e.get("edits")):
            return e
    return None


def accept_draft(app_id: str, build_id: str, *, client: WhopSite | None = None,
                 log_path: Path | str | None = None, label: str = "", verify_timeout: float = 180.0) -> dict:
    """The store owner's Accept: promote the exact DRAFT build an earlier ship uploaded (it never re-patches),
    verify every replacement is live and every checkout link is still there, and put the previous build back
    automatically if not. Refuses a build this tool did not upload as a draft, and refuses when the live site
    is no longer the build the draft was made from (make a new draft then). Logged before it is sent."""
    client = client or WhopSite()
    log_path = Path(log_path) if log_path else LOG_PATH
    app = client.allowed_app(app_id)
    log = _read_log(log_path)
    draft = _draft_entry(log, app_id, build_id)
    if draft is None:
        raise GuardError(f"refusing: {build_id} is not a draft text fix shipped to {app_id} (see {log_path.name})")
    build = client.build_of_app(app_id, build_id)
    if build.get("status") not in ("draft", "approved"):
        raise GuardError(f"refusing: build {build_id} is {build.get('status')!r}")
    prod = client.production_build(app_id) or {}
    if prod.get("id") != draft["before_build_id"]:
        raise GuardError(f"refusing: the live site is {prod.get('id')}, not {draft['before_build_id']} that this "
                         "draft was made from; make a new draft")
    act = _active(log, app_id)
    if act and act.get("after_build_id") != prod.get("id"):
        raise GuardError(f"the site changed since {act.get('label')!r} (live {prod.get('id')}, shipped "
                         f"{act.get('after_build_id')}); roll back or resolve by hand first")
    protected = _build_protected(client, prod)
    edits = draft["edits"]
    entry = {"kind": "accept", "app_id": app_id, "company_id": client.owner_of_app(app),
             "label": label or f"accept {draft.get('label') or build_id}", "edits": edits,
             "draft_created_at": draft.get("created_at"), "before_build_id": prod["id"], "after_build_id": build_id,
             "status": "accepting", "created_at": _now(), "promoted_at": None, "rolled_back_at": None}
    log.append(entry)
    _write_log(log_path, log)

    def verify(html: str, served: str | None, bid: str) -> list[str]:
        return verify_live(html, edits, protected, served_build=served, expect_build=bid)

    return _promote_logged(client, app, entry, log, log_path, build_id, prod["id"], verify,
                           verify_timeout=verify_timeout)


def history(app_id: str, *, client: WhopSite | None = None, log_path: Path | str | None = None) -> dict:
    """The site's version history: Whop's web builds of the app (newest first) joined with the ships log.
    Each row: build id, created, status, live now, whether Legible made it and which fixes it holds, when our
    log last saw it go live, and whether ``revert_to`` can restore it."""
    client = client or WhopSite()
    log_path = Path(log_path) if log_path else LOG_PATH
    app = client.allowed_app(app_id)
    log = [e for e in _read_log(log_path) if e.get("app_id") == app_id]
    rows = []
    for b in client.list_builds(app_id):
        bid = b.get("id")
        made = next((e for e in log if e.get("after_build_id") == bid
                     and e.get("kind") not in ("accept", "revert")), None)
        live_at = [e["promoted_at"] for e in log if e.get("after_build_id") == bid and e.get("promoted_at")]
        kind = ((made or {}).get("kind") or "text_fix") if made else None
        if not made:
            summary = "not from Legible"
        elif kind == "agent_ready":
            summary = "agent-ready files and footer link"
        else:
            summary = "; ".join(f"{e.get('find', '')[:60]!r} -> {e.get('replace', '')[:80]!r}"
                                for e in made.get("edits") or [])
        fixes = [{"find": e.get("find"), "replace": e.get("replace")} for e in (made or {}).get("edits") or []]
        rows.append({"build_id": bid, "created_at": b.get("created_at"), "status": b.get("status"),
                     "is_live": bool(b.get("is_production")), "from_legible": bool(made), "kind": kind,
                     "label": (made or {}).get("label"), "summary": summary, "fixes": fixes,
                     "last_live_at": max(live_at) if live_at else None,
                     "can_revert": b.get("status") == "approved" and not b.get("is_production")})
    live = next((r["build_id"] for r in rows if r["is_live"]), None)
    return {"app_id": app_id, "base_url": app.get("base_url"), "live_build_id": live, "builds": rows}


def revert_to(app_id: str, build_id: str, *, client: WhopSite | None = None, log_path: Path | str | None = None,
              reason: str = "", verify_timeout: float = 180.0) -> dict:
    """Restore an earlier build of the same app: only a build Whop lists under this (owner's) app and has
    approved, i.e. one that has been live (never a draft, a rejected or a still-processing build). Logged
    before it is sent; verified by Whop's edge naming it with the build's checkout links on the page; the
    previous build is put back automatically if that fails."""
    client = client or WhopSite()
    log_path = Path(log_path) if log_path else LOG_PATH
    app = client.allowed_app(app_id)
    build = client.build_of_app(app_id, build_id)
    if build.get("status") != "approved":
        raise GuardError(f"refusing: build {build_id} is {build.get('status')!r}; only an approved build that "
                         "has been live can be restored")
    prod = client.production_build(app_id) or {}
    if not prod.get("id"):
        raise WhopSiteError(0, f"{app_id} has no production build")
    if prod["id"] == build_id:
        return {"status": "already_live", "app_id": app_id, "after_build_id": build_id}
    protected = _build_protected(client, client.get_build(build_id))
    log = _read_log(log_path)
    entry = {"kind": "revert", "app_id": app_id, "company_id": client.owner_of_app(app),
             "label": f"revert to {build_id}", "reason": reason, "edits": [], "before_build_id": prod["id"],
             "after_build_id": build_id, "status": "reverting", "created_at": _now(), "promoted_at": None,
             "rolled_back_at": None}
    log.append(entry)
    _write_log(log_path, log)

    def verify(html: str, served: str | None, bid: str) -> list[str]:
        if served != bid:  # a revert has no new text to look for: Whop's edge must name the build
            return [f"live page is served by {served or 'an unnamed build'}, not {bid}"]
        return verify_live(html, [], protected, served_build=served, expect_build=bid)

    return _promote_logged(client, app, entry, log, log_path, build_id, prod["id"], verify,
                           verify_timeout=verify_timeout)
