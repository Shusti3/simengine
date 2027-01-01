"""Invented households. The hidden truth of an owner is seen only by the referee.

The agent learns the owner only through a brief, and the brief can be a little
wrong: that gap is why an agent is unsure what its owner wants.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..rng import draw_int, draw_bool, draw_choice
from .catalog import CATEGORIES

LEVELS = ("low", "medium", "high")


@dataclass(frozen=True)
class Household:
    hid: int
    category: str
    # --- need over time (hidden) ---
    use_days: int             # days one unit lasts
    stock_day0: int           # days of stock left at day 0
    # --- taste and limits (hidden) ---
    wtp_bp: int               # willingness to pay, basis points of our list price
    price_sens: int           # 0 low, 1 medium, 2 high
    caution: int              # 0 low, 1 medium, 2 high: how much a return right matters
    flexible: bool            # does not care which variant arrives
    patience_days: int        # days the owner waits after run-out before buying at the usual store
    early_window: int         # an offer this many days before run-out is still relevant
    annoy_tol: int            # brand messages per 30 days the owner tolerates
    owner_delay: int          # days until the owner answers the agent
    tap_drop_ppm: int         # chance the owner never answers
    disappoint_ppm: int       # chance a purchase disappoints
    says_save_ppm: int        # chance the owner tells the agent to check our club first, when asked
    # --- what the agent was told (visible to the agent) ---
    brief_price: int
    brief_caution: int
    brief_flexible: bool
    # --- relationship with our brand ---
    member: bool
    tier: str                 # "", "base", "gold"
    linked: bool              # the club account is linked to the agent
    prior_gap: int            # the gap between past orders in the club file (0 = no history)
    # --- agent setup ---
    budget: int               # most the agent may spend alone under a mandate, minor units
    agent_tracks_stock: bool  # the agent knows roughly when the product runs out
    agent_lead: int           # days before run-out at which a self-starting agent wakes
    sponsor_fit: tuple        # sponsors whose credit the owner would actually use
    persona: str              # which scripted persona stands in for the agent
    usual_store_saved: bool = False   # the owner already told the agent to check the big rival first

    def brief(self) -> dict:
        return {"price_sensitivity": LEVELS[self.brief_price], "caution_about_returns": LEVELS[self.brief_caution],
                "any_variant_is_fine": self.brief_flexible}


def _noisy_level(seed, level, noise_ppm, *key):
    if not draw_bool(seed, noise_ppm, *key, "flip"):
        return level
    step = draw_choice(seed, (-1, 1), *key, "dir")
    return min(2, max(0, level + step))


def make_household(seed: int, hid: int, category: str, *, personas=("calc", "social", "cautious"),
                   member_ppm: int = 600_000, linked_ppm: int = 350_000, brief_noise_ppm: int = 250_000,
                   sponsors=()) -> Household:
    c = CATEGORIES[category]
    k = ("hh", hid)
    use = draw_int(seed, c.use_days[0], c.use_days[1], *k, "use")
    price_sens = draw_int(seed, 0, 2, *k, "price_sens")
    caution = draw_int(seed, 0, 2, *k, "caution")
    flexible = draw_bool(seed, 550_000, *k, "flex")
    member = draw_bool(seed, member_ppm, *k, "member")
    wtp = draw_int(seed, 9000, 11500, *k, "wtp") - 400 * price_sens
    fit = tuple(s.sponsor_id for s in sponsors if draw_bool(seed, s.fit_ppm, *k, "fit", s.sponsor_id))
    return Household(
        hid=hid, category=category, use_days=use,
        stock_day0=draw_int(seed, 3, max(4, min(use, 75)), *k, "stock"),
        wtp_bp=wtp, price_sens=price_sens, caution=caution, flexible=flexible,
        patience_days=draw_int(seed, 1, 4, *k, "patience"),
        early_window=draw_int(seed, 3, 10, *k, "early"),
        annoy_tol=draw_int(seed, 1, 4, *k, "annoy"),
        owner_delay=draw_int(seed, 0, 3, *k, "delay"),
        tap_drop_ppm=draw_int(seed, 20_000, 200_000, *k, "tapdrop"),
        disappoint_ppm=c.disappoint_ppm + 30_000 * caution,
        says_save_ppm=draw_int(seed, 200_000, 700_000, *k, "save"),
        brief_price=_noisy_level(seed, price_sens, brief_noise_ppm, *k, "bp"),
        brief_caution=_noisy_level(seed, caution, brief_noise_ppm, *k, "bc"),
        brief_flexible=flexible if not draw_bool(seed, brief_noise_ppm // 2, *k, "bf") else not flexible,
        member=member, tier=("gold" if draw_bool(seed, 250_000, *k, "tier") else "base") if member else "",
        linked=member and draw_bool(seed, linked_ppm, *k, "linked"),
        prior_gap=use + draw_int(seed, -3, 3, *k, "gapnoise") if member and draw_bool(seed, 800_000, *k, "hist") else 0,
        budget=c.list_price * 2,
        agent_tracks_stock=draw_bool(seed, 600_000, *k, "tracks"),
        agent_lead=draw_int(seed, 2, 5, *k, "lead"),
        sponsor_fit=fit,
        persona=draw_choice(seed, tuple(personas), *k, "persona"),
        usual_store_saved=draw_bool(seed, 150_000, *k, "usual"),
    )
