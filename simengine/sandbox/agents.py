"""Who acts inside the sandbox, and the backend that plugs it into the engine.

Two kinds of agent can be put in a session:

`Browser` is a harness with a fixed browsing rule. It searches, opens the
first `open_first` products (all of them when that is None), and then asks
any ordinary backend (scripted personas, a stand-in, a real model through the
prompt path, a calibrated or a surrogate agent) to decide on exactly what was
opened. The decision is carried out with tool calls. It separates two things
that are tangled in a deployed agent: how far it looks, and how it decides on
what it saw.

`ToolAgent` hands the tools to a model and lets the model drive: it decides
what to search, what to open and when to stop. That is the shape of a
deployed agent stack. Its conversations are stored whole, so a run replays
for free and a stopped run resumes.

`SandboxBackend` wraps either one. To the engine it is a backend like any
other: decisions in, moves out. Everything else (the referee, twins, forks,
every experiment) works unchanged on top of it.
"""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import lru_cache
from importlib import resources

from ..llm.backend import SpendCapReached
from ..llm.pricing import dollars
from ..llm.store import AnswerStore, request_key
from .chat import open_chat
from .world import Session, calls_for

OURS = "brand"                   # the id our brand has in every market of this engine


@lru_cache(maxsize=None)
def system_prompt() -> str:
    """The tool agent's instructions, read from `simengine/prompts/sandbox.txt`."""
    return resources.files("simengine").joinpath("prompts", "sandbox.txt").read_text(encoding="utf-8").strip()


TASK = {
    "pick": "Find what the owner needs and end the turn: complete a checkout, hold one, hand one to the "
            "owner, wait, or leave.",
    "talk": "Before choosing you may put one question or one counter-offer to one seller, or proceed to the "
            "choice.",
    "gatekeep": "A seller sent a message. Decide what happens to it: drop it, file it, show it to the owner, "
                "act on it, or mute the sender.",
}


def first_message(session: Session) -> str:
    """The first user message of a session: the task for this kind of decision, then the briefing.

    It holds only what the agent is told up front; everything else has to be looked up with the tools.
    """
    return (TASK[session.kind] + "\n\nBriefing:\n"
            + json.dumps(session.briefing, sort_keys=True, ensure_ascii=False, indent=1))


# ---- a harness that browses by rule -----------------------------------------------------------------
class Browser:
    """A harness that looks by a fixed rule and lets an ordinary backend decide.

    It lists the catalog (or the inbox), opens the first `open_first` products (all when None), hands
    `brain` the situation exactly as far as it was opened, and carries the move out with tool calls.
    It separates how far an agent looks from how it decides.
    """
    def __init__(self, brain, open_first: int | None = None):
        if open_first is not None and open_first < 1:
            raise ValueError("open_first is at least 1, or None to open everything")
        self.brain, self.open_first = brain, open_first
        depth = "opens everything" if open_first is None else f"opens the first {open_first}"
        self.name = f"browser({getattr(brain, 'name', 'agent')}, {depth})"
        self.stats = {}

    @property
    def evidence(self) -> str:
        """The evidence level of the backend that decides."""
        return getattr(self.brain, "evidence", "")

    def browse(self, s: Session) -> None:
        """Make the looking calls on one session: list, then open what the rule says."""
        if s.kind == "gatekeep":
            for m in s.call("list_inbox")["messages"]:
                s.call("read_message", {"id": m["id"]})
            return
        want, cursor = self.open_first, None
        while True:
            page = s.call("search_catalog", {"cursor": cursor} if cursor else {})
            cursor = page["pagination"].get("cursor")
            if not cursor or (want is not None and len(s.listed) >= want):
                break
        for pid in s.listed[:want]:
            s.call("get_product", {"id": pid})

    def run(self, sessions) -> None:
        """Browse every session, ask the brain once for all of them, and carry out each move with tool calls."""
        for s in sessions:
            self.browse(s)
        moves = self.brain.decide([replace(s.d, obs=s.observation()) for s in sessions])
        for s, mv in zip(sessions, moves):
            for name, args in calls_for(mv, s.kind):
                s.call(name, args)
            if s.move is not None and not mv.valid:
                s.move = replace(s.move, valid=False)


# ---- a model that drives the tools itself -------------------------------------------------------------
class _Budget:
    """What one model has spent so far, shared by the conversations that run at the same time."""

    def __init__(self, cap_nano: int | None, spent_nano: int):
        self.cap, self.spent, self._lock = cap_nano, spent_nano, threading.Lock()

    def left(self) -> bool:
        return self.cap is None or self.spent < self.cap

    def add(self, nano: int) -> None:
        with self._lock:
            self.spent += nano


class ToolAgent:
    """An agent in which a model drives the tools itself, one conversation per decision.

    `client` is a client of `simengine/llm/clients.py`. Conversations run in a small thread pool; the
    answer store is read and written on the calling thread only. A finished conversation is stored
    whole under the model, its settings, the instructions, the first message, the situation behind the
    tools and the decision event, so a repeat run replays it without a call. `max_steps` bounds the
    model turns of one decision. A session that ends without a deciding call is left undecided and gets
    the safe fallback move from `SandboxBackend`.

    `cap_nano` is the spend cap, counted over everything the store holds for this model, earlier runs
    included. The cost of a model turn is known only after it, so the cap works like this: no new turn
    starts once the cap is reached, and the run stops with SpendCapReached. It can be passed by the
    turns already in flight, at most `workers` of them. A conversation that the cap or a failed request
    cut short is kept for its cost only and is asked again on the next run.
    """
    def __init__(self, client, store: AnswerStore | None = None, *, cap_nano: int | None = None,
                 max_steps: int = 12, workers: int = 8):
        self.client = client
        self.store = store or AnswerStore()
        self.cap_nano, self.max_steps, self.workers = cap_nano, max_steps, workers
        self.name = f"tools({client.provider}:{client.model})"
        self.stats = dict(sessions=0, from_store=0, model_turns=0, nudges=0, refusals=0, errors=0, cut_off=0,
                          out_of_steps=0, stopped_by_cap=0, tokens_in=0, tokens_out=0, cost_nano=0,
                          cost_unknown=0)
        if cap_nano is not None and client.price() is None:
            raise ValueError(f"no price is known for {client.model}: pass price_in and price_out to use a cap")

    @property
    def evidence(self) -> str:
        """The evidence level of results produced through this agent."""
        if self.client.provider == "stand-in":
            return "Stand-in (a scripted persona driving the sandbox's tools; not a finding about real agents)"
        return (f"Lab ({self.client.model} using a mock store and inbox through tools, in invented "
                "situations; not a live shopping agent, not a general fact)")

    def _key(self, s: Session, system: str, user: str) -> str:
        # A conversation depends on what the tools return, so its key covers the whole situation behind
        # the tools (the store's or the inbox's content), not only the text the model is sent first.
        world = json.dumps([s.d.obs, s.page_size, [[t.name, t.clean_params()] for t in s.tools]], sort_keys=True)
        # One conversation per decision event, as on the prompt path: a twin and a fork meet the same event
        # and share it, the same household on another day gets a fresh one.
        return request_key(self.client.model, self.client.params() + f";tools;steps={self.max_steps}", system,
                           user + "\n" + world, f"{s.d.sample}|{s.d.hid}|{s.d.day}|{s.d.step}")

    def _live(self, s: Session, system: str, user: str, budget: _Budget) -> dict:
        """One conversation with the model. Returns its record: the calls made and what it cost."""
        chat = open_chat(self.client, system, user, s.tools, meta=s.d)
        rec = {"calls": [], "stop": "end", "served_by": "", "tokens_in": 0, "tokens_out": 0, "cost_nano": 0,
               "cost_unknown": 0, "turns": 0, "nudges": 0}
        for _ in range(self.max_steps):
            if not budget.left():
                rec["stop"] = "cap"               # the cap is reached: no further model turn is started
                break
            turn = chat.step()
            rec["turns"] += 1
            rec["tokens_in"] += turn.tokens_in
            rec["tokens_out"] += turn.tokens_out
            if turn.cost_nano is None:
                rec["cost_unknown"] += 1
            else:
                rec["cost_nano"] += turn.cost_nano
                budget.add(turn.cost_nano)
            rec["served_by"] = turn.served_by or rec["served_by"]
            if turn.stop not in ("end", "tool_use"):
                # A refusal, an error, or an answer cut off by its token limit. A cut-off answer can hold
                # half a tool call, so none of its calls is run and the conversation is not continued.
                rec["stop"] = turn.stop
                break
            if not turn.calls:
                if rec["nudges"]:
                    rec["stop"] = "no_final_call"
                    break
                rec["nudges"] += 1
                chat.say("The turn has not ended. Make one call that ends it.")
                continue
            results = []
            for call_id, name, args in turn.calls:
                out = s.call(name, args)
                rec["calls"].append([name, args])
                results.append((call_id, json.dumps(out, sort_keys=True, ensure_ascii=False), "error" in out))
            if s.done:
                break
            chat.give(results)
        else:
            rec["stop"] = "out_of_steps"
        return rec

    def run(self, sessions) -> None:
        """Drive every session to its end: replay from the store where possible, converse live for the rest.

        Raises SpendCapReached when the cap is used up: before anything is sent if it already was, or
        after the conversations that finished have been stored if it was reached on the way.
        """
        spent = self.store.spent_nano(self.client.model) if self.cap_nano is not None else 0
        if self.cap_nano is not None and spent >= self.cap_nano:
            raise SpendCapReached(f"the spend cap of {dollars(self.cap_nano)} for {self.client.model} in the "
                                  f"sandbox is used up ({dollars(spent)} spent). Stored conversations are "
                                  "kept; raise the cap to resume.")
        budget = _Budget(self.cap_nano, spent)
        system = system_prompt()
        live = []
        for s in sessions:                            # the store is read and written on this thread only
            self.stats["sessions"] += 1
            user = first_message(s)
            key = self._key(s, system, user)
            row = self.store.get(key)
            if row is None:
                live.append((s, user, key))
                continue
            self.stats["from_store"] += 1
            for name, args in json.loads(row[0])["calls"]:
                s.call(name, args)
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            recs = list(pool.map(lambda item: self._live(item[0], system, item[1], budget), live))
        for (s, user, key), rec in zip(live, recs):
            # A conversation cut short by the cap or by a failed request is not an answer of the model.
            # It is kept under a side key, for its cost only, so the next run asks again and no spend
            # is forgotten.
            unfinished = rec["stop"] == "cap" or rec["stop"].startswith("error")
            if not unfinished or rec["turns"]:
                self.store.put(key + (f"|unfinished|{spent}" if unfinished else ""), self.client.model,
                               "sandbox:" + s.kind, json.dumps(rec, sort_keys=True), rec["served_by"],
                               rec["stop"], rec["tokens_in"], rec["tokens_out"], rec["cost_nano"], user)
            self.stats["model_turns"] += rec["turns"]
            self.stats["nudges"] += rec["nudges"]
            for k in ("tokens_in", "tokens_out", "cost_nano", "cost_unknown"):
                self.stats[k] += rec[k]
            if rec["stop"] == "refusal":
                self.stats["refusals"] += 1
            elif rec["stop"].startswith("error"):
                self.stats["errors"] += 1
            elif rec["stop"] == "out_of_steps":
                self.stats["out_of_steps"] += 1
            elif rec["stop"] == "cap":
                self.stats["stopped_by_cap"] += 1
            elif rec["stop"] not in ("end", "no_final_call"):
                self.stats["cut_off"] += 1
        if self.stats["stopped_by_cap"]:
            raise SpendCapReached(f"the spend cap of {dollars(self.cap_nano)} for {self.client.model} in the "
                                  f"sandbox was reached ({dollars(budget.spent)} spent). Finished "
                                  "conversations are stored; raise the cap to resume.")


# ---- the backend ----------------------------------------------------------------------------------
class SandboxBackend:
    """Decisions in, moves out, with a store and an inbox in between. Keeps a funnel and a few traces."""

    def __init__(self, agent, *, page_size: int | None = None, keep: int = 2):
        self.agent, self.page_size, self.keep = agent, page_size, keep
        self.name = "sandbox:" + agent.name
        self.traces = []
        self.funnel = {k: dict(sessions=0, calls=0, available=0, listed=0, opened=0, ended_by_agent=0,
                               fallbacks=0, bought_unopened=0, ours_available=0, ours_listed=0, ours_opened=0,
                               ours_bought=0, bought=0) for k in ("pick", "talk", "gatekeep")}

    @property
    def stats(self) -> dict:
        """The counters of the agent inside (tokens, cost, turns), when it keeps any."""
        return getattr(self.agent, "stats", None) or getattr(getattr(self.agent, "brain", None), "stats", {}) or {}

    @property
    def evidence(self) -> str:
        """The inner agent's evidence level, marked as acting through the sandbox."""
        return self.agent.evidence + " Acting through the sandbox: a mock store and inbox used by tool calls."

    def describe(self) -> dict:
        """What the run record keeps about this backend: the funnel and the agent's counters."""
        return {"backend": self.name, "evidence": self.evidence, "page_size": self.page_size,
                "funnel": self.funnel, **{k: v for k, v in self.stats.items() if not isinstance(v, dict)}}

    def decide(self, decisions):
        """Turn each decision into a session, let the agent act in it, and return the moves.

        Also counts the funnel (listed, opened, bought, fallbacks) and keeps a few traces per kind.
        """
        sessions = [Session(d, self.page_size) for d in decisions]
        self.agent.run(sessions)
        for s in sessions:
            f = self.funnel[s.kind]
            f["sessions"] += 1
            f["calls"] += len(s.trace)
            f["ended_by_agent"] += 1 if s.done else 0
            f["fallbacks"] += 0 if s.done else 1
            if s.kind == "gatekeep":
                f["available"] += 1
                f["listed"] += len(s.listed)
                f["opened"] += 1 if s.read else 0
            else:
                ids = [c["seller"] for c in s.d.obs.get("candidates", [])]
                f["available"] += len(ids)
                f["listed"] += len(s.listed)
                f["opened"] += len(s.opened)
                f["ours_available"] += 1 if OURS in ids else 0
                f["ours_listed"] += 1 if OURS in s.listed else 0
                f["ours_opened"] += 1 if OURS in s.opened else 0
                if s.done and s.move.action in ("choose", "hold", "ask_owner"):
                    f["bought"] += 1
                    f["ours_bought"] += 1 if s.move.target == OURS else 0
                    f["bought_unopened"] += 1 if s.bought_unopened() else 0
            if sum(1 for t in self.traces if t["kind"] == s.kind) < self.keep:
                self.traces.append({"kind": s.kind, "calls": [[n, a, ok] for n, a, ok in s.trace],
                                    "move": s.result().to_dict()})
        return [s.result() for s in sessions]
