"""FastAPI server for remote TRIBE v2 inference on GPU (H200).

Run on a GPU machine (e.g., UIUC ICRN JupyterHub H200):

    uvicorn human.server.tribe_server:app --host 0.0.0.0 --port 8000

The server loads the TRIBE v2 model + atlas at startup and exposes a single
``POST /predict`` endpoint that accepts a multipart video upload and returns
the full Layer 3 pipeline output (timeseries, section_means, weak_moments,
section_assignments).

Client: ``human.inference.tribe_client.TribeClient``
"""

from __future__ import annotations

import io
import json
import logging
import tempfile
from pathlib import Path

import numpy as np
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

app = FastAPI(title="TRIBE v2 Inference Server", version="0.1.0")

# ---------------------------------------------------------------------------
# Global model state — loaded once at startup
# ---------------------------------------------------------------------------

_state: dict = {}


class _NumpyEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, (np.bool_,)):
            return bool(obj)
        if isinstance(obj, (np.integer,)):
            return int(obj)
        if isinstance(obj, (np.floating,)):
            return float(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        if isinstance(obj, Path):
            return str(obj)
        return super().default(obj)


@app.on_event("startup")
async def _load_model():
    """Load TRIBE v2 model, atlas, and composite masks at startup."""
    logger.info("Loading TRIBE v2 model...")
    from human.inference.tribe_runner import load_model
    from human.analysis.atlas import load_atlas, build_composite_masks

    _state["model"] = load_model()
    atlas = load_atlas()
    _state["atlas"] = atlas
    _state["masks"] = build_composite_masks(atlas)
    logger.info("TRIBE v2 server ready.")


@app.get("/health")
async def health():
    ready = "model" in _state
    return {"status": "ok" if ready else "loading", "model_loaded": ready}


@app.post("/predict")
async def predict(
    video: UploadFile = File(...),
    sections_json: str = Form(...),
    scroll_log_json: str = Form(...),
    elements_json: str = Form("[]"),
):
    """Run the full Layer 3 pipeline on an uploaded video.

    Parameters
    ----------
    video : UploadFile
        H.264 video file (MP4). Will be normalized internally.
    sections_json : str
        JSON array of section dicts with keys: index, name, bbox {x, y, width, height}.
    scroll_log_json : str
        JSON array of scroll log entries with keys: timestamp_ms, scroll_y.
    elements_json : str
        JSON array of element dicts (optional, for consumer behavior analysis).

    Returns
    -------
    JSON with keys: timeseries, section_means, section_assignments, weak_moments,
    report (consumer behavior), real_tribe=True.
    """
    if "model" not in _state:
        return JSONResponse(
            {"error": "Model not loaded yet"}, status_code=503,
        )

    # Parse metadata.
    sections_data = json.loads(sections_json)
    scroll_log_data = json.loads(scroll_log_json)
    elements_data = json.loads(elements_json)

    # Save uploaded video to a temp file.
    with tempfile.TemporaryDirectory(prefix="tribe_server_") as tmpdir:
        tmp = Path(tmpdir)
        video_path = tmp / "input.mp4"
        video_bytes = await video.read()
        video_path.write_bytes(video_bytes)

        # Reconstruct lightweight objects for the pipeline.
        from human.capture.models import BoundingBox, ScrollEntry, Section
        from human.config import TribePrediction

        scroll_log = [
            ScrollEntry(timestamp_ms=e["timestamp_ms"], scroll_y=e["scroll_y"])
            for e in scroll_log_data
        ]

        sections = [
            Section(
                name=s["name"],
                bbox=BoundingBox(
                    x=s["bbox"]["x"], y=s["bbox"]["y"],
                    width=s["bbox"]["width"], height=s["bbox"]["height"],
                ),
                index=s["index"],
            )
            for s in sections_data
        ]

        # Run TRIBE inference.
        model = _state["model"]
        masks = _state["masks"]
        preds = model.predict(video_path, audio_path=None)

        # Run the downstream pipeline.
        from human.analysis.composites import extract_composites, compute_section_means
        from human.analysis.section_mapper import map_timesteps_to_sections
        from human.analysis.weak_moments import detect_weak_moments

        timeseries = extract_composites(preds, masks)
        section_assignments = map_timesteps_to_sections(preds, scroll_log, sections)
        section_means = compute_section_means(timeseries, section_assignments)
        weak_moments = detect_weak_moments(timeseries, section_assignments)

        # Consumer behavior analysis (optional — may fail without full elements).
        report_dict = None
        try:
            from human.analysis.consumer_behavior import analyze_consumer_behavior
            # Minimal element stubs for the analysis.
            from human.capture.models import InteractiveElement

            el_objects = []
            for e in elements_data:
                el_objects.append(InteractiveElement(
                    tag=e.get("tag", "a"),
                    text=e.get("text", ""),
                    href=e.get("href"),
                    bbox=BoundingBox(
                        x=e["bbox"]["x"], y=e["bbox"]["y"],
                        width=e["bbox"]["width"], height=e["bbox"]["height"],
                    ) if "bbox" in e else BoundingBox(x=0, y=0, width=0, height=0),
                    section_idx=e.get("section_idx"),
                    source=e.get("source", "unknown"),
                    importance_prob=e.get("importance_prob", 0.5),
                ))
            report_obj = analyze_consumer_behavior(
                timeseries, section_means, sections, el_objects, weak_moments,
            )
            if report_obj is not None:
                from dataclasses import asdict
                report_dict = asdict(report_obj)
        except Exception as exc:
            logger.warning("Consumer behavior analysis failed: %s", exc)

        # Serialize response.
        result = {
            "timeseries": {
                "attention": timeseries.attention.tolist(),
                "engagement": timeseries.engagement.tolist(),
                "reward": timeseries.reward.tolist(),
                "decision": timeseries.decision.tolist(),
                "timestamps": timeseries.timestamps.tolist(),
            },
            "section_means": {
                str(k): {ck: round(cv, 4) for ck, cv in v.items()}
                for k, v in section_means.items()
            },
            "section_assignments": (
                section_assignments.tolist()
                if hasattr(section_assignments, "tolist")
                else list(section_assignments)
            ),
            "weak_moments": [
                {
                    "pattern": wm.pattern,
                    "start_s": wm.start_s,
                    "end_s": wm.end_s,
                    "section_idx": wm.section_idx,
                    "composites": {
                        k: round(v, 4) for k, v in wm.composites.items()
                    } if wm.composites else {},
                }
                for wm in weak_moments
            ],
            "report": report_dict,
            "real_tribe": True,
        }

    return JSONResponse(
        content=json.loads(json.dumps(result, cls=_NumpyEncoder)),
    )
