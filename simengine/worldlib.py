"""Named worlds. Today's worlds are files; a future world is a today file with dials moved.

`load_world("today_gemini")` reads a file. `load_world("future_direct_line")`
moves one dial from the base world. `load_world("today_gemini+quote=signed")`
moves any dial by hand. Every moved dial takes the label of its new position.
"""

from __future__ import annotations

import json
import os

from .kernel import World, DIALS

_DIR = os.path.join(os.path.dirname(__file__), "worlds")

# name -> (base world, dials moved). One idea per future world.
FUTURES = {
    "future_declared_need": ("today_gemini", {"seller_knows": "declared_need"}),
    "future_standing_order": ("today_gemini", {"seller_knows": "standing_order"}),
    "future_direct_line": ("today_gemini", {"door_direct_line": "on"}),
    "future_mandate": ("today_gemini", {"agent_may": "within_mandate"}),
    "future_signed_quote": ("today_gemini", {"quote": "signed"}),
    "future_sponsor_clearing": ("today_gemini", {"sponsor": "cleared_before_pick"}),
    "future_open_talk": ("today_gemini", {"door_ask": "open_talk", "talk_turns": 4,
                                          "seller_may_offer_in_talk": "on"}),
    "future_claim_check": ("today_gemini", {"claim_check": "on"}),
    "future_auto_trigger": ("today_gemini", {"buyer_watch": "auto_trigger", "agent_may": "within_mandate"}),
}


def today_worlds():
    return sorted(f[:-5] for f in os.listdir(_DIR) if f.endswith(".json"))


def _coerce(dial: str, text: str):
    return int(text) if not DIALS[dial].positions else text


def load_world(name: str) -> World:
    if os.path.isfile(name):
        return World.load(name)
    base, *moves = name.split("+")
    if base in FUTURES:
        root, changes = FUTURES[base]
        w = load_world(root).moved(**changes)
        w = World.from_dict({**w.to_dict(), "name": base})
    else:
        path = os.path.join(_DIR, base + ".json")
        if not os.path.isfile(path):
            raise KeyError(f"no world named {base!r}; today worlds: {today_worlds()}, futures: {sorted(FUTURES)}")
        w = World.load(path)
    for mv in moves:
        dial, _, value = mv.partition("=")
        w = w.move(dial, _coerce(dial, value))
    return w


def describe(w: World) -> str:
    lines = [f"world {w.name} (platform {w.platform}, checked {w.checked})", w.note, ""]
    for dial, value in w.vector():
        lines.append(f"  {dial:26} {str(value):22} {w.label(dial)}")
    return "\n".join(lines)
