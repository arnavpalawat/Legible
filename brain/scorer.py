"""One-forward-pass option scoring (docs/agent-brain.md §4).

The assistant turn is forced to ``click(`` and the next-token distribution is
read restricted to the valid labels. See ``brain.prompt`` for why the forced
text is split as ``click`` | ``(X`` on Qwen.

- ``valid_mass``: raw probability on valid labels before renormalizing.
- candidates: renormalized over valid labels, best first.
- ``margin``: logp(choice) - logp(runner_up), in nats.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Iterable, Sequence

from brain.prompt import (
    Baseline,
    LabelScheme,
    Permutation,
    Rendered,
    identity_permutation,
    pick_label_scheme,
    prompt_text,
    render,
)
from brain.schema import Candidate, Scored, Snapshot

DEFAULT_MODEL = "Qwen/Qwen2.5-0.5B-Instruct"


def _pick_device(device: str | None):
    import torch

    if device:
        return torch.device(device)
    if torch.cuda.is_available():
        return torch.device("cuda")
    if torch.backends.mps.is_available():
        return torch.device("mps")
    return torch.device("cpu")


@dataclass
class Job:
    """One rendering to score."""

    snapshot: Snapshot
    task: str
    permutation: Permutation | None = None
    neutralize: Iterable[str] | None = None
    baseline: Baseline | None = None
    text_override: dict[str, str | None] | None = None


class Scorer:
    """Loads the model once and scores renderings of a snapshot."""

    def __init__(
        self,
        model_id: str = DEFAULT_MODEL,
        device: str | None = None,
        dtype: str = "float32",
        batch_size: int = 8,
    ):
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.model_id = model_id
        self.device = _pick_device(device)
        self.tokenizer = AutoTokenizer.from_pretrained(model_id)
        torch_dtype = {"float32": torch.float32, "bfloat16": torch.bfloat16, "float16": torch.float16}[dtype]
        self.model = AutoModelForCausalLM.from_pretrained(model_id, dtype=torch_dtype)
        self.model.to(self.device).eval()
        self.batch_size = batch_size
        self._schemes: dict[int, LabelScheme] = {}
        self.forward_times: list[tuple[int, float]] = []  # (batch size, seconds)

    # -- labels ----------------------------------------------------------

    def scheme(self, n_clickable: int) -> LabelScheme:
        key = 0 if n_clickable <= 26 else 1 if n_clickable <= 52 else 2
        if key not in self._schemes:
            self._schemes[key] = pick_label_scheme(self.tokenizer, n_clickable)
        return self._schemes[key]

    def scheme_for(self, snapshot: Snapshot) -> LabelScheme:
        return self.scheme(sum(1 for i in snapshot.items if i.clickable and i.visible))

    def identity(self, snapshot: Snapshot) -> Permutation:
        return identity_permutation(snapshot, self.scheme_for(snapshot).labels)

    # -- scoring ---------------------------------------------------------

    def score(
        self,
        snapshot: Snapshot,
        task: str,
        permutation: Permutation | None = None,
        neutralize: Iterable[str] | None = None,
        baseline: Baseline | None = None,
        text_override: dict[str, str | None] | None = None,
    ) -> Scored:
        return self.score_many([Job(snapshot, task, permutation, neutralize, baseline, text_override)])[0]

    def score_many(self, jobs: Sequence[Job]) -> list[Scored]:
        rendered: list[tuple[Rendered, LabelScheme]] = []
        for j in jobs:
            sch = self.scheme_for(j.snapshot)
            perm = j.permutation or identity_permutation(j.snapshot, sch.labels)
            rendered.append((render(j.snapshot, j.task, perm, j.neutralize, j.baseline, j.text_override), sch))
        out: list[Scored | None] = [None] * len(jobs)
        tok_idx = [n for n, (_, s) in enumerate(rendered) if s.mode == "token"]
        for start in range(0, len(tok_idx), self.batch_size):
            chunk = tok_idx[start : start + self.batch_size]
            for n, sc in zip(chunk, self._score_token([rendered[n] for n in chunk])):
                out[n] = sc
        for n, (r, s) in enumerate(rendered):
            if s.mode == "sequence":
                out[n] = self._score_sequence(r, s)
        return out  # type: ignore[return-value]

    def _forward_last(self, texts: list[str]):
        """Right-padded batch; returns log-softmax at each text's last token."""
        import torch

        enc = [self.tokenizer(t, add_special_tokens=False)["input_ids"] for t in texts]
        return self._forward_ids(enc, [len(e) - 1 for e in enc])

    def _forward_ids(self, enc: list[list[int]], positions: list[int] | None = None,
                     spans: list[list[int]] | None = None):
        """Right-padded batch forward. Projects to the vocabulary ONLY at the positions asked for
        (``positions``: one per row -> tensor [B, V]; ``spans``: a list per row -> list of [n_k, V]),
        so a long page never materializes [B, L, V] logits (that OOMs an H100 at ~20k tokens)."""
        import torch

        pad = self.tokenizer.pad_token_id
        if pad is None:
            pad = self.tokenizer.eos_token_id
        L = max(len(e) for e in enc)
        ids = torch.full((len(enc), L), pad, dtype=torch.long)
        mask = torch.zeros((len(enc), L), dtype=torch.long)
        for n, e in enumerate(enc):
            ids[n, : len(e)] = torch.tensor(e)
            mask[n, : len(e)] = 1
        t0 = time.perf_counter()
        head = self.model.get_output_embeddings()
        with torch.inference_mode():
            hidden = self.model.base_model(input_ids=ids.to(self.device),
                                           attention_mask=mask.to(self.device)).last_hidden_state
            if spans is not None:
                res = [torch.log_softmax(head(hidden[k, ps]).float(), dim=-1).cpu() for k, ps in enumerate(spans)]
            else:
                rows = torch.arange(len(enc), device=hidden.device)
                pos = torch.tensor(positions, device=hidden.device)
                res = torch.log_softmax(head(hidden[rows, pos]).float(), dim=-1).cpu()
        if self.device.type == "mps":
            torch.mps.synchronize()
        self.forward_times.append((len(enc), time.perf_counter() - t0))
        return res

    def _score_token(self, batch: list[tuple[Rendered, LabelScheme]]) -> list[Scored]:
        import torch

        texts = [prompt_text(self.tokenizer, r, s.forced_prefix) for r, s in batch]
        logprobs = self._forward_last(texts)
        out = []
        for (r, s), lp in zip(batch, logprobs):
            raw = {
                lab: float(torch.logsumexp(lp[[s.token_ids[lab], *s.alt_token_ids.get(lab, [])]], 0))
                for lab in r.label_of.values()
            }
            out.append(_scored(r, raw))
        return out

    def _score_sequence(self, r: Rendered, s: LabelScheme) -> Scored:
        """Whole-action fallback: log P(``click(XX)``) per candidate, teacher-forced."""
        head = prompt_text(self.tokenizer, r, "")
        head_ids = self.tokenizer(head, add_special_tokens=False)["input_ids"]
        labels = list(r.label_of.values())
        enc, starts = [], []
        for lab in labels:
            ids = self.tokenizer(head + s.action_text(lab), add_special_tokens=False)["input_ids"]
            assert ids[: len(head_ids)] == head_ids, "assistant header tokenization changed"
            enc.append(ids)
            starts.append(len(head_ids))
        raw: dict[str, float] = {}
        for b in range(0, len(enc), self.batch_size):
            chunk = enc[b : b + self.batch_size]
            spans = [list(range(starts[b + k] - 1, len(ids) - 1)) for k, ids in enumerate(chunk)]
            lps = self._forward_ids(chunk, spans=spans)
            for k, ids in enumerate(chunk):
                st = starts[b + k]
                raw[labels[b + k]] = sum(float(lps[k][i, ids[st + i]]) for i in range(len(ids) - st))
        return _scored(r, raw)


def _scored(r: Rendered, raw_logp: dict[str, float]) -> Scored:
    """Turn raw label log-probs into a Scored (renormalized over valid labels)."""
    m = max(raw_logp.values())
    lse = m + math.log(sum(math.exp(v - m) for v in raw_logp.values()))
    ref_of = r.ref_of
    cands = [
        Candidate(ref=ref_of[lab], label=lab, logp=v - lse, p=math.exp(v - lse))
        for lab, v in raw_logp.items()
    ]
    cands.sort(key=lambda c: c.logp, reverse=True)
    runner = cands[1] if len(cands) > 1 else cands[0]
    return Scored(
        candidates=cands,
        valid_mass=math.exp(lse),
        choice=cands[0].ref,
        runner_up=runner.ref,
        margin=cands[0].logp - runner.logp,
    )


def logp_of(scored: Scored, ref: str) -> float:
    for c in scored.candidates:
        if c.ref == ref:
            return c.logp
    raise KeyError(ref)


def margin_between(scored: Scored, a: str, b: str) -> float:
    """logp(a) - logp(b) in this scoring, nats."""
    return logp_of(scored, a) - logp_of(scored, b)
