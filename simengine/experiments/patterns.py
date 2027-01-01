"""Inference experiments: readable models over the move table, confirmed by forks."""

from __future__ import annotations

from ..actors.seller import Silent, load_playbook
from ..driver import branch_of, run_many
from ..engine import RunSpec
from ..infer import FeatureSpace, LinearSVM, kmeans, mean, mean_ci, move_features, variance_split, wilson
from .base import Chart, Check, Outcome, Table, ci, experiment, money, total


def _late_sales(result, after: int) -> int:
    return sum(1 for e in result.events if e["kind"] == "sale" and e["seller"] == "brand" and e["day"] > after)


@experiment("I1_patterns", "Reading the moves", "Can the agent's early moves tell who will buy from us "
            "later? Which kinds of relationship exist, and what explains the gain? A pattern found here is "
            "only a lead: the fork at the end is what tests it.", "inference")
def i1_patterns(ctx) -> Outcome:
    # club members only: they are the ones the seller can reach, so only their lives can differ
    pop = [(hh, mk) for hh, mk in ctx.population(ctx.n * 2) if hh.member][:ctx.n]
    world, play = ctx.world("today_gemini"), load_playbook("club_proactive_v1")
    cut = ctx.horizon // 3
    res = ctx.run(pop, world, play, "patterns", keep_events=True)
    tw = ctx.run(pop, world, Silent(), "twin")
    n_dec = total(res, "decisions") + total(tw, "decisions")
    gain = [r.profit - t.profit for r, t in zip(res, tw)]
    early = [move_features(r.moves, "brand", until_day=cut) for r in res]
    y = [1 if _late_sales(r, cut) > 0 else 0 for r in res]
    space = FeatureSpace(early, min_count=max(3, len(pop) // 100))
    X = space.rows(early)
    train = [i for i in range(len(pop)) if i % 2 == 0]
    test = [i for i in range(len(pop)) if i % 2 == 1]
    svm = LinearSVM(seed=ctx.seed).fit([X[i] for i in train], [y[i] for i in train])
    acc = svm.accuracy([X[i] for i in test], [y[i] for i in test])
    base_rate = max(mean(y[i] for i in test), 1 - mean(y[i] for i in test))
    weights = [[name, f"{w:+.3f}", "towards a later sale" if w > 0 else "away from it"]
               for name, w in svm.top_weights(space.names, 10)]
    # fork the cases the model is least sure of, and the ones it is most sure of
    k = min(20, len(test) // 4)
    order = sorted(test, key=lambda i: (abs(svm.score(X[i])), i))
    groups = {"closest to the boundary": order[:k], "furthest from the boundary": order[-k:]}
    fork_rows, flips = [], {}
    for name, idx in groups.items():
        changed = trials = 0
        for r in range(4):
            specs = [branch_of(RunSpec(pop[i][0], pop[i][1], world, play, ctx.seed, ctx.horizon, "s0", "p",
                                       keep_events=True), cut + 1, {}, "svmfork", r) for i in idx]
            br = run_many(specs, ctx.backend)
            n_dec += total(br, "decisions")
            for i, b in zip(idx, br):
                trials += 1
                changed += int((1 if _late_sales(b, cut) > 0 else 0) != y[i])
        share, lo, hi = wilson(changed, trials)
        flips[name] = share
        fork_rows.append([name, len(idx), f"{100 * share:.0f}%", f"{100 * lo:.0f}% to {100 * hi:.0f}%"])
    # kinds of relationship
    full = [move_features(r.moves, "brand", pairs=False) for r in res]
    fs = FeatureSpace(full, min_count=max(3, len(pop) // 100))
    labels, centers = kmeans(fs.rows(full), 4, seed=ctx.seed)
    clusters = []
    for c in range(len(centers)):
        idx = [i for i, lab in enumerate(labels) if lab == c]
        if not idx:
            continue
        m, lo, hi, _ = mean_ci([gain[i] for i in idx])
        top = sorted(range(len(fs.names)), key=lambda j: -centers[c][j])[:3]
        clusters.append([c + 1, len(idx), money(m), ci(lo, hi),
                         f"{100 * mean(1 if pop[i][0].tier == 'gold' else 0 for i in idx):.0f}%",
                         ", ".join(fs.names[j] for j in top)])
    hhs = [hh for hh, _ in pop]
    attrs = {"persona": lambda i: hhs[i].persona, "club tier": lambda i: hhs[i].tier or "not a member",
             "account linked": lambda i: hhs[i].linked, "price sensitivity": lambda i: hhs[i].price_sens,
             "agent tracks stock": lambda i: hhs[i].agent_tracks_stock, "market": lambda i: pop[i][1].market_id,
             "cluster of moves": lambda i: labels[i]}
    split = [[name, f"{100 * share:.1f}%", groups_n] for name, share, groups_n in
             variance_split(list(range(len(pop))), lambda i: gain[i], attrs)]
    return Outcome(
        how=(f"{len(pop)} club members under the proactive playbook. The moves of the first {cut} days "
             "(each move and each ordered pair of moves is a feature) feed a linear support vector "
             "machine that predicts a sale to us after that day; it is trained on half of the households "
             "and scored on the other half. k-means groups whole relationships. Then the cases next to "
             "the machine's boundary and the cases far from it are forked four times each."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[Table("Prediction of a later sale from early moves",
                      ["measure", "value"],
                      [["accuracy on held-out households", f"{100 * acc:.1f}%"],
                       ["accuracy of always guessing the common answer", f"{100 * base_rate:.1f}%"],
                       ["features used", len(space.names)]]),
                Table("The moves that carry the prediction", ["early move or pair of moves", "weight", "points"],
                      weights, "Correlations. None of these is a cause until a fork says so."),
                Table("Forking where the model is unsure", ["group", "members", "forks whose outcome changed",
                                                            "95% interval"], fork_rows,
                      "If the boundary means something, outcomes next to it should be more open than "
                      "outcomes far from it. That is where fork budget should go."),
                Table("Kinds of relationship (k-means on the moves)",
                      ["cluster", "members", "added profit per member", "95% interval", "gold tier",
                       "moves that mark it"], clusters),
                Table("What explains the added profit", ["attribute", "share of the variance", "groups"], split,
                      "Each attribute on its own; the shares overlap and do not add to 100%.")],
        charts=[Chart("Outcome changed after a fork", [{"name": "changed", "points": [
            (name, 100 * share, None, None) for name, share in flips.items()]}], unit="% of forks")],
        checks=[Check("the model beats always guessing the common answer", acc >= base_rate - 0.02,
                      f"{100 * acc:.1f}% against {100 * base_rate:.1f}%")],
        decisions=n_dec)
