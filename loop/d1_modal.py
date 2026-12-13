"""Liquid AI d1-3B on Modal H100: a decision model for binary yes/no gates.

d1 is NOT a text generator. It reads input in a single forward pass and returns
typed answers (bool, choice, etc.) with zero output tokens via ``model.system_one()``.
This makes it extremely fast (<5ms per decision on H100) and cheap (~6.25 GB VRAM).

Usage (single decision):
    from loop.d1_modal import d1_decide
    result = d1_decide(text, {"veto": {"type": "bool", "instructions": "Should this be rejected?"}})
    # -> {"veto": True}

Usage (batch):
    from loop.d1_modal import d1_decide_batch
    results = d1_decide_batch([(text1, q1), (text2, q2)])
    # -> [{"veto": True}, {"veto": False}]
"""

from __future__ import annotations

import modal

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch", "transformers>=5.14", "accelerate", "numpy")
    .env({"HF_HOME": "/cache/hf"})
)

cache = modal.Volume.from_name("brain-hf-cache", create_if_missing=True)
app = modal.App("d1-guardrails", image=image)

MODEL_ID = "LiquidAI/d1-3B"


@app.cls(gpu="H100", volumes={"/cache": cache}, timeout=10 * 60,
         scaledown_window=5 * 60)
class D1:
    @modal.enter()
    def load(self):
        import torch
        from transformers import AutoModel

        self.model = AutoModel.from_pretrained(
            MODEL_ID,
            trust_remote_code=True,
            torch_dtype=torch.bfloat16,
            cache_dir="/cache/hf",
        ).to("cuda")
        self.model.compile(mode="reduce-overhead")

    @modal.method()
    def decide(self, text: str, questions: dict) -> dict:
        """Single decision: returns a dict of answers keyed by question name."""
        return self.model.system_one(text, questions)

    @modal.method()
    def decide_batch(self, batch: list[tuple[str, dict]]) -> list[dict]:
        """Batch decisions: each item is (text, questions). Returns list of answer dicts."""
        return self.model.system_one_batch(batch)

    @modal.method()
    def ping(self) -> bool:
        """No-op: calling it starts (and loads) a container."""
        return True


# ---------------------------------------------------------------------------
# Local-side helpers (manage the Modal app context)
# ---------------------------------------------------------------------------

def _d1() -> "D1":
    from loop.modal_shared import ensure_running  # noqa: PLC0415

    ensure_running(app)  # one shared app run per process: safe from parallel attempts
    return D1()


def d1_decide(text: str, questions: dict) -> dict:
    """Run a single D1 decision from the local side."""
    return _d1().decide.remote(text, questions)


def d1_decide_batch(batch: list[tuple[str, dict]]) -> list[dict]:
    """Run a batch of D1 decisions from the local side."""
    return _d1().decide_batch.remote(batch)


def d1_warm() -> None:
    """Start loading a D1 container without waiting."""
    _d1().ping.spawn()
