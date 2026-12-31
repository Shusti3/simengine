"""k-means with seeded starts, so the same data always gives the same clusters."""

from __future__ import annotations

from ..rng import draw_int


def _d2(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b))


def kmeans(rows, k: int, seed: int = 1, iters: int = 30):
    """Returns (labels, centers). Starts are spread out (farthest-point), then Lloyd's steps."""
    n = len(rows)
    if n == 0:
        return [], []
    k = min(k, n)
    centers = [rows[draw_int(seed, 0, n - 1, "kmeans", 0)][:]]
    dist = [_d2(r, centers[0]) for r in rows]
    while len(centers) < k:
        i = max(range(n), key=lambda j: (dist[j], -j))
        centers.append(rows[i][:])
        dist = [min(d, _d2(r, centers[-1])) for d, r in zip(dist, rows)]
    labels = [0] * n
    for _ in range(iters):
        new = [min(range(k), key=lambda c: (_d2(r, centers[c]), c)) for r in rows]
        if new == labels and _ > 0:
            break
        labels = new
        for c in range(k):
            members = [r for r, lab in zip(rows, labels) if lab == c]
            if members:
                centers[c] = [sum(col) / len(members) for col in zip(*members)]
    return labels, centers
