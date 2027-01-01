"""The search: propose playbooks, score them against the twins, keep the best of each kind.

The score of a playbook is the profit it adds per member over the twin (the
same members under a silent seller), less a charge for every member whose
agent or owner muted the brand, less a charge when it leaves more owners with
a purchase they regret than silence does. Profit alone would reward a playbook
that burns the relationship inside the simulated months.

The archive is a grid in the style of MAP-Elites (Mouret and Clune 2015): one
best playbook per combination of "how often it writes" and "how much discount
it gives". A search that keeps only the single best playbook converges on one
style; the grid keeps a good quiet playbook next to a good generous one, and
both stay available as parents.

Overfitting is the known failure of any search over a simulator, so the search
sees only the training members. The finalists are then scored once on members
it never saw, and the drop between the two numbers is reported.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..actors.seller import Playbook, Silent
from ..driver import run_many
from ..engine import RunSpec
from ..infer import mean_ci
from .genome import SEED_PLAYBOOK, canonical, validate
from .proposers import MutationProposer

CONTACT = ((0.0, "never writes"), (1.0, "up to once"), (3.0, "up to 3 times"), (8.0, "up to 8 times"),
           (float("inf"), "more than 8 times"))
DISCOUNT = ((0.005, "no discount"), (0.03, "under 3%"), (0.07, "3% to 7%"), (float("inf"), "over 7%"))


@dataclass
class Scored:
    playbook: dict
    note: str
    generation: int
    gain: float                  # added profit per member against the twin, minor units
    low: float
    high: float
    approaches: float            # per member
    muted: float                 # share of members who muted the brand
    regret: float                # regretted purchases per member beyond ordinary disappointment
    discount: float              # discount given as a share of list-price revenue
    fitness: float
    decisions: int = 0

    @property
    def cell(self) -> tuple:
        contact = next(name for top, name in CONTACT if self.approaches <= top)
        disc = next(name for top, name in DISCOUNT if self.discount <= top)
        return contact, disc

    def as_parent(self) -> dict:
        return {"playbook": self.playbook, "fitness": self.fitness, "gain": self.gain,
                "approaches": self.approaches, "muted": self.muted}


@dataclass
class Arena:
    """Members, a world and an agent backend to score playbooks on. The twins are run once."""
    pop: list
    world: object
    backend: object
    seed: int
    horizon: int = 180
    mute_cost: int = 400         # charged per muted member, minor units
    regret_cost: int = 3000      # charged per regretted purchase beyond ordinary disappointment
    regret_slack: float = 0.02   # regret rate allowed above the households' ordinary rate
    _twins: list = field(default=None, repr=False)

    def twins(self):
        if self._twins is None:
            self._twins = run_many([RunSpec(hh, mk, self.world, Silent(), self.seed, self.horizon, "s0", "twin")
                                    for hh, mk in self.pop], self.backend)
        return self._twins

    def score(self, data: dict, note: str = "", generation: int = 0) -> Scored:
        tw = self.twins()
        policy = Playbook(dict(data, name=data.get("name", "candidate")))
        res = run_many([RunSpec(hh, mk, self.world, policy, self.seed, self.horizon, "s0", "evolve")
                        for hh, mk in self.pop], self.backend)
        n = len(res)
        gain, lo, hi, _ = mean_ci([r.profit - t.profit for r, t in zip(res, tw)])
        muted = sum(1 for r in res if r.counts["muted"] or r.counts["muted_by_owner"]) / n
        # Owner-fit guard. Some purchases disappoint whatever the seller does (the household's own rate,
        # which only a simulation knows). What the guard charges is regret beyond that: an offer that
        # sells the owner something the owner did not want, such as a variant the seller chose.
        bad = sum(r.counts["returns"] + r.counts["bad_orders"] for r in res)
        sold = sum(r.counts["sales_ours"] + r.counts["returns"] for r in res)
        ordinary = sum(hh.disappoint_ppm for hh, _ in self.pop) / n / 1_000_000
        regret = max(0.0, bad / sold - ordinary - self.regret_slack) * sold / n if sold else 0.0
        revenue = sum(r.counts["revenue"] for r in res)
        given = sum(r.counts["discount_given"] for r in res)
        fitness = gain - self.mute_cost * muted - self.regret_cost * regret
        return Scored(data, note, generation, gain, lo, hi, sum(r.counts["approaches"] for r in res) / n, muted,
                      regret, given / max(1, revenue + given), fitness, sum(r.counts["decisions"] for r in res))


@dataclass
class SearchResult:
    best: Scored
    archive: dict                # cell -> Scored
    history: list                # (generation, best fitness so far, cells filled, playbooks scored)
    scored: int
    rejected: list               # (generation, first reason) of proposals that failed validation
    duplicates: int
    proposed: int
    decisions: int


def search(arena: Arena, *, generations: int = 5, children: int = 6, proposer=None, starts=(SEED_PLAYBOOK,),
           seed: int = 1, on_generation=None) -> SearchResult:
    """Run the search on `arena`. Repeatable for the same arguments when the proposer is seeded."""
    proposer = proposer or MutationProposer(seed)
    archive, seen = {}, set()
    rejected, duplicates, scored, proposed, decisions = [], 0, 0, 0, 0
    history = []

    def consider(data, note, generation):
        nonlocal duplicates, scored, decisions
        errors = validate(data)
        if errors:
            rejected.append((generation, errors[0]))
            return
        key = canonical(data)
        if key in seen:
            duplicates += 1
            return
        seen.add(key)
        s = arena.score(data, note, generation)
        scored += 1
        decisions += s.decisions
        if s.cell not in archive or s.fitness > archive[s.cell].fitness:
            archive[s.cell] = s

    for start in starts:
        consider(start, "starting point", 0)
    if not archive:
        raise ValueError("no starting playbook passed validation")
    history.append((0, max(s.fitness for s in archive.values()), len(archive), scored))
    for g in range(1, generations + 1):
        ranked = sorted(archive.values(), key=lambda s: -s.fitness)
        parents = [s.as_parent() for s in ranked[:max(2, (len(ranked) + 1) // 2)]]
        batch = proposer.propose(parents, children, g)
        proposed += len(batch)
        for data, note in batch:
            consider(data, note, g)
        history.append((g, max(s.fitness for s in archive.values()), len(archive), scored))
        if on_generation:
            on_generation(history[-1])
    best = max(archive.values(), key=lambda s: s.fitness)
    return SearchResult(best, archive, history, scored, rejected, duplicates, proposed, decisions)
