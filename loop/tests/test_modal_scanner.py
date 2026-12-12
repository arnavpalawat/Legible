"""loop.modal_scanner with a fake Modal call (no network, no GPU)."""

from __future__ import annotations

import hashlib
import json
import struct
import sys
import types

import pytest

from loop import __main__ as cli
from loop import budget as B
from loop import human_guard as H
from loop import modal_scanner as MS
from loop.orchestrator import Loop, Config

URL = "https://designforge-pro.whop.site/"
DESC = "The full asset library with a commercial-use license, month to month."
INDEX = (f"<html><body><section><h1>DesignForge</h1></section><section><p>{DESC}</p>"
         "<a href='https://whop.com/designforge-pro-2627/pro-monthly-f7'>Choose plan</a></section></body></html>")
BUNDLE = f'const d={{desc:"{DESC}"}};'
PAGE = {"index.html": INDEX.encode(), "assets/index.js": BUNDLE.encode()}
FIX = [{"find": DESC, "replace": DESC + " Includes 3 team seats.", "count": 2}]
TS = {k: [0.1, 0.2, 0.3] for k in ("attention", "engagement", "reward", "decision", "timestamps")}


def png(h: int, w: int = 1280) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">II", w, h) + b"\x08\x02\0\0\0"


def page_text(files: dict) -> str:
    return files["index.html"].decode()


def fake_scan(text: str, key_mean=0.30, cta=0.10, tribe_real=True, brain="real_model") -> dict:
    """What human/modal_scan.py writes, for a 3-section page: 0 hero, 1 pricing (parent), 2 plan card."""
    win = lambda m, c: {w: {"mean": m, "cta_mean": c} for w in ("1s", "3s", "7s")}  # noqa: E731
    return {
        "meta": {"url": "http://127.0.0.1:4242/", "tribe_real": tribe_real,
                 "data_quality": {"gaze": "real_model", "brain": brain, "scroll": "real_model"}},
        "capture": {
            "sections": [{"idx": 0, "bbox": {"x": 0, "y": 0, "w": 1280, "h": 500}},
                         {"idx": 1, "bbox": {"x": 0, "y": 500, "w": 1280, "h": 800}},
                         {"idx": 2, "bbox": {"x": 64, "y": 600, "w": 270, "h": 420}}],
            "elements": [{"tag": "a", "text": "Choose plan", "section_idx": 1,
                          "href": "https://whop.com/designforge-pro-2627/pro-monthly-f7"}]},
        "gaze": {"sections": [{"section_idx": i, "windows": win(key_mean if i == 2 else 0.2, cta if i == 1 else 0.0)}
                              for i in range(3)]},
        "brain": {"section_means": {str(i): {"attention": 0.5} for i in range(3)}, "timeseries": TS},
        "scores": {"per_section": [{"section_idx": i, "gaze_score": 60} for i in range(3)]},
    }


class FakeRemote:
    """Stands in for loop.modal_scan_app.scan_copy: checks what it was sent, returns a container-shaped result."""

    def __init__(self, **scan_kw):
        self.calls: list[dict] = []
        self.scan_kw = scan_kw
        self.fail: str | None = None
        self.raise_exc: BaseException | None = None
        self.wrong_copy = False
        self.block_page_height = 1600

    def __call__(self, site_files, index_sha256, real_tribe, timeout_s):
        self.calls.append({"files": dict(site_files), "sha": index_sha256, "real_tribe": real_tribe,
                           "timeout_s": timeout_s})
        if self.raise_exc:
            raise self.raise_exc
        if self.fail:
            return {"error": self.fail}
        assert hashlib.sha256(site_files["index.html"]).hexdigest() == index_sha256
        text = page_text(site_files)
        p = text.split("<p>")[1].split("</p>")[0]
        scan = fake_scan(text, **self.scan_kw)
        blocks = [{"tag": "h1", "text": "DesignForge", "bbox": {"x": 400, "y": 100, "w": 400, "h": 60}},
                  {"tag": "p", "text": p, "bbox": {"x": 80, "y": 700, "w": 240, "h": 60}},
                  {"tag": "p", "text": "Footer text here", "bbox": {"x": 0, "y": 5000, "w": 100, "h": 20}}]
        served = "0" * 64 if self.wrong_copy else index_sha256
        return {"files": {"scan_result.json": json.dumps(scan).encode(), "log.txt": b"ok", "screenshot.png": png(1600)},
                "text_blocks": blocks, "text_blocks_page_height": self.block_page_height,
                "served_url": "http://127.0.0.1:4242/", "served_index_sha256": served, "seconds": 200.0}


def scanner(tmp_path, remote=None, page=None, **kw):
    remote = remote or FakeRemote()
    calls = []

    def pages(url):
        calls.append(url)
        return dict(page or PAGE)

    s = MS.ModalScanner(tmp_path / "cache", page_files=pages, remote=remote, log=lambda m: None, **kw)
    return s, remote, calls


def test_original_and_edited_copies_are_what_gets_served(tmp_path):
    s, remote, pages = scanner(tmp_path)
    before, after = s.scan(URL, []), s.scan(URL, FIX)
    assert before and after
    assert remote.calls[0]["files"] == PAGE  # edits=[] is the copy as fetched
    edited = remote.calls[1]["files"]
    assert b"Includes 3 team seats." in edited["index.html"] and b"Includes 3 team seats." in edited["assets/index.js"]
    assert remote.calls[0]["real_tribe"] is True and remote.calls[0]["timeout_s"] == MS.DEFAULT_TIMEOUT_S
    assert pages == [URL]  # the page is copied once; both scans are built from that one copy
    assert s.gpu_calls == 2
    # text blocks land in the smallest section holding them: the plan card, not the pricing parent
    blk = [b for b in after["capture"]["text_blocks"] if "team seats" in b["text"]]
    assert blk[0]["section_idx"] == 2
    assert [b["section_idx"] for b in after["capture"]["text_blocks"]][-1] is None  # outside every section
    stamp = after["meta"]["loop_scanner"]
    assert stamp["store_url"] == URL and stamp["edits_sha256"] != before["meta"]["loop_scanner"]["edits_sha256"]


def test_guardrail_gives_a_verdict_not_unchecked(tmp_path):
    s, _, _ = scanner(tmp_path)
    r = H.check(s.scan(URL, []), s.scan(URL, FIX), FIX)
    assert r["status"] == "pass", r
    assert r["sections"] == {"key": [2], "buy": [1]}
    assert r["layers_used"] == {"gaze": True, "brain": True}


def test_guardrail_violation_when_key_gaze_drops(tmp_path):
    base, _, _ = scanner(tmp_path)
    before = base.scan(URL, [])
    s, _, _ = scanner(tmp_path / "b", remote=FakeRemote(key_mean=0.1))
    r = H.check(before, s.scan(URL, FIX), FIX)
    assert r["status"] == "violation" and "key information" in r["violations"][0]


def test_original_is_cached_and_edits_never_hit_its_entry(tmp_path):
    s, remote, _ = scanner(tmp_path)
    a = s.scan(URL, [])
    s.scan(URL, FIX)
    again = s.scan(URL, [])
    assert len(remote.calls) == 2 and s.gpu_calls == 2  # the original came from the cache the second time
    assert again == a and s.records[-1]["cached"] is True
    # a new scanner (e.g. --resume) reuses the disk cache for both
    s2, remote2, _ = scanner(tmp_path)
    assert s2.scan(URL, []) == a and s2.scan(URL, FIX)["meta"]["loop_scanner"]["edits_sha256"] == \
        MS.edits_sha256(FIX)
    assert remote2.calls == [] and s2.gpu_calls == 0
    # different edits are a different entry, and so is edit order
    other = [{"find": DESC, "replace": DESC + " Monthly asset updates.", "count": 2}]
    s2.scan(URL, other)
    assert len(remote2.calls) == 1
    keys = {r["key"] for r in s.records} | {r["key"] for r in s2.records}
    assert len(keys) == 3


def test_returned_scan_is_a_copy(tmp_path):
    s, _, _ = scanner(tmp_path)
    a = s.scan(URL, [])
    a["gaze"]["sections"][2]["windows"]["3s"]["mean"] = -99
    assert s.scan(URL, [])["gaze"]["sections"][2]["windows"]["3s"]["mean"] == 0.30


def test_changed_live_page_is_a_new_key(tmp_path):
    s, remote, _ = scanner(tmp_path)
    s.scan(URL, [])
    page2 = {**PAGE, "index.html": PAGE["index.html"].replace(b"DesignForge", b"DesignForge Pro")}
    s2, remote2, _ = scanner(tmp_path, page=page2)
    s2.scan(URL, [])
    assert len(remote2.calls) == 1  # stale original not reused


@pytest.mark.parametrize("mode", ["error", "raise", "timeout", "none", "synthetic", "wrong_copy", "no_series"])
def test_failed_or_unreal_scans_are_none_and_not_cached(tmp_path, mode):
    remote = FakeRemote(**({"tribe_real": False, "brain": "synthetic_calibrated"} if mode == "synthetic" else {}))
    if mode == "error":
        remote.fail = "Traceback: capture failed"
    elif mode == "raise":
        remote.raise_exc = RuntimeError("modal down")
    elif mode == "timeout":
        remote.raise_exc = TimeoutError()
    elif mode == "wrong_copy":
        remote.wrong_copy = True
    s, _, _ = scanner(tmp_path, remote=remote)
    if mode == "none":
        s.remote = lambda *a: None
    if mode == "no_series":
        orig = remote.__call__

        def no_series(*a):
            out = orig(*a)
            sc = json.loads(out["files"]["scan_result.json"])
            sc["brain"]["timeseries"] = {}
            out["files"]["scan_result.json"] = json.dumps(sc).encode()
            return out
        s.remote = no_series
    assert s.scan(URL, []) is None
    assert s.gpu_calls == 1 and s.records[-1]["ok"] is False and s.records[-1]["why"]
    assert not any((tmp_path / "cache").glob("*/cache.json"))
    # and the guardrail can only say unchecked
    assert H.check(None, None, FIX)["status"] == "unchecked"


def test_edit_that_does_not_apply_is_none_without_a_modal_call(tmp_path):
    s, remote, _ = scanner(tmp_path)
    bad = [{"find": DESC, "replace": "x", "count": 5}]
    assert s.scan(URL, bad) is None and remote.calls == [] and s.gpu_calls == 0


def test_tampered_or_mismatched_cache_entry_is_rescanned(tmp_path):
    s, remote, _ = scanner(tmp_path)
    s.scan(URL, [])
    entry = next((tmp_path / "cache").glob("*/scan_result.json"))
    sc = json.loads(entry.read_text())
    sc["gaze"]["sections"][2]["windows"]["3s"]["mean"] = 0.99
    entry.write_text(json.dumps(sc))  # hash no longer matches cache.json
    s2, remote2, _ = scanner(tmp_path)
    assert s2.scan(URL, [])["gaze"]["sections"][2]["windows"]["3s"]["mean"] == 0.30
    assert len(remote2.calls) == 1


def test_cache_entry_copied_under_another_key_is_ignored(tmp_path):
    """An edited scan's files placed in the original's cache dir (cache.json and all) must not be read back."""
    s, _, _ = scanner(tmp_path)
    s.scan(URL, [])
    s.scan(URL, FIX)
    orig_key, fix_key = s.records[0]["key"], s.records[1]["key"]
    cache = tmp_path / "cache"
    for name in ("scan_result.json", "cache.json"):
        (cache / orig_key / name).write_bytes((cache / fix_key / name).read_bytes())
    s2, remote2, _ = scanner(tmp_path)
    got = s2.scan(URL, [])
    assert len(remote2.calls) == 1 and got["meta"]["loop_scanner"]["edits_sha256"] == MS.edits_sha256([])


def test_scan_is_real_requires_real_tribe():
    ok = fake_scan("x")
    assert MS.scan_is_real(ok)[0]
    assert not MS.scan_is_real(fake_scan("x", tribe_real=False))[0]
    assert not MS.scan_is_real({**ok, "meta": {**ok["meta"], "data_quality": {"gaze": "real_model"}}})[0]
    assert not MS.scan_is_real(None)[0]


def test_modal_remote_cancels_on_timeout(monkeypatch):
    events = []

    class Call:
        def get(self, timeout):
            events.append(("get", timeout))
            raise TimeoutError()

        def cancel(self):
            events.append("cancel")

    class Run:
        def __enter__(self):
            events.append("run")

        def __exit__(self, *a):
            events.append("stop")

    fake = types.SimpleNamespace(app=types.SimpleNamespace(run=lambda: Run()),
                                 scan_copy=types.SimpleNamespace(spawn=lambda *a: Call()))
    monkeypatch.setitem(sys.modules, "loop.modal_scan_app", fake)
    import loop
    monkeypatch.setattr(loop, "modal_scan_app", fake, raising=False)
    with pytest.raises(TimeoutError):
        MS.modal_remote({}, "sha", True, 7.0)
    assert events == ["run", ("get", 7.0), "cancel", "stop"]


def test_buy_button_choose_plan_is_located():
    sc = fake_scan("x")
    assert H.buy_sections(sc) == {1}


# --- loop wiring ------------------------------------------------------------------------------------------------

def test_cli_flag_builds_modal_scanner(tmp_path):
    a = cli.parse_args(["--url", URL, "--out", str(tmp_path), "--human-scanner", "modal",
                        "--human-scan-timeout", "60"])
    s = cli.make_scanner(a)
    assert isinstance(s, MS.ModalScanner) and s.timeout_s == 60 and s.cache_dir == tmp_path / "human_scans"
    assert isinstance(cli.make_scanner(cli.parse_args(["--url", URL, "--out", str(tmp_path)])), H.NullScanner)
    with pytest.raises(SystemExit):
        cli.parse_args(["--url", URL, "--out", str(tmp_path), "--human-scan-timeout", "0"])


def test_loop_charges_started_scans_only(tmp_path):
    s, remote, _ = scanner(tmp_path)
    loop = Loop(Config(url=URL, out_dir=tmp_path), engine=None, critic=None, scanner=s,
                budget=B.Budget(usd_limit=100.0))
    r1 = loop._human_check(FIX)
    assert r1["status"] == "pass" and loop.budget.used["scans"] == 2
    loop.baseline_scan = None  # e.g. a resumed run: the original comes from the cache, the edit is a new scan
    loop._human_check([{"find": DESC, "replace": DESC + " Monthly asset updates.", "count": 2}])
    assert loop.budget.used["scans"] == 3 and len(remote.calls) == 3
    remote.fail = "boom"  # a failed scan still used Modal: charged, and the check is unchecked
    r3 = loop._human_check([{"find": DESC, "replace": DESC + " Figma files.", "count": 2}])
    assert r3["status"] == "unchecked" and loop.budget.used["scans"] == 4


def test_text_blocks_from_a_different_layout_are_dropped(tmp_path):
    """The text blocks come from a second load; if its page height differs from the captured screenshot, the
    blocks are not used, so the edit is not located and the guardrail cannot pass."""
    remote = FakeRemote()
    s, _, _ = scanner(tmp_path, remote=remote)
    before = s.scan(URL, [])
    remote.block_page_height = 1700
    after = s.scan(URL, FIX)
    assert after["capture"]["text_blocks"] == [] and after["meta"]["loop_scanner"]["text_blocks"] is False
    assert H.check(before, after, FIX)["status"] == "unchecked"
    assert MS.blocks_match_capture({"text_blocks": [], "text_blocks_page_height": 1600,
                                    "files": {"screenshot.png": png(1605)}})[0]
    assert not MS.blocks_match_capture({"text_blocks": [], "text_blocks_page_height": 1600, "files": {}})[0]


def test_pipeline_code_change_is_a_new_key(tmp_path):
    s, remote, _ = scanner(tmp_path)
    s.scan(URL, [])
    s2, remote2, _ = scanner(tmp_path)
    s2._pipeline = "different-human-pipeline"
    s2.scan(URL, [])
    assert len(remote2.calls) == 1
    assert len(MS.pipeline_sha256()) == 64


def test_concurrent_scans_are_serialised(monkeypatch):
    """One Modal App can run once at a time per process (parallel app.run() failed in the first real e2e)."""
    import threading
    import time as _t
    active, peak = [0], [0]

    class Run:
        def __enter__(self):
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            _t.sleep(0.05)

        def __exit__(self, *a):
            active[0] -= 1

    class Call:
        def get(self, timeout):
            return {}

    fake = types.SimpleNamespace(app=types.SimpleNamespace(run=lambda: Run()),
                                 scan_copy=types.SimpleNamespace(spawn=lambda *a: Call()))
    monkeypatch.setitem(sys.modules, "loop.modal_scan_app", fake)
    import loop
    monkeypatch.setattr(loop, "modal_scan_app", fake, raising=False)
    ts = [threading.Thread(target=MS.modal_remote, args=({}, "sha", True, 1.0)) for _ in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert peak[0] == 1
