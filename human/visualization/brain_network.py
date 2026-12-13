"""Brain network point-cloud renderer — matches the landing page (site/src/app.ts).

Generates a 10,086-point brain from ellipsoid surfaces, assigns each point to
one of four TRIBE regions, and colours them by composite activity: amber for
above-average, blue for below-average, grey for baseline.

The geometry is a faithful Python port of the WebGL brain in ``site/src/app.ts``,
so the static renders look like a frozen frame of the live 3D view.

Colours and background follow the web design system (web/src/index.css dark).

Usage::

    from human.visualization.brain_network import render_brain_network
    render_brain_network(timeseries, output_dir=Path("out"), t=5)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from human.config import CompositeName, CompositeTimeseries

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Design-system tokens (dark theme, web/src/index.css)
# ---------------------------------------------------------------------------
_BG = np.array([6, 6, 6], dtype=np.uint8)        # --bg
_GREY = np.array([176, 176, 184], dtype=np.float32)
_HOT = np.array([255, 138, 61], dtype=np.float32)   # --human / --heat
_COLD = np.array([96, 150, 255], dtype=np.float32)
_WHITE = np.array([226, 226, 232], dtype=np.float32)
_LINK = np.array([40, 40, 42], dtype=np.uint8)       # subtle dark lines

# Region names matching the TRIBE composites in order.
REGION_NAMES: list[str] = [
    "fronto-parietal",    # attention
    "lateral prefrontal", # engagement
    "visual",             # reward
    "orbitofrontal",      # decision
]

COMPOSITE_TO_REGION: dict[CompositeName, int] = {
    "attention": 0,
    "engagement": 1,
    "reward": 2,
    "decision": 3,
}

# ---------------------------------------------------------------------------
# Geometry — faithful port of site/src/app.ts lines 334-366
# ---------------------------------------------------------------------------

LAYERS = 6
SIDE = 41
PER = SIDE * SIDE
N = LAYERS * PER  # 10,086


@dataclass
class _Shape:
    c: list[float]
    r: list[float]
    share: float
    side: int
    hemi: bool = False
    part: str = ""


_SHAPES = [
    _Shape(c=[0, .06, .37], r=[1, .6, .4], share=.367, side=1, hemi=True),
    _Shape(c=[0, .06, -.37], r=[1, .6, .4], share=.367, side=-1, hemi=True),
    _Shape(c=[.2, -.34, .52], r=[.52, .2, .22], share=.065, side=1),
    _Shape(c=[.2, -.34, -.52], r=[.52, .2, .22], share=.065, side=-1),
    _Shape(c=[-.62, -.5, 0], r=[.32, .2, .48], share=.107, side=0, part="cerebellum"),
    _Shape(c=[-.3, -.74, 0], r=[.09, .3, .09], share=.029, side=0, part="stem"),
]


def _seeded_rng(seed: int = 11):
    """Deterministic PRNG matching the JS splitmix in show.html."""
    a = seed

    def rand():
        nonlocal a
        a = (a + 0x6D2B79F5) & 0xFFFFFFFF
        t = ((a ^ (a >> 15)) * (1 | a)) & 0xFFFFFFFF
        t = (t + ((t ^ (t >> 7)) * (61 | t) & 0xFFFFFFFF)) ^ t
        return ((t ^ (t >> 14)) & 0xFFFFFFFF) / 4294967296
    return rand


def _inside(shape: _Shape, p: list[float]) -> bool:
    return sum(((p[j] - shape.c[j]) / shape.r[j]) ** 2 for j in range(3)) < 0.9


def generate_brain_points(seed: int = 11) -> tuple[NDArray, NDArray]:
    """Generate the brain point cloud.

    Returns
    -------
    points : (N, 3) float32
        XYZ coordinates (x=front, y=up, z=side).
    regions : (N,) int32
        Region index 0-3, or -1 for unassigned.
    """
    rand = _seeded_rng(seed)
    pts: list[list[float]] = []
    regs: list[int] = []

    for s in _SHAPES:
        n_target = round(N * s.share)
        made = 0
        for _ in range(n_target * 30):
            if made >= n_target:
                break
            d = [rand() * 2 - 1, rand() * 2 - 1, rand() * 2 - 1]
            length = (d[0] ** 2 + d[1] ** 2 + d[2] ** 2) ** 0.5
            if length > 1 or length < 0.2:
                continue
            deep = s.hemi and rand() < 0.16
            k = (0.3 + rand() * 0.55 if deep else 1 - rand() * 0.05) / length
            p = [s.c[j] + d[j] * k * s.r[j] for j in range(3)]
            if s.hemi and p[1] < s.c[1] - 0.3:
                p[1] = s.c[1] - 0.3 + (p[1] - s.c[1] + 0.3) * 0.4
            if s.side and p[2] * s.side < 0.04:
                continue
            if not deep and any(o is not s and _inside(o, p) for o in _SHAPES):
                continue
            up = p[1] - s.c[1]
            region = -1
            if s.hemi:
                if p[0] < -0.58:
                    region = 2        # visual
                elif p[0] > 0.42:
                    region = 1 if up > -0.02 else 3  # lat-prefrontal / orbitofrontal
                elif up > 0.2:
                    region = 0        # fronto-parietal
            pts.append(p)
            regs.append(region)
            made += 1

    # Pad to exactly N points (rounding or shape exhaustion).
    while len(pts) < N:
        idx = int(rand() * len(pts)) % len(pts)
        pts.append(list(pts[idx]))
        regs.append(regs[idx])
    pts = pts[:N]
    regs = regs[:N]

    return np.array(pts, dtype=np.float32), np.array(regs, dtype=np.int32)


# Module-level cache for geometry and links (expensive to recompute).
_GEOM_CACHE: dict[int, tuple[NDArray, NDArray]] = {}
_LINK_CACHE: dict[int, list[tuple[int, int]]] = {}


def _cached_geometry(seed: int = 11) -> tuple[NDArray, NDArray]:
    """Return cached brain points, generating on first call."""
    if seed not in _GEOM_CACHE:
        _GEOM_CACHE[seed] = generate_brain_points(seed)
    return _GEOM_CACHE[seed]


def _cached_links(pts: NDArray, seed: int = 11, k: int = 3) -> list[tuple[int, int]]:
    """Return cached links, building on first call."""
    if seed not in _LINK_CACHE:
        _LINK_CACHE[seed] = _build_links(pts, k)
    return _LINK_CACHE[seed]


# ---------------------------------------------------------------------------
# Nearest-neighbor links (port of show.html lines 379-401)
# ---------------------------------------------------------------------------

def _build_links(pts: NDArray, k: int = 3) -> list[tuple[int, int]]:
    """Find k nearest neighbors per point using spatial bucketing."""
    n = len(pts)
    buckets: dict[int, list[int]] = {}

    def slot(x, y, z):
        return int(x * 10) + 32 + (int(y * 10) + 32) * 64 + (int(z * 10) + 32) * 4096

    for i in range(n):
        key = slot(pts[i, 0], pts[i, 1], pts[i, 2])
        buckets.setdefault(key, []).append(i)

    edges: set[tuple[int, int]] = set()
    for i in range(n):
        best = [(0.01, -1)] * k
        for dx in range(-1, 2):
            for dy in range(-1, 2):
                for dz in range(-1, 2):
                    key = slot(
                        pts[i, 0] + dx * 0.1,
                        pts[i, 1] + dy * 0.1,
                        pts[i, 2] + dz * 0.1,
                    )
                    for j in buckets.get(key, []):
                        if j == i:
                            continue
                        d = float(np.sum((pts[i] - pts[j]) ** 2))
                        if d < best[-1][0]:
                            best[-1] = (d, j)
                            best.sort()
        for _, j in best:
            if j < 0:
                continue
            edge = (min(i, j), max(i, j))
            edges.add(edge)
    return list(edges)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def _heat_color(heat: float) -> NDArray:
    """Blend grey→hot (heat>0) or grey→cold (heat<0). heat in [-1, 1]."""
    target = _HOT if heat >= 0 else _COLD
    return _GREY + (target - _GREY) * min(abs(heat), 1.0)


def _project(pts: NDArray, yaw: float = -0.55, pitch: float = 0.16,
             scale: float = 280.0, cx: float = 0, cy: float = 0,
             ) -> tuple[NDArray, NDArray]:
    """Simple perspective projection matching show.html's view().

    Returns (screen_xy (N,2), depth (N,)).
    """
    cos_y, sin_y = np.cos(yaw), np.sin(yaw)
    cos_p, sin_p = np.cos(pitch), np.sin(pitch)
    x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
    x1 = x * cos_y + z * sin_y
    z1 = z * cos_y - x * sin_y
    depth = y * sin_p + z1 * cos_p
    y1 = y * cos_p - z1 * sin_p
    k = 4.2 / np.maximum(1.0, 4.2 - depth)
    sx = cx + x1 * scale * k
    sy = cy - y1 * scale * k
    return np.stack([sx, sy], axis=1), depth


def render_brain_network(
    timeseries: CompositeTimeseries | None = None,
    t: int | None = None,
    heat: dict[int, float] | None = None,
    output_path: Path | str | None = None,
    width: int = 1280,
    height: int = 800,
    yaw: float = -0.55,
    pitch: float = 0.16,
    show_links: bool = True,
    title: str | None = None,
    seed: int = 11,
) -> NDArray[np.uint8]:
    """Render the brain network as a static image.

    Accepts TRIBE data in two ways:

    1. ``timeseries`` + ``t``: reads composite values at timestep *t* and maps
       each composite to its region (attention→fronto-parietal, etc.).
    2. ``heat``: a dict mapping region index (0-3) to a heat value in [-1, 1]
       where +1 = fully amber (above average), -1 = fully blue (below).

    If neither is given, renders the brain in neutral grey (baseline).

    Parameters
    ----------
    output_path:
        If given, saves the image as PNG and returns the pixel array.
    width, height:
        Image dimensions in pixels.
    yaw, pitch:
        Camera rotation in radians.
    show_links:
        Whether to draw the nearest-neighbor links.
    title:
        Optional title text at the top.

    Returns
    -------
    (H, W, 3) uint8 RGB array.
    """
    from PIL import Image, ImageDraw, ImageFont

    # Build geometry (cached across calls).
    pts, regions = _cached_geometry(seed)
    n_pts = len(pts)

    # Resolve heat values per region from TRIBE timeseries.
    heat_arr = np.zeros(5, dtype=np.float32)  # index 0 = unassigned, 1-4 = regions
    if heat is not None:
        for reg, val in heat.items():
            heat_arr[reg + 1] = val
    elif timeseries is not None:
        t_idx = t if t is not None else 0
        for comp_name, reg_idx in COMPOSITE_TO_REGION.items():
            arr = np.asarray(getattr(timeseries, comp_name), dtype=np.float32)
            t_idx_clamped = max(0, min(t_idx, len(arr) - 1))
            val = float(arr[t_idx_clamped])
            heat_arr[reg_idx + 1] = max(-1.0, min(1.0, val / 2.0))

    # Project to screen space.
    screen, depth = _project(pts, yaw, pitch, scale=min(width, height) * 0.35,
                             cx=width / 2, cy=height / 2)

    # Sort by depth (back to front) for painter's algorithm.
    order = np.argsort(-depth)

    # --- Vectorized per-point colour, alpha, brightness ---
    # Map region indices (-1..3) to heat_arr indices (0..4).
    reg_lookup = np.clip(regions + 1, 0, 4)  # -1 → 0, 0 → 1, etc.
    per_point_heat = heat_arr[reg_lookup]     # (N,)

    # Colour: blend grey→hot or grey→cold based on heat sign.
    abs_heat = np.abs(per_point_heat)[:, None]  # (N, 1)
    is_hot = (per_point_heat >= 0)[:, None]     # (N, 1)
    target = np.where(is_hot, _HOT[None, :], _COLD[None, :])  # (N, 3)
    colors = _GREY[None, :] + (target - _GREY[None, :]) * np.minimum(abs_heat, 1.0)  # (N, 3)

    # Alpha: depth-based fade (matches show.html shader).
    alpha = 0.3 + 0.7 * np.clip((depth + 1.1) / 2.2, 0, 1)  # (N,)

    # Brightness boost for active regions.
    brightness = np.where(
        regions >= 0,
        1.0 + 1.15 * np.abs(per_point_heat) * 0.4,
        1.0,
    )  # (N,)

    # Pre-compute final RGB for all points (blend with bg).
    bg_f = _BG.astype(np.float32)[None, :]  # (1, 3)
    final_rgb = np.clip(
        bg_f + (colors * brightness[:, None] - bg_f) * alpha[:, None],
        0, 255,
    ).astype(np.uint8)  # (N, 3)

    # Per-point screen sizes.
    base_size = max(1.5, min(width, height) / 500)
    k_persp = 4.2 / np.maximum(1.0, 4.2 - depth)
    sizes = base_size * k_persp * 0.9  # (N,)

    # Create image.
    img = Image.new("RGB", (width, height), tuple(_BG.tolist()))
    draw = ImageDraw.Draw(img)

    # Draw links first (behind points) — use cached links.
    if show_links:
        links = _cached_links(pts, seed, k=3)
        # Pre-compute link colours in bulk.
        link_arr = np.array(links, dtype=np.int32)  # (E, 2)
        la, lb = link_arr[:, 0], link_arr[:, 1]
        link_alpha = 0.2 * np.minimum(alpha[la], alpha[lb])
        link_rgb = np.clip(
            bg_f + (_LINK.astype(np.float32)[None, :] - bg_f) * link_alpha[:, None],
            0, 255,
        ).astype(np.uint8)
        for ei in range(len(links)):
            a, b = links[ei]
            xa, ya = float(screen[a, 0]), float(screen[a, 1])
            xb, yb = float(screen[b, 0]), float(screen[b, 1])
            if not (0 <= xa <= width and 0 <= ya <= height and
                    0 <= xb <= width and 0 <= yb <= height):
                continue
            draw.line([(xa, ya), (xb, yb)], fill=tuple(link_rgb[ei]), width=1)

    # Draw points (back to front) — the loop is unavoidable for PIL ellipse,
    # but all per-point math is already vectorized above.
    for idx in order:
        sx, sy = float(screen[idx, 0]), float(screen[idx, 1])
        if not (0 <= sx <= width and 0 <= sy <= height):
            continue
        sz = float(sizes[idx])
        draw.ellipse(
            [sx - sz, sy - sz, sx + sz, sy + sz],
            fill=tuple(final_rgb[idx]),
        )

    # Title.
    if title:
        try:
            font = ImageFont.truetype("Arial", size=max(16, height // 40))
        except OSError:
            font = ImageFont.load_default()
        draw.text((20, 16), title, fill=(254, 254, 254), font=font)

    # Save if requested.
    result = np.array(img)
    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(out))
        logger.info("Saved brain network render to %s.", out)

    return result


def render_brain_timeline(
    timeseries: CompositeTimeseries,
    output_dir: Path,
    n_frames: int = 8,
    width: int = 640,
    height: int = 400,
    seed: int = 11,
) -> list[Path]:
    """Render a series of brain network frames across the timeseries.

    Picks ``n_frames`` evenly spaced timepoints and renders each as a
    separate PNG, showing how the brain's activity pattern evolves.

    Returns list of saved PNG paths.
    """
    ts = np.asarray(timeseries.timestamps, dtype=np.float32)
    T = len(ts)
    if T == 0:
        return []

    indices = np.linspace(0, T - 1, n_frames, dtype=int)
    output_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []

    for frame_i, t_idx in enumerate(indices):
        t_sec = float(ts[t_idx])
        out = output_dir / f"brain_t{t_idx:04d}.png"
        render_brain_network(
            timeseries=timeseries,
            t=int(t_idx),
            output_path=out,
            width=width,
            height=height,
            title=f"t = {t_sec:.1f}s",
            seed=seed,
        )
        saved.append(out)

    logger.info("Rendered %d brain network frames to %s.", len(saved), output_dir)
    return saved


def render_brain_composite_snapshot(
    section_means: dict[int, dict[CompositeName, float]],
    section_idx: int,
    output_path: Path | str,
    width: int = 640,
    height: int = 400,
    seed: int = 11,
) -> NDArray[np.uint8]:
    """Render the brain for a single section's mean composite values.

    Useful for per-section brain thumbnails in reports.
    """
    means = section_means.get(section_idx, {})
    heat = {}
    for comp_name, reg_idx in COMPOSITE_TO_REGION.items():
        val = means.get(comp_name, 0.0)
        heat[reg_idx] = max(-1.0, min(1.0, val / 2.0))

    return render_brain_network(
        heat=heat,
        output_path=output_path,
        width=width,
        height=height,
        title=f"Section {section_idx}",
        seed=seed,
    )
