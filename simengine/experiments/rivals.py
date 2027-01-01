"""Rivals that act.

In every other experiment the rivals hold a price list and nothing else. Here
a rival gets a policy and goes through the same gate as our brand: the same
consent rule, the same referee, the same fee, the same agent and the same
owner with one pool of patience.

G1 plays a small game: three strategies for us, the same three for the biggest
rival, every pair on the same members. G2 lets both sides search for a better
playbook in turns.

The engine side is in `simengine/engine.py` ("rivals that act"), the game
theory in `simengine/game.py`.
"""

from __future__ import annotations

import json

from .. import game
from ..actors.seller import Blast, Remind, Silent, load_playbook
from ..evolve import validate
from ..infer import paired_diff
from .base import Chart, Check, Outcome, Table, ci, experiment, money

RIVAL = "rival_big"
OFFER = {"cells": [{"id": "a", "discount_bp": 500}]}


def strategies() -> dict:
    """The three ways to use the inbox that the game compares. Both sides get the same three."""
    return {"stays silent": Silent(),
            "one timed reminder": Remind(lead=5, offer=OFFER, name="timed"),
            "weekly blast": Blast(every=7, offer=OFFER, name="blast")}


def _mix(names, x) -> str:
    parts = [f"{n} {100 * float(p):.0f}%" if p != 1 else n for n, p in zip(names, x) if p != 0]
    return ", ".join(parts)


@experiment("G1_rivals", "When the rivals reach out too", "Our playbook was measured against rivals that "
            "only hold a price list. What is left of its advantage when the biggest rival writes to its own "
            "members too, and where does the game settle: does everyone end up writing, and does the agent "
            "mute everyone?", "rivals")
def g1_rivals(ctx) -> Outcome:
    """G1: every pair of (our strategy, the rival's strategy) on the same members, and where the game settles."""
    world = ctx.world("today_gemini")
    pop = ctx.population()
    n = len(pop)
    S = strategies()
    names = list(S)
    g = game.play(pop, world, ctx.backend, S, S, rival_ids=(RIVAL,), seed=ctx.seed, horizon=ctx.horizon)
    decisions = g.decisions
    A, B = g.A(), g.B()

    pay_rows = []
    for i, r in enumerate(names):
        row = [r]
        for j in range(len(names)):
            a, b = g.per_member(i, j)
            row.append(f"{money(a)} / {money(b)}")
        pay_rows.append(row)

    edge_rows, series = [], []
    for i in (1, 2):
        alone = g.our_edge(i, 0)[0]
        points = []
        for j, c in enumerate(names):
            m, lo, hi = g.our_edge(i, j)
            f = g.cells[i, j].facts
            kept = f"{100 * m / alone:.0f}%" if alone > 0 else "n/a"
            edge_rows.append([names[i], c, money(m), ci(lo, hi), kept, f"{f['our_approaches']:.2f}",
                              f"{100 * f['our_muted']:.1f}", f"{100 * f['their_muted']:.1f}",
                              f"{100 * f['all_muted']:.1f}"])
            points.append((f"rival: {c}", m / 100, lo / 100, hi / 100))
        series.append({"name": f"ours: {names[i]}", "points": points})

    their_rows = []
    for j in (1, 2):
        for i, r in enumerate(names):
            m, lo, hi = g.their_edge(i, j)
            their_rows.append([names[j], r, money(m), ci(lo, hi)])

    # ---- where the game settles
    eqs = game.mixed_equilibria(A, B)
    eq_rows, exact = [], True
    for e in eqs:
        eu, ev = game.exploitability(A, B, e["x"], e["y"])
        exact = exact and eu == 0 and ev == 0
        pure = sum(1 for p in e["x"] if p) == 1 and sum(1 for p in e["y"] if p) == 1
        if pure:
            i = next(k for k, p in enumerate(e["x"]) if p)
            j = next(k for k, p in enumerate(e["y"]) if p)
            mg = g.margin(i, j)
            firm = (f"we would lose {money(mg['ours'])} per member by moving ({mg['ours_z']:.1f} standard "
                    f"errors), the rival {money(mg['theirs'])} ({mg['theirs_z']:.1f})")
            settled = "yes" if mg["settled"] else "no: within sampling error"
        else:
            firm, settled = "a mix: each side is indifferent between the strategies it mixes", "n/a"
        eq_rows.append([_mix(names, e["x"]), _mix(names, e["y"]), money(float(e["ours"]) / n),
                        money(float(e["theirs"]) / n), firm, settled])
    fp = game.fictitious_play(A, B, 1000)
    fp_note = (f"Cross-check by a second method (both sides answer the other's play so far, 1,000 rounds): "
               f"we end at {_mix(names, fp['x'])}; the rival at {_mix(names, fp['y'])}. What either side "
               f"could still gain by moving: {money(float(fp['exploit_ours']) / n)} and "
               f"{money(float(fp['exploit_theirs']) / n)} per member.")
    dom = game.dominant(A)
    dom_note = (f"For us, '{names[dom]}' is the best answer to everything the rival can do in this table."
                if dom is not None else "No strategy of ours is the best answer to everything the rival can do.")

    # ---- everyone writes: both rivals, not only the biggest
    both = (RIVAL, "rival_cheap")
    crowd_rows = []
    for label, pol in (("both rivals stay silent", Silent()), ("both rivals send one timed reminder", S[names[1]]),
                       ("both rivals send the weekly blast", S[names[2]])):
        treated = game.profile(pop, world, ctx.backend, S[names[1]], pol, rival_ids=both, seed=ctx.seed,
                               horizon=ctx.horizon)
        twin = game.profile(pop, world, ctx.backend, Silent(), pol, rival_ids=both, seed=ctx.seed,
                            horizon=ctx.horizon)
        decisions += treated.facts["decisions"] + twin.facts["decisions"]
        m, lo, hi, _ = paired_diff(treated.ours, twin.ours)
        f = treated.facts
        crowd_rows.append([label, money(m), ci(lo, hi), f"{100 * f['our_muted']:.1f}",
                           f"{f['their_approaches']:.2f}", f"{100 * f['all_muted']:.1f}"])

    # ---- checks
    plain = ctx.run(pop[:min(n, 120)], world, S[names[1]], "plain")
    idle = ctx.run(pop[:min(n, 120)], world, S[names[1]], "idle", rivals={RIVAL: Silent()})
    decisions += sum(r.counts["decisions"] for r in plain) + sum(r.counts["decisions"] for r in idle)
    tally = ctx.run(pop[:min(n, 120)], world, S[names[2]], "tally", rivals={RIVAL: S[names[2]]})
    decisions += sum(r.counts["decisions"] for r in tally)
    checks = [
        Check("a rival that is handed a silent policy changes nothing",
              all(a.digest == b.digest and a.counts == b.counts for a, b in zip(plain, idle)),
              f"{len(plain)} members, the same record of events with and without it"),
        Check("no side gains by moving alone in any equilibrium listed", exact and bool(eqs),
              f"{len(eqs)} found, checked with exact fractions"),
        Check("the rivals' own sales add up to the rival sales our ledger counts",
              all(sum(v["sales"] for v in r.rivals.values()) == r.counts["sales_rival"] for r in tally),
              f"{sum(r.counts['sales_rival'] for r in tally)} sales"),
        Check("a silent rival sends nothing and is muted by nobody",
              all(g.cells[i, 0].facts["their_approaches"] == 0 and g.cells[i, 0].facts["their_muted"] == 0
                  for i in range(len(names))), "the first column of the game"),
    ]
    if ctx.planted:
        quiet, loud = g.cells[1, 0].facts["our_muted"], g.cells[1, 2].facts["our_muted"]
        checks.append(Check("planted: a crowded inbox gets our reminder muted more often",
                            loud >= quiet, f"{100 * quiet:.1f} per 100 members with a silent rival, "
                            f"{100 * loud:.1f} when the rival blasts"))
    return Outcome(
        how=(f"{n} members live {ctx.horizon} days in each of the 9 pairs of strategies. The rival is the "
             f"biggest brand of the market. It writes only to households in its own club, through the same "
             f"inbox door, under the same referee, and the agent decides on its message as on ours. The "
             f"owner has one pool of patience for all senders. Every cell is the same members with the same "
             f"luck, so two cells differ only by what the two sides did."),
        label=world.label_for({"door_inbox", "seller_knows"}), worlds=[world.name],
        tables=[
            Table("Profit per member in every pair: ours / the rival's", ["our strategy"] +
                  [f"rival: {c}" for c in names], pay_rows,
                  "The rival is the market leader, so its profit per member is far larger than ours in "
                  "every cell. What matters is how a number moves along its row or column."),
            Table("What our strategy adds over our own silence, by what the rival does",
                  ["our strategy", "the rival", "added profit per member", "95% interval",
                   "share of the advantage kept", "our approaches per member", "muted us per 100 members",
                   "muted the rival per 100", "muted both per 100"], edge_rows,
                  "The advantage kept is measured against the column where the rival stays silent."),
            Table("What the rival's strategy adds to the rival over its own silence",
                  ["the rival's strategy", "our strategy", "added profit per member of ours", "95% interval"],
                  their_rows),
            Table("Where the game settles", ["our play", "the rival's play", "our profit per member",
                                             "the rival's profit per member", "how firmly it holds", "settled"],
                  eq_rows, fp_note + " " + dom_note),
            Table("Everyone writes: our timed reminder when both rivals act",
                  ["what the rivals do", "what our reminder adds per member", "95% interval",
                   "muted us per 100 members", "the rivals' approaches per member", "muted every sender per 100"],
                  crowd_rows)],
        charts=[Chart("What our strategy adds per member, by what the rival does", series,
                      unit="currency units")],
        checks=checks,
        notes=["The shared patience of the owner and the rule that a crowded inbox makes the agent stricter "
               "with every sender are assumptions of this engine (evidence level: Assumption). No published "
               "measurement of how an agent treats several brands' messages together was used.",
               "A rival here has the tools our brand has, except two: its shelf stays its public price list, "
               "and it takes no partner credit. Both are listed in docs/BUILD-STATUS.md.",
               "An equilibrium of this table is an equilibrium of three hand-picked strategies, not of the "
               "market. G2 lets both sides search beyond them.",
               "With scripted agents the size of every effect follows from numbers written into the "
               "personas. The machinery is what this run proves."],
        decisions=decisions)


@experiment("G2_arms_race", "An arms race of playbooks", "If the rival looks for its best playbook against "
            "ours, and we then look for ours against theirs, where does that lead after a few turns: how much "
            "of our advantage is left, and how many more messages does a member get?", "rivals")
def g2_arms_race(ctx) -> Outcome:
    """G2: both sides search in turns for a better playbook against the other's current one."""
    world = ctx.world("today_gemini")
    pop = ctx.population()
    pop = pop[:min(len(pop), 300)]
    k = len(pop) // 2
    train, test = pop[:k], pop[k:]
    hand = load_playbook("club_proactive_v1").data
    race = game.arms_race(train, test, world, ctx.backend, ours=hand, rounds=2, generations=2, children=3,
                          rival=RIVAL, seed=ctx.seed, horizon=ctx.horizon, min_z=2.0)
    who = {"start": "nobody yet (the rival is silent)", "rival": "the rival searched", "ours": "we searched"}
    rows, ours_pts, their_pts = [], [], []
    for s in race.steps:
        f = s.facts
        took = "" if not s.searched else ("took it" if s.changed else "kept its playbook")
        rows.append([s.round, who[s.mover], s.note[:60] if s.searched else "", took, money(s.our_gain[0]),
                     ci(s.our_gain[1], s.our_gain[2]), money(s.their_gain[0]), ci(s.their_gain[1], s.their_gain[2]),
                     f"{f['our_approaches']:.2f}", f"{f['their_approaches']:.2f}", f"{100 * f['our_muted']:.1f}",
                     f"{100 * f['their_muted']:.1f}", s.searched])
        tick = f"{s.round}: {s.mover}"
        ours_pts.append((tick, s.our_gain[0] / 100, s.our_gain[1] / 100, s.our_gain[2] / 100))
        their_pts.append((tick, s.their_gain[0] / 100, s.their_gain[1] / 100, s.their_gain[2] / 100))
    first, last = race.steps[0], race.steps[-1]
    kept_rows = [["at the start: the rival is silent", money(first.our_gain[0]), money(first.facts["our_gain_alone"]),
                  f"{first.facts['our_approaches'] + first.facts['their_approaches']:.2f}"],
                 ["after the last turn: both have searched", money(last.our_gain[0]),
                  money(last.facts["our_gain_alone"]),
                  f"{last.facts['our_approaches'] + last.facts['their_approaches']:.2f}"]]
    seen = {hh.hid for hh, _ in train}
    checks = [
        Check("every profile is measured on members no search saw", not any(hh.hid in seen for hh, _ in test),
              f"{len(train)} members for the searches, {len(test)} for the measurements"),
        Check("the playbook each side ends with passes validation",
              not validate(last.ours) and (not last.theirs or not validate(last.theirs)), ""),
        Check("before the rival moves, its added profit is exactly zero",
              first.their_gain == (0.0, 0.0, 0.0) and first.facts["their_approaches"] == 0, ""),
        Check("at the start our advantage equals our advantage against a silent rival",
              abs(first.our_gain[0] - first.facts["our_gain_alone"]) < 1e-9,
              f"{money(first.our_gain[0])} both ways"),
    ]
    shown = lambda pb: json.dumps({k: v for k, v in pb.items() if k not in ("name", "note")}, indent=1,
                                  sort_keys=True) if pb else "(stays silent)"
    return Outcome(
        how=(f"We start with the hand-written playbook and a silent rival. In each of 2 rounds the rival "
             f"first searches for the playbook that adds it the most against ours (2 generations of 3 "
             f"changed playbooks, scored on {len(train)} training members against the run in which it stays "
             f"silent), then we search the same way against the playbook it chose. A side keeps its "
             f"playbook unless the search found one that beats it by two standard errors on those members. "
             f"After every move the pair is measured on "
             f"{len(test)} other members: each side against its own silence, with the other side as it is."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[
            Table("Turn by turn, on members no search saw",
                  ["round", "who moved", "the change the search ended on", "did the mover take it",
                   "what ours adds per member",
                   "95% interval", "what the rival's adds to the rival", "95% interval",
                   "our approaches per member", "the rival's approaches per member", "muted us per 100",
                   "muted the rival per 100", "playbooks the mover scored"], rows,
                  "A side takes the playbook its search ended on only when it beats the side's current "
                  "playbook on the training members by two standard errors of the paired difference. "
                  "Without that guard the path is driven by the luck of a small search."),
            Table("Our advantage, contested and alone",
                  ["when", "ours adds, with the rival as it is", "ours would add against a silent rival",
                   "messages a member gets from both"], kept_rows,
                  ("The last round changed neither playbook, so the pair is a resting point of this "
                   "search: neither side found a change that was clear of noise."
                   if race.settled else "At least one side still changed its playbook in the last round, "
                   "so this is a path, not a resting point."))],
        charts=[Chart("Added profit per member after each move",
                      [{"name": "ours, against our silence", "points": ours_pts},
                       {"name": "the rival's, against its silence", "points": their_pts}],
                      unit="currency units", kind="lines")],
        checks=checks,
        notes=["Two rounds with a small search budget show the machinery and a direction. They do not show "
               "an equilibrium: a longer race can keep moving, and a side's search may miss its best answer.",
               "Each search optimises on its training members against scripted agents. Read the path as "
               "'what this engine does when both sides optimise', never as what a real rival will do.",
               "The searches charge a muted member the same way for both sides, so neither side can buy "
               "profit by burning its own members inside the simulated months."],
        examples=[("The playbook we ended with", shown(last.ours)),
                  ("The playbook the rival ended with", shown(last.theirs))],
        decisions=race.decisions)
