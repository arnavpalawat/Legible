"""HTTP client for the remote TRIBE v2 inference server.

Usage::

    client = TribeClient("http://host:8000")
    result = client.predict(video_path, sections, scroll_log, elements)
    if result is None:
        # Server unavailable — fall back to synthetic
        ...

The client returns the same dict shape as ``_run_tribe_pipeline()`` in app.py,
or ``None`` on any failure (network, timeout, server error) for graceful degradation.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

# Timeout: 120s for large videos on cold start, 30s for health checks.
_PREDICT_TIMEOUT = 120
_HEALTH_TIMEOUT = 10


class TribeClient:
    """HTTP client for the TRIBE v2 server."""

    def __init__(self, server_url: str) -> None:
        self.server_url = server_url.rstrip("/")

    def is_available(self) -> bool:
        """Check if the server is healthy and model is loaded."""
        try:
            import httpx
            resp = httpx.get(
                f"{self.server_url}/health",
                timeout=_HEALTH_TIMEOUT,
            )
            if resp.status_code == 200:
                data = resp.json()
                return data.get("model_loaded", False)
        except Exception as e:
            logger.debug("TRIBE server health check failed: %s", e)
        return False

    def predict(
        self,
        video_path: Path,
        sections: list,
        scroll_log: list,
        elements: list | None = None,
    ) -> dict | None:
        """Send video + metadata to the TRIBE server for inference.

        Parameters
        ----------
        video_path : Path
            Path to the H.264 video (MP4).
        sections : list
            Section objects (must have .index, .name, .bbox with x/y/width/height).
        scroll_log : list
            ScrollEntry objects (must have .timestamp_ms, .scroll_y).
        elements : list, optional
            InteractiveElement objects for consumer behavior analysis.

        Returns
        -------
        dict or None
            Dict with keys matching _run_tribe_pipeline() output:
            timeseries, section_means, section_assignments, weak_moments,
            report, real_tribe.
            Returns None on any failure.
        """
        try:
            import httpx
        except ImportError:
            logger.warning("httpx not installed — cannot use remote TRIBE server.")
            return None

        # Serialize sections.
        sections_json = json.dumps([
            {
                "index": s.index,
                "name": s.name,
                "bbox": {
                    "x": s.bbox.x, "y": s.bbox.y,
                    "width": s.bbox.width, "height": s.bbox.height,
                },
            }
            for s in sections
        ])

        # Serialize scroll log.
        scroll_json = json.dumps([
            {"timestamp_ms": e.timestamp_ms, "scroll_y": e.scroll_y}
            for e in scroll_log
        ])

        # Serialize elements (optional).
        elements_json = "[]"
        if elements:
            elements_json = json.dumps([
                {
                    "tag": e.tag,
                    "text": getattr(e, "text", ""),
                    "href": getattr(e, "href", None),
                    "bbox": {
                        "x": e.bbox.x, "y": e.bbox.y,
                        "width": e.bbox.width, "height": e.bbox.height,
                    },
                    "section_idx": getattr(e, "section_idx", None),
                    "source": getattr(e, "source", "unknown"),
                    "importance_prob": getattr(e, "importance_prob", 0.5),
                }
                for e in elements
            ])

        try:
            with open(video_path, "rb") as f:
                resp = httpx.post(
                    f"{self.server_url}/predict",
                    files={"video": (video_path.name, f, "video/mp4")},
                    data={
                        "sections_json": sections_json,
                        "scroll_log_json": scroll_json,
                        "elements_json": elements_json,
                    },
                    timeout=_PREDICT_TIMEOUT,
                )

            if resp.status_code != 200:
                logger.warning(
                    "TRIBE server returned %d: %s",
                    resp.status_code, resp.text[:200],
                )
                return None

            data = resp.json()
            return _deserialize_response(data)

        except Exception as e:
            logger.warning("TRIBE server request failed: %s", e)
            return None


def _deserialize_response(data: dict) -> dict:
    """Convert the JSON response back into the dict format app.py expects.

    Reconstructs numpy arrays and dataclass-like objects where needed.
    """
    from human.config import CompositeTimeseries, WeakMoment

    # Rebuild timeseries.
    ts_data = data.get("timeseries", {})
    timeseries = CompositeTimeseries(
        attention=np.array(ts_data.get("attention", []), dtype=np.float32),
        engagement=np.array(ts_data.get("engagement", []), dtype=np.float32),
        reward=np.array(ts_data.get("reward", []), dtype=np.float32),
        decision=np.array(ts_data.get("decision", []), dtype=np.float32),
        timestamps=np.array(ts_data.get("timestamps", []), dtype=np.float32),
    )

    # Section means — convert string keys back to int.
    section_means = {}
    for k, v in data.get("section_means", {}).items():
        section_means[int(k)] = v

    # Section assignments.
    sa = data.get("section_assignments")
    section_assignments = np.array(sa) if sa is not None else None

    # Weak moments.
    weak_moments = []
    for wm in data.get("weak_moments", []):
        weak_moments.append(WeakMoment(
            pattern=wm["pattern"],
            start_s=wm["start_s"],
            end_s=wm["end_s"],
            section_idx=wm.get("section_idx"),
            composites=wm.get("composites", {}),
        ))

    return {
        "timeseries": timeseries,
        "section_assignments": section_assignments,
        "section_means": section_means,
        "weak_moments": weak_moments,
        "report": data.get("report"),
        "real_tribe": data.get("real_tribe", True),
        "preds": None,  # Raw preds stay on server
        "masks": None,
    }
