"""Qwen-on-Modal critic: replaces ClaudeCritic with Qwen 2.5-32B-Instruct running on a Modal H100.

Same prompt and verdict format as the Claude critic (loop/critic.py), but runs entirely on Modal GPU
instead of using `claude -p`. Weights are cached in the brain-hf-cache volume.

Usage:
    from loop.qwen_critic import QwenCritic
    critic = QwenCritic()
    verdict = critic.review(page_text, edits)
"""

from __future__ import annotations

import sys
from pathlib import Path

import modal

ROOT = Path(__file__).resolve().parent.parent
_IGNORE = ["**/__pycache__", "**/.venv", "**/test_output", "notebooks", "research", "tests", "web", "viz"]

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch==2.15.0", "transformers==5.27.1", "accelerate", "numpy")
    .env({"HF_HOME": "/cache/hf"})
    .add_local_dir(ROOT / "loop", "/root/repo/loop", ignore=_IGNORE)
)

cache = modal.Volume.from_name("brain-hf-cache", create_if_missing=True)
app = modal.App("qwen-critic", image=image)

MODEL = "Qwen/Qwen2.5-32B-Instruct"


@app.function(gpu="H100", volumes={"/cache": cache}, timeout=10 * 60)
def run_critic(system_prompt: str, user_prompt: str, model: str = MODEL) -> str:
    """Run a single critic prompt through Qwen and return the raw text output."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(model, cache_dir="/cache/hf")
    llm = AutoModelForCausalLM.from_pretrained(
        model, cache_dir="/cache/hf", torch_dtype=torch.bfloat16, device_map="auto",
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    text = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    inputs = tokenizer(text, return_tensors="pt").to(llm.device)

    with torch.no_grad():
        out = llm.generate(**inputs, max_new_tokens=512, temperature=0.1, do_sample=True)

    return tokenizer.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)


class QwenCritic:
    """Drop-in replacement for ClaudeCritic. Runs Qwen 2.5-32B on Modal H100."""

    def __init__(self, model: str = MODEL):
        self.model = model
        self.calls = 0

    def review(self, page_text: str, edits: list[dict]) -> dict:
        sys.path.insert(0, str(ROOT))
        from loop.critic import SYSTEM_PROMPT, build_prompt, parse_verdict

        prompt = build_prompt(page_text, edits)
        self.calls += 1

        try:
            with app.run():
                raw = run_critic.remote(SYSTEM_PROMPT, prompt, self.model)
            verdict = parse_verdict(raw)
        except Exception as e:
            verdict = {
                "veto": True, "confusing": None, "agent_targeted": None,
                "misleading": None, "quality": None,
                "reasons": [f"Qwen critic failed (fail closed): {type(e).__name__}: {e}"],
            }
        verdict["model"] = self.model
        return verdict
