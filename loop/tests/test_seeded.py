"""loop/seeded: A = a static copy of DeskTangle with disclosed, truthful planted problems (no network here)."""

from __future__ import annotations

import copy

import pytest

from bench import static_site
from loop import seeded
from loop.seeded import desktangle

URL = "http://127.0.0.1:8010/"
SPEC = seeded.spec("desktangle-seeded")

HTML = ("<a class=\"low\" href=\"#packs\">Shop kits</a><p class=\"spec\">Kraft box · 6 clips · Graphite or Sand</p>"
        "<p class=\"spec\">Kraft box · 12 clips · Graphite or Sand</p><p class=\"spec\">Kraft box · 24 clips · Graphite"
        " or Sand</p><table><tr><th>Pack</th><th>Clips</th><th>Price</th></tr><tr><td>Clip Set</td><td>6</td>"
        "<td>$14.00</td></tr><tr><td>Desk Kit</td><td>12</td><td>$24.00</td></tr><tr><td>Studio Kit</td><td>24</td>"
        "<td>$39.00</td></tr></table><details><summary>What&#x27;s included</summary><li>6 magnetic clips</li>"
        "<li>2 adhesive mounting plates</li></details><li>12 magnetic clips</li><li>24 magnetic clips</li>")
JS = ("spec:`Kraft box · 6 clips · Graphite or Sand`,spec:`Kraft box · 12 clips · Graphite or Sand`,"
      "spec:`Kraft box · 24 clips · Graphite or Sand`,(0,s.jsx)(`th`,{children:`Pack`}),(0,s.jsx)(`th`,{children:"
      "`Clips`}),(0,s.jsx)(`td`,{children:e.name}),(0,s.jsx)(`td`,{children:e.clips}),children:`Shop kits`,"
      "inc:[`6 magnetic clips`],inc:[`12 magnetic clips`],inc:[`24 magnetic clips`]")
BASE = {"index.html": HTML.encode(), "assets/routes-x.js": JS.encode(), "img/a.png": b"\x89PNG"}


def test_spec_is_disclosed_and_truthful():
    assert desktangle.check_truthful(SPEC) == []
    assert len(SPEC["planted"]) >= 3 and "copy" in SPEC["disclosure"] and "never written" in SPEC["disclosure"]
    for p in SPEC["planted"]:
        assert p["what"] and p["why_realistic"] and p["kind"] in ("hide", "remove", "reorder", "vaguen")


@pytest.mark.parametrize("replace", ["Kraft box · 6 clips · Graphite or Sand · Best value",
                                     "Kraft box · 8 clips · Graphite or Sand",
                                     "Kraft box · Graphite or Sand · only $9",
                                     "Kraft box · Graphite or Sand, selling fast"])
def test_planted_edits_may_not_add_claims(replace):
    bad = copy.deepcopy(SPEC)
    bad["planted"][0]["edits"][0]["replace"] = replace
    assert desktangle.check_truthful(bad)
    with pytest.raises(ValueError):
        desktangle.seeded_files(bad, base=BASE)


def test_seeded_copy_drops_clip_counts_and_keeps_the_rest():
    a = desktangle.seeded_files(SPEC, base=BASE)
    html, js = a["index.html"].decode(), a["assets/routes-x.js"].decode()
    assert "6 clips" not in html and "12 clips ·" not in html and "<th>Clips</th>" not in html
    assert "magnetic clips" not in html and "<li>Magnetic clips</li>" in html  # named, no longer counted
    assert "2 adhesive mounting plates" in html  # other lines untouched
    assert "e.clips" not in js and "Learn more" in html and "Shop kits" not in js
    assert "$14.00" in html and a["img/a.png"] == BASE["img/a.png"]


def test_planted_edit_counts_fail_loudly_when_the_live_page_changes():
    changed = dict(BASE, **{"index.html": HTML.replace("Shop kits", "Shop now").encode()})
    with pytest.raises(ValueError):
        desktangle.seeded_files(SPEC, base=changed)


def test_seeded_url_resolves_everywhere(monkeypatch):
    monkeypatch.setattr(static_site, "_mirror_live", lambda url: dict(BASE))
    desktangle._cache.clear()
    assert seeded.is_seeded(URL) and seeded.is_seeded("http://127.0.0.1:8010/?x=1")
    assert not seeded.is_seeded("https://desktangle-supply.whop.site/")
    a = static_site.mirror(URL)
    assert b"Learn more" in a["index.html"]
    assert set(seeded.site_files(URL)) == {f"8010/{k}" for k in a}
    from bench.fixpass import api

    cat = api.store_for_url(URL)
    assert cat["store"] == "desktangle-seeded" and cat["site_url"] == URL
    assert {p["plan_title"]: p["units"] for p in cat["plans"]} == {"Clip Set": 6, "Desk Kit": 12, "Studio Kit": 24}
    desktangle._cache.clear()


def test_seeded_tasks_name_the_store_not_the_copy():
    from bench.fixpass import catalog as C, taskgen as G

    tasks = G.generate(C.load("desktangle-seeded"))
    assert len(tasks) == 5 and all(t["url"] == URL for t in tasks)
    assert all("DeskTangle Supply" in t["prompt"] and "seeded" not in t["prompt"].lower() for t in tasks)
    live = {t["task_id"].split("/", 1)[1]: t["cart"] for t in G.generate(C.load("desktangle-supply"))}
    assert {t["task_id"].split("/", 1)[1]: t["cart"] for t in tasks} == live
