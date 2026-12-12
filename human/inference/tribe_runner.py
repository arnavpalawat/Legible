"""TRIBE v2 model wrapper for brain response prediction."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from ..config import CACHE_DIR, TRIBE_CHECKPOINT

logger = logging.getLogger(__name__)

_model = None


def load_model(checkpoint: str = TRIBE_CHECKPOINT, cache_dir: Path = CACHE_DIR):
    """Load the TRIBE v2 model, caching in memory for reuse.

    First call downloads ~22 GB of weights from HuggingFace.
    Requires a GPU with >= 28 GB VRAM.
    """
    global _model
    if _model is not None:
        return _model

    from tribev2 import TribeModel

    logger.info("Loading TRIBE v2 from %s (cache: %s)...", checkpoint, cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    _model = TribeModel.from_pretrained(checkpoint, cache_folder=str(cache_dir))
    logger.info("TRIBE v2 loaded successfully.")
    return _model


def predict(video_path: str | Path) -> tuple[np.ndarray, list]:
    """Run TRIBE v2 inference on a video file.

    Args:
        video_path: Path to the input video (mp4, etc.).

    Returns:
        preds: np.ndarray of shape (n_timesteps, 20484) — predicted cortical
               response on the fsaverage5 surface per TR.
        segments: Segment metadata from TRIBE (timing info).
    """
    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video not found: {video_path}")

    model = load_model()

    logger.info("Building events dataframe for %s...", video_path.name)
    df = model.get_events_dataframe(video_path=str(video_path))

    logger.info("Running TRIBE v2 prediction...")
    preds, segments = model.predict(events=df)

    logger.info(
        "Prediction complete: %d timesteps x %d vertices",
        preds.shape[0],
        preds.shape[1],
    )
    return preds, segments


def predict_and_save(
    video_path: str | Path, output_dir: str | Path
) -> tuple[np.ndarray, list]:
    """Run prediction and save the results to disk.

    Saves preds as a .npy file for fast reloading.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    preds, segments = predict(video_path)

    pred_path = output_dir / f"{Path(video_path).stem}_preds.npy"
    np.save(pred_path, preds)
    logger.info("Predictions saved to %s", pred_path)

    return preds, segments


def load_predictions(pred_path: str | Path) -> np.ndarray:
    """Load previously saved predictions from disk."""
    return np.load(pred_path)
