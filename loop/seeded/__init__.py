"""Seeded copies of real store pages: a static mirror of the live page with disclosed, truthful problems planted
into the COPY (never the live store), so the loop has something real to fix. See loop/seeded/desktangle.json.

A seeded store has its own URL, ``seeded_url`` (http://127.0.0.1:<port>/), which is where the copy is served
inside the Modal browser container for the screen. ``bench.static_site.mirror(seeded_url)`` returns the seeded
files, so every step that copies "the page" (the fix writer's page text, the confirm's arms, the human scanner,
the guardrails) works on A, not on the live page.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
SPECS = {"desktangle-seeded": HERE / "desktangle.json"}


@lru_cache(maxsize=None)
def spec(store_id: str) -> dict:
    return json.loads(SPECS[store_id].read_text())


def _norm(url: str) -> str:
    u = urlsplit(url)
    return f"{u.scheme}://{u.netloc}/".lower()


def lookup(url: str) -> dict | None:
    """The seeded spec whose seeded_url is *url* (path ignored), else None."""
    if not url:
        return None
    for sid in SPECS:
        s = spec(sid)
        if _norm(s["seeded_url"]) == _norm(url):
            return s
    return None


def is_seeded(url: str) -> bool:
    return lookup(url) is not None


def files(url: str) -> dict[str, bytes]:
    """A's files ({relative path: bytes}) for a seeded URL."""
    from loop.seeded import desktangle  # noqa: PLC0415 (one store so far)

    s = lookup(url)
    if s is None:
        raise KeyError(f"{url!r} is not a seeded store URL")
    return desktangle.seeded_files(s)


def site_files(url: str) -> dict[str, bytes]:
    """A served at the root of its port inside the browser container: {'<port>/<path>': bytes}
    (the shape bench.browser_modal.serve takes)."""
    port = urlsplit(url).port
    if not port:
        raise ValueError(f"seeded URL {url!r} has no port")
    return {f"{port}/{k}": v for k, v in files(url).items()}
