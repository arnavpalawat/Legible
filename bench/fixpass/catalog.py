"""Store catalogs for the fix pass (docs/fix-pass.md, step 1).

A catalog is the store's own data, read from the public Whop API (no key: the
same reads mcp/src/whop.ts makes) or, when that is all there is, from the plan
cards on the page (``source: "page_cards"``). Tasks, their answers and the
fix checks ("no new facts") all read from this one JSON shape:

    {"store": "designforge-pro",            # the <slug>.whop.site subdomain, or our own store's key
     "source": "whop_api" | "page_cards" | "page_bundle",
     "company_id": "biz_...", "company_route": "designforge-pro-2627",
     "site_url": "https://designforge-pro.whop.site/",   # where the browser shopper starts
     "fetched_at": "2026-12-12T20:00:00Z",
     "products": [{"id", "title", "route", "headline", "description"}],
     "plans": [{"plan_id", "product_id", "product_title", "plan_title", "description",
                "price": 199.0, "currency": "usd",
                "billing": "renewal" | "one_time", "billing_period_days": 365 | 30 | None,
                "trial_days": 0, "visibility": "visible",
                "checkout_url": "https://whop.com/checkout/plan_...",
                "product_url": "https://whop.com/<company_route>/<product_route>"}]}

Cart stores (CART_STORES: physical goods with an on-page cart and no Whop checkout) are read from the
page's own JS bundle (``source: "page_bundle"``, ``kind: "cart"``): each pack is a "plan" with
``billing: "one_time"``, ``unit``/``units`` (e.g. 12 clips), ``includes``, and the catalog gains ``options``
(colors) and ``addons`` (cart extras such as tie straps). Those are graded by cart contents (runner.py).

stdlib only. Read-only: nothing here writes to Whop.
"""

from __future__ import annotations

import json
import re
import ssl
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

try:
    import certifi
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL_CTX = ssl.create_default_context()

API = "https://api.whop.com/api/v1"
API_VERSION = "2026-12-09-3"  # same pin as mcp/src/whop.ts
CATALOG_DIR = Path(__file__).resolve().parent / "catalogs"

# The four test stores (bench/tasks/whop_checkout_v2.json): whop.site slug -> whop company route.
TEST_STORES = {
    "glowup-fitness": "glowup-fitness-319b",
    "codementor-elite": "codementor-elite",
    "cryptovault-signals": "cryptovault-signals-99f7",
    "designforge-pro": "designforge-pro-2627",
}

# Physical-goods stores with an on-page cart (orders unavailable): whop.site slug -> page URL. Read-only.
CART_STORES = {
    "desktangle-supply": "https://desktangle-supply.whop.site/",
}

_WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
             "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}


def _get(path: str, query: dict | None = None, api_key: str | None = None) -> dict:
    q = "?" + "&".join(f"{k}={v}" for k, v in (query or {}).items()) if query else ""
    req = urllib.request.Request(API + path + q, headers={"Api-Version-Date": API_VERSION,
                                                          "User-Agent": "WhopBench fixpass catalog"})
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=30, context=_SSL_CTX) as r:
        return json.loads(r.read())


def _price(v: dict) -> float:
    if v.get("billing_type") == "one_time":
        return float(v.get("initial_price") or 0.0)
    return float(v.get("renewal_price") or 0.0)


def from_whop(store: str, company_route: str, site_url: str = "", api_key: str | None = None,
              include_hidden: bool = False) -> dict:
    """Catalog from the Whop API (public reads; a key only widens what Whop returns)."""
    company = _get(f"/companies/{company_route}", api_key=api_key)
    prods = _get("/products", {"account_id": company["id"], "first": 100}, api_key)["data"]
    products, plans = [], []
    for p in prods:
        if p.get("visibility") not in (None, "visible") and not include_hidden:
            continue
        products.append({k: p.get(k) or "" for k in ("id", "title", "route", "headline", "description")})
        for v in _get("/variants", {"product_ids": p["id"], "first": 100}, api_key)["data"]:
            if v.get("visibility") not in (None, "visible") and not include_hidden:
                continue
            plans.append({
                "plan_id": v["id"], "product_id": p["id"], "product_title": p["title"],
                "plan_title": v.get("title") or "", "description": v.get("description") or "",
                "price": _price(v), "currency": v.get("currency") or "usd",
                "billing": v.get("billing_type") or "", "billing_period_days": v.get("billing_period"),
                "trial_days": int(v.get("trial_period_days") or 0), "visibility": v.get("visibility") or "",
                "checkout_url": v.get("purchase_url") or f"https://whop.com/checkout/{v['id']}",
                "product_url": f"https://whop.com/{company_route}/{p['route']}",
            })
    return {
        "store": store, "source": "whop_api", "company_id": company["id"], "company_route": company_route,
        "site_url": site_url or f"https://{store}.whop.site/",
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "products": products, "plans": plans,
    }


# ---------------------------------------------------------------------------
# Facts derived from catalog text, in code (tasks and checks use these)
# ---------------------------------------------------------------------------

_JS_OBJ = re.compile(r"\{name:`(?P<name>[^`]+)`,price:(?P<price>[\d.]+),(?P<unit>[a-z]+):(?P<units>\d+),"
                     r"img:`[^`]*`,blurb:`(?P<blurb>[^`]*)`,inc:\[(?P<inc>[^\]]*)\],spec:`(?P<spec>[^`]*)`\}")
_JS_OPTS = re.compile(r"\b[a-z]=\[((?:`[A-Z][a-z]+`,?)+)\]")
_JS_ADDON = re.compile(r"` Add (?P<title>[^`+]+?) \+`,[a-z]\((?P<price>[\d.]+)\)")


def from_cart_page(store: str, site_url: str, files: dict[str, str] | None = None) -> dict:
    """Catalog of a cart store from the pack data in its own JS bundle (the page renders from that array).
    *files* ({path: text}) skips the network (tests)."""
    if files is None:
        from bench import static_site  # noqa: PLC0415
        files = {k: v.decode("utf-8", "replace") for k, v in static_site.mirror(site_url).items()
                 if Path(k).suffix in (".js", ".html")}
    packs, colors, addons = [], [], []
    for _, text in sorted(files.items()):
        first = _JS_OBJ.search(text)
        packs += [m.groupdict() for m in _JS_OBJ.finditer(text)]
        if first and not colors:
            m = _JS_OPTS.search(text, first.start())
            colors = re.findall(r"`([^`]+)`", m.group(1)) if m else []
        addons += [{"title": m["title"].strip(), "price": float(m["price"])} for m in _JS_ADDON.finditer(text)]
    if not packs:
        raise ValueError(f"{site_url}: no pack data found in the page bundle")
    title = re.search(r"<title>([^<|]*)", files.get("index.html", ""))
    product = {"id": f"{store}:packs", "title": title.group(1).strip() if title else store, "route": "",
               "headline": "", "description": ""}
    plans = []
    for pk in packs:
        inc = re.findall(r"`([^`]+)`", pk["inc"])
        plans.append({"plan_id": f"pack:{pk['name']}", "product_id": product["id"],
                      "product_title": product["title"], "plan_title": pk["name"],
                      "description": " ".join([pk["blurb"], pk["spec"] + "."] + [i + "." for i in inc]),
                      "includes": inc, "spec": pk["spec"], "price": float(pk["price"]), "currency": "usd",
                      "billing": "one_time", "billing_period_days": None, "trial_days": 0, "visibility": "visible",
                      "unit": pk["unit"], "units": int(pk["units"]), "checkout_url": "", "product_url": site_url})
    return {"store": store, "source": "page_bundle", "kind": "cart", "company_id": "", "company_route": "",
            "site_url": site_url, "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "products": [product], "plans": plans, "options": {"color": colors, "quantity": [1, 20]},
            "addons": addons}


def plan_text(cat: dict, plan: dict) -> str:
    """Everything the catalog says about a plan: product title/headline/description + plan title/description."""
    prod = next((p for p in cat["products"] if p["id"] == plan["product_id"]), {})
    return " ".join(x for x in (prod.get("title"), prod.get("headline"), prod.get("description"),
                                plan.get("plan_title"), plan.get("description")) if x)


def features(cat: dict, plan: dict) -> list[str]:
    """The plan's feature sentences, lower-cased ('full design asset library', ...)."""
    prod = next((p for p in cat["products"] if p["id"] == plan["product_id"]), {})
    text = " ".join(x for x in (prod.get("description"), plan.get("description")) if x)
    return [s.strip().lower() for s in re.split(r"[.\n]+", text) if s.strip()]


def seats(cat: dict, plan: dict) -> int | None:
    """Team seats the catalog states for a plan: 'Includes 10 team seats' -> 10, 'No team seats' -> 0,
    'One individual seat' -> 0 team seats. None if the catalog does not say."""
    t = plan_text(cat, plan).lower()
    m = re.search(r"(\d+|" + "|".join(_WORD_NUM) + r")\s+team seats?", t)
    if m and not re.search(r"no team seats?", t):
        g = m.group(1)
        return int(g) if g.isdigit() else _WORD_NUM[g]
    if re.search(r"no team seats?", t) or re.search(r"(one|1) individual seat", t):
        return 0
    return None


def period_months(plan: dict) -> int | None:
    """Billing period in months: 30 days -> 1, 365 -> 12; None for one-time / free."""
    d = plan.get("billing_period_days")
    if plan.get("billing") != "renewal" or not d:
        return None
    return max(1, round(d / 30.4))


def cost_for_months(plan: dict, months: int) -> float:
    """What it costs to have the plan for *months* months, paying as billed (no proration):
    ceil(months / period) payments; a one-time plan is paid once."""
    pm = period_months(plan)
    if pm is None:
        return round(plan["price"], 2)
    return round(-(-months // pm) * plan["price"], 2)


def upfront(plan: dict) -> float:
    """The first payment (no trials in these catalogs; a trial would make it 0)."""
    return 0.0 if plan.get("trial_days") else round(plan["price"], 2)


def numbers(cat: dict) -> set[str]:
    """Every number the catalog states (prices, seat counts, periods), normalised ('199', '24', '9.99', '3')."""
    out: set[str] = set()
    texts = [plan_text(cat, pl) for pl in cat["plans"]] + [p.get("headline", "") for p in cat["products"]]
    for t in texts:
        for n in re.findall(r"\d+(?:\.\d+)?", t.replace(",", "")):
            out.add(_norm_num(n))
        for w, n in _WORD_NUM.items():
            if re.search(rf"\b{w}\b", t.lower()):
                out.add(str(n))
    for pl in cat["plans"]:
        out.add(_norm_num(f"{pl['price']:.2f}"))
        pm = period_months(pl)
        if pm:
            out.add(str(pm))
        if pl.get("trial_days"):
            out.add(str(pl["trial_days"]))
    return out


def _norm_num(n: str) -> str:
    f = float(n)
    return str(int(f)) if f == int(f) else f"{f:.2f}".rstrip("0").rstrip(".")


def save(cat: dict, out_dir: Path = CATALOG_DIR) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / f"{cat['store']}.json"
    p.write_text(json.dumps(cat, indent=1) + "\n")
    return p


def load(store: str, out_dir: Path = CATALOG_DIR) -> dict:
    return json.loads((out_dir / f"{store}.json").read_text())


def main() -> int:
    for store, route in TEST_STORES.items():
        p = save(from_whop(store, route))
        print(p)
    for store, url in CART_STORES.items():
        print(save(from_cart_page(store, url)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
