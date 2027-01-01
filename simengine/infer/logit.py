"""Logistic regression, and two things read from it.

- The price equivalent of a lever: how many percent of price it is worth to
  the agent. It is the lever's coefficient divided by the price coefficient.
- The flip point: the price gap at which the agent is indifferent.

Both are fitted on a fixed grid of price gaps sent in one round, so no
decision depends on an earlier answer (which a batch could not serve).
"""

from __future__ import annotations

import math

from .stats import Z95


def _solve(a, b):
    """Solve a x = b for a small symmetric matrix by Gauss-Jordan; also returns the inverse."""
    n = len(a)
    m = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("the design is singular: a column does not vary or repeats another")
        m[col], m[piv] = m[piv], m[col]
        d = m[col][col]
        m[col] = [v / d for v in m[col]]
        for r in range(n):
            if r != col and m[r][col] != 0.0:
                f = m[r][col]
                m[r] = [v - f * w for v, w in zip(m[r], m[col])]
    return [row[-1] for row in m], [row[n:2 * n] for row in m]


def logit_fit(X, y, l2: float = 1e-4, iters: int = 50):
    """Fit P(y=1) = sigmoid(X b). Returns (coefficients, covariance matrix). Include a constant column."""
    n, k = len(X), len(X[0])
    b = [0.0] * k
    cov = None
    for _ in range(iters):
        grad = [-l2 * v for v in b]
        hess = [[l2 if i == j else 0.0 for j in range(k)] for i in range(k)]
        for xi, yi in zip(X, y):
            z = sum(v * w for v, w in zip(xi, b))
            p = 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, z))))
            w = p * (1 - p)
            for i in range(k):
                if xi[i] == 0.0:
                    continue
                grad[i] += (yi - p) * xi[i]
                for j in range(k):
                    hess[i][j] += w * xi[i] * xi[j]
        step, cov = _solve(hess, grad)
        b = [v + s for v, s in zip(b, step)]
        if max(abs(s) for s in step) < 1e-8:
            break
    return b, cov


def _ratio_ci(b, cov, i, j):
    """-b[i]/b[j] with a delta-method 95% interval.

    Raises ValueError when the denominator cannot be told from zero (its own 95% interval includes
    zero): the price made no difference to the choices in these rows, for example an agent that always
    picks the same seller. A ratio over such a denominator is not a number worth printing: it can be
    astronomically large with an interval that contains everything, and a check that asks "is the truth
    inside the interval" would then pass for the wrong reason. Callers report that instead of a number.
    """
    if not math.isfinite(b[j]) or b[j] * b[j] <= Z95 * Z95 * max(cov[j][j], 0.0):
        raise ValueError("the price made no difference to the choices in these rows, so nothing can be "
                         "expressed as an amount of price")
    r = -b[i] / b[j]
    var = (cov[i][i] + r * r * cov[j][j] + 2 * r * cov[i][j]) / (b[j] * b[j])
    half = Z95 * math.sqrt(max(var, 0.0))
    return r, r - half, r + half


def price_equivalents(rows, levers, gap="gap_bp", outcome="ours", extra=()):
    """What each lever is worth in basis points of price.

    `rows` are dicts with the price gap in basis points (ours minus the rival,
    so positive means we cost more), 0/1 lever columns and the 0/1 outcome.
    Returns {lever: (bp, low, high)}, plus "_fit" with the raw numbers.
    """
    cols = ["const", gap, *levers, *extra]
    X = [[1.0] + [float(r.get(c, 0)) for c in cols[1:]] for r in rows]
    y = [float(r[outcome]) for r in rows]
    b, cov = logit_fit(X, y)
    out = {}
    for lev in levers:
        i = cols.index(lev)
        out[lev] = _ratio_ci(b, cov, i, 1)
    out["_fit"] = {"coef": dict(zip(cols, b)), "n": len(rows), "steepness_per_100bp": -b[1] * 100}
    return out


def flip_point(rows, gap="gap_bp", outcome="ours"):
    """The price gap (basis points) at which the pick is 50/50: (bp, low, high, steepness, n)."""
    X = [[1.0, float(r[gap])] for r in rows]
    y = [float(r[outcome]) for r in rows]
    b, cov = logit_fit(X, y)
    r, lo, hi = _ratio_ci(b, cov, 0, 1)
    return r, lo, hi, -b[1] * 100, len(rows)
