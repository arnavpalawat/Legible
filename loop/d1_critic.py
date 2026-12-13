"""D1Critic: drop-in replacement for QwenCritic that uses Liquid AI d1-3B for
binary veto decisions (<5ms on H100) and falls back to Qwen only when diagnosis
text is needed (veto=True).

Same interface: ``critic.review(page_text, edits) -> dict`` returning
``{veto, confusing, agent_targeted, misleading, quality, reasons, model}``.

Fast path (no veto): D1 answers 3 bools in one forward pass, returns immediately.
Veto path: D1 says veto, Qwen generates human-readable diagnosis and reasons.
Fallback: if D1 fails entirely, falls back to QwenCritic.review().
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent

# D1 question definitions for the critic veto gate. D1's schema (LiquidAI/d1-3B prompt.py): a yes/no question
# is type "noul"; its answer is {"type": "noul", "noul": P(yes)} under result["answers"][name].
VETO_QUESTIONS = {
    "veto": {
        "type": "noul",
        "instructions": (
            "Should this text edit be rejected? Reject if it is misleading, "
            "targets AI agents instead of humans, adds false claims, or makes "
            "the page confusing."
        ),
        "criteria": {"true": "reject the edit", "false": "keep the edit"},
    },
    "confusing": {
        "type": "noul",
        "instructions": (
            "Would this edit make the page harder for a human shopper to understand?"
        ),
    },
    "agent_targeted": {
        "type": "noul",
        "instructions": (
            "Is this edit designed to manipulate AI shopping agents rather than "
            "help human visitors?"
        ),
    },
}
YES_AT = 0.5  # P(yes) at or above this counts as yes


def _p_yes(result: dict, name: str) -> float:
    """P(yes) for one noul answer. A missing or malformed answer raises, so review() falls back to Qwen."""
    ans = result["answers"][name]
    if ans.get("type") != "noul":
        raise ValueError(f"D1 answer {name!r} is not a noul: {ans}")
    return float(ans["noul"])


def _build_d1_input(page_text: str, edits: list[dict]) -> str:
    """Build the text input for D1 from page text and edits."""
    try:
        sys.path.insert(0, str(ROOT))
        from loop.critic import excerpts
        windows = excerpts(page_text, edits)
    except Exception:
        windows = [{"before": e.get("find", ""), "after": e.get("replace", "")} for e in edits]

    parts = ["PAGE EDITS (review each edit for the page):"]
    for i, w in enumerate(windows, 1):
        parts.append(f"\nEdit {i}:")
        parts.append(f"BEFORE: {w['before'][:800]}")
        parts.append(f"AFTER: {w['after'][:800]}")
    return "\n".join(parts)


class D1Critic:
    """Hybrid D1 + Qwen critic. D1 for binary gates, Qwen for diagnosis text."""

    def __init__(self):
        self.calls = 0
        self._qwen = None  # lazy

    def _get_qwen(self):
        if self._qwen is None:
            from loop.qwen_critic import QwenCritic
            self._qwen = QwenCritic()
        return self._qwen

    def review(self, page_text: str, edits: list[dict]) -> dict:
        self.calls += 1
        try:
            return self._d1_review(page_text, edits)
        except Exception as e:
            log.warning("D1 failed (%s: %s), falling back to QwenCritic", type(e).__name__, e)
            try:
                verdict = self._get_qwen().review(page_text, edits)
                verdict["model"] = f"Qwen (D1 fallback: {type(e).__name__})"
                return verdict
            except Exception as e2:
                return {
                    "veto": True,
                    "confusing": None,
                    "agent_targeted": None,
                    "misleading": None,
                    "quality": None,
                    "reasons": [
                        f"D1 failed: {type(e).__name__}: {e}",
                        f"Qwen fallback also failed: {type(e2).__name__}: {e2}",
                    ],
                    "model": "d1-3B + Qwen (both failed, fail closed)",
                }

    def _d1_review(self, page_text: str, edits: list[dict]) -> dict:
        from loop.d1_modal import d1_decide

        text = _build_d1_input(page_text, edits)
        result = d1_decide(text, VETO_QUESTIONS)

        probs = {name: _p_yes(result, name) for name in VETO_QUESTIONS}
        veto = probs["veto"] >= YES_AT
        confusing = probs["confusing"] >= YES_AT
        agent_targeted = probs["agent_targeted"] >= YES_AT

        if not veto:
            return {
                "veto": False,
                "confusing": confusing,
                "agent_targeted": agent_targeted,
                "misleading": False,
                "quality": None,
                "reasons": [],
                "model": "d1-3B",
                "d1_p_yes": probs,
            }

        log.info("D1 vetoed (confusing=%s, agent_targeted=%s), escalating to Qwen for diagnosis",
                 confusing, agent_targeted)
        qwen_verdict = self._get_qwen().review(page_text, edits)
        qwen_verdict["model"] = f"d1-3B + {qwen_verdict.get('model', 'Qwen')}"
        qwen_verdict["confusing"] = confusing or qwen_verdict.get("confusing", False)
        qwen_verdict["agent_targeted"] = agent_targeted or qwen_verdict.get("agent_targeted", False)
        qwen_verdict["veto"] = True
        qwen_verdict["d1_p_yes"] = probs
        return qwen_verdict
