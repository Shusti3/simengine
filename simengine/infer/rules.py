"""Readable rules over outcomes: segment tables, a decision list, a variance split."""

from __future__ import annotations

from .stats import mean, mean_ci


def segment_table(units, value, attrs):
    """Mean of `value(unit)` for each value of each attribute: rows of
    (attribute, value, n, mean, low, high), strongest first."""
    out = []
    for name, get in attrs.items():
        groups = {}
        for u in units:
            groups.setdefault(get(u), []).append(value(u))
        for key, xs in groups.items():
            m, lo, hi, n = mean_ci(xs)
            out.append((name, key, n, m, lo, hi))
    return sorted(out, key=lambda r: (-r[3], r[0], str(r[1])))


def decision_list(units, value, attrs, max_rules: int = 4, min_n: int = 40):
    """A short ordered list of rules: "if attribute = value then expect m", else the rest.

    Greedy: take the segment whose mean is furthest from the rest with an
    interval that excludes the rest's mean, remove its units, repeat.
    """
    rest = list(units)
    rules = []
    for _ in range(max_rules):
        base = mean(value(u) for u in rest)
        best = None
        for name, key, n, m, lo, hi in segment_table(rest, value, attrs):
            if n < min_n or n == len(rest) or lo <= base <= hi:
                continue
            if best is None or abs(m - base) > abs(best[3] - base):
                best = (name, key, n, m, lo, hi)
        if best is None:
            break
        rules.append(best)
        get = attrs[best[0]]
        rest = [u for u in rest if get(u) != best[1]]
    m, lo, hi, n = mean_ci([value(u) for u in rest]) if rest else (0.0, 0.0, 0.0, 0)
    return rules, ("otherwise", "", n, m, lo, hi)


def variance_split(units, value, attrs):
    """Share of the variance of `value` that each attribute explains on its own (eta squared)."""
    xs = [value(u) for u in units]
    total = sum((x - mean(xs)) ** 2 for x in xs)
    out = []
    for name, get in attrs.items():
        groups = {}
        for u, x in zip(units, xs):
            groups.setdefault(get(u), []).append(x)
        between = sum(len(g) * (mean(g) - mean(xs)) ** 2 for g in groups.values())
        out.append((name, between / total if total else 0.0, len(groups)))
    return sorted(out, key=lambda r: -r[1])
