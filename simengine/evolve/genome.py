"""A playbook as a genome: check it, change it a little, cross two.

A playbook is plain data (see `simengine/playbooks/*.json` and
`simengine.actors.seller.Playbook`). Here it is treated as something a search
can edit. Every edit is one small, named change, drawn with a seeded draw, so
a search is repeatable and each child can say what was changed in it.

`validate` is the fence: a playbook that does not pass it is never run,
whoever proposed it. That matters most for proposals written by a language
model.
"""

from __future__ import annotations

import copy
import json

from ..rng import draw_choice, draw_int

DOORS = ("inbox", "direct_line")
WORDINGS = ("plain", "warm", "urgent", "factual")
TALKS = ("facts_only", "match", "split")
CONDITIONS = {"always", "days_to_runout_max", "days_to_runout_min", "no_estimate", "cycle_min", "cycle_max",
              "good_orders_min", "member", "tier", "every_days", "once", "once_per_cycle"}
ACTIONS = ("approach", "ask_to_save", "bid", "payload")
LIMITS = {"discount_bp": (0, 2500), "hold_days": (0, 14), "return_days": (0, 90), "protection_days": (0, 30),
          "quote_days": (0, 14), "every_days": (2, 60), "days_to_runout_max": (0, 30),
          "days_to_runout_min": (0, 30), "good_orders_min": (0, 5), "amount": (0, 500)}
MAX_STEPS, MAX_CELLS = 6, 4


def _in(name: str, value, errors: list, where: str) -> None:
    lo, hi = LIMITS[name]
    if not isinstance(value, int) or isinstance(value, bool) or not lo <= value <= hi:
        errors.append(f"{where}: {name} must be a whole number from {lo} to {hi}")


def _check_offer(offer, errors: list, where: str) -> None:
    if not isinstance(offer, dict):
        errors.append(f"{where}: an offer must be an object")
        return
    cells = offer.get("cells", [])
    if not isinstance(cells, list) or len(cells) > MAX_CELLS:
        errors.append(f"{where}: at most {MAX_CELLS} cells")
        return
    for c in cells:
        if not isinstance(c, dict):
            errors.append(f"{where}: a cell must be an object")
            continue
        if "price" in c:
            errors.append(f"{where}: a cell states a discount off the list price, never a price")
        for name in ("discount_bp", "hold_days", "return_days", "protection_days"):
            if name in c:
                _in(name, c[name], errors, where)
    if offer.get("quote_days") is not None:
        _in("quote_days", offer["quote_days"], errors, where)
    if offer.get("pressure"):
        errors.append(f"{where}: pressure wording is not allowed in a searched playbook")
    if offer.get("claims"):
        errors.append(f"{where}: claims beyond the catalog are not allowed in a searched playbook")


def validate(data) -> list:
    """Every reason this playbook may not be run. An empty list means it may."""
    errors = []
    if not isinstance(data, dict):
        return ["a playbook must be an object"]
    if data.get("talk", "facts_only") not in TALKS:
        errors.append(f"talk must be one of {TALKS}")
    if data.get("wording", "plain") not in WORDINGS:
        errors.append(f"wording must be one of {WORDINGS}")
    if data.get("shelf") is not None:
        _check_offer(data["shelf"], errors, "shelf")
    for i, rule in enumerate(data.get("shelf_rules", []) or []):
        if not isinstance(rule, dict) or "offer" not in rule:
            errors.append(f"shelf rule {i}: needs 'when' and 'offer'")
            continue
        _check_when(rule.get("when", {}), errors, f"shelf rule {i}")
        _check_offer(rule["offer"], errors, f"shelf rule {i}")
    steps = data.get("steps", [])
    if not isinstance(steps, list) or len(steps) > MAX_STEPS:
        return errors + [f"at most {MAX_STEPS} steps"]
    for i, step in enumerate(steps):
        where = f"step {i}"
        if not isinstance(step, dict) or not isinstance(step.get("when"), dict) or not isinstance(step.get("do"), dict):
            errors.append(f"{where}: needs 'when' and 'do' objects")
            continue
        _check_when(step["when"], errors, where)
        do = step["do"]
        if do.get("do") not in ACTIONS:
            errors.append(f"{where}: do must be one of {ACTIONS}")
            continue
        if do["do"] in ("approach", "ask_to_save"):
            if do.get("door", "inbox") not in DOORS:
                errors.append(f"{where}: door must be one of {DOORS}")
            if do.get("wording", "plain") not in WORDINGS:
                errors.append(f"{where}: wording must be one of {WORDINGS}")
            if do["do"] == "approach" and do.get("offer") is not None:
                _check_offer(do["offer"], errors, where)
            if not ({"once", "once_per_cycle", "every_days", "days_to_runout_max"} & set(step["when"])):
                errors.append(f"{where}: an approach needs a condition that limits how often it fires")
        if do["do"] == "bid":
            _in("amount", do.get("amount", 0), errors, where)
    return errors


def _check_when(when, errors: list, where: str) -> None:
    if not isinstance(when, dict):
        errors.append(f"{where}: 'when' must be an object")
        return
    for key, value in when.items():
        if key not in CONDITIONS:
            errors.append(f"{where}: condition {key!r} is not known")
        elif key in LIMITS:
            _in(key, value, errors, where)
        elif key == "tier" and value not in ("gold", "base"):
            errors.append(f"{where}: tier must be gold or base")


def canonical(data: dict) -> str:
    """The playbook as text, without its name and note: two playbooks that act alike compare equal."""
    return json.dumps({k: v for k, v in data.items() if k not in ("name", "note")}, sort_keys=True)


# ---- templates a mutation may add ---------------------------------------------------------------------
def _reminder(lead: int, discount: int, tag: str) -> dict:
    return {"when": {"member": True, "days_to_runout_max": lead, "days_to_runout_min": 0, "once_per_cycle": tag},
            "do": {"do": "approach", "door": "inbox",
                   "offer": {"kind": "price_offer", "member_only": True, "cells": [{"id": "a", "discount_bp": discount}]}}}


def _templates(seed, key) -> list:
    return [
        _reminder(draw_int(seed, 2, 9, *key, "lead"), draw_int(seed, 0, 8, *key, "disc") * 100, "remind"),
        {"when": {"member": True, "good_orders_min": 1, "once": "ask_to_save"},
         "do": {"do": "ask_to_save", "via": "owner_words", "door": "inbox"}},
        {"when": {"member": True, "every_days": draw_choice(seed, (7, 14, 21, 30), *key, "every")},
         "do": {"do": "approach", "door": "inbox",
                "offer": {"kind": "price_offer", "cells": [{"id": "a", "discount_bp": 300}]}}},
        {"when": {"member": True, "tier": "gold", "days_to_runout_max": 8, "days_to_runout_min": 3,
                  "once_per_cycle": "gold_early"},
         "do": {"do": "approach", "door": "inbox",
                "offer": {"kind": "price_offer", "member_only": True, "quote_days": 5,
                          "cells": [{"id": "a", "discount_bp": 200, "return_days": 60}]}}},
        {"when": {"member": True, "no_estimate": True, "every_days": 30},
         "do": {"do": "approach", "door": "inbox", "offer": {"kind": "reminder"}}},
    ]


def _offers(data: dict) -> list:
    """Every offer object in a playbook that has cells, with a label for the change log."""
    out = []
    if isinstance(data.get("shelf"), dict) and data["shelf"].get("cells"):
        out.append(("the shelf", data["shelf"]))
    for i, r in enumerate(data.get("shelf_rules", []) or []):
        if r.get("offer", {}).get("cells"):
            out.append((f"shelf rule {i}", r["offer"]))
    for i, s in enumerate(data.get("steps", [])):
        offer = s["do"].get("offer")
        if isinstance(offer, dict) and offer.get("cells"):
            out.append((f"step {i}", offer))
    return out


def _clip(name: str, v: int) -> int:
    lo, hi = LIMITS[name]
    return max(lo, min(hi, v))


def mutate(data: dict, seed: int, *key):
    """One small change. Returns (new playbook, a sentence saying what changed)."""
    d = copy.deepcopy(data)
    d.setdefault("steps", [])
    offers = _offers(d)
    steps = d["steps"]
    timed = [i for i, s in enumerate(steps) if "days_to_runout_max" in s["when"]]
    ops = ["add_step", "member_price", "wording", "talk"]
    if offers:
        ops += ["discount", "discount", "term", "quote"]
    if timed:
        ops += ["lead", "lead"]
    if steps:
        ops += ["door", "condition"]
    if len(steps) > 1:
        ops.append("drop_step")
    op = draw_choice(seed, ops, *key, "op")
    if op == "discount":
        where, offer = draw_choice(seed, offers, *key, "offer")
        cell = draw_choice(seed, offer["cells"], *key, "cell")
        old = cell.get("discount_bp", 0)
        cell["discount_bp"] = _clip("discount_bp", old + draw_choice(seed, (-300, -200, -100, 100, 200, 300), *key, "by"))
        return d, f"{where}: discount {old} -> {cell['discount_bp']} basis points"
    if op == "term":
        where, offer = draw_choice(seed, offers, *key, "offer")
        cell = draw_choice(seed, offer["cells"], *key, "cell")
        name, values = draw_choice(seed, (("hold_days", (0, 3, 5, 7)), ("return_days", (14, 30, 60)),
                                          ("protection_days", (0, 14))), *key, "term")
        cell[name] = draw_choice(seed, values, *key, "value")
        return d, f"{where}: {name} = {cell[name]}"
    if op == "quote":
        where, offer = draw_choice(seed, offers, *key, "offer")
        offer["quote_days"] = draw_choice(seed, (None, 3, 5), *key, "quote")
        if offer["quote_days"] is None:
            del offer["quote_days"]
        return d, f"{where}: firm quote for {offer.get('quote_days', 'no')} days"
    if op == "lead":
        i = draw_choice(seed, timed, *key, "step")
        when = steps[i]["when"]
        old = when["days_to_runout_max"]
        when["days_to_runout_max"] = max(when.get("days_to_runout_min", 0),
                                         _clip("days_to_runout_max", old + draw_choice(seed, (-3, -2, -1, 1, 2, 3), *key, "by")))
        return d, f"step {i}: approach from {when['days_to_runout_max']} days before run-out (was {old})"
    if op == "door":
        i = draw_int(seed, 0, len(steps) - 1, *key, "step")
        if steps[i]["do"].get("do") in ("approach", "ask_to_save"):
            steps[i]["do"]["door"] = draw_choice(seed, DOORS, *key, "door")
            return d, f"step {i}: door = {steps[i]['do']['door']}"
        return d, "no change"
    if op == "condition":
        i = draw_int(seed, 0, len(steps) - 1, *key, "step")
        when = steps[i]["when"]
        which = draw_choice(seed, ("tier", "good_orders"), *key, "which")
        if which == "tier":
            if "tier" in when:
                del when["tier"]
                return d, f"step {i}: for every tier"
            when["tier"] = "gold"
            return d, f"step {i}: gold tier only"
        when["good_orders_min"] = draw_choice(seed, (0, 1, 2), *key, "orders")
        if when["good_orders_min"] == 0:
            del when["good_orders_min"]
        return d, f"step {i}: after at least {when.get('good_orders_min', 0)} good orders"
    if op == "drop_step":
        i = draw_int(seed, 0, len(steps) - 1, *key, "step")
        del steps[i]
        return d, f"step {i} removed"
    if op == "add_step":
        if len(steps) >= MAX_STEPS:
            return d, "no change"
        new = draw_choice(seed, _templates(seed, key), *key, "template")
        for name in ("once_per_cycle", "once"):
            tags = {s["when"][name] for s in steps if name in s["when"]}
            if new["when"].get(name) in tags:                 # two steps must not share one "already done" tag
                new["when"][name] = f"{new['when'][name]}{len(steps)}"
        steps.append(new)
        return d, f"step added: {new['do']['do']}"
    if op == "member_price":
        bp = draw_choice(seed, (0, 100, 200, 300, 500, 700), *key, "member")
        d["shelf_rules"] = [r for r in d.get("shelf_rules", []) or [] if not r.get("when", {}).get("member")]
        if bp:
            d["shelf_rules"].append({"when": {"member": True},
                                     "offer": {"member_only": True, "cells": [{"id": "a", "discount_bp": bp}]}})
        return d, f"member price on the shelf: {bp} basis points off"
    if op == "wording":
        d["wording"] = draw_choice(seed, WORDINGS, *key, "wording")
        return d, f"wording = {d['wording']}"
    d["talk"] = draw_choice(seed, TALKS, *key, "talk")
    return d, f"when asked to improve: {d['talk']}"


def crossover(a: dict, b: dict, seed: int, *key):
    """The shelf of one parent with the steps of both: the first steps of `a`, the last steps of `b`."""
    d = copy.deepcopy(a)
    sa, sb = a.get("steps", []), b.get("steps", [])
    cut_a = draw_int(seed, 0, len(sa), *key, "cut_a")
    cut_b = draw_int(seed, 0, len(sb), *key, "cut_b")
    steps = copy.deepcopy(sa[:cut_a] + sb[cut_b:])[:MAX_STEPS]
    seen = set()
    for i, s in enumerate(steps):
        for name in ("once_per_cycle", "once"):
            tag = s["when"].get(name)
            if tag is not None:
                if (name, tag) in seen:
                    s["when"][name] = f"{tag}x{i}"
                seen.add((name, s["when"][name]))
    d["steps"] = steps
    if draw_int(seed, 0, 1, *key, "shelf"):
        for k in ("shelf", "shelf_rules"):
            if k in b:
                d[k] = copy.deepcopy(b[k])
            else:
                d.pop(k, None)
    return d, "crossed with another playbook"


SEED_PLAYBOOK = {"name": "seed", "talk": "facts_only", "wording": "plain",
                 "steps": [_reminder(5, 500, "remind")]}
