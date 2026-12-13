"""Qwen LLM client via any OpenAI-compatible API (Together AI, Fireworks, vLLM, Ollama, etc.).

Provides both simple text completion and tool-calling agent loops. Used by:
- bench/fixpass/writer.py (text generation, no tools)
- loop/critic.py (text generation, no tools)
- bench/harness.py (agent with MCP tool calling)

Configuration via environment variables:
    QWEN_API_BASE    — API base URL (default: https://api.together.xyz/v1)
    QWEN_API_KEY     — API key (required; Together AI key, Fireworks key, etc.)
    QWEN_MODEL       — Model name (default: Qwen/Qwen2.5-72B-Instruct-Turbo)
    QWEN_SMALL_MODEL — Smaller model for less critical tasks (default: Qwen/Qwen2.5-7B-Instruct-Turbo)
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
import ssl
from typing import Any

try:
    import certifi
    _SSL_CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _SSL_CTX = ssl.create_default_context()

DEFAULT_API_BASE = "https://api.together.xyz/v1"
DEFAULT_MODEL = "Qwen/Qwen2.5-72B-Instruct-Turbo"
DEFAULT_SMALL_MODEL = "Qwen/Qwen2.5-7B-Instruct-Turbo"


def _api_base() -> str:
    return os.environ.get("QWEN_API_BASE", DEFAULT_API_BASE).rstrip("/")


def _api_key() -> str:
    key = os.environ.get("QWEN_API_KEY") or os.environ.get("TOGETHER_API_KEY", "")
    if not key:
        raise RuntimeError("QWEN_API_KEY (or TOGETHER_API_KEY) not set")
    return key


def _model(small: bool = False) -> str:
    if small:
        return os.environ.get("QWEN_SMALL_MODEL", DEFAULT_SMALL_MODEL)
    return os.environ.get("QWEN_MODEL", DEFAULT_MODEL)


def chat(
    messages: list[dict],
    *,
    model: str | None = None,
    temperature: float = 0.3,
    max_tokens: int = 4096,
    tools: list[dict] | None = None,
    timeout: float = 120.0,
) -> dict:
    """Single chat completion call. Returns the raw API response dict.

    Raises RuntimeError on HTTP errors or missing API key."""
    model = model or _model()
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"

    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{_api_base()}/chat/completions",
        data=data,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {_api_key()}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body_text = e.read().decode()[:500] if hasattr(e, "read") else ""
        raise RuntimeError(f"Qwen API {e.code}: {body_text}") from e


def complete(
    prompt: str,
    *,
    system: str = "",
    model: str | None = None,
    temperature: float = 0.3,
    max_tokens: int = 4096,
    timeout: float = 120.0,
) -> str:
    """Simple text completion: system + user prompt → text response."""
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    resp = chat(messages, model=model, temperature=temperature,
                max_tokens=max_tokens, timeout=timeout)
    return resp["choices"][0]["message"]["content"]


def agent_loop(
    messages: list[dict],
    tools: list[dict],
    tool_executor: Any,
    *,
    model: str | None = None,
    max_turns: int = 20,
    temperature: float = 0.3,
    timeout_per_call: float = 120.0,
) -> dict:
    """Run an agent loop: LLM picks tools, we execute them, feed results back.

    tool_executor(name: str, arguments: dict) -> str — executes one tool call.

    Returns {"messages": [...], "final_text": str, "turns": int, "tool_calls": [...]}."""
    model = model or _model()
    all_tool_calls = []
    turns = 0
    final_text = ""

    for _ in range(max_turns):
        resp = chat(messages, model=model, tools=tools, temperature=temperature,
                    max_tokens=4096, timeout=timeout_per_call)
        msg = resp["choices"][0]["message"]
        messages.append(msg)

        # Check for tool calls
        tc = msg.get("tool_calls")
        if not tc:
            final_text = msg.get("content", "")
            break

        turns += 1
        for call in tc:
            fn = call["function"]
            name = fn["name"]
            try:
                args = json.loads(fn["arguments"]) if isinstance(fn["arguments"], str) else fn["arguments"]
            except json.JSONDecodeError:
                args = {}
            all_tool_calls.append({"id": call["id"], "name": name, "arguments": args})

            try:
                result = tool_executor(name, args)
            except Exception as e:
                result = f"Error: {type(e).__name__}: {e}"

            messages.append({
                "role": "tool",
                "tool_call_id": call["id"],
                "content": str(result),
            })

    return {
        "messages": messages,
        "final_text": final_text,
        "turns": turns,
        "tool_calls": all_tool_calls,
    }
