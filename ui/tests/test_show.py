"""The brain page carries no store data of its own: it is served next to the web app's report files and reads them."""

import json
import sys
from pathlib import Path

UI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI.parent))
from ui import show  # noqa: E402


def test_assemble_puts_the_page_next_to_every_store_report(tmp_path):
    out = show.assemble(tmp_path)
    stores = json.loads((out / "data" / "index.json").read_text())["stores"]

    assert stores and all((out / "data" / st["slug"] / "report.json").is_file() for st in stores)
    assert (out / "index.html").read_text() == (UI / "show.html").read_text()
    for st in stores:  # every image a report names is published with it, for the before/after views
        im = json.loads((out / "data" / st["slug"] / "report.json").read_text()).get("images") or {}
        assert all((out / "data" / st["slug"] / im[k]).is_file() for k in ("screenshot", "gaze") if k in im)
    assert not (out / "data" / "try.json").exists()  # no scan service named: the page shows no scan button


def test_scan_button_is_on_only_while_a_scan_service_is_named(tmp_path):
    show.assemble(tmp_path, scan_api="https://x--legible-try-web.modal.run/")
    assert json.loads((tmp_path / "data" / "try.json").read_text()) == {"api": "https://x--legible-try-web.modal.run"}
    show.assemble(tmp_path)
    assert not (tmp_path / "data" / "try.json").exists()


def test_nothing_about_a_store_is_written_into_the_page():
    page = (UI / "show.html").read_text()
    index = json.loads((show._DATA / "index.json").read_text())

    assert "__DATA__" not in page and "fetch('data/'" in page
    for st in index["stores"]:
        assert st["slug"] not in page and st["name"] not in page and st["host"] not in page
