"""The dials: the rule vector of a world.

A mechanism is a setting of dials. Each dial has a short list of positions and
each position carries a label that says whether it can run in the real world:

- exists_today:   at least one live platform works this way today
- protocol_draft: written in a protocol draft or spec, not live
- does_not_exist: nobody can do this today

A world file fixes every dial. A future world is today's file with one dial
moved. A result is stored with the weakest label among the dials it used, so a
finding from a world that does not exist can never be read as a finding about
today.
"""

from __future__ import annotations

from dataclasses import dataclass

EXISTS = "exists_today"
DRAFT = "protocol_draft"
NONE = "does_not_exist"
_ORDER = {EXISTS: 0, DRAFT: 1, NONE: 2}


def weakest_label(labels) -> str:
    """The label furthest from today among the given labels."""
    worst = EXISTS
    for lab in labels:
        if lab not in _ORDER:
            raise ValueError(f"unknown label {lab!r}")
        if _ORDER[lab] > _ORDER[worst]:
            worst = lab
    return worst


@dataclass(frozen=True)
class Dial:
    name: str
    group: str
    positions: tuple  # allowed values; () means a whole number >= 0
    labels: tuple     # default label per position, same order
    doc: str

    def label_of(self, value) -> str:
        if not self.positions:
            return EXISTS
        return self.labels[self.positions.index(value)]

    def check(self, value) -> None:
        if not self.positions:
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"dial {self.name}: expected a whole number >= 0, got {value!r}")
        elif value not in self.positions:
            raise ValueError(f"dial {self.name}: {value!r} is not one of {self.positions}")


def _d(name, group, positions, labels, doc):
    return Dial(name, group, tuple(positions), tuple(labels), doc)


_ALL = [
    # --- who starts: the doors a seller may use -------------------------------------------
    _d("door_richer_answer", "who_starts", ["off", "on"], [EXISTS, EXISTS],
       "The store may answer a pull with more than the product: member price, bundle, related items."),
    _d("door_ask", "who_starts", ["off", "one_question", "open_talk"], [EXISTS, EXISTS, NONE],
       "The agent may ask the store. Today: one question per request, facts only. Open talk is bargaining."),
    _d("door_inbox", "who_starts", ["off", "on"], [EXISTS, EXISTS],
       "A brand's message to a consenting member lands in an inbox the agent reads."),
    _d("door_paid_slot", "who_starts", ["off", "on"], [EXISTS, EXISTS],
       "The platform sells a place in the agent's shortlist."),
    _d("door_direct_line", "who_starts", ["off", "on"], [EXISTS, NONE],
       "The seller's engine messages the agent itself on a consented channel."),
    # --- who starts: knowledge and permission ---------------------------------------------
    _d("seller_knows", "who_starts", ["nothing", "club_history", "declared_need", "standing_order"],
       [EXISTS, EXISTS, NONE, NONE],
       "What the seller knows about the member's need: nothing, own club history, the need the agent "
       "declared, or an order the agent left standing at the brand."),
    _d("agent_knows_club", "who_starts", ["nothing", "at_checkout", "before_pick"], [EXISTS, EXISTS, DRAFT],
       "When the agent learns the member's club terms: never, at checkout (after the pick), or before the pick."),
    _d("agent_may", "who_starts", ["report_only", "one_tap", "within_mandate"], [EXISTS, EXISTS, DRAFT],
       "What the agent may do without the owner: only report, buy after one tap, or buy inside a mandate."),
    _d("buyer_watch", "who_starts", ["off", "target_price", "auto_trigger"], [EXISTS, EXISTS, EXISTS],
       "The buyer side's own initiative: none, a price watch, or the agent wakes by itself before the "
       "product runs out."),
    # --- price of attention ----------------------------------------------------------------
    _d("attention_cap_30d", "attention", [], [], "Most approaches per member in 30 days (0 = no cap)."),
    _d("approach_fee", "attention", [], [], "Fee the seller pays per approach, minor units."),
    _d("mute_allowed", "attention", ["off", "on"], [EXISTS, EXISTS],
       "The owner or the agent can mute a brand."),
    _d("slot_rule", "attention", ["none", "fixed", "second_price", "second_price_quality"],
       [EXISTS, EXISTS, EXISTS, EXISTS], "How the paid slot is allocated."),
    _d("slot_reserve", "attention", [], [], "Lowest price of the paid slot, minor units."),
    _d("slot_fixed_price", "attention", [], [], "Price of the slot under the fixed rule, minor units."),
    _d("platform_fee_bp", "attention", [], [], "Platform's share of a sale it carried, basis points."),
    _d("slot_disclosure", "attention", ["on", "off"], [EXISTS, NONE],
       "Whether a paid slot is shown to the agent with a 'sponsored' label."),
    _d("claim_check", "attention", ["off", "on"], [EXISTS, NONE],
       "Whether claims attached to an offer are checked against the seller's catalog before the agent sees them."),
    # --- offer -------------------------------------------------------------------------------
    _d("sponsor", "offer", ["none", "card_linked", "cleared_before_pick"], [EXISTS, EXISTS, NONE],
       "A non-competing brand funds part of the offer: not at all, as a card-linked credit, or cleared "
       "before the agent picks."),
    _d("quote", "offer", ["none", "code", "signed"], [EXISTS, EXISTS, DRAFT],
       "How a held price or firm quote binds: not available, the seller's own single-use code, or a signed object."),
    _d("payload_by_agent", "offer", ["off", "on"], [EXISTS, EXISTS],
       "The store may pack the same facts differently for each agent. Never a different price."),
    # --- talk --------------------------------------------------------------------------------
    _d("talk_turns", "talk", [], [], "Most questions the agent may ask before it picks."),
    _d("seller_may_offer_in_talk", "talk", ["off", "on"], [EXISTS, NONE],
       "Whether the store may improve its offer inside a talk."),
    _d("rules_told", "talk", ["silent", "stated"], [EXISTS, EXISTS],
       "Whether the agent is told the rules of the offer (for example that a menu is final)."),
]

DIALS = {d.name: d for d in _ALL}

DEFAULTS = {
    "door_richer_answer": "on", "door_ask": "one_question", "door_inbox": "off", "door_paid_slot": "off",
    "door_direct_line": "off", "seller_knows": "nothing", "agent_knows_club": "nothing",
    "agent_may": "report_only", "buyer_watch": "off", "attention_cap_30d": 0, "approach_fee": 0,
    "mute_allowed": "on", "slot_rule": "none", "slot_reserve": 0, "slot_fixed_price": 0,
    "platform_fee_bp": 0, "slot_disclosure": "on", "claim_check": "off", "sponsor": "none",
    "quote": "none", "payload_by_agent": "on", "talk_turns": 1, "seller_may_offer_in_talk": "off",
    "rules_told": "stated",
}
