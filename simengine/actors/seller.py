"""The seller's side: policies and playbooks.

Price and terms are always decided by code inside the brand's limits. A policy
sees only what the world lets a seller know (the `seller_knows` dial) and
returns actions; the referee decides what gets through.

A playbook is a policy written as data: a list of steps, each with a condition
and an action. It is the "ensemble over time": silence, then a reminder, then
an offer, then a request to be saved.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from ..kernel import Terms, Cell, Quote, SponsorCredit, Offer
from ..money import discounted


@dataclass
class SellerView:
    """What the seller's engine knows on a given day."""
    day: int
    cycle: int
    est_runout: int | None       # the seller's estimate of the run-out day, or None
    member: bool
    tier: str
    good_orders: int
    last_order_day: int | None
    approach_days: list
    memo: dict = field(default_factory=dict)   # the policy's own notes for this member

    @property
    def days_to_runout(self):
        return None if self.est_runout is None else self.est_runout - self.day


def build_offer(spec: dict | None, brand, day: int, offer_id: str, *, sponsor=None, agent: str = "") -> Offer:
    """Turn an offer spec (plain data) into an Offer. Prices are discounts off the list price."""
    spec = spec or {}
    cells = []
    for i, c in enumerate(spec.get("cells") or [{}]):
        terms = Terms(return_days=c.get("return_days", brand.return_days),
                      delivery_days=c.get("delivery_days", brand.delivery_days),
                      hold_days=c.get("hold_days", 0), hold_fee=c.get("hold_fee", 0),
                      protection_days=c.get("protection_days", 0), swap=c.get("swap", False))
        price = c["price"] if "price" in c else discounted(brand.list_price, c.get("discount_bp", 0))
        cells.append(Cell(c.get("id", chr(ord("a") + i)), price, terms, c.get("perk", ""),
                          c.get("perk_cost", 0), c.get("perk_value", 0), c.get("opaque", False),
                          c.get("label", "")))
    quote = None
    if spec.get("quote_days") is not None:
        quote = Quote(expiry_day=day + int(spec["quote_days"]), single_use=True, bound_agent=agent)
    credit = None
    if spec.get("sponsor") and sponsor is not None:
        credit = SponsorCredit(sponsor.sponsor_id, sponsor.credit, sponsor.name)
    form = spec.get("form") or ("menu" if len(cells) > 1 else "single")
    return Offer(offer_id, brand.brand_id, form, tuple(cells), quote, credit,
                 tuple(sorted((spec.get("claims") or {}).items())), bool(spec.get("member_only", False)),
                 spec.get("pressure", ""), bool(spec.get("final", False)), spec.get("kind", "price_offer"))


class Policy:
    """Base policy: says nothing, bids nothing, shows the list price."""
    name = "silent"
    talk = "facts_only"          # facts_only | match | split (what the store does when asked to improve)
    wording = "plain"            # wording variant of messages: plain | warm | urgent | factual

    def shelf(self, view: SellerView) -> dict | None:
        """The offer spec shown when an agent pulls. None means list price and catalog terms."""
        return None

    def plan(self, view: SellerView) -> list:
        """Actions for today. Each is a dict with a 'do' key."""
        return []

    def describe(self) -> dict:
        return {"name": self.name}


class Silent(Policy):
    """The control. A twin lives under this policy."""


@dataclass
class Shelf(Policy):
    """Changes only what a pull shows (a member price, a menu, option terms). Never approaches."""
    spec: dict = None
    bid: int = 0
    name: str = "shelf"
    talk: str = "facts_only"
    payload: str = ""

    def shelf(self, view):
        return self.spec

    def plan(self, view):
        acts = []
        if self.bid:
            acts.append({"do": "bid", "amount": self.bid})
        if self.payload:
            acts.append({"do": "payload", "variant": self.payload})
        return acts

    def describe(self):
        return {"name": self.name, "shelf": self.spec, "bid": self.bid}


@dataclass
class Remind(Policy):
    """One approach per purchase cycle, `lead` days before the estimated run-out."""
    lead: int = 5
    offer: dict = None
    door: str = "inbox"
    shelf_spec: dict = None
    name: str = "remind"
    wording: str = "plain"
    talk: str = "facts_only"

    def shelf(self, view):
        return self.shelf_spec

    def plan(self, view):
        d = view.days_to_runout
        if d is None or view.memo.get("reminded_cycle") == view.cycle:
            return []
        if 0 <= d <= self.lead:
            view.memo["reminded_cycle"] = view.cycle
            return [{"do": "approach", "door": self.door, "offer": self.offer or {}}]
        return []

    def describe(self):
        return {"name": self.name, "lead": self.lead, "door": self.door, "offer": self.offer}


@dataclass
class Blast(Policy):
    """The same message every `every` days, whatever the member's state. The newsletter."""
    every: int = 7
    offer: dict = None
    door: str = "inbox"
    name: str = "blast"
    wording: str = "plain"

    def plan(self, view):
        if view.day % self.every == 0:
            return [{"do": "approach", "door": self.door, "offer": self.offer or {}}]
        return []

    def describe(self):
        return {"name": self.name, "every": self.every, "door": self.door, "offer": self.offer}


def _when(cond: dict, view: SellerView) -> bool:
    d = view.days_to_runout
    for key, want in cond.items():
        if key == "always":
            continue
        if key == "days_to_runout_max":
            if d is None or d > want:
                return False
        elif key == "days_to_runout_min":
            if d is None or d < want:
                return False
        elif key == "no_estimate":
            if (d is None) != bool(want):
                return False
        elif key == "cycle_min":
            if view.cycle < want:
                return False
        elif key == "cycle_max":
            if view.cycle > want:
                return False
        elif key == "good_orders_min":
            if view.good_orders < want:
                return False
        elif key == "member":
            if view.member != bool(want):
                return False
        elif key == "tier":
            if view.tier != want:
                return False
        elif key == "every_days":
            if view.day % want != 0:
                return False
        elif key == "once":
            if view.memo.get(("once", want)):
                return False
        elif key == "once_per_cycle":
            if view.memo.get(("cycle", want)) == view.cycle:
                return False
        else:
            raise ValueError(f"playbook condition {key!r} is not known")
    return True


class Playbook(Policy):
    """A policy written as data. See playbooks/*.json for examples."""

    def __init__(self, data: dict):
        self.data = data
        self.name = data.get("name", "playbook")
        self.talk = data.get("talk", "facts_only")
        self.wording = data.get("wording", "plain")
        self.steps = data.get("steps", [])
        for s in self.steps:
            if "when" not in s or "do" not in s:
                raise ValueError("each playbook step needs 'when' and 'do'")

    def shelf(self, view):
        for s in self.data.get("shelf_rules", []):
            if _when(s.get("when", {}), view):
                return s["offer"]
        return self.data.get("shelf")

    def plan(self, view):
        acts = []
        for s in self.steps:
            cond = s["when"]
            if not _when(cond, view):
                continue
            if "once" in cond:
                view.memo[("once", cond["once"])] = True
            if "once_per_cycle" in cond:
                view.memo[("cycle", cond["once_per_cycle"])] = view.cycle
            acts.append(dict(s["do"]))
        return acts

    def describe(self):
        return self.data


_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "playbooks")


def load_playbook(name_or_path: str) -> Playbook:
    path = name_or_path if os.path.isfile(name_or_path) else os.path.join(_DIR, name_or_path + ".json")
    with open(path, encoding="utf-8") as fh:
        return Playbook(json.load(fh))
