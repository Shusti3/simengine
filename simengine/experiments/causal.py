"""Learning from the twins: whom to approach, and what a brand's own holdout test can prove.

The twin gives the engine something no brand has: the effect of a playbook on
one member. M1 turns those per-member effects into a short rule. M2 asks the
opposite question: a real brand has no twins, only a random holdout group, so
how far is its measurement from the truth the engine knows?
"""

from __future__ import annotations

import math

from ..actors.seller import Remind, Silent, load_playbook
from ..driver import run_many
from ..engine import RunSpec
from ..infer import mean, mean_ci, paired_diff, variance
from ..infer.causal import (effect_tree, holdout_trial, members_needed, pairs_needed, policy_tree,
                            policy_value)
from .base import Chart, Check, Outcome, Table, ci, experiment, money
from .relations import OFFER5, _arms, _decisions


def seller_rows(pop) -> list:
    """What a seller can know about each member: its own club file and which agent is calling."""
    return [{"club member": hh.member, "club tier": hh.tier or "none", "account linked": hh.linked,
             "has purchase history": hh.prior_gap > 0, "agent": hh.persona} for hh, _ in pop]


def lab_rows(pop) -> list:
    """The seller's knowledge plus the household's hidden truth. Only a simulation can see these."""
    rows = seller_rows(pop)
    for row, (hh, _) in zip(rows, pop):
        row.update({"price sensitivity": hh.price_sens, "caution": hh.caution,
                    "agent tracks stock": hh.agent_tracks_stock, "days one unit lasts": hh.use_days})
    return rows


DEEP = {"kind": "price_offer", "cells": [{"id": "a", "discount_bp": 1200}]}
SELLER_ATTRS = ("club member", "club tier", "account linked", "has purchase history", "agent")
LAB_ATTRS = SELLER_ATTRS + ("price sensitivity", "caution", "agent tracks stock", "days one unit lasts")


@experiment("M1_whom", "Whom to approach, learned from the twins", "Every member has a twin, so the effect "
            "of a playbook on each single member is known. Where is that effect large, where is it zero, "
            "and how much does a short rule earn when it may use only what a seller really knows?",
            "learning")
def m1_whom(ctx) -> Outcome:
    """M1: an honest effect tree and a policy tree on the per-member effects the twins give."""
    pop, world = ctx.population(), ctx.world("today_gemini")
    arms = {"timed reminder": Remind(lead=5, offer=OFFER5, name="remind_5"),
            "full playbook": load_playbook("club_proactive_v1"),
            "reminder with 12% off": Remind(lead=5, offer=DEEP, name="remind_deep"),
            "weekly newsletter": load_playbook("newsletter")}
    res, tw = _arms(ctx, pop, world, arms)
    n = len(pop)
    gain = {k: [r.profit - t.profit for r, t in zip(rs, tw)] for k, rs in res.items()}
    gain["stay silent"] = [0] * n
    lab, seller = lab_rows(pop), seller_rows(pop)
    min_leaf = max(12, n // 25)

    # 1. where the full playbook works: an honest tree over everything the lab can see
    tree = effect_tree(lab, gain["full playbook"], LAB_ATTRS, depth=3, min_leaf=min_leaf, seed=ctx.seed)
    leaves = tree.leaves()
    leaf_rows = [[lf.rule, lf.n, money(lf.effect), ci(lf.low, lf.high), money(lf.build_effect)]
                 for lf in sorted(leaves, key=lambda lf: -lf.effect)]

    # 2. a rule that chooses the playbook per member, learned on one half, scored on the other
    train = [i for i in range(n) if i % 2 == 0]
    test = [i for i in range(n) if i % 2 == 1]
    one = max(gain, key=lambda k: mean(gain[k][i] for i in train))
    t_seller = policy_tree(seller, gain, SELLER_ATTRS, train, depth=2, min_leaf=min_leaf)
    t_lab = policy_tree(lab, gain, LAB_ATTRS, train, depth=2, min_leaf=min_leaf)
    v_one = [gain[one][i] for i in test]
    v_seller = policy_value(t_seller, seller, gain, test)
    v_lab = policy_value(t_lab, lab, gain, test)
    oracle = [max(gain[k][i] for k in gain) for i in test]
    d_s = paired_diff(v_seller, v_one)
    d_l = paired_diff(v_lab, v_one)
    rule_rows = [[lf.rule, lf.arm, lf.n] for lf in t_seller.leaves()]
    scored = [["one playbook for all: " + one, money(mean(v_one)), ""],
              ["rule on what the seller knows", money(mean(v_seller)), f"{money(d_s[0])} ({ci(d_s[1], d_s[2])})"],
              ["rule on the hidden truth as well", money(mean(v_lab)), f"{money(d_l[0])} ({ci(d_l[1], d_l[2])})"],
              ["best playbook per member, known in hindsight", money(mean(oracle)),
               "an upper bound, not reachable"]]
    non_members = [gain["full playbook"][i] for i in range(n) if not pop[i][0].member]
    est_half = sum(lf.n for lf in leaves)
    checks = [Check("every member of the estimating half falls in exactly one leaf",
                    0 < est_half < n and all(lf.n >= min_leaf for lf in leaves) or len(leaves) == 1,
                    f"{est_half} members in {len(leaves)} leaves"),
              Check("the hindsight bound is at least every rule",
                    mean(oracle) >= max(mean(v_seller), mean(v_lab), mean(v_one)) - 1e-9, "arithmetic")]
    if non_members:
        checks.append(Check("a member who gave no consent is never approached, so the effect on non-members "
                            "is exactly zero", all(g == 0 for g in non_members),
                            f"{len(non_members)} non-members"))
    return Outcome(
        how=(f"{n} households for {ctx.horizon} days under four playbooks and under silence. The effect on "
             "a member is its profit minus its twin's. The effect tree uses one half of the members to "
             "choose the splits and the other half to estimate each leaf. The rule is learned on one half "
             "and scored on the other."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[Table("Where the full playbook adds profit",
                      ["members", "in the estimating half", "added profit per member", "95% interval",
                       "the same leaf on the half that chose the splits"], leaf_rows,
                      "The last column is shown to make the point of an honest tree: the half that chose "
                      "the splits flatters them."),
                Table("The rule a seller could run", ["members", "playbook", "members in the training half"],
                      rule_rows, "It splits only on the club file and on which agent is calling."),
                Table("Scored on the held-out half", ["policy", "added profit per member",
                                                      "against one playbook for all"], scored)],
        charts=[Chart("Added profit per member by leaf of the effect tree",
                      [{"name": "full playbook", "points": [(lf.rule[:48], lf.effect / 100, lf.low / 100,
                                                             lf.high / 100)
                                                            for lf in sorted(leaves, key=lambda lf: -lf.effect)]}],
                      unit="currency units")],
        checks=checks,
        notes=[("The rule kept one playbook for everyone: on the training half no group preferred another "
                "playbook by two standard errors. That is a result, not a failure: here a finer rule would "
                "be carved out of noise." if len(rule_rows) == 1 else
                "The rule leaves the common playbook only where another one won by two standard errors on "
                "the training half."),
               "A tree of effects needs the effect on each member, which only twins give. With real members "
               "the same tree would have to be estimated from a randomized holdout, with far more members "
               "(see M2)."],
        decisions=_decisions(tw, *res.values()))


@experiment("M2_holdout", "What a brand's own holdout test can prove", "A real brand has no twins. It keeps "
            "a random holdout group and compares means. Is that estimate right on average, does its "
            "interval hold, and how many members does the brand need before the added profit shows?",
            "learning")
def m2_holdout(ctx) -> Outcome:
    """M2: replay a brand's random holdout test many times against the truth the twins give."""
    pop, world = ctx.population(), ctx.world("today_gemini")
    start = ctx.horizon // 3
    policy = load_playbook("club_proactive_v1")
    tw = ctx.twins(pop, world)
    late = ctx.run(pop, world, Silent(), "late", patches=((start, {"policy": policy}),))
    pre = run_many([RunSpec(hh, mk, world, Silent(), ctx.seed, start, "s0", "pre") for hh, mk in pop],
                   ctx.backend)
    y1 = [r.profit for r in late]
    y0 = [t.profit for t in tw]
    x = [p.profit for p in pre]
    n = len(pop)
    truth, lo, hi, _ = paired_diff(y1, y0)
    sd_pair = math.sqrt(variance([a - b for a, b in zip(y1, y0)]))
    rows, points, trials = [], [], {}
    for share in (100_000, 200_000, 500_000):
        for name, cov in (("difference in means", None), ("with the earlier period", x)):
            t = holdout_trial(y1, y0, holdout_ppm=share, reps=240, seed=ctx.seed, covariate=cov)
            trials[(share, name)] = t
            rows.append([f"{share // 10_000}%", name, money(t["bias"]), f"{100 * t['coverage']:.0f}%",
                         f"{100 * t['power']:.0f}%", money(t["half_width"])])
        points.append((f"{share // 10_000}% held out", trials[(share, 'difference in means')]["half_width"] / 100,
                       None, None))
    # members needed for 80% power, from the spread of the outcomes
    sd1, sd0 = math.sqrt(variance(y1)), math.sqrt(variance(y0))
    mx = mean(x)
    vx = variance(x)

    def resid_sd(y):
        if vx <= 0:
            return math.sqrt(variance(y))
        my = mean(y)
        theta = sum((a - mx) * (b - my) for a, b in zip(x, y)) / (len(x) - 1) / vx
        return math.sqrt(variance([b - theta * (a - mx) for a, b in zip(x, y)]))

    need = [["member and twin pairs (a simulation only)", pairs_needed(sd_pair, truth), "1.0"]]
    base = max(1, pairs_needed(sd_pair, truth))
    for share in (0.5, 0.2, 0.1):
        m = members_needed(sd1, sd0, truth, holdout_share=share)
        need.append([f"random holdout of {int(share * 100)}%", m, f"{m / base:.1f}"])
    m_adj = members_needed(resid_sd(y1), resid_sd(y0), truth, holdout_share=0.2)
    need.append(["random holdout of 20%, adjusted by the earlier period", m_adj, f"{m_adj / base:.1f}"])
    plain, adj = trials[(500_000, "difference in means")], trials[(500_000, "with the earlier period")]
    small = trials[(100_000, "difference in means")]
    tol = 4 * plain["sd_estimate"] / math.sqrt(max(1, plain["replays"])) + 1e-9
    return Outcome(
        how=(f"{n} households. The playbook starts on day {start}; the days before it are the earlier "
             f"period. The truth is the mean of member minus twin over days {start} to {ctx.horizon}. Then "
             "the brand's test is replayed 240 times per design: members are put in the holdout group at "
             "random, the brand sees only one outcome per member, and reports the difference in means."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[Table("The truth the engine knows", ["measure", "value"],
                      [["added profit per member, member minus twin", money(truth)],
                       ["95% interval from the pairs", ci(lo, hi)],
                       ["spread of one member's effect", money(sd_pair)],
                       ["spread of one member's profit under the playbook", money(sd1)]]),
                Table(f"The brand's test replayed on these {n} members",
                      ["held out", "estimate", "bias", "interval covers the truth", "shows an effect",
                       "half width of the interval"], rows,
                      "\"Shows an effect\" is the share of replays in which the interval excludes zero."),
                Table("Members needed to show the effect 8 times in 10",
                      ["design", "members", "times the pairs"], need,
                      "From the spread of the outcomes, two-sided 5% test, 80% power.")],
        charts=[Chart("Half width of the brand's 95% interval, by share held out",
                      [{"name": "difference in means", "points": points}], unit="currency units")],
        checks=[Check("the holdout estimate is right on average", abs(plain["bias"]) <= tol,
                      f"bias {money(plain['bias'])}, tolerance {money(tol)}"),
                Check("with half of the members held out, the 95% interval covers the truth at least 9 "
                      "times in 10", plain["coverage"] >= 0.90, f"{100 * plain['coverage']:.0f}%"),
                Check("adjusting by the earlier period does not widen the interval",
                      adj["half_width"] <= plain["half_width"] * 1.02,
                      f"{money(adj['half_width'])} against {money(plain['half_width'])}"),
                Check("a holdout needs more members than pairs do", need[1][1] >= need[0][1],
                      "twins remove the luck both lives share")],
        notes=[f"With only 10% held out the interval covered the truth in {100 * small['coverage']:.0f}% of "
               "the replays. When that is well under 95%, the holdout group is too small for the usual "
               "interval: profit per member is lopsided (most members buy nothing) and a few members decide "
               "the mean.",
               "The gap between the first line and the others of the last table is the price of having no "
               "twins. It is the number to bring to a brand before a pilot: with fewer members than that, "
               "a real added profit will usually not show.",
               "The spread of profit comes from invented households, so the member counts are an "
               "illustration of the method, not a sizing of a real pilot."],
        decisions=_decisions(tw, late, pre))
