"""Web door to the human scan, for the "try it yourself" box on the brain page (ui/show.html).

    .venv/bin/modal deploy human/modal_scan.py   # the scan itself, unchanged (app "human-scan")
    .venv/bin/modal deploy human/modal_web.py    # this door; prints its address, which goes to `python -m ui.show --scan-api`

POST /scan {"url": ...} starts one scan with the real brain model and returns {"id"}.
GET  /scan/<id> says where the scan is and, when it is done, returns the brain model's series as ui.report_lib shapes
it, so a result is shown only when the scan's meta.tribe_real is true.

Every scan rents an H100 and the page is public, so:
- Whop stores only. What a caller sends is parsed as a Whop store and rebuilt from its host or route; it is never
  passed through.
- One scan at a time, DAILY_CAP new scans a day, and no new scan once the day's scans have cost about DAILY_USD.
  Starts go through one single-slot function (start_scan), so two visitors cannot both pass the checks.
- A store already scanned today gets that scan back.
- Off switch, no redeploy needed:  .venv/bin/modal run human/modal_web.py::switch --off   (and --no-off to turn back on)
  `modal app stop legible-try` takes the door down altogether.
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), "/root/repo"):  # ui.report_lib and human.findings: on the Mac, and in the container
    if _p not in sys.path:
        sys.path.insert(0, _p)

DAILY_CAP = 10
DAILY_USD = 5.0
# shortcut: cost is estimated as the scan's whole wall time at the H100 rate plus its CPU container, not read from
# Modal billing, so it overstates (the GPU only runs for part of a scan); use Modal's billing API if this must be exact
USD_PER_MINUTE = 0.08
# The page's own addresses (production and Netlify previews), and a local copy while developing.
ORIGINS = r"https://([a-z0-9]+--)?legibleperi\.netlify\.app|http://localhost(:\d+)?"
_IGNORE = ["**/__pycache__", "**/.venv", "**/test_output", "notebooks", "research", "tests"]

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("fastapi[standard]", "pillow")  # pillow: ui.report_lib imports it
    .add_local_dir(ROOT / "human", "/root/repo/human", ignore=_IGNORE)
    .add_local_dir(ROOT / "suggest", "/root/repo/suggest", ignore=_IGNORE)
    .add_local_file(ROOT / "ui" / "report_lib.py", "/root/repo/ui/report_lib.py")
)
app = modal.App("legible-try")
jobs = modal.Dict.from_name("legible-try-jobs", create_if_missing=True)


def store_url(raw: str) -> str | None:
    """The address to scan for what a visitor typed, or None when it is not a Whop store."""
    m = re.fullmatch(r"(?:https?://)?(?:www\.)?([a-z0-9.-]+)(?:/([a-z0-9-]+))?/?(?:[?#].*)?", raw.strip().lower())
    if not m:
        return None
    host, route = m.groups()
    if re.fullmatch(r"[a-z0-9-]+\.whop\.site", host):
        return f"https://{host}/"
    return f"https://whop.com/{route}/" if host == "whop.com" and route else None


def stage(graph: list) -> str:
    """Where a running scan is, read from Modal's own record of the calls it has made: the scan calls the brain
    model (tribe_predict) once, after the capture and the gaze model."""
    from modal.call_graph import InputStatus

    brain = [kid for root in graph for kid in root.children if kid.function_name.endswith("tribe_predict")]
    if not brain:
        return "capture"
    return "brain" if any(kid.status == InputStatus.PENDING for kid in brain) else "finish"


def shape(files: dict[str, bytes], url: str) -> dict | None:
    """What the page needs from a finished scan. None when the scan wrote no result. The brain series is only there
    when the scan says the brain model ran on real data (ui.report_lib.tribe_series decides)."""
    from urllib.parse import urlsplit

    from ui import report_lib as rl

    if "scan_result.json" not in files:
        return None
    human = json.loads(files["scan_result.json"])
    series = rl.tribe_series(human)
    shots = [files.get("screenshot.png"), files.get("fullpage_overlay_3s.png")]
    parts = urlsplit(url)
    return {
        "url": url,
        "host": parts.netloc + (parts.path.rstrip("/") if parts.netloc == "whop.com" else ""),
        "tribe": series and {"seconds": series["seconds"], "stimulus": rl.tribe_stimulus(human),
                             "regions": [{"name": k, "values": v} for k, v in series.items() if k != "seconds"]},
        # shortcut: both images ride in the result as data URLs (about 1 MB), serve them from their own address if results get slow
        "images": all(shots) and dict(zip(("before", "after"), map(_jpeg_url, shots))) or None,
    }


def _jpeg_url(png: bytes) -> str:
    """A page image as a JPEG data URL, at most 1280 wide and 8000 tall so a long page stays small."""
    import base64
    import io

    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("RGB")
    im.thumbnail((1280, 8000))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=70)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def spent(day_jobs: list[dict], now: float) -> float:
    """About what the day's scans have cost so far; a scan still running counts up to now."""
    return sum((j.get("finished", now) - j["started"]) / 60 * USD_PER_MINUTE for j in day_jobs)


def status_of(job_id: str) -> dict:
    job = jobs.get("job:" + job_id)
    if job is None:
        return {"status": "failed", "error": "This scan could not be found."}
    host = job["url"].split("//", 1)[1].rstrip("/")
    # finished earlier: the answer was kept. One kept before results carried images is read again from the scan's output.
    if job.get("status") and (job["status"] != "done" or "images" in job["result"]):
        return {"host": host, **{k: job[k] for k in ("status", "result", "error") if k in job}}
    call = modal.FunctionCall.from_id(job_id)
    try:
        files = call.get(timeout=0)
    except TimeoutError:
        try:
            where = stage(call.get_call_graph())
        except Exception:  # noqa: BLE001 - the stage is a nicety; the scan is still running
            where = ""
        return {"host": host, "status": "running", "stage": where, "elapsed": int(time.time() - job["started"])}
    except Exception as e:  # noqa: BLE001 - the scan's container failed or timed out
        print(f"scan {job_id} failed: {type(e).__name__}: {e}")
        done = {"status": "failed", "error": "The scan did not finish."}
    else:
        result = shape(files, job["url"])
        if result is None:
            print(f"scan {job_id} wrote no result:\n{files.get('log.txt', b'').decode(errors='replace')[-3000:]}")
        done = {"status": "done", "result": result} if result else {"status": "failed", "error": "The scan could not read this page."}
    jobs.put("job:" + job_id, {**job, **done, "finished": job.get("finished", time.time())})
    return {"host": host, **done}


@app.function(image=image, max_containers=1, timeout=120)
def start_scan(url: str) -> dict:
    """The checks and the start, in the one place they cannot interleave: this function has a single container that
    takes one call at a time. Returns {"id"} or {"refused": [http status, message]}."""
    if jobs.get("off"):
        return {"refused": [503, "Scans are switched off right now."]}
    today = time.strftime("%Y-%m-%d", time.gmtime())
    seen = jobs.get("url:" + url)
    if seen and seen["day"] == today and status_of(seen["id"])["status"] != "failed":
        return {"id": seen["id"]}
    running = jobs.get("running")
    if running and status_of(running)["status"] == "running":
        return {"refused": [429, "Another scan is running. Try again in a few minutes."]}
    ids = jobs.get("day:" + today, [])
    if len(ids) >= DAILY_CAP or spent([jobs.get("job:" + i) for i in ids], time.time()) >= DAILY_USD:
        return {"refused": [429, "Today's scans are used up. Try again tomorrow."]}
    call = modal.Function.from_name("human-scan", "scan").spawn(url, True)
    jobs.update({"job:" + call.object_id: {"url": url, "started": time.time()}, "running": call.object_id,
                 "url:" + url: {"id": call.object_id, "day": today}, "day:" + today: [*ids, call.object_id]})
    return {"id": call.object_id}


@app.function(image=image, timeout=180)
@modal.concurrent(max_inputs=20)
@modal.asgi_app()
def web():
    from fastapi import FastAPI, HTTPException
    from fastapi.middleware.cors import CORSMiddleware

    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    api.add_middleware(CORSMiddleware, allow_origin_regex=ORIGINS, allow_methods=["GET", "POST"],
                       allow_headers=["content-type"])

    @api.post("/scan")
    def start(body: dict) -> dict:
        url = store_url(str(body.get("url", ""))[:300])
        if not url:
            raise HTTPException(400, "Only Whop stores can be scanned: yourstore.whop.site or whop.com/yourstore.")
        got = start_scan.remote(url)
        if "refused" in got:
            raise HTTPException(*got["refused"])
        return got

    @api.get("/scan/{job_id}")
    def status(job_id: str) -> dict:
        return status_of(job_id)

    return api


@app.local_entrypoint()
def switch(off: bool = True):
    """Turn new scans off or back on without redeploying. Scans already running finish."""
    jobs.put("off", off)
    print("New scans are", "OFF" if off else "ON")
