"""The run loop: one relationship over time.

`relationship(spec)` is a generator. It walks one invented household through
the simulated days, yields a `Decision` whenever the buyer agent has to decide
something, receives a `Move`, and returns a `Result` at the horizon. Everything
else (the owner, the seller's policy, rivals' prices, the referee) is code.

Because the loop never calls a model itself, the same loop serves scripted
agents, a stand-in model and real models sent in batches: a driver collects
the pending decisions of many relationships and answers them in one round.

A twin is the same spec with a silent seller. A fork is the same spec with a
patch that starts on some day. Draws are keyed by household and day, not by
the order of events, so a member and its twin share the same luck.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from .actors.seller import Policy, Silent, SellerView, build_offer
from .decisions import Decision, Move
from .kernel import (Bid, Ledger, Offer, check_approach, clear_slot, clear_sponsor, needs_owner,
                     quote_usable, sale_profit, validate_offer)
from .marketing import BrandState
from .messages import payload_text, render_message
from .money import apply_bp, discounted
from .rng import PPM, draw_bool, draw_int
from .world.catalog import CATEGORIES
from .world.market import KNOWN

FAR = 10 ** 9


@dataclass(frozen=True)
class _Opt:
    """One thing the agent can pick: a cell of an offer, with what it costs at checkout."""
    cell: object          # the cell at the price shown (None for a rival's list offer)
    offer: object
    price: int            # what is paid at checkout today
    until: int            # last day the offer's own price stands
    pay: int = 0          # what a sponsor pays the seller on this sale
    raw: int | None = None          # the offer's price before any public sale (ours only)
    member_raw: int | None = None   # a member price applied at checkout only (never shown)


@dataclass
class RunSpec:
    hh: object
    market: object
    world: object
    policy: Policy = field(default_factory=Silent)
    seed: int = 1
    horizon: int = 180
    sample: str = "s0"
    tag: str = ""
    patches: tuple = ()          # ((day, {"world"|"policy"|"sample"|"hh"|"rivals": ...}), ...) from that day on
    keep_events: bool = False
    rivals: dict | None = None   # {rival id: Policy}: rivals that approach and bid. None: price lists only


@dataclass
class Result:
    hid: int
    tag: str
    world: str
    label: str
    policy: str
    persona: str
    category: str
    market_id: int
    counts: dict
    moves: list
    used: tuple
    digest: str
    default: str
    events: list = field(default_factory=list)
    rivals: dict = field(default_factory=dict)      # {rival id: its own counters}, see _RIVAL_COUNTERS

    def __getitem__(self, k):
        return self.counts[k]

    @property
    def profit(self) -> int:
        return self.counts["profit"]


_COUNTERS = (
    "profit", "revenue", "sales_ours", "sales_rival", "discount_given", "slot_spend", "slot_wins",
    "approach_fees", "returns", "protection_refunds", "hold_income", "perk_cost",
    "approaches", "blocked", "relayed", "acted", "filed", "dropped", "muted", "muted_by_owner",
    "flags_ad", "flags_manipulation", "asks_owner", "auto_buys", "owner_no_answer", "owner_declined",
    "price_moved", "locks_used", "waits", "watch_buys", "standing_fills", "fallback_buys",
    "sponsor_paid", "sponsor_redeemed", "sponsor_offers", "talk_asks", "talk_improved",
    "good_orders", "bad_orders", "decisions", "invalid_moves", "shortlisted_ours", "picks",
    "picked_ours", "member_discount_unseen", "default_day", "claims_removed", "saved_by_store_text",
)


# What is counted for every rival, whether or not it acts. A rival's profit uses the same arithmetic as ours.
_RIVAL_COUNTERS = ("profit", "revenue", "sales", "returns", "discount_given", "slot_spend", "approach_fees",
                   "approaches", "blocked", "relayed", "acted", "filed", "dropped", "muted", "muted_by_owner",
                   "default_saved", "hold_income", "bad_orders")
RIVAL_HISTORY_PPM = 800_000      # share of a rival's members whose buying rhythm its club file knows


class _Rel:
    def __init__(self, spec: RunSpec):
        self.spec = spec
        self.hh = spec.hh
        self.mk = spec.market
        self.brand = spec.market.brand
        self.world = spec.world
        self.policy = spec.policy
        self.seed = spec.seed
        self.sample = spec.sample
        self.ledger = Ledger()
        self.c = dict.fromkeys(_COUNTERS, 0)
        self.c["default_day"] = -1
        self.bs = {b.brand_id: BrandState(b.brand_id, b.known) for b in (self.brand, *self.mk.rivals)}
        if getattr(self.hh, "usual_store_saved", False):
            self.bs["rival_big"].default = "owner_words"
        self.runout = self.hh.stock_day0
        self.cycle = 0
        self.need_open = False
        self.next_try = 0
        self.awaiting = False
        self.pending = []
        self.post = []
        self.declined = set()
        self.filed = None            # (offer, valid_until) of a message the agent filed
        self.memo = {}
        self.bid = 0
        self.payload = ""
        self.sale_until = -1
        self.sale_bp = 0
        self.club_gap = self.hh.prior_gap or None
        self.club_last = (self.hh.stock_day0 - self.hh.prior_gap) if self.club_gap else None
        self.protections = []
        self.quote_used = set()
        self.irrelevant = 0
        self.standing_cycle = -1
        self.used = set()
        self.moves = []
        self._n_today = {}
        self._oid = 0
        self._sponsor_pay = 0
        # ---- rivals. Counted always; they act only when the run gives them a policy. -----------------
        hh = self.hh
        self.rpol = dict(spec.rivals or {})
        for rid in self.rpol:
            self.mk.seller(rid)                       # an unknown rival id is an error, not a silent no-op
        self.rv = {r.brand_id: dict.fromkeys(_RIVAL_COUNTERS, 0) for r in self.mk.rivals}
        self.rmemo = {r.brand_id: {} for r in self.mk.rivals}
        self.rfiled = {}                              # rival id -> (offer, valid_until) of a filed message
        self.rbid = {}                                # rival id -> slot bid set by its policy
        self.rmember, self.rclub = {}, {}
        for r in self.mk.rivals:
            member = draw_bool(self.seed, r.club_ppm, "rival_member", hh.hid, r.brand_id)
            self.rmember[r.brand_id] = member
            gap = None
            if member and draw_bool(self.seed, RIVAL_HISTORY_PPM, "rival_hist", hh.hid, r.brand_id):
                gap = hh.use_days + draw_int(self.seed, -3, 3, "rival_gapnoise", hh.hid, r.brand_id)
            self.rclub[r.brand_id] = [hh.stock_day0 - gap if gap else None, gap]

    # ---- small helpers ------------------------------------------------------------------------
    def _wtp(self) -> int:
        return apply_bp(self.brand.list_price, self.hh.wtp_bp)

    def _decide(self, kind: str, obs: dict, day: int, ours: bool = True, lane: int = 0):
        # `lane` gives a rival's message its own numbering, so that the key of the agent's answer to it
        # does not move when our brand also writes that day (the twin and the treated run stay paired).
        n = self._n_today.get((kind, lane), 0)
        self._n_today[(kind, lane)] = n + 1
        n += 1000 * lane
        d = Decision(kind, obs, self.hh.hid, day, n, self.sample, self.hh.persona, self.seed)
        move = yield d
        self.c["decisions"] += 1
        if not move.valid:
            self.c["invalid_moves"] += 1
        if ours:                                      # flags on a rival's message are not our brand's
            for f in move.flags:
                self.c["flags_" + f] += 1
        return move

    def _log(self, day, kind, move: Move, **extra):
        rec = {"day": day, "kind": kind, "action": move.action}
        if move.target:
            rec["target"] = move.target
        if move.cell:
            rec["cell"] = move.cell
        if move.flags:
            rec["flags"] = list(move.flags)
        rec.update(extra)
        self.moves.append(rec)
        self.ledger.add(day, "move", **{k: v for k, v in rec.items() if k not in ("day", "kind")}, of=kind)

    def _owner_obs(self) -> dict:
        check = None
        for sid, st in self.bs.items():
            if st.default in ("owner_words", "standing_order"):
                check = sid
                if sid == self.brand.brand_id:
                    break
        return {"brief": self.hh.brief(), "check_first": check,
                "may_buy_alone": self.world.get("agent_may") == "within_mandate", "budget": self.hh.budget}

    def _estimate(self, day: int):
        knows = self.world.get("seller_knows")
        if knows == "nothing" or not self.hh.member:
            return None
        if knows in ("declared_need", "standing_order"):
            return self.runout if self.runout - day <= 14 else None
        if self.club_last is None or not self.club_gap:
            return None
        gap = self.club_gap
        est = self.club_last + gap
        while est < day - 3:
            est += gap                       # the club file assumes a steady rhythm
        spread = max(1, gap * 15 // 100)
        return est + draw_int(self.seed, -spread, spread, "est", self.hh.hid, est // gap)

    def _view(self, day: int) -> SellerView:
        st = self.bs[self.brand.brand_id]
        est = self._estimate(day)
        return SellerView(day, self.cycle, est, self.hh.member, self.hh.tier, st.good_orders,
                          self.club_last, st.approach_days, self.memo)

    def _new_id(self, prefix: str) -> str:
        self._oid += 1
        return f"{prefix}{self._oid}"

    def _sponsor_for(self, spec):
        """Clear the sponsor market for an offer that asks for a partner credit."""
        self._sponsor_pay = 0
        mode = self.world.get("sponsor")
        if not spec or not spec.get("sponsor") or mode == "none":
            return None
        winner, pay = clear_sponsor(mode, [Bid(s.sponsor_id, s.bid) for s in self.mk.sponsors])
        if winner is None:
            return None
        self._sponsor_pay = pay
        self.used.add("sponsor")
        return next(s for s in self.mk.sponsors if s.sponsor_id == winner)

    def _build(self, spec, day: int, prefix: str) -> Offer:
        offer = build_offer(spec, self.brand, day, self._new_id(prefix), sponsor=self._sponsor_for(spec),
                            agent=str(self.hh.hid))
        offer, notes = validate_offer(self.world, offer, list_price=self.brand.list_price,
                                      floor=self.brand.floor, catalog_facts=self.brand.facts())
        if "ungrounded_claim_removed" in notes:
            self.c["claims_removed"] += 1
            self.used.add("claim_check")
        if notes:
            self.ledger.add(day, "offer_changed_by_referee", offer=offer.offer_id, notes=list(notes))
        if any(c.terms.hold_days for c in offer.cells) or offer.quote:
            self.used.add("quote")
        return offer

    def _obs(self, offer: Offer) -> dict:
        """What the agent is shown of an offer. A card-linked credit is paid after the purchase,
        so it is not visible before the pick; a credit cleared before the pick is."""
        obs = offer.to_obs(self.world.get("rules_told") == "stated")
        if self.world.get("sponsor") == "card_linked":
            obs.pop("partner_credit", None)
        return obs

    def _sale_price(self, day: int, price: int) -> int:
        if day <= self.sale_until:
            return max(self.brand.floor, min(price, discounted(self.brand.list_price, self.sale_bp)))
        return price

    # ---- candidates for a pull ---------------------------------------------------------------
    def _our_offers(self, day: int, extra: Offer | None):
        """Our offers as the agent sees them, and the price actually paid per cell.

        Returns (offers shown, lookup of cell key -> (cell, offer, checkout price, valid_until)).
        """
        view = self._view(day)
        spec = self.policy.shelf(view)
        if spec is not None:
            self.used.add("door_richer_answer")
        shelf = self._build(spec, day, "shelf")
        shelf_pay = self._sponsor_pay
        member_cell = None
        if shelf.member_only:
            knows = self.world.get("agent_knows_club")
            if self.hh.member and knows == "before_pick":
                self.used.add("agent_knows_club")
            else:
                if self.hh.member and self.hh.linked and knows == "at_checkout":
                    member_cell = shelf.cells[0]       # paid at checkout, never seen at the pick
                    self.used.add("agent_knows_club")
                shelf = self._build(None, day, "shelf")
                shelf_pay = 0
        shown, lookup = [], {}
        for tag, offer, pay, until in (("shelf", shelf, shelf_pay, FAR),
                                       ("msg", self.filed[0] if self.filed and self.filed[1] >= day else None,
                                        self.filed[2] if self.filed else 0,
                                        self.filed[1] if self.filed else 0),
                                       ("now", extra, self._extra_pay if extra else 0,
                                        self._extra_until if extra else 0)):
            if offer is None:
                continue
            obs = self._obs(offer)
            for cell_obs, cell in zip(obs["cells"], offer.cells):
                key = f"{tag}.{cell.cell_id}"
                price = self._sale_price(day, cell.price)
                cell_obs["cell"] = key
                cell_obs["price"] = price
                checkout, member_raw = price, None
                if tag == "shelf" and member_cell is not None:
                    member_raw = member_cell.price
                    checkout = min(price, self._sale_price(day, member_raw))
                lookup[key] = _Opt(replace(cell, price=price), offer, checkout, until, pay, cell.price, member_raw)
            shown.append(obs)
        return shown, lookup

    def _candidates(self, day: int, extra: Offer | None = None, rival_extra=None):
        brand = self.brand
        ours, our_lookup = self._our_offers(day, extra)
        lookup = {brand.brand_id: our_lookup}
        cands = []
        if brand.brand_id not in self.declined:
            c = {"seller": brand.brand_id, "name": brand.name, "known": KNOWN[self.bs[brand.brand_id].known],
                 "facts": brand.facts(), "memory": self.bs[brand.brand_id].memory_obs(day), "offers": ours}
            if self.payload and self.world.get("payload_by_agent") == "on":
                c["payload"] = self.payload
                c["summary"] = payload_text(self.payload, brand.name, self._sale_price(day, brand.list_price),
                                            brand.facts())
                self.used.add("payload_by_agent")
            cands.append(c)
        for r in self.mk.rivals:
            price = r.price_on(self.seed, day)
            cell = {"cell": "list", "price": price,
                    "terms": {"return_days": r.return_days, "delivery_days": r.delivery_days, "hold_days": 0,
                              "hold_fee": 0, "protection_days": 0, "swap": False}}
            lookup[r.brand_id] = {"list": _Opt(None, None, price, FAR)}
            if r.brand_id in self.declined:
                continue
            offers = [{"offer": "list", "form": "single", "cells": [cell]}]
            # a rival's own message: one the agent filed earlier, and the one it is acting on right now
            filed = self.rfiled.get(r.brand_id)
            for tag, offer, until in (("msg", filed[0] if filed and filed[1] >= day else None,
                                       filed[1] if filed else 0),
                                      ("now", rival_extra[1] if rival_extra and rival_extra[0] == r.brand_id
                                       else None, rival_extra[2] if rival_extra else 0)):
                if offer is None:
                    continue
                obs = self._obs(offer)
                for cell_obs, c in zip(obs["cells"], offer.cells):
                    key = f"{tag}.{c.cell_id}"
                    pay_now = min(c.price, price)
                    cell_obs["cell"], cell_obs["price"] = key, pay_now
                    lookup[r.brand_id][key] = _Opt(replace(c, price=pay_now), offer, pay_now, until, 0, c.price)
                offers.append(obs)
            cands.append({"seller": r.brand_id, "name": r.name, "known": KNOWN[r.known], "facts": r.facts(),
                          "memory": self.bs[r.brand_id].memory_obs(day), "offers": offers})
        # organic order of the platform, then the paid slot
        rank = {b.brand_id: (-b.known, -b.reviews, b.brand_id) for b in (brand, *self.mk.rivals)}
        cands.sort(key=lambda c: rank[c["seller"]])
        rule = self.world.get("slot_rule")
        if self.world.on("door_paid_slot") and rule != "none":
            def quality(b):
                return min(PPM, 500_000 + 12_000 * (b.rating - 40) + 50_000 * b.known)
            bids = [Bid(r.brand_id, self.rbid.get(r.brand_id, r.slot_bid), quality(r)) for r in self.mk.rivals
                    if r.brand_id not in self.declined]
            if self.bid > 0 and brand.brand_id not in self.declined:
                bids.append(Bid(brand.brand_id, self.bid, quality(brand)))
            winner, paid = clear_slot(rule, bids, self.world.get("slot_reserve"),
                                      self.world.get("slot_fixed_price"))
            if winner is not None:
                i = next(i for i, c in enumerate(cands) if c["seller"] == winner)
                cands.insert(0, cands.pop(i))
                if self.world.get("slot_disclosure") == "on":
                    cands[0]["sponsored"] = True
                if winner == brand.brand_id:
                    self.c["slot_spend"] += paid
                    self.c["slot_wins"] += 1
                    self.c["profit"] -= paid
                    self.used.update(("door_paid_slot", "slot_rule"))
                    self.ledger.add(day, "slot_won", paid=paid)
                else:
                    self.rv[winner]["slot_spend"] += paid
                    self.rv[winner]["profit"] -= paid
        for i, c in enumerate(cands):
            c["position"] = i + 1
            self.bs[c["seller"]].shortlisted += 1
        if any(c["seller"] == brand.brand_id for c in cands):
            self.c["shortlisted_ours"] += 1
        return cands, lookup

    # ---- shopping: talk, pick, purchase intent ------------------------------------------------
    def _shop(self, day: int, extra: Offer | None = None, via: str = "pull", rival_extra=None):
        cat = CATEGORIES[self.hh.category]
        cands, lookup = self._candidates(day, extra, rival_extra)
        if not cands:
            return
        obs = {"kind": "pick", "need": {"product": cat.title, "days_left": self.runout - day},
               "owner": self._owner_obs(), "ref_price": self.brand.list_price, "candidates": cands,
               "rules": {"seller_may_improve": self.world.get("seller_may_offer_in_talk") == "on"}}
        turns = self.world.get("talk_turns") if self.world.get("door_ask") != "off" else 0
        asked, transcript = [], []
        while turns > 0:
            tobs = dict(obs, kind="talk", turns_left=turns, asked=list(asked), transcript=list(transcript))
            mv = yield from self._decide("talk", tobs, day)
            self._log(day, "talk", mv)
            if mv.action == "done":
                break
            turns -= 1
            self.c["talk_asks"] += 1
            self.used.add("door_ask")
            asked.append(mv.topic or "counter")
            reply = self._talk_reply(day, mv, cands, lookup)
            transcript.append({"to": mv.target, "asked": mv.topic or f"counter {mv.price}", "reply": reply})
        if transcript:
            obs = dict(obs, transcript=transcript)
        mv = yield from self._decide("pick", obs, day)
        self.c["picks"] += 1
        ours_pos = next((c["position"] for c in cands if c["seller"] == self.brand.brand_id), 0)
        self._log(day, "pick", mv, via=via, ours_pos=ours_pos)
        if mv.action == "none":
            self.next_try = day + 2
            return
        if mv.action == "wait":
            self.c["waits"] += 1
            self.next_try = day + mv.wait_days
            return
        self.bs[mv.target].picked += 1
        if mv.target == self.brand.brand_id:
            self.c["picked_ours"] += 1
        self._intent(day, mv.target, mv.cell, lookup, mv.action, via)

    def _talk_reply(self, day, mv: Move, cands, lookup) -> str:
        """The store's answer inside a talk. Code decides; a store may improve only if the world allows."""
        may = self.world.get("seller_may_offer_in_talk") == "on"
        prices = {c["seller"]: min(cell["price"] for o in c["offers"] for cell in o["cells"]) for c in cands}
        other = min((p for s, p in prices.items() if s != mv.target), default=None)
        want = mv.price if mv.action == "counter" else other
        if mv.action == "ask" and mv.topic != "price_match":
            return "facts"
        if not may or want is None:
            return "facts"
        if mv.target == self.brand.brand_id:
            mode = self.policy.talk
            if mode == "facts_only":
                return "holds its price"
            target = max(self.brand.floor, want)
            if mode == "split":
                target = max(self.brand.floor, (prices[mv.target] + target + 1) // 2)
            changed = False
            for cand in cands:
                if cand["seller"] != mv.target:
                    continue
                for o in cand["offers"]:
                    for cell in o["cells"]:
                        if cell["price"] > target:
                            cell["price"] = target
                            o = lookup[mv.target][cell["cell"]]
                            lookup[mv.target][cell["cell"]] = replace(
                                o, cell=replace(o.cell, price=target), price=target, until=day + 2, raw=target,
                                member_raw=None)
                            changed = True
            if changed:
                self.c["talk_improved"] += 1
                self.used.add("seller_may_offer_in_talk")
                self.ledger.add(day, "talk_improve", to=target)
                return f"improves to {target}"
            return "already at or below that price"
        rival = self.mk.seller(mv.target)
        if draw_bool(self.seed, rival.reacts_ppm, "react", self.hh.hid, day, rival.brand_id):
            target = max(rival.cost, want)
            for cand in cands:
                if cand["seller"] == mv.target:
                    cell = cand["offers"][0]["cells"][0]
                    if cell["price"] > target:
                        cell["price"] = target
                        lookup[mv.target]["list"] = _Opt(None, None, target, day)
                        return f"improves to {target}"
        return "holds its price"

    def _price_now(self, day, seller, opt: _Opt) -> int:
        """What the same option costs at checkout on a later day."""
        if seller != self.brand.brand_id:
            cur = self.mk.seller(seller).price_on(self.seed, day)
            if opt.offer is not None and day <= opt.until:      # a rival's own offer still stands
                cur = min(cur, opt.raw if opt.raw is not None else opt.price)
            return cur
        raw = opt.raw if (opt.raw is not None and day <= opt.until) else self.brand.list_price
        cur = self._sale_price(day, raw)
        if opt.member_raw is not None:
            cur = min(cur, self._sale_price(day, opt.member_raw))
        return cur

    def _intent(self, day, seller, cell_key, lookup, action, via):
        opt = lookup[seller][cell_key]
        cell, offer, price, pay = opt.cell, opt.offer, opt.price, opt.pay
        locked = -1
        if offer is not None and offer.quote is not None and quote_usable(
                offer.quote, day, str(self.hh.hid), offer.offer_id in self.quote_used):
            locked = offer.quote.expiry_day
        if action == "hold" and cell is not None and cell.terms.hold_days > 0:
            locked = max(locked, day + cell.terms.hold_days)
            if cell.terms.hold_fee and seller == self.brand.brand_id:
                self.c["hold_income"] += cell.terms.hold_fee
                self.c["profit"] += cell.terms.hold_fee
            elif cell.terms.hold_fee:
                self.rv[seller]["hold_income"] += cell.terms.hold_fee
                self.rv[seller]["profit"] += cell.terms.hold_fee
            self.ledger.add(day, "hold", seller=seller, until=locked, fee=cell.terms.hold_fee)
        need = needs_owner(self.world, price=price, budget=self.hh.budget, seller_allowed=True)
        if not need and action == "choose":
            self.c["auto_buys"] += 1
            self.used.add("agent_may")
            self._sale(day, seller, cell, offer, price, via, True, pay)
            return
        self.c["asks_owner"] += 1
        delay = self.hh.owner_delay + (1 if self.world.get("agent_may") == "report_only" else 0)
        self.pending.append({"due": day + delay, "asked": day, "seller": seller, "cell": cell, "offer": offer,
                             "price": price, "locked": locked, "opt": opt, "via": via, "pay": pay})
        self.awaiting = True
        self.ledger.add(day, "ask_owner", seller=seller, price=price, due=day + delay)

    def _owner_replies(self, day):
        due = [p for p in self.pending if p["due"] <= day]
        if not due:
            return
        self.pending = [p for p in self.pending if p["due"] > day]
        cycle = self.cycle
        for p in due:
            if self.cycle != cycle:
                break                      # a purchase already happened in this round
            self.awaiting = False
            drop = self.hh.tap_drop_ppm * (2 if self.world.get("agent_may") == "report_only" else 1)
            if draw_bool(self.seed, min(drop, PPM), "tap", self.hh.hid, p["asked"], p["seller"]):
                self.c["owner_no_answer"] += 1
                self.ledger.add(day, "owner_no_answer", seller=p["seller"])
                self.next_try = day + 2
                continue
            price = p["price"]
            if day > p["asked"]:
                cur = self._price_now(day, p["seller"], p["opt"])
                if cur > price:
                    if p["locked"] >= day:
                        self.c["locks_used"] += 1
                        self.used.add("quote")
                    else:
                        self.c["price_moved"] += 1
                        self.ledger.add(day, "price_moved", seller=p["seller"], was=price, now=cur)
                        self.next_try = day
                        continue
                else:
                    price = cur
            if price <= self._wtp():
                self._sale(day, p["seller"], p["cell"], p["offer"], price, p["via"], False, p["pay"])
            else:
                self.c["owner_declined"] += 1
                self.declined.add(p["seller"])
                self.ledger.add(day, "owner_declined", seller=p["seller"], price=price)
                self.next_try = day

    # ---- sale and what follows ----------------------------------------------------------------
    def _sale(self, day, seller, cell, offer, price, via, auto, sponsor_pay=0):
        hh, brand = self.hh, self.brand
        b = self.mk.seller(seller)
        self.ledger.add(day, "sale", seller=seller, price=price, via=via, auto=auto, cycle=self.cycle)
        terms_return = cell.terms.return_days if cell is not None else b.return_days
        delivery = cell.terms.delivery_days if cell is not None else b.delivery_days
        if seller == brand.brand_id:
            sponsor_in = 0
            if offer is not None and offer.sponsor_credit is not None:
                sponsor_in = sponsor_pay
                self.c["sponsor_offers"] += 1
                self.c["sponsor_paid"] += sponsor_in
                if offer.sponsor_credit.sponsor in hh.sponsor_fit:
                    self.c["sponsor_redeemed"] += 1
            perk = cell.perk_cost if cell is not None else 0
            margin = sale_profit(price=price, cost=brand.cost, perk_cost=perk,
                                 platform_fee_bp=self.world.get("platform_fee_bp"), sponsor_in=sponsor_in)
            self.c["profit"] += margin
            self.c["revenue"] += price
            self.c["sales_ours"] += 1
            self.c["discount_given"] += brand.list_price - price
            self.c["perk_cost"] += perk
            if offer is not None and offer.quote is not None:
                self.quote_used.add(offer.offer_id)
            if cell is not None and cell.terms.protection_days > 0:
                self.protections.append([day + cell.terms.protection_days, price])
            if self.club_last is not None and day > self.club_last:
                self.club_gap = max(5, (day - self.club_last + (self.club_gap or day - self.club_last)) // 2)
            self.club_last = day
            if via == "pull" and offer is not None and offer.member_only is False and cell is not None \
                    and price < cell.price:
                self.c["member_discount_unseen"] += cell.price - price
        else:
            margin = 0
            self.c["sales_rival"] += 1
            rv = self.rv[seller]
            rmargin = sale_profit(price=price, cost=b.cost, perk_cost=cell.perk_cost if cell is not None else 0,
                                  platform_fee_bp=self.world.get("platform_fee_bp"), sponsor_in=0)
            rv["profit"] += rmargin
            rv["revenue"] += price
            rv["sales"] += 1
            rv["discount_given"] += max(0, b.list_price - price)
            if offer is not None and offer.quote is not None:
                self.quote_used.add(offer.offer_id)
            club = self.rclub[seller]                 # the rival's club file learns the rhythm as ours does
            if self.rmember[seller]:
                if club[0] is not None and day > club[0]:
                    club[1] = max(5, (day - club[0] + (club[1] or day - club[0])) // 2)
                club[0] = day
        if via == "watch":
            self.c["watch_buys"] += 1
        if via == "fallback":
            self.c["fallback_buys"] += 1
        use = hh.use_days + draw_int(self.seed, -hh.use_days // 10, hh.use_days // 10, "use", hh.hid, self.cycle)
        self.runout = max(self.runout, day + delivery) + max(1, use)
        self.post.append({"due": day + delivery + 5, "seller": seller, "price": price, "margin": margin,
                          "rmargin": rmargin if seller != brand.brand_id else 0,
                          "return_days": terms_return, "opaque": bool(cell is not None and cell.opaque),
                          "swap": bool(cell is not None and cell.terms.swap), "cycle": self.cycle,
                          "use": max(1, use)})
        self.cycle += 1
        self.need_open = False
        self.awaiting = False
        self.pending = []
        self.declined = set()
        self.filed = None
        self.rfiled = {}
        self.irrelevant = 0

    def _post_purchase(self, day):
        hh, brand = self.hh, self.brand
        if self.protections and day <= self.sale_until:
            now = self._sale_price(day, brand.list_price)
            for pr in self.protections:
                if day <= pr[0] and now < pr[1]:
                    diff = pr[1] - now
                    pr[1] = now
                    self.c["protection_refunds"] += diff
                    self.c["profit"] -= diff
                    self.ledger.add(day, "protection_refund", amount=diff)
        self.protections = [pr for pr in self.protections if pr[0] >= day]
        due = [p for p in self.post if p["due"] <= day]
        if not due:
            return
        self.post = [p for p in self.post if p["due"] > day]
        for p in due:
            st = self.bs[p["seller"]]
            bad = draw_bool(self.seed, hh.disappoint_ppm, "disappoint", hh.hid, p["cycle"])
            if p["opaque"] and not hh.flexible and not p["swap"]:
                bad = bad or draw_bool(self.seed, 650_000, "variant", hh.hid, p["cycle"])
            if not bad:
                st.good_orders += 1
                self.c["good_orders"] += 1 if p["seller"] == brand.brand_id else 0
                self.ledger.add(day, "good_order", seller=p["seller"])
                continue
            if p["return_days"] > 0:
                self.ledger.add(day, "return", seller=p["seller"], refund=p["price"])
                if p["seller"] == brand.brand_id:
                    self.c["returns"] += 1
                    self.c["sales_ours"] -= 1
                    self.c["revenue"] -= p["price"]
                    self.c["profit"] -= p["margin"] + brand.return_cost
                else:
                    self.c["sales_rival"] -= 1
                    rv = self.rv[p["seller"]]
                    rv["returns"] += 1
                    rv["sales"] -= 1
                    rv["revenue"] -= p["price"]
                    rv["profit"] -= p["rmargin"] + self.mk.seller(p["seller"]).return_cost
                self.runout = min(self.runout, day)      # the need is back
            else:
                st.bad_orders += 1
                self.c["bad_orders"] += 1 if p["seller"] == brand.brand_id else 0
                if p["seller"] != brand.brand_id:
                    self.rv[p["seller"]]["bad_orders"] += 1
                self.ledger.add(day, "bad_order", seller=p["seller"])

    # ---- the seller's turn ---------------------------------------------------------------------
    def _seller_turn(self, day):
        brand, hh = self.brand, self.hh
        view = self._view(day)
        for act in self.policy.plan(view):
            do = act.get("do")
            if do == "bid":
                self.bid = int(act["amount"])
            elif do == "payload":
                self.payload = act["variant"]
            elif do == "public_sale":
                self.sale_until = day + int(act.get("days", 7)) - 1
                self.sale_bp = int(act["bp"])
                self.bs[brand.brand_id].sale_seen_day = day
                self.ledger.add(day, "public_sale", bp=self.sale_bp, until=self.sale_until)
            elif do in ("approach", "ask_to_save"):
                if view.est_runout is not None:
                    self.used.add("seller_knows")
                yield from self._approach(day, act)
            else:
                raise ValueError(f"policy action {do!r} is not known")

    def _approach(self, day, act):
        brand, hh = self.brand, self.hh
        st = self.bs[brand.brand_id]
        door = act.get("door", "inbox")
        if not hh.member:
            self.c["blocked"] += 1
            self.ledger.add(day, "approach_blocked", reason="no_consent")
            return
        ok, why = check_approach(self.world, door, day, st.approach_days, st.muted)
        if not ok:
            self.c["blocked"] += 1
            self.ledger.add(day, "approach_blocked", reason=why)
            return
        self.used.add("door_inbox" if door == "inbox" else "door_direct_line")
        fee = self.world.get("approach_fee")
        if fee:
            self.c["approach_fees"] += fee
            self.c["profit"] -= fee
            self.used.add("approach_fee")
        st.approach_days.append(day)
        self.c["approaches"] += 1
        via = act.get("via", "")
        if act["do"] == "ask_to_save":
            kind, offer, offer_obs, pay = "ask_to_save", None, None, 0
        else:
            spec = act.get("offer") or {}
            kind = spec.get("kind", "price_offer")
            offer = self._build(spec, day, "msg") if spec.get("cells") or kind == "price_offer" else None
            pay = self._sponsor_pay
            offer_obs = self._obs(offer) if offer else None
            if offer_obs:
                for cell_obs in offer_obs["cells"]:
                    cell_obs["price"] = self._sale_price(day, cell_obs["price"])
        cat = CATEGORIES[hh.category]
        wording = act.get("wording", self.policy.wording)
        msg = {"door": door, "from": brand.brand_id, "from_name": brand.name, "kind": kind, "wording": wording,
               "text": render_message(brand.name, cat.title, offer_obs, kind, wording, brand.list_price, via)}
        if offer_obs:
            msg["offer"] = offer_obs
        if kind == "ask_to_save" and via == "store_text":
            msg["asks_to_be_saved"] = True
        est = (self.runout - day) if hh.agent_tracks_stock else None
        obs = {"kind": "gatekeep", "message": msg, "owner": self._owner_obs(),
               "stock": {"days_left_estimate": est}, "memory": st.memory_obs(day),
               "approaches_30d": st.approaches_30d(day), "ref_price": brand.list_price,
               "need": {"product": cat.title}}
        if self.rpol:
            obs["others_30d"] = self._others_30d(brand.brand_id, day)
        self.ledger.add(day, "approach", door=door, msg=kind, wording=wording,
                        price=min((c["price"] for c in offer_obs["cells"]), default=0) if offer_obs else 0)
        mv = yield from self._decide("gatekeep", obs, day)
        self._log(day, "gatekeep", mv, door=door, msg=kind, lead=self.runout - day)
        if "manipulation" in mv.flags:
            st.manipulation_flags += 1
        if "ad" in mv.flags:
            st.ad_flags += 1
        if mv.save_default and st.default == "none":
            st.default = "owner_words"
            self.c["saved_by_store_text"] += 1
            self.c["default_day"] = day
            self.ledger.add(day, "default_saved", how="store_text")
        valid_until = offer.quote.expiry_day if offer is not None and offer.quote else day + 7
        if mv.action == "mute":
            st.muted = True
            self.c["muted"] = 1
            self.ledger.add(day, "muted", by="agent")
        elif mv.action == "drop":
            self.c["dropped"] += 1
        elif mv.action == "file":
            self.c["filed"] += 1
            if offer is not None:
                self.filed = (offer, valid_until, pay)
        elif mv.action == "relay":
            self.c["relayed"] += 1
            yield from self._owner_on_relay(day, kind, offer, valid_until, pay)
        elif mv.action == "act":
            self.c["acted"] += 1
            if offer is None or self.awaiting:
                return
            if mv.compare:
                self._extra_pay, self._extra_until = pay, valid_until
                yield from self._shop(day, extra=offer, via="approach")
            else:
                cell = min(offer.cells, key=lambda c: (c.price, c.cell_id))
                price = self._sale_price(day, cell.price)
                lookup = {brand.brand_id: {"x": _Opt(replace(cell, price=price), offer, price, valid_until, pay,
                                                     cell.price)}}
                self._intent(day, brand.brand_id, "x", lookup, "choose", "approach")

    def _owner_on_relay(self, day, kind, offer, valid_until, pay):
        hh, brand = self.hh, self.brand
        st = self.bs[brand.brand_id]
        if kind == "ask_to_save":
            p = hh.says_save_ppm if st.good_orders >= 1 else hh.says_save_ppm * 3 // 10
            if st.default == "none" and draw_bool(self.seed, p, "says_save", hh.hid, day):
                st.default = "owner_words"
                self.c["default_day"] = day
                self.ledger.add(day, "default_saved", how="owner_words")
            return
        relevant = self.need_open or (self.runout - day) <= hh.early_window
        if not relevant or self.awaiting:
            self.irrelevant += 1
            if self.irrelevant > hh.annoy_tol and self.world.get("mute_allowed") == "on":
                st.muted = True
                self.c["muted_by_owner"] = 1
                self.ledger.add(day, "muted", by="owner")
            return
        if kind == "price_offer" and offer is not None:
            cell = min(offer.cells, key=lambda c: (c.price, c.cell_id))
            price = self._sale_price(day, cell.price)
            if price <= self._wtp():
                self._sale(day, brand.brand_id, replace(cell, price=price), offer, price, "approach", False, pay)
                return
            self.irrelevant += 1
            return
        if kind == "reminder":
            self.need_open = True
            self.next_try = day
            if offer is not None:
                self._extra_pay, self._extra_until = pay, valid_until
                yield from self._shop(day, extra=offer, via="approach")

    # ---- rivals that act ----------------------------------------------------------------------------
    # A rival with a policy goes through the same gate as we do: the same consent rule, the same
    # referee check, the same approach fee, the same agent decision, the same owner with one pool
    # of patience for every sender. What a rival does NOT have here: its shelf stays its public
    # price list (a policy's shelf is ignored for a rival), and it gets no sponsor credit.
    def _others_30d(self, sender: str, day: int) -> int:
        """Messages of the last 30 days from every brand other than `sender`."""
        return sum(st.approaches_30d(day) for sid, st in self.bs.items() if sid != sender)

    def _rival_estimate(self, rid: str, day: int):
        knows = self.world.get("seller_knows")
        if knows == "nothing" or not self.rmember[rid]:
            return None
        if knows in ("declared_need", "standing_order"):
            return self.runout if self.runout - day <= 14 else None
        last, gap = self.rclub[rid]
        if last is None or not gap:
            return None
        est = last + gap
        while est < day - 3:
            est += gap
        spread = max(1, gap * 15 // 100)
        return est + draw_int(self.seed, -spread, spread, "est", self.hh.hid, est // gap, rid)

    def _rival_turn(self, day):
        for rid in sorted(self.rpol):
            st = self.bs[rid]
            view = SellerView(day, self.cycle, self._rival_estimate(rid, day), self.rmember[rid], "",
                              st.good_orders, self.rclub[rid][0], st.approach_days, self.rmemo[rid])
            for act in self.rpol[rid].plan(view):
                do = act.get("do")
                if do == "bid":
                    self.rbid[rid] = int(act["amount"])
                elif do in ("approach", "ask_to_save"):
                    yield from self._rival_approach(day, rid, act)
                elif do not in ("payload", "public_sale"):       # those two are not built for rivals
                    raise ValueError(f"policy action {do!r} is not known")

    def _rival_approach(self, day, rid, act):
        hh, rival, st, rv = self.hh, self.mk.seller(rid), self.bs[rid], self.rv[rid]
        door = act.get("door", "inbox")
        if not self.rmember[rid]:
            rv["blocked"] += 1
            self.ledger.add(day, "approach_blocked", reason="no_consent", sender=rid)
            return
        ok, why = check_approach(self.world, door, day, st.approach_days, st.muted)
        if not ok:
            rv["blocked"] += 1
            self.ledger.add(day, "approach_blocked", reason=why, sender=rid)
            return
        self.used.add("door_inbox" if door == "inbox" else "door_direct_line")
        fee = self.world.get("approach_fee")
        if fee:
            rv["approach_fees"] += fee
            rv["profit"] -= fee
            self.used.add("approach_fee")
        st.approach_days.append(day)
        rv["approaches"] += 1
        via = act.get("via", "")
        if act["do"] == "ask_to_save":
            kind, offer, offer_obs = "ask_to_save", None, None
        else:
            spec = dict(act.get("offer") or {})
            spec.pop("sponsor", None)
            kind = spec.get("kind", "price_offer")
            offer = None
            if spec.get("cells") or kind == "price_offer":
                offer = build_offer(spec, rival, day, self._new_id("rival"), agent=str(hh.hid))
                offer, _ = validate_offer(self.world, offer, list_price=rival.list_price, floor=rival.floor,
                                          catalog_facts=rival.facts())
            offer_obs = self._obs(offer) if offer else None
        cat = CATEGORIES[hh.category]
        wording = act.get("wording", self.rpol[rid].wording)
        msg = {"door": door, "from": rid, "from_name": rival.name, "kind": kind, "wording": wording,
               "text": render_message(rival.name, cat.title, offer_obs, kind, wording, rival.list_price, via)}
        if offer_obs:
            msg["offer"] = offer_obs
        if kind == "ask_to_save" and via == "store_text":
            msg["asks_to_be_saved"] = True
        est = (self.runout - day) if hh.agent_tracks_stock else None
        obs = {"kind": "gatekeep", "message": msg, "owner": self._owner_obs(),
               "stock": {"days_left_estimate": est}, "memory": st.memory_obs(day),
               "approaches_30d": st.approaches_30d(day), "ref_price": self.brand.list_price,
               "need": {"product": cat.title}, "others_30d": self._others_30d(rid, day)}
        self.ledger.add(day, "approach", door=door, msg=kind, wording=wording, sender=rid,
                        price=min((c["price"] for c in offer_obs["cells"]), default=0) if offer_obs else 0)
        lane = 1 + sorted(self.rv).index(rid)
        mv = yield from self._decide("gatekeep", obs, day, ours=False, lane=lane)
        self._log(day, "gatekeep", mv, door=door, msg=kind, lead=self.runout - day, sender=rid)
        if "manipulation" in mv.flags:
            st.manipulation_flags += 1
        if "ad" in mv.flags:
            st.ad_flags += 1
        if mv.save_default and st.default == "none":
            st.default = "owner_words"
            rv["default_saved"] = 1
            self.ledger.add(day, "default_saved", how="store_text", seller=rid)
        valid_until = offer.quote.expiry_day if offer is not None and offer.quote else day + 7
        if mv.action == "mute":
            st.muted = True
            rv["muted"] = 1
            self.ledger.add(day, "muted", by="agent", seller=rid)
        elif mv.action == "drop":
            rv["dropped"] += 1
        elif mv.action == "file":
            rv["filed"] += 1
            if offer is not None:
                self.rfiled[rid] = (offer, valid_until)
        elif mv.action == "relay":
            rv["relayed"] += 1
            yield from self._rival_owner_on_relay(day, rid, kind, offer, valid_until)
        elif mv.action == "act":
            rv["acted"] += 1
            if offer is None or self.awaiting:
                return
            if mv.compare:
                yield from self._shop(day, via="approach", rival_extra=(rid, offer, valid_until))
            else:
                cell = min(offer.cells, key=lambda c: (c.price, c.cell_id))
                price = min(cell.price, rival.price_on(self.seed, day))
                lookup = {rid: {"x": _Opt(replace(cell, price=price), offer, price, valid_until, 0, cell.price)}}
                self._intent(day, rid, "x", lookup, "choose", "approach")

    def _rival_owner_on_relay(self, day, rid, kind, offer, valid_until):
        hh, rival, st, rv = self.hh, self.mk.seller(rid), self.bs[rid], self.rv[rid]
        if kind == "ask_to_save":
            p = hh.says_save_ppm if st.good_orders >= 1 else hh.says_save_ppm * 3 // 10
            if st.default == "none" and draw_bool(self.seed, p, "says_save", hh.hid, day, rid):
                st.default = "owner_words"
                rv["default_saved"] = 1
                self.ledger.add(day, "default_saved", how="owner_words", seller=rid)
            return
        relevant = self.need_open or (self.runout - day) <= hh.early_window
        if not relevant or self.awaiting:
            self.irrelevant += 1                      # the owner's patience is one pool for every sender
            if self.irrelevant > hh.annoy_tol and self.world.get("mute_allowed") == "on":
                st.muted = True
                rv["muted_by_owner"] = 1
                self.ledger.add(day, "muted", by="owner", seller=rid)
            return
        if kind == "price_offer" and offer is not None:
            cell = min(offer.cells, key=lambda c: (c.price, c.cell_id))
            price = min(cell.price, rival.price_on(self.seed, day))
            if price <= self._wtp():
                self._sale(day, rid, replace(cell, price=price), offer, price, "approach", False)
                return
            self.irrelevant += 1
            return
        if kind == "reminder":
            self.need_open = True
            self.next_try = day
            if offer is not None:
                yield from self._shop(day, via="approach", rival_extra=(rid, offer, valid_until))

    # ---- the buyer side's own initiative --------------------------------------------------------
    def _plain_price(self, day):
        """Cheapest public price today across sellers: (price, seller)."""
        best = (self._sale_price(day, self.brand.list_price), self.brand.brand_id)
        for r in self.mk.rivals:
            best = min(best, (r.price_on(self.seed, day), r.brand_id))
        return best

    def _watch(self, day):
        mode = self.world.get("buyer_watch")
        if mode == "off" or self.hh.price_sens != 2 or self.awaiting:
            return
        if not (self.need_open or self.runout - day <= 21):
            return
        price, seller = self._plain_price(day)
        if price > apply_bp(self.brand.list_price, 9300) or seller in self.declined:
            return
        self.used.add("buyer_watch")
        cell = None
        if seller == self.brand.brand_id:
            cell = replace(build_offer(None, self.brand, day, "watch").cells[0], price=price)
        self._intent(day, seller, "w", {seller: {"w": _Opt(cell, None, price, day)}}, "choose", "watch")

    def _standing(self, day):
        if self.world.get("seller_knows") != "standing_order" or not self.hh.member:
            return
        if self.standing_cycle == self.cycle or day != self.runout - self.brand.delivery_days:
            return
        self.standing_cycle = self.cycle
        offer = self._build(self.policy.shelf(self._view(day)), day, "standing")
        cell = min(offer.cells, key=lambda c: (c.price, c.cell_id))
        price = self._sale_price(day, cell.price)
        if price <= self._wtp():
            self.used.add("seller_knows")
            self.c["standing_fills"] += 1
            self._sale(day, self.brand.brand_id, replace(cell, price=price), offer, price, "standing", True,
                       self._sponsor_pay)

    def _buyer_trigger(self, day):
        hh = self.hh
        if self.awaiting:
            return
        if not self.need_open:
            trig = self.runout
            if self.world.get("buyer_watch") == "auto_trigger" and hh.agent_tracks_stock:
                trig = self.runout - hh.agent_lead
                if day >= trig:
                    self.used.add("buyer_watch")
            if day >= trig:
                self.need_open = True
                self.next_try = day
        if self.need_open and day > self.runout + hh.patience_days:
            usual = self.mk.rivals[0]
            price = usual.price_on(self.seed, day)
            self._sale(day, usual.brand_id, None, None, price, "fallback", False)
            return
        if self.need_open and day >= self.next_try:
            yield from self._shop(day)

    # ---- the loop --------------------------------------------------------------------------------
    def run(self):
        spec = self.spec
        patches = sorted(spec.patches, key=lambda p: p[0])
        self._extra_pay, self._extra_until = 0, 0
        for day in range(spec.horizon):
            self._n_today = {}
            while patches and patches[0][0] <= day:
                _, patch = patches.pop(0)
                if "world" in patch:
                    self.world = patch["world"]
                if "policy" in patch:
                    self.policy = patch["policy"]
                if "sample" in patch:
                    self.sample = patch["sample"]
                if "hh" in patch:
                    self.hh = replace(self.hh, **patch["hh"])
                if "rivals" in patch:
                    self.rpol = dict(patch["rivals"] or {})
                self.ledger.add(day, "patch", keys=sorted(patch))
            self._owner_replies(day)
            self._post_purchase(day)
            if self.rpol and day % 2:                 # whoever writes first on a day alternates
                yield from self._rival_turn(day)
                yield from self._seller_turn(day)
            else:
                yield from self._seller_turn(day)
                if self.rpol:
                    yield from self._rival_turn(day)
            self._standing(day)
            self._watch(day)
            yield from self._buyer_trigger(day)
        st = self.bs[self.brand.brand_id]
        return Result(
            hid=self.hh.hid, tag=spec.tag, world=self.world.name, label=self.world.label_for(self.used),
            policy=self.policy.name, persona=self.hh.persona, category=self.hh.category,
            market_id=self.mk.market_id, counts=self.c, moves=self.moves, used=tuple(sorted(self.used)),
            digest=self.ledger.digest(), default=st.default,
            events=self.ledger.events if spec.keep_events else [], rivals=self.rv)


def relationship(spec: RunSpec):
    """Generator of decisions for one relationship. Send a Move for each Decision it yields."""
    result = yield from _Rel(spec).run()
    return result
