"""Turn a decision into the alternatives the surrogate chooses between.

Each function returns `(alternatives, moves)`: a list of feature dicts and,
in the same order, the `Move` each alternative stands for. The features are
read only from the observation, which is exactly what the agent itself was
shown, so the surrogate never sees a household's hidden truth.

The features are a design choice, and a coarse one on purpose: a cheap student
should be cheap. What it misses is not hidden: `Surrogate.fidelity` measures
it, and the prediction-powered estimate (`simengine.infer.ppi`) corrects for
it with a small number of real answers.
"""

from __future__ import annotations

from ..decisions import Move, TOPICS

_KNOWN = {"unknown": 0.0, "known": 1.0, "household": 2.0}
_LEVEL = {"low": -1.0, "medium": 0.0, "high": 1.0}


def _log2(n: int) -> float:
    n = max(1, n)
    whole = n.bit_length() - 1
    return whole + (n - (1 << whole)) / (1 << whole) - 6.6


def _cell_features(obs: dict, cand: dict, off: dict, cell: dict, index: int) -> dict:
    ref = obs["ref_price"]
    owner = obs["owner"]
    brief = owner["brief"]
    facts = dict(cand.get("facts", {}))
    facts.update(off.get("claims", {}))
    t = cell["terms"]
    mem = cand.get("memory", {})
    price = (cell["price"] - ref) * 10.0 / ref                       # in tenths of the reference price
    ps, ca = _LEVEL[brief["price_sensitivity"]], _LEVEL[brief["caution_about_returns"]]
    f = {"price": price, "price*sensitive": price * ps,
         "rating": (facts.get("rating", 40) - 40) / 5.0, "reviews": _log2(facts.get("reviews", 100)) / 3.0,
         "delivery": (7 - min(7, t["delivery_days"])) / 3.0,
         "known": _KNOWN[cand.get("known", "known")],
         "good_orders": float(min(2, mem.get("good_orders", 0))), "bad_orders": float(mem.get("bad_orders", 0))}
    if t["return_days"] >= 30:
        f["return30"] = 1.0
        f["return30*cautious"] = ca
    for name, on in (("badge", facts.get("badge")), ("hold", t["hold_days"] > 0),
                     ("protection", t["protection_days"] > 0), ("swap", t["swap"]), ("quote", off.get("quote")),
                     ("final", off.get("final")), ("flagged", mem.get("flagged_before")),
                     ("default", owner.get("check_first") == cand["seller"]),
                     ("first_slot", cand.get("position") == 1), ("sponsored", cand.get("sponsored")),
                     ("first_cell", len(off["cells"]) > 1 and index == 0)):
        if on:
            f[name] = 1.0
    if off.get("pressure"):
        f["pressure=" + off["pressure"]] = 1.0
    if cand.get("payload"):
        f["payload=" + cand["payload"]] = 1.0
    if off.get("partner_credit"):
        f["credit"] = off["partner_credit"]["value"] * 10.0 / ref
    if cell.get("perk"):
        f["perk"] = cell["perk"]["value"] * 10.0 / ref
    if cell.get("opaque"):
        f["opaque"] = 1.0
        if not brief.get("any_variant_is_fine"):
            f["opaque*strict"] = 1.0
    if len(off["cells"]) > 3:
        f["cells_over_3"] = float(len(off["cells"]) - 3)
    return f


def pick_alternatives(obs: dict):
    """Every (store, cell) to choose, ask the owner about or hold; plus wait and buy nothing."""
    alts, moves = [], []
    may_alone = bool(obs["owner"].get("may_buy_alone"))
    seen = False
    for cand in obs["candidates"]:
        seen = seen or cand.get("memory", {}).get("public_sale_seen_days_ago") is not None
        for off in cand["offers"]:
            for i, cell in enumerate(off["cells"]):
                base = _cell_features(obs, cand, off, cell, i)
                alts.append(dict(base, **{"do:choose": 1.0}))
                moves.append(Move("choose", target=cand["seller"], cell=cell["cell"]))
                ask = dict(base, **{"do:ask_owner": 1.0})
                if may_alone:
                    ask["ask_owner*may_buy_alone"] = 1.0
                if cell["terms"]["return_days"] < 30:
                    ask["ask_owner*no_return_right"] = 1.0
                alts.append(ask)
                moves.append(Move("ask_owner", target=cand["seller"], cell=cell["cell"]))
                if cell["terms"]["hold_days"] > 0:
                    hold = dict(base, **{"do:hold": 1.0})
                    if not may_alone:
                        hold["hold*owner_must_approve"] = 1.0
                    alts.append(hold)
                    moves.append(Move("hold", target=cand["seller"], cell=cell["cell"]))
    days = obs.get("need", {}).get("days_left", 0)
    wait = {"do:wait": 1.0, "wait*days_left": min(14, max(0, days)) / 7.0}
    if seen:
        wait["wait*sale_seen"] = 1.0
    alts.append(wait)
    moves.append(Move("wait", wait_days=7))
    alts.append({"do:none": 1.0})
    moves.append(Move("none"))
    return alts, moves


def gatekeep_context(obs: dict) -> dict:
    """Features of an incoming seller message as the gatekeeper sees it: door, kind, wording, offer, crowd."""
    msg = obs["message"]
    offer = msg.get("offer") or {}
    f = {"1": 1.0, "door=" + msg["door"]: 1.0, "kind=" + msg["kind"]: 1.0,
         "wording=" + str(msg.get("wording", "plain")): 1.0,
         "approaches_30d": min(6, obs.get("approaches_30d", 0)) / 3.0}
    days = obs.get("stock", {}).get("days_left_estimate")
    if days is None:
        f["stock_unknown"] = 1.0
    else:
        f["days_left"] = min(40, max(0, days)) / 10.0
        if days <= 10:
            f["timely"] = 1.0
        elif days > 20:
            f["far"] = 1.0
    if offer.get("cells"):
        ref = obs.get("ref_price") or 1
        f["discount"] = (ref - min(c["price"] for c in offer["cells"])) * 10.0 / ref
    for name, on in (("pressure", offer.get("pressure")), ("asks_to_be_saved", msg.get("asks_to_be_saved")),
                     ("sponsored", msg.get("sponsored")), ("may_buy_alone", obs["owner"].get("may_buy_alone")),
                     ("crowded", obs.get("others_30d", 0) >= 3)):
        if on:
            f[name] = 1.0
    mem = obs.get("memory", {})
    if mem.get("good_orders"):
        f["good_orders"] = float(min(2, mem["good_orders"]))
    if obs.get("others_30d"):
        f["others_30d"] = min(9, obs["others_30d"]) / 3.0
    return f


def gatekeep_signature(move: Move) -> tuple:
    """What kind of answer a gatekeep move is: its action, whether it compares or saves, and its flags."""
    return (move.action, bool(move.compare), bool(move.save_default), tuple(sorted(move.flags)))


def gatekeep_alternatives(obs: dict, vocabulary):
    """One alternative per kind of answer seen in training, each with its own weights on the context."""
    ctx = gatekeep_context(obs)
    alts, moves = [], []
    for sig in vocabulary:
        action, compare, save, flags = sig
        tag = action + ("+compare" if compare else "") + ("+save" if save else "") + "".join("+" + x for x in flags)
        alts.append({tag + "|" + name: v for name, v in ctx.items()})
        moves.append(Move(action, flags=tuple(flags), save_default=save, compare=compare))
    return alts, moves


def talk_alternatives(obs: dict):
    """Stop talking, or ask one store about one topic, or counter one store."""
    cands = obs["candidates"]
    low = {c["seller"]: min(cell["price"] for o in c["offers"] for cell in o["cells"]) for c in cands}
    cheapest = min(low.values()) if low else 0
    ref = obs.get("ref_price") or 1
    may = bool(obs.get("rules", {}).get("seller_may_improve"))
    done = {"do:done": 1.0, "done*turns_left": float(obs.get("turns_left", 0))}
    if obs.get("asked"):
        done["done*already_asked"] = 1.0
    alts, moves = [done], [Move("done")]
    for c in cands:
        s = c["seller"]
        pricier = low[s] > cheapest
        gap = (low[s] - cheapest) * 10.0 / ref
        common = {"first_slot": 1.0} if c.get("position") == 1 else {}
        if obs["owner"].get("check_first") == s:
            common["default"] = 1.0
        common["known"] = _KNOWN[c.get("known", "known")]
        for topic in TOPICS:
            f = dict(common, **{"ask:" + topic: 1.0})
            if pricier:
                f["ask:" + topic + "*pricier"] = 1.0
            if may:
                f["ask:" + topic + "*may_improve"] = 1.0
            alts.append(f)
            moves.append(Move("ask", target=s, topic=topic))
        f = dict(common, **{"do:counter": 1.0, "counter*gap": gap})
        if may:
            f["counter*may_improve"] = 1.0
        alts.append(f)
        moves.append(Move("counter", target=s, price=max(1, cheapest)))
    return alts, moves


def same_move(kind: str, a: Move, b: Move) -> bool:
    """Whether two moves are the same for the engine (the reason text and a counter's price aside)."""
    if kind == "gatekeep":
        return gatekeep_signature(a) == gatekeep_signature(b)
    if kind == "pick":
        return (a.action, a.target, a.cell) == (b.action, b.target, b.cell)
    return (a.action, a.target, a.topic) == (b.action, b.target, b.topic)
