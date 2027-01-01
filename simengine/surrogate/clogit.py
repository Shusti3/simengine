"""A sparse conditional logit: the whole learner behind the surrogate agent.

One decision is a set of alternatives. Each alternative is a short list of
named features. The model holds one weight per feature name, and the chance of
an alternative is its score's share after a softmax:

    P(alternative j) = exp(w . x_j) / sum over k of exp(w . x_k)

Picking a store and a cell, handling a message and asking a question all fit
this one shape (see `features.py`), so one small learner serves every kind of
decision. It is trained by Adagrad, one decision at a time, in an order fixed
by the seed, so the same data and seed give the same weights on every machine.
"""

from __future__ import annotations

import math

from ..rng import draw_ppm


class CLogit:
    """A conditional logit: one weight per feature, a choice among alternatives by softmax of their scores.

    An alternative is a dict of feature name to value. Small, readable, and fitted with a seeded Adagrad.
    """
    def __init__(self, l2: float = 1e-4):
        self.l2 = l2
        self.w = {}                     # feature name -> weight

    # ---- scoring -------------------------------------------------------------------------------
    def scores(self, alts) -> list:
        """The linear score of each alternative."""
        w = self.w
        return [sum(w.get(f, 0.0) * v for f, v in a.items()) for a in alts]

    def probs(self, alts) -> list:
        """The chance of each alternative: softmax of the scores."""
        s = self.scores(alts)
        top = max(s)
        e = [math.exp(x - top) for x in s]
        z = sum(e)
        return [x / z for x in e]

    # ---- training -------------------------------------------------------------------------------
    def fit(self, groups, epochs: int = 10, lr: float = 0.4, seed: int = 1) -> "CLogit":
        """groups: [(alternatives, index of the chosen one)]. Returns self."""
        names = {}
        packed = []
        for alts, chosen in groups:
            rows = []
            for a in alts:
                rows.append(([names.setdefault(f, len(names)) for f in a], list(a.values())))
            packed.append((rows, chosen))
        k = len(names)
        w = [0.0] * k
        for f, i in names.items():
            w[i] = self.w.get(f, 0.0)
        g2 = [1e-8] * k
        l2, exp, sqrt = self.l2, math.exp, math.sqrt
        for epoch in range(epochs):
            order = sorted(range(len(packed)), key=lambda i: draw_ppm(seed, "clogit", epoch, i))
            for gi in order:
                rows, chosen = packed[gi]
                s = [sum(w[i] * v for i, v in zip(idx, vals)) for idx, vals in rows]
                top = max(s)
                e = [exp(x - top) for x in s]
                z = sum(e)
                for j, (idx, vals) in enumerate(rows):
                    g = e[j] / z - (1.0 if j == chosen else 0.0)
                    if -1e-4 < g < 1e-4:
                        continue
                    for i, v in zip(idx, vals):
                        grad = g * v + l2 * w[i]
                        g2[i] += grad * grad
                        w[i] -= lr * grad / sqrt(g2[i])
        self.w = {f: w[i] for f, i in names.items()}
        return self

    def loss(self, groups) -> float:
        """Mean negative log likelihood of the chosen alternatives."""
        total = 0.0
        for alts, chosen in groups:
            total -= math.log(max(1e-12, self.probs(alts)[chosen]))
        return total / max(1, len(groups))
