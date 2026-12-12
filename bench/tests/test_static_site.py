import pytest

from bench.static_site import apply_edits, load_site


def test_apply_edits_hits_html_and_js_and_reports_counts():
    files = {
        "index.html": b"<p>month to month.</p>",
        "assets/routes-x.js": b"summary:`month to month.`",
        "assets/logo.png": b"month to month.",  # binary files are never edited
    }
    out, report = apply_edits(files, [{"find": "month to month.", "replace": "month to month. Includes 3 team seats.",
                                       "count": 2}])
    assert out["index.html"] == b"<p>month to month. Includes 3 team seats.</p>"
    assert b"Includes 3 team seats." in out["assets/routes-x.js"]
    assert out["assets/logo.png"] == b"month to month."
    assert report[0]["replaced"] == 2 and set(report[0]["files"]) == {"index.html", "assets/routes-x.js"}


def test_apply_edits_fails_loudly_when_the_page_changed():
    with pytest.raises(ValueError):
        apply_edits({"index.html": b"<p>other</p>"}, [{"find": "month to month.", "replace": "x"}])
    with pytest.raises(ValueError):
        apply_edits({"index.html": b"a a"}, [{"find": "a", "replace": "b", "count": 1}])


def test_load_site_keys_by_port(tmp_path):
    (tmp_path / "8001" / "assets").mkdir(parents=True)
    (tmp_path / "8001" / "index.html").write_text("x")
    (tmp_path / "8001" / "assets" / "a.js").write_text("y")
    (tmp_path / "manifest.json").write_text("{}")
    assert sorted(load_site(tmp_path)) == ["8001/assets/a.js", "8001/index.html"]
