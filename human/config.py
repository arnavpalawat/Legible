"""Shared constants for the human benchmarker pipeline."""

from pathlib import Path

# --- TRIBE v2 ---
TRIBE_CHECKPOINT = "facebook/tribev2"
CACHE_DIR = Path("./cache")

# --- Capture ---
DEFAULT_VIEWPORT = (1280, 800)
SCROLL_SPEED_PX_PER_SEC = 300
PAUSE_DURATION_SEC = 1.5
NETWORK_IDLE_TIMEOUT_MS = 10_000
SCROLL_LOG_INTERVAL_MS = 100

# --- Analysis ---
# Number of cortical vertices in fsaverage5 surface
N_VERTICES = 20_484
N_VERTICES_PER_HEMI = 10_242

# Engagement: sections with mean engagement below (page_mean - WEAK_THRESHOLD * page_std)
# are flagged as weak spots.
WEAK_THRESHOLD_SIGMA = 1.0

# Score normalization range
SCORE_MIN = 0
SCORE_MAX = 100

# --- Visualization ---
ENGAGEMENT_COLORMAP = "RdYlGn"  # red (low) → yellow → green (high)
BRAIN_COLORMAP = "cold_hot"
FIGURE_DPI = 150

# --- Output directories (relative to pipeline working dir) ---
OUTPUT_DIR = Path("./output")
CAPTURES_DIR = OUTPUT_DIR / "captures"
PREDICTIONS_DIR = OUTPUT_DIR / "predictions"
REPORTS_DIR = OUTPUT_DIR / "reports"
