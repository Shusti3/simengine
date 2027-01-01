"""The referee: rules, checks and the ledger, in plain code.

Nothing in this package calls a model, reads a clock, draws a random value or
touches a file (apart from `World.load`, which reads a world file once at the
start). Money is whole minor units. When a check fails, the brand's own list
price stands.
"""

from .dials import DIALS, EXISTS, DRAFT, NONE, weakest_label
from .world import World
from .offer import Terms, Cell, Quote, SponsorCredit, Offer, validate_offer
from .referee import (
    Bid, check_approach, needs_owner, clear_slot, clear_sponsor,
    quote_usable, sale_profit,
)
from .ledger import Ledger

__all__ = [
    "DIALS", "EXISTS", "DRAFT", "NONE", "weakest_label", "World",
    "Terms", "Cell", "Quote", "SponsorCredit", "Offer", "validate_offer",
    "Bid", "check_approach", "needs_owner", "clear_slot", "clear_sponsor",
    "quote_usable", "sale_profit", "Ledger",
]
