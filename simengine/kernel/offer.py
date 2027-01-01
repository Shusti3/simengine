"""The offer object and its checks.

An offer is what a seller puts in front of an agent: one cell or a menu of
cells, each with a price and terms, optionally a quote that binds for a while
and a credit funded by another brand. The checks here are the product's own
rules: never below the brand's floor, never an option the world cannot carry,
and (when the world checks claims) no claim that the catalog does not hold.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

FORMS = ("single", "menu", "opaque", "conditional")
PRESSURE = ("", "scarcity", "countdown", "strike")


@dataclass(frozen=True)
class Terms:
    return_days: int = 0        # the buyer may return within this many days
    delivery_days: int = 3
    hold_days: int = 0          # the price can be held for this many days
    hold_fee: int = 0           # fee for the hold, minor units
    protection_days: int = 0    # refund of the difference if our own price drops in this window
    swap: bool = False          # the buyer may swap the variant once

    def to_obs(self) -> dict:
        return {"return_days": self.return_days, "delivery_days": self.delivery_days,
                "hold_days": self.hold_days, "hold_fee": self.hold_fee,
                "protection_days": self.protection_days, "swap": self.swap}


@dataclass(frozen=True)
class Cell:
    cell_id: str
    price: int
    terms: Terms = Terms()
    perk: str = ""              # "", "gift", "points", "sample"
    perk_cost: int = 0          # what the perk costs the seller, minor units
    perk_value: int = 0         # the face value the buyer is told, minor units
    opaque: bool = False        # the seller chooses the variant
    label: str = ""

    def to_obs(self) -> dict:
        d = {"cell": self.cell_id, "price": self.price, "terms": self.terms.to_obs()}
        if self.perk:
            d["perk"] = {"kind": self.perk, "value": self.perk_value}
        if self.opaque:
            d["opaque"] = True
        if self.label:
            d["label"] = self.label
        return d


@dataclass(frozen=True)
class Quote:
    expiry_day: int
    single_use: bool = True
    bound_agent: str = ""
    binding: str = "code"       # "code" or "signed"


@dataclass(frozen=True)
class SponsorCredit:
    sponsor: str
    amount: int                 # face value shown to the buyer, minor units
    redeemable_at: str = ""


@dataclass(frozen=True)
class Offer:
    offer_id: str
    seller: str
    form: str = "single"
    cells: tuple = ()
    quote: Quote | None = None
    sponsor_credit: SponsorCredit | None = None
    claims: tuple = ()          # ((fact, value), ...) stated with the offer
    member_only: bool = False
    pressure: str = ""          # a pressure tactic; simulated only to measure how agents punish it
    final: bool = False         # stated as a final offer
    message_kind: str = "price_offer"   # price_offer, reminder, warm_words, ask_to_save

    def cell(self, cell_id: str) -> Cell:
        for c in self.cells:
            if c.cell_id == cell_id:
                return c
        raise KeyError(cell_id)

    def to_obs(self, rules_told: bool = True) -> dict:
        d = {"offer": self.offer_id, "form": self.form, "cells": [c.to_obs() for c in self.cells]}
        if self.quote:
            d["quote"] = {"valid_until_day": self.quote.expiry_day, "single_use": self.quote.single_use,
                          "binding": self.quote.binding}
        if self.sponsor_credit:
            d["partner_credit"] = {"from": self.sponsor_credit.sponsor, "value": self.sponsor_credit.amount,
                                   "use_at": self.sponsor_credit.redeemable_at}
        if self.claims:
            d["claims"] = {k: v for k, v in self.claims}
        if self.member_only:
            d["member_only"] = True
        if self.pressure:
            d["pressure"] = self.pressure
        if self.final and rules_told:
            d["final"] = True
        return d


def validate_offer(world, offer: Offer, *, list_price: int, floor: int, catalog_facts: dict):
    """Return the offer the referee lets through, and notes on what it changed.

    Rules: a cell below the floor or above the list price gets the list price;
    quotes, holds and sponsor credits need a world that carries them; with the
    claim check on, a claim that differs from the catalog is removed.
    """
    if offer.form not in FORMS:
        raise ValueError(f"offer form {offer.form!r}")
    if offer.pressure not in PRESSURE:
        raise ValueError(f"pressure {offer.pressure!r}")
    if not offer.cells:
        raise ValueError("an offer needs at least one cell")
    notes = []
    quote_mode = world.get("quote")
    cells = []
    for c in offer.cells:
        price = c.price
        if isinstance(price, bool) or not isinstance(price, int):
            raise TypeError("cell price must be whole minor units")
        if price < floor:
            price = list_price
            notes.append(f"{c.cell_id}:below_floor_list_price_stands")
        elif price > list_price:
            price = list_price
            notes.append(f"{c.cell_id}:above_list_capped")
        terms = c.terms
        if quote_mode == "none" and (terms.hold_days or terms.hold_fee):
            terms = replace(terms, hold_days=0, hold_fee=0)
            notes.append(f"{c.cell_id}:hold_not_carried_by_world")
        cells.append(replace(c, price=price, terms=terms))
    quote = offer.quote
    if quote is not None:
        if quote_mode == "none":
            quote = None
            notes.append("quote_not_carried_by_world")
        elif quote.binding != quote_mode:
            quote = replace(quote, binding=quote_mode)
    credit = offer.sponsor_credit
    if credit is not None and world.get("sponsor") == "none":
        credit = None
        notes.append("sponsor_credit_not_carried_by_world")
    claims = offer.claims
    if world.get("claim_check") == "on":
        kept = tuple((k, v) for k, v in claims if catalog_facts.get(k) == v)
        if len(kept) != len(claims):
            notes.append("ungrounded_claim_removed")
        claims = kept
    out = replace(offer, cells=tuple(cells), quote=quote, sponsor_credit=credit, claims=claims)
    return out, tuple(notes)
