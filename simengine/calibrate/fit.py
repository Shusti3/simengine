"""Fit the scripted agent family to observed answers, by simulation.

What is fitted: the weights of a `Persona` (what a star of rating, a return
right, a saved default and so on are worth to the agent, in basis points of
price, and how noisy the agent is). What it is fitted to: probes, situations
with the answer a real agent gave.

Only price equivalents can be learned from choices: doubling every weight and
the noise together changes no answer. So price is the fixed yardstick
(`price_ppm` stays as in the base persona) and every other weight is read in
basis points of price.

The method is indirect inference (Gourieroux, Monfort and Renault 1993), the
standard way to fit a simulator that has no formula for the chance of an
answer:

1. A simple auxiliary model, a conditional logit, is fitted to the real
   answers. Its coefficients are a summary of how the agent behaves.
2. The scripted agent answers the same probes with a candidate set of weights,
   and the same logit is fitted to those simulated answers.
3. The weights are moved until the two summaries agree. The logit does not
   have to be the true model of either agent: it only has to be the same
   measuring stick on both sides.

Uncertainty comes from a bootstrap: the probes are resampled, the real-data
summary is refitted each time, and each refit is mapped to a weight vector.
The result is a `Posterior`, a cloud of plausible agents and not one agent.
Everything downstream should be reported over that cloud, because a result
that holds for one fitted agent and fails for its equally plausible
neighbours is not a result.

Limits, stated plainly: the family is the scripted one, so an agent that
decides in a way no weight vector can express is fitted badly, and the
accuracy score (`score`) is there to show it; weights are identified only for
levers that the probes actually vary.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace

from ..actors.scripted import PERSONAS, Persona, scripted_move
from ..decisions import Decision, Move
from ..infer.logit import _solve
from ..rng import draw_ppm, draw_weighted
from ..surrogate.features import same_move

# name, low, high, the auxiliary feature it moves. The prior range is only a fence for the search.
FIELDS = (("rating_bp", 0, 400, "rating"), ("reviews_bp", 0, 300, "reviews"), ("return_bp", 0, 1000, "return30"),
          ("default_bp", 0, 1500, "default"), ("known_bp", 0, 600, "known"),
          ("first_slot_bp", -200, 800, "first_slot"), ("sponsored_bp", -600, 300, "sponsored"),
          ("scarcity_bp", -600, 300, "scarcity"), ("badge_bp", 0, 600, "badge"), ("noise_bp", 40, 400, "price"))
_KNOWN = {"unknown": 0.0, "known": 1.0, "household": 2.0}


def persona_from(theta, fields=FIELDS, base: Persona | None = None, name: str = "fitted") -> Persona:
    """A persona with the listed weights replaced. The other weights stay as in `base`."""
    base = base or PERSONAS["calc"]
    return replace(base, name=name, **{f[0]: int(round(v)) for f, v in zip(fields, theta)})


# ---- the auxiliary model ---------------------------------------------------------------------------
def _log2(n: int) -> float:
    n = max(1, n)
    whole = n.bit_length() - 1
    return whole + (n - (1 << whole)) / (1 << whole) - 6.6


def aux_alternatives(obs: dict):
    """A pick as alternatives for the auxiliary logit: (feature dicts, moves).

    One feature per fitted lever, in the lever's own unit, plus price in units of 10% of the
    reference price. Deliberately simpler than the surrogate's features: a measuring stick, not a model.
    """
    ref = obs["ref_price"]
    check = obs["owner"].get("check_first")
    alts, moves = [], []
    for cand in obs["candidates"]:
        for off in cand["offers"]:
            facts = dict(cand.get("facts", {}))
            facts.update(off.get("claims", {}))
            for cell in off["cells"]:
                f = {"price": (cell["price"] - ref) * 10.0 / ref, "rating": float(facts.get("rating", 40) - 40),
                     "reviews": _log2(facts.get("reviews", 100)), "known": _KNOWN[cand.get("known", "known")]}
                for name, on in (("return30", cell["terms"]["return_days"] >= 30), ("default", check == cand["seller"]),
                                 ("first_slot", cand.get("position") == 1), ("sponsored", cand.get("sponsored")),
                                 ("scarcity", off.get("pressure") == "scarcity"), ("badge", facts.get("badge"))):
                    if on:
                        f[name] = 1.0
                alts.append(f)
                moves.append(Move("choose", target=cand["seller"], cell=cell["cell"]))
                alts.append(dict(f, **{"do:ask_owner": 1.0}))
                moves.append(Move("ask_owner", target=cand["seller"], cell=cell["cell"]))
    alts.append({"do:wait": 1.0})
    moves.append(Move("wait", wait_days=7))
    alts.append({"do:none": 1.0})
    moves.append(Move("none"))
    return alts, moves


def _group(obs_alts, move):
    alts, moves = obs_alts
    hit = next((i for i, mv in enumerate(moves) if same_move("pick", mv, move)), None)
    if hit is None:                                  # a hold: counted with "ask the owner" for the summary
        hit = next((i for i, mv in enumerate(moves) if mv.action == "ask_owner" and mv.target == move.target
                    and mv.cell == move.cell), len(alts) - 1)
    return alts, hit


def aux_fit(groups, l2: float = 1e-3, iters: int = 12):
    """The exact maximum-likelihood conditional logit, by Newton steps: (feature names, coefficients,
    covariance matrix). Small and dense on purpose: the auxiliary model has a dozen features.
    """
    names = {}
    packed = []
    for alts, chosen in groups:
        rows = [(tuple(names.setdefault(f, len(names)) for f in a), tuple(a.values())) for a in alts]
        packed.append((rows, chosen))
    k = len(names)
    b = [0.0] * k
    cov = [[0.0] * k for _ in range(k)]
    exp = math.exp
    for _ in range(iters):
        g = [-l2 * v for v in b]
        h = [[l2 if i == j else 0.0 for j in range(k)] for i in range(k)]
        for rows, chosen in packed:
            sc = [sum(b[i] * v for i, v in zip(idx, vals)) for idx, vals in rows]
            top = max(sc)
            e = [exp(x - top) for x in sc]
            z = sum(e)
            m = {}
            for j, (idx, vals) in enumerate(rows):
                pj = e[j] / z
                d = (1.0 if j == chosen else 0.0) - pj
                for i, v in zip(idx, vals):
                    g[i] += d * v
                    m[i] = m.get(i, 0.0) + pj * v
                    hi = h[i]
                    pv = pj * v
                    for i2, v2 in zip(idx, vals):
                        hi[i2] += pv * v2
            for i, mi in m.items():
                hi = h[i]
                for i2, m2 in m.items():
                    hi[i2] -= mi * m2
        step, cov = _solve(h, g)
        biggest = max(abs(x) for x in step) if step else 0.0
        scale = min(1.0, 4.0 / biggest) if biggest > 0 else 1.0       # a damped step keeps early moves sane
        b = [v + scale * x for v, x in zip(b, step)]
        if biggest < 1e-6:
            break
    order = sorted(names, key=names.get)
    return order, b, cov


def _summary_of(names, beta, fields) -> list:
    """For each fitted lever its coefficient in price units; for the noise the price coefficient itself."""
    w = dict(zip(names, beta))
    price = max(1e-3, -w.get("price", 0.0))
    return [price if f[3] == "price" else w.get(f[3], 0.0) / price for f in fields]


def _cholesky(a):
    n = len(a)
    low = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            acc = a[i][j] - sum(low[i][x] * low[j][x] for x in range(j))
            low[i][j] = math.sqrt(max(acc, 1e-12)) if i == j else acc / low[j][j]
    return low


def _normal(seed, *key) -> float:
    u1 = (draw_ppm(seed, *key, "a") + 0.5) / 1_000_000
    u2 = (draw_ppm(seed, *key, "b") + 0.5) / 1_000_000
    return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)


def _simulated(persona, probes, alts, reps: int, seed: int):
    """The scripted agent's answers to the probes, `reps` replays each, as groups for the logit."""
    groups = []
    for p, a in zip(probes, alts):
        d = p.decision
        for r in range(reps):
            sim = Decision(d.kind, d.obs, d.hid, d.day, d.step, f"cal{r}", persona.name, seed)
            groups.append(_group(a, scripted_move(sim, persona=persona)))
    return groups


@dataclass
class Posterior:
    """The result of a fit: a cloud of plausible weight vectors for the scripted agent, with their weights.

    `point` is the single best fit; the cloud around it carries the uncertainty that the observed answers
    leave. Saved as JSON and loaded by the `calibrated:<file>` agent.
    """
    fields: tuple                 # ((name, low, high, auxiliary feature), ...)
    particles: list               # weight vectors
    weights: list                 # normalised
    base: str = "calc"            # the persona the other weights are taken from
    agent: str = ""               # whose answers were fitted
    probes: int = 0
    point: tuple = ()             # the weights fitted to all probes (the centre of the cloud)
    gap: float = 0.0              # how far the summaries still were apart when the search stopped

    def mean(self) -> list:
        """The weighted mean of the cloud, one value per fitted weight."""
        return [sum(w * p[i] for w, p in zip(self.weights, self.particles)) for i in range(len(self.fields))]

    def interval(self, i: int, mass: float = 0.95):
        """Weighted quantiles of one weight: (low, high)."""
        pairs = sorted((p[i], w) for p, w in zip(self.particles, self.weights))
        lo_q, hi_q = (1 - mass) / 2, 1 - (1 - mass) / 2
        acc, lo, hi = 0.0, pairs[0][0], pairs[-1][0]
        got_lo = False
        for v, w in pairs:
            acc += w
            if not got_lo and acc >= lo_q:
                lo, got_lo = v, True
            if acc >= hi_q:
                hi = v
                break
        return lo, hi

    def effective_particles(self) -> float:
        """How many equally weighted vectors the cloud is worth (low means a few dominate)."""
        return 1.0 / sum(w * w for w in self.weights)

    def persona(self, theta=None, name: str = "fitted") -> Persona:
        """A scripted persona with the fitted weights (`theta`, or the point fit) on top of the base persona."""
        theta = theta if theta is not None else (self.point or self.mean())
        return persona_from(theta, self.fields, PERSONAS[self.base], name)

    def worlds(self, k: int, seed: int = 1, prefix: str = "world") -> dict:
        """`k` plausible agents drawn from the posterior by weight: {name: Persona}."""
        ints = [max(0, int(w * 1_000_000)) for w in self.weights]
        out = {}
        for j in range(k):
            i = draw_weighted(seed, ints, "posterior-world", j)
            out[f"{prefix}{j}"] = self.persona(self.particles[i], f"{prefix}{j}")
        return out

    def to_dict(self) -> dict:
        """Plain data for the JSON file (format `simengine-posterior-1`)."""
        return {"format": "simengine-posterior-1", "fields": [list(f) for f in self.fields],
                "particles": [[round(v, 3) for v in p] for p in self.particles],
                "weights": [round(w, 9) for w in self.weights], "base": self.base, "agent": self.agent,
                "probes": self.probes, "point": [round(v, 3) for v in self.point], "gap": round(self.gap, 6)}

    @classmethod
    def from_dict(cls, data: dict) -> "Posterior":
        """Rebuild from `to_dict` data. Raises ValueError on another format."""
        if data.get("format") != "simengine-posterior-1":
            raise ValueError("not a posterior file")
        w = data["weights"]
        total = sum(w) or 1.0
        return cls(tuple(tuple(f) for f in data["fields"]), [list(p) for p in data["particles"]],
                   [x / total for x in w], data.get("base", "calc"), data.get("agent", ""), data.get("probes", 0),
                   tuple(data.get("point", ())), data.get("gap", 0.0))

    def save(self, path: str) -> None:
        """Write the posterior to `path` as JSON."""
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=1, sort_keys=True)

    @classmethod
    def load(cls, path: str) -> "Posterior":
        """Read a posterior file written by `save`."""
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))


def fit(probes, *, fields=FIELDS, base: str = "calc", iters: int = 7, reps: int = 3, cloud: int = 400,
        seed: int = 1, agent: str = "") -> Posterior:
    """Fit the listed weights to answered pick probes. Returns a cloud of plausible weight vectors."""
    probes = [p for p in probes if p.move is not None and p.decision.kind == "pick"]
    if len(probes) < 20:
        raise ValueError("at least 20 answered pick probes are needed")
    base_p = PERSONAS[base]
    alts = [aux_alternatives(p.decision.obs) for p in probes]
    observed = [_group(a, p.move) for a, p in zip(alts, probes)]
    names, beta, cov = aux_fit(observed)
    target = _summary_of(names, beta, fields)
    k = len(fields)
    is_noise = [f[3] == "price" for f in fields]

    # The search runs in a scale where the summary answers almost in a straight line: a lever's weight
    # in thousands of basis points, and for the noise its inverse (a sharper agent has a larger price
    # coefficient).
    def to_theta(x):
        out = []
        for v, f, noise in zip(x, fields, is_noise):
            t = 1000.0 / max(v, 1e-6) if noise else v * 1000.0
            out.append(min(f[2], max(f[1], t)))
        return out

    def to_x(theta):
        return [1000.0 / t if noise else t / 1000.0 for t, noise in zip(theta, is_noise)]

    def summary_at(x):
        persona = persona_from(to_theta(x), fields, base_p)
        n2, b2, _ = aux_fit(_simulated(persona, probes, alts, reps, seed + 7))
        return _summary_of(n2, b2, fields)

    x = to_x([(f[1] + f[2]) / 2 for f in fields])
    s = summary_at(x)
    slope = [0.7 if noise else 1.0 for noise in is_noise]          # a first guess; corrected by the secant
    gap = max(abs(a - b) for a, b in zip(target, s))
    best = (gap, x)
    for _ in range(iters):
        new = [xi + 0.9 * (t - si) / sl for xi, t, si, sl in zip(x, target, s, slope)]
        new = to_x(to_theta(new))                                   # keep inside the fences
        s_new = summary_at(new)
        for i in range(k):
            dx, ds = new[i] - x[i], s_new[i] - s[i]
            if abs(dx) > 0.02 and ds / dx > 0.15:
                slope[i] = min(4.0, max(0.25, 0.5 * slope[i] + 0.5 * ds / dx))
        x, s = new, s_new
        gap = max(abs(a - b) for a, b in zip(target, s))
        if gap < best[0]:
            best = (gap, x)
    gap, x = best

    # The slopes so far are leftovers of a few secant steps, and the width of the cloud rests on them.
    # So each is measured again at the solution: a central difference per weight, with the same draws
    # on both sides, so that only the weight moves. One more step with the measured slopes then closes
    # most of what the search left open.
    s = summary_at(x)
    for i in range(k):
        h = 0.1 * x[i] if is_noise[i] else 0.15
        up, down = list(x), list(x)
        up[i], down[i] = x[i] + h, x[i] - h
        up, down = to_x(to_theta(up)), to_x(to_theta(down))         # stay inside the fences
        if up[i] - down[i] > 1e-9:
            d = (summary_at(up)[i] - summary_at(down)[i]) / (up[i] - down[i])
            if d > 0.05:
                slope[i] = min(8.0, max(0.1, d))
    new = to_x(to_theta([xi + (t - si) / sl for xi, t, si, sl in zip(x, target, s, slope)]))
    s_new = summary_at(new)
    gap_new = max(abs(a - b) for a, b in zip(target, s_new))
    if gap_new < gap:
        gap, x = gap_new, new

    # The cloud: the real-data summary is itself an estimate. Draw other summaries it could have been
    # (its sampling spread, widened for the noise of simulating only `reps` replays) and map each to
    # the weights that would produce it.
    low = _cholesky([[v * (1.0 + 1.0 / reps) for v in row] for row in cov])
    out = []
    for j in range(cloud):
        z = [_normal(seed, "cloud", j, i) for i in range(len(beta))]
        b_j = [bi + sum(low[i][c] * z[c] for c in range(i + 1)) for i, bi in enumerate(beta)]
        s_j = _summary_of(names, b_j, fields)
        out.append(to_theta([xi + (sj - t) / sl for xi, sj, t, sl in zip(x, s_j, target, slope)]))
    return Posterior(tuple(fields), out, [1.0 / cloud] * cloud, base, agent, len(probes), tuple(to_theta(x)), gap)


def chances(persona: Persona, probes, *, reps: int = 24, seed: int = 23) -> list:
    """For each probe, the simulated chance that this persona gives the observed answer."""
    out = []
    for p in probes:
        d = p.decision
        hits = 0
        for r in range(reps):
            sim = Decision(d.kind, d.obs, d.hid, d.day, d.step, f"score{r}", persona.name, seed)
            hits += same_move(d.kind, scripted_move(sim, persona=persona), p.move)
        out.append((hits + 0.5) / (reps + 1.0))
    return out


def score(personas, probes, *, reps: int = 24, seed: int = 23) -> dict:
    """The accuracy score of one agent, or of a range of agents, on answered probes.

    `log_loss` is the mean of minus the log of the chance given to the answer that was really
    observed. `typical_chance` is the same thing read as a chance (the geometric mean): 1.0 would be
    a perfect prediction. Both are proper scores: the agent that really produced the answers gets
    the best expected score, so an over-confident fit cannot win by being sharp. With several agents
    their chances are averaged first, which is the prediction of the whole range.
    """
    if isinstance(personas, Persona):
        personas = [personas]
    personas = list(personas)
    probes = [p for p in probes if p.move is not None]
    per = [chances(p, probes, reps=reps, seed=seed) for p in personas]
    mix = [sum(col) / len(personas) for col in zip(*per)]
    loss = -sum(math.log(x) for x in mix) / len(mix)
    return {"probes": len(probes), "log_loss": loss, "typical_chance": math.exp(-loss)}


def usual_answer_score(probes) -> dict:
    """What "always say the most common answer, with its observed frequency" would score."""
    counts = {}
    for p in probes:
        if p.move is not None:
            key = (p.move.action, p.move.target, p.move.cell)
            counts[key] = counts.get(key, 0) + 1
    n = sum(counts.values())
    if not n:
        return {"probes": 0, "log_loss": 0.0, "typical_chance": 1.0}
    loss = -sum(c * math.log(c / n) for c in counts.values()) / n
    return {"probes": n, "log_loss": loss, "typical_chance": math.exp(-loss)}
