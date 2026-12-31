"""A linear support vector machine (Pegasos), deterministic.

Its use here is twofold: the weights say which early moves go with a later
outcome, and the cases closest to the boundary are the ones whose outcome is
still open. Those are the cases worth forking.
"""

from __future__ import annotations

from ..rng import draw_int


class LinearSVM:
    def __init__(self, lam: float = 0.01, epochs: int = 15, seed: int = 1):
        self.lam, self.epochs, self.seed = lam, epochs, seed
        self.w, self.b = [], 0.0

    def fit(self, X, y):
        """`y` holds 0/1 labels."""
        n, k = len(X), len(X[0]) if X else 0
        w, b, t = [0.0] * k, 0.0, 0
        ys = [1.0 if v else -1.0 for v in y]
        for epoch in range(self.epochs):
            for step in range(n):
                t += 1
                i = draw_int(self.seed, 0, n - 1, "svm", epoch, step)
                eta = 1.0 / (self.lam * t)
                margin = ys[i] * (sum(a * c for a, c in zip(w, X[i])) + b)
                w = [(1 - eta * self.lam) * a for a in w]
                if margin < 1:
                    w = [a + eta * ys[i] * c for a, c in zip(w, X[i])]
                    b += eta * ys[i] * 0.1
        self.w, self.b = w, b
        return self

    def score(self, x) -> float:
        return sum(a * c for a, c in zip(self.w, x)) + self.b

    def predict(self, X):
        return [1 if self.score(x) > 0 else 0 for x in X]

    def accuracy(self, X, y) -> float:
        if not X:
            return 0.0
        return sum(1 for p, v in zip(self.predict(X), y) if p == (1 if v else 0)) / len(X)

    def borderline(self, X, k: int = 10):
        """Indices of the k cases closest to the boundary: where a fork tells the most."""
        return sorted(range(len(X)), key=lambda i: (abs(self.score(X[i])), i))[:k]

    def top_weights(self, names, k: int = 8):
        order = sorted(range(len(self.w)), key=lambda i: -abs(self.w[i]))[:k]
        return [(names[i], self.w[i]) for i in order]
