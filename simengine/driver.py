"""The driver: runs many relationships in rounds and hands their decisions to a backend.

A backend answers a list of decisions with a list of moves. The scripted
backend does it in plain code. The model backend (see `simengine.llm`) renders
each decision as a prompt, looks the answer up in the store or asks a model,
and parses the reply. Each round of the driver is one batch.
"""

from __future__ import annotations

from dataclasses import replace

from .actors.scripted import scripted_move, PERSONAS
from .actors.seller import Silent
from .engine import RunSpec, relationship


class ScriptedBackend:
    """Scripted personas with planted effects. Free, instant, and not evidence about real agents."""
    name = "scripted"
    evidence = "Lab (scripted personas with planted effects; not a finding about real agents)"

    def __init__(self, personas=None):
        self.personas = personas or PERSONAS
        self.calls = 0

    def decide(self, decisions):
        self.calls += len(decisions)
        return [scripted_move(d, persona=self.personas[d.persona]) for d in decisions]

    def describe(self) -> dict:
        return {"backend": self.name, "evidence": self.evidence}


def run_many(specs, backend, chunk: int = 4000, on_round=None):
    """Run relationships to the end. Returns their results in the order of `specs`."""
    results = [None] * len(specs)
    for start in range(0, len(specs), chunk):
        part = specs[start:start + chunk]
        gens = [relationship(s) for s in part]
        waiting = {}
        for i, g in enumerate(gens):
            try:
                waiting[i] = next(g)
            except StopIteration as stop:
                results[start + i] = stop.value
        rounds = 0
        while waiting:
            order = sorted(waiting)
            moves = backend.decide([waiting[i] for i in order])
            rounds += 1
            if on_round:
                on_round(rounds, len(order))
            for i, mv in zip(order, moves):
                try:
                    waiting[i] = gens[i].send(mv)
                except StopIteration as stop:
                    results[start + i] = stop.value
                    del waiting[i]
    return results


def decide_many(decisions, backend):
    """Answer stand-alone decisions (one-shot experiments) in one round."""
    return backend.decide(list(decisions))


def twin_of(spec: RunSpec) -> RunSpec:
    """The same household, market, world and luck, with a seller that stays silent."""
    return replace(spec, policy=Silent(), tag=(spec.tag + "|twin") if spec.tag else "twin", patches=())


def branch_of(spec: RunSpec, day: int, patch: dict, tag: str, rep: int = 0) -> RunSpec:
    """The same run with one thing changed from `day` on.

    Until that day the branch asks exactly what the original asked, so its
    answers replay from the store. From that day it gets its own sample name,
    so repeats of the continuation draw fresh answers.
    """
    patch = dict(patch)
    patch.setdefault("sample", f"{spec.sample}/{tag}/r{rep}")
    return replace(spec, patches=tuple(spec.patches) + ((day, patch),), tag=tag)


class Recording:
    """Wraps a backend and keeps the first decisions and moves of each kind, for examples in a report."""

    def __init__(self, backend, keep: int = 40):
        self.backend, self.keep = backend, keep
        self.seen = {"gatekeep": [], "pick": [], "talk": []}
        self.count = 0

    @property
    def name(self):
        return self.backend.name

    @property
    def evidence(self):
        return self.backend.evidence

    def describe(self):
        return self.backend.describe()

    def decide(self, decisions):
        decisions = list(decisions)
        moves = self.backend.decide(decisions)
        self.count += len(decisions)
        for d, m in zip(decisions, moves):
            if len(self.seen[d.kind]) < self.keep:
                self.seen[d.kind].append((d, m))
        return moves
