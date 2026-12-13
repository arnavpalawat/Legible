"""Run the agent brain on a Modal GPU (docs/agent-brain.md §11 step 5).

    modal run brain/modal_app.py --snapshot brain/fixtures/plans_snapshot.json \
        --task "Buy the cheapest way to get a year of access" --out out/brain_32b \
        [--ablate-task "Buy a plan"] [--k 5] [--scope auto|all|local] [--edits edits.json] [--contrast ref]

Uploads brain/ and human/, runs `python -m brain.run` on the GPU, and copies
everything it wrote back to --out: result.json, effect_map.png, the
screenshot (result.json's ``screenshot`` is relative to it) and log.txt
(stdout + stderr of the run, written even if the run fails). Model weights are cached in a Modal
volume so only the first run downloads them. Billed per second; the container
exits when the run ends. Outputs are also written to the volume under
brain-results/<stamp>-<name>-<n>; run with ``modal run --detach`` so a dropped
local connection does not stop the app, then fetch them with
``modal volume get brain-hf-cache brain-results/<...> <dir>``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
MODEL = "Qwen/Qwen2.5-32B-Instruct"
GPU = "H100"
BATCH_SIZE = 4

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch==2.15.0", "transformers==5.27.1", "accelerate", "numpy", "pillow", "playwright", "python-dotenv", "httpx", "huggingface_hub")
    .env({"HF_HOME": "/cache/hf"})
    .add_local_dir(ROOT / "brain", "/root/repo/brain", ignore=["**/__pycache__", "tests"])
    .add_local_dir(ROOT / "human", "/root/repo/human", ignore=["**/__pycache__", "**/.venv", "**/test_output"])
)
cache = modal.Volume.from_name("brain-hf-cache", create_if_missing=True)
app = modal.App("agent-brain", image=image)


@app.function(gpu=GPU, volumes={"/cache": cache}, timeout=60 * 60)
def run_brain(
    snapshot_json: str, screenshot: bytes, task: str, model: str, k: int, pairs: int,
    batch_size: int = BATCH_SIZE, ablate_task: str = "", scope: str = "auto", diagnose: int = 0, check_prefix: bool = False, run_name: str = "",
    edits_json: str = "", contrast: str = "",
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
        "--scope", scope,
    ]
    if ablate_task:
        cmd += ["--ablate-task", ablate_task]
    if diagnose:
        cmd += ["--diagnose", str(diagnose)]
    if check_prefix:
        cmd += ["--check-prefix"]
    if edits_json:
        (work / "edits.json").write_text(edits_json)
        cmd += ["--edits", str(work / "edits.json")]
    if contrast:
        cmd += ["--contrast", contrast]
    import time

    t0 = time.time()
    # Stream the run's output to the Modal log (progress is visible while it runs) and keep a copy.
    proc = subprocess.Popen(cmd, cwd="/root/repo", env={**os.environ, "PYTHONPATH": "/root/repo", "PYTHONUNBUFFERED": "1"},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    lines = []
    for line in proc.stdout:  # type: ignore[union-attr]
        print(line, end="", flush=True)
        lines.append(line)
    proc.wait()
    (work / "out" / "log.txt").write_text(
        f"$ {' '.join(cmd)}\nexit {proc.returncode}  wall {time.time() - t0:.0f}s\n\n--- stdout + stderr ---\n{''.join(lines)}"
    )
    files = {p.name: p.read_bytes() for p in (work / "out").iterdir() if p.is_file()}
    if run_name:  # also keep the outputs on the volume, so a dropped local client loses nothing
        keep = Path("/cache/brain-results") / run_name
        keep.mkdir(parents=True, exist_ok=True)
        for name, data in files.items():
            (keep / name).write_bytes(data)
    cache.commit()
    return files


@app.local_entrypoint()
def main(snapshot: str, task: str, out: str, model: str = MODEL, k: int = 5, pairs: int = 4,
         gpu: str = GPU, batch_size: int = BATCH_SIZE, ablate_task: str = "", scope: str = "auto",
         diagnose: int = 0, check_prefix: bool = False, edits: str = "", contrast: str = ""):
    """--task takes several tasks separated by " | "; each runs in its own container, in parallel."""
    import json

    snap_path = Path(snapshot).resolve()
    snap = json.loads(snap_path.read_text())
    shot = Path(snap.get("screenshot_path", ""))
    if not shot.is_absolute():
        shot = snap_path.parent / shot
    tasks = [t.strip() for t in task.split(" | ") if t.strip()]
    import time

    fn = run_brain.with_options(gpu=gpu)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    names = [f"{stamp}-{Path(out).parent.name or 'run'}-{n}" for n in range(len(tasks))]
    for nm in names:
        print(f"outputs also saved to volume brain-hf-cache at brain-results/{nm} "
              f"(fetch: modal volume get brain-hf-cache brain-results/{nm} <dir>)")
    edits_json = Path(edits).read_text() if edits else ""
    args = [(snap_path.read_text(), shot.read_bytes(), t, model, k, pairs, batch_size, ablate_task, scope, diagnose,
             check_prefix, nm, edits_json, contrast)
            for t, nm in zip(tasks, names)]
    for n, (t, files) in enumerate(zip(tasks, fn.starmap(args))):
        out_dir = Path(out) / (f"task{n}" if len(tasks) > 1 else "")
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "task.txt").write_text(t)
        for name, data in files.items():
            (out_dir / name).write_bytes(data)
        print(f"[{n}] {t}\n    -> {out_dir}: {sorted(files)}")
        if "result.json" not in files:
            print(f"    run failed; see {out_dir / 'log.txt'}")
