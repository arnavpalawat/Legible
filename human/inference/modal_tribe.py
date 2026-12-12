"""Thin client to call TRIBE v2 on Modal from outside a Modal container.

Requires: ``modal`` installed, credentials configured (``modal token set`` or
``MODAL_TOKEN_ID`` + ``MODAL_TOKEN_SECRET``), and the human-scan app deployed
(``modal deploy human/modal_scan.py``).
"""

from __future__ import annotations

import io
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_APP_NAME = "human-scan"
_FUNC_NAME = "tribe_predict"


def modal_available() -> bool:
    """Return True if Modal SDK is installed and the tribe_predict function is reachable."""
    try:
        import modal  # noqa: F401

        modal.Function.lookup(_APP_NAME, _FUNC_NAME)
        return True
    except Exception:
        return False


def predict_via_modal(
    screenshot_path: Path,
    scroll_log: list,
) -> dict | None:
    """Call tribe_predict on a Modal GPU.  Returns ``{vertices, timestamps}`` or ``None``.

    *scroll_log* is a list of ``ScrollEntry`` (or anything with ``.timestamp_ms``
    and ``.scroll_y`` attributes).
    """
    try:
        import modal
    except ImportError:
        logger.info("modal not installed; TRIBE will use synthetic fallback")
        return None

    try:
        import numpy as np

        from human.config import FSAVERAGE5_TOTAL_VERTICES

        fn = modal.Function.lookup(_APP_NAME, _FUNC_NAME)
        result = fn.remote(
            screenshot_path.read_bytes(),
            [[e.timestamp_ms, e.scroll_y] for e in scroll_log],
        )

        if "error" in result:
            logger.warning("Modal TRIBE failed: %s", result["error"][:500])
            return None

        verts = np.load(io.BytesIO(result["vertices"]))
        if verts.ndim != 2 or verts.shape[1] != FSAVERAGE5_TOTAL_VERTICES or len(verts) == 0:
            logger.warning("Unexpected TRIBE shape from Modal: %s", verts.shape)
            return None

        return {
            "vertices": verts.astype(np.float32),
            "timestamps": np.asarray(result["timestamps"], dtype=np.float32),
        }
    except Exception as e:
        logger.warning("Modal TRIBE call failed: %s", e)
        return None
