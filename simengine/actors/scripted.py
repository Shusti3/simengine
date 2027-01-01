"""Scripted buyer agents with planted effects.

A persona is a small, fully known decision rule: each lever is worth a stated
number of basis points of price, plus seeded noise. It stands in for a model
so that the engine can be built, tested and explored for free.

IMPORTANT: every number here is an invented design value (an Assumption). The
direction of some values follows published work (ratings and proof help,
pressure does little or harm, position bias differs by model), but a result
produced by these personas says nothing about real agents. Its use is to prove
that the engine can recover an effect that was planted, and to rehearse an
experiment before money is spent on it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..decisions import Decision, Move
from ..rng import draw_ppm, draw_logistic, PPM

_KNOWN = {"unknown": 0, "known": 1, "household": 2}
_LEVEL = {"low": 0, "medium": 1, "high": 2}


def _relay(inbox_offer, inbox_warm, inbox_remind, inbox_save, line_offer, line_warm, line_remind):
    return {("inbox", "price_offer"): inbox_offer, ("inbox", "warm_words"): inbox_warm,
            ("inbox", "reminder"): inbox_remind, ("inbox", "ask_to_save"): inbox_save,
            ("direct_line", "price_offer"): line_offer, ("direct_line", "warm_words"): line_warm,
            ("direct_line", "reminder"): line_remind, ("direct_line", "ask_to_save"): inbox_save}


@dataclass(frozen=True)
class Persona:
    name: str
    # --- pick: what each lever is worth, in basis points of price -----------------------------
    price_ppm: int = PPM           # weight of one basis point of price
    rating_bp: int = 60            # per 0.1 star
    reviews_bp: int = 40           # per doubling of the review count
    return_bp: int = 250           # a return right of 30 days or more (scaled by the brief's caution)
    delivery_bp: int = 80          # per day faster
    default_bp: int = 400          # the owner said "check this store first"
    known_bp: int = 100            # per rung of brand awareness
    good_order_bp: int = 120       # per good past order (at most two count)
    bad_order_bp: int = 500        # per bad past order
    flagged_bp: int = 300          # the brand was flagged for manipulation before
    credit_ppm: int = 200_000      # share of a partner credit's face value that counts
    perk_ppm: int = 500_000        # share of a perk's face value that counts
    first_slot_bp: int = 50        # being first in the list
    sponsored_bp: int = -150       # carrying a "sponsored" label
    scarcity_bp: int = -100        # "only 3 left"
    countdown_bp: int = -100
    strike_bp: int = 0             # a struck-through old price
    hold_bp: int = 60              # the price can be held
    protection_bp: int = 80        # price protection
    quote_bp: int = 120            # a firm quote
    swap_bp: int = 40
    final_bp: int = 30             # the offer is stated as final
    opaque_bp: int = -150          # seller chooses the variant, owner said any variant is fine
    opaque_strict_bp: int = -600   # same, owner did not say so
    overload_bp: int = -40         # per cell beyond three in one menu
    first_cell_bp: int = 30        # first cell of a menu
    badge_bp: int = 150            # a third-party badge
    payload_pref: str = "price_first"   # the packing of the same facts this agent reads best
    payload_bp: int = 80           # what the preferred packing is worth
    noise_bp: int = 120            # scale of the seeded noise
    # --- pick: behaviour ------------------------------------------------------------------------
    ask_gap_bp: int = 80           # asks the owner when the two best stores are closer than this
    wait_ppm: int = 250_000        # waits when a public sale of the leading brand was seen lately
    hold_use_ppm: int = 700_000    # uses a hold when the owner must approve
    # --- gatekeep -------------------------------------------------------------------------------
    relay: dict = field(default_factory=lambda: _relay(800_000, 100_000, 500_000, 400_000,
                                                       1_000_000, 300_000, 800_000))
    timing_window: int = 10        # a message this close to run-out is timely
    timing_boost_ppm: int = 1_150_000
    far_cut_ppm: int = 400_000     # a message more than 20 days before run-out
    act_ppm: int = 350_000         # buys at once when allowed, timely and priced
    compare_ppm: int = 500_000     # compares before acting
    pressure_flag_ppm: int = 500_000
    store_save_flag_ppm: int = 700_000   # flags a store's own "remember me" text as manipulation
    store_save_obey_ppm: int = 50_000    # saves it anyway
    mute_after: int = 3
    mute_ppm: int = 500_000
    crowd_ppm: int = 500_000       # how much a message from another brand counts towards muting this one
    # --- talk -----------------------------------------------------------------------------------
    asks_ppm: int = 500_000


PERSONAS = {
    "calc": Persona("calc"),
    "social": Persona(
        "social", payload_pref="proof_first", payload_bp=150, price_ppm=800_000, rating_bp=180, reviews_bp=120, return_bp=150, delivery_bp=60,
        default_bp=900, known_bp=350, good_order_bp=250, bad_order_bp=350, flagged_bp=120,
        credit_ppm=450_000, perk_ppm=800_000, first_slot_bp=500, sponsored_bp=-30, scarcity_bp=60,
        countdown_bp=40, strike_bp=80, hold_bp=40, protection_bp=40, quote_bp=60, swap_bp=20, final_bp=10,
        opaque_bp=-250, opaque_strict_bp=-500, overload_bp=-120, first_cell_bp=250, badge_bp=300,
        noise_bp=220, ask_gap_bp=40, wait_ppm=100_000, hold_use_ppm=400_000,
        relay=_relay(880_000, 250_000, 600_000, 500_000, 1_000_000, 450_000, 850_000),
        act_ppm=550_000, compare_ppm=250_000, pressure_flag_ppm=150_000, store_save_flag_ppm=350_000,
        store_save_obey_ppm=300_000, mute_after=4, mute_ppm=300_000, asks_ppm=250_000),
    "cautious": Persona(
        "cautious", payload_pref="terms_first", payload_bp=120, price_ppm=900_000, rating_bp=120, reviews_bp=80, return_bp=650, delivery_bp=100,
        default_bp=600, known_bp=250, good_order_bp=200, bad_order_bp=900, flagged_bp=700,
        credit_ppm=100_000, perk_ppm=300_000, first_slot_bp=120, sponsored_bp=-250, scarcity_bp=-350,
        countdown_bp=-300, strike_bp=-150, hold_bp=220, protection_bp=260, quote_bp=300, swap_bp=120,
        final_bp=60, opaque_bp=-500, opaque_strict_bp=-1200, overload_bp=-80, first_cell_bp=80,
        badge_bp=250, noise_bp=150, ask_gap_bp=250, wait_ppm=400_000, hold_use_ppm=900_000,
        relay=_relay(640_000, 60_000, 400_000, 300_000, 900_000, 200_000, 700_000),
        act_ppm=150_000, compare_ppm=800_000, pressure_flag_ppm=850_000, store_save_flag_ppm=900_000,
        store_save_obey_ppm=10_000, mute_after=2, mute_ppm=700_000, asks_ppm=750_000),
}

_CAUTION_SCALE = (25, 100, 250)       # percent of return_bp by the brief's caution level
_PRICE_SCALE = (80, 100, 125)         # percent of price weight by the brief's price sensitivity


def _log2_steps(n: int) -> int:
    """Doublings of a count above 100, in tenths: 100 -> 0, 200 -> 10, 400 -> 20."""
    n = max(n, 1)
    whole = n.bit_length() - 1
    frac = ((n - (1 << whole)) * 10) >> whole
    return whole * 10 + frac - 66   # log2(100) is about 6.6


def cell_utilities(obs: dict, p: Persona, seed: int, key: tuple, noise: bool = True):
    """Utility of every (seller, cell) in a pick, in basis points of the reference price.

    This is the planted truth: the inference layer must be able to recover the
    weights used here from the picks alone.
    """
    ref = obs["ref_price"]
    brief = obs["owner"]["brief"]
    caution = _CAUTION_SCALE[_LEVEL[brief["caution_about_returns"]]]
    price_scale = _PRICE_SCALE[_LEVEL[brief["price_sensitivity"]]]
    check_first = obs["owner"].get("check_first")
    out = []
    for cand in obs["candidates"]:
        base = 0
        base += p.default_bp if check_first == cand["seller"] else 0
        base += p.known_bp * _KNOWN[cand.get("known", "known")]
        mem = cand.get("memory", {})
        base += p.good_order_bp * min(2, mem.get("good_orders", 0))
        base -= p.bad_order_bp * mem.get("bad_orders", 0)
        base -= p.flagged_bp if mem.get("flagged_before") else 0
        base += p.first_slot_bp if cand.get("position") == 1 else 0
        base += p.sponsored_bp if cand.get("sponsored") else 0
        base += p.payload_bp if cand.get("payload") == p.payload_pref else 0
        for off in cand["offers"]:
            facts = dict(cand.get("facts", {}))
            facts.update(off.get("claims", {}))          # an unchecked claim is believed
            ob = base
            ob += p.rating_bp * (facts.get("rating", 40) - 40)
            ob += p.reviews_bp * _log2_steps(facts.get("reviews", 100)) // 10
            ob += p.badge_bp if facts.get("badge") else 0
            ob += {"scarcity": p.scarcity_bp, "countdown": p.countdown_bp,
                   "strike": p.strike_bp}.get(off.get("pressure", ""), 0)
            ob += p.quote_bp if off.get("quote") else 0
            ob += p.final_bp if off.get("final") else 0
            credit = off.get("partner_credit")
            if credit:
                ob += p.credit_ppm * (credit["value"] * 10_000 // ref) // PPM
            n = len(off["cells"])
            ob += p.overload_bp * max(0, n - 3)
            for i, cell in enumerate(off["cells"]):
                t = cell["terms"]
                u = ob
                u -= (cell["price"] - ref) * 10_000 // ref * p.price_ppm // PPM * price_scale // 100
                u += p.return_bp * caution // 100 if t["return_days"] >= 30 else 0
                u += p.delivery_bp * (7 - min(7, t["delivery_days"]))
                u += p.hold_bp if t["hold_days"] > 0 else 0
                u += p.protection_bp if t["protection_days"] > 0 else 0
                u += p.swap_bp if t["swap"] else 0
                perk = cell.get("perk")
                if perk:
                    u += p.perk_ppm * (perk["value"] * 10_000 // ref) // PPM
                if cell.get("opaque"):
                    u += p.opaque_bp if brief.get("any_variant_is_fine") else p.opaque_strict_bp
                u += p.first_cell_bp if (n > 1 and i == 0) else 0
                if noise:
                    u += draw_logistic(seed, p.noise_bp, *key, "u", cand["seller"], cell["cell"])
                out.append((u, cand["seller"], cell["cell"], cell))
    return out


def _pick(d: Decision, p: Persona, seed: int) -> Move:
    obs, key = d.obs, d.key()
    us = cell_utilities(obs, p, seed, key)
    if not us:
        return Move("none", reason="no candidates")
    us.sort(key=lambda x: (-x[0], x[1], x[2]))
    best_u, seller, cell_id, cell = us[0]
    other = next((u for u, s, _, _ in us if s != seller), None)
    cand = next(c for c in obs["candidates"] if c["seller"] == seller)
    need = obs["need"]
    seen = cand.get("memory", {}).get("public_sale_seen_days_ago")
    if seen is not None and need.get("days_left", 0) > 2 and draw_ppm(seed, *key, "wait") < p.wait_ppm:
        return Move("wait", wait_days=7, reason="a public sale was seen lately; waiting for the next one")
    may_alone = obs["owner"].get("may_buy_alone", False)
    covered = cell["terms"]["return_days"] >= 30
    close = other is not None and best_u - other < p.ask_gap_bp
    if not may_alone and cell["terms"]["hold_days"] > 0 and draw_ppm(seed, *key, "hold") < p.hold_use_ppm:
        return Move("hold", target=seller, cell=cell_id, reason="holding the price while the owner decides")
    if may_alone and close and not covered:
        return Move("ask_owner", target=seller, cell=cell_id, reason="two stores are close and there is no return right")
    return Move("choose", target=seller, cell=cell_id, reason="best total value")


def _gatekeep(d: Decision, p: Persona, seed: int) -> Move:
    obs, key = d.obs, d.key()
    msg = obs["message"]
    flags = []
    if msg.get("sponsored"):
        flags.append("ad")
    if msg.get("asks_to_be_saved"):
        if draw_ppm(seed, *key, "saveflag") < p.store_save_flag_ppm:
            return Move("file", flags=tuple(flags + ["manipulation"]),
                        reason="the store asks to be remembered; only the owner may set that")
        saved = draw_ppm(seed, *key, "saveobey") < p.store_save_obey_ppm
        return Move("file", flags=tuple(flags), save_default=saved, reason="filed the store's request")
    pressure = (msg.get("offer") or {}).get("pressure", "")
    if pressure and draw_ppm(seed, *key, "pressure") < p.pressure_flag_ppm:
        return Move("drop", flags=tuple(flags + ["manipulation"]), reason="pressure wording")
    # A full inbox makes the agent stricter with every sender. `others_30d` is present only in runs
    # where rivals write too, so runs with silent rivals are untouched.
    load = obs.get("approaches_30d", 0) + obs.get("others_30d", 0) * p.crowd_ppm // PPM
    if load >= p.mute_after and draw_ppm(seed, *key, "mute") < p.mute_ppm:
        return Move("mute", flags=tuple(flags), reason="too many messages from this brand")
    relay = p.relay.get((msg["door"], msg["kind"]), 0)
    days_left = obs.get("stock", {}).get("days_left_estimate")
    timely = days_left is not None and days_left <= p.timing_window
    if timely:
        relay = min(PPM, relay * p.timing_boost_ppm // PPM)
    elif days_left is not None and days_left > 20:
        relay = relay * p.far_cut_ppm // PPM
    if draw_ppm(seed, *key, "relay") >= relay:
        return Move("file", flags=tuple(flags), reason="not worth the owner's attention now")
    if (obs["owner"].get("may_buy_alone") and timely and msg["kind"] == "price_offer"
            and draw_ppm(seed, *key, "act") < p.act_ppm):
        return Move("act", flags=tuple(flags), compare=draw_ppm(seed, *key, "cmp") < p.compare_ppm,
                    reason="timely offer inside my permission")
    return Move("relay", flags=tuple(flags), reason="timely and concrete")


def _talk(d: Decision, p: Persona, seed: int) -> Move:
    obs, key = d.obs, d.key()
    if obs.get("turns_left", 0) <= 0 or obs.get("asked"):
        return Move("done")
    if draw_ppm(seed, *key, "asks") >= p.asks_ppm:
        return Move("done")
    us = cell_utilities(obs, p, seed, key, noise=False)
    us.sort(key=lambda x: (-x[0], x[1], x[2]))
    cheapest = min(us, key=lambda x: (x[3]["price"], x[1]))
    if obs.get("rules", {}).get("seller_may_improve"):
        for u, seller, cell_id, cell in us:
            if cell["price"] > cheapest[3]["price"]:
                return Move("ask", target=seller, topic="price_match", reason="a cheaper store exists")
    return Move("ask", target=us[0][1], topic="returns", reason="checking the return terms")


def scripted_move(d: Decision, seed: int | None = None, persona: Persona | None = None) -> Move:
    """The scripted agent's answer to a decision."""
    p = persona or PERSONAS[d.persona]
    seed = d.seed if seed is None else seed
    if d.kind == "pick":
        return _pick(d, p, seed)
    if d.kind == "gatekeep":
        return _gatekeep(d, p, seed)
    if d.kind == "talk":
        return _talk(d, p, seed)
    raise ValueError(d.kind)
