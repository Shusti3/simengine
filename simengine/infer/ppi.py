"""Prediction-powered inference: many cheap runs plus a few expensive ones, with a valid interval.

The setting: an outcome Y is expensive to get (a relationship played by a real
model), and a cheap stand-in f is available for everyone (the same
relationship played by the surrogate). On a small labelled group both are
known. The estimate is

    mean of Y on the labelled group  +  lam * (mean of f on the others - mean of f on the labelled group)

The second term moves the small-group mean by what the cheap stand-in says
about how that group differs from everyone else. Its variance is

    Var(Y - lam * f) / n  +  lam^2 * Var(f) / N

so a stand-in that tracks Y shrinks the interval, and a useless one cannot
hurt: with lam tuned as Cov(Y, f) / ((1 + n/N) Var(f)) the interval is never
wider than the classical one in large samples, and lam goes to zero when f
carries no information. The interval is valid whether or not f is any good,
because the labelled group alone anchors the level.

Sources: Angelopoulos, Bates, Fannjiang, Jordan, Zrnic, "Prediction-powered
inference", Science 2023; Angelopoulos, Duncan, Fannjiang, Zrnic, "PPI++",
2023 (the tuned lam). Evidence level of the method: Published.
"""

from __future__ import annotations

import math

from .stats import Z95, mean, variance


def _cov(a, b) -> float:
    if len(a) < 2:
        return 0.0
    ma, mb = mean(a), mean(b)
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (len(a) - 1)


def ppi_mean(y_labelled, f_labelled, f_unlabelled, lam: float | None = None) -> dict:
    """Estimate the mean of Y from few labelled units and many units with only the cheap stand-in.

    y_labelled    the expensive outcome on the labelled units
    f_labelled    the cheap stand-in on the same units, in the same order
    f_unlabelled  the cheap stand-in on the other units
    lam           None tunes it from the data; 1.0 is the original estimator; 0.0 ignores the stand-in
    """
    y, f, fu = list(y_labelled), list(f_labelled), list(f_unlabelled)
    n, big = len(y), len(fu)
    if n != len(f):
        raise ValueError("the labelled outcomes and their stand-ins must pair up")
    if n < 2:
        raise ValueError("at least two labelled units are needed")
    classical_var = variance(y) / n
    if lam is None:
        vf = variance(f + fu)
        lam = 0.0 if vf <= 0 or big == 0 else _cov(y, f) / ((1.0 + n / big) * vf)
        lam = max(0.0, min(1.5, lam))
    if big == 0:
        lam = 0.0
    est = mean(y) + (lam * (mean(fu) - mean(f)) if big else 0.0)
    var = variance([a - lam * b for a, b in zip(y, f)]) / n + (lam * lam * variance(fu) / big if big else 0.0)
    half = Z95 * math.sqrt(var)
    c_half = Z95 * math.sqrt(classical_var)
    return {"estimate": est, "low": est - half, "high": est + half, "lam": lam, "half_width": half,
            "classical": mean(y), "classical_low": mean(y) - c_half, "classical_high": mean(y) + c_half,
            "classical_half_width": c_half, "labelled": n, "unlabelled": big,
            "worth_labelled": n * classical_var / var if var > 0 else float(n),
            "stand_in_only": mean(f + fu)}


__all__ = ["ppi_mean"]
