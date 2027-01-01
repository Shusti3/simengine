"""Checks and clearing rules of the referee. Pure functions on whole numbers."""

from __future__ import annotations

from dataclasses import dataclass

from ..money import apply_bp


@dataclass(frozen=True)
class Bid:
    bidder: str
    amount: int                    # minor units
    quality_ppm: int = 1_000_000   # relevance score given by the platform


def check_approach(world, door: str, day: int, past_days, muted: bool):
    """May the seller approach this member today through this door? Returns (ok, reason)."""
    dial = {"inbox": "door_inbox", "direct_line": "door_direct_line"}.get(door)
    if dial is None:
        return False, "unknown_door"
    if not world.on(dial):
        return False, "door_not_in_world"
    if muted and world.get("mute_allowed") == "on":
        return False, "muted"
    cap = world.get("attention_cap_30d")
    if cap and sum(1 for d in past_days if day - d < 30) >= cap:
        return False, "attention_cap"
    return True, "ok"


def needs_owner(world, *, price: int, budget: int, seller_allowed: bool) -> bool:
    """Does this purchase need the owner's word under the world's permission dial?"""
    may = world.get("agent_may")
    if may == "within_mandate":
        return not (seller_allowed and price <= budget)
    return True  # report_only and one_tap both need the owner


def clear_slot(rule: str, bids, reserve: int = 0, fixed_price: int = 0):
    """Allocate one paid slot. Returns (winner or None, price paid).

    fixed: the highest bid at or above the fixed price wins and pays the fixed price.
    second_price: the highest bid wins and pays the second bid, at least the reserve.
    second_price_quality: ranked by bid times quality; the winner pays the smallest
    amount that keeps its rank, at least the reserve. Ties go to the earlier name.
    """
    live = [b for b in bids if b.amount > 0]
    if rule == "none" or not live:
        return None, 0
    if rule == "fixed":
        ok = sorted((b for b in live if b.amount >= fixed_price), key=lambda b: (-b.amount, b.bidder))
        return (ok[0].bidder, fixed_price) if ok else (None, 0)
    if rule == "second_price":
        ranked = sorted((b for b in live if b.amount >= reserve), key=lambda b: (-b.amount, b.bidder))
        if not ranked:
            return None, 0
        second = ranked[1].amount if len(ranked) > 1 else reserve
        return ranked[0].bidder, max(second, reserve)
    if rule == "second_price_quality":
        ranked = sorted((b for b in live if b.amount >= reserve and b.quality_ppm > 0),
                        key=lambda b: (-b.amount * b.quality_ppm, b.bidder))
        if not ranked:
            return None, 0
        win = ranked[0]
        if len(ranked) > 1:
            need = ranked[1].amount * ranked[1].quality_ppm
            price = -(-need // win.quality_ppm)   # ceiling division
        else:
            price = reserve
        return win.bidder, min(win.amount, max(price, reserve))
    raise ValueError(f"slot rule {rule!r}")


def clear_sponsor(rule: str, bids):
    """Choose the brand that funds a credit. Returns (sponsor or None, what it pays per sale)."""
    live = sorted((b for b in bids if b.amount > 0), key=lambda b: (-b.amount, b.bidder))
    if rule == "none" or not live:
        return None, 0
    if rule in ("card_linked", "posted"):
        return live[0].bidder, live[0].amount
    if rule in ("cleared_before_pick", "second_price"):
        second = live[1].amount if len(live) > 1 else live[0].amount
        return live[0].bidder, second
    raise ValueError(f"sponsor rule {rule!r}")


def quote_usable(quote, day: int, agent: str, used: bool) -> bool:
    if quote is None:
        return False
    if day > quote.expiry_day:
        return False
    if quote.single_use and used:
        return False
    if quote.bound_agent and quote.bound_agent != agent:
        return False
    return True


def sale_profit(*, price: int, cost: int, perk_cost: int = 0, platform_fee_bp: int = 0,
                sponsor_in: int = 0) -> int:
    """Seller's profit on one sale, before marketing spend that is booked on its own lines."""
    fee = apply_bp(price, platform_fee_bp) if platform_fee_bp else 0
    return price + sponsor_in - cost - perk_cost - fee
