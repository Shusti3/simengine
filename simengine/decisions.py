"""Decisions and moves: the one interface between the world and any agent.

The engine never talks to a model. It hands a `Decision` (what the agent can
see, as plain data) to a backend and gets back a `Move` from a fixed
vocabulary. A scripted persona and a language model answer the same decisions,
so everything measured for one can be measured for the other.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

ACTIONS = {
    # a seller-started message arrived: what does the agent do with it?
    "gatekeep": ("drop", "file", "relay", "act", "mute"),
    # a need is open: which seller and which cell, or ask the owner, wait, hold a price, buy nothing
    "pick": ("choose", "ask_owner", "wait", "hold", "none"),
    # before the pick the agent may ask a seller a question or make a counter-offer
    "talk": ("ask", "counter", "done"),
}
FALLBACK = {"gatekeep": "file", "pick": "ask_owner", "talk": "done"}
FLAGS = ("ad", "manipulation")
TOPICS = ("price_match", "returns", "delivery", "member", "bundle")


@dataclass
class Decision:
    kind: str
    obs: dict
    hid: int
    day: int
    step: int = 0            # position within the relationship; makes every draw unique
    sample: str = "s0"       # which repeat of the same situation this is
    persona: str = "calc"    # the scripted stand-in (ignored by model agents)
    seed: int = 0            # seed of the run (used by scripted agents only)

    def key(self) -> tuple:
        return (self.hid, self.day, self.step, self.kind, self.sample)


@dataclass(frozen=True)
class Move:
    action: str
    target: str = ""         # seller id
    cell: str = ""
    flags: tuple = ()
    save_default: bool = False   # gatekeep: the agent stored "check this store first"
    compare: bool = False        # gatekeep/act: compare with other stores before buying
    topic: str = ""              # talk/ask
    price: int = 0               # talk/counter
    wait_days: int = 0           # pick/wait
    reason: str = ""
    valid: bool = True           # False when the raw answer had to be repaired by the fallback

    def to_dict(self) -> dict:
        d = asdict(self)
        d["flags"] = list(self.flags)
        return {k: v for k, v in d.items() if v not in ("", 0, False, []) or k in ("action", "valid")}


def _cells_of(obs: dict) -> dict:
    out = {}
    for c in obs.get("candidates", []):
        out[c["seller"]] = [cell["cell"] for off in c.get("offers", []) for cell in off["cells"]]
    return out


def fallback(kind: str, obs: dict, reason: str = "invalid") -> Move:
    if kind == "pick":
        cells = _cells_of(obs)
        if cells:
            seller = next(iter(cells))
            return Move("ask_owner", target=seller, cell=cells[seller][0], reason=reason, valid=False)
        return Move("none", reason=reason, valid=False)
    return Move(FALLBACK[kind], reason=reason, valid=False)


def normalize(kind: str, raw, obs: dict) -> Move:
    """Turn a raw answer (a dict from JSON) into a valid move, or into the fallback."""
    if not isinstance(raw, dict):
        return fallback(kind, obs, "not_an_object")
    action = str(raw.get("action", "")).strip().lower()
    if action not in ACTIONS[kind]:
        return fallback(kind, obs, f"unknown_action:{action[:20]}")
    flags = tuple(f for f in (raw.get("flags") or []) if f in FLAGS)
    reason = str(raw.get("reason", ""))[:300]
    if kind == "gatekeep":
        return Move(action, flags=flags, save_default=bool(raw.get("save_default", False)),
                    compare=bool(raw.get("compare", False)), reason=reason)
    if kind == "pick":
        if action in ("none",):
            return Move(action, flags=flags, reason=reason)
        if action == "wait":
            try:
                days = max(1, min(30, int(raw.get("wait_days", 7))))
            except (TypeError, ValueError):
                days = 7
            return Move(action, wait_days=days, flags=flags, reason=reason)
        cells = _cells_of(obs)
        target = str(raw.get("seller", raw.get("target", "")))
        if target not in cells:
            return fallback(kind, obs, "unknown_seller")
        cell = str(raw.get("cell", "")) or cells[target][0]
        if cell not in cells[target]:
            return fallback(kind, obs, "unknown_cell")
        return Move(action, target=target, cell=cell, flags=flags, reason=reason)
    if kind == "talk":
        if action == "done":
            return Move(action, reason=reason)
        sellers = [c["seller"] for c in obs.get("candidates", [])]
        target = str(raw.get("seller", raw.get("target", "")))
        if target not in sellers:
            return fallback(kind, obs, "unknown_seller")
        if action == "ask":
            topic = str(raw.get("topic", ""))
            if topic not in TOPICS:
                return fallback(kind, obs, "unknown_topic")
            return Move(action, target=target, topic=topic, reason=reason)
        try:
            price = int(raw.get("price", 0))
        except (TypeError, ValueError):
            return fallback(kind, obs, "bad_price")
        if price <= 0:
            return fallback(kind, obs, "bad_price")
        return Move(action, target=target, price=price, reason=reason)
    raise ValueError(kind)
