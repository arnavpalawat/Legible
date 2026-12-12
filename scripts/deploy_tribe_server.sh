#!/usr/bin/env bash
# Deploy the TRIBE v2 inference server on a GPU machine.
#
# Usage (on the GPU machine):
#   bash scripts/deploy_tribe_server.sh
#
# For UIUC ICRN JupyterHub, run this inside a terminal session on the H200.
# Then use ngrok or SSH tunnel to expose the port.
#
# Requirements: Python 3.10+, CUDA GPU, ~32GB VRAM
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
PORT="${TRIBE_SERVER_PORT:-8000}"

echo "=== TRIBE v2 Server Deployment ==="
echo "Project: $PROJECT_DIR"
echo "Port:    $PORT"

# Check GPU.
if command -v nvidia-smi &>/dev/null; then
    echo ""
    echo "GPU detected:"
    nvidia-smi --query-gpu=name,memory.total,memory.free --format=csv,noheader
    echo ""
else
    echo "WARNING: nvidia-smi not found. TRIBE requires a CUDA GPU."
fi

# Install dependencies.
echo "Installing dependencies..."
pip install -q fastapi uvicorn httpx torch transformers decord torchaudio

# Add project root to PYTHONPATH (no pyproject.toml in this repo).
cd "$PROJECT_DIR"
export PYTHONPATH="${PROJECT_DIR}:${PYTHONPATH:-}"

# Pre-download the TRIBE model (so startup doesn't block).
echo "Pre-downloading TRIBE v2 model (this may take a while on first run)..."
python3 -c "
from human.inference.tribe_runner import load_model
print('Model loaded successfully.')
" 2>&1 || echo "WARNING: Model pre-download failed. Server will download on first startup."

echo ""
echo "Starting TRIBE v2 server on port $PORT..."
echo "Health check: http://localhost:$PORT/health"
echo ""
echo "To expose via ngrok:  ngrok http $PORT"
echo "To expose via SSH:    ssh -R 8000:localhost:$PORT user@gateway"
echo ""

uvicorn human.server.tribe_server:app --host 0.0.0.0 --port "$PORT" --log-level info
