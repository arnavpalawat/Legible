"""Smoke tests: run the whole Streamlit page headless on the glowup fixture and on a folder with every input."""

import json
import shutil
import sys
from pathlib import Path

import pytest
from PIL import Image

st_testing = pytest.importorskip("streamlit.testing.v1")

UI = Path(__file__).resolve().parents[1]
FIX = UI / "fixtures" / "glowup"


def _run(monkeypatch, folder: Path):
    monkeypatch.setattr(sys, "argv", ["report.py", "--dir", str(folder)])
    at = st_testing.AppTest.from_file(str(UI / "report.py"), default_timeout=30).run()
    assert not at.exception, at.exception
    return at


def _text(at) -> str:
    return "\n".join([m.value for m in at.markdown] + [c.value for c in at.caption]
                     + [h.value for h in at.header] + [h.value for h in at.subheader])


def test_glowup_fixture_renders(monkeypatch):
    at = _run(monkeypatch, FIX)
    assert [h.value for h in at.header] == ["Agent runs", "Fixes", "Make your store agent-ready"]
    assert at.metric[1].value == "8/8 runs succeeded"
    assert "no scan yet" in at.metric[0].value
    assert any("legibleperi.netlify.app/mcp/glowup-fitness.whop.site" in c.value for c in at.code)
    assert "SAMPLE" not in _text(at)


def test_all_inputs_render(monkeypatch, tmp_path):
    for f in ("agent_scan_result.json", "screenshot.png", "suggestions.sample.json"):
        shutil.copy2(FIX / f, tmp_path / f)
    agent = json.loads((FIX / "agent_scan_result.json").read_text())
    agent["brain"] = {"model": "Qwen2.5-32B", "choice": "A", "runner_up": "B", "elements": [
        {"ref": "el:3", "bbox": {"x": 145, "y": 1746, "w": 442, "h": 56}, "delta_margin": {"blank": 0.8},
         "signal": True, "own_label": False}]}
    (tmp_path / "agent_scan_result.json").write_text(json.dumps(agent))
    (tmp_path / "scan_result.json").write_text(json.dumps({
        "meta": {"url": "https://glowup-fitness.whop.site/"},
        "capture": {"sections": [{"idx": 0, "name": "hero", "bbox": {"x": 0, "y": 0, "w": 1280, "h": 600}}]},
        "scores": {"human_score": 72.4, "per_section": [{"section_idx": 0, "is_weak": True}]}}))
    Image.new("RGB", (64, 100)).save(tmp_path / "fullpage_overlay_0-2s.png")
    at = _run(monkeypatch, tmp_path)  # no suggestions.json: the sample is used, and labelled
    assert at.metric[0].value == "72/100"
    text = _text(at)
    assert "Open model's choice: A" in text and "SAMPLE" in text
    assert any("SAMPLE DATA" in w.value for w in at.warning)
    assert "Predicted: " in text and "Observed in 10 runs: " in text and "Tested by editing the page: " in text
    assert "mind reading" not in text.lower()
