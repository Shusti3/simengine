"""Writes docs/REFERENCE.md from the code, so the reference cannot drift from what runs.

`python -m simengine docs` rewrites the file. A test fails when the file in the
repository differs from what this module produces.
"""

from __future__ import annotations

import json
import os

from .kernel import DIALS
from .worldlib import FUTURES, load_world, today_worlds

_HERE = os.path.dirname(__file__)

_LABEL = {"exists_today": "exists today", "protocol_draft": "protocol draft", "does_not_exist": "does not exist"}
_GROUPS = (("who_starts", "Who starts: doors, knowledge and permission"),
           ("attention", "The price of attention"),
           ("offer", "The offer"),
           ("talk", "The talk"))


def _cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _table(head, rows) -> list:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(_cell(c) for c in r) + " |" for r in rows]
    return out


def _dials() -> list:
    out = ["## The dials (the rule vector)", "",
           f"A world fixes all {len(DIALS)} dials. Each position carries a label that says whether a live "
           "platform works this way today. A result carries the weakest label among the dials it used.", ""]
    for group, title in _GROUPS:
        rows = []
        for d in DIALS.values():
            if d.group != group:
                continue
            if d.positions:
                pos = "; ".join(f"`{p}` ({_LABEL[lab]})" for p, lab in zip(d.positions, d.labels))
            else:
                pos = "a whole number, 0 or more"
            rows.append((f"`{d.name}`", pos, d.doc))
        out += [f"### {title}", ""] + _table(("Dial", "Positions and labels", "What it sets"), rows) + [""]
    return out


def _worlds() -> list:
    names = today_worlds()
    worlds = [load_world(n) for n in names]
    out = ["## Today's worlds", "",
           "One file per platform, in `simengine/worlds/`. The notes say where each setting comes from.", ""]
    for w in worlds:
        out += [f"- **`{w.name}`** (checked {w.checked}): {w.note}"]
    out += ["", "Every dial in every world of today:", ""]
    rows = [[f"`{d}`"] + [f"`{w.get(d)}`" for w in worlds] for d in DIALS]
    out += _table(["Dial"] + [f"`{n}`" for n in names], rows) + [""]
    out += ["## Future worlds", "",
            "A future world is a world of today with dials moved, so the difference between the two is the "
            "effect of that one rule. Any dial can also be moved by hand: "
            "`today_gemini+agent_may=within_mandate+approach_fee=20`.", ""]
    rows = []
    for name, (base, changes) in FUTURES.items():
        w = load_world(name)
        moved = "; ".join(f"`{d}` = `{v}` ({_LABEL[w.label(d)]})" for d, v in changes.items())
        rows.append((f"`{name}`", f"`{base}`", moved, _LABEL[w.label_for(changes)]))
    out += _table(("World", "Starts from", "Dials moved", "Weakest label"), rows) + [""]
    return out


def _playbooks() -> list:
    out = ["## Playbooks", "",
           "A playbook is the seller's policy over time, as a file in `simengine/playbooks/`: what to put on "
           "the shelf, and steps of the form `when` (conditions on what the seller knows) and `do` "
           "(approach, remind, ask to be saved, stay silent). Price and perks are always decided by code "
           "inside the brand's limits.", ""]
    folder = os.path.join(_HERE, "playbooks")
    for f in sorted(os.listdir(folder)):
        if f.endswith(".json"):
            with open(os.path.join(folder, f), encoding="utf-8") as fh:
                d = json.load(fh)
            out.append(f"- **`{d['name']}`**: {d.get('note', '')}")
    return out + [""]


def _experiments() -> list:
    from .experiments import GROUPS, REGISTRY
    out = ["## Experiments", "",
           f"{len(REGISTRY)} experiments. Run one with `python -m simengine run <key>` (a prefix such as "
           "`E1` is enough), or all of them with `run all`.", ""]
    for group in GROUPS:
        rows = [(f"`{k}`", e["title"], e["question"]) for k, e in sorted(REGISTRY.items()) if e["group"] == group]
        out += [f"### {group.capitalize()}", ""] + _table(("Key", "Title", "The question it answers"), rows) + [""]
    return out


def reference() -> str:
    lines = ["# Reference", "",
             "This file is written by `python -m simengine docs` from the code. Do not edit it by hand: "
             "change the code and run the command again. A test fails when the two differ.", ""]
    lines += _dials() + _worlds() + _playbooks() + _experiments()
    return "\n".join(lines).rstrip() + "\n"


def write(path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(reference())
    return path
