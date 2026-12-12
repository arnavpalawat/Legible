#!/usr/bin/env bash
# One-shot setup after cloning this repo.
#
# Usage:
#   chmod +x setup.sh && ./setup.sh
#
# What it does:
#   1. Creates a Python venv at .venv
#   2. Installs all Python deps (human pipeline + UI + server)
#   3. Installs Playwright browsers
#   4. Pre-downloads Foveacast ONNX models
#   5. Installs Node deps (MCP + assistant)
#   6. Copies .env.example → .env.local if missing
#   7. Prints next steps
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$REPO_DIR"

echo "=== Legible · Project Setup ==="
echo ""

# ----- Python venv -----
if [ ! -d ".venv" ]; then
    echo "[1/7] Creating Python virtual environment..."
    python3 -m venv .venv
else
    echo "[1/7] Python venv already exists."
fi

source .venv/bin/activate
echo "     Using Python: $(python3 --version) at $(which python3)"

# ----- Python deps -----
echo "[2/7] Installing Python dependencies..."
pip install --upgrade pip -q

# Core pipeline
pip install -q \
    "playwright>=1.40" \
    "Pillow>=10.0" \
    "httpx>=0.25" \
    "onnxruntime>=1.16" \
    "scipy>=1.10" \
    "numpy>=1.24" \
    "nibabel>=5.0" \
    "nilearn>=0.10" \
    "matplotlib>=3.7" \
    "python-dotenv>=1.0" \
    "certifi"

# UI
pip install -q "streamlit>=1.50"

# Server (for remote TRIBE inference)
pip install -q "fastapi" "uvicorn[standard]"

# Testing
pip install -q "pytest>=7.0" "pytest-asyncio>=0.23"

# Optional: anthropic SDK for Claude-powered diagnoses
pip install -q "anthropic>=0.39" 2>/dev/null || true

echo "     Installed $(pip list --format=columns 2>/dev/null | wc -l | tr -d ' ') packages."

# ----- Playwright browsers -----
echo "[3/7] Installing Playwright browsers (Chromium)..."
python3 -m playwright install chromium --with-deps 2>/dev/null || \
    python3 -m playwright install chromium

# ----- Foveacast models -----
echo "[4/7] Pre-downloading Foveacast ONNX models..."
python3 -c "
from human.inference.foveacast_runner import FoveacastRunner
runner = FoveacastRunner()
print('     Foveacast models cached at ~/.cache/foveacast/')
" 2>&1 || echo "     WARNING: Foveacast download failed — will retry on first run."

# ----- Node deps -----
echo "[5/7] Installing Node.js dependencies..."
if command -v npm &>/dev/null; then
    npm install --silent 2>/dev/null || npm install
else
    echo "     npm not found — skipping Node deps (MCP + assistant)."
fi

# ----- .env.local -----
echo "[6/7] Checking environment file..."
if [ ! -f ".env.local" ]; then
    cp .env.example .env.local
    echo "     Created .env.local from .env.example — fill in your API keys."
else
    echo "     .env.local already exists."
fi

# ----- Summary -----
echo "[7/7] Done!"
echo ""
echo "=== Setup Complete ==="
echo ""
echo "Next steps:"
echo "  1. Fill in API keys in .env.local"
echo "  2. Run the demo:"
echo "       source .venv/bin/activate"
echo "       streamlit run human/app.py"
echo ""
echo "Optional — remote TRIBE on H200:"
echo "  3. On the GPU machine:"
echo "       bash scripts/deploy_tribe_server.sh"
echo "       ngrok http 8000"
echo "  4. Set TRIBE_SERVER_URL in .env.local to the ngrok URL"
echo ""
