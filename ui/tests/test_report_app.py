"""Smoke tests: run the whole Streamlit page headless on the glowup fixture, on a folder with every input, and on a
real human scan folder when one is on this machine."""

import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

st_testing = pytest.importorskip("streamlit.testing.v1")

UI = Path(__file__).resolve().parents[1]
FIX = UI / "fixtures" / "glowup"
# Folder of real human scans, one subfolder per store (scan_result.json, suggestions.json, screenshot.png, overlay)
REAL_SCANS = Path(os.environ.get(
    "LEGIBLE_REAL_SCANS",
    "/Users/krishparmar/GitHub/eeg-peri/.claude/worktrees/agent-aa22f259702d97cbb/test_output/human_scans"))

sys.path.insert(0, str(UI.parent))
from ui import report_lib as rl  # noqa: E402
from ui.tests.test_report_lib import _report  # noqa: E402


def _run(monkeypatch, folder: Path):
    monkeypatch.setattr(sys, "argv", ["report.py", "--dir", str(folder)])
    at = st_testing.AppTest.from_file(str(UI / "report.py"), default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def _text(at) -> str:
    return "\n".join([m.value for m in at.markdown] + [c.value for c in at.caption] + [i.value for i in at.info]
                     + [h.value for h in at.header] + [h.value for h in at.subheader]
                     + [w.value for w in at.warning] + [str(m.value) for m in at.metric])


def _assert_honest(at):
    text = _text(at)
    assert "/100" not in text and "weak" not in text.lower() and "SAMPLE" not in text
    assert "mind reading" not in text.lower() and "flatline" not in text.lower()
    assert "Excessive Line Length" not in text
    assert not at.toggle  # no "Show sample fixes" switch
    assert len(at.metric) == 1  # AI shoppers only; no human score tile
    return text


def test_glowup_fixture_renders(monkeypatch):
    at = _run(monkeypatch, FIX)
    assert [h.value for h in at.header] == ["Agent runs", "Fixes", "Make your store agent-ready"]
    assert at.metric[0].value == "8/8 runs succeeded"
    assert any("legibleperi.netlify.app/mcp/glowup-fitness.whop.site" in c.value for c in at.code)
    text = _assert_honest(at)
    assert [i.value for i in at.info] == [rl.NO_SHARED]  # no suggestion shared by both sides on glowup yet
    # real TRIBE v2 scan (PR #23): shown only as predicted regional activity, with the thin-stimulus caveat
    assert "TRIBE brain model ran on real data from a thin input (video only" in text
    assert "A model prediction, not a brain measurement or an emotion. Input was thin: video only" in text
    assert [label for label, _ in rl.load_page(FIX).heatmaps] == ["window 3s"]  # predicted gaze is shown
    assert "Excessive Line Length" not in (FIX / "suggestions.json").read_text()


def test_all_inputs_render(monkeypatch, tmp_path):
    for f in ("agent_scan_result.json", "screenshot.png"):
        shutil.copy2(FIX / f, tmp_path / f)
    agent = json.loads((FIX / "agent_scan_result.json").read_text())
    agent["brain"] = {"model": "Qwen2.5-32B", "choice": "A", "runner_up": "B", "elements": [
        {"ref": "el:3", "bbox": {"x": 145, "y": 1746, "w": 442, "h": 56}, "delta_margin": {"blank": 0.8},
         "signal": True, "own_label": False}]}
    (tmp_path / "agent_scan_result.json").write_text(json.dumps(agent))
    (tmp_path / "scan_result.json").write_text(json.dumps({
        "meta": {"url": "https://glowup-fitness.whop.site/", "tribe_real": False},
        "capture": {"sections": [{"idx": 0, "name": "hero", "bbox": {"x": 0, "y": 0, "w": 1280, "h": 600}}]},
        "scores": {"human_score": 72.4, "per_section": [{"section_idx": 0, "is_weak": True}]}}))
    (tmp_path / "suggestions.json").write_text(json.dumps(_report()))
    Image.new("RGB", (64, 100)).save(tmp_path / "fullpage_overlay_3s.png")
    at = _run(monkeypatch, tmp_path)
    text = _assert_honest(at)
    assert "72" not in " ".join(str(m.value) for m in at.metric)
    assert "Open model's choice: A" in text
    assert [label for label, _ in rl.load_page(tmp_path).heatmaps] == ["window 3s"]
    assert "did not run on real data" in text  # TRIBE not real: said so, nothing from it shown
    assert "Predicted activity" not in text and "Mixed" in text
    assert "Predicted: " in text and "Observed in 4 runs: " in text and "Tested by editing the page: " in text
    assert not at.info  # there is a suggestion shared by both sides


def test_real_tribe_findings_are_worded_as_regions(monkeypatch, tmp_path):
    shutil.copy2(FIX / "agent_scan_result.json", tmp_path / "agent_scan_result.json")
    (tmp_path / "scan_result.json").write_text(json.dumps({"meta": {"url": "https://x.whop.site/",
                                                                     "tribe_real": True}}))
    (tmp_path / "suggestions.json").write_text(json.dumps(_report()))
    text = _assert_honest(_run(monkeypatch, tmp_path))
    assert "Predicted activity: visual cortex (V1-V4, MT) near baseline" in text
    assert "TRIBE brain model ran on real data" in text


@pytest.mark.skipif(not REAL_SCANS.is_dir(), reason="real human scans not on this machine")
@pytest.mark.parametrize("store", ["glowup-fitness.whop.site", "cryptovault-signals.whop.site"])
def test_real_human_scan_renders_honestly(monkeypatch, tmp_path, store):
    src = REAL_SCANS / store
    for f in ("scan_result.json", "suggestions.json", "screenshot.png", "fullpage_overlay_3s.png"):
        shutil.copy2(src / f, tmp_path / f)  # read-only use of the other agent's output
    at = _run(monkeypatch, tmp_path)
    text = _assert_honest(at)
    assert "Humans: predicted gaze (Foveacast) below" in text
    assert rl.load_page(tmp_path).heatmaps  # drawn with rl.GAZE_CAPTION (AppTest doesn't expose st.image)


def test_heatmap_caption_wording():
    assert rl.GAZE_CAPTION == "Predicted gaze (Foveacast), not eye-tracking"
    assert "rl.GAZE_CAPTION" in (UI / "report.py").read_text()
