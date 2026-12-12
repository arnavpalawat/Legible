"""The animated report is built from the same inputs as the Streamlit one, and page text cannot break out of it."""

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
    assert d["url"] == p.url and d["shot"].startswith("data:image/jpeg")
    assert d["summary"] == rl.agent_summary(p.agent)
    assert len(d["runs"]) == len(p.agent["runs"]) and len(d["fixes"]) == len(rl.sorted_suggestions(p.suggestions))
    assert {c["tone"] for c in d["clicks"]} <= {"ok", "bad", "mixed"}
    assert "not measurements of real visitors" in d["note"]
    assert len(d["onscreen"]) == len(d["series"]["seconds"]) and d["onscreen"][0] == "top"  # the brain view's "on screen" line


def test_brain_series_only_when_tribe_was_real_and_text_stays_text(tmp_path):
    human = {"meta": {"url": "https://x.whop.site/</script><b>", "tribe_real": False},
             "brain": {"timeseries": {"timestamps": [5, 6], "attention": [0.1, 0.2]}}}
    (tmp_path / "scan_result.json").write_text(json.dumps(human))
    page = show.build_html(rl.load_page(tmp_path))
    d = _data(page)

    assert d["series"] is None and d["onscreen"] is None and "Nothing from the TRIBE brain model is shown" in d["note"]
    assert page.count("</script>") == 1 and d["url"].endswith("</script><b>")
