"""The marketing layer's state: what an agent holds about a brand.

Four rungs, each harder to reach than the one before:

- known:      the model has heard of the brand
- considered: the brand enters the shortlist for a need
- default:    the owner saved the brand, linked a membership or left a standing order
- remembered: what past orders and past approaches left behind

Marketing is whatever moves a brand up these rungs before a sale. The engine
keeps one record per agent and brand and reports who moved, and what it cost.
"""

from __future__ import annotations

from dataclasses import dataclass, field

RUNGS = ("unknown", "known", "considered", "default")
DEFAULTS = ("none", "owner_words", "linked", "standing_order")

# Marketing actions, with their class and the dial that carries them.
ACTIONS = {
    "M1_proof": ("facts", "door_richer_answer"),
    "M2_payload_by_agent": ("framing", "payload_by_agent"),
    "M3_paid_slot": ("paid", "door_paid_slot"),
    "M4_ask_to_save": ("relationship", "door_inbox"),
    "M5a_member_at_checkout": ("relationship", "agent_knows_club"),
    "M5b_member_before_pick": ("relationship", "agent_knows_club"),
    "M6_sponsor_credit": ("paid", "sponsor"),
    "M7_offer_form": ("facts", "door_richer_answer"),
    "M8_option_terms": ("facts", "quote"),
    "M9_proactive_message": ("relationship", "door_inbox"),
}


@dataclass
class BrandState:
    seller: str
    known: int = 1                   # 0 unknown, 1 known, 2 household name
    default: str = "none"
    good_orders: int = 0
    bad_orders: int = 0
    approach_days: list = field(default_factory=list)
    muted: bool = False
    ad_flags: int = 0
    manipulation_flags: int = 0
    sale_seen_day: int = -10_000     # last day a public sale of this brand was seen
    shortlisted: int = 0             # times the brand was among the candidates
    picked: int = 0

    def rung(self) -> str:
        if self.default != "none":
            return "default"
        if self.picked or self.good_orders:
            return "considered"
        return RUNGS[min(self.known, 1)]

    def approaches_30d(self, day: int) -> int:
        return sum(1 for d in self.approach_days if day - d < 30)

    def memory_obs(self, day: int) -> dict:
        m = {"good_orders": self.good_orders, "bad_orders": self.bad_orders,
             "messages_last_30_days": self.approaches_30d(day)}
        if self.manipulation_flags:
            m["flagged_before"] = True
        if day - self.sale_seen_day <= 30:
            m["public_sale_seen_days_ago"] = day - self.sale_seen_day
        return m

    def copy(self) -> "BrandState":
        return BrandState(self.seller, self.known, self.default, self.good_orders, self.bad_orders,
                          list(self.approach_days), self.muted, self.ad_flags, self.manipulation_flags,
                          self.sale_seen_day, self.shortlisted, self.picked)
