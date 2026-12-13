"""Qwen-on-Modal inference: shared H100 function for the critic and the fix writer.

Weights are cached in the brain-hf-cache volume so cold starts only download once.

Usage (critic):
    from loop.qwen_critic import QwenCritic
    critic = QwenCritic()
    verdict = critic.review(page_text, edits)

Usage (writer / any text generation):
    from loop.qwen_critic import qwen_complete
    text = qwen_complete(system_prompt, user_prompt)

Usage (shopper agent — decides browser actions from page markdown):
    from loop.qwen_critic import qwen_agent_decide
    decision = qwen_agent_decide(system_prompt, page_markdown, task, history)
    # -> {"reasoning": "...", "actions": [...], "done": bool, "final_answer": str|None}
"""

from __future__ import annotations

import json
import logging
import re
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
app = modal.App("qwen-inference", image=image)

MODEL = "Qwen/Qwen2.5-32B-Instruct"


@app.function(gpu="H100", volumes={"/cache": cache}, timeout=10 * 60)
def run_qwen(system_prompt: str, user_prompt: str, model: str = MODEL, max_new_tokens: int = 2048) -> str:
    """Run a single prompt through Qwen on Modal H100 and return the raw text."""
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
        out = llm.generate(**inputs, max_new_tokens=max_new_tokens, temperature=0.1, do_sample=True)

    return tokenizer.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)


@app.cls(gpu="H100", volumes={"/cache": cache}, timeout=10 * 60, scaledown_window=5 * 60)
class Qwen:
    """Warm Qwen: weights load once per container (@modal.enter), then every call only generates.
    ``run_qwen`` above reloads the 32B weights on every call; this class is what qwen_complete uses for MODEL."""

    @modal.enter()
    def load(self):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(MODEL, cache_dir="/cache/hf")
        self.llm = AutoModelForCausalLM.from_pretrained(
            MODEL, cache_dir="/cache/hf", torch_dtype=torch.bfloat16, device_map="auto",
        )

    @modal.method()
    def complete(self, system_prompt: str, user_prompt: str, max_new_tokens: int = 2048) -> str:
        import torch

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        text = self.tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = self.tokenizer(text, return_tensors="pt").to(self.llm.device)
        with torch.no_grad():
            out = self.llm.generate(**inputs, max_new_tokens=max_new_tokens, temperature=0.1, do_sample=True)
        return self.tokenizer.decode(out[0][inputs["input_ids"].shape[1]:], skip_special_tokens=True)

    @modal.method()
    def ping(self) -> bool:
        """No-op: calling it starts (and loads) a container. Used to warm up before the first real call."""
        return True


def qwen_complete(system_prompt: str, user_prompt: str, model: str = MODEL, max_new_tokens: int = 2048) -> str:
    """Call warm Qwen on Modal H100 from the local side. Thread-safe: one shared app run per process."""
    from loop.modal_shared import ensure_running  # noqa: PLC0415

    ensure_running(app)
    if model != MODEL:  # another checkpoint: the per-call function (cold every time), as before
        return run_qwen.remote(system_prompt, user_prompt, model, max_new_tokens)
    return Qwen().complete.remote(system_prompt, user_prompt, max_new_tokens)


def qwen_warm(n: int = 1) -> None:
    """Start loading *n* Qwen containers without waiting (fire and forget). Concurrent pings make Modal
    scale to several containers, so that many parallel fix writes find warm weights."""
    from loop.modal_shared import ensure_running  # noqa: PLC0415

    ensure_running(app)
    q = Qwen()
    for _ in range(max(1, n)):
        q.ping.spawn()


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
            raw = qwen_complete(SYSTEM_PROMPT, prompt, self.model, max_new_tokens=512)
            verdict = parse_verdict(raw)
        except Exception as e:
            verdict = {
                "veto": True, "confusing": None, "agent_targeted": None,
                "misleading": None, "quality": None,
                "reasons": [f"Qwen critic failed (fail closed): {type(e).__name__}: {e}"],
            }
        verdict["model"] = self.model
        return verdict


# ---------------------------------------------------------------------------
# Agent decision function (used by bench/string_shopper.py)
# ---------------------------------------------------------------------------

log = logging.getLogger(__name__)


def _parse_agent_json(raw: str) -> dict:
    """Extract the JSON object from Qwen's agent response, tolerating markdown fences."""
    cleaned = raw.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    cleaned = cleaned.strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            parsed = json.loads(match.group())
        else:
            raise

    return {
        "reasoning": parsed.get("reasoning", ""),
        "actions": parsed.get("actions", []),
        "done": bool(parsed.get("done", False)),
        "final_answer": parsed.get("final_answer"),
    }


def qwen_agent_decide(
    system_prompt: str,
    page_markdown: str,
    task: str,
    history: list[dict] | None = None,
    model: str = MODEL,
    max_page_chars: int = 12000,
) -> dict:
    """Ask Qwen to decide the next browser actions given a page and task.

    This is a local-side convenience that calls ``qwen_complete`` (which manages
    the Modal app context). For the hot-loop in ``StringQwenRunner`` where the
    app is already running, call ``run_qwen.remote(...)`` directly instead.

    Args:
        system_prompt: The full system prompt (SHOPPER_RULES + action schema).
        page_markdown: Current page content as markdown (truncated to *max_page_chars*).
        task: The shopping task prompt.
        history: List of previous turn dicts with ``actions`` and ``reasoning`` keys.
        model: Qwen model name.
        max_page_chars: Truncate page markdown to this many characters.

    Returns:
        Dict with keys: ``reasoning``, ``actions``, ``done``, ``final_answer``.

    Raises:
        json.JSONDecodeError: If Qwen's response cannot be parsed as JSON after
            cleaning. Callers should handle this and retry or skip.
    """
    # Build history section
    history = history or []
    if history:
        hist_lines = ["PREVIOUS ACTIONS:"]
        for i, turn in enumerate(history, 1):
            actions_str = json.dumps(turn.get("actions", []), indent=None)
            hist_lines.append(f"  Turn {i}: {actions_str}")
            if turn.get("reasoning"):
                hist_lines.append(f"    Reasoning: {turn['reasoning']}")
        history_section = "\n".join(hist_lines)
    else:
        history_section = "PREVIOUS ACTIONS: (none — this is the first turn)"

    user_prompt = f"TASK: {task}\n\n{history_section}\n\nCURRENT PAGE:\n{page_markdown[:max_page_chars]}\n"

    raw = qwen_complete(system_prompt, user_prompt, model, max_new_tokens=2048)
    return _parse_agent_json(raw)
