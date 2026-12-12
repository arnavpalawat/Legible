"""Small, dependency-free statistics for the ad test (no scipy in the venv or the
Modal image). Everything here is deterministic given a seed.

- spearman: rank correlation with average ranks for ties (None if undefined)
- bootstrap_ci: percentile bootstrap of a statistic over a list of units
- wilson_ci / newcombe_diff_ci: proportions and the difference of two proportions
- fisher_exact: two-sided Fisher exact test on a 2x2 table
- n_per_arm_two_props: normal-approximation sample size for two proportions
"""

from __future__ import annotations

import math
import random
from statistics import NormalDist
from typing import Callable, Sequence

_Z = NormalDist()


def ranks(xs: Sequence[float]) -> list[float]:
    """1-based ranks; ties get the average rank."""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            r[order[k]] = avg
        i = j + 1
    return r


def pearson(x: Sequence[float], y: Sequence[float]) -> float | None:
    n = len(x)
    if n != len(y) or n < 2:
        return None
    mx, my = sum(x) / n, sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx <= 0 or syy <= 0:
        return None  # a constant vector has no correlation
    return sxy / math.sqrt(sxx * syy)


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    """Spearman's rho (Pearson on average ranks). None when either side is constant
    or there are fewer than 3 points (rho on 2 points is always +-1 and says nothing)."""
    if len(x) != len(y) or len(x) < 3:
        return None
    return pearson(ranks(x), ranks(y))


def quantile(sorted_xs: Sequence[float], q: float) -> float:
    """Linear-interpolation quantile of an already sorted list."""
    if not sorted_xs:
        raise ValueError("empty")
    pos = (len(sorted_xs) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def bootstrap_ci(units: Sequence, stat: Callable[[Sequence], float | None], *,
                 n_boot: int = 4000, alpha: float = 0.05, seed: int = 0) -> tuple[float, float] | None:
    """Percentile bootstrap CI of stat(units), resampling units with replacement.
    Resamples where stat is undefined are skipped; None if fewer than half are defined."""
    if len(units) < 2:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        s = stat([units[rng.randrange(len(units))] for _ in range(len(units))])
        if s is not None:
            vals.append(s)
    if len(vals) < n_boot / 2:
        return None
    vals.sort()
    return quantile(vals, alpha / 2), quantile(vals, 1 - alpha / 2)


def wilson_ci(k: int, n: int, alpha: float = 0.05) -> tuple[float, float] | None:
    if n <= 0:
        return None
    z = _Z.inv_cdf(1 - alpha / 2)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)


def newcombe_diff_ci(k1: int, n1: int, k2: int, n2: int,
                     alpha: float = 0.05) -> tuple[float, float] | None:
    """CI for p2 - p1 (Newcombe's hybrid score method, from two Wilson intervals)."""
    a, b = wilson_ci(k1, n1, alpha), wilson_ci(k2, n2, alpha)
    if a is None or b is None:
        return None
    p1, p2 = k1 / n1, k2 / n2
    d = p2 - p1
    lo = d - math.sqrt((p2 - b[0]) ** 2 + (a[1] - p1) ** 2)
    hi = d + math.sqrt((b[1] - p2) ** 2 + (p1 - a[0]) ** 2)
    return lo, hi


def fisher_exact(a: int, b: int, c: int, d: int) -> float:
    """Two-sided Fisher exact p for [[a, b], [c, d]] (sum of tables no more likely
    than the observed one, with a small relative tolerance)."""
    r1, r2, c1 = a + b, c + d, a + c
    n = r1 + r2
    lo, hi = max(0, c1 - r2), min(c1, r1)

    def p(x: int) -> float:
        return math.comb(r1, x) * math.comb(r2, c1 - x) / math.comb(n, c1)

    p_obs = p(a)
    return min(1.0, sum(p(x) for x in range(lo, hi + 1) if p(x) <= p_obs * (1 + 1e-7)))


def n_per_arm_two_props(p1: float, p2: float, alpha: float = 0.05, power: float = 0.8) -> int:
    """Visitors per arm to detect p1 vs p2 (two-sided, normal approximation)."""
    za, zb = _Z.inv_cdf(1 - alpha / 2), _Z.inv_cdf(power)
    pbar = (p1 + p2) / 2
    num = (za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2
    return math.ceil(num / (p1 - p2) ** 2)


def superiority(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """P(X < Y) + 0.5 P(X = Y) (Mann-Whitney probability of superiority of 'smaller');
    infinities allowed (e.g. 'never'). None if either sample is empty."""
    if not xs or not ys:
        return None
    r = ranks(list(xs) + list(ys))
    ry = sum(r[len(xs):])
    u_y = ry - len(ys) * (len(ys) + 1) / 2  # pairs where y > x, ties counted half
    return u_y / (len(xs) * len(ys))


def superiority_ci(xs: Sequence[float], ys: Sequence[float], *, n_boot: int = 4000, alpha: float = 0.05,
                   seed: int = 0) -> tuple[float, float] | None:
    """Percentile bootstrap CI of superiority(xs, ys), resampling each sample on its own."""
    if len(xs) < 2 or len(ys) < 2:
        return None
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        bx = [xs[rng.randrange(len(xs))] for _ in xs]
        by = [ys[rng.randrange(len(ys))] for _ in ys]
        vals.append(superiority(bx, by))
    vals.sort()
    return quantile(vals, alpha / 2), quantile(vals, 1 - alpha / 2)
