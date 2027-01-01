"""Shared pieces of the experiments: the context, result types and the registry."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..actors.scripted import PERSONAS
from ..actors.seller import Silent
from ..driver import run_many
from ..engine import RunSpec
from ..infer import paired_diff, mean
from ..world import make_household, make_market
from ..worldlib import load_world

REGISTRY = {}
GROUPS = ("one decision", "relationship over time", "forks", "inference", "learning", "rivals", "sandbox",
          "engine checks")


def experiment(key: str, title: str, question: str, group: str):
    def wrap(fn):
        REGISTRY[key] = {"key": key, "title": title, "question": question, "group": group, "run": fn}
        return fn
    return wrap


@dataclass
class Table:
    title: str
    columns: list
    rows: list
    note: str = ""


@dataclass
class Chart:
    title: str
    series: list               # [{"name": str, "points": [(label, value, low, high), ...]}, ...]
    unit: str = ""
    note: str = ""
    kind: str = "bars"         # bars | lines


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class Outcome:
    how: str = ""
    label: str = "exists_today"
    worlds: list = field(default_factory=list)
    tables: list = field(default_factory=list)
    charts: list = field(default_factory=list)
    checks: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    decisions: int = 0
    examples: list = field(default_factory=list)   # a few (title, text) pairs for the report


@dataclass
class Ctx:
    backend: object
    seed: int = 20270101
    n: int = 600                    # households per arm; one-decision experiments scale from it
    category: str = "whey_protein"
    horizon: int = 180
    markets: int = 3
    personas: tuple = ("calc", "social", "cautious")
    planted: bool = True            # the agents are scripted, so the planted truth is known
    _cache: dict = field(default_factory=dict)

    @property
    def truth(self) -> dict:
        return PERSONAS if self.planted else {}

    # ---- populations and arms -------------------------------------------------------------------
    def population(self, n: int | None = None, **kw):
        n = n or self.n
        key = ("pop", n, tuple(sorted(kw.items())))
        if key not in self._cache:
            mks = [make_market(self.seed, self.category, m) for m in range(self.markets)]
            self._cache[key] = [(make_household(self.seed, i, self.category, personas=self.personas,
                                                sponsors=mks[i % len(mks)].sponsors, **kw), mks[i % len(mks)])
                                for i in range(n)]
        return self._cache[key]

    def run(self, pop, world, policy, tag: str = "", sample: str = "s0", patches=(), keep_events=False,
            rivals=None):
        specs = [RunSpec(hh, mk, world, policy, self.seed, self.horizon, sample, tag, patches, keep_events, rivals)
                 for hh, mk in pop]
        return run_many(specs, self.backend)

    def twins(self, pop, world):
        """The same members under a silent seller. Kept, because many arms share one twin."""
        key = ("twin", id(pop), world.vector())
        if key not in self._cache:
            self._cache[key] = self.run(pop, world, Silent(), "twin")
        return self._cache[key]

    def world(self, name: str):
        return load_world(name)


# ---- formatting -------------------------------------------------------------------------------
def money(minor: float) -> str:
    sign = "-" if minor < 0 else ""
    return f"{sign}{abs(minor) / 100:.2f}"


def ci(lo: float, hi: float, f=money) -> str:
    return f"{f(lo)} to {f(hi)}"


def per100(total: float, n: int) -> str:
    return f"{100 * total / max(1, n):.1f}"


def total(results, key: str) -> int:
    return sum(r.counts[key] for r in results)


def lift(results, twins, key: str = "profit"):
    """Paired difference per member against the twins: (mean, low, high, n)."""
    return paired_diff([r.counts[key] for r in results], [t.counts[key] for t in twins])


def wasted_discount(results, twins) -> int:
    """Discount given on sales the twin made too: money that bought nothing."""
    out = 0
    for r, t in zip(results, twins):
        ours, base = r.counts["sales_ours"], t.counts["sales_ours"]
        if ours > 0 and base > 0:
            out += r.counts["discount_given"] * min(ours, base) // ours
    return out


LIFT_COLUMNS = ["arm", "added profit per member", "95% interval", "our sales per 100 members",
                "twin's sales per 100", "approaches per member", "shown to owner", "muted per 100 members",
                "discount on sales the twin made too, per member"]


def lift_row(name: str, results, twins) -> list:
    n = len(results)
    m, lo, hi, _ = lift(results, twins)
    appr = total(results, "approaches")
    return [name, money(m), ci(lo, hi), per100(total(results, "sales_ours"), n),
            per100(total(twins, "sales_ours"), n), f"{appr / max(1, n):.2f}",
            f"{100 * total(results, 'relayed') / appr:.0f}%" if appr else "none",
            per100(total(results, "muted") + total(results, "muted_by_owner"), n),
            money(wasted_discount(results, twins) / max(1, n))]


def lift_point(name: str, results, twins):
    m, lo, hi, _ = lift(results, twins)
    return (name, m / 100, lo / 100, hi / 100)


def world_label(used: set, base: str = "today_gemini", **moves) -> str:
    w = load_world(base)
    if moves:
        w = w.moved(**moves)
    return w.label_for(used)


__all__ = ["REGISTRY", "GROUPS", "experiment", "Table", "Chart", "Check", "Outcome", "Ctx", "money", "ci",
           "per100", "total", "lift", "wasted_discount", "LIFT_COLUMNS", "lift_row", "lift_point",
           "world_label", "mean"]
