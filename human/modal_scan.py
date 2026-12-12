"""Run the human pipeline (Layers 1-6 of human/app.py) headlessly on Modal.

    .venv/bin/modal run human/modal_scan.py --urls "https://a.whop.site/,https://b.whop.site/" \
        --out test_output/human_scans [--real-tribe-url https://a.whop.site/]

Each URL gets its own CPU container (never the Mac): Playwright capture at 1280x800
(``human.capture.browser``), Foveacast saliency (ONNX, CPU), Layer 3 brain composites,
Layer 4 scroll analysis, Layer 5 compilation, Layer 6 ``build_scan_result``. Writes, per host,
``<out>/<host>/``: ``scan_result.json``, ``screenshot.png``, ``fullpage_overlay_3s.png``,
``crops/crop_NNN.png`` + ``heatmaps/section_NNN_3s.png``, ``human_findings.json`` (only when
``human.findings`` is importable) and ``log.txt``.

Layer 3 is synthetic unless ``--real-tribe-url`` names the URL: then that scan sends the
scroll video to ``tribe_predict`` on an 80 GB GPU, which runs the official TRIBE v2 package
(``facebookresearch/tribev2``, weights ``facebook/tribev2``). If that fails for any reason the
scan falls back to the same synthetic data as human/app.py and ``meta.tribe_real`` stays false
(``meta.tribe_error`` says why). Synthetic brain data is never labelled real.
"""

from __future__ import annotations

import os
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
TRIBE_GPU = "H100"  # 80 GB; TRIBE v2 needs ~30 GB
_IGNORE = ["**/__pycache__", "**/.venv", "**/test_output", "notebooks", "research", "tests"]


def _bake_hcp_mmp1_fsaverage5() -> None:
    """Image build step: HCP-MMP1 labels on fsaverage5, in human.analysis.atlas's cache format.
    fsaverage5's 10,242 vertices per hemisphere are the first 10,242 vertices of fsaverage
    (icosahedral subdivision), so slicing the fsaverage labels is the exact resampling."""
    import urllib.request

    import nibabel as nib
    import numpy as np

    base = "https://s3-eu-west-1.amazonaws.com/pfigshare-u-files"
    out = Path("/root/.cache/legible/atlases/hcp_mmp1_fsaverage5")
    out.mkdir(parents=True, exist_ok=True)
    names = None
    for hemi, fid in (("lh", 5528816), ("rh", 5528819)):
        annot = Path(f"/tmp/{hemi}.HCPMMP1.annot")
        urllib.request.urlretrieve(f"{base}/{fid}/{hemi}.HCPMMP1.annot", annot)
        labels, _ctab, hemi_names = nib.freesurfer.read_annot(str(annot))
        np.save(out / f"{hemi}.annot.npy", labels[:10_242].astype(np.int32))
        if hemi == "lh":  # build_composite_masks matches lh names, strips the L_/R_ prefix
            names = [n.decode() if isinstance(n, bytes) else n for n in hemi_names]
    (out / "labels.txt").write_text("\n".join(names))

scan_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg")
    .pip_install(
        "playwright==1.66.0", "pillow", "numpy", "scipy", "onnxruntime", "nibabel", "nilearn",
        "matplotlib", "python-dotenv", "httpx", "certifi",
    )
    .run_commands("playwright install --with-deps chromium")
    # Bake the Foveacast models and the HCP-MMP1 atlas into the image. human.analysis.atlas
    # cannot build HCP-MMP1 itself (its annot URL 404s, and its fsaverage->fsaverage5 resampling
    # reads nilearn's GIFTI meshes as FreeSurfer surfaces), and its Schaefer fallback leaves
    # attention, engagement and decision with zero vertices. So we write the cache it reads
    # first (ATLAS_CACHE_DIR/hcp_mmp1_fsaverage5) from the Mills 2016 fsaverage annots (figshare
    # 3498446, the files MNE's fetch_hcp_mmp_parcellation uses).
    .run_commands(
        "mkdir -p /root/.cache/foveacast",
        *[f"python -c \"import urllib.request as u; u.urlretrieve('{url}', '{dst}')\""
          for url, dst in [
              (f"https://github.com/khawkins98/foveacast-training/releases/download/v0.2.0/"
               f"foveacast-v3-{w}-int8.onnx", f"/root/.cache/foveacast/foveacast-v3-{w}-int8.onnx")
              for w in ("1s", "3s", "7s")
          ]],
    )
    .run_function(_bake_hcp_mmp1_fsaverage5)
    .add_local_dir(ROOT / "human", "/root/repo/human", ignore=_IGNORE)
    .add_local_dir(ROOT / "suggest", "/root/repo/suggest", ignore=_IGNORE)
)

tribe_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git")
    .pip_install("git+https://github.com/facebookresearch/tribev2", "pillow",
                 # human.capture's package __init__ imports these (no browser is launched here)
                 "playwright==1.66.0", "python-dotenv", "httpx")
    .env({"HF_HOME": "/cache/hf"})
    .add_local_dir(ROOT / "human", "/root/repo/human", ignore=_IGNORE)
)

cache = modal.Volume.from_name("brain-hf-cache", create_if_missing=True)
app = modal.App("human-scan")


def _hf_secret() -> list[modal.Secret]:
    """The local HF token (TRIBE's text encoder, LLaMA 3.2, is gated), sent as an ephemeral
    Modal secret at run time and never written to the repo. Always exactly one secret, so the
    function's dependency list is the same locally and in the container."""
    tok = os.environ.get("HF_TOKEN", "")
    p = Path.home() / ".cache" / "huggingface" / "token"
    if modal.is_local() and not tok and p.exists():
        tok = p.read_text().strip()
    return [modal.Secret.from_dict({"HF_TOKEN": tok})]


# ---------------------------------------------------------------------------
# Layer 3 on GPU: official TRIBE v2
# ---------------------------------------------------------------------------


@app.function(image=tribe_image, gpu=TRIBE_GPU, volumes={"/cache": cache}, secrets=_hf_secret(),
              timeout=40 * 60)
def tribe_predict(screenshot: bytes, scroll_log: list[list[float]]) -> dict:
    """Predict cortical responses to the scroll video. Returns {"vertices": npy bytes,
    "timestamps": [...]} (timestamps in the repo's convention: stimulus time + hemodynamic
    delay) or {"error": "..."}."""
    import io
    import subprocess
    import sys
    import traceback

    sys.path.insert(0, "/root/repo")
    try:
        import numpy as np
        import pandas as pd
        from human.capture.models import CaptureResult, ScrollEntry
        from human.config import HEMODYNAMIC_DELAY
        from human.inference.video_prep import normalize_video
        from tribev2.demo_utils import TribeModel, get_audio_and_text_events

        work = Path("/tmp/tribe")
        work.mkdir(parents=True, exist_ok=True)
        (work / "screenshot.png").write_bytes(screenshot)
        cap = CaptureResult(
            url="", screenshot_path=work / "screenshot.png", video_path=None,
            scroll_log=[ScrollEntry(timestamp_ms=int(t), scroll_y=float(y)) for t, y in scroll_log],
            sections=[], elements=[], crops=[],
        )
        video, _ = normalize_video(cap, work)  # pans the screenshot along the scroll log
        # Silent audio track so TRIBE's audio branch has a stream; no speech, so we skip the
        # whisperx transcription step (audio_only=True) instead of transcribing silence.
        muxed = work / "tribe_av.mp4"
        subprocess.run(["ffmpeg", "-y", "-i", str(video), "-f", "lavfi", "-i",
                        "anullsrc=channel_layout=mono:sample_rate=16000", "-shortest",
                        "-c:v", "copy", "-c:a", "aac", str(muxed)], check=True, capture_output=True)

        model = TribeModel.from_pretrained("facebook/tribev2", cache_folder="/cache/tribev2")
        events = get_audio_and_text_events(pd.DataFrame([{
            "type": "Video", "filepath": str(muxed), "start": 0,
            "timeline": "default", "subject": "default",
        }]), audio_only=True)
        preds, segments = model.predict(events=events, verbose=False)
        starts = [float(s.start) for s in segments]  # no silent fallback: a missing start fails the call
        buf = io.BytesIO()
        np.save(buf, np.asarray(preds, dtype=np.float32))
        cache.commit()
        return {"vertices": buf.getvalue(),
                "timestamps": [t + HEMODYNAMIC_DELAY for t in starts],
                "shape": list(np.asarray(preds).shape)}
    except Exception as e:  # noqa: BLE001 - any failure means synthetic fallback
        return {"error": f"{type(e).__name__}: {e}\n{traceback.format_exc()[-3000:]}"}


# ---------------------------------------------------------------------------
# Layers 1-6 on CPU
# ---------------------------------------------------------------------------


async def _capture(url: str, out_dir: Path):
    """Layer 1, as human/app.py does it, through human.capture.browser (1280x800)."""
    from human.capture.browser import browser_context
    from human.capture.crops import capture_screenshot, generate_section_crops
    from human.capture.elements import extract_interactive_elements
    from human.capture.scroll import smooth_scroll
    from human.capture.sections import extract_sections

    async with browser_context(headless=True) as (_browser, page):
        await page.goto(url, wait_until="networkidle", timeout=60_000)
        sections = await extract_sections(page)
        elements = await extract_interactive_elements(page, sections)
        scroll_log, _video, _sticky_header_px = await smooth_scroll(page, out_dir)
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(300)
        ss_path = await capture_screenshot(page, out_dir)
    crops = generate_section_crops(ss_path, sections, out_dir / "crops")
    return ss_path, sections, elements, crops, scroll_log


def _layer3(sections, elements, scroll_log, ss_path, real_tribe: bool, log,
            saliency_results=None) -> dict:
    """Layer 3: human/app.py's _run_tribe_pipeline, with TRIBE on the GPU function.

    When *saliency_results* are provided and TRIBE is unavailable, uses
    saliency-conditioned composites (SYNTHETIC_CALIBRATED).
    """
    import io
    import zlib

    import numpy as np
    from human.analysis.composites import compute_section_means, extract_composites, log_composite_snr
    from human.analysis.confidence import compute_scroll_speeds, estimate_timestep_confidence
    from human.analysis.consumer_behavior import analyze_consumer_behavior
    from human.analysis.section_mapper import map_timesteps_to_sections
    from human.analysis.synthetic_brain import (
        generate_saliency_conditioned_composites,
        generate_random_fallback,
    )
    from human.analysis.weak_moments import detect_weak_moments
    from human.config import FSAVERAGE5_TOTAL_VERTICES, DataQuality, DataQualityInfo, TribePrediction

    try:
        from human.analysis.atlas import build_composite_masks, load_atlas
        atlas = load_atlas()
        masks = build_composite_masks(atlas)
        log(f"atlas {atlas.name}: composite vertices {({k: int(v.sum()) for k, v in masks.items()})}")
    except Exception as e:  # noqa: BLE001
        log(f"atlas unavailable: {e}")
        masks = None

    preds, used_real, tribe_error = None, False, None
    if real_tribe:
        if masks is None:
            tribe_error = "atlas unavailable, so TRIBE output could not be reduced to composites"
        else:
            log("Layer 3: calling tribe_predict on GPU")
            got = tribe_predict.remote(ss_path.read_bytes(),
                                       [[e.timestamp_ms, e.scroll_y] for e in scroll_log])
            if "error" in got:
                tribe_error = got["error"]
                log(f"TRIBE failed, synthetic fallback:\n{tribe_error}")
            else:
                verts = np.load(io.BytesIO(got["vertices"]))
                if verts.ndim == 2 and verts.shape[1] == FSAVERAGE5_TOTAL_VERTICES and len(verts):
                    preds = TribePrediction(vertices=verts.astype(np.float32),
                                            timestamps=np.asarray(got["timestamps"], dtype=np.float32))
                    used_real = True
                    log(f"TRIBE real: {verts.shape}")
                else:
                    tribe_error = f"unexpected TRIBE output shape {verts.shape}"
                    log(tribe_error)

    if preds is None:
        # Synthetic fallback: saliency-conditioned or random.
        T = max(10, len(scroll_log) // 10) if scroll_log else 15
        seed = zlib.crc32(str(sections)[:50].encode())

        if saliency_results:
            timeseries = generate_saliency_conditioned_composites(
                saliency_results, sections, T, seed=seed,
            )
            brain_quality = DataQuality.SYNTHETIC_CALIBRATED
            log("Using saliency-conditioned synthetic brain composites")
        else:
            timeseries = generate_random_fallback(T, seed=seed)
            brain_quality = DataQuality.SYNTHETIC_RANDOM
            log("Using random synthetic brain composites")

        # Minimal TribePrediction for section assignment.
        timestamps = np.asarray(timeseries.timestamps, dtype=np.float32)
        preds = TribePrediction(
            vertices=np.zeros((T, FSAVERAGE5_TOTAL_VERTICES), dtype=np.float32),
            timestamps=timestamps,
        )
        if masks is None:
            rng = np.random.default_rng(seed)
            masks = {}
            for name in ("attention", "engagement", "reward", "decision"):
                m = np.zeros(FSAVERAGE5_TOTAL_VERTICES, dtype=np.bool_)
                m[rng.choice(FSAVERAGE5_TOTAL_VERTICES, 500, replace=False)] = True
                masks[name] = m

        section_assignments = map_timesteps_to_sections(preds, scroll_log, sections)
        scroll_speeds = compute_scroll_speeds(scroll_log, timestamps)
        confidence = estimate_timestep_confidence(scroll_speeds)
        section_means = compute_section_means(timeseries, section_assignments, confidence=confidence)
        weak_moments = detect_weak_moments(
            timeseries, section_assignments, confidence=confidence,
            data_quality=brain_quality,
        )
        snr_ratios = log_composite_snr(timeseries, section_assignments)
        report = analyze_consumer_behavior(timeseries, section_means, sections, elements, weak_moments)

        quality_info = DataQualityInfo(
            gaze=DataQuality.REAL_MODEL,
            brain=brain_quality,
            scroll=DataQuality.REAL_MODEL,
        )
        return {
            "timeseries": timeseries, "section_assignments": section_assignments,
            "section_means": section_means, "weak_moments": weak_moments, "report": report,
            "real_tribe": False, "tribe_error": tribe_error,
            "snr_ratios": snr_ratios, "confidence": confidence,
            "quality_info": quality_info,
        }

    # Real TRIBE path.
    timeseries = extract_composites(preds, masks)
    section_assignments = map_timesteps_to_sections(preds, scroll_log, sections)

    scroll_speeds = compute_scroll_speeds(scroll_log, np.asarray(preds.timestamps, dtype=np.float32))
    confidence = estimate_timestep_confidence(scroll_speeds)

    section_means = compute_section_means(timeseries, section_assignments, confidence=confidence)
    weak_moments = detect_weak_moments(timeseries, section_assignments, confidence=confidence)

    snr_ratios = log_composite_snr(timeseries, section_assignments)
    report = analyze_consumer_behavior(timeseries, section_means, sections, elements, weak_moments)

    quality_info = DataQualityInfo(
        gaze=DataQuality.REAL_MODEL,
        brain=DataQuality.REAL_MODEL,
        scroll=DataQuality.REAL_MODEL,
    )
    return {
        "timeseries": timeseries, "section_assignments": section_assignments,
        "section_means": section_means, "weak_moments": weak_moments, "report": report,
        "real_tribe": used_real, "tribe_error": tribe_error,
        "snr_ratios": snr_ratios, "confidence": confidence,
        "quality_info": quality_info,
    }


@app.function(image=scan_image, cpu=2.0, memory=4096, timeout=50 * 60)
def scan(url: str, real_tribe: bool = False) -> dict[str, bytes]:
    """Run Layers 1-6 for *url*; return {relative path: bytes} to write locally."""
    import asyncio
    import dataclasses
    import json
    import logging
    import sys
    import time
    import traceback

    sys.path.insert(0, "/root/repo")
    logging.basicConfig(level=logging.INFO)
    out = Path("/tmp/scan")
    out.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    t0 = time.time()

    def log(msg: str) -> None:
        lines.append(f"[{time.time() - t0:6.1f}s] {msg}")
        print(msg, flush=True)

    files: dict[str, bytes] = {}
    try:
        from human.analysis.behavior_profile import compile_behavior
        from human.analysis.saliency import analyze_all_sections
        from human.analysis.scroll import analyze_scroll_behavior
        from human.capture.models import CaptureResult
        from human.inference.foveacast_runner import FoveacastRunner
        from human.output.scan_result import _NumpyEncoder, build_scan_result, write_scan_result
        from human.visualization.heatmap import overlay_heatmap
        from human.visualization.page_overlay import save_fullpage_overlay
        from PIL import Image

        ss_path, sections, elements, crops, scroll_log = asyncio.run(_capture(url, out))
        log(f"Layer 1: {len(sections)} sections, {len(elements)} elements, "
            f"{len(crops)} crops, {len(scroll_log)} scroll entries")

        runner = FoveacastRunner()
        saliency_results = analyze_all_sections(crops, runner, elements)
        log(f"Layer 2: {len(saliency_results)} sections scored")

        tribe_data = _layer3(sections, elements, scroll_log, ss_path, real_tribe, log,
                             saliency_results=saliency_results)
        log(f"Layer 3: real_tribe={tribe_data['real_tribe']}")

        scroll_behaviors = analyze_scroll_behavior(scroll_log, sections)
        log(f"Layer 4: {len(scroll_behaviors)} sections with scroll data")

        compilation = compile_behavior(
            url=url, sections=sections, saliency_results=saliency_results,
            behavior_report=tribe_data["report"], scroll_behaviors=scroll_behaviors,
            weak_moments=tribe_data["weak_moments"], section_means=tribe_data["section_means"],
            quality_info=tribe_data.get("quality_info"),
        )
        log(f"Layer 5: human_score={compilation.human_score:.1f}")

        capture_result = CaptureResult(
            url=url, screenshot_path=ss_path, video_path=None,
            scroll_log=scroll_log, sections=sections, elements=elements, crops=crops,
        )
        result = build_scan_result(
            capture=capture_result, saliency_results=saliency_results, tribe_data=tribe_data,
            scroll_behaviors=scroll_behaviors, compilation=compilation,
            gpu_available=tribe_data["real_tribe"], tribe_real=tribe_data["real_tribe"],
            store=capture_result.whop_store,
            quality_info=tribe_data.get("quality_info"),
        )
        result["capture"]["screenshot_path"] = "screenshot.png"  # relative to scan_result.json
        if tribe_data["real_tribe"]:
            result["meta"]["tribe_stimulus"] = (
                "video only: full-page screenshot panned along the scroll log, silent audio, no text")
        if tribe_data["tribe_error"]:
            result["meta"]["tribe_error"] = tribe_data["tribe_error"][:2000]
        write_scan_result(result, out / "scan_result.json")
        files["scan_result.json"] = (out / "scan_result.json").read_bytes()
        files["screenshot.png"] = ss_path.read_bytes()
        log("Layer 6: scan_result.json written")

        try:
            from human.findings import findings_from_pipeline
        except ImportError as e:
            log(f"human.findings not importable ({e}); no human_findings.json")
        else:
            findings = findings_from_pipeline(
                url, sections, elements, saliency_results, None,
                tribe_timeseries=tribe_data["timeseries"],
                tribe_section_means=tribe_data["section_means"],
                tribe_section_assignments=tribe_data["section_assignments"],
                tribe_report=tribe_data["report"], tribe_real=tribe_data["real_tribe"],
            )
            files["human_findings.json"] = json.dumps(
                [dataclasses.asdict(f) for f in findings], indent=2, cls=_NumpyEncoder,
                ensure_ascii=False).encode()
            log(f"findings: {len(findings)}")

        try:  # cheap visuals: full-page 3s overlay, per-section crop + 3s heatmap
            save_fullpage_overlay(ss_path, sections, crops, saliency_results, runner,
                                  out / "fullpage_overlay_3s.png", window="3s")
            files["fullpage_overlay_3s.png"] = (out / "fullpage_overlay_3s.png").read_bytes()
            for crop in crops:
                img = Image.open(crop.crop_path)
                hm = overlay_heatmap(img, runner.predict(img, "3s"), alpha=0.5)
                hp = out / "heatmaps" / f"section_{crop.section_idx:03d}_3s.png"
                hp.parent.mkdir(exist_ok=True)
                hm.save(hp)
                files[f"heatmaps/{hp.name}"] = hp.read_bytes()
                files[f"crops/{crop.crop_path.name}"] = crop.crop_path.read_bytes()
        except Exception as e:  # noqa: BLE001 - visuals are optional
            log(f"visuals failed: {e}")
    except Exception:  # noqa: BLE001 - report per URL
        log(traceback.format_exc())
    files["log.txt"] = "\n".join(lines).encode()
    return files


def host_dir(url: str) -> str:
    from urllib.parse import urlsplit
    return urlsplit(url).netloc or url.replace("/", "_")


@app.local_entrypoint()
def main(urls: str, out: str = "test_output/human_scans", real_tribe_url: str = ""):
    """--urls is comma-separated; each URL scans in its own container, in parallel."""
    url_list = [u.strip() for u in urls.split(",") if u.strip()]
    args = [(u, bool(real_tribe_url) and u.rstrip("/") == real_tribe_url.rstrip("/"))
            for u in url_list]
    results = list(scan.starmap(args, return_exceptions=True))  # drain fully before writing
    for (u, _), files in zip(args, results):
        d = Path(out) / host_dir(u)
        d.mkdir(parents=True, exist_ok=True)
        if isinstance(files, Exception):
            (d / "log.txt").write_text(f"{type(files).__name__}: {files}")
            print(f"{u}: FAILED ({files})")
            continue
        for name, data in files.items():
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            (d / name).write_bytes(data)
        ok = "scan_result.json" in files
        print(f"{u} -> {d}: {'ok' if ok else 'FAILED, see log.txt'} ({len(files)} files)")
