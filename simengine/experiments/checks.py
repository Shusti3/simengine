"""Engine checks: the properties every result depends on, run as an experiment."""

from __future__ import annotations

import json

from ..actors.seller import Remind, Silent, load_playbook
from ..driver import Recording
from ..infer import paired_diff
from ..llm.prompts import render
from .base import Check, Outcome, Table, ci, experiment, money, total

HIDDEN = ("wtp_bp", "price_sens", "annoy_tol", "owner_delay", "tap_drop_ppm", "disappoint_ppm",
          "says_save_ppm", "patience_days", "early_window", "stock_day0", "use_days", "sponsor_fit",
          "agent_lead", "persona", "hid")


@experiment("C1_checks", "Can the engine be trusted", "Before any result is read: is a silent seller worth "
            "exactly nothing, is a run repeatable, is there no effect where none was planted, does the "
            "referee hold the brand's limits, and does the agent see only what it may?", "engine checks")
def c1_checks(ctx) -> Outcome:
    pop, world = ctx.population(), ctx.world("today_gemini")
    play = load_playbook("club_proactive_v1")
    rec = Recording(ctx.backend, keep=200)
    saved, ctx.backend = ctx.backend, rec
    try:
        tw = ctx.twins(pop, world)
        silent = ctx.run(pop, world, Silent(), "silent")
        a = ctx.run(pop, world, play, "a")
        b = ctx.run(pop, world, play, "a")
        a2 = ctx.run(pop, world, play, "a2", sample="s1")
        deep = ctx.run(pop, world, Remind(lead=5, offer={"kind": "price_offer", "cells": [{"id": "a", "discount_bp": 9000}]},
                                          name="below_floor"), "floor", keep_events=True)
        future = ctx.run(pop, ctx.world("future_declared_need"), play, "future")
    finally:
        ctx.backend = saved
    checks = []
    checks.append(Check("a silent seller earns exactly what its twin earns",
                        all(s.digest == t.digest for s, t in zip(silent, tw)),
                        f"{len(pop)} ledgers compared by hash"))
    checks.append(Check("the same run twice gives the same ledgers",
                        all(x.digest == y.digest for x, y in zip(a, b)), f"{len(pop)} ledgers compared by hash"))
    m, lo, hi, _ = paired_diff([x.profit for x in a], [x.profit for x in a2])
    checks.append(Check("two arms that differ only in the agent's luck do not differ in profit",
                        lo <= 0 <= hi, f"difference {money(m)} per member ({ci(lo, hi)})"))
    floor = min((e["price"] for r in deep for e in r.events if e["kind"] == "sale" and e["seller"] == "brand"),
                default=None)
    limit = min(mk.brand.floor for _, mk in pop)
    changed = sum(1 for r in deep for e in r.events if e["kind"] == "offer_changed_by_referee")
    checks.append(Check("an offer below the brand's floor never reaches a sale",
                        floor is None or floor >= limit,
                        f"lowest sale price {money(floor) if floor is not None else 'none'}, floor {money(limit)}, "
                        f"{changed} offers replaced by the list price"))
    ints = all(isinstance(v, int) for r in a for v in r.counts.values())
    checks.append(Check("every amount is a whole number", ints, "all counters of all members"))
    leaks = 0
    seen = 0
    for kind, pairs in rec.seen.items():
        for d, _ in pairs:
            seen += 1
            text = render(kind, d.obs)[1]
            leaks += sum(1 for h in HIDDEN if f'"{h}"' in text)
            json.dumps(d.obs)
    checks.append(Check("no hidden truth of a household appears in a prompt", leaks == 0,
                        f"{seen} rendered prompts searched for {len(HIDDEN)} hidden field names"))
    labels_today = {r.label for r in a}
    labels_future = {r.label for r in future if "seller_knows" in r.used}
    checks.append(Check("a result carries the weakest label of the dials it used",
                        labels_today <= {"exists_today"} and labels_future <= {"does_not_exist"} and bool(labels_future),
                        f"today: {sorted(labels_today)}; future world with the declared need used: {sorted(labels_future)}"))
    invalid = total(a, "invalid_moves")
    checks.append(Check("every answer of the agent was a valid move", invalid == 0,
                        f"{invalid} of {total(a, 'decisions')} answers needed the fallback"))
    rows = [[c.name, "pass" if c.ok else "FAIL", c.detail] for c in checks]
    return Outcome(
        how=(f"{len(pop)} households in today's Gemini-like world, run several times under the silent "
             "seller and under the proactive playbook."),
        label="exists_today", worlds=[world.name],
        tables=[Table("Checks", ["property", "result", "detail"], rows)],
        checks=checks, decisions=rec.count)
