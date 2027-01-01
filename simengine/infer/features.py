"""The move table as features: what an agent did, and in which order.

Each relationship becomes a vector of counts: single moves ("gatekeep:relay")
and pairs of moves in order ("gatekeep:relay>pick:choose"). Counting ordered
pairs is the simplest sequence kernel: two relationships are similar when
they share moves in the same order.
"""

from __future__ import annotations


def _token(m: dict, ours: str) -> str:
    t = f"{m['kind']}:{m['action']}"
    if m["kind"] == "pick" and m.get("target"):
        t += ":ours" if m["target"] == ours else ":rival"
    if m.get("flags"):
        t += ":flag"
    return t


def move_features(moves, ours: str, until_day: int | None = None, pairs: bool = True) -> dict:
    toks = [_token(m, ours) for m in moves if until_day is None or m["day"] <= until_day]
    f = {}
    for t in toks:
        f[t] = f.get(t, 0) + 1
    if pairs:
        for a, b in zip(toks, toks[1:]):
            k = a + ">" + b
            f[k] = f.get(k, 0) + 1
    return f


class FeatureSpace:
    """Turns feature dicts into dense, standardised rows with stable column order."""

    def __init__(self, dicts, min_count: int = 5):
        tally = {}
        for d in dicts:
            for k in d:
                tally[k] = tally.get(k, 0) + 1
        self.names = sorted(k for k, c in tally.items() if c >= min_count)
        rows = [[float(d.get(k, 0)) for k in self.names] for d in dicts]
        n = max(1, len(rows))
        self.mean = [sum(r[j] for r in rows) / n for j in range(len(self.names))]
        self.sd = [max(1e-9, (sum((r[j] - self.mean[j]) ** 2 for r in rows) / n) ** 0.5)
                   for j in range(len(self.names))]

    def row(self, d: dict):
        return [(float(d.get(k, 0)) - m) / s for k, m, s in zip(self.names, self.mean, self.sd)]

    def rows(self, dicts):
        return [self.row(d) for d in dicts]
