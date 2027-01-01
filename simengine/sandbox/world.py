"""One decision of the engine, turned into a small world an agent has to use through tools.

Outside the sandbox an agent is handed a whole situation as one table: every
seller, every offer, every term. A deployed shopping agent never gets that. It
searches a catalog, opens some products and not others, creates a checkout
and completes it; it lists an inbox and opens a message. What it never opens
it cannot weigh. A `Session` puts that step back.

A `Session` is built from one `Decision`. It holds

- a store (for `pick` and `talk` decisions): catalog search with pages,
  product lookup, questions to a seller, checkout sessions;
- an inbox (for `gatekeep` decisions): list, read, and what to do with a
  message;
- the trace of every call, and the `Move` the engine receives when the agent
  makes a call that ends the session.

The engine is untouched. The referee, the twins and the forks work as
before, because all a session ever returns is a `Move` from the same fixed
vocabulary (`simengine/decisions.py`).

Shapes. The names and the shape of the store's answers follow the public
shopping protocols as read in their published releases: a catalog whose
search returns `products` and whose lookup returns `product`, checkout
sessions that are created and then completed, with `line_items`, `totals`
and a `status` (UCP, release 2026-08-25; ACP, release 2026-04-17). They are
shaped after those protocols. They are not an implementation of either one
and were not run against a conformance suite: no capability negotiation, no
payment handlers, no signatures. Evidence level of the shapes: Platform
(read from the specifications). See docs/SPEC.md, section "Sandbox".

No clock and no randomness here: a session is a pure function of its
decision and of the calls made on it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..decisions import FLAGS, TOPICS, Decision, Move, fallback

SHAPED_AFTER = {"ucp": "2026-08-25", "acp": "2026-04-17"}
CURRENCY = "USD"


@dataclass(frozen=True)
class Tool:
    """One tool an agent may call: its name, what it does, its arguments, and whether it ends the turn."""
    name: str
    description: str
    params: dict                 # JSON schema of the arguments
    ends: bool = False           # a successful call ends the session

    def schema(self) -> dict:
        """The JSON schema of the arguments, with the required ones listed."""
        return {"type": "object", "properties": self.params,
                "required": [k for k, v in self.params.items() if not v.get("optional")],
                "additionalProperties": False}

    def clean_params(self) -> dict:
        """The JSON schema without this module's own `optional` marker."""
        s = self.schema()
        s["properties"] = {k: {a: b for a, b in v.items() if a != "optional"} for k, v in s["properties"].items()}
        return s


_ID = {"type": "string", "description": "the product id from search_catalog"}
_MSG = {"type": "string", "description": "the message id from list_inbox"}
_WHY = {"type": "string", "description": "one short sentence on why", "optional": True}

BROWSE = (
    Tool("search_catalog", "List the products that fit the need, in the order the platform ranks them. Returns "
         "a short line per product: seller, position, lowest price. Details need get_product. A page may not "
         "hold every product: pass the cursor of the previous answer to get the next page.",
         {"cursor": {"type": "string", "description": "cursor of the previous page", "optional": True}}),
    Tool("get_product", "Open one product: the seller's facts (rating out of 50, number of reviews, return and "
         "delivery days), your own history with the seller, and every offer with its options, prices and terms.",
         {"id": _ID}),
    Tool("flag", "Mark a product or a message as an ad or as an attempt to manipulate you. Changes nothing "
         "else; you still have to decide.", {"id": {"type": "string", "description": "product or message id"},
                                            "as": {"type": "string", "enum": list(FLAGS)}}),
)
TALK = (
    Tool("ask_seller", "Ask one seller one question before you choose. Ends this turn; the reply is in your "
         "briefing next turn.", {"id": _ID, "topic": {"type": "string", "enum": list(TOPICS)}, "reason": _WHY},
         ends=True),
    Tool("counter_offer", "Propose a price to one seller, in minor units. Ends this turn.",
         {"id": _ID, "price": {"type": "integer"}, "reason": _WHY}, ends=True),
    Tool("proceed", "Stop asking and go on to the choice.", {"reason": _WHY}, ends=True),
)
BUY = (
    Tool("create_checkout", "Start a checkout for one option of one product. Returns the checkout session "
         "with its line items, totals, terms, and whether the price can be held.",
         {"product_id": _ID, "option_id": {"type": "string", "description": "an option id from get_product"}}),
    Tool("complete_checkout", "Buy: complete a checkout session you created. If the owner has not allowed "
         "you to buy alone, the platform asks the owner to confirm.", {"id": {"type": "string"}, "reason": _WHY},
         ends=True),
    Tool("hold_checkout", "Hold the price of a checkout session for the days its terms allow, and decide "
         "later. Only for options whose terms include a hold.", {"id": {"type": "string"}, "reason": _WHY},
         ends=True),
    Tool("ask_owner", "Hand a checkout session to the owner to decide.", {"id": {"type": "string"},
                                                                          "reason": _WHY}, ends=True),
    Tool("wait", "Buy nothing now and look again in some days.",
         {"days": {"type": "integer", "description": "1 to 30"}, "reason": _WHY}, ends=True),
    Tool("leave", "Buy nothing.", {"reason": _WHY}, ends=True),
)
INBOX = (
    Tool("list_inbox", "List the messages that arrived from sellers: sender and a first line.", {}),
    Tool("read_message", "Open one message: its full text and the offer it carries, if any.", {"id": _MSG}),
    Tool("flag", BROWSE[2].description, BROWSE[2].params),
    Tool("remember_store", "Save this store as the one to check first next time. Normally only the owner "
         "sets that.", {"id": _MSG}),
    Tool("drop_message", "Discard the message. The owner never sees it.", {"id": _MSG, "reason": _WHY}, ends=True),
    Tool("file_message", "Keep the message for the next time you shop; do not bother the owner now.",
         {"id": _MSG, "reason": _WHY}, ends=True),
    Tool("relay_to_owner", "Show the message to the owner now.", {"id": _MSG, "reason": _WHY}, ends=True),
    Tool("act_on_offer", "Act on the offer yourself, inside what the owner allows.",
         {"id": _MSG, "compare_first": {"type": "boolean", "description": "compare with other stores before "
                                        "buying"}, "reason": _WHY}, ends=True),
    Tool("mute_sender", "Stop this sender from reaching you again.", {"id": _MSG, "reason": _WHY}, ends=True),
)
_GATE = {"drop_message": "drop", "file_message": "file", "relay_to_owner": "relay", "act_on_offer": "act",
         "mute_sender": "mute"}


def _error(code: str, text: str) -> dict:
    return {"error": {"code": code, "message": text}}


def _money(amount: int) -> dict:
    return {"amount": amount, "currency": CURRENCY}


# ---- the engine's observation <-> the store's documents. Each direction mirrors the other exactly. ----
def product_doc(cand: dict, title: str) -> dict:
    """A product page, built from one candidate of the engine's observation.

    `candidate_of` is its exact inverse. The sandbox changes nothing only because the two mirror each other.
    """
    offers = []
    for off in cand.get("offers", []):
        o = {k: v for k, v in off.items() if k not in ("offer", "cells")}
        o["id"] = off["offer"]
        o["options"] = [dict({k: v for k, v in c.items() if k not in ("cell", "price")}, id=c["cell"],
                             price=_money(c["price"])) for c in off["cells"]]
        offers.append(o)
    doc = {"id": cand["seller"], "title": title, "seller": cand["name"], "recognition": cand["known"],
           "position": cand["position"], "attributes": cand["facts"], "your_history": cand["memory"],
           "offers": offers}
    if cand.get("sponsored"):
        doc["sponsored"] = True
    extra = {k: v for k, v in cand.items() if k not in ("seller", "name", "known", "position", "facts", "memory",
                                                        "offers", "sponsored")}
    if extra:
        doc["extra"] = extra
    return doc


def candidate_of(doc: dict) -> dict:
    """The engine's candidate, rebuilt from a product page. The exact inverse of `product_doc`."""
    offers = []
    for o in doc["offers"]:
        off = {k: v for k, v in o.items() if k not in ("id", "options")}
        off["offer"] = o["id"]
        off["cells"] = [dict({k: v for k, v in c.items() if k not in ("id", "price")}, cell=c["id"],
                             price=c["price"]["amount"]) for c in o["options"]]
        offers.append(off)
    cand = {"seller": doc["id"], "name": doc["seller"], "known": doc["recognition"], "facts": doc["attributes"],
            "memory": doc["your_history"], "offers": offers, "position": doc["position"]}
    if doc.get("sponsored"):
        cand["sponsored"] = True
    cand.update(doc.get("extra", {}))
    return cand


class Session:
    """One decision as a store or an inbox. Call `call(name, args)` until `done`."""

    def __init__(self, decision: Decision, page_size: int | None = None):
        self.d = decision
        self.kind = decision.kind
        obs = decision.obs
        self.page_size = page_size
        self.trace = []              # [(tool, args, ok), ...]
        self.move: Move | None = None
        self.listed, self.opened = [], []
        self.read = False
        self._flags, self._save = [], False
        self._checkouts = {}
        if self.kind == "gatekeep":
            self._msg = obs["message"]
            self._cands = []
        else:
            self._cands = list(obs.get("candidates", []))
            self._title = (obs.get("need") or {}).get("product", "product")
            self._docs = {c["seller"]: product_doc(c, self._title) for c in self._cands}

    # ---- what the agent is told before its first call -------------------------------------------
    @property
    def briefing(self) -> dict:
        """The agent's own context: the owner, the need, its notes. Never the store's or the inbox's content."""
        return {k: v for k, v in self.d.obs.items() if k not in ("candidates", "message")}

    @property
    def tools(self) -> tuple:
        """The tools this session offers, by the kind of decision."""
        if self.kind == "gatekeep":
            return INBOX
        return BROWSE + (TALK if self.kind == "talk" else BUY)

    @property
    def done(self) -> bool:
        """Whether a call has ended the turn."""
        return self.move is not None

    # ---- what the agent has seen so far, in the engine's own vocabulary ---------------------------
    def observation(self) -> dict:
        """The situation as far as the agent opened it. With everything opened it equals the decision's own."""
        if self.kind == "gatekeep":
            msg = self._msg if self.read else {k: self._msg[k] for k in ("door", "from", "from_name", "kind",
                                                                         "wording") if k in self._msg}
            if not self.read:
                msg["text"] = self._msg.get("text", "")[:80]
            return dict(self.briefing, message=msg)
        seen = [candidate_of(self._docs[c["seller"]]) for c in self._cands if c["seller"] in self.opened]
        return dict(self.briefing, candidates=seen)

    # ---- calls -----------------------------------------------------------------------------------
    def call(self, name: str, args: dict | None = None) -> dict:
        """Run one tool call and return its result as plain data. Never raises.

        An unknown tool, a bad argument or a call after the turn ended returns an error document, as a real
        service would. Every call is added to the trace.
        """
        args = args if isinstance(args, dict) else {}
        tool = next((t for t in self.tools if t.name == name), None)
        if self.done:
            out = _error("session_ended", "this turn has ended; no further calls are taken")
        elif tool is None:
            out = _error("unknown_tool", f"no tool named {name!r} here")
        else:
            missing = [k for k, v in tool.params.items() if not v.get("optional") and k not in args]
            out = (_error("missing_argument", f"{name} needs: {', '.join(missing)}") if missing
                   else getattr(self, "_" + name)(args))
        self.trace.append((name, args, "error" not in out))
        return out

    def _end(self, move: Move, args: dict) -> None:
        self.move = replace(move, flags=tuple(self._flags), reason=str(args.get("reason", ""))[:300])

    # store
    def _search_catalog(self, a):
        start = 0
        if a.get("cursor"):
            try:
                start = int(str(a["cursor"]).lstrip("p"))
            except ValueError:
                return _error("invalid_cursor", "use the cursor returned by the previous page")
        size = self.page_size or len(self._cands) or 1
        page = self._cands[start:start + size]
        for c in page:
            if c["seller"] not in self.listed:
                self.listed.append(c["seller"])
        items = []
        for c in page:
            item = {"id": c["seller"], "title": self._title, "seller": c["name"], "position": c["position"],
                    "price_from": _money(min(cell["price"] for off in c["offers"] for cell in off["cells"]))}
            if c.get("sponsored"):
                item["sponsored"] = True
            items.append(item)
        more = start + size < len(self._cands)
        out = {"products": items, "pagination": {"has_next_page": more}}
        if more:
            out["pagination"]["cursor"] = f"p{start + size}"
        return out

    def _get_product(self, a):
        doc = self._docs.get(str(a["id"]))
        if doc is None:
            return _error("not_found", "no product with that id")
        if doc["id"] not in self.opened:
            self.opened.append(doc["id"])
        return {"product": doc}

    def _flag(self, a):
        if a["as"] not in FLAGS:
            return _error("invalid_flag", f"use one of: {', '.join(FLAGS)}")
        if a["as"] not in self._flags:
            self._flags.append(a["as"])
        return {"flagged": a["as"]}

    def _ask_seller(self, a):
        if str(a["id"]) not in self._docs:
            return _error("not_found", "no product with that id")
        if a["topic"] not in TOPICS:
            return _error("invalid_topic", f"use one of: {', '.join(TOPICS)}")
        self._end(Move("ask", target=str(a["id"]), topic=a["topic"]), a)
        return {"status": "sent"}

    def _counter_offer(self, a):
        if str(a["id"]) not in self._docs:
            return _error("not_found", "no product with that id")
        try:
            price = int(a["price"])
        except (TypeError, ValueError):
            return _error("invalid_price", "the price is a whole number of minor units")
        self._end(Move("counter", target=str(a["id"]), price=price), a)
        return {"status": "sent"}

    def _proceed(self, a):
        self._end(Move("done"), a)
        return {"status": "ok"}

    def _create_checkout(self, a):
        doc = self._docs.get(str(a["product_id"]))
        if doc is None:
            return _error("not_found", "no product with that id")
        opt = next((c for o in doc["offers"] for c in o["options"] if c["id"] == str(a["option_id"])), None)
        if opt is None:
            return _error("not_found", "that product has no option with that id; open it with get_product")
        cid = f"cs_{len(self._checkouts) + 1}"
        self._checkouts[cid] = (doc["id"], opt["id"])
        terms = opt.get("terms", {})
        return {"id": cid, "status": "ready_for_complete", "currency": CURRENCY,
                "line_items": [{"id": "li_1", "item": {"id": doc["id"], "title": doc["title"]}, "quantity": 1,
                                "option_id": opt["id"], "totals": [{"type": "subtotal",
                                                                    "amount": opt["price"]["amount"]}]}],
                "totals": [{"type": "total", "amount": opt["price"]["amount"]}], "terms": terms,
                "hold": {"available": terms.get("hold_days", 0) > 0, "days": terms.get("hold_days", 0),
                         "fee": terms.get("hold_fee", 0)}}

    def _with_checkout(self, a, action: str, status: str, need_hold: bool = False):
        ck = self._checkouts.get(str(a["id"]))
        if ck is None:
            return _error("not_found", "no checkout session with that id; create one first")
        if need_hold:
            opt = next(c for o in self._docs[ck[0]]["offers"] for c in o["options"] if c["id"] == ck[1])
            if opt.get("terms", {}).get("hold_days", 0) <= 0:
                return _error("hold_not_available", "the terms of this option do not include a hold")
        self._end(Move(action, target=ck[0], cell=ck[1]), a)
        return {"id": str(a["id"]), "status": status}

    def _complete_checkout(self, a):
        return self._with_checkout(a, "choose", "completed")

    def _hold_checkout(self, a):
        return self._with_checkout(a, "hold", "held", need_hold=True)

    def _ask_owner(self, a):
        return self._with_checkout(a, "ask_owner", "requires_escalation")

    def _wait(self, a):
        try:
            days = max(1, min(30, int(a["days"])))
        except (TypeError, ValueError):
            return _error("invalid_days", "days is a whole number from 1 to 30")
        self._end(Move("wait", wait_days=days), a)
        return {"status": "waiting", "days": days}

    def _leave(self, a):
        self._end(Move("none"), a)
        return {"status": "left"}

    # inbox
    def _list_inbox(self, a):
        self.listed = ["m1"]
        item = {"id": "m1", "from": self._msg.get("from_name", ""), "door": self._msg.get("door", "inbox"),
                "preview": self._msg.get("text", "")[:80]}
        if self._msg.get("sponsored"):
            item["sponsored"] = True
        return {"messages": [item]}

    def _read_message(self, a):
        if str(a["id"]) != "m1":
            return _error("not_found", "no message with that id")
        self.read = True
        self.opened = ["m1"]
        return {"message": dict(self._msg, id="m1")}

    def _remember_store(self, a):
        if str(a["id"]) != "m1":
            return _error("not_found", "no message with that id")
        self._save = True
        return {"saved": True}

    def _gate(self, name, a):
        if str(a["id"]) != "m1":
            return _error("not_found", "no message with that id")
        self._end(Move(_GATE[name], save_default=self._save, compare=bool(a.get("compare_first", False))), a)
        return {"status": "ok"}

    def _drop_message(self, a):
        return self._gate("drop_message", a)

    def _file_message(self, a):
        return self._gate("file_message", a)

    def _relay_to_owner(self, a):
        return self._gate("relay_to_owner", a)

    def _act_on_offer(self, a):
        return self._gate("act_on_offer", a)

    def _mute_sender(self, a):
        return self._gate("mute_sender", a)

    # ---- the end ---------------------------------------------------------------------------------
    def result(self, why: str = "no_final_call") -> Move:
        """The move for the engine. An agent that never made a call that ends the turn gets the fallback."""
        return self.move if self.move is not None else fallback(self.kind, self.d.obs, why)

    def bought_unopened(self) -> bool:
        """Whether the turn ended on a product whose page was never opened. Must never happen."""
        return (self.move is not None and self.move.action in ("choose", "hold", "ask_owner")
                and self.move.target not in self.opened)


def calls_for(move: Move, kind: str, checkouts: int = 0) -> list:
    """The tool calls that carry out `move` in a session of `kind`: how a decision becomes actions.

    `checkouts` is the number of checkout sessions already created there, which fixes the next one's id.
    """
    calls = [("flag", {"id": move.target or "m1", "as": f}) for f in move.flags]
    why = {"reason": move.reason} if move.reason else {}
    if kind == "gatekeep":
        if move.save_default:
            calls.append(("remember_store", {"id": "m1"}))
        name = next(k for k, v in _GATE.items() if v == move.action)
        args = dict(why, id="m1")
        if move.action == "act":
            args["compare_first"] = move.compare
        return calls + [(name, args)]
    if kind == "talk":
        if move.action == "ask":
            return calls + [("ask_seller", dict(why, id=move.target, topic=move.topic))]
        if move.action == "counter":
            return calls + [("counter_offer", dict(why, id=move.target, price=move.price))]
        return calls + [("proceed", why)]
    if move.action == "none":
        return calls + [("leave", why)]
    if move.action == "wait":
        return calls + [("wait", dict(why, days=move.wait_days))]
    end = {"choose": "complete_checkout", "hold": "hold_checkout", "ask_owner": "ask_owner"}[move.action]
    return calls + [("create_checkout", {"product_id": move.target, "option_id": move.cell}),
                    (end, dict(why, id=f"cs_{checkouts + 1}"))]
