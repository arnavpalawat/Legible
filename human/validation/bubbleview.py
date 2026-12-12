"""BubbleView stimulus preparation.

Generates blurred stimuli from page screenshots and produces a JSON
manifest for TurkEyes/Prolific deployment.  Does NOT run the actual
crowdsourced study -- that happens externally.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from PIL import Image, ImageFilter

from human.validation.schemas import ValidationConfig

logger = logging.getLogger(__name__)


def generate_blurred_stimulus(
    screenshot_path: Path,
    output_path: Path,
    blur_sigma: float = 40.0,
) -> Path:
    """Apply heavy Gaussian blur to a page screenshot for BubbleView presentation.

    Parameters
    ----------
    screenshot_path:
        Path to the original page screenshot.
    output_path:
        Where to save the blurred image.
    blur_sigma:
        Standard deviation of the Gaussian blur in pixels.

    Returns
    -------
    Path
        The output path (for chaining).
    """
    img = Image.open(screenshot_path).convert("RGB")

    # PIL's GaussianBlur radius is roughly sigma * 2 for comparable effect.
    radius = int(blur_sigma * 2)
    blurred = img.filter(ImageFilter.GaussianBlur(radius=radius))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    blurred.save(output_path)
    logger.info("Saved blurred stimulus: %s", output_path)
    return output_path


def generate_study_manifest(
    stimuli_dir: Path,
    config: ValidationConfig,
) -> dict:
    """Produce a JSON manifest for TurkEyes/Prolific deployment.

    Scans stimuli_dir for image files, generates blurred versions
    in config.output_dir / "blurred", and returns a manifest dict
    describing the study parameters.

    Parameters
    ----------
    stimuli_dir:
        Directory containing original page screenshots.
    config:
        Validation configuration with blur/bubble parameters.

    Returns
    -------
    dict
        Manifest with stimulus list and study parameters.
    """
    blurred_dir = config.output_dir / "blurred"
    blurred_dir.mkdir(parents=True, exist_ok=True)

    stimuli = []
    image_extensions = {".png", ".jpg", ".jpeg", ".webp"}

    for img_path in sorted(stimuli_dir.iterdir()):
        if img_path.suffix.lower() not in image_extensions:
            continue

        blurred_path = blurred_dir / f"{img_path.stem}_blurred{img_path.suffix}"
        generate_blurred_stimulus(img_path, blurred_path, blur_sigma=config.blur_sigma)

        stimuli.append(
            {
                "page_id": img_path.stem,
                "original": str(img_path),
                "blurred": str(blurred_path),
            }
        )

    manifest = {
        "study_type": "bubbleview",
        "n_stimuli": len(stimuli),
        "parameters": {
            "blur_sigma": config.blur_sigma,
            "bubble_radius": config.bubble_radius,
            "trial_time_limit_seconds": 20,
        },
        "stimuli": stimuli,
    }

    # Save manifest to output dir.
    manifest_path = config.output_dir / "bubbleview_manifest.json"
    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2)
    logger.info("Saved BubbleView manifest: %s (%d stimuli)", manifest_path, len(stimuli))

    return manifest
