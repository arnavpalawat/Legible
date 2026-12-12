"""Run the agent brain on a Modal GPU (docs/agent-brain.md §11 step 5).

    modal run brain/modal_app.py --snapshot brain/fixtures/plans_snapshot.json \
        --task "Buy the cheapest way to get a year of access" --out out/brain_7b

Uploads brain/ and human/, runs `python -m brain.run` on the GPU, and copies
result.json and the PNGs back to --out. Model weights are cached in a Modal
volume so only the first run downloads them. Billed per second; the container
exits when the run ends.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
MODEL = "Qwen/Qwen2.5-7B-Instruct"
GPU = "L40S"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch", "transformers", "accelerate", "numpy", "pillow", "playwright", "python-dotenv", "httpx", "huggingface_hub")
    .env({"HF_HOME": "/cache/hf"})
    .add_local_dir(ROOT / "brain", "/root/repo/brain", ignore=["**/__pycache__", "tests"])
    .add_local_dir(ROOT / "human", "/root/repo/human", ignore=["**/__pycache__", "**/.venv", "**/test_output"])
)
cache = modal.Volume.from_name("brain-hf-cache", create_if_missing=True)
app = modal.App("agent-brain", image=image)


@app.function(gpu=GPU, volumes={"/cache": cache}, timeout=60 * 60)
def run_brain(
    snapshot_json: str, screenshot: bytes, task: str, model: str, k: int, pairs: int, batch_size: int = 16
) -> dict[str, bytes]:
    import json
    import os

    work = Path("/tmp/run")
    (work / "out").mkdir(parents=True, exist_ok=True)
    snap = json.loads(snapshot_json)
    (work / "shot.png").write_bytes(screenshot)
    snap["screenshot_path"] = "shot.png"  # relative to the JSON, as load_snapshot expects
    (work / "snap.json").write_text(json.dumps(snap))

    cmd = [
        "python", "-m", "brain.run", "--snapshot", str(work / "snap.json"), "--task", task,
        "--model", model, "--k", str(k), "--pairs", str(pairs),
        "--device", "cuda", "--dtype", "bfloat16", "--batch-size", str(batch_size), "--out", str(work / "out"),
    ]
    proc = subprocess.run(cmd, cwd="/root/repo", env={**os.environ, "PYTHONPATH": "/root/repo"},
                          capture_output=True, text=True)
    (work / "out" / "log.txt").write_text(proc.stdout + proc.stderr)
    cache.commit()
    return {p.name: p.read_bytes() for p in (work / "out").iterdir() if p.is_file()}


@app.local_entrypoint()
def main(snapshot: str, task: str, out: str, model: str = MODEL, k: int = 5, pairs: int = 4,
         gpu: str = GPU, batch_size: int = 16):
    """--task takes several tasks separated by " | "; each runs in its own container, in parallel."""
    import json

    snap_path = Path(snapshot).resolve()
    snap = json.loads(snap_path.read_text())
    shot = Path(snap.get("screenshot_path", ""))
    if not shot.is_absolute():
        shot = snap_path.parent / shot
    tasks = [t.strip() for t in task.split(" | ") if t.strip()]
    fn = run_brain.with_options(gpu=gpu)
    args = [(snap_path.read_text(), shot.read_bytes(), t, model, k, pairs, batch_size) for t in tasks]
    for n, (t, files) in enumerate(zip(tasks, fn.starmap(args))):
        out_dir = Path(out) / (f"task{n}" if len(tasks) > 1 else "")
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "task.txt").write_text(t)
        for name, data in files.items():
            (out_dir / name).write_bytes(data)
        print(f"[{n}] {t}\n    -> {out_dir}: {sorted(files)}")
