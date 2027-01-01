"""The market as a game: what happens to a playbook when the rivals act too.

Everything before this module measures our brand against rivals that only
hold a price list. Here a rival gets a policy of its own (`RunSpec.rivals`,
handled in `simengine/engine.py` under "rivals that act") and the question
becomes the one a brand should ask before it builds on reaching out: does the
advantage survive when everybody reaches out, or does the agent mute all?

What is here

- `play` runs every pair (our strategy, the rival's strategy) on the same
  members and returns a `Game`: two payoff tables and the facts of each cell.
- `pure_equilibria` and `mixed_equilibria` find the Nash equilibria of that
  two-player game. The mixed ones come from support enumeration, solved with
  exact fractions, so a result is an equilibrium of the table and not of a
  rounding error.
- `Game.margin` says how firmly a cell holds: the smallest gain either side
  gives up by moving away, in standard errors. The tables are estimates from a
  finite number of members; an equilibrium that rests on less than two
  standard errors is reported as not settled.
- `fictitious_play` is a second, independent route to an equilibrium (Brown
  1951; it converges for the games Robinson 1951 and Miyasawa 1961 cover, and
  is used here only as a cross-check with its exploitability stated).
- `arms_race` is iterated best response with the playbook search of
  `simengine.evolve`: the rival looks for its best playbook against ours, we
  look for ours against theirs, and so on. Each side searches on one group of
  members and every profile is measured on members neither search saw. A side
  changes its playbook only when the new one beats its current one on the
  training members by more than sampling error; without that guard the race
  is driven by the luck of a small search.

What this is not: a prediction of what rivals will do. A rival here is a
second brand with the same tools as ours and a policy we hand it or a search
finds for it. The shared patience of the owner and the crowding rule of the
scripted agent are assumptions (see `docs/DESIGN.md`, "Rivals that act").
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from itertools import combinations

from .actors.seller import Playbook, Silent
from .driver import run_many
from .engine import RunSpec
from .evolve import SEED_PLAYBOOK, Arena, MutationProposer, canonical, search
from .infer import paired_diff


# ---- the payoff tables ------------------------------------------------------------------------
@dataclass
class Cell:
    """One pair of strategies, measured on the same members as every other cell."""
    ours: list                   # our brand's profit per member, minor units
    theirs: list                 # the rival side's profit per member, minor units
    facts: dict                  # approaches and mutes on both sides, decisions

    @property
    def n(self) -> int:
        """Members in this cell."""
        return len(self.ours)


@dataclass
class Game:
    """Every pair of (our strategy, the rival side's strategy), run on the same members."""
    rows: list                   # names of our strategies
    cols: list                   # names of the rival side's strategies
    cells: dict                  # (row index, column index) -> Cell
    rival_ids: tuple = ("rival_big",)
    decisions: int = 0

    def A(self) -> list:
        """Our payoff table: total profit over the members, a whole number per cell."""
        return [[sum(self.cells[i, j].ours) for j in range(len(self.cols))] for i in range(len(self.rows))]

    def B(self) -> list:
        """The rival side's payoff table."""
        return [[sum(self.cells[i, j].theirs) for j in range(len(self.cols))] for i in range(len(self.rows))]

    def per_member(self, i: int, j: int) -> tuple:
        """Mean profit per member in cell (i, j): (ours, the rival side's)."""
        c = self.cells[i, j]
        return sum(c.ours) / c.n, sum(c.theirs) / c.n

    def our_edge(self, i: int, j: int, base: int = 0) -> tuple:
        """What our strategy `i` adds over our strategy `base` while the rival plays `j`: (mean, low, high)."""
        m, lo, hi, _ = paired_diff(self.cells[i, j].ours, self.cells[base, j].ours)
        return m, lo, hi

    def their_edge(self, i: int, j: int, base: int = 0) -> tuple:
        """What the rival's strategy `j` adds to the rival over `base` while we play `i`."""
        m, lo, hi, _ = paired_diff(self.cells[i, j].theirs, self.cells[i, base].theirs)
        return m, lo, hi

    def margin(self, i: int, j: int) -> dict:
        """How firmly the cell (i, j) holds as an equilibrium.

        For each side: the smallest amount per member it would give up by switching to another strategy
        (negative when a switch pays), and that amount in standard errors of the paired difference.
        """
        def side(mine, alts):
            worst = None
            for other in alts:
                m, lo, hi, _ = paired_diff(mine, other)
                se = (hi - lo) / 3.92 if hi > lo else 0.0
                z = m / se if se > 0 else (float("inf") if m > 0 else float("-inf") if m < 0 else 0.0)
                if worst is None or z < worst[1]:
                    worst = (m, z)
            return worst or (0.0, float("inf"))

        ours = side(self.cells[i, j].ours, [self.cells[k, j].ours for k in range(len(self.rows)) if k != i])
        theirs = side(self.cells[i, j].theirs,
                      [self.cells[i, k].theirs for k in range(len(self.cols)) if k != j])
        z = min(ours[1], theirs[1])
        return {"ours": ours[0], "ours_z": ours[1], "theirs": theirs[0], "theirs_z": theirs[1],
                "settled": z >= 2.0}


def _facts(results, rival_ids) -> dict:
    n = len(results)
    return {
        "our_approaches": sum(r.counts["approaches"] for r in results) / n,
        "our_muted": sum(1 for r in results if r.counts["muted"] or r.counts["muted_by_owner"]) / n,
        "their_approaches": sum(r.rivals[k]["approaches"] for r in results for k in rival_ids) / n,
        "their_muted": sum(1 for r in results
                           if any(r.rivals[k]["muted"] or r.rivals[k]["muted_by_owner"] for k in rival_ids)) / n,
        "all_muted": sum(1 for r in results
                         if (r.counts["muted"] or r.counts["muted_by_owner"])
                         and all(r.rivals[k]["muted"] or r.rivals[k]["muted_by_owner"] for k in rival_ids)) / n,
        "our_sales": sum(r.counts["sales_ours"] for r in results) / n,
        "their_sales": sum(r.rivals[k]["sales"] for r in results for k in rival_ids) / n,
        "decisions": sum(r.counts["decisions"] for r in results),
    }


def profile(pop, world, backend, ours, theirs, *, rival_ids=("rival_big",), seed: int = 1, horizon: int = 180,
            tag: str = "game") -> Cell:
    """Run one pair of policies on `pop`. A silent rival is run as a plain price list (`rivals=None`)."""
    rivals = None
    if theirs is not None and not isinstance(theirs, Silent):
        rivals = {rid: theirs for rid in rival_ids}
    res = run_many([RunSpec(hh, mk, world, ours, seed, horizon, "s0", tag, rivals=rivals) for hh, mk in pop],
                   backend)
    return Cell([r.profit for r in res], [sum(r.rivals[k]["profit"] for k in rival_ids) for r in res],
                _facts(res, rival_ids))


def play(pop, world, backend, ours: dict, theirs: dict, *, rival_ids=("rival_big",), seed: int = 1,
         horizon: int = 180) -> Game:
    """Every pair of strategies on the same members. `ours` and `theirs` map a name to a policy."""
    rows, cols = list(ours), list(theirs)
    cells, decisions = {}, 0
    for i, r in enumerate(rows):
        for j, c in enumerate(cols):
            cells[i, j] = profile(pop, world, backend, ours[r], theirs[c], rival_ids=rival_ids, seed=seed,
                                  horizon=horizon, tag=f"{r}|{c}")
            decisions += cells[i, j].facts["decisions"]
    return Game(rows, cols, cells, tuple(rival_ids), decisions)


# ---- equilibria of a table ---------------------------------------------------------------------
def pure_equilibria(A, B) -> list:
    """Cells where neither side gains by moving alone: [(row, column), ...]."""
    out = []
    for i in range(len(A)):
        for j in range(len(A[0])):
            if (all(A[i][j] >= A[k][j] for k in range(len(A)))
                    and all(B[i][j] >= B[i][k] for k in range(len(A[0])))):
                out.append((i, j))
    return out


def _solve(M, b):
    """Solve M x = b with exact fractions. None when the system has no single answer."""
    n = len(M)
    aug = [[Fraction(v) for v in row] + [Fraction(b[i])] for i, row in enumerate(M)]
    for col in range(n):
        piv = next((r for r in range(col, n) if aug[r][col] != 0), None)
        if piv is None:
            return None
        aug[col], aug[piv] = aug[piv], aug[col]
        p = aug[col][col]
        aug[col] = [v / p for v in aug[col]]
        for r in range(n):
            if r != col and aug[r][col] != 0:
                f = aug[r][col]
                aug[r] = [v - f * w for v, w in zip(aug[r], aug[col])]
    return [aug[r][n] for r in range(n)]


def _indifferent(P, own, other):
    """The mix of the `other` side over its support that makes every strategy in `own` pay the same.

    P[s][t] is the payoff of own strategy s against other strategy t. Returns (mix, value) or None.
    """
    k = len(other)
    M = [[P[s][t] for t in other] + [-1] for s in own] + [[1] * k + [0]]
    sol = _solve(M, [0] * k + [1])
    if sol is None or any(v < 0 for v in sol[:k]):
        return None
    return sol[:k], sol[k]


def mixed_equilibria(A, B, max_support: int | None = None) -> list:
    """Every Nash equilibrium with supports of equal size, by support enumeration.

    Returns a list of dicts: x (our mix), y (the rival's mix), ours and theirs (expected payoffs), all
    exact fractions. Pure equilibria are the ones with supports of size one. A game with a tie between
    whole strategies (a degenerate game) can have more equilibria than this lists; `pure_equilibria`
    still finds every pure one.
    """
    m, n = len(A), len(A[0])
    Bt = [[B[i][j] for i in range(m)] for j in range(n)]       # the rival's payoff, its strategy first
    top = min(m, n, max_support or min(m, n))
    found, seen = [], set()
    for k in range(1, top + 1):
        for I in combinations(range(m), k):
            for J in combinations(range(n), k):
                ys = _indifferent(A, I, J)                     # the rival's mix makes our support indifferent
                xs = _indifferent(Bt, J, I)                    # our mix makes the rival's support indifferent
                if ys is None or xs is None:
                    continue
                (yv, u), (xv, v) = ys, xs
                x = [Fraction(0)] * m
                y = [Fraction(0)] * n
                for idx, val in zip(I, xv):
                    x[idx] = val
                for idx, val in zip(J, yv):
                    y[idx] = val
                if any(sum(A[i][j] * y[j] for j in range(n)) > u for i in range(m)):
                    continue                                   # we would rather play something outside
                if any(sum(B[i][j] * x[i] for i in range(m)) > v for j in range(n)):
                    continue
                key = (tuple(x), tuple(y))
                if key not in seen:
                    seen.add(key)
                    found.append({"x": x, "y": y, "ours": u, "theirs": v})
    return found


def exploitability(A, B, x, y) -> tuple:
    """What each side could still gain by its best single move against the other's mix: (ours, theirs)."""
    m, n = len(A), len(A[0])
    u = sum(A[i][j] * x[i] * y[j] for i in range(m) for j in range(n))
    v = sum(B[i][j] * x[i] * y[j] for i in range(m) for j in range(n))
    best_u = max(sum(A[i][j] * y[j] for j in range(n)) for i in range(m))
    best_v = max(sum(B[i][j] * x[i] for i in range(m)) for j in range(n))
    return best_u - u, best_v - v


def fictitious_play(A, B, rounds: int = 2000) -> dict:
    """Both sides answer the other's play so far, again and again. Returns the mixes they end with.

    Ties go to the first strategy, so the result is repeatable. The mixes are an equilibrium only as far
    as `exploitability` of the returned mixes is near zero; it is returned with them.
    """
    m, n = len(A), len(A[0])
    cx, cy = [0] * m, [0] * n
    i, j = 0, 0
    for _ in range(rounds):
        cx[i] += 1
        cy[j] += 1
        i = max(range(m), key=lambda s: (sum(A[s][t] * cy[t] for t in range(n)), -s))
        j = max(range(n), key=lambda t: (sum(B[s][t] * cx[s] for s in range(m)), -t))
    x = [Fraction(c, rounds) for c in cx]
    y = [Fraction(c, rounds) for c in cy]
    eu, ev = exploitability(A, B, x, y)
    return {"x": x, "y": y, "exploit_ours": eu, "exploit_theirs": ev}


def dominant(P, by_rows: bool = True):
    """The index of a strategy that is a best answer to everything the other side can do, or None."""
    if not by_rows:
        P = [list(col) for col in zip(*P)]
    for s in range(len(P)):
        if all(P[s][t] >= P[k][t] for t in range(len(P[0])) for k in range(len(P))):
            return s
    return None


# ---- iterated best response with the playbook search ---------------------------------------------
class _StepsOnly:
    """A rival's shelf is its public price list in this engine, so a search for a rival edits steps only."""

    def __init__(self, inner):
        self.inner = inner

    def propose(self, parents, count, generation):
        out = []
        for data, note in self.inner.propose(parents, count, generation):
            out.append(({k: v for k, v in data.items() if k not in ("shelf", "shelf_rules")}, note))
        return out


@dataclass
class Step:
    """The state of an arms race after one move, measured on members no search saw."""
    round: int
    mover: str                   # "start" | "rival" | "ours"
    ours: dict                   # our playbook after this step (plain data; {} is silence)
    theirs: dict                 # the rival's playbook after this step
    our_gain: tuple              # ours against our silence with the rival as is: (mean, low, high)
    their_gain: tuple            # the rival's against its silence with us as is
    facts: dict
    searched: int = 0            # playbooks scored by the mover's search
    note: str = ""               # the last change in the playbook the search ended on
    changed: bool = False        # the mover took that playbook (it beat the current one clear of noise)


@dataclass
class Race:
    """An arms race: its steps in order, and whether the last round changed neither playbook."""
    steps: list
    decisions: int = 0
    settled: bool = False        # the last round changed neither playbook
    train: int = 0
    test: int = 0
    extra: dict = field(default_factory=dict)


def _policy(data: dict):
    return Playbook(data) if data else Silent()


def arms_race(train, test, world, backend, *, ours: dict, theirs: dict | None = None, rounds: int = 2,
              generations: int = 3, children: int = 5, rival: str = "rival_big", seed: int = 1,
              horizon: int = 180, mute_cost: int = 400, min_z: float = 2.0) -> Race:
    """Iterated best response. The rival moves first in every round, then we answer.

    `train` is what the searches see, `test` is where every profile is measured. Both are lists of
    (household, market). A side takes the playbook its search ended on only when, on the training
    members, it adds more than the side's current playbook by at least `min_z` standard errors of the
    paired difference. Two is the cautious setting; a lower value lets a side move on weaker evidence,
    as an impatient rival would, and the measurement on the other members shows what the move was worth.
    """
    ours = dict(ours)
    theirs = dict(theirs or {})
    decisions = 0

    def run(po, pt):
        nonlocal decisions
        cell = profile(test, world, backend, po, pt, rival_ids=(rival,), seed=seed, horizon=horizon)
        decisions += cell.facts["decisions"]
        return cell

    nobody = run(Silent(), Silent())

    def measure(rnd, mover, searched=0, note="", changed=False):
        po, pt = _policy(ours), _policy(theirs)
        both, no_us, no_them = run(po, pt), run(Silent(), pt), run(po, Silent())
        facts = dict(both.facts, our_profit=sum(both.ours) / both.n, their_profit=sum(both.theirs) / both.n,
                     our_gain_alone=paired_diff(no_them.ours, nobody.ours)[0])
        return Step(rnd, mover, dict(ours), dict(theirs), paired_diff(both.ours, no_us.ours)[:3],
                    paired_diff(both.theirs, no_them.theirs)[:3], facts, searched, note, changed)

    def clearly_better(arena, new: dict, old: dict) -> bool:
        if old and canonical(new) == canonical(old):
            return False
        a = arena.gains(new)
        b = arena.gains(old) if old else [0] * len(a)
        m, lo, hi, _ = paired_diff(a, b)
        se = (hi - lo) / 3.92
        return m > 0 and (se == 0 or m / se >= min_z)

    seed_steps = {k: v for k, v in SEED_PLAYBOOK.items() if k not in ("shelf", "shelf_rules")}
    steps = [measure(0, "start")]
    settled = False
    for rnd in range(1, rounds + 1):
        moved = False
        # the rival's move
        arena = Arena(train, world, backend, seed, horizon, mute_cost=mute_cost, rivals={}, side=rival,
                      ours=_policy(ours))
        found = search(arena, generations=generations, children=children,
                       starts=tuple(s for s in (theirs, seed_steps) if s),
                       proposer=_StepsOnly(MutationProposer(seed + 2 * rnd)), seed=seed + 2 * rnd)
        took = clearly_better(arena, found.best.playbook, theirs)
        if took:
            theirs, moved = dict(found.best.playbook, name=f"rival_r{rnd}"), True
        decisions += arena.ran
        steps.append(measure(rnd, "rival", found.scored, found.best.note, took))
        # our answer
        arena = Arena(train, world, backend, seed, horizon, mute_cost=mute_cost,
                      rivals={rival: _policy(theirs)} if theirs else None)
        found = search(arena, generations=generations, children=children, starts=(ours, SEED_PLAYBOOK),
                       proposer=MutationProposer(seed + 2 * rnd + 1), seed=seed + 2 * rnd + 1)
        took = clearly_better(arena, found.best.playbook, ours)
        if took:
            ours, moved = dict(found.best.playbook, name=f"ours_r{rnd}"), True
        decisions += arena.ran
        steps.append(measure(rnd, "ours", found.scored, found.best.note, took))
        if not moved:
            settled = True
            break
    return Race(steps, decisions, settled, len(train), len(test))
