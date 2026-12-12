"""Ask gpt-6.3-astra (OpenAI Responses API) for design or code, and log the exchange to web/design/astra-log.md.

    OPENAI_API_KEY=... python web/design/astra.py --title "Design direction" --prompt prompt.md \
        [--system system.md] [--image shot.png ...] [--out response.md]

The key is read from the environment only; it is never written anywhere. Images are sent inline (base64) and
logged by file name only.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

LOG = Path(__file__).with_name("astra-log.md")
MODEL = "gpt-6.3-astra"


def ask(prompt: str, system: str | None = None, images: list[Path] | None = None) -> str:
    content = [{"type": "input_text", "text": prompt}]
    for p in images or []:
        mime = "image/png" if p.suffix == ".png" else "image/jpeg"
        content.append({"type": "input_image",
                        "image_url": f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"})
    msgs = ([{"role": "system", "content": [{"type": "input_text", "text": system}]}] if system else []) + [
        {"role": "user", "content": content}]
    body = {"model": MODEL, "input": msgs, "reasoning": {"effort": "high", "mode": "standard"},
            "text": {"format": {"type": "text"}, "verbosity": "high"}, "store": False}
    req = urllib.request.Request("https://api.openai.com/v1/responses", data=json.dumps(body).encode(),
                                 headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=900) as r:
        data = json.loads(r.read())
    return "\n".join(c.get("text", "") for o in data.get("output", []) if o.get("type") == "message"
                     for c in o.get("content", []) if c.get("text"))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--prompt", required=True, type=Path)
    ap.add_argument("--system", type=Path)
    ap.add_argument("--image", type=Path, action="append", default=[])
    ap.add_argument("--out", type=Path)
    ap.add_argument("--log-prompt-chars", type=int, default=6000, help="truncate long prompts in the log")
    a = ap.parse_args()
    prompt = a.prompt.read_text()
    system = a.system.read_text() if a.system else None
    text = ask(prompt, system, a.image)
    if a.out:
        a.out.write_text(text)
    shown = prompt if len(prompt) <= a.log_prompt_chars else prompt[:a.log_prompt_chars] + "\n\n[... prompt truncated in log ...]"
    with LOG.open("a") as f:
        f.write(f"\n\n---\n\n## {a.title}\n\n_{datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC}, model `{MODEL}`, "
                f"reasoning effort high_\n\n")
        if a.image:
            f.write("Screenshots attached: " + ", ".join(f"`{p.name}`" for p in a.image) + "\n\n")
        f.write("### Prompt\n\n````\n" + shown.strip() + "\n````\n\n### Response\n\n" + text.strip() + "\n")
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
