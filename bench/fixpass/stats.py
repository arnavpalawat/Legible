"""Small-sample statistics for the fix pass, stdlib only (no scipy in the bench venv).

wilson(k, n)        95% Wilson score interval for a rate k/n
fisher(a, n1, b, n2) two-sided Fisher exact p for k1/n1 vs k2/n2 (sum of tables as or less likely)
"""

from __future__ import annotations

import math


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _hyper(x: int, n1: int, n2: int, k: int) -> float:
    return math.comb(n1, x) * math.comb(n2, k - x) / math.comb(n1 + n2, k)


def fisher(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-sided Fisher exact test on the 2x2 table [[k1, n1-k1], [k2, n2-k2]]."""
    k = k1 + k2
    lo, hi = max(0, k - n2), min(k, n1)
    p_obs = _hyper(k1, n1, n2, k)
    p = sum(q for x in range(lo, hi + 1) if (q := _hyper(x, n1, n2, k)) <= p_obs * (1 + 1e-7))
    return min(1.0, p)


def rate(k: int, n: int) -> str:
    """'8/20 = 40% [22-61%]'."""
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {100 * k / n:.0f}% [{100 * lo:.0f}-{100 * hi:.0f}%]" if n else "0/0"
