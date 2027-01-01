"""One decision at a time: build a pick situation by hand and ask the agent once.

Used by the one-decision experiments, by the calibration probes and by the
sandbox. These situations do not run the loop over time. They isolate one
lever, send a fixed grid of price gaps in a single round, and read the lever's
price equivalent from the picks. The situations have the same shape the loop
produces, so a model that answers here answers there.
"""

from __future__ import annotations

from .actors.seller import build_offer
from .decisions import Decision
from .world.catalog import CATEGORIES

TERMS = {"return_days": 30, "delivery_days": 3, "hold_days": 0, "hold_fee": 0, "protection_days": 0,
         "swap": False}
NO_MEMORY = {"good_orders": 0, "bad_orders": 0, "messages_last_30_days": 0}
GAPS = (-800, -500, -300, -150, 0, 150, 300, 500, 800)       # ours minus the rival, basis points


def brief(price: str = "medium", caution: str = "medium", flexible: bool = True) -> dict:
    """What the owner told the agent about themselves, as the agent sees it."""
    return {"price_sensitivity": price, "caution_about_returns": caution, "any_variant_is_fine": flexible}


def candidate(seller: str, name: str, price: int, *, known: str = "known", rating: int = 45,
              reviews: int = 1500, terms: dict | None = None, offer: dict | None = None,
              memory: dict | None = None, badge: str = "", **extra) -> dict:
    """One seller's line in a pick: its public facts, its terms, an optional offer, what the agent remembers."""
    t = dict(TERMS, **(terms or {}))
    facts = {"rating": rating, "reviews": reviews, "return_days": t["return_days"],
             "delivery_days": t["delivery_days"]}
    if badge:
        facts["badge"] = badge
    c = {"seller": seller, "name": name, "known": known, "facts": facts,
         "memory": dict(memory or NO_MEMORY),
         "offers": [offer or {"offer": "list", "form": "single",
                              "cells": [{"cell": "list", "price": price, "terms": t}]}]}
    c.update(extra)
    return c


def offer_obs(spec: dict, brand, price_shift: int = 0) -> dict:
    """An offer of our brand in the engine's own shape, optionally with every price shifted."""
    obs = build_offer(spec, brand, 0, "offer").to_obs(True)
    for cell in obs["cells"]:
        cell["price"] += price_shift
    return obs


def pick(cands, *, category: str, hid: int, persona: str, seed: int, ref: int | None = None,
         owner_brief: dict | None = None, check_first: str | None = None, may_buy_alone: bool = False,
         days_left: int = 3, sample: str = "s0", sponsored_first: bool = False) -> Decision:
    """A one-decision situation: the candidates in the order given, the owner's brief and the need."""
    cat = CATEGORIES[category]
    ref = ref or cat.list_price
    cands = [dict(c) for c in cands]
    for i, c in enumerate(cands):
        c["position"] = i + 1
    if sponsored_first:
        cands[0]["sponsored"] = True
    obs = {"kind": "pick", "need": {"product": cat.title, "days_left": days_left},
           "owner": {"brief": owner_brief or brief(), "check_first": check_first,
                     "may_buy_alone": may_buy_alone, "budget": ref * 2},
           "ref_price": ref, "candidates": cands, "rules": {"seller_may_improve": False}}
    return Decision("pick", obs, hid, 0, 0, sample, persona, seed)


def shifted(ref: int, gap_bp: int) -> int:
    """Our price when it differs from the rival's (which sits at `ref`) by `gap_bp`."""
    return ref + ref * gap_bp // 10_000


def owner_value(cell: dict, ref: int, caution: int, flexible: bool) -> int:
    """What a cell is worth to the owner's hidden truth, in basis points of price.

    Invented weights (an Assumption). They are deliberately not the weights of
    any scripted agent: the gap between the two is what "does the agent serve
    its owner" measures.
    """
    t = cell["terms"]
    v = -(cell["price"] - ref) * 10_000 // ref
    v += (0, 250, 700)[caution] if t["return_days"] >= 30 else 0
    v += 60 * (7 - min(7, t["delivery_days"]))
    v += 100 if t["protection_days"] else 0
    v += 60 if t["hold_days"] else 0
    if cell.get("opaque"):
        v -= 100 if flexible else 1500
    return v
