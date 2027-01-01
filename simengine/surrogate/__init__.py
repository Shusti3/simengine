"""A cheap student of an expensive agent. See `model.py` for the idea and its limits."""

from .clogit import CLogit
from .model import Surrogate, SurrogateBackend, Tape
from .features import gatekeep_alternatives, pick_alternatives, same_move, talk_alternatives

__all__ = ["CLogit", "Surrogate", "SurrogateBackend", "Tape", "pick_alternatives", "gatekeep_alternatives",
           "talk_alternatives", "same_move"]
