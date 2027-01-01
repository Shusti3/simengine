"""Calibration to observed answers, and the engine's accuracy score.

K1 takes answers that an agent gave to fixed situations (probes), fits the
scripted agent family to them by simulation, and then judges the fit on
probes that were held back. With scripted agents the "real" agent is a hidden
persona whose weights the fitter never sees, so the experiment checks that
the method recovers a known truth. With real models the probes are answered
by the first model of the run, and the experiment says how well the cheap
scripted family can imitate it.
"""

from __future__ import annotations

from dataclasses import replace

from ..actors.scripted import PERSONAS
from ..actors.seller import Silent, load_playbook
from ..calibrate import FIELDS, answer, design, fit, score, usual_answer_score
from ..driver import ScriptedBackend, run_many
from ..engine import RunSpec
from ..infer import mean, mean_ci
from ..rng import draw_int
from ..world import make_household, make_market
from .base import Chart, Check, Outcome, Table, ci, experiment, money, total


def hidden_persona(seed: int):
    """An agent whose weights are drawn by the seed, inside the fences of the search, away from
    every named persona. The fitter is never shown it."""
    vals = {}
    for name, lo, hi, _ in FIELDS:
        span = hi - lo
        vals[name] = draw_int(seed, lo + span // 5, hi - span // 5, "hidden", name)
    return replace(PERSONAS["calc"], name="hidden", **vals)


def _lift(ctx, world, policy, backend, agent: str, n: int):
    """Added profit per member when every household's agent is `agent`: (lifts, decisions)."""
    mks = [make_market(ctx.seed, ctx.category, m) for m in range(ctx.markets)]
    pop = [(make_household(ctx.seed, i, ctx.category, personas=(agent,), sponsors=mks[i % len(mks)].sponsors),
            mks[i % len(mks)]) for i in range(n)]
    specs = [RunSpec(hh, mk, world, policy, ctx.seed, ctx.horizon, "s0", "play") for hh, mk in pop]
    specs += [RunSpec(hh, mk, world, Silent(), ctx.seed, ctx.horizon, "s0", "twin") for hh, mk in pop]
    res = run_many(specs, backend)
    return [a.profit - b.profit for a, b in zip(res[:n], res[n:])], total(res, "decisions")


@experiment("K1_calibrate", "Fitting the engine to observed answers, with an accuracy score", "Given answers "
            "that an agent really gave to fixed situations, can the engine's own agents be fitted to them, "
            "how sure is the fit, and how well does the fitted engine predict answers it was not shown?",
            "learning")
def k1_calibrate(ctx) -> Outcome:
    """K1: fit the scripted agent to a hidden persona's answers and score the fit on held-back probes."""
    # A fixed number of probes, whatever `--n` is. Measured over 20 hidden agents: with 400 probes the
    # fitted agent predicted held-back answers better than the unfitted default every time, with 150
    # probes in 17 of 20. Fewer probes would make this experiment a coin toss, not a check.
    n_fit, n_held = 400, 200
    if ctx.planted:
        hidden = hidden_persona(ctx.seed)
        agent, source = "hidden", ScriptedBackend({"hidden": hidden})
        who = "a hidden scripted agent whose weights the fitter never sees"
    else:
        hidden = None
        agent, source = ctx.personas[0], ctx.backend
        who = f"the agent {agent}"
    probes = answer(design(n_fit, agent=agent, seed=ctx.seed, category=ctx.category), source)
    held = answer(design(n_held, agent=agent, seed=ctx.seed, category=ctx.category, start=100_000), source)
    post = fit(probes, seed=ctx.seed, agent=agent)
    fitted = post.persona()
    worlds = post.worlds(4, seed=ctx.seed)

    weight_rows, inside = [], 0
    for i, f in enumerate(post.fields):
        lo, hi = post.interval(i)
        row = [f[0], f"{post.point[i]:.0f}", f"{lo:.0f} to {hi:.0f}"]
        if hidden is not None:
            truth = getattr(hidden, f[0])
            ok = lo <= truth <= hi
            inside += ok
            row += [truth, "yes" if ok else "no"]
        weight_rows.append(row)
    cols = ["weight", "fitted", "95% range of plausible agents"]
    if hidden is not None:
        cols += ["the hidden truth", "inside the range"]

    s_fit, s_range = score(fitted, held), score(list(worlds.values()), held)
    s_default, s_usual = score(PERSONAS["calc"], held), usual_answer_score(held)
    score_rows = [["the fitted agent", f"{s_fit['log_loss']:.3f}", f"{100 * s_fit['typical_chance']:.0f}%"],
                  ["the range of plausible agents", f"{s_range['log_loss']:.3f}",
                   f"{100 * s_range['typical_chance']:.0f}%"],
                  ["the engine's default agent, not fitted", f"{s_default['log_loss']:.3f}",
                   f"{100 * s_default['typical_chance']:.0f}%"],
                  ["always the usual answer", f"{s_usual['log_loss']:.3f}", f"{100 * s_usual['typical_chance']:.0f}%"]]
    checks = [Check("the fit ran on every answered probe", post.probes == n_fit, f"{post.probes} probes")]
    s_true = None
    if hidden is not None:
        s_true = score(hidden, held)
        score_rows.append(["the hidden agent itself (the ceiling)", f"{s_true['log_loss']:.3f}",
                           f"{100 * s_true['typical_chance']:.0f}%"])
        checks += [Check("most hidden weights lie inside their range", inside >= 6, f"{inside} of {len(post.fields)}"),
                   Check("the fitted agent predicts held-back answers better than the default agent",
                         s_fit["log_loss"] < s_default["log_loss"],
                         f"{s_fit['log_loss']:.3f} against {s_default['log_loss']:.3f}"),
                   Check("the range of plausible agents predicts held-back answers almost as well as the hidden "
                         "agent itself", s_range["log_loss"] <= s_true["log_loss"] + 0.06,
                         f"{s_range['log_loss']:.3f} against {s_true['log_loss']:.3f}")]

    # the same playbook across plausible agents: the spread is what the fit leaves open
    world_today = ctx.world("today_gemini")
    policy = load_playbook("club_proactive_v1")
    n_pop = max(40, ctx.n // 3)
    decisions = n_fit + n_held
    down_rows, points = [], []
    for name, persona in worlds.items():
        lifts, d = _lift(ctx, world_today, policy, ScriptedBackend({name: persona}), name, n_pop)
        m, lo, hi, _ = mean_ci(lifts)
        down_rows.append([f"plausible agent {name[-1]}", money(m), ci(lo, hi)])
        points.append((f"plausible {name[-1]}", m / 100, lo / 100, hi / 100))
    if hidden is not None:
        lifts, d = _lift(ctx, world_today, policy, source, "hidden", n_pop)
        m, lo, hi, _ = mean_ci(lifts)
        decisions += d
        down_rows.append(["the hidden agent itself", money(m), ci(lo, hi)])
        points.append(("hidden agent", m / 100, lo / 100, hi / 100))
    notes = ["Only price equivalents can be learned from choices, so price is the yardstick and every weight "
             "is in basis points of price.",
             "The method is indirect inference: a simple logit is fitted to the real answers and to the "
             "engine's simulated answers, and the engine's weights are moved until both fits agree. The "
             "range comes from the sampling spread of the real-data fit.",
             f"The search stopped with the two summaries {post.gap:.3f} apart (in units of 10% of price)."]
    if hidden is None:
        notes.append("The last table runs scripted agents fitted to the real one. Its numbers are a "
                     "rehearsal on a fitted stand-in, not a measurement of the real agent.")
    return Outcome(
        how=(f"{n_fit} pick situations were answered by {who}: two stores, a price gap from a fixed grid, "
             f"one lever switched on at a time. The engine's weights were fitted to those answers. {n_held} "
             "further situations were held back and used only for the score."),
        label="exists_today", worlds=[world_today.name],
        tables=[Table("The fitted weights, in basis points of price", cols, weight_rows,
                      "noise_bp is how much the agent's answer wobbles for the same situation."),
                Table("Accuracy score on situations that were held back",
                      ["predictor", "log loss (lower is better)", "typical chance given to the real answer"],
                      score_rows, "The typical chance is the geometric mean, so a confident wrong answer "
                      "costs a lot and an over-confident fit cannot win."),
                Table("The full playbook across the plausible agents", ["agent of every household",
                                                                        "added profit per member", "95% interval"],
                      down_rows, f"{n_pop} households each. The spread between the lines is what the fit "
                      "leaves open.")],
        charts=[Chart("Added profit per member under each plausible agent", [{"name": "agent", "points": points}],
                      unit="currency units")],
        checks=checks, notes=notes, decisions=decisions)
