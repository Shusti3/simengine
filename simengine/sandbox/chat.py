"""A conversation with tools, for each kind of model service.

`open_chat(client, ...)` returns an object with three methods:

    step()          ask the model for its next move: a `Turn` with the tool calls it wants
    give(results)   hand back the results of those calls: [(call id, text, is_error), ...]
    say(text)       add a plain note from the harness

The client objects are the ones of `simengine/llm/clients.py`, so a model, its
key handling and its price are configured in one place.

Claude goes through the official SDK (an optional extra). The request follows
the SDK's manual tool loop: tools are declared with `name`, `description` and
`input_schema`; the model's whole answer, thinking blocks included, is
appended unchanged as the assistant turn; tool calls are run only when the
answer stopped for `tool_use`; results go back as `tool_result` blocks in one
user turn. The tool choice is left on automatic, because current models
reject a forced call.

Other providers go through the OpenAI-style `/chat/completions` endpoint with
`tools`, over the standard library.

Neither adapter has been run against a live service from the build
environment. Both are checked against fakes: a fake of the SDK and a local
HTTP server (tests/test_sandbox.py).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from ..actors.scripted import PERSONAS
from ..decisions import Decision
from ..driver import ScriptedBackend
from ..llm.pricing import cost_nano
from .world import calls_for, candidate_of


@dataclass
class Turn:
    """One answer of the model: the tool calls it asks for, its text, why it stopped, and what it cost."""
    calls: list = field(default_factory=list)      # [(call id, tool name, arguments), ...]
    text: str = ""
    stop: str = "end"                              # end | tool_use | refusal | max_tokens | error:<what>
    tokens_in: int = 0
    tokens_out: int = 0
    cost_nano: int | None = 0
    served_by: str = ""


class AnthropicChat:
    """A tool conversation with Claude through the official SDK (the manual tool loop)."""
    def __init__(self, client, system: str, user: str, tools, meta=None):
        self.c = client
        self.system = system
        self.tools = [{"name": t.name, "description": t.description, "input_schema": t.clean_params()}
                      for t in tools]
        self.messages = [{"role": "user", "content": user}]

    def step(self) -> Turn:
        """Send the conversation so far and return the model's next turn.

        The model's whole answer is appended unchanged as the assistant turn. Tool calls are returned only
        when the answer stopped for tool use; any other stop returns none, so nothing is run on it.
        """
        c = self.c
        kwargs = dict(model=c.model, max_tokens=c.max_tokens, system=self.system, tools=self.tools,
                      messages=self.messages, output_config={"effort": c.effort})
        try:
            if c.fallbacks:
                msg = c._client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                                     fallbacks="default", **kwargs)
            else:
                msg = c._client.messages.create(**kwargs)
        except c._sdk.APIError as e:
            return Turn(stop=f"error:{type(e).__name__}")
        # the whole answer goes back unchanged: the model needs its own thinking blocks on the next request
        self.messages.append({"role": "assistant", "content": msg.content})
        stop = {"end_turn": "end", "tool_use": "tool_use", "refusal": "refusal",
                "max_tokens": "max_tokens"}.get(msg.stop_reason, str(msg.stop_reason))
        calls = ([(b.id, b.name, b.input) for b in msg.content if b.type == "tool_use"]
                 if msg.stop_reason == "tool_use" else [])
        text = next((b.text for b in msg.content if b.type == "text"), "")
        t_in, t_out = msg.usage.input_tokens, msg.usage.output_tokens
        return Turn(calls, text, stop, t_in, t_out, cost_nano(c.model, t_in, t_out, price=c.price()), msg.model)

    def give(self, results) -> None:
        """Hand back the results of the last turn's calls as `tool_result` blocks in one user turn."""
        blocks = []
        for call_id, text, is_error in results:
            block = {"type": "tool_result", "tool_use_id": call_id, "content": text}
            if is_error:
                block["is_error"] = True
            blocks.append(block)
        self.messages.append({"role": "user", "content": blocks})

    def say(self, text: str) -> None:
        """Add a plain user note from the harness (used to nudge a model that stopped without deciding)."""
        self.messages.append({"role": "user", "content": text})


class OpenAIChat:
    """A tool conversation with an OpenAI-style `/chat/completions` service (function calling)."""
    def __init__(self, client, system: str, user: str, tools, meta=None):
        self.c = client
        self.tools = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                        "parameters": t.clean_params()}} for t in tools]
        self.messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    def step(self) -> Turn:
        """Send the conversation so far and return the model's next turn, with its calls parsed."""
        c = self.c
        body = {"model": c.model, c.token_field: c.max_tokens, "messages": self.messages, "tools": self.tools}
        data, err = c.post(body)
        if data is None:
            return Turn(stop=f"error:{err}")
        try:
            choice = data["choices"][0]
            msg = choice["message"]
        except (KeyError, IndexError, TypeError):
            return Turn(stop="error:bad_response")
        text = msg.get("content") or ""
        calls, kept = [], []
        for tc in msg.get("tool_calls") or []:
            try:
                fn = tc["function"]
                args = json.loads(fn.get("arguments") or "{}")
                name, call_id = fn["name"], tc["id"]
            except (KeyError, TypeError, ValueError):
                continue                                   # an unreadable call is dropped, not guessed
            calls.append((call_id, name, args if isinstance(args, dict) else {}))
            kept.append({"id": call_id, "type": "function",
                         "function": {"name": name, "arguments": fn.get("arguments") or "{}"}})
        back = {"role": "assistant", "content": text}
        if kept:
            back["tool_calls"] = kept
        self.messages.append(back)
        t_in, t_out, cost = c.usage(data, sum(len(json.dumps(m)) for m in self.messages), text)
        stop = {"stop": "end", "tool_calls": "tool_use", "length": "max_tokens",
                "content_filter": "refusal"}.get(choice.get("finish_reason"), "tool_use" if calls else "end")
        return Turn(calls, text, stop, t_in, t_out, cost, str(data.get("model") or c.model))

    def give(self, results) -> None:
        """Hand back the results of the last turn's calls, one `tool` message per call."""
        for call_id, text, _ in results:
            self.messages.append({"role": "tool", "tool_call_id": call_id, "content": text})

    def say(self, text: str) -> None:
        """Add a plain user note from the harness."""
        self.messages.append({"role": "user", "content": text})


class StandInChat:
    """A scripted tool user behind the same interface, for tests and dry runs. Free.

    It opens everything, rebuilds the situation from what the tools returned (never from the decision it
    was built for), lets the scripted persona decide, and carries the decision out with tool calls. So a
    run through the whole tool loop with this stand-in must match a plain scripted run.
    """

    def __init__(self, client, system: str, user: str, tools, meta=None):
        self.personas = getattr(client, "personas", None) or PERSONAS
        self.d = meta                                   # the decision's key and persona; its obs is not read
        self.kind = meta.kind
        self.briefing = json.loads(user[user.index("{"):user.rindex("}") + 1])
        self.docs, self.msg = {}, None
        self.queue = [("list_inbox", {})] if self.kind == "gatekeep" else [("search_catalog", {})]
        self.pending, self.decided, self.n = [], False, 0

    def step(self) -> Turn:
        """The scripted tool user's next call: look everything up first, then decide on what it has seen."""
        if not self.queue and not self.decided:
            self.decided = True
            if self.kind == "gatekeep":
                obs = dict(self.briefing, message=self.msg)
            else:
                docs = sorted(self.docs.values(), key=lambda p: p["position"])
                obs = dict(self.briefing, candidates=[candidate_of(p) for p in docs])
            d = Decision(self.kind, obs, self.d.hid, self.d.day, self.d.step, self.d.sample, self.d.persona,
                         self.d.seed)
            move = ScriptedBackend(self.personas).decide([d])[0]
            self.queue = calls_for(move, self.kind)
        if not self.queue:
            return Turn(stop="end")
        name, args = self.queue.pop(0)
        self.n += 1
        self.pending = [(f"call_{self.n}", name, args)]
        return Turn(list(self.pending), stop="tool_use", served_by="stand-in")

    def give(self, results) -> None:
        """Read a tool result and queue what follows from it (open the listed products, read the listed messages)."""
        (_, name, _), (_, text, _) = self.pending[0], results[0]
        data = json.loads(text)
        if name == "search_catalog":
            self.queue += [("get_product", {"id": p["id"]}) for p in data["products"]]
            if data["pagination"].get("cursor"):
                self.queue.append(("search_catalog", {"cursor": data["pagination"]["cursor"]}))
        elif name == "get_product":
            self.docs[data["product"]["id"]] = data["product"]
        elif name == "list_inbox":
            self.queue += [("read_message", {"id": m["id"]}) for m in data["messages"]]
        elif name == "read_message":
            self.msg = {k: v for k, v in data["message"].items() if k != "id"}

    def say(self, text: str) -> None:
        """A note from the harness. The scripted tool user needs none."""
        pass


def open_chat(client, system: str, user: str, tools, meta=None):
    """The conversation object for `client` (see `simengine/llm/clients.py`)."""
    provider = getattr(client, "provider", "")
    if provider == "stand-in":
        return StandInChat(client, system, user, tools, meta)
    if provider == "anthropic":
        return AnthropicChat(client, system, user, tools, meta)
    if hasattr(client, "post"):
        return OpenAIChat(client, system, user, tools, meta)
    raise ValueError(f"the client {provider or type(client).__name__!r} cannot hold a conversation with tools")
