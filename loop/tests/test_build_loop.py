"""web/build_loop.py: a loop OUT dir -> the website's replay file."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from loop import budget as B
from loop import events as EV
from loop import fakes
from loop.orchestrator import Config, Loop

URL = "https://demo-studio.whop.site/"
_spec = importlib.util.spec_from_file_location("build_loop", Path(__file__).resolve().parents[2] / "web" / "build_loop.py")
build_loop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_loop)


def run(out: Path, dry: bool = True, ship: bool = True) -> None:
    Loop(Config(url=URL, out_dir=out, dry_run=dry, ship=ship), fakes.FakeEngine(out), fakes.FakeCritic(),
         fakes.FakeScanner(), B.Budget(usd_limit=50.0)).run()


def test_build_dry_run_replay(tmp_path):
    out, dest = tmp_path / "out", tmp_path / "site"
    run(out)
    path = build_loop.build(out, "dry-demo", dest=dest)
    r = json.loads(path.read_text())
    assert r["schema"] == build_loop.SCHEMA and r["simulated"] is True and r["complete"] is True
    assert r["label"] == "Dry run with simulated data"
    assert r["events"] == build_loop.sanitize(EV.read(out / EV.FILENAME))
    text = path.read_text()
    assert str(tmp_path) not in text  # no local paths on the website
    assert "never shown" not in text and '"prompt"' not in text
    pre = next(e for e in r["events"] if e["type"] == "prereg")["payload"]
    assert pre["evidence_dir"] == "demo-seats" and len(pre["sha256"]) == 64
    idx = json.loads((dest / "index.json").read_text())
    assert idx["replays"][0]["name"] == "dry-demo" and idx["replays"][0]["simulated"] is True


def test_latest_run_only_and_real_runs_listed_first(tmp_path):
    out, dest = tmp_path / "out", tmp_path / "site"
    run(out)
    first = len(EV.read(out / EV.FILENAME))
    run(out, ship=False)  # a second fresh run appends to the same events.jsonl
    r = json.loads(build_loop.build(out, "again", dest=dest).read_text())
    assert len(r["events"]) == len(EV.read(out / EV.FILENAME)) - first
    assert not any(e["type"] == "ship.start" for e in r["events"])

    real = tmp_path / "real"
    run(real, dry=False)
    r2 = json.loads(build_loop.build(real, "real-run", title="A real run", dest=dest).read_text())
    assert r2["simulated"] is False and r2["label"] == "AI-shopper benchmark runs" and r2["title"] == "A real run"
    assert [x["name"] for x in json.loads((dest / "index.json").read_text())["replays"]] == ["real-run", "again"]


def test_screenshot_is_copied_and_paths_reduced(tmp_path):
    out, dest = tmp_path / "out", tmp_path / "site"
    out.mkdir()
    (out / "shot.png").write_bytes(b"\x89PNG fake")
    log = EV.EventLog(out)
    log.emit("loop.start", {"url": URL, "dry_run": False})
    log.emit("fix.proposed", {"where": {"screenshot": str(out / "shot.png"), "bbox": [1, 2, 3, 4]},
                              "patch": [], "prompt": "do not leak"})
    log.emit("prereg", {"path": "/Users/someone/x/prereg/t.json", "note": "/private/tmp/abc/def"})
    r = json.loads(build_loop.build(out, "shot", dest=dest).read_text())
    fix = r["events"][1]["payload"]
    assert fix["where"]["asset"] == "shot/shot.png" and fix["where"]["screenshot"] == "shot.png"
    assert (dest / "shot" / "shot.png").read_bytes() == b"\x89PNG fake"
    assert "prompt" not in fix and r["complete"] is False
    assert r["events"][2]["payload"] == {"path": "t.json", "note": "def"}


def test_bad_inputs(tmp_path):
    with pytest.raises(ValueError):
        build_loop.build(tmp_path, "Bad Name", dest=tmp_path / "site")
    with pytest.raises(ValueError):
        build_loop.build(tmp_path, "empty", dest=tmp_path / "site")
    assert build_loop.main([str(tmp_path), "--name", "empty", "--dest", str(tmp_path / "site")]) == 2


def test_sanitize_strips_any_absolute_path_but_not_page_text():
    s = build_loop.sanitize
    assert s("/opt/run/out/shot.png") == "shot.png"
    assert s("/etc/passwd") == "passwd"
    assert s("C:\\Users\\k\\out\\shot.png") == "shot.png"
    assert s("\\\\host\\share\\x.png") == "x.png"
    assert s("could not read /Users/k/out/events.jsonl, skipped") == "could not read events.jsonl, skipped"
    assert s("/ month Join Team For small studios. $199 / year") == "/ month Join Team For small studios. $199 / year"
    assert s("$24 / month") == "$24 / month"


def test_only_images_inside_out_dir_are_copied(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    png = out / "shot.png"
    png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 16)
    secret = tmp_path / ".env.local"
    secret.write_text("KEY=x")
    fake_png = out / "fake.png"
    fake_png.write_text("KEY=x")
    assert build_loop._screenshot(out, str(png)) == png.resolve()
    assert build_loop._screenshot(out, "shot.png") == png.resolve()
    assert build_loop._screenshot(out, str(secret)) is None
    assert build_loop._screenshot(out, "../.env.local") is None
    assert build_loop._screenshot(out, str(fake_png)) is None
