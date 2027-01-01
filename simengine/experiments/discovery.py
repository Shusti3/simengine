"""Automatic discovery of playbooks.

V1 lets a search write playbooks. Each candidate is run on training members
against their twins, the best of each style is kept, and the finalists are
scored once on members the search never saw.
"""

from __future__ import annotations

import json

from ..actors.seller import load_playbook
from ..evolve import SEED_PLAYBOOK, Arena, search, validate
from .base import Chart, Check, Outcome, Table, ci, experiment, money


def _split(ctx):
    pop = ctx.population()
    k = max(40, len(pop) // 4)
    return pop[:k], pop[k:2 * k] if len(pop) >= 2 * k else pop[k:]


@experiment("V1_evolve", "Playbooks written by a search", "Can the engine invent a playbook on its own: "
            "propose changes, score each candidate against the twins, keep the best of each style? And does "
            "what it finds still win on members it never saw?", "learning")
def v1_evolve(ctx) -> Outcome:
    """V1: search for a playbook against the twins, then score the finalists on unseen members."""
    world = ctx.world("today_gemini")
    train_pop, held_pop = _split(ctx)
    train = Arena(train_pop, world, ctx.backend, ctx.seed, ctx.horizon)
    held = Arena(held_pop, world, ctx.backend, ctx.seed, ctx.horizon)
    hand = load_playbook("club_proactive_v1").data
    res = search(train, generations=5, children=6, starts=(SEED_PLAYBOOK, hand), seed=ctx.seed)
    decisions = res.decisions

    hist_rows = [[g, money(best), cells, scored] for g, best, cells, scored in res.history]
    arch_rows = [[cell[0], cell[1], money(s.fitness), money(s.gain), f"{s.approaches:.2f}", f"{100 * s.muted:.1f}",
                  s.generation, s.note[:70]]
                 for cell, s in sorted(res.archive.items(), key=lambda x: -x[1].fitness)]

    finalists = [("found by the search", res.best.playbook), ("hand-written full playbook", hand),
                 ("the starting reminder", SEED_PLAYBOOK), ("weekly newsletter", load_playbook("newsletter").data)]
    held_rows, points, scores = [], [], {}
    for name, pb in finalists:
        a, b = train.score(pb), held.score(pb)
        decisions += a.decisions + b.decisions
        scores[name] = (a, b)
        held_rows.append([name, money(a.fitness), money(b.fitness), money(b.gain), ci(b.low, b.high),
                          f"{100 * b.muted:.1f}"])
        points.append((name, b.gain / 100, b.low / 100, b.high / 100))

    other = ctx.world("today_chatgpt")
    far = Arena(held_pop, other, ctx.backend, ctx.seed, ctx.horizon)
    far_rows = []
    for name, pb in finalists[:2]:
        s = far.score(pb)
        decisions += s.decisions
        far_rows.append([name, money(s.fitness), money(s.gain), ci(s.low, s.high), f"{100 * s.muted:.1f}"])

    found_train, found_held = scores["found by the search"]
    drop = found_train.fitness - found_held.fitness
    starts_best = max(scores["hand-written full playbook"][0].fitness, scores["the starting reminder"][0].fitness)
    checks = [Check("every playbook that was run had passed validation",
                    all(not validate(s.playbook) for s in res.archive.values()), f"{res.scored} playbooks run"),
              Check("the search never lost ground on the training members",
                    all(b[1] >= a[1] - 1e-9 for a, b in zip(res.history, res.history[1:])), "best score by generation"),
              Check("the playbook it found is at least as good as its starting points on the training members",
                    found_train.fitness >= starts_best - 1e-9, f"{money(found_train.fitness)} against {money(starts_best)}"),
              Check("every proposal is accounted for: run, rejected or a repeat",
                    res.proposed + 2 == res.scored + len(res.rejected) + res.duplicates,
                    f"{res.proposed} proposed, {res.scored} run, {len(res.rejected)} rejected, "
                    f"{res.duplicates} repeats")]
    shown = {k: v for k, v in res.best.playbook.items() if k not in ("name", "note")}
    return Outcome(
        how=(f"The search starts from a single timed reminder and from the hand-written playbook. For 5 "
             f"generations it proposes 6 changed playbooks (one small seeded change each, or two playbooks "
             f"crossed), runs each on {len(train_pop)} training members for {ctx.horizon} days and compares "
             f"with their twins. The score is added profit per member, less {money(train.mute_cost)} per "
             f"member who muted the brand, less a charge for purchases the owner regrets beyond ordinary "
             f"disappointment. The best playbook of each style is kept. The finalists are then run once on "
             f"{len(held_pop)} other members."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name, other.name],
        tables=[Table("The search, generation by generation",
                      ["generation", "best score so far", "styles found", "playbooks run"], hist_rows),
                Table("The best playbook of each style, on the training members",
                      ["how often it writes to a member", "discount given", "score", "added profit per member",
                       "approaches per member", "muted per 100 members", "found in generation", "last change"],
                      arch_rows, "A style is a combination of how often the playbook writes and how much "
                      "discount it gives. Keeping one winner per style keeps the search from collapsing "
                      "onto a single idea."),
                Table("Scored once on members the search never saw",
                      ["playbook", "score on training members", "score on unseen members",
                       "added profit per unseen member", "95% interval", "muted per 100"], held_rows,
                      f"The found playbook scores {money(drop)} {'lower' if drop >= 0 else 'higher'} on unseen "
                      "members than on the members it was tuned on. That drop is the search fitting luck."),
                Table(f"The same two playbooks in another world ({other.name})",
                      ["playbook", "score", "added profit per member", "95% interval", "muted per 100"], far_rows,
                      "A playbook tuned in one world is not promised to carry to another.")],
        charts=[Chart("Added profit per unseen member", [{"name": "playbook", "points": points}],
                      unit="currency units")],
        checks=checks,
        notes=["With scripted agents the search learns to beat agents that were written by hand. That proves "
               "the search machinery, not a playbook. The playbook worth having comes from the same search "
               "on real or calibrated agents.",
               "The search idea follows FunSearch and AlphaEvolve: candidates are proposed, an automatic "
               "evaluator scores them, and the best are shown again. Here the proposals are seeded changes; "
               "`simengine.evolve.ModelProposer` lets a language model write them instead.",
               "The archive of one winner per style follows MAP-Elites."],
        examples=[("The playbook the search found", json.dumps(shown, indent=1, sort_keys=True))],
        decisions=decisions)
