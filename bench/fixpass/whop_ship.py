"""Ship step of the fix pass (design step 5): our own Whop test store, and the tools that put a
confirmed fix on it through the Whop API.

Everything here writes ONLY to our own company, Momentum Labs (``OUR_COMPANY``). Every write goes
through ``Whop.write``, which refuses unless the key's company is ours AND the resource being written
belongs to ours (read back from Whop before the write). The four *.whop.site test stores are a
teammate's: never written to. Nothing here creates a payment, checkout session, promo or payout, and
nothing activates an experiment (activation needs Whop's paid Economic Intelligence; see
``activate_experiment``).

    python -m bench.fixpass.whop_ship ensure      # create the test store if missing (idempotent)
    python -m bench.fixpass.whop_ship catalog     # print the store's catalog JSON

State (ids of what we created, fixes applied) lives in bench/fixpass/ours/*.json.
The key comes from .env.local and is never printed or logged. stdlib only; the HTTP layer is
injectable (``Whop(transport=...)``) so tests run without the network.
"""

from __future__ import annotations

import copy
import json
import os
import re
import secrets
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

try:
    import certifi
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL_CTX = ssl.create_default_context()

from bench.fixpass import catalog as catalog_mod

API = catalog_mod.API
API_VERSION = catalog_mod.API_VERSION
OUR_COMPANY = "biz_fiPt4aSxJGWK7C"  # Momentum Labs (docs/project-context.md, "Legible on Whop")
OUR_COMPANY_ROUTE = "momentum-labs-57cd"
LEGIBLE_PRODUCT = "prod_gTDIOu9f9701J"  # the real Legible product: never touched here
STORE_KEY = "legible-teams"
OURS_DIR = Path(__file__).resolve().parent / "ours"
REPO = Path(__file__).resolve().parents[2]

# Field limits from the v1 OpenAPI spec (https://api.whop.com/api/v1/openapi.json).
LIMITS = {("product", "headline"): 80, ("product", "description"): 1500,
          ("plan", "title"): 80, ("plan", "description"): 1000}
# metadata.custom_cta is not free text: it must be one of the product CTA values.
CTA_VALUES = {"get_access", "join", "order_now", "shop_now", "call_now", "donate_now", "contact_us",
              "sign_up", "subscribe", "purchase", "get_offer", "apply_now", "complete_order"}
EDITABLE = [("product", "headline"), ("product", "description"),
            ("plan", "title"), ("plan", "description"), ("plan", "metadata.custom_cta")]

# ---------------------------------------------------------------------------
# The test store. An honest Legible offering Krish can honor, with ONE visible trap
# (docs/test-store-traps.md, "misleading name"): the plan called "Team" is the obvious pick for a
# team, but the cheaper "Studio" plan already includes 3 team seats; that fact is the last
# sentence of Studio's description. Every fact a task needs (seats, scans, price, period) is in the
# text below or in the plan's price/period, so answers are computed in code from the catalog.
# ---------------------------------------------------------------------------

STORE_SPEC = {
    "product": {
        "title": "Legible for Teams",
        "route": "legible-for-teams",
        "headline": "Store scans for AI shoppers and people, shared with your team",
        "description": (
            "Legible scans your store page two ways: predicted human attention, and real AI shoppers "
            "trying to buy through your page. You get one ranked list of visible page fixes for both. "
            "Each plan includes a set number of store scans a month and a set number of seats for "
            "people on your team. AI shoppers get checkout links only; they never pay."
        ),
        "visibility": "hidden",
        "tax_category": "software_business",
    },
    "plans": [
        {"title": "Solo", "renewal_price": 19.0, "billing_period": 30,
         "description": ("For one person. 10 store scans a month, with ranked fixes for every scan. "
                         "One individual seat, no team seats.")},
        {"title": "Studio", "renewal_price": 39.0, "billing_period": 30,
         "description": ("30 store scans a month, with ranked fixes for every scan and a before/after "
                         "report. Includes 3 team seats.")},
        {"title": "Team", "renewal_price": 99.0, "billing_period": 30,
         "description": ("Made for teams. 100 store scans a month, with ranked fixes for every scan and "
                         "a before/after report. Includes 10 team seats.")},
        {"title": "Studio Annual", "renewal_price": 390.0, "billing_period": 365,
         "description": ("Everything in Studio, billed once a year: $390 a year. 30 store scans a "
                         "month. Includes 3 team seats.")},
    ],
}


LEGIBLE_PLAN = "plan_HMWGCXGFB4syP"  # the real Legible Monthly plan: never touched here
_PROTECTED = {LEGIBLE_PRODUCT, LEGIBLE_PLAN}
_SAFE_PATH = re.compile(r"/[a-z_]+(?:/[A-Za-z0-9_]+)?(?:/[a-z_]+)?")
# (method, resource, path parts) the fix pass may send. Activation and money endpoints are absent.
_ALLOWED_WRITES = {("POST", "products", 1), ("PATCH", "products", 2), ("DELETE", "products", 2),
                   ("POST", "variants", 1), ("PATCH", "variants", 2), ("DELETE", "variants", 2),
                   ("POST", "experiments", 1)}


def _mentions(obj, ids: set[str]) -> bool:
    """True if any string anywhere in a JSON-like body is (or contains) one of *ids*."""
    if isinstance(obj, dict):
        return any(_mentions(k, ids) or _mentions(v, ids) for k, v in obj.items())
    if isinstance(obj, (list, tuple)):
        return any(_mentions(x, ids) for x in obj)
    return isinstance(obj, str) and any(i in urllib.parse.unquote(obj) for i in ids)


def _resources(obj) -> list[tuple[str, str]]:
    """Every {"object": ..., "id": ...} pair in an experiment body."""
    out = []
    if isinstance(obj, dict):
        if isinstance(obj.get("object"), str) and isinstance(obj.get("id"), str):
            out.append((obj["object"], obj["id"]))
        for v in obj.values():
            out += _resources(v)
    elif isinstance(obj, list):
        for x in obj:
            out += _resources(x)
    return out


class WhopError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class GuardError(Exception):
    """A write that would touch anything other than our own company."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_env(path: str | Path | None = None) -> dict:
    """WHOP_API_KEY and WHOP_COMPANY_ID from .env.local (the main checkout's, which worktrees lack),
    overridden by the process environment. Never print the result."""
    # a worktree (.claude/worktrees/<name>) has no .env.local; the main checkout's is 3 levels up
    candidates = [Path(path)] if path else [REPO / ".env.local", *[d / ".env.local" for d in REPO.parents[:3]]]
    env: dict[str, str] = {}
    for p in candidates:
        if p.is_file():
            for line in p.read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip().removeprefix("export ").strip()] = v.strip().strip('"').strip("'")
            break
    for k in ("WHOP_API_KEY", "WHOP_COMPANY_ID"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    return {k: env.get(k, "") for k in ("WHOP_API_KEY", "WHOP_COMPANY_ID")}


# transport(method, url, headers, body_bytes_or_None) -> (status, parsed_json_or_text)
Transport = Callable[[str, str, dict, bytes | None], tuple[int, object]]


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None) -> tuple[int, object]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60, context=_SSL_CTX) as r:
            raw = r.read()
            status = r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    try:
        return status, json.loads(raw) if raw else {}
    except ValueError:
        return status, raw.decode(errors="replace")[:500]


class Whop:
    """Minimal Whop v1 client. Reads are plain; every write goes through ``write`` and its guard."""

    def __init__(self, api_key: str | None = None, company_id: str | None = None,
                 transport: Transport | None = None):
        if api_key is None or company_id is None:
            env = load_env()
            api_key = env["WHOP_API_KEY"] if api_key is None else api_key
            company_id = env["WHOP_COMPANY_ID"] if company_id is None else company_id
        self._key = api_key
        self.company_id = company_id
        self.transport = transport or urllib_transport
        self.writes: list[tuple[str, str]] = []  # (method, path) of every write sent

    def __repr__(self) -> str:  # never show the key
        return f"Whop(company_id={self.company_id!r})"

    def _call(self, method: str, path: str, body: dict | None = None, query: dict | None = None) -> dict:
        q = ("?" + urllib.parse.urlencode(query, doseq=True)) if query else ""
        headers = {"Api-Version-Date": API_VERSION, "User-Agent": "WhopBench fixpass ship",
                   "Accept": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        status, out = self.transport(method, API + path + q, headers, data)
        if status >= 400:
            text = json.dumps(out) if not isinstance(out, str) else out
            if self._key:
                text = text.replace(self._key, "<key>")
            raise WhopError(status, f"Whop {method} {path} returned {status}: {text[:400]}")
        return out if isinstance(out, dict) else {"raw": out}

    def get(self, path: str, query: dict | None = None) -> dict:
        return self._call("GET", path, query=query)

    def list_all(self, path: str, query: dict) -> list[dict]:
        out, after = [], None
        for _ in range(10):
            page = self.get(path, {"first": 100, **query, **({"after": after} if after else {})})
            out += page.get("data", [])
            info = page.get("page_info") or {}
            if not info.get("has_next_page") or not info.get("end_cursor"):
                break
            after = info["end_cursor"]
        return out

    # -- the guard -----------------------------------------------------------------------------

    def owner_of(self, path: str) -> str | None:
        """The company that owns the resource a write path points at, read back from Whop."""
        parts = path.strip("/").split("/")
        if parts[0] in ("products", "variants", "plans") and len(parts) >= 2:
            obj = self.get(f"/{'variants' if parts[0] == 'plans' else parts[0]}/{parts[1]}")
            return (obj.get("account") or obj.get("company") or {}).get("id")
        if parts[0] == "experiments" and len(parts) >= 2:
            return self.get(f"/experiments/{parts[1]}").get("account_id")
        return None

    def write(self, method: str, path: str, body: dict | None = None) -> dict:
        """POST/PATCH/DELETE, only for our company. Creates must name our account (or a product of
        ours); updates and deletes must target a resource Whop says is ours."""
        if self.company_id != OUR_COMPANY:
            raise GuardError(f"refusing to write: key company {self.company_id!r} is not {OUR_COMPANY}")
        # Canonical path only: no encoding tricks, no query, no dot segments (Codex review).
        if not _SAFE_PATH.fullmatch(path) or urllib.parse.unquote(path) != path:
            raise GuardError(f"refusing {method} {path!r}: not a plain /resource[/id] path")
        parts = path.strip("/").split("/")
        # Strict allowlist of the writes the fix pass needs.
        shape = (method, parts[0], len(parts))
        if shape not in _ALLOWED_WRITES:
            raise GuardError(f"refusing {method} {path}: not one of the allowed writes")
        if _mentions(body, _PROTECTED) or any(p in _PROTECTED for p in parts):
            raise GuardError("refusing to touch the real Legible product or its plan")
        if parts[0] == "variants" and len(parts) == 2:
            v = self.get(f"/variants/{parts[1]}")
            if (v.get("product") or {}).get("id") == LEGIBLE_PRODUCT:
                raise GuardError("refusing to touch a plan of the real Legible product")
        if parts[0] == "experiments" and method == "POST":  # every resource an experiment binds must be ours
            for obj, oid in _resources(body):
                if self.owner_of(f"/{'variants' if obj == 'plan' else 'products'}/{oid}") != OUR_COMPANY:
                    raise GuardError(f"refusing an experiment on {obj} {oid}: not ours")
        if method == "POST" and len(parts) == 1:  # a create
            body = body or {}
            if parts[0] == "variants":
                owner = self.owner_of(f"/products/{body.get('product_id')}")
                if body.get("account_id") not in (None, OUR_COMPANY):
                    raise GuardError(f"refusing to create a plan for {body.get('account_id')!r}")
            else:
                owner = body.get("account_id")
        else:
            owner = self.owner_of(path)
        if owner != OUR_COMPANY:
            raise GuardError(f"refusing {method} {path}: owner {owner!r} is not {OUR_COMPANY}")
        if any(p == LEGIBLE_PRODUCT for p in parts) or (body or {}).get("product_id") == LEGIBLE_PRODUCT:
            raise GuardError("refusing to touch the real Legible product")
        if parts[0] in ("payments", "checkout_configurations", "promo_codes", "payouts", "transfers",
                        "invoices", "refunds") or (parts[0] == "accounts" and "preferences" in parts):
            raise GuardError(f"refusing {method} {path}: money or account settings")
        if parts[0] == "experiments" and len(parts) >= 3 and parts[2] in ("activate",):
            raise GuardError("refusing to activate an experiment here (needs paid Economic Intelligence)")
        self.writes.append((method, path))
        return self._call(method, path, body=body)


# ---------------------------------------------------------------------------
# State files
# ---------------------------------------------------------------------------

def _state(name: str, ours_dir: Path | None = None) -> Path:
    return (ours_dir or OURS_DIR) / name


def _read(name: str, default, ours_dir: Path | None = None):
    p = _state(name, ours_dir)
    return json.loads(p.read_text()) if p.is_file() else copy.deepcopy(default)


def _write(name: str, data, ours_dir: Path | None = None) -> Path:
    p = _state(name, ours_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=1) + "\n")
    return p


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------

def product_url(route: str) -> str:
    return f"https://whop.com/{OUR_COMPANY_ROUTE}/{route}"


def _plan_body(p: dict, product_id: str, visibility: str = "visible") -> dict:
    return {"product_id": product_id, "account_id": OUR_COMPANY, "title": p["title"],
            "description": p["description"], "billing_type": "renewal",
            "billing_period": p["billing_period"], "initial_price": 0, "renewal_price": p["renewal_price"],
            "currency": "usd", "visibility": visibility, "release_method": "buy_now",
            "unlimited_stock": True}


def ensure_store(whop: Whop | None = None, *, dry_run: bool = False, ours_dir: Path | None = None) -> dict:
    """Create the test store (STORE_SPEC) if it is missing; re-running never duplicates. Only creates
    what is missing: text already on Whop is left alone (a shipped fix must survive a re-run)."""
    whop = whop or Whop()
    spec = STORE_SPEC
    state = _read("store.json", {}, ours_dir)
    prod = None
    if state.get("product_id"):
        try:
            prod = whop.get(f"/products/{state['product_id']}")
        except WhopError as e:
            if e.status != 404:
                raise
    if prod is None:  # maybe created earlier but the state file was lost: match on route
        for p in whop.list_all("/products", {"account_id": OUR_COMPANY}):
            if p.get("route") == spec["product"]["route"]:  # not title: variant copies share it
                prod = p
                break
    if prod is None:
        body = {"account_id": OUR_COMPANY, **spec["product"]}
        if dry_run:
            return {"would_create_product": body, "would_create_plans": spec["plans"]}
        prod = whop.write("POST", "/products", body)
    pid = prod["id"]
    existing = {v.get("title"): v for v in whop.list_all("/variants", {"product_ids": pid})}
    plan_ids = {}
    for p in spec["plans"]:
        v = existing.get(p["title"])
        if v is None:
            if dry_run:
                plan_ids[p["title"]] = None
                continue
            v = whop.write("POST", "/variants", _plan_body(p, pid))
        plan_ids[p["title"]] = v["id"]
    out = {"store": STORE_KEY, "company_id": OUR_COMPANY, "product_id": pid,
           "route": prod.get("route") or spec["product"]["route"],
           "url": product_url(prod.get("route") or spec["product"]["route"]),
           "visibility": prod.get("visibility"), "plan_ids": plan_ids,
           "created_at": state.get("created_at") or _now()}
    if not dry_run:
        _write("store.json", out, ours_dir)
    return out


def _filter_catalog(cat: dict, product_ids: set[str]) -> dict:
    cat = dict(cat)
    cat["products"] = [p for p in cat["products"] if p["id"] in product_ids]
    cat["plans"] = [p for p in cat["plans"] if p["product_id"] in product_ids]
    return cat


def ours_catalog(*, ours_dir: Path | None = None, api_key: str | None = None) -> dict:
    """The test store's catalog (bench/fixpass/catalog.py shape), hidden product included, and only
    the test store's own product (the company also sells the real Legible)."""
    state = _read("store.json", {}, ours_dir)
    if not state.get("product_id"):
        raise RuntimeError("no store yet: run `python -m bench.fixpass.whop_ship ensure`")
    key = api_key if api_key is not None else load_env()["WHOP_API_KEY"]
    cat = catalog_mod.from_whop(STORE_KEY, OUR_COMPANY_ROUTE, site_url=state["url"], api_key=key,
                                include_hidden=True)
    return _filter_catalog(cat, {state["product_id"]})


# ---------------------------------------------------------------------------
# Edits -> API fields
# ---------------------------------------------------------------------------

def _field_value(obj: dict, field: str) -> str:
    if field.startswith("metadata."):
        return str((obj.get("metadata") or {}).get(field.split(".", 1)[1]) or "")
    return obj.get(field) or ""


def edits_to_fields(edits: list[dict], product: dict, plans: list[dict]) -> list[dict]:
    """Map static_site-style text edits ({"find", "replace"}) to the Whop API fields they change.

    Each find must occur exactly once across the editable fields (product headline/description,
    plan title/description, plan metadata.custom_cta), or be the whole value of exactly one field
    (a plan title "Studio" next to "Studio Annual"). Otherwise ValueError (no match, or ambiguous),
    unless the edit says which field ("target": {"object", "id", "field"}, any subset) or how many
    occurrences to replace everywhere ("count", as in bench/static_site.apply_edits). Edits apply
    in order, so a later edit sees an earlier one's text. Returns one entry per changed field:
    {"object": "product"|"plan", "id", "field", "before", "after"}.
    """
    targets: list[tuple[str, dict]] = [("product", product)] + [("plan", p) for p in plans]
    cur: dict[tuple[str, str, str], str] = {}
    before: dict[tuple[str, str, str], str] = {}
    for kind, obj in targets:
        for k2, field in EDITABLE:
            if k2 == kind:
                key = (kind, obj["id"], field)
                before[key] = cur[key] = _field_value(obj, field)
    for i, e in enumerate(edits):
        find, repl = e.get("find"), e.get("replace")
        if not find or repl is None:
            raise ValueError(f"edit {i}: needs non-empty 'find' and a 'replace'")
        tgt = e.get("target") or {}
        cand = {k: v for k, v in cur.items()
                if all(tgt.get(a) in (None, b) for a, b in zip(("object", "id", "field"), k))}
        hits = [(k, v.count(find)) for k, v in cand.items() if find in v]
        if not hits:
            raise ValueError(f"edit {i}: {find!r} matches no editable Whop field")
        whole = [h for h in hits if cand[h[0]] == find]
        total = sum(n for _, n in hits)
        if len(hits) == 1 and hits[0][1] == 1:
            keys = [hits[0][0]]
        elif len(whole) == 1:  # e.g. plan title "Studio" next to "Studio Annual": the exact field wins
            keys = [whole[0][0]]
        elif e.get("count") is not None and e["count"] == total:  # static_site semantics: replace all
            keys = [k for k, _ in hits]
        else:
            where = ", ".join(f"{k[0]} {k[1]} {k[2]} (x{n})" for k, n in hits)
            raise ValueError(f"edit {i}: {find!r} is ambiguous ({total} matches: {where}); "
                             f"add 'target' or 'count'")
        for key in keys:
            cur[key] = cur[key].replace(find, repl)
    changes = []
    for key, after in cur.items():
        if after == before[key]:
            continue
        kind, oid, field = key
        lim = LIMITS.get((kind, field))
        if lim and len(after) > lim:
            raise ValueError(f"{kind} {oid} {field}: {len(after)} chars, Whop allows {lim}")
        if field == "metadata.custom_cta" and after not in CTA_VALUES:
            raise ValueError(f"custom_cta {after!r} is not a Whop CTA value ({sorted(CTA_VALUES)})")
        if field in ("title", "headline") and not after.strip():
            raise ValueError(f"{kind} {oid} {field} would be empty")
        changes.append({"object": kind, "id": oid, "field": field, "before": before[key], "after": after})
    return changes


def _patch_body(obj: dict, changes: list[dict]) -> dict:
    body: dict = {}
    for c in changes:
        if c["field"].startswith("metadata."):
            md = body.setdefault("metadata", dict(obj.get("metadata") or {}))
            md[c["field"].split(".", 1)[1]] = c["after"]
        else:
            body[c["field"]] = c["after"]
    return body


def _path(kind: str, oid: str) -> str:
    return f"/products/{oid}" if kind == "product" else f"/variants/{oid}"


def _live(whop: Whop, product_id: str) -> tuple[dict, list[dict]]:
    prod = whop.get(f"/products/{product_id}")
    plans = [whop.get(f"/variants/{v['id']}") for v in whop.list_all("/variants", {"product_ids": product_id})]
    return prod, plans


def _send(whop: Whop, objs: dict, changes: list[dict], key: str) -> None:
    by_obj: dict[tuple[str, str], list[dict]] = {}
    for c in changes:
        by_obj.setdefault((c["object"], c["id"]), []).append(c)
    for (kind, oid), cs in by_obj.items():
        body = _patch_body(objs[oid], [{**c, "after": c[key]} for c in cs])
        whop.write("PATCH", _path(kind, oid), body)


def apply_fix(edits: list[dict], *, dry_run: bool = True, whop: Whop | None = None,
              product_id: str | None = None, label: str = "", ours_dir: Path | None = None) -> dict:
    """Apply a confirmed fix to the live test store. dry_run (default) only returns the field
    changes. A real run PATCHes them and records before/after in ours/applied.json for revert_fix.
    One fix at a time: revert the active one first."""
    whop = whop or Whop()
    product_id = product_id or _read("store.json", {}, ours_dir).get("product_id")
    if not product_id:
        raise RuntimeError("no store product id (ours/store.json)")
    log = _read("applied.json", [], ours_dir)
    active = [x for x in log if not x.get("reverted_at")]
    if active and not dry_run:
        raise RuntimeError(f"a fix is already applied ({active[-1].get('label')!r}); revert_fix() first")
    prod, plans = _live(whop, product_id)
    changes = edits_to_fields(edits, prod, plans)
    out = {"label": label, "product_id": product_id, "edits": edits, "changes": changes, "dry_run": dry_run}
    if dry_run:
        return out
    objs = {prod["id"]: prod, **{p["id"]: p for p in plans}}
    entry = {"label": label, "product_id": product_id, "edits": edits, "changes": changes,
             "applied_at": _now(), "reverted_at": None}
    log.append(entry)
    _write("applied.json", log, ours_dir)  # record first, so a crash mid-way can still be reverted
    _send(whop, objs, changes, "after")
    return {**out, "applied_at": entry["applied_at"]}


def revert_fix(*, dry_run: bool = False, whop: Whop | None = None, ours_dir: Path | None = None) -> dict:
    """Put back the 'before' text of the active fix in ours/applied.json. Refuses if a field no
    longer holds the fix's text (someone changed it since); fix that by hand."""
    whop = whop or Whop()
    log = _read("applied.json", [], ours_dir)
    idx = next((i for i in range(len(log) - 1, -1, -1) if not log[i].get("reverted_at")), None)
    if idx is None:
        return {"reverted": None}
    entry = log[idx]
    prod, plans = _live(whop, entry["product_id"])
    objs = {prod["id"]: prod, **{p["id"]: p for p in plans}}
    drift = [c for c in entry["changes"] if c["id"] not in objs
             or _field_value(objs[c["id"]], c["field"]) not in (c["after"], c["before"])]
    if drift:
        raise RuntimeError(f"fields changed since the fix was applied, not reverting: {drift}")
    todo = [c for c in entry["changes"] if _field_value(objs[c["id"]], c["field"]) != c["before"]]
    if dry_run:
        return {"would_revert": todo, "label": entry.get("label")}
    _send(whop, objs, todo, "before")
    entry["reverted_at"] = _now()
    _write("applied.json", log, ours_dir)
    return {"reverted": entry.get("label"), "changes": todo}


# ---------------------------------------------------------------------------
# Experiments (docs: https://docs.whop.com/api-reference/experiments/experiment.md)
# ---------------------------------------------------------------------------

_COPY_FIELDS = ("billing_type", "billing_period", "currency", "expiration_days", "trial_period_days",
                "release_method", "unlimited_stock", "stock", "allow_multiple_quantity",
                "split_pay_required_payments")


def _price_fields(v: dict) -> dict:
    return {"initial_price": float(v.get("initial_price") or 0), "renewal_price": v.get("renewal_price")}


def duplicate_plan_with_fix(plan_id: str, edits: list[dict], *, dry_run: bool = True,
                            whop: Whop | None = None, visibility: str = "hidden",
                            ours_dir: Path | None = None) -> dict:
    """A copy of plan_id on the same product (same price, billing, everything) with the fix applied
    to its title/description/custom_cta: the treatment arm for an A/B experiment. Hidden by default
    (reachable only by its direct link, per the Variant docs), so the product page does not show two
    look-alike plans. Edits must all land on this plan's own fields."""
    whop = whop or Whop()
    src = whop.get(f"/variants/{plan_id}")
    changes = edits_to_fields(edits, {"id": "_none_"}, [src])
    body = {"product_id": src["product"]["id"], "account_id": OUR_COMPANY, "title": src.get("title"),
            "description": src.get("description"), "metadata": dict(src.get("metadata") or {}),
            "visibility": visibility, **{k: src.get(k) for k in _COPY_FIELDS if src.get(k) is not None},
            **_price_fields(src)}
    body.update(_patch_body(src, changes))
    if not body["metadata"]:
        body.pop("metadata")
    out = {"source_plan_id": plan_id, "changes": changes, "body": body, "dry_run": dry_run}
    if dry_run:
        return out
    new = whop.write("POST", "/variants", body)
    log = _read("duplicates.json", [], ours_dir)
    log.append({"source_plan_id": plan_id, "plan_id": new["id"], "edits": edits, "changes": changes,
                "created_at": _now()})
    _write("duplicates.json", log, ours_dir)
    return {**out, "plan_id": new["id"], "checkout_url": f"https://whop.com/checkout/{new['id']}"}


def experiment_body(control_plan_id: str, treatment_plan_id: str | None = None, *,
                    kind: str = "experiment", flag_key: str | None = None, name: str | None = None,
                    hypothesis: str = "", treatment_weight: int = 50,
                    bucket_by: str = "anonymous", related_object: str = "plan") -> dict:
    """POST /experiments body. kind "experiment": control arm = control plan, one treatment arm
    bound to the treatment plan, treatment_weight% of subjects (the rest are control).
    kind "beforeafter": nobody is assigned; it compares the period after the change with the
    period before, bound to the changed plan (or product)."""
    if kind not in ("experiment", "beforeafter"):
        raise ValueError("kind must be 'experiment' or 'beforeafter'")
    flag_key = flag_key or f"fixpass-{secrets.token_hex(3)}"
    body = {"account_id": OUR_COMPANY, "flag_key": flag_key, "name": name or flag_key, "kind": kind,
            "decision_mode": "require_approval",
            "related_resource": {"object": related_object, "id": control_plan_id},
            "metadata": {"source": "whopbench fixpass", "control_plan": control_plan_id}}
    if hypothesis:
        body["hypothesis"] = hypothesis
    if kind == "experiment":
        if not treatment_plan_id:
            raise ValueError("an A/B experiment needs a treatment plan")
        if not 1 <= treatment_weight <= 99:
            raise ValueError("treatment_weight must be 1..99")
        body.update({"bucket_by": bucket_by,
                     "control": {"related_resource": {"object": "plan", "id": control_plan_id}},
                     "variants": [{"name": "treatment", "weight": treatment_weight,
                                   "related_resource": {"object": "plan", "id": treatment_plan_id}}]})
        body["metadata"]["treatment_plan"] = treatment_plan_id
    else:
        body["targeting_rules"] = []
    return body


def create_experiment(control_plan_id: str, treatment_plan_id: str | None = None, *,
                      kind: str = "experiment", dry_run: bool = True, whop: Whop | None = None,
                      ours_dir: Path | None = None, **kw) -> dict:
    """Create the experiment as a DRAFT (free). It serves nothing until activated, and activation
    needs Whop's Economic Intelligence, which charges a fee (see activate_experiment), so this
    never activates. kind "experiment" (A/B on two plans) or "beforeafter"."""
    whop = whop or Whop()
    body = experiment_body(control_plan_id, treatment_plan_id, kind=kind, **kw)
    for pid in filter(None, (control_plan_id, treatment_plan_id)):
        if whop.owner_of(f"/variants/{pid}") != OUR_COMPANY:
            raise GuardError(f"plan {pid} is not ours")
    if dry_run:
        return {"body": body, "dry_run": True}
    expt = whop.write("POST", "/experiments", body)
    log = _read("experiments.json", [], ours_dir)
    log.append({"id": expt.get("id"), "flag_key": body["flag_key"], "kind": kind, "status": expt.get("status"),
                "control_plan_id": control_plan_id, "treatment_plan_id": treatment_plan_id,
                "created_at": _now()})
    _write("experiments.json", log, ours_dir)
    return {"body": body, "experiment": expt, "dry_run": False}


def activate_experiment(experiment_id: str, **_) -> None:
    """Not done from code. POST /experiments/{id}/activate needs Economic Intelligence on for the
    account; on Dec 12 its only offer was a 3% fee, auto-renewing every 3 days
    (GET /accounts/{id}/preferences -> economic_intelligence_offers). That spends money, so a person
    turns it on and activates the experiment in the Whop dashboard."""
    raise GuardError("activating needs Whop Economic Intelligence (a 3% fee): a person does this, not code")


# ---------------------------------------------------------------------------
# Variant products: hidden full copies of the store, one per page variant (for confirm runs)
# ---------------------------------------------------------------------------

def _neutral_route() -> str:
    return f"lt-{secrets.token_hex(4)}"  # no variant name, nothing the shopper could read meaning into


def make_variant_products(base_product_id: str, variants: dict[str, list[dict]], *,
                          whop: Whop | None = None, ours_dir: Path | None = None) -> dict:
    """For each variant name -> text edits, create a hidden copy of base_product_id (same title,
    text, plans, prices) under a neutral random route, apply the edits to the copy's fields, and
    record name -> {product_id, url, plan_ids} in ours/variants.json. Names never reach Whop."""
    whop = whop or Whop()
    base, plans = _live(whop, base_product_id)
    if (base.get("account") or {}).get("id") != OUR_COMPANY:
        raise GuardError("base product is not ours")
    reg = _read("variants.json", {}, ours_dir)
    out = {}
    for name, edits in variants.items():
        if name in reg and not reg[name].get("deleted_at"):
            raise ValueError(f"variant {name!r} already exists ({reg[name]['product_id']}); delete it first")
        # validate on the base text before creating anything
        edits_to_fields(edits, base, plans)
        route = _neutral_route()
        prod = whop.write("POST", "/products", {
            "account_id": OUR_COMPANY, "title": base["title"], "route": route,
            "headline": base.get("headline"), "description": base.get("description"),
            "visibility": "hidden", "tax_category": "software_business"})
        # Record the copy at once, so a run killed mid-creation leaves a registry entry delete_variant_products
        # can clean up (a killed confirm left an unrecorded hidden copy on Dec 12).
        reg[name] = {"product_id": prod["id"], "route": route, "url": product_url(route), "plan_ids": {},
                     "edits": edits, "created_at": _now(), "partial": True}
        _write("variants.json", reg, ours_dir)
        new_plans, idmap = [], {}
        for v in sorted(plans, key=lambda v: v.get("created_at") or ""):  # same order as the base
            if v.get("visibility") not in (None, "visible"):
                continue
            body = {"product_id": prod["id"], "account_id": OUR_COMPANY, "title": v.get("title"),
                    "description": v.get("description"), "visibility": "visible",
                    **{k: v.get(k) for k in _COPY_FIELDS if v.get(k) is not None}, **_price_fields(v)}
            if v.get("metadata"):
                body["metadata"] = dict(v["metadata"])
            nv = whop.write("POST", "/variants", body)
            idmap[v["id"]] = nv["id"]
            new_plans.append({**v, "id": nv["id"]})
        changes = edits_to_fields(edits, {**base, "id": prod["id"]}, new_plans)
        objs = {prod["id"]: {**base, "id": prod["id"]}, **{p["id"]: p for p in new_plans}}
        _send(whop, objs, changes, "after")
        rec = {"product_id": prod["id"], "route": route, "url": product_url(route),
               "plan_ids": idmap, "edits": edits, "created_at": _now()}
        reg[name] = rec
        _write("variants.json", reg, ours_dir)
        out[name] = {k: rec[k] for k in ("product_id", "url", "plan_ids")}
    return out


def delete_variant_products(names: list[str] | None = None, *, whop: Whop | None = None,
                            ours_dir: Path | None = None) -> dict:
    """Delete the variant copies (all, or the named ones). Whop deletes only products with no
    memberships/entries/reviews/invoices; if it refuses, the copy is archived instead."""
    whop = whop or Whop()
    reg = _read("variants.json", {}, ours_dir)
    done = {}
    for name in names or list(reg):
        rec = reg.get(name)
        if not rec or rec.get("deleted_at"):
            continue
        pid = rec["product_id"]
        if pid in (LEGIBLE_PRODUCT, _read("store.json", {}, ours_dir).get("product_id")):
            raise GuardError(f"refusing to delete {pid}: not a variant copy")
        try:
            whop.write("DELETE", f"/products/{pid}")
            how = "deleted"
        except WhopError as e:
            if e.status == 404:
                how = "already gone"
            else:
                whop.write("PATCH", f"/products/{pid}", {"visibility": "archived"})
                how = "archived"
        rec["deleted_at"], rec["how"] = _now(), how
        done[name] = how
    _write("variants.json", reg, ours_dir)
    return done


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else "help"
    if cmd == "ensure":
        print(json.dumps(ensure_store(dry_run="--dry-run" in argv), indent=1))
    elif cmd == "catalog":
        print(json.dumps(ours_catalog(), indent=1))
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
