"""Run the brain's model tests (`pytest -m model`) on a Modal GPU, not locally.

    .venv/bin/modal run brain/modal_tests.py
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch==2.15.0", "transformers==5.27.1", "accelerate", "numpy", "pillow", "playwright",
                 "python-dotenv", "httpx", "huggingface_hub", "pytest", "pytest-asyncio")
    .env({"HF_HOME": "/cache/hf", "PYTHONPATH": "/root/repo"})
    .add_local_dir(ROOT / "brain", "/root/repo/brain", ignore=["**/__pycache__"])
    .add_local_dir(ROOT / "human", "/root/repo/human", ignore=["**/__pycache__", "**/.venv", "**/test_output"])
)
cache = modal.Volume.from_name("brain-hf-cache", create_if_missing=True)
app = modal.App("agent-brain-tests", image=image)


@app.function(gpu="L4", volumes={"/cache": cache}, timeout=30 * 60)
def model_tests(selector: str = "model") -> str:
    from huggingface_hub import snapshot_download

    snapshot_download("Qwen/Qwen2.5-0.5B-Instruct")  # tests skip if it isn't cached
    p = subprocess.run(["python", "-m", "pytest", "brain/tests", "-q", "-m", selector, "-p", "no:cacheprovider"],
                       cwd="/root/repo", capture_output=True, text=True)
    cache.commit()
    return p.stdout[-6000:] + p.stderr[-2000:]


@app.local_entrypoint()
def main(selector: str = "model"):
    print(model_tests.remote(selector))
