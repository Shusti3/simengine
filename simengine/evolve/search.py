"""The search: propose playbooks, score them against the twins, keep the best of each kind.

The score of a playbook is the profit it adds per member over the twin (the
same members under a silent seller), less a charge for every member whose
agent or owner muted the brand, less a charge when it leaves more owners with
a purchase they regret than silence does. Profit alone would reward a playbook
that burns the relationship inside the simulated months.

The same search can be run for a rival (`Arena.side`): then the score is the
profit the playbook adds to that rival against the run in which it stays
silent, with our policy and every other rival held fixed. That is what one
step of best response needs, see `simengine/game.py`.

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
    """One playbook after it was run: what it added against the twins, what it cost in mutes, and its score."""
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
        """The style this playbook belongs to in the archive: (how often it writes, how much discount it gives)."""
        contact = next(name for top, name in CONTACT if self.approaches <= top)
        disc = next(name for top, name in DISCOUNT if self.discount <= top)
        return contact, disc

    def as_parent(self) -> dict:
        """What a proposer is shown about this playbook."""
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
    rivals: dict = None          # {rival id: Policy}: what the rivals do while this side searches
    side: str = "ours"           # "ours", or a rival's id: whose playbook the search looks for
    ours: object = None          # our policy, held fixed, when the search is for a rival
    ran: int = 0                 # decisions made in every run of this arena so far, the twins included
    _twins: list = field(default=None, repr=False)

    def _run(self, policy, rivals, tag):
        res = run_many([RunSpec(hh, mk, self.world, policy, self.seed, self.horizon, "s0", tag,
                                rivals=rivals or None) for hh, mk in self.pop], self.backend)
        self.ran += sum(r.counts["decisions"] for r in res)
        return res

    def _counts(self, r) -> dict:
        """The searching side's own counters in one result, under the names our brand uses."""
        if self.side == "ours":
            return r.counts
        c = r.rivals[self.side]
        return dict(c, sales_ours=c["sales"])

    def twins(self):
        """The same members when the searching side stays silent and everyone else acts as given."""
        if self._twins is None:
            if self.side == "ours":
                self._twins = self._run(Silent(), self.rivals, "twin")
            else:
                others = {k: v for k, v in (self.rivals or {}).items() if k != self.side}
                self._twins = self._run(self.ours or Silent(), others, "twin")
        return self._twins

    def _play(self, data: dict):
        policy = Playbook(dict(data, name=data.get("name", "candidate")))
        if self.side == "ours":
            return self._run(policy, self.rivals, "evolve")
        return self._run(self.ours or Silent(), dict(self.rivals or {}, **{self.side: policy}), "evolve")

    def gains(self, data: dict) -> list:
        """Added profit of the searching side, member by member, against its twins. For paired comparisons
        of two playbooks on the same members."""
        tw = self.twins()
        return [self._counts(r)["profit"] - self._counts(t)["profit"] for r, t in zip(self._play(data), tw)]

    def score(self, data: dict, note: str = "", generation: int = 0) -> Scored:
        """Run a playbook on the arena's members and score it against their twins.

        Score = added profit per member, less `mute_cost` per muted member, less a charge for purchases the
        owner regrets beyond the household's own rate. All in minor units per member.
        """
        tw = self.twins()
        res = self._play(data)
        n = len(res)
        mine = [self._counts(r) for r in res]
        gain, lo, hi, _ = mean_ci([c["profit"] - self._counts(t)["profit"] for c, t in zip(mine, tw)])
        muted = sum(1 for c in mine if c["muted"] or c["muted_by_owner"]) / n
        # Owner-fit guard. Some purchases disappoint whatever the seller does (the household's own rate,
        # which only a simulation knows). What the guard charges is regret beyond that: an offer that
        # sells the owner something the owner did not want, such as a variant the seller chose.
        bad = sum(c["returns"] + c["bad_orders"] for c in mine)
        sold = sum(c["sales_ours"] + c["returns"] for c in mine)
        ordinary = sum(hh.disappoint_ppm for hh, _ in self.pop) / n / 1_000_000
        regret = max(0.0, bad / sold - ordinary - self.regret_slack) * sold / n if sold else 0.0
        revenue = sum(c["revenue"] for c in mine)
        given = sum(c["discount_given"] for c in mine)
        fitness = gain - self.mute_cost * muted - self.regret_cost * regret
        return Scored(data, note, generation, gain, lo, hi, sum(c["approaches"] for c in mine) / n, muted,
                      regret, given / max(1, revenue + given), fitness, sum(r.counts["decisions"] for r in res))


@dataclass
class SearchResult:
    """What a search returns: the best playbook, the archive by style, and an account of every proposal."""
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
