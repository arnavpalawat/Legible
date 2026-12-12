"""DEPRECATED: TRIBE v2 brain-encoding model — local GPU inference.

This module is no longer used at runtime. TRIBE v2 inference now runs on Modal
via ``human/modal_scan.py::tribe_predict``, which uses the official
``facebookresearch/tribev2`` package directly. See ``human/inference/modal_tribe.py``
for the thin client used by app.py and report.py.

This file is retained for reference only.

---

Original description:

Loads the facebook/tribev2 checkpoint from HuggingFace and predicts cortical
vertex activations (fsaverage5, 20,484 vertices) from video + optional audio.

Requires: torch, transformers, and ~28-32 GB GPU memory (H200 recommended).

TRIBE v2 architecture (Meta, Algonauts 2025 winner):
  - Vision:  V-JEPA 2 Giant → per-frame features
  - Language: LLaMA 3.2-3B → text/caption features
  - Audio:   Wav2Vec-BERT → audio features
  - Head:    Linear projection → (T, 20484) cortical vertices on fsaverage5

Reference: https://arxiv.org/html/2607.01400
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

from human.config import (
    HEMODYNAMIC_DELAY,
    TRIBE_CHECKPOINT,
    TRIBE_DEVICE,
    TRIBE_TR,
    TribePrediction,
)

logger = logging.getLogger(__name__)


class TribeModel:
    """Wrapper around the TRIBE v2 model for brain-encoding prediction."""

    def __init__(self, model: object, processor: object, device: str) -> None:
        self._model = model
        self._processor = processor
        self._device = device

    def predict(
        self,
        video_path: Path,
        audio_path: Path | None = None,
    ) -> TribePrediction:
        """Run TRIBE v2 inference on a video file.

        Parameters
        ----------
        video_path:
            H.264 video at 30fps, 1280x800. Use video_prep.normalize_video()
            to produce this from a capture result.
        audio_path:
            Optional 16kHz mono WAV. If None, audio encoder receives silence.

        Returns
        -------
        TribePrediction with:
            - vertices: (T, 20484) float32 — predicted cortical activation
            - timestamps: (T,) float32 — seconds, offset by hemodynamic delay
        """
        import torch

        logger.info("Running TRIBE v2 inference on %s", video_path)

        # Load and preprocess video frames.
        frames = self._load_video_frames(video_path)
        logger.info("Loaded %d frames from video.", len(frames))

        # Process through the model.
        with torch.no_grad():
            inputs = self._prepare_inputs(frames, audio_path)
            outputs = self._model(**inputs)

        # Extract vertex predictions.
        # TRIBE outputs predicted fMRI response per TR (1 volume per second).
        if hasattr(outputs, "predicted_vertices"):
            vertices = outputs.predicted_vertices.cpu().numpy()
        elif hasattr(outputs, "logits"):
            vertices = outputs.logits.cpu().numpy()
        else:
            # Fallback: assume first output tensor is the prediction.
            out_tensor = outputs[0] if isinstance(outputs, (tuple, list)) else outputs
            vertices = out_tensor.cpu().numpy()

        # Squeeze batch dimension if present.
        if vertices.ndim == 3 and vertices.shape[0] == 1:
            vertices = vertices[0]

        # vertices should be (T, 20484)
        T = vertices.shape[0]
        timestamps = np.arange(T, dtype=np.float32) * TRIBE_TR + HEMODYNAMIC_DELAY

        logger.info(
            "TRIBE prediction: %d timepoints, %d vertices, %.1f–%.1fs",
            T, vertices.shape[1] if vertices.ndim > 1 else 0,
            timestamps[0], timestamps[-1],
        )

        return TribePrediction(
            vertices=vertices.astype(np.float32),
            timestamps=timestamps,
            tr=TRIBE_TR,
        )

    def _load_video_frames(self, video_path: Path) -> list:
        """Load video frames as PIL images or numpy arrays."""
        try:
            import decord
            vr = decord.VideoReader(str(video_path))
            # Sample 1 frame per TR (1 per second at 30fps → every 30th frame).
            fps = vr.get_avg_fps()
            step = max(1, int(fps * TRIBE_TR))
            indices = list(range(0, len(vr), step))
            frames = vr.get_batch(indices).asnumpy()
            return list(frames)
        except ImportError:
            pass

        # Fallback: use opencv.
        try:
            import cv2
            cap = cv2.VideoCapture(str(video_path))
            fps = cap.get(cv2.CAP_PROP_FPS) or 30
            step = max(1, int(fps * TRIBE_TR))
            frames = []
            idx = 0
            while cap.isOpened():
                ret, frame = cap.read()
                if not ret:
                    break
                if idx % step == 0:
                    frames.append(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                idx += 1
            cap.release()
            return frames
        except ImportError:
            pass

        raise RuntimeError(
            "Neither decord nor opencv-python is installed. "
            "Install one of them: pip install decord or pip install opencv-python"
        )

    def _prepare_inputs(self, frames: list, audio_path: Path | None) -> dict:
        """Preprocess frames and audio into model inputs."""
        import torch

        # Use the processor if available (HuggingFace-style).
        if self._processor is not None:
            inputs = self._processor(
                videos=frames,
                return_tensors="pt",
            )
            # Add audio if available.
            if audio_path is not None:
                audio_inputs = self._load_audio(audio_path)
                if audio_inputs is not None:
                    inputs["audio_values"] = audio_inputs
            return {k: v.to(self._device) for k, v in inputs.items()}

        # Manual preprocessing fallback.
        # Stack frames as (1, T, C, H, W) tensor.
        frame_arrays = []
        for f in frames:
            if isinstance(f, np.ndarray):
                arr = f.astype(np.float32) / 255.0
            else:
                arr = np.array(f, dtype=np.float32) / 255.0
            if arr.ndim == 3 and arr.shape[2] == 3:
                arr = arr.transpose(2, 0, 1)  # HWC → CHW
            frame_arrays.append(arr)

        video_tensor = torch.tensor(
            np.stack(frame_arrays), dtype=torch.float32,
        ).unsqueeze(0).to(self._device)  # (1, T, C, H, W)

        inputs = {"pixel_values": video_tensor}

        if audio_path is not None:
            audio_inputs = self._load_audio(audio_path)
            if audio_inputs is not None:
                inputs["audio_values"] = audio_inputs.to(self._device)

        return inputs

    def _load_audio(self, audio_path: Path) -> object | None:
        """Load audio file as a torch tensor."""
        import torch

        try:
            import torchaudio
            waveform, sr = torchaudio.load(str(audio_path))
            # Resample to 16kHz if needed.
            if sr != 16000:
                resampler = torchaudio.transforms.Resample(sr, 16000)
                waveform = resampler(waveform)
            # Mono.
            if waveform.shape[0] > 1:
                waveform = waveform.mean(dim=0, keepdim=True)
            return waveform.unsqueeze(0)  # (1, 1, samples)
        except ImportError:
            pass

        try:
            import scipy.io.wavfile as wavfile
            sr, data = wavfile.read(str(audio_path))
            if data.dtype != np.float32:
                data = data.astype(np.float32) / 32768.0
            if data.ndim > 1:
                data = data.mean(axis=1)
            return torch.tensor(data, dtype=torch.float32).unsqueeze(0).unsqueeze(0)
        except Exception:
            logger.warning("Could not load audio from %s", audio_path)
            return None


def load_model(
    checkpoint: str = TRIBE_CHECKPOINT,
    device: str = TRIBE_DEVICE,
) -> TribeModel:
    """Load the TRIBE v2 model from HuggingFace.

    Downloads ~30 GB of weights on first call. Requires an H200 (80 GB VRAM)
    or equivalent GPU.
    """
    import torch

    logger.info("Loading TRIBE v2 from %s on %s", checkpoint, device)

    if not torch.cuda.is_available() and device == "cuda":
        logger.warning("CUDA not available — falling back to CPU (will be very slow).")
        device = "cpu"

    # Try HuggingFace transformers auto-loading first.
    try:
        from transformers import AutoModel, AutoProcessor

        processor = AutoProcessor.from_pretrained(checkpoint, trust_remote_code=True)
        model = AutoModel.from_pretrained(
            checkpoint,
            trust_remote_code=True,
            torch_dtype=torch.float16 if device == "cuda" else torch.float32,
        ).to(device).eval()

        logger.info("TRIBE v2 loaded via AutoModel. Device: %s", device)
        return TribeModel(model, processor, device)

    except Exception as e:
        logger.warning("AutoModel loading failed (%s), trying manual load...", e)

    # Fallback: try loading as a custom model with from_pretrained.
    try:
        from transformers import AutoConfig

        config = AutoConfig.from_pretrained(checkpoint, trust_remote_code=True)
        model_class = config.auto_map.get("AutoModel")
        if model_class:
            from transformers import AutoModel
            model = AutoModel.from_config(config).to(device).eval()
            logger.info("TRIBE v2 loaded via config auto_map. Device: %s", device)
            return TribeModel(model, None, device)
    except Exception as e2:
        logger.warning("Config-based loading also failed: %s", e2)

    raise RuntimeError(
        f"Could not load TRIBE v2 from {checkpoint}. "
        "Ensure you have torch, transformers, and sufficient GPU memory (~30 GB). "
        "You may need to run: huggingface-cli login"
    )
