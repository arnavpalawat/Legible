"""Video preprocessing for TRIBE v2 input."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


def normalize_video(
    input_path: str | Path,
    output_path: str | Path | None = None,
    fps: int = 30,
    max_duration_sec: float | None = 60.0,
) -> Path:
    """Normalize a video for TRIBE v2 input.

    Ensures H.264 encoding and consistent framerate. TRIBE's
    get_events_dataframe handles frame extraction internally, but
    this ensures the input file is well-formed.

    Args:
        input_path: Source video file.
        output_path: Destination path. If None, overwrites in place.
        fps: Target framerate.
        max_duration_sec: Trim to this duration. None = no trim.

    Returns:
        Path to the normalized video.
    """
    input_path = Path(input_path)
    if not input_path.exists():
        raise FileNotFoundError(f"Video not found: {input_path}")

    if output_path is None:
        output_path = input_path.with_suffix(".normalized.mp4")
    output_path = Path(output_path)

    if not shutil.which("ffmpeg"):
        logger.warning("ffmpeg not found — skipping normalization, using raw file.")
        return input_path

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(input_path),
        "-r",
        str(fps),
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "23",
        "-c:a",
        "aac",
    ]

    if max_duration_sec is not None:
        cmd.extend(["-t", str(max_duration_sec)])

    cmd.append(str(output_path))

    logger.info("Normalizing video: %s → %s", input_path.name, output_path.name)
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        logger.error("ffmpeg failed: %s", result.stderr[-500:])
        raise RuntimeError(f"ffmpeg normalization failed: {result.stderr[-200:]}")

    logger.info("Normalized video saved to %s", output_path)
    return output_path


def get_video_duration(video_path: str | Path) -> float:
    """Get video duration in seconds using ffprobe."""
    video_path = Path(video_path)

    if not shutil.which("ffprobe"):
        logger.warning("ffprobe not found — cannot determine duration.")
        return 0.0

    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        return 0.0
    return float(result.stdout.strip())
