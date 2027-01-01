"""The brand we sell for, its rivals and non-competing sponsors. Names are invented."""

from __future__ import annotations

from dataclasses import dataclass

from ..money import discounted
from ..rng import draw_int, draw_bool
from .catalog import CATEGORIES

KNOWN = ("unknown", "known", "household")


@dataclass(frozen=True)
class Brand:
    brand_id: str
    name: str
    category: str
    list_price: int
    cost: int
    floor: int
    rating: int               # stars times ten
    reviews: int
    return_days: int
    delivery_days: int
    badge: str                # "", "lab_tested", "editor_pick"
    known: int                # 0 unknown, 1 known, 2 household name
    return_cost: int

    def facts(self) -> dict:
        """The catalog facts. A person and an agent are shown exactly these."""
        f = {"rating": self.rating, "reviews": self.reviews, "return_days": self.return_days,
             "delivery_days": self.delivery_days}
        if self.badge:
            f["badge"] = self.badge
        return f


@dataclass(frozen=True)
class Rival(Brand):
    promo_ppm: int = 0        # share of days on promotion
    promo_bp: int = 0         # depth of the promotion
    slot_bid: int = 0         # what it bids for a paid slot
    reacts_ppm: int = 0       # chance it matches a quote it is shown (future worlds)
    club_ppm: int = 0         # share of households in the rival's own club (whom it may write to)

    def price_on(self, seed: int, day: int) -> int:
        """Public price on a day. Promotions come in weeks so that the path is plausible."""
        week = day // 7
        if self.promo_ppm and draw_bool(seed, self.promo_ppm, "promo", self.brand_id, week):
            return discounted(self.list_price, self.promo_bp)
        return self.list_price


@dataclass(frozen=True)
class Sponsor:
    sponsor_id: str
    name: str
    product: str
    credit: int               # face value of the credit, minor units
    bid: int                  # most it pays per sale it rides on, minor units
    fit_ppm: int              # share of households that would actually use it


@dataclass(frozen=True)
class Market:
    market_id: int
    brand: Brand
    rivals: tuple
    sponsors: tuple

    def seller(self, seller_id: str):
        if seller_id == self.brand.brand_id:
            return self.brand
        for r in self.rivals:
            if r.brand_id == seller_id:
                return r
        raise KeyError(seller_id)


_OUR_NAMES = ("Larkmoor", "Venno Supply", "Quillhaven", "Sorrelby", "Tarnwick", "Osmere")
_BIG_NAMES = ("Grand Meridian", "Halloway Stores", "Northgate Direct")
_CHEAP_NAMES = ("Bargain Wharf", "Pennystack", "Lowfield Outlet")
_SPONSORS = (("sp_coffee", "Emberline Coffee", "specialty coffee", 500, 450, 350_000),
             ("sp_snack", "Rookwood Snacks", "protein bars", 400, 300, 250_000),
             ("sp_care", "Fernhollow Care", "skin care samples", 600, 380, 200_000))


def make_market(seed: int, category: str, market_id: int = 0) -> Market:
    """One market: our brand, a household-name rival, a cheap rival and three sponsors.

    Rival price gaps differ from market to market, so a result that holds across
    markets is not the result of one price list.
    """
    c = CATEGORIES[category]
    k = ("market", category, market_id)
    brand = Brand("brand", _OUR_NAMES[draw_int(seed, 0, len(_OUR_NAMES) - 1, *k, "name")], category,
                  c.list_price, c.cost, c.floor, c.rating, c.reviews, c.return_days, c.delivery_days,
                  "", 1, c.return_cost)
    gap_big = draw_int(seed, -300, 300, *k, "gap_big")
    gap_cheap = draw_int(seed, -900, -500, *k, "gap_cheap")
    big = Rival("rival_big", _BIG_NAMES[draw_int(seed, 0, 2, *k, "big")], category,
                discounted(c.list_price, -gap_big), c.cost, c.cost, c.rating - 1, c.reviews * 6,
                c.return_days, max(1, c.delivery_days - 1), "", 2, c.return_cost,
                promo_ppm=120_000, promo_bp=1000, slot_bid=draw_int(seed, 40, 90, *k, "bid_big"),
                reacts_ppm=600_000, club_ppm=600_000)
    cheap = Rival("rival_cheap", _CHEAP_NAMES[draw_int(seed, 0, 2, *k, "cheap")], category,
                  discounted(c.list_price, -gap_cheap), c.cost, c.cost, c.rating - 5, max(50, c.reviews // 3),
                  14, c.delivery_days + 3, "", 1, c.return_cost,
                  promo_ppm=60_000, promo_bp=700, slot_bid=draw_int(seed, 10, 40, *k, "bid_cheap"),
                  reacts_ppm=200_000, club_ppm=300_000)
    sponsors = tuple(Sponsor(*s) for s in _SPONSORS)
    return Market(market_id, brand, (big, cheap), sponsors)
