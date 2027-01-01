"""The surrogate agent and the prediction-powered estimate.

S1 trains a cheap student on a teacher's recorded answers, measures how well
it copies the teacher on decisions it has not seen, and then estimates a
playbook's added profit three ways: from a few teacher runs alone, from the
student alone, and from both together with the correction that keeps the
interval honest.
"""

from __future__ import annotations

from ..actors.seller import Silent, load_playbook
from ..driver import run_many
from ..engine import RunSpec
from ..infer import mean
from ..infer.ppi import ppi_mean
from ..surrogate import Surrogate, SurrogateBackend, Tape
from ..world import make_household, make_market
from .base import Chart, Check, Outcome, Table, ci, experiment, money, total

_TRAIN_OFFSET = 50_000        # the student is trained on other households than the ones it is used on


def _lifts(ctx, pop, world, policy, backend):
    """Run the playbook and the twin for `pop` on a backend: (lift per member, decisions used)."""
    specs = [RunSpec(hh, mk, world, policy, ctx.seed, ctx.horizon, "s0", "play") for hh, mk in pop]
    specs += [RunSpec(hh, mk, world, Silent(), ctx.seed, ctx.horizon, "s0", "twin") for hh, mk in pop]
    res = run_many(specs, backend)
    a, b = res[:len(pop)], res[len(pop):]
    return [x.profit - y.profit for x, y in zip(a, b)], total(res, "decisions")


@experiment("S1_surrogate", "A cheap student, kept honest by a few real answers", "A real model is paid per "
            "decision. Can a small model trained on its recorded answers stand in for it, and can many "
            "cheap runs plus a few real ones give a number with an interval that still holds?", "learning")
def s1_surrogate(ctx) -> Outcome:
    """S1: train a student on a recorded teacher and correct its estimate with a few teacher lives."""
    world = ctx.world("today_gemini")
    policy = load_playbook("club_proactive_v1")
    pop = ctx.population()
    n = len(pop)
    n_train, n_lab = max(40, n // 3), max(30, n // 5)
    mks = [make_market(ctx.seed, ctx.category, m) for m in range(ctx.markets)]
    train_pop = [(make_household(ctx.seed, _TRAIN_OFFSET + i, ctx.category, personas=ctx.personas,
                                 sponsors=mks[i % len(mks)].sponsors), mks[i % len(mks)]) for i in range(n_train)]
    labelled, rest = pop[:n_lab], pop[n_lab:]

    # 1. the teacher answers for the training households; the record trains the student
    tape = Tape(ctx.backend)
    _, d_train = _lifts(ctx, train_pop, world, policy, tape)
    student = Surrogate().fit(tape.pairs, seed=ctx.seed)

    # 2. the teacher answers for the labelled members; that record also scores the student
    check = Tape(ctx.backend)
    y, d_lab = _lifts(ctx, labelled, world, policy, check)
    fid = student.fidelity(check.pairs)

    # 3. the student answers for everyone, for free
    cheap = SurrogateBackend(student)
    f_all, d_cheap = _lifts(ctx, pop, world, policy, cheap)
    bad = SurrogateBackend(student.biased("price", 0.3))
    g_all, d_bad = _lifts(ctx, pop, world, policy, bad)
    est = ppi_mean(y, f_all[:n_lab], f_all[n_lab:])
    est_bad = ppi_mean(y, g_all[:n_lab], g_all[n_lab:])

    fid_rows = [[kind, sum(v for (a, k), v in student.trained_on.items() if k == kind), row["n"],
                 f"{100 * row['agree']:.0f}%", f"{100 * row['usual_answer']:.0f}%", f"{100 * row['chance']:.0f}%"]
                for kind, row in sorted(fid.items())]
    rows = [["the teacher on the labelled members only", money(est["classical"]),
             ci(est["classical_low"], est["classical_high"]), n_lab, "the classical estimate"],
            ["the student alone, on everyone", money(est["stand_in_only"]), "none that can be trusted", 0,
             "a model of a model"],
            ["student and teacher together", money(est["estimate"]), ci(est["low"], est["high"]), n_lab,
             f"weight on the student {est['lam']:.2f}; worth {est['worth_labelled']:.0f} labelled members"],
            ["a deliberately bad student alone", money(est_bad["stand_in_only"]), "none that can be trusted", 0,
             "its weights on price were cut to 30%"],
            ["the bad student and the teacher together", money(est_bad["estimate"]),
             ci(est_bad["low"], est_bad["high"]), n_lab,
             f"weight on the student {est_bad['lam']:.2f}; worth {est_bad['worth_labelled']:.0f} labelled members"]]
    checks = [Check("the corrected interval is not wider than the teacher-only interval",
                    est["half_width"] <= est["classical_half_width"] * 1.05,
                    f"{money(est['half_width'])} against {money(est['classical_half_width'])}"),
              Check("a bad student does not widen the interval either",
                    est_bad["half_width"] <= est_bad["classical_half_width"] * 1.05,
                    f"{money(est_bad['half_width'])} against {money(est_bad['classical_half_width'])}")]
    if "pick" in fid:
        checks.append(Check("on picks it has not seen, the student agrees with the teacher more often than "
                            "always giving the usual answer", fid["pick"]["agree"] > fid["pick"]["usual_answer"],
                            f"{100 * fid['pick']['agree']:.0f}% against {100 * fid['pick']['usual_answer']:.0f}%"))
    decisions = d_train + d_lab + d_cheap + d_bad
    notes = [f"The teacher answered {d_train + d_lab:,} decisions ({d_train:,} to train the student, "
             f"{d_lab:,} for the labelled members). The student answered {d_cheap:,} for free.",
             "The corrected estimate is the prediction-powered estimate (Angelopoulos and others, Science "
             "2023, with the tuned weight of PPI++). Its interval does not rest on the student being right: "
             "the labelled members alone fix the level, the student only carries it to everyone else."]
    if ctx.planted:
        # the teacher is free here, so the answer of a full teacher run can be shown next to the estimates
        truth_all, d_truth = _lifts(ctx, rest, world, policy, ctx.backend)
        truth = mean(y + truth_all)
        decisions += d_truth
        rows.append(["the teacher on everyone (possible only because this teacher is free)", money(truth),
                     "the answer the others aim at", n, ""])
        checks.append(Check("the corrected interval contains the answer of the full teacher run",
                            est["low"] <= truth <= est["high"], f"{ci(est['low'], est['high'])} and {money(truth)}"))
        checks.append(Check("with the bad student the corrected interval still contains it",
                            est_bad["low"] <= truth <= est_bad["high"],
                            f"{ci(est_bad['low'], est_bad['high'])} and {money(truth)}"))
        notes.append(f"The bad student alone misses the full teacher run by "
                     f"{money(abs(est_bad['stand_in_only'] - truth))} per member; the good one by "
                     f"{money(abs(est['stand_in_only'] - truth))}.")
    points = [("teacher only", est["classical"] / 100, est["classical_low"] / 100, est["classical_high"] / 100),
              ("student and teacher", est["estimate"] / 100, est["low"] / 100, est["high"] / 100),
              ("bad student and teacher", est_bad["estimate"] / 100, est_bad["low"] / 100, est_bad["high"] / 100)]
    return Outcome(
        how=(f"The teacher is the agent of this run. It plays {n_train} training households (other ones than "
             f"those measured) and {n_lab} labelled members, each with its twin. A conditional logit per "
             f"agent and kind of decision is trained on the training record. The student then plays all {n} "
             "members and their twins."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[Table("How well the student copies the teacher, on decisions it was not trained on",
                      ["decision", "trained on", "scored on", "same answer as the teacher",
                       "always the usual answer would score", "chance it gave to the teacher's answer"], fid_rows,
                      "The teacher itself is not a fixed rule: the same situation can get different answers, "
                      "so full agreement is not reachable."),
                Table("Added profit per member of the full playbook, estimated five ways",
                      ["estimate", "added profit per member", "95% interval", "members the teacher played",
                       "note"], rows)],
        charts=[Chart("Added profit per member with its 95% interval", [{"name": "estimate", "points": points}],
                      unit="currency units")],
        checks=checks, notes=notes, decisions=decisions)
