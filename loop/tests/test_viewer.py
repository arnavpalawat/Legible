"""The live viewer's /events feed: a new session resets the page, otherwise only newer events are sent."""
import threading
import urllib.error
import urllib.request

import pytest

from loop import events as EV
from loop.viewer import feed, make_server


def test_feed_reset_then_incremental(tmp_path):
    log = EV.EventLog(tmp_path)
    log.emit("loop.start", {"url": "https://x.test/"})
    log.emit("tasks", {"tasks": []})

    first = feed(tmp_path, session=-1, after=-1)
    assert first["reset"] is True
    assert [e["type"] for e in first["events"]] == ["loop.start", "tasks"]

    session, last = first["session"], first["events"][-1]["seq"]
    assert feed(tmp_path, session, last)["events"] == []

    log.emit("screen.start", {"n": 20})
    more = feed(tmp_path, session, last)
    assert more["reset"] is False
    assert [e["type"] for e in more["events"]] == ["screen.start"]


def test_feed_new_session_resets(tmp_path):
    log = EV.EventLog(tmp_path)
    log.emit("loop.start", {})
    old = feed(tmp_path, -1, -1)
    log.emit("loop.stop", {})
    log.emit("loop.start", {})
    new = feed(tmp_path, old["session"], old["events"][-1]["seq"])
    assert new["reset"] is True
    assert [e["type"] for e in new["events"]] == ["loop.start"]


def test_feed_missing_file(tmp_path):
    out = feed(tmp_path, -1, -1)
    assert out["events"] == [] and out["session"] == -1 and out["reset"] is False


def test_emit_never_raises_on_bad_payload(tmp_path):
    log = EV.EventLog(tmp_path)
    cyclic = {}
    cyclic["self"] = cyclic
    assert log.emit("check", {"x": cyclic}) is None


def test_fallback_index_must_stay_inside_dist(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("SECRET")
    (dist / "index.html").symlink_to(outside)
    srv = make_server(tmp_path, 0, dist=dist)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        for route in ("/", "/loop"):
            with pytest.raises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(f"http://127.0.0.1:{port}{route}")
            assert e.value.code == 404
    finally:
        srv.shutdown()
        srv.server_close()
