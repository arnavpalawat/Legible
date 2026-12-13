"""The try-it door: which addresses may be scanned, what stage a scan is in, and what a finished scan gives the page."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("modal")
from modal.call_graph import InputStatus  # noqa: E402

from human import modal_web as mw  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[2] / "ui" / "fixtures" / "glowup" / "scan_result.json"


@pytest.mark.parametrize("typed, scanned", [
    ("https://GlowUp-Fitness.whop.site/", "https://glowup-fitness.whop.site/"),
    ("glowup-fitness.whop.site", "https://glowup-fitness.whop.site/"),
    ("https://glowup-fitness.whop.site/plans?x=1", "https://glowup-fitness.whop.site/"),
    ("whop.com/tpnetrading/", "https://whop.com/tpnetrading/"),
    ("https://www.whop.com/tpnetrading", "https://whop.com/tpnetrading/"),
])
def test_whop_stores_are_rebuilt_from_their_parts(typed, scanned):
    assert mw.store_url(typed) == scanned


@pytest.mark.parametrize("typed", [
    "", "https://example.com/", "https://whop.com/", "https://evil.com/x.whop.site", "https://x.whop.site.evil.com/",
    "https://x.whop.site@evil.com/", "http://169.254.169.254/", "https://a.b.whop.site/", "file:///etc/passwd",
    "https://whop.site/", "https://x.whop.site:8080/",
])
def test_everything_else_is_refused(typed):
    assert mw.store_url(typed) is None


def test_stage_follows_the_brain_model_call():
    kid = lambda status: SimpleNamespace(function_name="tribe_predict", status=status)  # noqa: E731
    root = lambda *kids: [SimpleNamespace(children=list(kids))]  # noqa: E731
    assert mw.stage(root()) == "capture"
    assert mw.stage(root(kid(InputStatus.PENDING))) == "brain"
    assert mw.stage(root(kid(InputStatus.SUCCESS))) == "finish"


def test_a_finished_scan_gives_the_series_only_when_the_brain_model_was_real():
    human = json.loads(FIXTURE.read_text())
    got = mw.shape({"scan_result.json": json.dumps(human).encode()}, "https://whop.com/tpnetrading/")
    assert got["host"] == "whop.com/tpnetrading" and len(got["tribe"]["regions"]) == 4
    assert all(len(r["values"]) == len(got["tribe"]["seconds"]) for r in got["tribe"]["regions"])

    human["meta"]["tribe_real"] = False
    assert mw.shape({"scan_result.json": json.dumps(human).encode()}, "https://x.whop.site/")["tribe"] is None
    assert mw.shape({"log.txt": b"Traceback"}, "https://x.whop.site/") is None


def test_a_finished_scan_returns_the_page_and_its_gaze_overlay_only_when_it_has_both():
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (2560, 400), "white").save(buf, "PNG")
    files = {"scan_result.json": FIXTURE.read_bytes(), "screenshot.png": buf.getvalue()}
    assert mw.shape(files, "https://x.whop.site/")["images"] is None

    got = mw.shape(files | {"fullpage_overlay_3s.png": buf.getvalue()}, "https://x.whop.site/")["images"]
    assert set(got) == {"before", "after"} and got["before"].startswith("data:image/jpeg;base64,")


def test_spend_counts_finished_scans_and_the_one_still_running():
    day = [{"started": 0, "finished": 600}, {"started": 1000}]  # ten minutes done, five minutes into the next
    assert mw.spent(day, now=1300) == pytest.approx(15 * mw.USD_PER_MINUTE)
    assert mw.DAILY_USD / mw.USD_PER_MINUTE < mw.DAILY_CAP * 50  # the budget, not the count, stops a day of worst-case (50 min) scans

