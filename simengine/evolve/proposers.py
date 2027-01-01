"""Who proposes the next playbooks: seeded mutations, or a language model.

Both have the same interface: `propose(parents, count, generation)` returns a
list of `(playbook, note)`. The search validates every proposal, whoever made
it, and drops the ones that fail.

The model proposer follows the idea of FunSearch and AlphaEvolve (Romera-
Paredes and others, Nature 2024; Novikov and others 2025): a language model
writes candidate programs, an automatic evaluator scores them, and the best
ones are shown to the model again. Here the program is a playbook, and the
evaluator is the engine with its twins.
"""

from __future__ import annotations

import json

from ..llm.clients import Request
from ..llm.parse import extract_json, extract_json_array
from ..rng import draw_choice, draw_int
from .genome import ACTIONS, CONDITIONS, DOORS, LIMITS, MAX_CELLS, MAX_STEPS, TALKS, WORDINGS, crossover, mutate


class MutationProposer:
    """Free and repeatable: each child is a parent with one small change, or two parents crossed."""
    name = "seeded mutations"

    def __init__(self, seed: int = 1, cross_ppm: int = 200_000):
        self.seed, self.cross_ppm = seed, cross_ppm

    def propose(self, parents, count: int, generation: int) -> list:
        """`count` children of the given parents, each as (playbook data, note on what changed).

        Every draw is keyed by the seed, the generation and the child's index, so a search is repeatable.
        """
        out = []
        for j in range(count):
            key = ("evolve", generation, j)
            a = draw_choice(self.seed, parents, *key, "parent")
            if len(parents) > 1 and draw_int(self.seed, 0, 999_999, *key, "cross") < self.cross_ppm:
                b = draw_choice(self.seed, parents, *key, "other")
                child, note = crossover(a["playbook"], b["playbook"], self.seed, *key)
                child, extra = mutate(child, self.seed, *key, "after")
                note = f"{note}; {extra}"
            else:
                child, note = mutate(a["playbook"], self.seed, *key)
            out.append((child, note))
        return out


SCHEMA = f"""A playbook is a JSON object:
{{"talk": one of {list(TALKS)}, "wording": one of {list(WORDINGS)},
 "shelf": OFFER (optional; what an agent sees when it asks the store),
 "shelf_rules": [{{"when": CONDITIONS, "offer": OFFER}}] (optional),
 "steps": [{{"when": CONDITIONS, "do": ACTION}}] (at most {MAX_STEPS})}}
CONDITIONS is an object with any of: {sorted(CONDITIONS)}.
  "member": true or false. "tier": "gold" or "base". "once" and "once_per_cycle": a short tag.
  Whole-number limits: {json.dumps({k: list(v) for k, v in LIMITS.items()})}.
ACTION is {{"do": one of {list(ACTIONS)}, "door": one of {list(DOORS)}, "offer": OFFER}}.
  An approach must have a condition that limits how often it fires
  (once, once_per_cycle, every_days or days_to_runout_max).
OFFER is {{"kind": "price_offer" or "reminder", "member_only": true or false, "quote_days": whole number,
  "cells": [{{"id": "a", "discount_bp": n, "hold_days": n, "return_days": n, "protection_days": n}}]}}
  (at most {MAX_CELLS} cells). A cell states a discount off the list price, never a price.
  No pressure wording and no claims beyond the catalog."""

SYSTEM = ("You design a brand's playbook for reaching its own club members through their AI shopping agents. "
          "A simulator scores each playbook by the profit it adds per member over doing nothing, and takes "
          "points off when agents mute the brand. You are shown the best playbooks so far with their scores. "
          "Propose new playbooks that might score higher. Answer with a JSON array of playbook objects and "
          "nothing else.\n\n" + SCHEMA)


class ModelProposer:
    """Asks a language model for new playbooks. Whatever does not parse or validate is dropped and
    replaced by a seeded mutation, so a search never stalls on a bad answer.

    `client` is any client of `simengine.llm` (it needs `complete_many`). `cap_nano` is the spend, in
    billionths of a dollar, after which this proposer stops asking and falls back to mutations. One
    request is sent per generation, so the cap can be passed by at most one request. A cap needs a
    known price: a client that cannot price its model is refused, as on the decision path.
    """
    name = "language model"

    def __init__(self, client, *, cap_nano: int = 0, seed: int = 1, show: int = 4):
        price = getattr(client, "price", None)
        if cap_nano and callable(price) and price() is None:
            raise ValueError(f"no price is known for {client.model}: pass price_in and price_out to use a cap")
        self.client, self.cap_nano, self.show = client, cap_nano, show
        self.fallback = MutationProposer(seed)
        self.stats = {"asked": 0, "proposed": 0, "unusable_answers": 0, "cost_nano": 0, "from_fallback": 0}

    def _prompt(self, parents, count: int) -> str:
        best = sorted(parents, key=lambda p: -p["fitness"])[:self.show]
        lines = [f"Propose {count} new playbooks. The best so far:"]
        for p in best:
            lines.append(json.dumps({"score": round(p["fitness"] / 100, 2),
                                     "added_profit_per_member": round(p["gain"] / 100, 2),
                                     "approaches_per_member": round(p["approaches"], 2),
                                     "muted_per_100_members": round(100 * p["muted"], 1),
                                     "playbook": {k: v for k, v in p["playbook"].items() if k not in ("name", "note")}},
                                    sort_keys=True))
        return "\n".join(lines)

    def propose(self, parents, count: int, generation: int) -> list:
        """Ask the model once for `count` playbooks; fill what is missing or unusable with seeded mutations.

        Returns (playbook data, note) pairs. Nothing here is trusted: the search validates each before it runs.
        """
        out = []
        if not self.cap_nano or self.stats["cost_nano"] < self.cap_nano:
            self.stats["asked"] += 1
            req = Request(f"propose-{generation}", SYSTEM, self._prompt(parents, count), "propose")
            answer = self.client.complete_many([req])[0]
            self.stats["cost_nano"] += answer.cost_nano or 0
            raw = extract_json_array(answer.text)
            if raw is None:
                one = extract_json(answer.text)
                raw = one.get("playbooks", [one]) if isinstance(one, dict) else None
            if isinstance(raw, list):
                for item in raw[:count]:
                    if isinstance(item, dict):
                        out.append((item.get("playbook", item) if isinstance(item.get("playbook"), dict) else item,
                                    "proposed by the model"))
            else:
                self.stats["unusable_answers"] += 1
        self.stats["proposed"] += len(out)
        if len(out) < count:
            extra = self.fallback.propose(parents, count - len(out), generation)
            self.stats["from_fallback"] += len(extra)
            out += extra
        return out
