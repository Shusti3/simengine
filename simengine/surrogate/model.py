"""The surrogate agent: a cheap student trained on a teacher's recorded answers.

The teacher is whatever answers decisions at a cost: a language model, or in
tests a scripted persona. `Tape` records what the teacher was asked and what
it answered. `Surrogate.fit` trains one small conditional logit per agent and
per kind of decision on that record. `SurrogateBackend` then answers decisions
in the teacher's place, for free, with seeded sampling from the student's
probabilities.

A surrogate alone proves nothing: it is a model of a model. It becomes useful
with `simengine.infer.ppi`, which combines many surrogate runs with a few
teacher runs into an estimate whose interval is valid however good or bad the
student is.
"""

from __future__ import annotations

import json

from ..decisions import Move
from ..rng import draw_weighted
from .clogit import CLogit
from .features import (gatekeep_alternatives, gatekeep_signature, pick_alternatives, same_move,
                       talk_alternatives)


class Tape:
    """Wraps a backend and keeps every decision with the move it got."""

    def __init__(self, backend):
        self.backend = backend
        self.pairs = []

    @property
    def name(self):
        """The name of the backend being recorded."""
        return self.backend.name

    @property
    def evidence(self):
        """The evidence level of the backend being recorded."""
        return self.backend.evidence

    def describe(self):
        """The recorded backend's own description."""
        return self.backend.describe()

    def decide(self, decisions):
        """Pass the decisions through and keep every (decision, move) pair."""
        decisions = list(decisions)
        moves = self.backend.decide(decisions)
        self.pairs.extend(zip(decisions, moves))
        return moves


def _median(xs, default):
    xs = sorted(xs)
    return xs[len(xs) // 2] if xs else default


class Surrogate:
    """A cheap student of a recorded agent: one conditional logit per agent and kind of decision.

    Train with `fit`, check with `fidelity`, use through `SurrogateBackend`. A number produced by a
    student alone is not evidence; see `simengine/infer/ppi.py` for the correction.
    """
    def __init__(self):
        self.models = {}          # (agent, kind) -> CLogit
        self.vocab = {}           # agent -> the kinds of gatekeep answer seen in training
        self.wait_days = {}       # agent -> typical wait
        self.counter_bp = {}      # agent -> typical counter, in basis points of the cheapest price
        self.trained_on = {}      # (agent, kind) -> number of decisions

    # ---- alternatives ---------------------------------------------------------------------------
    def _alts(self, d):
        if d.kind == "pick":
            return pick_alternatives(d.obs)
        if d.kind == "gatekeep":
            return gatekeep_alternatives(d.obs, self.vocab.get(d.persona, ()))
        return talk_alternatives(d.obs)

    def knows(self, d) -> bool:
        """Whether the student was trained for this agent and this kind of decision."""
        return (d.persona, d.kind) in self.models

    # ---- training -------------------------------------------------------------------------------
    def fit(self, pairs, *, epochs: int = 10, cap: int = 2500, seed: int = 1) -> "Surrogate":
        """Train on (decision, move) pairs. At most `cap` decisions are used per agent and kind,
        spread evenly over the record."""
        by = {}
        for d, m in pairs:
            by.setdefault((d.persona, d.kind), []).append((d, m))
        for agent in sorted({a for a, _ in by}):
            gate = by.get((agent, "gatekeep"), [])
            counts = {}
            for _, m in gate:
                counts[gatekeep_signature(m)] = counts.get(gatekeep_signature(m), 0) + 1
            self.vocab[agent] = tuple(sorted(counts, key=lambda s: (-counts[s], str(s))))
            picks = by.get((agent, "pick"), [])
            self.wait_days[agent] = _median([m.wait_days for _, m in picks if m.action == "wait"], 7)
            ratios = []
            for d, m in by.get((agent, "talk"), []):
                if m.action == "counter" and m.price:
                    low = min(cell["price"] for c in d.obs["candidates"] for o in c["offers"] for cell in o["cells"])
                    ratios.append(m.price * 10_000 // max(1, low))
            self.counter_bp[agent] = _median(ratios, 10_000)
        for (agent, kind), rows in sorted(by.items()):
            step = max(1, len(rows) // cap)
            groups = []
            for d, m in rows[::step][:cap]:
                alts, moves = self._alts(d)
                hit = next((i for i, mv in enumerate(moves) if same_move(kind, mv, m)), None)
                if hit is not None and len(alts) > 1:
                    groups.append((alts, hit))
            if groups:
                self.models[(agent, kind)] = CLogit().fit(groups, epochs=epochs, seed=seed)
                self.trained_on[(agent, kind)] = len(groups)
        return self

    # ---- answering ------------------------------------------------------------------------------
    def probs(self, d):
        """(probabilities, moves) for one decision."""
        alts, moves = self._alts(d)
        return self.models[(d.persona, d.kind)].probs(alts), moves

    def _finish(self, d, move: Move) -> Move:
        if d.kind == "pick" and move.action == "wait":
            return Move("wait", wait_days=self.wait_days.get(d.persona, 7), reason="surrogate")
        if d.kind == "talk" and move.action == "counter":
            return Move("counter", target=move.target, reason="surrogate",
                        price=max(1, move.price * self.counter_bp.get(d.persona, 10_000) // 10_000))
        return Move(move.action, move.target, move.cell, move.flags, move.save_default, move.compare, move.topic,
                    move.price, move.wait_days, "surrogate")

    def move(self, d) -> Move:
        """The student's answer: one alternative drawn by its probability, with a seeded draw."""
        p, moves = self.probs(d)
        weights = [max(0, int(x * 1_000_000)) for x in p]
        if sum(weights) <= 0:
            weights = [1] * len(weights)
        return self._finish(d, moves[draw_weighted(d.seed, weights, "surrogate", *d.key())])

    def confidence(self, d) -> float:
        """The chance the student gives to its own most likely answer."""
        return max(self.probs(d)[0])

    # ---- how good is the student -------------------------------------------------------------------
    def fidelity(self, pairs) -> dict:
        """Per kind of decision: how often the student's most likely answer is the teacher's answer,
        the chance it gave to the teacher's answer, and the share of the teacher's most common answer
        (what "always guess the usual answer" would score)."""
        out = {}
        common = {}
        for d, m in pairs:
            if not self.knows(d):
                continue
            row = out.setdefault(d.kind, {"n": 0, "agree": 0, "chance": 0.0, "unseen": 0})
            p, moves = self.probs(d)
            row["n"] += 1
            best = max(range(len(p)), key=lambda i: p[i])
            row["agree"] += same_move(d.kind, moves[best], m)
            hit = next((i for i, mv in enumerate(moves) if same_move(d.kind, mv, m)), None)
            row["chance"] += p[hit] if hit is not None else 0.0
            row["unseen"] += hit is None
            sig = (gatekeep_signature(m) if d.kind == "gatekeep" else
                   (m.action, m.target, m.cell) if d.kind == "pick" else (m.action, m.target, m.topic))
            common.setdefault(d.kind, {}).setdefault(sig, 0)
            common[d.kind][sig] += 1
        for kind, row in out.items():
            n = row["n"]
            row["agree"] = row["agree"] / n
            row["chance"] = row["chance"] / n
            row["usual_answer"] = max(common[kind].values()) / n
        return out

    def biased(self, contains: str = "price", scale: float = 0.4) -> "Surrogate":
        """A deliberately wrong copy: every weight whose feature name contains `contains` is scaled.
        Used to show that the corrected estimate stays honest with a bad student."""
        other = Surrogate()
        other.vocab, other.wait_days, other.counter_bp = dict(self.vocab), dict(self.wait_days), dict(self.counter_bp)
        other.trained_on = dict(self.trained_on)
        for key, model in self.models.items():
            copy = CLogit(model.l2)
            copy.w = {f: (w * scale if contains in f else w) for f, w in model.w.items()}
            other.models[key] = copy
        return other

    # ---- files ------------------------------------------------------------------------------------
    def to_dict(self) -> dict:
        """Plain data for the JSON file (format `simengine-surrogate-1`)."""
        return {"format": "simengine-surrogate-1",
                "models": [{"agent": a, "kind": k, "trained_on": self.trained_on.get((a, k), 0),
                            "weights": dict(sorted(m.w.items()))} for (a, k), m in sorted(self.models.items())],
                "vocab": {a: [[s[0], s[1], s[2], list(s[3])] for s in v] for a, v in sorted(self.vocab.items())},
                "wait_days": self.wait_days, "counter_bp": self.counter_bp}

    @classmethod
    def from_dict(cls, data: dict) -> "Surrogate":
        """Rebuild from `to_dict` data. Raises ValueError on another format."""
        if data.get("format") != "simengine-surrogate-1":
            raise ValueError("not a surrogate file")
        s = cls()
        for m in data["models"]:
            model = CLogit()
            model.w = dict(m["weights"])
            s.models[(m["agent"], m["kind"])] = model
            s.trained_on[(m["agent"], m["kind"])] = m.get("trained_on", 0)
        s.vocab = {a: tuple((x[0], bool(x[1]), bool(x[2]), tuple(x[3])) for x in v) for a, v in data["vocab"].items()}
        s.wait_days = dict(data.get("wait_days", {}))
        s.counter_bp = dict(data.get("counter_bp", {}))
        return s

    def save(self, path: str) -> None:
        """Write the student to `path` as JSON."""
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=1, sort_keys=True)

    @classmethod
    def load(cls, path: str) -> "Surrogate":
        """Read a student file written by `save`."""
        with open(path, encoding="utf-8") as fh:
            return cls.from_dict(json.load(fh))

    def agents(self) -> tuple:
        """The agents this student was trained on."""
        return tuple(sorted({a for a, _ in self.models}))


class SurrogateBackend:
    """Answers decisions with the student. With a teacher and `route_below`, a decision on which the
    student's best answer has less than that chance goes to the teacher instead."""
    name = "surrogate"
    evidence = ("Lab (a cheap student of recorded answers; a number from it counts only after the "
                "prediction-powered correction with real answers)")

    def __init__(self, surrogate: Surrogate, teacher=None, route_below: float = 0.0):
        self.surrogate, self.teacher, self.route_below = surrogate, teacher, route_below
        self.stats = {"decisions": 0, "routed": 0}

    def decide(self, decisions):
        """Answer each decision from the student, or from the teacher when the student is unsure or untrained."""
        decisions = list(decisions)
        out = [None] * len(decisions)
        routed = []
        for i, d in enumerate(decisions):
            known = self.surrogate.knows(d)
            if self.teacher is not None and (not known or (self.route_below > 0
                                                            and self.surrogate.confidence(d) < self.route_below)):
                routed.append(i)
            elif not known:
                raise KeyError(f"the surrogate was never trained on {d.kind!r} decisions of agent {d.persona!r}")
            else:
                out[i] = self.surrogate.move(d)
        if routed:
            for i, mv in zip(routed, self.teacher.decide([decisions[i] for i in routed])):
                out[i] = mv
        self.stats["decisions"] += len(decisions)
        self.stats["routed"] += len(routed)
        return out

    def describe(self) -> dict:
        """What the run record keeps about this backend: agents, routing and counters."""
        return {"backend": self.name, "evidence": self.evidence, "agents": list(self.surrogate.agents()),
                "route_below": self.route_below, **self.stats}
