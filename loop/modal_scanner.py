"""A real human scanner for the loop's human guardrail (loop/human_guard.py): Foveacast + real TRIBE on Modal.

``ModalScanner().scan(store_url, edits)`` returns a scan_result dict, or None (the guardrail then reports
``unchecked``, never ``pass``):

1. The page is copied the way the fix pass copies it for its confirm (``loop.engine.FixPassEngine.page_files``:
   ``bench.static_site.mirror`` for *.whop.site, index.html plus every same-origin bundle). The copy is fetched
   once per scanner and every scan is built from that same copy: ``edits=[]`` serves it unedited, otherwise
   ``bench.static_site.apply_edits`` applies the edits (exact counts enforced) to a fresh dict. Before and after
   therefore differ only by the edits, and both are copies served the same way.
2. ``loop.modal_scan_app.scan_copy`` serves the copy at 127.0.0.1 inside one single-use Modal container, checks
   the served index.html hash, runs the human pipeline (human/modal_scan.py, unchanged) with real TRIBE (H100), and
   reads the copy's visible text blocks. The app is ephemeral; nothing is reachable from outside the container.
3. A result counts only if it is the requested copy (served hash = expected hash) and it is real: meta.tribe_real
   is True, data_quality gaze and brain are real_model and the TRIBE series are there (``human_guard.real_layers``).
   A failed, timed-out, synthetic-TRIBE or wrong-copy scan returns None and is never cached.
4. Real results are cached on disk by (store_url, sha256 of the copy as served, sha256 of the edits, real TRIBE,
   scanner version): the original is not rescanned each round or on --resume, a changed live page is a new key,
   and an edited copy can never be read back as the original. A cache entry is used only if its recorded key
   material and scan hash still match.

``gpu_calls`` counts Modal scans actually started (cache hits are free); the loop charges its budget by it.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from loop import human_guard
from loop.prereg import canonical, edits_sha256

SCANNER_VERSION = 1
DEFAULT_TIMEOUT_S = 25 * 60  # cold start + capture + TRIBE (~3-5 min warm); past this the scan counts as failed
PAGE_HEIGHT_TOL = 0.01       # text blocks count only if their load's page height matches the captured screenshot
ROOT = Path(__file__).resolve().parent.parent
_RUN_LOCK = threading.Lock()  # one Modal App can only be running once per process

Remote = Callable[[dict, str, bool, float], dict]


def files_sha256(files: dict[str, bytes]) -> str:
    """One hash over a copy: every file's name and bytes."""
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode() + b"\0" + hashlib.sha256(files[name]).hexdigest().encode() + b"\n")
    return h.hexdigest()


def pipeline_sha256(root: Path = ROOT) -> str:
    """Hash of the code that produces a scan (human/ outside its tests, and the Modal wrapper), so a cached scan
    from older pipeline code is never reused."""
    paths = [p for p in (root / "human").rglob("*.py") if "tests" not in p.parts and ".venv" not in p.parts]
    paths.append(root / "loop" / "modal_scan_app.py")
    files = {}
    for p in paths:
        if p.is_file():
            files[str(p.relative_to(root))] = p.read_bytes()
    return files_sha256(files)


def cache_key(store_url: str, copy_sha256: str, edits_sha: str, real_tribe: bool, pipeline: str = "") -> dict:
    return {"scanner_version": SCANNER_VERSION, "store_url": store_url, "copy_sha256": copy_sha256,
            "edits_sha256": edits_sha, "real_tribe": bool(real_tribe), "pipeline_sha256": pipeline}


def key_id(key: dict) -> str:
    return hashlib.sha256(canonical(key)).hexdigest()[:32]


def scan_is_real(scan: dict | None) -> tuple[bool, str]:
    """The only scans the loop uses: real Foveacast gaze and real TRIBE, with the series the guardrail reads."""
    if not isinstance(scan, dict):
        return False, "no scan_result"
    layers = human_guard.real_layers(scan)
    if not layers["gaze"]:
        return False, "gaze is not real_model"
    if not layers["brain"]:
        meta = scan.get("meta") or {}
        why = (meta.get("tribe_error") or "").strip().splitlines()[:1]
        return False, "TRIBE is not real (meta.tribe_real / data_quality.brain / series)" + (
            f": {why[0][:200]}" if why else "")
    return True, ""


def attach_text_blocks(scan: dict, blocks: list[dict] | None) -> dict:
    """Give each visible text block the index of the smallest scan section whose bbox holds the block's centre
    (blocks outside every section get none), and store them as ``capture.text_blocks``."""
    sections = []
    for s in ((scan.get("capture") or {}).get("sections") or []):
        b = s.get("bbox") or {}
        try:
            x, y, w, h = (float(b[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            continue
        if s.get("idx") is not None and w > 0 and h > 0:
            sections.append((w * h, int(s["idx"]), x, y, w, h))
    sections.sort()
    out = []
    for blk in blocks or []:
        b = blk.get("bbox") or {}
        try:
            cx, cy = float(b["x"]) + float(b["w"]) / 2, float(b["y"]) + float(b["h"]) / 2
        except (KeyError, TypeError, ValueError):
            continue
        idx = next((i for _, i, x, y, w, h in sections if x <= cx <= x + w and y <= cy <= y + h), None)
        out.append({"tag": blk.get("tag"), "text": str(blk.get("text") or "")[:2000], "bbox": b, "section_idx": idx})
    scan.setdefault("capture", {})["text_blocks"] = out
    return scan


def png_height(data: bytes | None) -> int | None:
    if not isinstance(data, bytes) or len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">I", data[20:24])[0]


def blocks_match_capture(res: dict) -> tuple[bool, str]:
    """Text blocks come from a second load of the copy; use them only if that load had the captured page's height
    (the capture's full-page screenshot)."""
    shot = png_height((res.get("files") or {}).get("screenshot.png"))
    h = res.get("text_blocks_page_height")
    if res.get("text_blocks") is None:
        return False, "no text blocks"
    if not shot or not isinstance(h, (int, float)) or isinstance(h, bool) or h <= 0:
        return False, "page height of the text-block load or of the screenshot unknown"
    if abs(h - shot) > max(4.0, PAGE_HEIGHT_TOL * shot):
        return False, f"text-block load was {h:.0f}px tall, the captured page {shot}px"
    return True, ""


def modal_remote(site_files: dict, index_sha256: str, real_tribe: bool, timeout_s: float) -> dict:
    """Run ``loop.modal_scan_app.scan_copy`` in an ephemeral Modal app; wait at most *timeout_s*, then cancel.
    Stopping the app on the way out also stops the nested TRIBE call (tribe_predict is part of this app)."""
    from loop import modal_scan_app as M  # noqa: PLC0415 - Modal is imported only for a real scan

    with _RUN_LOCK, M.app.run():
        call = M.scan_copy.spawn(site_files, index_sha256, real_tribe)
        try:
            return call.get(timeout=timeout_s)
        except BaseException:
            try:
                call.cancel()
            except Exception:  # noqa: BLE001
                pass
            raise


def _default_page_files(store_url: str) -> dict[str, bytes]:
    from loop.engine import FixPassEngine  # noqa: PLC0415

    return FixPassEngine().page_files(store_url)


class ModalScanner:
    """Scanner (loop.human_guard.Scanner) backed by human/modal_scan.py on Modal, real TRIBE only."""

    gpu = True

    def __init__(self, cache_dir: str | Path, page_files: Callable[[str], dict[str, bytes]] | None = None,
                 remote: Remote | None = None, timeout_s: float = DEFAULT_TIMEOUT_S, real_tribe: bool = True,
                 log: Callable[[str], None] | None = None):
        self.cache_dir = Path(cache_dir)
        self.page_files = page_files or _default_page_files
        self.remote = remote or modal_remote
        self.timeout_s = timeout_s
        self.real_tribe = real_tribe
        self.log = log or (lambda m: print(f"[human scan] {m}", file=sys.stderr))
        self.gpu_calls = 0  # Modal scans started (charged by the loop); cache hits are not counted
        self.records: list[dict] = []  # one line per scan() call: key, cached, seconds, ok, why
        self._base: dict[str, dict[str, bytes]] = {}
        self._pipeline: str | None = None

    # --- public ------------------------------------------------------------------------------------------
    def scan(self, store_url: str, edits: list[dict]) -> dict | None:
        rec = {"store_url": store_url, "edits_sha256": edits_sha256(edits or []), "n_edits": len(edits or []),
               "cached": False, "ok": False, "why": ""}
        try:
            out = self._scan(store_url, list(edits or []), rec)
        except Exception as e:  # noqa: BLE001 - any failure is "no scan" (unchecked), never a pass
            out, rec["why"] = None, f"{type(e).__name__}: {str(e)[:300]}"
        rec["ok"] = out is not None
        self.records.append(rec)
        if out is None:
            self.log(f"no usable scan ({'original' if not edits else f'{len(edits)} edit(s)'}): {rec['why']}")
        return out

    # --- internals ---------------------------------------------------------------------------------------
    def _copy_of(self, store_url: str) -> dict[str, bytes]:
        if store_url not in self._base:
            files = self.page_files(store_url)
            if not isinstance(files, dict) or not isinstance(files.get("index.html"), bytes):
                raise ValueError("page copy has no index.html")
            self._base[store_url] = dict(files)
        return self._base[store_url]

    def _scan(self, store_url: str, edits: list[dict], rec: dict) -> dict | None:
        from bench import static_site  # noqa: PLC0415

        base = self._copy_of(store_url)
        if edits:
            files, _ = static_site.apply_edits(base, edits)  # a fresh dict; raises if a count does not match
        else:
            files = dict(base)
        index_sha = hashlib.sha256(files["index.html"]).hexdigest()
        if self._pipeline is None:
            self._pipeline = pipeline_sha256()
        key = cache_key(store_url, files_sha256(files), rec["edits_sha256"], self.real_tribe, self._pipeline)
        kid = rec["key"] = key_id(key)
        expect = {"key": key, "index_sha256": index_sha}

        hit = self._load(kid, expect)
        if hit is not None:
            rec["cached"], rec["why"] = True, "cache hit"
            return hit

        self.gpu_calls += 1
        t0 = time.time()
        res = self.remote(files, index_sha, self.real_tribe, self.timeout_s)
        rec["seconds"] = round(time.time() - t0, 1)
        if not isinstance(res, dict) or res.get("error"):
            rec["why"] = "scan failed: " + str((res or {}).get("error") if isinstance(res, dict) else res)[:500]
            return None
        if res.get("served_index_sha256") != index_sha:
            rec["why"] = f"scanned copy {res.get('served_index_sha256')} is not the requested copy {index_sha}"
            return None
        raw = (res.get("files") or {}).get("scan_result.json")
        scan = json.loads(raw) if isinstance(raw, (bytes, str)) else None
        ok, why = scan_is_real(scan)
        if not ok:
            rec["why"] = why
            return None
        blocks_ok, blocks_why = blocks_match_capture(res)
        attach_text_blocks(scan, res.get("text_blocks") if blocks_ok else None)  # none: the edit is not located
        scan.setdefault("meta", {})["loop_scanner"] = {
            **key, "key_id": kid, "index_sha256": index_sha, "served_url": res.get("served_url"),
            "served_index_sha256": res.get("served_index_sha256"), "modal_seconds": res.get("seconds"),
            "wall_seconds": rec["seconds"], "text_blocks": blocks_ok, "text_blocks_note": blocks_why}
        self._save(kid, expect, scan, res.get("files") or {})
        return copy.deepcopy(scan)

    def _dir(self, kid: str) -> Path:
        return self.cache_dir / kid

    def _load(self, kid: str, expect: dict) -> dict | None:
        d = self._dir(kid)
        try:
            meta = json.loads((d / "cache.json").read_text())
            raw = (d / "scan_result.json").read_bytes()
        except (OSError, ValueError):
            return None
        if meta.get("key") != expect["key"] or meta.get("index_sha256") != expect["index_sha256"] \
                or meta.get("scan_sha256") != hashlib.sha256(raw).hexdigest():
            self.log(f"ignoring cache entry {kid}: key or hash mismatch")
            return None
        try:
            scan = json.loads(raw)
        except ValueError:
            return None
        ls = (scan.get("meta") or {}).get("loop_scanner") or {}
        if any(ls.get(k) != v for k, v in expect["key"].items()) or ls.get("index_sha256") != expect["index_sha256"]:
            self.log(f"ignoring cache entry {kid}: scan stamp does not match its key")
            return None
        if not scan_is_real(scan)[0]:
            return None
        return scan

    def _save(self, kid: str, expect: dict, scan: dict, files: dict) -> None:
        d = self._dir(kid)
        d.mkdir(parents=True, exist_ok=True)
        for name in ("log.txt", "screenshot.png", "fullpage_overlay_3s.png"):
            if isinstance(files.get(name), bytes):
                (d / name).write_bytes(files[name])
        raw = json.dumps(scan, indent=1, ensure_ascii=False).encode()
        tmp = d / "scan_result.json.tmp"
        tmp.write_bytes(raw)
        os.replace(tmp, d / "scan_result.json")
        meta = {**expect, "scan_sha256": hashlib.sha256(raw).hexdigest(), "saved": time.time()}
        tmp = d / "cache.json.tmp"
        tmp.write_text(json.dumps(meta, indent=1))
        os.replace(tmp, d / "cache.json")  # written last: an entry without it is never read
