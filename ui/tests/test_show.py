"""The brain page is built from the same inputs as the Streamlit report, and page text cannot break out of it."""

import json
import sys
from pathlib import Path

UI = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UI.parent))
from ui import report_lib as rl  # noqa: E402
from ui import show  # noqa: E402


def _data(page: str) -> dict:
    return json.loads(page.split("const D = ", 1)[1].split(";  // filled in", 1)[0])


def test_fixture_builds_a_complete_page():
    p = rl.load_page(UI / "fixtures" / "glowup")
    page = show.build_html(p)
    d = _data(page)

    assert "__DATA__" not in page and page.count("</script>") == 1
    assert d["url"] == p.url and d["series"] == rl.tribe_series(p.human)
    assert [f["title"] for f in d["fixes"]] == [s["title"] for s in rl.sorted_suggestions(p.suggestions)]
    assert len(page) < 400_000  # no pictures of the page are packed in any more


def test_story_describes_the_predicted_series_and_the_observed_runs():
    p = rl.load_page(UI / "fixtures" / "glowup")
    high, low, runs = show.build_data(p)["story"]
    series = rl.tribe_series(p.human)
    top = max((v, name) for name in series if name != "seconds" for v in series[name])[1]

    assert high["lit"] == {top: 1} and "predicted highest 5 seconds" in high["text"] and "“top”" in high["text"]
    assert list(low["lit"].values()) == [-1] and "predicted lowest 17 seconds" in low["text"]
    assert runs["kind"].startswith("Observed") and runs["text"] == "8 of 8 AI shopper runs succeeded, in a median of 4.5 turns."


def test_no_brain_steps_unless_tribe_was_real_and_text_stays_text(tmp_path):
    human = {"meta": {"url": "https://x.whop.site/</script><b>", "tribe_real": False},
             "brain": {"timeseries": {"timestamps": [5, 6], "attention": [0.1, 0.2]}}}
    (tmp_path / "scan_result.json").write_text(json.dumps(human))
    page = show.build_html(rl.load_page(tmp_path))
    d = _data(page)

    assert d["series"] is None and d["story"] == []
    assert page.count("</script>") == 1 and d["url"].endswith("</script><b>")
