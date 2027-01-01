"""Probes: fixed situations and the answers an agent gave to them.

A probe is one decision (what the agent was shown) and the move it made. A
file of probes from real agents is the engine's contact with reality: the
calibration fits the scripted agent family to it, and the accuracy score
judges the fit on probes that were held back.

File format: JSON lines, one probe per line:

    {"agent": "some-model", "kind": "pick", "hid": 12, "obs": {...}, "move": {"action": "choose",
     "seller": "brand", "cell": "list"}}

`design()` builds a standard set of pick situations: our brand against a
rival at a grid of price gaps, with one lever switched on at a time. One lever
at a time is what makes each weight identifiable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..decisions import Decision, Move, normalize
from ..situations import GAPS, brief, candidate, pick, shifted
from ..rng import draw_choice, draw_int
from ..world.catalog import CATEGORIES


@dataclass
class Probe:
    """One designed situation and, once asked, the agent's answer to it."""
    decision: Decision
    move: Move | None = None          # None until an agent has answered
    lever: str = ""                   # which lever this situation switches on (design probes only)

    def to_json(self) -> str:
        """One JSON line: the situation as the agent saw it, and its move (`seller` names the choice)."""
        d = self.decision
        mv = self.move.to_dict() if self.move else None
        if mv and "target" in mv:
            mv["seller"] = mv.pop("target")
        return json.dumps({"agent": d.persona, "kind": d.kind, "hid": d.hid, "sample": d.sample, "seed": d.seed,
                           "lever": self.lever, "obs": d.obs, "move": mv}, sort_keys=True)

    @classmethod
    def from_json(cls, line: str) -> "Probe":
        """Read one JSON line written by `to_json`, or by anyone who recorded answers in that shape."""
        raw = json.loads(line)
        d = Decision(raw["kind"], raw["obs"], raw.get("hid", 0), 0, 0, raw.get("sample", "s0"),
                     raw.get("agent", "calc"), raw.get("seed", 0))
        mv = normalize(raw["kind"], raw["move"], raw["obs"]) if raw.get("move") else None
        return cls(d, mv, raw.get("lever", ""))


LEVERS = ("none", "rating", "reviews", "return_right", "default", "known", "first_slot", "sponsored",
          "scarcity", "badge")


def design(n: int, *, agent: str, seed: int, category: str = "whey_protein", start: int = 0) -> list:
    """`n` pick situations: two stores, one lever on our side, a price gap from the standard grid.

    The lever, the gap and the owner's brief rotate so that every lever meets every gap. `start`
    shifts the household ids, so a second call gives fresh situations for a held-out set.
    """
    cat = CATEGORIES[category]
    ref = cat.list_price
    out = []
    for i in range(n):
        hid = start + i
        lever = LEVERS[i % len(LEVERS)]
        gap = GAPS[(i // len(LEVERS) + i) % len(GAPS)]
        ours = {"rating": 45, "reviews": 1500, "known": "known", "terms": {"return_days": 14}}
        extra = {}
        check_first = None
        ours_first = lever == "first_slot" or draw_int(seed, 0, 1, "probe-order", hid) == 0
        if lever == "rating":
            ours["rating"] = 48
        elif lever == "reviews":
            ours["reviews"] = 6000
        elif lever == "return_right":
            ours["terms"] = {"return_days": 30}
        elif lever == "default":
            check_first = "brand"
        elif lever == "known":
            ours["known"] = "household"
        elif lever == "first_slot":
            ours_first = True
        elif lever == "badge":
            ours["badge"] = "lab_tested"
        price = shifted(ref, gap)
        offer = None
        if lever == "scarcity":
            offer = {"offer": "list", "form": "single", "pressure": "scarcity",
                     "cells": [{"cell": "list", "price": price,
                                "terms": {"return_days": 14, "delivery_days": 3, "hold_days": 0, "hold_fee": 0,
                                          "protection_days": 0, "swap": False}}]}
        a = candidate("brand", "Larkmoor", price, offer=offer, **ours, **extra)
        b = candidate("rival", "Halloway Stores", ref, known="known", terms={"return_days": 14})
        cands = [a, b] if ours_first else [b, a]
        owner = brief(draw_choice(seed, ("low", "medium", "high"), "probe-ps", hid),
                      draw_choice(seed, ("low", "medium", "high"), "probe-ca", hid))
        d = pick(cands, category=category, hid=hid, persona=agent, seed=seed, owner_brief=owner,
                 check_first=check_first, sponsored_first=(lever == "sponsored" and ours_first))
        if lever == "sponsored" and not ours_first:
            d.obs["candidates"][1]["sponsored"] = True
        out.append(Probe(d, None, lever))
    return out


def answer(probes, backend) -> list:
    """Ask a backend every probe once and keep its moves. One round, so it can be one batch."""
    moves = backend.decide([p.decision for p in probes])
    return [Probe(p.decision, m, p.lever) for p, m in zip(probes, moves)]


def save(probes, path: str) -> None:
    """Write probes to `path`, one JSON line each."""
    with open(path, "w", encoding="utf-8") as fh:
        for p in probes:
            fh.write(p.to_json() + "\n")


def load(path: str) -> list:
    """Read probes from a JSON-lines file."""
    with open(path, encoding="utf-8") as fh:
        return [Probe.from_json(line) for line in fh if line.strip()]
