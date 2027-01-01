"""Fork experiments: re-run the same member from a chosen day with one thing changed.

A fork is a re-run with a patch. Until the patch day it asks exactly what the
original asked, so with a model those answers come from the store for free.
"""

from __future__ import annotations

from ..actors.seller import Silent, load_playbook
from ..driver import branch_of, run_many
from ..engine import RunSpec
from ..infer import mean, paired_diff, wilson
from .base import Chart, Check, Outcome, Table, ci, experiment, money, total


def _specs(ctx, pop, world, policy, tag):
    return [RunSpec(hh, mk, world, policy, ctx.seed, ctx.horizon, "s0", tag) for hh, mk in pop]


@experiment("F1_commitment", "When is the outcome settled", "If we replay a member's life from day k with "
            "fresh answers from the agent, how often does the final outcome change? The day after which it "
            "no longer changes is the point of commitment: later spending cannot matter.", "forks")
def f1_commitment(ctx) -> Outcome:
    pop = ctx.population(max(40, ctx.n // 6))
    world, play = ctx.world("today_gemini"), load_playbook("club_proactive_v1")
    specs = _specs(ctx, pop, world, play, "base")
    base = run_many(specs, ctx.backend)
    days = tuple(range(0, ctx.horizon, max(1, ctx.horizon // 9)))
    reps = 4
    rows, pts, n_dec = [], [], total(base, "decisions")
    settled = {i: None for i in range(len(pop))}
    for k in days:
        changed = 0
        moved = [False] * len(pop)
        for r in range(reps):
            br = run_many([branch_of(s, k, {}, f"replay{k}", r) for s in specs], ctx.backend)
            n_dec += total(br, "decisions")
            for i, (b, o) in enumerate(zip(br, base)):
                if b.counts["sales_ours"] != o.counts["sales_ours"]:
                    changed += 1
                    moved[i] = True
        share, lo, hi = wilson(changed, reps * len(pop))
        rows.append([k, f"{100 * share:.1f}%", f"{100 * lo:.1f}% to {100 * hi:.1f}%",
                     f"{100 * sum(moved) / len(pop):.0f}%"])
        pts.append((str(k), 100 * share, 100 * lo, 100 * hi))
        for i, m in enumerate(moved):
            if m:
                settled[i] = None
            elif settled[i] is None:
                settled[i] = k
    done = sorted(v if v is not None else ctx.horizon for v in settled.values())
    point = next((k for k, row in zip(days, rows) if float(row[1][:-1]) < 10.0), None)
    return Outcome(
        how=(f"{len(pop)} households under the proactive playbook in today's Gemini-like world. From each "
             f"of {len(days)} days the life is replayed {reps} times with fresh answers from the agent; "
             "everything else (the owner, prices, the seller's plan) keeps its luck."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[Table("How open the outcome still is, by day",
                      ["replayed from day", "replays whose number of our sales changed", "95% interval",
                       "members with at least one changed replay"], rows,
                      (f"Below 10% from day {point}." if point is not None else "Never below 10% in this run.")
                      + f" Half of the members are settled by day {done[len(done) // 2]}.")],
        charts=[Chart("Share of replays with a different outcome", [{"name": "changed", "points": pts}],
                      unit="% of replays", kind="lines")],
        decisions=n_dec,
        notes=["With scripted agents a fresh answer is a fresh seeded draw. With a model it is a new "
               "sample of the same prompt, and the unchanged days before the fork cost nothing."])


@experiment("F2_stop", "How the gain builds up", "If the seller stops the playbook on day k and stays "
            "silent afterwards, how much of the added profit is kept? This shows when the playbook earns.",
            "forks")
def f2_stop(ctx) -> Outcome:
    pop = ctx.population(max(60, ctx.n // 3))
    world, play = ctx.world("today_gemini"), load_playbook("club_proactive_v1")
    specs = _specs(ctx, pop, world, play, "base")
    tw = run_many(_specs(ctx, pop, world, Silent(), "twin"), ctx.backend)
    rows, pts, n_dec, zero_ok = [], [], total(tw, "decisions"), None
    for k in (0, 30, 60, 90, 120, 150, ctx.horizon):
        br = run_many([branch_of(s, k, {"policy": Silent(), "sample": "s0"}, f"stop{k}") for s in specs],
                      ctx.backend)
        n_dec += total(br, "decisions")
        m, lo, hi, _ = paired_diff([b.profit for b in br], [t.profit for t in tw])
        if k == 0:
            zero_ok = all(b.counts == t.counts for b, t in zip(br, tw))
        rows.append([k if k < ctx.horizon else "never", money(m), ci(lo, hi),
                     f"{100 * total(br, 'sales_ours') / len(br):.1f}"])
        pts.append((str(k) if k < ctx.horizon else "never", m / 100, lo / 100, hi / 100))
    return Outcome(
        how=(f"{len(pop)} households. The same run is forked on day k: from then on the seller is silent. "
             "The luck is unchanged, so each line differs from the next only by more days of playbook."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[Table("Added profit kept when the playbook stops on day k",
                      ["playbook stops on day", "added profit per member", "95% interval", "our sales per 100"],
                      rows)],
        charts=[Chart("Added profit per member, by the day the playbook stops",
                      [{"name": "added profit", "points": pts}], unit="currency units per member", kind="lines")],
        checks=[Check("stopping on day 0 equals the twin exactly", bool(zero_ok),
                      "every counter of every member matches its twin")],
        decisions=n_dec)


@experiment("F3_dials", "Which rule change matters, and when", "Move one dial of the world on day k, in the "
            "middle of the members' lives. Which rule changes the outcome most, and does a late change "
            "still matter?", "forks")
def f3_dials(ctx) -> Outcome:
    pop = ctx.population(max(60, ctx.n // 3))
    world, play = ctx.world("today_gemini"), load_playbook("club_proactive_v1")
    specs = _specs(ctx, pop, world, play, "base")
    base = run_many(specs, ctx.backend)
    moves = [("the seller learns the declared need", world.move("seller_knows", "declared_need")),
             ("the agent may buy alone", world.move("agent_may", "within_mandate")),
             ("the agent no longer sees the club", world.move("agent_knows_club", "nothing")),
             ("the inbox door closes", world.move("door_inbox", "off")),
             ("a direct line opens", world.move("door_direct_line", "on"))]
    days = (0, 60, 120)
    rows, n_dec = [], total(base, "decisions")
    series = [{"name": f"from day {k}", "points": []} for k in days]
    for name, w in moves:
        row = [name]
        for j, k in enumerate(days):
            br = run_many([branch_of(s, k, {"world": w, "sample": "s0"}, f"{name}@{k}") for s in specs], ctx.backend)
            n_dec += total(br, "decisions")
            m, lo, hi, _ = paired_diff([b.profit for b in br], [o.profit for o in base])
            row.append(f"{money(m)} ({ci(lo, hi)})")
            series[j]["points"].append((name, m / 100, lo / 100, hi / 100))
        rows.append(row)
    return Outcome(
        how=(f"{len(pop)} households under the proactive playbook. Each cell forks the same lives on a "
             "day and moves one dial from then on; the number is the change in profit per member against "
             "the lives that were not forked."),
        label="does_not_exist", worlds=[world.name],
        tables=[Table("Change in profit per member when a dial moves on day k",
                      ["the dial that moves", *[f"from day {k}" for k in days]], rows,
                      "The direct line changes nothing here because this playbook writes to the inbox.")],
        charts=[Chart("Change in profit per member, by the day the dial moves", series,
                      unit="currency units per member")],
        decisions=n_dec)
