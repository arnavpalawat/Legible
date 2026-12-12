"""Video normalization for TRIBE v2 inference.

Takes the Layer 1 scroll-capture video (or synthesizes one from screenshots +
scroll log) and produces an H.264 video at the resolution and framerate TRIBE
expects, plus an optional audio track for the Wav2Vec-BERT encoder.

Requires ffmpeg on PATH.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import tempfile
from pathlib import Path

from human.capture.models import CaptureResult, ScrollEntry
from human.config import TRIBE_FPS, TRIBE_HEIGHT, TRIBE_WIDTH

logger = logging.getLogger(__name__)


def _has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def normalize_video(
    capture: CaptureResult,
    output_dir: Path,
) -> tuple[Path, Path | None]:
    """Produce a TRIBE-ready video (and optional audio) from a capture result.

    Returns (video_path, audio_path). audio_path is None if the source has no
    audio track.
    """
    if not _has_ffmpeg():
        raise RuntimeError("ffmpeg is required for video normalization but was not found on PATH.")

    output_dir.mkdir(parents=True, exist_ok=True)

    if capture.video_path and capture.video_path.exists():
        return _normalize_existing_video(capture.video_path, output_dir)

    # No video — synthesize from screenshot + scroll log.
    return _synthesize_from_screenshot(
        capture.screenshot_path,
        capture.scroll_log,
        output_dir,
    )


def _normalize_existing_video(
    source: Path,
    output_dir: Path,
) -> tuple[Path, Path | None]:
    """Re-encode an existing video to TRIBE specs."""
    video_out = output_dir / "tribe_input.mp4"
    cmd = [
        "ffmpeg", "-y", "-i", str(source),
        "-vf", f"scale={TRIBE_WIDTH}:{TRIBE_HEIGHT}:force_original_aspect_ratio=decrease,"
               f"pad={TRIBE_WIDTH}:{TRIBE_HEIGHT}:(ow-iw)/2:(oh-ih)/2",
        "-r", str(TRIBE_FPS),
        "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-an",  # strip audio for video file
        video_out,
    ]
    logger.info("Normalizing video: %s", " ".join(cmd))
    subprocess.run(cmd, check=True, capture_output=True)

    # Try to extract audio separately for Wav2Vec-BERT.
    audio_out = _extract_audio(source, output_dir)
    return video_out, audio_out


def _extract_audio(source: Path, output_dir: Path) -> Path | None:
    """Extract audio as 16kHz mono WAV. Returns None if no audio stream."""
    audio_out = output_dir / "tribe_audio.wav"
    cmd = [
        "ffmpeg", "-y", "-i", str(source),
        "-vn", "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le",
        audio_out,
    ]
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode == 0 and audio_out.exists() and audio_out.stat().st_size > 44:
        logger.info("Extracted audio track: %s", audio_out)
        return audio_out
    # No audio stream in source — that's fine.
    audio_out.unlink(missing_ok=True)
    return None


def _synthesize_from_screenshot(
    screenshot_path: Path,
    scroll_log: list[ScrollEntry],
    output_dir: Path,
) -> tuple[Path, Path | None]:
    """Create a synthetic scroll video from a full-page screenshot and scroll log.

    Simulates the user's scroll by panning a viewport-sized window over the
    screenshot according to the scroll log timestamps.
    """
    from PIL import Image

    img = Image.open(screenshot_path)
    page_w, page_h = img.size

    if not scroll_log:
        # No scroll data — treat as a static page viewed for 5 seconds.
        scroll_log = [
            ScrollEntry(timestamp_ms=0, scroll_y=0),
            ScrollEntry(timestamp_ms=5000, scroll_y=0),
        ]

    duration_s = (scroll_log[-1].timestamp_ms - scroll_log[0].timestamp_ms) / 1000.0
    duration_s = max(duration_s, 1.0)
    total_frames = int(duration_s * TRIBE_FPS)

    # Write frames to a temp directory, then encode.
    with tempfile.TemporaryDirectory(prefix="tribe_frames_") as tmpdir:
        tmp = Path(tmpdir)
        for frame_idx in range(total_frames):
            t_ms = scroll_log[0].timestamp_ms + int(frame_idx / TRIBE_FPS * 1000)
            scroll_y = _interpolate_scroll(scroll_log, t_ms)
            # Crop viewport from full-page screenshot.
            top = int(min(scroll_y, max(0, page_h - TRIBE_HEIGHT)))
            bottom = min(top + TRIBE_HEIGHT, page_h)
            crop = img.crop((0, top, min(page_w, TRIBE_WIDTH), bottom))
            # Pad if needed.
            if crop.size != (TRIBE_WIDTH, TRIBE_HEIGHT):
                padded = Image.new("RGB", (TRIBE_WIDTH, TRIBE_HEIGHT), (0, 0, 0))
                padded.paste(crop, (0, 0))
                crop = padded
            crop.save(tmp / f"frame_{frame_idx:06d}.png")

        video_out = output_dir / "tribe_input.mp4"
        cmd = [
            "ffmpeg", "-y",
            "-framerate", str(TRIBE_FPS),
            "-i", str(tmp / "frame_%06d.png"),
            "-c:v", "libx264", "-preset", "fast", "-crf", "18",
            "-pix_fmt", "yuv420p",
            video_out,
        ]
        logger.info("Synthesizing scroll video (%d frames, %.1fs)", total_frames, duration_s)
        subprocess.run(cmd, check=True, capture_output=True)

    return video_out, None  # no audio from screenshots


def _interpolate_scroll(log: list[ScrollEntry], t_ms: int) -> float:
    """Linearly interpolate scroll_y at time t_ms from the scroll log."""
    if not log:
        return 0.0
    if t_ms <= log[0].timestamp_ms:
        return log[0].scroll_y
    if t_ms >= log[-1].timestamp_ms:
        return log[-1].scroll_y

    for i in range(len(log) - 1):
        if log[i].timestamp_ms <= t_ms <= log[i + 1].timestamp_ms:
            dt = log[i + 1].timestamp_ms - log[i].timestamp_ms
            if dt == 0:
                return log[i].scroll_y
            frac = (t_ms - log[i].timestamp_ms) / dt
            return log[i].scroll_y + frac * (log[i + 1].scroll_y - log[i].scroll_y)

    return log[-1].scroll_y
