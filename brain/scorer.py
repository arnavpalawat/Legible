"""One-forward-pass option scoring (docs/agent-brain.md §4).

The assistant turn is forced to ``click(`` and the next-token distribution is
read restricted to the valid labels. See ``brain.prompt`` for why the forced
text is split as ``click`` | ``(X`` on Qwen.

- ``valid_mass``: raw probability on valid labels before renormalizing.
- candidates: renormalized over valid labels, best first.
- ``margin``: logp(choice) - logp(runner_up), in nats.

Shared-prefix scoring (default, ``prefix_cache=True``). Every job is a
rendering of one page under one permutation, and most jobs (the removal map,
the hero edits) differ from the unedited rendering only from the edited line
on. So per (snapshot, task, permutation) group the scorer runs the unedited
prompt head once and keeps its KV cache; each job then recomputes only the
tokens after its longest common token prefix with that head (``lcp``) and
reads its scores there. Causal attention makes this exact: positions before
``lcp`` see the same tokens at the same positions, so their keys and values
are identical. Several jobs are packed into one forward; a 4D mask lets each
job's tokens see only cache positions ``< lcp`` and its own earlier tokens.

Sequence mode (past 52 options) scores every label as the whole action
``click(XX)`` (teacher-forced log-prob of its canonical tokens), plus the
``click[XX]`` and ``click([XX])`` spellings, summed (the same rule as the
``[X`` alternates in token mode: the page shows ``[XX]`` and the 32B echoes
it). The label
token paths form a trie (``click`` and ``(`` are shared); all trie nodes are
fed in one forward after the head, each node seeing the head and its own
ancestors, at position ``len(head) + depth``. That is the same computation as
one full forward per candidate, done once. ``prefix_cache=False`` keeps the
old paths (one padded full forward per job; per candidate in sequence mode)
as the reference the model tests compare against.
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
        prefix_cache: bool = True,
        pack_tokens: int = 3072,
        attn_backend: str | None = None,
        exact_heads: bool = False,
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
        self.prefix_cache = prefix_cache
        self.pack_tokens = pack_tokens  # query tokens per packed forward (shared-prefix path)
        self.attn_backend = attn_backend  # None = PyTorch's choice; else pin the SDPA kernel (see _ctx)
        # exact_heads: every job's own prompt head runs as a plain causal forward (no shared prefix,
        # no custom mask); only the label tokens / trie use the mask. Slow; the check's reference.
        self.exact_heads = exact_heads
        self._schemes: dict[int, LabelScheme] = {}
        self._action_ids: dict[tuple[str, ...], dict[str, list[int]]] = {}
        self.tokens_computed = 0  # query tokens run through the model (shared-prefix path)
        self.forward_times: list[tuple[int, float]] = []  # (batch size, seconds)

    def _ctx(self):
        """Context pinning the SDPA kernel ("efficient", "math", "flash", "cudnn"), or a no-op."""
        import contextlib

        if not self.attn_backend:
            return contextlib.nullcontext()
        from torch.nn.attention import SDPBackend, sdpa_kernel

        names = {"efficient": SDPBackend.EFFICIENT_ATTENTION, "math": SDPBackend.MATH,
                 "flash": SDPBackend.FLASH_ATTENTION, "cudnn": SDPBackend.CUDNN_ATTENTION}
        return sdpa_kernel([names[b] for b in self.attn_backend.split(",")])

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
        if self.prefix_cache:
            return self._score_shared(jobs)
        return self._score_reference(jobs)

    def _score_reference(self, jobs: Sequence[Job]) -> list[Scored]:
        """Old path: one padded full forward per job (per candidate in sequence mode)."""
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
        with torch.inference_mode(), self._ctx():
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
        """Whole-action fallback: log P(spelling) per candidate, teacher-forced,
        summed over the label's spellings (``LabelScheme.action_texts``)."""
        head = prompt_text(self.tokenizer, r, "")
        head_ids = self.tokenizer(head, add_special_tokens=False)["input_ids"]
        rows = [(lab, t) for lab in r.label_of.values() for t in s.action_texts(lab)]
        enc = []
        for _lab, text in rows:
            ids = self.tokenizer(head + text, add_special_tokens=False)["input_ids"]
            assert ids[: len(head_ids)] == head_ids, "assistant header tokenization changed"
            enc.append(ids)
        st = len(head_ids)
        per: dict[str, list[float]] = {}
        for b in range(0, len(enc), self.batch_size):
            chunk = enc[b : b + self.batch_size]
            spans = [list(range(st - 1, len(ids) - 1)) for ids in chunk]
            lps = self._forward_ids(chunk, spans=spans)
            for k, ids in enumerate(chunk):
                per.setdefault(rows[b + k][0], []).append(
                    sum(float(lps[k][i, ids[st + i]]) for i in range(len(ids) - st)))
        return _scored(r, {lab: _lse(v) for lab, v in per.items()})

    # -- shared-prefix path ------------------------------------------------

    def _head_ids(self, r: Rendered, s: LabelScheme) -> list[int]:
        prefix = s.forced_prefix if s.mode == "token" else ""
        return self.tokenizer(prompt_text(self.tokenizer, r, prefix), add_special_tokens=False)["input_ids"]

    def _paths(self, s: LabelScheme, labels: Iterable[str], head: str, head_ids: list[int]) -> dict[str, list[list[int]]]:
        """Token ids of each spelling of each label (``LabelScheme.action_texts``)
        after the assistant header (sequence mode).

        Tokenized once per label set against a short probe head and checked
        against the real head for one label: the header ends in a special
        token and a newline, so what follows does not depend on the page."""
        labels = tuple(sorted(labels))
        if labels not in self._action_ids:
            probe = prompt_text(self.tokenizer, Rendered([{"role": "system", "content": "s"},
                                                          {"role": "user", "content": "u"}], "", {}, None), "")  # type: ignore[arg-type]
            pid = self.tokenizer(probe, add_special_tokens=False)["input_ids"]
            out: dict[str, list[list[int]]] = {}
            for lab in labels:
                out[lab] = []
                for text in s.action_texts(lab):
                    ids = self.tokenizer(probe + text, add_special_tokens=False)["input_ids"]
                    assert ids[: len(pid)] == pid, "assistant header tokenization changed"
                    out[lab].append(ids[len(pid):])
            self._action_ids[labels] = out
        paths = self._action_ids[labels]
        lab = labels[0]
        for text, path in zip(s.action_texts(lab), paths[lab]):
            full = self.tokenizer(head + text, add_special_tokens=False)["input_ids"]
            assert full == head_ids + path, "action tokenization depends on the page head"
        return paths

    def _base_cache(self, ids: list[int]):
        import torch

        t0 = time.perf_counter()
        with torch.inference_mode(), self._ctx():
            out = self.model.base_model(input_ids=torch.tensor([ids], device=self.device), use_cache=True)
        kv = _kv_layers(out.past_key_values)
        self.tokens_computed += len(ids)
        self.forward_times.append((0, time.perf_counter() - t0))
        return kv

    def _score_shared(self, jobs: Sequence[Job]) -> list[Scored]:
        groups: dict[tuple, list[int]] = {}
        idents: dict[int, Permutation] = {}
        perms: list[Permutation] = []
        for n, j in enumerate(jobs):
            if j.permutation is None:
                if id(j.snapshot) not in idents:
                    idents[id(j.snapshot)] = self.identity(j.snapshot)
                p = idents[id(j.snapshot)]
            else:
                p = j.permutation
            perms.append(p)
            key = (id(j.snapshot), j.task, tuple(p.order), tuple(sorted(p.label_of.items())))
            groups.setdefault(key, []).append(n)
        out: list[Scored | None] = [None] * len(jobs)
        t_start = last = time.perf_counter()
        for idxs in groups.values():
            if len(jobs) >= 100 and time.perf_counter() - last > 60:
                last = time.perf_counter()
                done = sum(x is not None for x in out)
                print(f"  scored {done}/{len(jobs)} renderings in {last - t_start:.0f}s "
                      f"({self.tokens_computed} query tokens so far)", flush=True)
            j0 = jobs[idxs[0]]
            sch = self.scheme_for(j0.snapshot)
            kv, base = None, []
            if self.exact_heads:
                for n in idxs:
                    j = jobs[n]
                    r = render(j.snapshot, j.task, perms[n], j.neutralize, j.baseline, j.text_override)
                    ids = self._head_ids(r, sch)
                    kv1 = self._base_cache(ids)
                    lcp = len(ids) - 1
                    if sch.mode == "token":
                        seg = _Segment(ids[lcp:], lcp, 1, [], {})
                    else:
                        paths = self._paths(sch, r.label_of.values(), prompt_text(self.tokenizer, r, ""), ids)
                        nodes, parents, reads = build_trie(paths)
                        seg = _Segment(ids[lcp:] + nodes, lcp, 1, parents, reads)
                    self._run_pack([(n, r, seg)], kv1, sch, out)
                    del kv1
                continue
            if len(idxs) > 1:  # one unedited head per group, reused by every job in it
                base = self._head_ids(render(j0.snapshot, j0.task, perms[idxs[0]]), sch)
                kv = self._base_cache(base)
            pending: list[tuple[int, Rendered, _Segment]] = []
            used = 0
            for n in idxs:
                j = jobs[n]
                r = render(j.snapshot, j.task, perms[n], j.neutralize, j.baseline, j.text_override)
                ids = self._head_ids(r, sch)
                lcp = min(common_prefix_len(base, ids), len(ids) - 1) if kv is not None else 0
                if sch.mode == "token":
                    seg = _Segment(ids[lcp:], lcp, len(ids) - lcp, [], {})
                else:
                    head = prompt_text(self.tokenizer, r, "")
                    paths = self._paths(sch, r.label_of.values(), head, ids)
                    nodes, parents, reads = build_trie(paths)
                    seg = _Segment(ids[lcp:] + nodes, lcp, len(ids) - lcp, parents, reads)
                if pending and used + len(seg.tokens) > self.pack_tokens:
                    self._run_pack(pending, kv, sch, out)
                    pending, used = [], 0
                pending.append((n, r, seg))
                used += len(seg.tokens)
            if pending:
                self._run_pack(pending, kv, sch, out)
            del kv
        return out  # type: ignore[return-value]

    def _run_pack(self, pending, kv, sch: LabelScheme, out: list) -> None:
        import torch

        segs = [seg for _, _, seg in pending]
        C = kv[0][0].shape[-2] if kv is not None else 0
        ids, pos, mask, offsets = pack_segments(segs, C)
        reads = []  # (segment, query row) for every row whose next-token distribution is needed
        for k, seg in enumerate(segs):
            last = offsets[k] + seg.n_head - 1
            if sch.mode == "token":
                reads.append([last])
            else:
                reads.append([last] + [offsets[k] + seg.n_head + i for i in range(len(seg.parents))])
        t0 = time.perf_counter()
        head = self.model.get_output_embeddings()
        with torch.inference_mode(), self._ctx():
            cache = None
            if kv is not None:
                from transformers import DynamicCache

                cache = DynamicCache()
                for layer, (k_, v_) in enumerate(kv):
                    cache.update(k_, v_, layer)
            hidden = self.model.base_model(
                input_ids=torch.tensor([ids], device=self.device),
                position_ids=torch.tensor([pos], device=self.device),
                attention_mask=mask.to(self.device)[None, None],
                past_key_values=cache,
                use_cache=cache is not None,
            ).last_hidden_state[0]
            # Gather only the (row, token) log-probs the scores need; never ship [rows, V] to the CPU.
            rows_l, toks_l = [], []
            base_row = 0
            for (n, r, seg), rs in zip(pending, reads):
                if sch.mode == "token":
                    for lab in r.label_of.values():
                        for tok in (sch.token_ids[lab], *sch.alt_token_ids.get(lab, [])):
                            rows_l.append(base_row)
                            toks_l.append(tok)
                else:
                    for spellings in seg.reads.values():
                        for steps in spellings:
                            for node, tok in steps:
                                rows_l.append(base_row + node + 1)
                                toks_l.append(tok)
                base_row += len(rs)
            rows = torch.tensor([q for rs in reads for q in rs], device=hidden.device)
            lps = torch.log_softmax(head(hidden[rows]).float(), dim=-1)
            vals = lps[torch.tensor(rows_l, device=lps.device), torch.tensor(toks_l, device=lps.device)].cpu().tolist()
            del cache, hidden, lps
        if self.device.type == "mps":
            torch.mps.synchronize()
        self.tokens_computed += len(ids)
        self.forward_times.append((len(segs), time.perf_counter() - t0))
        at = 0
        for n, r, seg in pending:
            if sch.mode == "token":
                raw = {}
                for lab in r.label_of.values():
                    k = 1 + len(sch.alt_token_ids.get(lab, []))
                    raw[lab] = _lse(vals[at : at + k])
                    at += k
            else:
                raw = {}
                for lab, spellings in seg.reads.items():
                    tot = []
                    for steps in spellings:
                        tot.append(sum(vals[at : at + len(steps)]))
                        at += len(steps)
                    raw[lab] = _lse(tot)
            out[n] = _scored(r, raw)


@dataclass
class _Segment:
    """One job's query tokens in a packed forward.

    ``tokens``: the head tokens after the shared prefix (causal), then the
    trie nodes (sequence mode). ``lcp``: cache positions [0, lcp) are visible.
    ``parents[i]``: parent trie node of node i (-1 = hangs off the head).
    ``reads[label]``: per spelling, (node, token) steps; node -1 = the head's last token."""

    tokens: list[int]
    lcp: int
    n_head: int
    parents: list[int]
    reads: dict[str, list[list[tuple[int, int]]]]


def common_prefix_len(a: Sequence[int], b: Sequence[int]) -> int:
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return i
    return n


def build_trie(
    paths: dict[str, list[list[int]]],
) -> tuple[list[int], list[int], dict[str, list[list[tuple[int, int]]]]]:
    """Trie over label token paths (one or more spellings per label).
    Returns (node tokens, node parents, reads).

    A node is every proper prefix of some path (its token is the prefix's last
    token). ``reads[label][spelling]`` lists, for each token of that path, the
    node whose output distribution predicts it (-1 = the head's last position)
    and the token id, so log P(path) = sum of those log-probs."""
    index: dict[tuple[int, ...], int] = {}
    tokens: list[int] = []
    parents: list[int] = []
    for spellings in paths.values():
        for p in spellings:
            for d in range(1, len(p)):
                pre = tuple(p[:d])
                if pre not in index:
                    index[pre] = len(tokens)
                    tokens.append(p[d - 1])
                    parents.append(index[pre[:-1]] if d > 1 else -1)
    reads = {
        lab: [[(index[tuple(p[:d])] if d else -1, p[d]) for d in range(len(p))] for p in spellings]
        for lab, spellings in paths.items()
    }
    return tokens, parents, reads


def _lse(xs: list[float]) -> float:
    m = max(xs)
    return m + math.log(sum(math.exp(x - m) for x in xs))


def pack_segments(segs: list[_Segment], cache_len: int):
    """Concatenate segments into one query row: (ids, position ids, bool mask
    [Q, cache_len + Q] with True = may attend, segment offsets)."""
    import torch

    ids: list[int] = []
    pos: list[int] = []
    offsets: list[int] = []
    for seg in segs:
        offsets.append(len(ids))
        ids.extend(seg.tokens)
        pos.extend(range(seg.lcp, seg.lcp + seg.n_head))
        head_end = seg.lcp + seg.n_head
        depth: list[int] = []
        for par in seg.parents:
            depth.append(0 if par < 0 else depth[par] + 1)
        pos.extend(head_end + d for d in depth)
    Q = len(ids)
    mask = torch.zeros((Q, cache_len + Q), dtype=torch.bool)
    for seg, o in zip(segs, offsets):
        n, h = len(seg.tokens), seg.n_head
        mask[o : o + n, : seg.lcp] = True
        c = cache_len + o
        mask[o : o + h, c : c + h] = torch.tril(torch.ones((h, h), dtype=torch.bool))
        for i, par in enumerate(seg.parents):
            row = o + h + i
            mask[row, c : c + h] = True
            node = i
            while node >= 0:
                mask[row, c + h + node] = True
                node = seg.parents[node]
    return ids, pos, mask, offsets


def _kv_layers(cache) -> list[tuple]:
    """(keys, values) per layer from a transformers cache, across versions."""
    if hasattr(cache, "layers"):
        return [(l.keys, l.values) for l in cache.layers]
    if hasattr(cache, "key_cache"):
        return list(zip(cache.key_cache, cache.value_cache))
    return [(k, v) for k, v in cache]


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
