# Plan 12: Liquid D1 on Modal for Guardrails

## Goal
Deploy Liquid AI d1-3B as a decision model on Modal for all binary yes/no tasks: critic veto, guardrail judgments, grading.

## Key Insight: d1 Is NOT a Text Generator

d1 is a **decision model**. It reads input in a single forward pass and returns typed answers (bool, choice, noul) with **zero output tokens**. It uses `model.system_one()`, not chat completions. This makes it:
- Extremely fast: <5ms per decision on H100
- Cheap: ~6.25GB VRAM (H100 has 80GB — can batch heavily)
- Perfect for yes/no gates: no prompt engineering for structured output

## Model Details

| Property | Value |
|----------|-------|
| HuggingFace ID | `LiquidAI/d1-3B` |
| Parameters | 3.12B |
| VRAM (BF16) | ~7-8 GB |
| Required | `transformers>=5.14`, `trust_remote_code=True` |
| Inference | `model.system_one(text, questions)` |
| Batch | `model.system_one_batch(batch)` |
| Quantized variant | `LiquidAI/d1-3B-w8a8` (INT8, ~3GB) |

## Modal Deployment

Direct transformers (simpler, sufficient for our concurrency):

```python
import modal, torch

app = modal.App("d1-guardrails")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install("torch", "transformers>=5.14", "torchvision", "pillow")
)

@app.cls(image=image, gpu="H100", secrets=[modal.Secret.from_name("huggingface-secret")])
class D1:
    @modal.enter()
    def load(self):
        from transformers import AutoModel
        self.model = AutoModel.from_pretrained(
            "LiquidAI/d1-3B", trust_remote_code=True, dtype=torch.bfloat16
        ).to("cuda")
        self.model.compile(mode="reduce-overhead")

    @modal.method()
    def decide(self, text: str, questions: dict) -> dict:
        return self.model.system_one(text, questions)

    @modal.method()
    def decide_batch(self, batch: list[tuple[str, dict]]) -> list[dict]:
        return self.model.system_one_batch(batch)
```

## Decision Definitions

### 1. Critic Veto (replaces QwenCritic for the veto decision)

```python
questions = {
    "veto": {
        "type": "bool",
        "instructions": "Should this text edit be rejected? Reject if it is misleading, targets AI agents instead of humans, adds false claims, or makes the page confusing.",
    },
    "confusing": {
        "type": "bool",
        "instructions": "Would this edit make the page harder for a human shopper to understand?",
    },
    "agent_targeted": {
        "type": "bool",
        "instructions": "Is this edit designed to manipulate AI shopping agents rather than help human visitors?",
    },
}
```

Input text: `f"PAGE TEXT:\n{page_text}\n\nPROPOSED EDIT:\nFind: {fix.find}\nReplace: {fix.replace}"`

### 2. Shopper Grade (replaces plan-title matching for ambiguous cases)

```python
questions = {
    "correct_plan": {
        "type": "bool",
        "instructions": "Did the agent select the plan that best matches the customer's stated needs?",
    },
    "reached_checkout": {
        "type": "bool",
        "instructions": "Did the agent reach a checkout or payment page?",
    },
}
```

### 3. Fix Quality Gate

```python
questions = {
    "readable": {
        "type": "bool",
        "instructions": "Is the replacement text natural, grammatically correct, and readable by humans?",
    },
    "factual": {
        "type": "bool",
        "instructions": "Does the replacement text only state facts that are present in the original page or catalog?",
    },
}
```

## Integration Points

| Current | New with D1 |
|---------|-------------|
| `loop/qwen_critic.py` → QwenCritic.review() | `loop/d1_critic.py` → D1Critic.review() (uses d1 for veto, keeps Qwen for diagnosis text) |
| `bench/fixpass/runner.py` → grade_plan_title() | Add optional D1 grading for ambiguous cases |
| `loop/orchestrator.py` → _fix_and_checks() critic step | Swap critic to D1Critic |
| `loop/server.py` | Use D1Critic instead of QwenCritic |

## Files to Create/Modify

| File | Action |
|------|--------|
| `loop/d1_modal.py` | **NEW** — Modal app for D1 inference |
| `loop/d1_critic.py` | **NEW** — D1Critic class (drop-in for QwenCritic's veto, Qwen still writes diagnosis) |
| `loop/orchestrator.py` | Accept `critic` as either QwenCritic or D1Critic (protocol already supports this) |
| `loop/server.py` | Use D1Critic |

## Hybrid Approach: D1 + Qwen

D1 handles: all yes/no decisions (veto, grade, quality gate) — fast, cheap, calibrated confidence scores.
Qwen handles: all text generation (fix writing, diagnosis text, reasoning) — it generates the actual patches and explanations.

The critic becomes a two-step process:
1. **D1** decides: veto? confusing? agent-targeted? (3 bools, <5ms)
2. **Qwen** generates: reasons text, diagnosis (only if D1 says veto=true)

This cuts critic latency dramatically — most fixes pass, and D1 says "no veto" in <5ms vs Qwen taking 10-30s to generate a full review.
