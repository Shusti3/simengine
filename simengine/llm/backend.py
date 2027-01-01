"""The model backend: decisions in, moves out, through prompts, the store and a client."""

from __future__ import annotations

from ..decisions import fallback, normalize
from .clients import Request
from .parse import extract_json
from .prompts import render, repair_note
from .store import AnswerStore, request_key


class SpendCapReached(RuntimeError):
    """The next round would pass the spend cap. Answers so far are in the store; raise the cap to resume."""


class ModelBackend:
    def __init__(self, client, store: AnswerStore | None = None, *, cap_nano: int | None = None,
                 repair: bool = True, chunk: int = 200):
        self.client = client
        self.store = store or AnswerStore()
        self.cap_nano = cap_nano
        self.repair = repair
        self.chunk = chunk
        self.name = f"{client.provider}:{client.model}"
        self.stats = dict(asked=0, from_store=0, sent=0, repaired=0, invalid=0, refusals=0, errors=0,
                          served_by_other=0, tokens_in=0, tokens_out=0, cost_nano=0, cost_unknown=0)
        if cap_nano is not None and client.price() is None:
            raise ValueError(f"no price is known for {client.model}: pass price_in and price_out to use a cap")

    @property
    def evidence(self) -> str:
        if self.client.provider == "stand-in":
            return "Stand-in (a scripted persona behind the model path; not a finding about real agents)"
        return (f"Lab ({self.client.model} answering invented situations through the API; "
                "not a live shopping agent, not a general fact)")

    def describe(self) -> dict:
        return {"backend": self.name, "evidence": self.evidence, **self.stats,
                "store": self.store.path, "answers_in_store": self.store.count()}

    # ---- sending, with the store in front and the cap checked before every chunk ----------------
    def _estimate(self, reqs) -> int:
        p_in, p_out = self.client.price() or (0, 0)
        sent = max(1, self.stats["sent"])
        out_each = self.stats["tokens_out"] // sent if self.stats["sent"] else 300
        est = sum((len(r.system) + len(r.user)) // 3 * p_in + out_each * p_out for r in reqs)
        return est // 2 if getattr(self.client, "batch", False) else est

    def _fetch(self, reqs):
        """Answers for requests, as rows (text, served_by, stop). Unknown ones are sent to the client."""
        got, missing, seen = {}, [], set()
        for r in reqs:
            row = self.store.get(r.key)
            if row is not None:
                got[r.key] = row[:3]
                self.stats["from_store"] += 1
            elif r.key not in seen:
                seen.add(r.key)
                missing.append(r)
        for i in range(0, len(missing), self.chunk):
            part = missing[i:i + self.chunk]
            if self.cap_nano is not None:
                spent = self.store.spent_nano(self.client.model)
                if spent + self._estimate(part) > self.cap_nano:
                    raise SpendCapReached(
                        f"spent {spent} nano-dollars on {self.client.model}; the next {len(part)} requests "
                        f"would pass the cap of {self.cap_nano}. Stored answers are kept; raise the cap to resume.")
            for r, a in zip(part, self.client.complete_many(part, self.store)):
                self.stats["sent"] += 1
                self.stats["tokens_in"] += a.tokens_in
                self.stats["tokens_out"] += a.tokens_out
                if a.cost_nano is None:
                    self.stats["cost_unknown"] += 1
                else:
                    self.stats["cost_nano"] += a.cost_nano
                if a.stop.startswith("error"):
                    self.stats["errors"] += 1          # not stored: the next run asks again
                else:
                    self.store.put(r.key, self.client.model, r.kind, a.text, a.served_by, a.stop,
                                   a.tokens_in, a.tokens_out, a.cost_nano or 0, r.user)
                got[r.key] = (a.text, a.served_by, a.stop)
        return got

    def _request(self, d, user=None) -> Request:
        system, base_user = render(d.kind, d.obs)
        user = user or base_user
        # One call per decision event. The same household meeting the same situation on another day is
        # a new event and gets a fresh answer, as it would from a live model. A twin and a fork meet the
        # same event on the same day, so they share the answer (and a fork's past costs nothing).
        key = request_key(self.client.model, self.client.params(), system, user,
                          f"{d.sample}|{d.hid}|{d.day}|{d.step}")
        return Request(key, system, user, d.kind, {"hid": d.hid, "day": d.day, "step": d.step,
                                                   "sample": d.sample, "persona": d.persona, "seed": d.seed})

    def _read(self, d, row):
        """(move or None, why it failed)."""
        text, served_by, stop = row
        if stop == "refusal":
            return None, "refusal"
        if stop.startswith("error"):
            return None, stop
        raw = extract_json(text)
        if raw is None:
            return None, "no JSON object was found"
        mv = normalize(d.kind, raw, d.obs)
        return (mv, "") if mv.valid else (None, mv.reason)

    def decide(self, decisions):
        decisions = list(decisions)
        self.stats["asked"] += len(decisions)
        reqs = [self._request(d) for d in decisions]
        got = self._fetch(reqs)
        moves, retry = [None] * len(decisions), []
        for i, (d, r) in enumerate(zip(decisions, reqs)):
            row = got[r.key]
            if row[1] and row[1] != self.client.model:
                self.stats["served_by_other"] += 1
            mv, why = self._read(d, row)
            if mv is not None:
                moves[i] = mv
            elif why == "refusal":
                self.stats["refusals"] += 1
                moves[i] = fallback(d.kind, d.obs, "refusal")
            elif why.startswith("error") or not self.repair:
                moves[i] = fallback(d.kind, d.obs, why)
            else:
                retry.append((i, self._request(d, repair_note(r.user, why))))
        if retry:
            got2 = self._fetch([r for _, r in retry])
            for i, r in retry:
                self.stats["repaired"] += 1
                mv, why = self._read(decisions[i], got2[r.key])
                moves[i] = mv if mv is not None else fallback(decisions[i].kind, decisions[i].obs, why)
        self.stats["invalid"] += sum(1 for m in moves if not m.valid)
        return moves


class PanelBackend:
    """Several agents side by side: each household's `persona` names the backend that answers for it.

    With real models this makes every model its own audience, which is what the
    published work says they are.
    """

    def __init__(self, backends: dict):
        self.backends = dict(backends)
        self.name = "panel:" + ",".join(sorted(self.backends))

    @property
    def evidence(self) -> str:
        return "; ".join(sorted({b.evidence for b in self.backends.values()}))

    def describe(self) -> dict:
        return {"backend": self.name, "evidence": self.evidence,
                "members": {k: b.describe() for k, b in self.backends.items()}}

    def decide(self, decisions):
        decisions = list(decisions)
        moves = [None] * len(decisions)
        groups = {}
        for i, d in enumerate(decisions):
            groups.setdefault(d.persona, []).append(i)
        for name, idx in groups.items():
            for i, mv in zip(idx, self.backends[name].decide([decisions[i] for i in idx])):
                moves[i] = mv
        return moves
