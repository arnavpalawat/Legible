"""Shuffle gate (docs/agent-brain.md §5).

Re-score the page under K shuffles of element order and label letters
(see ``brain.prompt`` for exactly what a shuffle moves). The choice is
compared by *ref* (content), not by label. Pass if the shuffled choice
matches the unshuffled choice in at least ceil(0.8 * K) shuffles
(4 of 5, 8 of 10).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from brain.prompt import Permutation, shuffled_permutation
from brain.schema import Scored, ShuffleGate, Snapshot
from brain.scorer import Job, Scorer

PASS_FRACTION = 0.8


def required(k: int) -> int:
    return math.ceil(PASS_FRACTION * k)


@dataclass
class GateRun:
    gate: ShuffleGate
    base: Scored  # unshuffled scoring (identity permutation)
    permutations: list[Permutation]  # the K shuffles, reused by the removal map
    shuffled: list[Scored]  # unperturbed scoring under each shuffle


def make_shuffles(scorer: Scorer, snapshot: Snapshot, k: int, seed: int = 0) -> list[Permutation]:
    labels = scorer.scheme_for(snapshot).labels
    return [shuffled_permutation(snapshot, labels, seed * 1000 + n + 1) for n in range(k)]


def shuffle_gate(
    scorer: Scorer,
    snapshot: Snapshot,
    task: str,
    k: int = 5,
    seed: int = 0,
    base: Scored | None = None,
) -> GateRun:
    if base is None:
        base = scorer.score(snapshot, task)
    perms = make_shuffles(scorer, snapshot, k, seed)
    shuffled = scorer.score_many([Job(snapshot, task, p) for p in perms])
    consistent = sum(1 for s in shuffled if s.choice == base.choice)
    gate = ShuffleGate(k=k, consistent=consistent, passed=consistent >= required(k))
    return GateRun(gate, base, perms, shuffled)
