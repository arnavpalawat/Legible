"""Build the three "seen so far" masks for the spotlight prototype.

Run:  .venv/bin/python human/prototype/build_masks.py

Inside the banner the mask comes from the sample Foveacast overlays. Everywhere
else it is SIMULATED (hand-placed blobs), because we only have gaze for that
one section. Masks are cumulative: what is seen by 3s includes what was seen by 1s.
"""

from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

HERE = Path(__file__).parent
SAMPLES = HERE.parent / "assets" / "sample"
PAGE_W, PAGE_H = 1280, 800  # size of page.png
W, H = PAGE_W // 2, PAGE_H // 2  # masks are smooth, so half resolution is enough
BANNER = (460, 55, 1100, 269)  # banner box in page.png pixels

# Simulated gaze outside the banner: (x, y, sigma_x, sigma_y, strength) in page pixels.
SIMULATED = {
    "1s": [(525, 268, 50, 45, 0.7), (670, 343, 150, 20, 0.3)],
    "3s": [(670, 343, 190, 24, 0.9), (525, 268, 55, 50, 0.85), (540, 373, 70, 14, 0.45),
           (66, 28, 55, 18, 0.4), (130, 82, 110, 20, 0.3)],
    "7s": [(760, 410, 280, 24, 0.75), (780, 521, 280, 20, 0.45), (130, 82, 120, 22, 0.55),
           (70, 140, 60, 16, 0.4), (66, 28, 60, 20, 0.5), (780, 650, 180, 50, 0.25),
           (1057, 345, 26, 16, 0.12)],
}


def banner_heat(window: str) -> np.ndarray:
    """Recover heat from a baked overlay: the warm palette adds red long before blue."""
    rgb = np.asarray(Image.open(SAMPLES / f"hero_{window}.png").convert("RGB"), dtype=float)
    heat = np.clip(rgb[..., 0] - rgb[..., 2], 0, None)
    x0, y0, x1, y1 = (v // 2 for v in BANNER)
    img = Image.fromarray((heat / heat.max() * 255).astype(np.uint8))
    img = img.filter(ImageFilter.GaussianBlur(4)).resize((x1 - x0, y1 - y0), Image.BICUBIC)
    out = np.zeros((H, W))
    out[y0:y1, x0:x1] = np.asarray(img, dtype=float) / 255
    return out / out.max()


ys, xs = np.mgrid[0:H, 0:W]
seen = np.zeros((H, W))
for window, blobs in SIMULATED.items():
    heat = banner_heat(window)
    for x, y, sx, sy, k in blobs:
        heat = np.maximum(heat, k * np.exp(-(((xs - x / 2) / (sx / 2)) ** 2 + ((ys - y / 2) / (sy / 2)) ** 2) / 2))
    seen = np.maximum(seen, heat)
    alpha = (np.clip(seen, 0, 1) ** 0.7 * 255).astype(np.uint8)
    rgba = np.dstack([np.full((H, W, 3), 255, np.uint8), alpha])
    Image.fromarray(rgba, "RGBA").save(HERE / f"mask_{window}.png")
    print(window, "mean alpha", round(float(alpha.mean()) / 255, 3))
