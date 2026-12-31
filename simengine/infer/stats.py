"""Plain statistics: means, intervals, paired differences, bootstrap, proportions."""

from __future__ import annotations

import math

from ..rng import draw_int

Z95 = 1.959964


def mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def variance(xs) -> float:
    xs = list(xs)
    if len(xs) < 2:
        return 0.0
    m = mean(xs)
    return sum((x - m) ** 2 for x in xs) / (len(xs) - 1)


def mean_ci(xs):
    """(mean, low, high, n) with a 95% normal interval."""
    xs = list(xs)
    n = len(xs)
    m = mean(xs)
    half = Z95 * math.sqrt(variance(xs) / n) if n > 1 else 0.0
    return m, m - half, m + half, n


def paired_diff(a, b):
    """Difference a - b on matched units: (mean, low, high, n). The pairing removes shared luck."""
    a, b = list(a), list(b)
    if len(a) != len(b):
        raise ValueError("paired samples must have the same length")
    return mean_ci([x - y for x, y in zip(a, b)])


def bootstrap_ci(xs, seed: int = 1, reps: int = 400, stat=mean):
    """(statistic, low, high) by resampling, with seeded draws so the interval is reproducible."""
    xs = list(xs)
    n = len(xs)
    if n == 0:
        return 0.0, 0.0, 0.0
    vals = sorted(stat([xs[draw_int(seed, 0, n - 1, "boot", r, i)] for i in range(n)]) for r in range(reps))
    return stat(xs), vals[int(0.025 * reps)], vals[min(reps - 1, int(0.975 * reps))]


def wilson(k: int, n: int):
    """(share, low, high) for k successes of n, Wilson 95% interval."""
    if n == 0:
        return 0.0, 0.0, 1.0
    p = k / n
    d = 1 + Z95 ** 2 / n
    centre = (p + Z95 ** 2 / (2 * n)) / d
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95 ** 2 / (4 * n * n)) / d
    return p, max(0.0, centre - half), min(1.0, centre + half)


def diff_props(k1, n1, k2, n2):
    """Difference of two shares: (diff, low, high)."""
    if not n1 or not n2:
        return 0.0, 0.0, 0.0
    p1, p2 = k1 / n1, k2 / n2
    half = Z95 * math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    return p1 - p2, p1 - p2 - half, p1 - p2 + half


def pct(x: float, digits: int = 1) -> str:
    return f"{100 * x:.{digits}f}%"
