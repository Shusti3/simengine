"""Causal learning from twins, and what a brand can prove without them.

Inside the engine every member has a twin that lives the same life under a
silent seller, so the effect of a playbook on ONE member is observed directly.
No real brand has that. This module holds the three things that follow:

1. `effect_tree`  where the effect is large and where it is small, as a short
   readable tree. It is "honest": one half of the members chooses the splits,
   the other half estimates the effect in each leaf, so a leaf's number is not
   inflated by the search that found it.
2. `policy_tree`  a short rule that picks one playbook per member. It is
   learned on a training half and scored on a held-out half.
3. `holdout_trial`  what a brand can measure in reality: a random holdout group
   and a difference in means. Because the engine also knows the truth (from the
   twins), it can say how biased that estimate is, how often its interval
   covers the truth, and how many members the brand needs.

Floats are allowed here, as everywhere in `simengine.infer`. Nothing in this
file flows back into the kernel.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import NormalDist

from ..rng import draw_ppm
from .stats import Z95, mean, mean_ci, variance

_NORMAL = NormalDist()


# ---- splits ---------------------------------------------------------------------------------------
def _candidate_splits(rows, idx, attrs, max_levels: int = 6, cuts: int = 4):
    """Every split worth trying at a node: (attribute, operator, value).

    An attribute with few distinct values is split one value against the rest.
    A numeric attribute with many values is split at a few evenly spaced ranks.
    """
    out = []
    for a in attrs:
        values = sorted({rows[i][a] for i in idx}, key=lambda v: (str(type(v)), v))
        if len(values) < 2:
            continue
        numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)
        if numeric and len(values) > max_levels:
            ordered = sorted(rows[i][a] for i in idx)
            seen = set()
            for c in range(1, cuts + 1):
                t = ordered[len(ordered) * c // (cuts + 1)]
                if t not in seen and t != ordered[-1]:
                    seen.add(t)
                    out.append((a, "<=", t))
        else:
            for v in values[:-1] if len(values) == 2 else values:
                out.append((a, "==", v))
    return out


def _goes_yes(row, rule) -> bool:
    a, op, v = rule
    return row[a] <= v if op == "<=" else row[a] == v


def _rule_text(rule, yes: bool) -> str:
    a, op, v = rule
    if op == "<=":
        return f"{a} <= {v}" if yes else f"{a} > {v}"
    if isinstance(v, bool):
        return f"{a}: {'yes' if v == yes else 'no'}"
    return f"{a} = {v}" if yes else f"{a} other than {v}"


@dataclass
class Leaf:
    """A group of members at the end of a tree. Its effect is estimated on the half that did not choose the splits."""
    path: tuple                 # the rules from the root, as text
    n: int                      # members of the estimating half in this leaf
    effect: float
    low: float
    high: float
    arm: str = ""               # policy trees: the playbook given in this leaf
    build_effect: float = 0.0   # the (optimistic) number from the half that chose the splits

    @property
    def rule(self) -> str:
        """The leaf's rules from the root as one sentence ("everyone" for a tree with no split)."""
        return " and ".join(self.path) if self.path else "everyone"


@dataclass
class Tree:
    """A binary tree over member attributes. A node holds either a rule with two branches or a leaf."""
    rule: tuple | None = None
    yes: "Tree | None" = None
    no: "Tree | None" = None
    leaf: Leaf | None = None
    attrs: tuple = field(default_factory=tuple)

    def find(self, row) -> Leaf:
        """The leaf a member's row falls into."""
        node = self
        while node.leaf is None:
            node = node.yes if _goes_yes(row, node.rule) else node.no
        return node.leaf

    def leaves(self) -> list:
        """All leaves, left to right."""
        if self.leaf is not None:
            return [self.leaf]
        return self.yes.leaves() + self.no.leaves()

    def depth(self) -> int:
        """Number of rules on the longest path from the root."""
        return 0 if self.leaf is not None else 1 + max(self.yes.depth(), self.no.depth())


# ---- honest effect tree ---------------------------------------------------------------------------
def effect_tree(rows, effects, attrs, *, depth: int = 3, min_leaf: int = 20, seed: int = 1) -> Tree:
    """An honest tree of per-member effects.

    rows     one dict of attributes per member
    effects  the member's effect (with twins: outcome minus the twin's outcome)
    attrs    the attributes the tree may split on

    The members are cut in two halves by a seeded draw. The first half chooses
    the splits (the split that separates the effect best). The second half
    alone estimates the effect and its 95% interval in each leaf.
    """
    idx = range(len(rows))
    build = [i for i in idx if draw_ppm(seed, "honest", i) < 500_000]
    est = [i for i in idx if draw_ppm(seed, "honest", i) >= 500_000]

    def grow(b_idx, e_idx, path, d):
        best = None
        if d > 0 and len(b_idx) >= 2 * min_leaf:
            for rule in _candidate_splits(rows, b_idx, attrs):
                yes = [i for i in b_idx if _goes_yes(rows[i], rule)]
                no = [i for i in b_idx if not _goes_yes(rows[i], rule)]
                e_yes = sum(1 for i in e_idx if _goes_yes(rows[i], rule))
                if min(len(yes), len(no)) < min_leaf or min(e_yes, len(e_idx) - e_yes) < min_leaf:
                    continue
                my, mn = mean(effects[i] for i in yes), mean(effects[i] for i in no)
                score = len(yes) * len(no) * (my - mn) ** 2 / len(b_idx)   # between-group sum of squares
                if best is None or score > best[0] + 1e-9:
                    best = (score, rule, yes, no)
        if best is None or best[0] <= 0:
            vals = [effects[i] for i in e_idx]
            m, lo, hi, _ = mean_ci(vals) if vals else (0.0, 0.0, 0.0, 0)
            return Tree(leaf=Leaf(tuple(path), len(vals), m, lo, hi,
                                  build_effect=mean(effects[i] for i in b_idx) if b_idx else 0.0))
        _, rule, yes, no = best
        e_yes = [i for i in e_idx if _goes_yes(rows[i], rule)]
        e_no = [i for i in e_idx if not _goes_yes(rows[i], rule)]
        return Tree(rule, grow(yes, e_yes, path + [_rule_text(rule, True)], d - 1),
                    grow(no, e_no, path + [_rule_text(rule, False)], d - 1))

    tree = grow(build, est, [], depth)
    tree.attrs = tuple(attrs)
    return tree


# ---- policy tree ----------------------------------------------------------------------------------
def policy_tree(rows, gains: dict, attrs, train, *, depth: int = 2, min_leaf: int = 20,
                min_z: float = 2.0) -> Tree:
    """A short rule that gives each member one arm. Learned on the members in `train` only.

    gains  {arm name: [gain per member]}. Add an arm of zeros for "stay silent".

    The root gives everyone the arm that is best on average. A split is kept
    only when, in at least one of its two parts, another arm beats the arm
    inherited from above by `min_z` standard errors of the paired difference.
    Without that guard a tree happily "finds" a rule in noise and then loses
    on members it has not seen. The search is greedy, so the result is a good
    short rule, not the best possible one.
    """
    arms = list(gains)

    def best_arm(idx):
        sums = {a: sum(gains[a][i] for i in idx) for a in arms}
        return max(arms, key=lambda a: (sums[a], -arms.index(a)))

    def switch(idx, parent):
        """(arm, gain over the parent's arm) for one part; stays with the parent unless clearly better."""
        arm = best_arm(idx)
        if arm == parent or len(idx) < 2:
            return parent, 0.0
        diffs = [gains[arm][i] - gains[parent][i] for i in idx]
        m, var = mean(diffs), variance(diffs)
        if m <= 0 or (var > 0 and m / math.sqrt(var / len(diffs)) < min_z):
            return parent, 0.0
        return arm, m * len(diffs)

    def grow(idx, path, d, arm):
        best = None
        if d > 0 and len(idx) >= 2 * min_leaf:
            for rule in _candidate_splits(rows, idx, attrs):
                yes = [i for i in idx if _goes_yes(rows[i], rule)]
                no = [i for i in idx if not _goes_yes(rows[i], rule)]
                if min(len(yes), len(no)) < min_leaf:
                    continue
                (a_yes, g_yes), (a_no, g_no) = switch(yes, arm), switch(no, arm)
                if g_yes + g_no > 1e-9 and (best is None or g_yes + g_no > best[0] + 1e-9):
                    best = (g_yes + g_no, rule, yes, no, a_yes, a_no)
        if best is None:
            vals = [gains[arm][i] for i in idx]
            m, lo, hi, _ = mean_ci(vals) if vals else (0.0, 0.0, 0.0, 0)
            return Tree(leaf=Leaf(tuple(path), len(vals), m, lo, hi, arm=arm, build_effect=m))
        _, rule, yes, no, a_yes, a_no = best
        return Tree(rule, grow(yes, path + [_rule_text(rule, True)], d - 1, a_yes),
                    grow(no, path + [_rule_text(rule, False)], d - 1, a_no))

    train = list(train)
    tree = grow(train, [], depth, best_arm(train))
    tree.attrs = tuple(attrs)
    return tree


def policy_value(tree: Tree, rows, gains: dict, idx) -> list:
    """The gain of each member in `idx` when the tree chooses the arm."""
    return [gains[tree.find(rows[i]).arm][i] for i in idx]


# ---- what a brand can prove with a holdout group -----------------------------------------------------
def _z_power(power: float) -> float:
    return _NORMAL.inv_cdf(power)


def members_needed(sd_treated: float, sd_holdout: float, effect: float, *, holdout_share: float = 0.5,
                   power: float = 0.8) -> int:
    """Members a brand needs so that a random holdout shows `effect` with the given power (two-sided 5%)."""
    if effect == 0:
        return 0
    z = Z95 + _z_power(power)
    var = sd_treated ** 2 / (1.0 - holdout_share) + sd_holdout ** 2 / holdout_share
    return int(math.ceil(z * z * var / (effect * effect)))


def pairs_needed(sd_diff: float, effect: float, *, power: float = 0.8) -> int:
    """Member and twin pairs the engine needs for the same power. Twins exist only in a simulation."""
    if effect == 0:
        return 0
    z = Z95 + _z_power(power)
    return int(math.ceil(z * z * sd_diff ** 2 / (effect * effect)))


def _adjust(y, x):
    """Remove from y the part a pre-period covariate predicts (the CUPED adjustment)."""
    vx = variance(x)
    if vx <= 0:
        return list(y), 0.0
    mx, my = mean(x), mean(y)
    theta = sum((a - mx) * (b - my) for a, b in zip(x, y)) / (len(x) - 1) / vx
    return [b - theta * (a - mx) for a, b in zip(x, y)], theta


def holdout_trial(treated, control, *, holdout_ppm: int = 200_000, reps: int = 400, seed: int = 1,
                  covariate=None) -> dict:
    """Replay a brand's holdout test many times against the truth the engine knows.

    treated[i]  member i's outcome when the playbook runs
    control[i]  the same member's outcome under a silent seller (the twin)

    In each replay members are put in the holdout group at random. The brand
    sees `treated` only for the others and `control` only for the holdout, and
    reports the difference in means with a 95% interval. The truth is the mean
    of treated minus control over all members.

    With `covariate` (something measured before the test, such as each
    member's profit in an earlier period) both groups are first adjusted by it.
    """
    n = len(treated)
    truth = mean(t - c for t, c in zip(treated, control))
    ests, covers, detects, widths = [], 0, 0, []
    for r in range(reps):
        hold = [draw_ppm(seed, "holdout", r, i) < holdout_ppm for i in range(n)]
        ys = [control[i] if hold[i] else treated[i] for i in range(n)]
        if covariate is not None:
            # the slope is fitted inside each group and pooled, so the treatment effect is not absorbed
            t_idx = [i for i in range(n) if not hold[i]]
            h_idx = [i for i in range(n) if hold[i]]
            if len(t_idx) > 2 and len(h_idx) > 2:
                _, th_t = _adjust([ys[i] for i in t_idx], [covariate[i] for i in t_idx])
                _, th_h = _adjust([ys[i] for i in h_idx], [covariate[i] for i in h_idx])
                theta = (th_t * len(t_idx) + th_h * len(h_idx)) / n
                mx = mean(covariate)
                ys = [ys[i] - theta * (covariate[i] - mx) for i in range(n)]
        a = [ys[i] for i in range(n) if not hold[i]]
        b = [ys[i] for i in range(n) if hold[i]]
        if len(a) < 2 or len(b) < 2:
            continue
        est = mean(a) - mean(b)
        se = math.sqrt(variance(a) / len(a) + variance(b) / len(b))
        ests.append(est)
        widths.append(Z95 * se)
        covers += abs(est - truth) <= Z95 * se
        detects += abs(est) > Z95 * se
    k = len(ests)
    return {"truth": truth, "mean_estimate": mean(ests), "bias": mean(ests) - truth,
            "sd_estimate": math.sqrt(variance(ests)) if k > 1 else 0.0, "coverage": covers / k if k else 0.0,
            "power": detects / k if k else 0.0, "half_width": mean(widths), "replays": k,
            "members": n, "holdout_share": holdout_ppm / 1_000_000}


__all__ = ["Leaf", "Tree", "effect_tree", "policy_tree", "policy_value", "members_needed", "pairs_needed",
           "holdout_trial"]
