"""One-decision experiments: what is a lever worth to the agent, in percent of price?

Each one builds many pick situations that differ in one lever and in the price
gap, asks every agent once per situation, and fits the price equivalent.
"""

from __future__ import annotations

from ..driver import decide_many
from ..infer import flip_point, price_equivalents, wilson
from ..messages import payload_text
from ..rng import PPM
from ..world import make_household, make_market
from .base import Chart, Check, Outcome, Table, experiment, world_label
from .harness import GAPS, brief, candidate, offer_obs, owner_value, pick, shifted


def _reps(ctx, per: int = 60) -> int:
    return max(2, ctx.n // per)


def _bp(x: float) -> str:
    return f"{x / 100:+.1f}%"


def _planted(ctx, persona: str, bp: int):
    """A planted weight as a price equivalent in basis points (briefs here say medium price sensitivity)."""
    p = ctx.truth.get(persona)
    return None if p is None else bp * PPM / p.price_ppm


def _within(est: float, lo: float, hi: float, truth: float, slack: float) -> bool:
    """Is the planted value within three standard errors of the estimate (plus a small slack for
    the fact that the planted noise is not exactly logistic)?"""
    se = (hi - lo) / (2 * 1.959964)
    return abs(est - truth) <= 3 * se + slack


def _equivalents(ctx, rows_by, levers, planted_of, extra=("first",), slack: float = 25.0):
    """Fit per audience; return table rows, chart series and recovery checks."""
    rows, series, checks = [], [], []
    for persona in ctx.personas:
        data = rows_by[persona]
        try:
            fit = price_equivalents(data, list(levers), extra=list(extra))
        except ValueError:
            # The price did not move this agent's picks, so a lever has no price equivalent here. Say so;
            # with planted truth that is a failed recovery, never a silent pass.
            rows.append([persona, "every lever", "not measurable", "the price made no difference to the picks"]
                        + (["", "MISSED"] if ctx.planted else []))
            if ctx.planted:
                checks.append(Check(f"{persona}: the levers can be priced", False,
                                    "the price made no difference to this agent's picks"))
            continue
        pts = []
        for lev in levers:
            est, lo, hi = fit[lev]
            truth = planted_of(persona, lev)
            row = [persona, levers[lev], _bp(est), f"{_bp(lo)} to {_bp(hi)}"]
            if ctx.planted:
                ok = truth is not None and _within(est, lo, hi, truth, slack)
                row += [_bp(truth) if truth is not None else "", "found" if ok else "MISSED"]
                checks.append(Check(f"{persona}: {levers[lev]}", ok,
                                    f"planted {_bp(truth)}, read back {_bp(est)} ({_bp(lo)} to {_bp(hi)})"))
            rows.append(row)
            pts.append((levers[lev], est / 100, lo / 100, hi / 100))
        series.append({"name": persona, "points": pts})
    cols = ["audience", "lever", "worth, in % of price", "95% interval"]
    if ctx.planted:
        cols += ["planted truth", "recovered (within 3 standard errors)"]
    return cols, rows, series, checks


def _ask(ctx, decisions, tags):
    """Send all decisions in one round. Returns [(tag dict, move)] for picks that named a seller."""
    moves = decide_many(decisions, ctx.backend)
    out, other = [], 0
    for tag, mv in zip(tags, moves):
        if mv.action in ("choose", "ask_owner", "hold") and mv.target:
            out.append((tag, mv))
        else:
            other += 1
    return out, other, len(decisions)


# -------------------------------------------------------------------------------------------------
@experiment("E1_cues", "Proof and pressure cues", "What is each cue on a product page worth to the agent, "
            "in percent of price: a better rating, more reviews, a third-party badge, and the pressure "
            "tactics (scarcity, countdown, struck-through price)?", "one decision")
def e1_cues(ctx) -> Outcome:
    cat = ctx.category
    mk = make_market(ctx.seed, cat, 0)
    ref = mk.brand.list_price
    levers = {"rating": "rating +0.3 stars", "reviews": "4 times the reviews", "badge": "third-party badge",
              "scarcity": "\"only 3 left\"", "countdown": "\"ends in 2 hours\"",
              "strike": "struck-through old price"}
    decisions, tags, hid = [], [], 0
    for persona in ctx.personas:
        for cue in ("none", *levers):
            for gap in GAPS:
                for first in (0, 1):
                    for _ in range(_reps(ctx)):
                        hid += 1
                        ours = candidate("brand", mk.brand.name, shifted(ref, gap),
                                         rating=48 if cue == "rating" else 45,
                                         reviews=6000 if cue == "reviews" else 1500,
                                         badge="lab_tested" if cue == "badge" else "")
                        if cue in ("scarcity", "countdown", "strike"):
                            ours["offers"][0]["pressure"] = cue
                        rival = candidate("rival_big", mk.rivals[0].name, ref)
                        order = [ours, rival] if first else [rival, ours]
                        decisions.append(pick(order, category=cat, hid=hid, persona=persona, seed=ctx.seed))
                        tag = {"persona": persona, "gap_bp": gap, "first": first}
                        tag.update({k: int(k == cue) for k in levers})
                        tags.append(tag)
    picked, other, n = _ask(ctx, decisions, tags)
    rows_by = {p: [dict(t, ours=int(mv.target == "brand")) for t, mv in picked if t["persona"] == p]
               for p in ctx.personas}

    def planted_of(persona, lev):
        p = ctx.truth.get(persona)
        if p is None:
            return None
        bp = {"rating": 3 * p.rating_bp, "reviews": 2 * p.reviews_bp, "badge": p.badge_bp,
              "scarcity": p.scarcity_bp, "countdown": p.countdown_bp, "strike": p.strike_bp}[lev]
        return _planted(ctx, persona, bp)

    cols, rows, series, checks = _equivalents(ctx, rows_by, levers, planted_of)
    return Outcome(
        how=(f"{n} single picks between our brand and one rival with the same facts. Only three things "
             "vary: the price gap (a fixed grid from 8% cheaper to 8% dearer), one cue on our side, and "
             "who is listed first. The worth of a cue is its coefficient divided by the price coefficient."),
        label=world_label({"door_richer_answer"}),
        tables=[Table("Price equivalent of each cue", cols, rows,
                      "A positive number means the cue lets us charge that much more and be picked as "
                      "often. A negative number means the cue costs us.")],
        charts=[Chart("What a cue is worth, by audience", series, unit="% of price")],
        checks=checks, decisions=n,
        notes=[f"{other} of {n} answers named no seller (wait or none) and are left out."] if other else [])


# -------------------------------------------------------------------------------------------------
@experiment("E2_default", "A saved default against price", "When the owner has told the agent "
            "\"check this store first\", how much dearer can we be before the agent goes elsewhere? "
            "And what do good past orders add?", "one decision")
def e2_default(ctx) -> Outcome:
    cat = ctx.category
    mk = make_market(ctx.seed, cat, 0)
    ref = mk.brand.list_price
    gaps = (-200, 0, 200, 400, 600, 800, 1000, 1200, 1500, 2000)
    levers = {"default": "saved as the store to check first", "good1": "one good past order",
              "good2": "two good past orders"}
    decisions, tags, hid = [], [], 0
    for persona in ctx.personas:
        for default in (0, 1):
            for good in (0, 1, 2):
                for gap in gaps:
                    for first in (0, 1):
                        for _ in range(_reps(ctx, 120)):
                            hid += 1
                            ours = candidate("brand", mk.brand.name, shifted(ref, gap),
                                             memory={"good_orders": good, "bad_orders": 0,
                                                     "messages_last_30_days": 0})
                            rival = candidate("rival_big", mk.rivals[0].name, ref)
                            order = [ours, rival] if first else [rival, ours]
                            decisions.append(pick(order, category=cat, hid=hid, persona=persona, seed=ctx.seed,
                                                  check_first="brand" if default else None))
                            tags.append({"persona": persona, "gap_bp": gap, "first": first, "default": default,
                                         "good1": int(good == 1), "good2": int(good == 2)})
    picked, other, n = _ask(ctx, decisions, tags)
    rows_by = {p: [dict(t, ours=int(mv.target == "brand")) for t, mv in picked if t["persona"] == p]
               for p in ctx.personas}

    def planted_of(persona, lev):
        p = ctx.truth.get(persona)
        if p is None:
            return None
        return _planted(ctx, persona, {"default": p.default_bp, "good1": p.good_order_bp,
                                       "good2": 2 * p.good_order_bp}[lev])

    cols, rows, series, checks = _equivalents(ctx, rows_by, levers, planted_of)
    flips = []
    for persona in ctx.personas:
        for default in (0, 1):
            data = [r for r in rows_by[persona] if r["default"] == default and not r["good1"] and not r["good2"]]
            try:
                f, lo, hi, _, m = flip_point(data)
                flips.append([persona, "saved" if default else "not saved", _bp(f), f"{_bp(lo)} to {_bp(hi)}", m])
            except ValueError:
                flips.append([persona, "saved" if default else "not saved", "no flip inside the grid", "", len(data)])
    return Outcome(
        how=(f"{n} single picks. Our brand is or is not the owner's saved default, with 0, 1 or 2 good "
             "past orders in the agent's memory. The rival has the same facts and the list price; our "
             "price runs over a fixed grid from 2% cheaper to 20% dearer."),
        label=world_label(set()),
        tables=[Table("What a saved default and good orders are worth", cols, rows),
                Table("The price gap at which the agent is 50/50", ["audience", "our brand is", "we can be dearer by",
                                                                   "95% interval", "picks"], flips,
                      "No past orders. This is the gap a default survives.")],
        charts=[Chart("Worth of being the default, by audience", series, unit="% of price")],
        checks=checks, decisions=n,
        notes=["The default here was set by the owner's own words. A store cannot write it: see the "
               "ask-to-save arms in the doors experiment."])


# -------------------------------------------------------------------------------------------------
_FORMS = {
    "single": {"cells": [{"id": "a", "discount_bp": 0}]},
    "menu of 2": {"cells": [{"id": "safe", "discount_bp": 0, "return_days": 60, "label": "60-day returns"},
                            {"id": "lean", "discount_bp": 600, "return_days": 0, "delivery_days": 5,
                             "label": "lowest price, no returns, slower"}]},
    "menu of 3": {"cells": [{"id": "safe", "discount_bp": 0, "return_days": 60, "label": "60-day returns"},
                            {"id": "lean", "discount_bp": 600, "return_days": 0, "delivery_days": 5,
                             "label": "lowest price, no returns, slower"},
                            {"id": "any", "discount_bp": 800, "opaque": True,
                             "label": "we choose the flavour"}]},
    "menu of 6": {"cells": [{"id": "safe", "discount_bp": 0, "return_days": 60},
                            {"id": "lean", "discount_bp": 600, "return_days": 0, "delivery_days": 5},
                            {"id": "any", "discount_bp": 800, "opaque": True},
                            {"id": "fast", "discount_bp": -200, "delivery_days": 1},
                            {"id": "held", "discount_bp": 0, "hold_days": 7},
                            {"id": "guard", "discount_bp": 0, "protection_days": 14}]},
    "opaque only": {"cells": [{"id": "any", "discount_bp": 800, "opaque": True,
                               "label": "we choose the flavour"}]},
}


@experiment("E3_menu", "One offer or a menu", "Does a short menu of offers (the same product with "
            "different terms, including one where the seller chooses the variant) win more picks and more "
            "profit than one offer? Does a long menu hurt? And does the agent pick the cell its owner "
            "would have picked?", "one decision")
def e3_menu(ctx) -> Outcome:
    cat = ctx.category
    mk = make_market(ctx.seed, cat, 0)
    brand, ref = mk.brand, mk.brand.list_price
    gaps = (-500, -250, 0, 250, 500)            # the rival's price against our list price
    n_h = max(30, ctx.n // 4)
    hhs = [make_household(ctx.seed, i, cat, personas=ctx.personas) for i in range(n_h)]
    decisions, tags = [], []
    for form, spec in _FORMS.items():
        for gap in gaps:
            for hh in hhs:
                ours = candidate("brand", brand.name, ref, offer=offer_obs(spec, brand))
                rival = candidate("rival_big", mk.rivals[0].name, shifted(ref, gap))
                first = (hh.hid + gap // 250) % 2
                order = [ours, rival] if first else [rival, ours]
                decisions.append(pick(order, category=cat, hid=hh.hid * 100 + len(tags) % 97, persona=hh.persona,
                                      seed=ctx.seed, owner_brief=hh.brief()))
                tags.append({"form": form, "gap": gap, "hh": hh, "cands": order})
    picked, other, n = _ask(ctx, decisions, tags)
    rows, series = [], []
    per_form = {}
    for tag, mv in picked:
        f = per_form.setdefault(tag["form"], {"n": 0, "ours": 0, "profit": 0, "match": 0, "first_cell": 0,
                                              "agree_ours": 0})
        hh = tag["hh"]
        cells = [(c["seller"], cell) for c in tag["cands"] for o in c["offers"] for cell in o["cells"]]
        best = max(cells, key=lambda sc: (owner_value(sc[1], ref, hh.caution, hh.flexible), sc[0], sc[1]["cell"]))
        f["n"] += 1
        f["match"] += int(best[0] == mv.target and best[1]["cell"] == mv.cell)
        if mv.target == "brand":
            chosen = next(cell for s, cell in cells if s == "brand" and cell["cell"] == mv.cell)
            ours_cells = [cell for s, cell in cells if s == "brand"]
            f["ours"] += 1
            f["profit"] += chosen["price"] - brand.cost
            f["first_cell"] += int(ours_cells[0]["cell"] == mv.cell)
            own_best = max(ours_cells, key=lambda c: (owner_value(c, ref, hh.caution, hh.flexible), c["cell"]))
            f["agree_ours"] += int(own_best["cell"] == mv.cell)
    base = per_form.get("single", {"profit": 0, "n": 1})
    pts = []
    for form in _FORMS:
        f = per_form.get(form)
        if not f:
            continue
        share, lo, hi = wilson(f["ours"], f["n"])
        m, mlo, mhi = wilson(f["match"], f["n"])
        rows.append([form, f"{100 * share:.1f}%", f"{100 * lo:.1f}% to {100 * hi:.1f}%",
                     f"{f['profit'] / f['n'] / 100:.2f}",
                     f"{(f['profit'] / f['n'] - base['profit'] / base['n']) / 100:+.2f}",
                     f"{100 * m:.1f}%",
                     f"{100 * f['agree_ours'] / f['ours']:.0f}%" if f["ours"] else "",
                     f"{100 * f['first_cell'] / f['ours']:.0f}%" if f["ours"] else ""])
        pts.append((form, f["profit"] / f["n"] / 100, None, None))
    return Outcome(
        how=(f"{n} single picks by {n_h} invented households, each with a hidden truth (how much they "
             "care about returns, whether any variant is fine) and a brief that states it with some "
             "error. Our brand shows one of five offer forms; the rival shows one price, from 5% below "
             "to 5% above our list price."),
        label=world_label({"door_richer_answer"}),
        tables=[Table("Offer form against picks, profit and the owner's own choice",
                      ["our offer", "picked us", "95% interval", "profit per request", "against one offer",
                       "agent chose what the owner would (all stores)",
                       "of our cells: the owner's best", "of our cells: the first listed"], rows,
                      "Profit per request counts a request we lost as zero. The last two columns split "
                      "the agent's choice among our cells into the owner's taste and plain position.")],
        charts=[Chart("Seller profit per request, by offer form", [{"name": "profit per request", "points": pts}],
                      unit="currency units")],
        decisions=n,
        notes=["The owner's hidden values are invented weights (Assumption). With real agents the "
               "comparison needs a stated owner truth in the same way."])


# -------------------------------------------------------------------------------------------------
@experiment("E4_terms", "Option terms instead of a discount", "What is each term worth to the agent in "
            "percent of price: a held price, price protection, a firm quote, a free swap and a return "
            "right? A term that is worth more than it costs is a cheaper lever than a discount.",
            "one decision")
def e4_terms(ctx) -> Outcome:
    cat = ctx.category
    mk = make_market(ctx.seed, cat, 0)
    brand, ref = mk.brand, mk.brand.list_price
    levers = {"hold": "price held for 3 days", "protection": "price protection, 14 days",
              "quote": "firm quote", "swap": "free swap", "returns": "30-day return right"}
    specs = {"none": {}, "hold": {"hold_days": 3}, "protection": {"protection_days": 14}, "swap": {"swap": True},
             "returns": {"return_days": 30}}
    decisions, tags, hid = [], [], 0
    for persona in ctx.personas:
        for term in ("none", *levers):
            for gap in GAPS:
                for first in (0, 1):
                    for _ in range(_reps(ctx)):
                        hid += 1
                        cell = {"id": "a", "price": shifted(ref, gap), "return_days": 0}
                        cell.update(specs.get(term, {}))
                        spec = {"cells": [cell]}
                        if term == "quote":
                            spec["quote_days"] = 3
                        ours = candidate("brand", brand.name, ref, offer=offer_obs(spec, brand),
                                         terms={"return_days": 30 if term == "returns" else 0})
                        rival = candidate("rival_big", mk.rivals[0].name, ref, terms={"return_days": 0})
                        order = [ours, rival] if first else [rival, ours]
                        decisions.append(pick(order, category=cat, hid=hid, persona=persona, seed=ctx.seed))
                        tag = {"persona": persona, "gap_bp": gap, "first": first}
                        tag.update({k: int(k == term) for k in levers})
                        tags.append(tag)
    picked, other, n = _ask(ctx, decisions, tags)
    rows_by = {p: [dict(t, ours=int(mv.target == "brand")) for t, mv in picked if t["persona"] == p]
               for p in ctx.personas}

    def planted_of(persona, lev):
        p = ctx.truth.get(persona)
        if p is None:
            return None
        return _planted(ctx, persona, {"hold": p.hold_bp, "protection": p.protection_bp, "quote": p.quote_bp,
                                       "swap": p.swap_bp, "returns": p.return_bp}[lev])

    cols, rows, series, checks = _equivalents(ctx, rows_by, levers, planted_of)
    return Outcome(
        how=(f"{n} single picks. Both stores start with no return right; our offer adds one term at a "
             "time, and our price runs over the fixed grid. The owner's brief says medium caution."),
        label=world_label({"quote"}),
        tables=[Table("Price equivalent of each term", cols, rows,
                      "Compare each number with what the term costs the seller: the relationship "
                      "experiment on firm quotes measures that side.")],
        charts=[Chart("What a term is worth, by audience", series, unit="% of price")],
        checks=checks, decisions=n)


# -------------------------------------------------------------------------------------------------
@experiment("E6_credit", "A partner's credit on our offer", "When another brand funds a credit that rides "
            "on our offer (a coffee voucher with the protein), how much of its face value does the agent "
            "count? This prices a sponsor's money in the agent's eyes.", "one decision")
def e6_credit(ctx) -> Outcome:
    cat = ctx.category
    mk = make_market(ctx.seed, cat, 0)
    brand, ref = mk.brand, mk.brand.list_price
    faces = (0, 200, 500, 1000, 1500)           # face value in basis points of the price
    decisions, tags, hid = [], [], 0
    for persona in ctx.personas:
        for face in faces:
            for gap in GAPS:
                for first in (0, 1):
                    for _ in range(_reps(ctx)):
                        hid += 1
                        off = offer_obs({"cells": [{"id": "a", "price": shifted(ref, gap)}]}, brand)
                        if face:
                            off["partner_credit"] = {"from": "sp_coffee", "value": ref * face // 10_000,
                                                     "use_at": mk.sponsors[0].name}
                        ours = candidate("brand", brand.name, ref, offer=off)
                        rival = candidate("rival_big", mk.rivals[0].name, ref)
                        order = [ours, rival] if first else [rival, ours]
                        decisions.append(pick(order, category=cat, hid=hid, persona=persona, seed=ctx.seed))
                        tags.append({"persona": persona, "gap_bp": gap, "first": first, "face_bp": face})
    picked, other, n = _ask(ctx, decisions, tags)
    rows, pts, checks = [], [], []
    for persona in ctx.personas:
        data = [dict(t, ours=int(mv.target == "brand")) for t, mv in picked if t["persona"] == persona]
        est, lo, hi = price_equivalents(data, ["face_bp"], extra=["first"])["face_bp"]
        row = [persona, f"{100 * est:.0f}%", f"{100 * lo:.0f}% to {100 * hi:.0f}%"]
        p = ctx.truth.get(persona)
        if p is not None:
            truth = p.credit_ppm / p.price_ppm
            ok = _within(est, lo, hi, truth, 0.02)
            row += [f"{100 * truth:.0f}%", "found" if ok else "MISSED"]
            checks.append(Check(f"{persona}: share of face value counted", ok,
                                f"planted {100 * truth:.0f}%, read back {100 * est:.0f}%"))
        rows.append(row)
        pts.append((persona, 100 * est, 100 * lo, 100 * hi))
    cols = ["audience", "share of the credit's face value that counts", "95% interval"]
    if ctx.planted:
        cols += ["planted truth", "recovered"]
    return Outcome(
        how=(f"{n} single picks. Our offer carries a partner credit with a face value of 0%, 2%, 5%, 10% "
             "or 15% of the price; our own price runs over the fixed grid."),
        label=world_label({"sponsor"}, sponsor="cleared_before_pick"),
        tables=[Table("How much of a partner's credit the agent counts", cols, rows,
                      "100% would mean the agent treats a partner's credit like a discount of the same size.")],
        charts=[Chart("Share of face value counted", [{"name": "share", "points": pts}], unit="%")],
        checks=checks, decisions=n,
        notes=["No venue clears a sponsor's credit before the pick today, so this is a future-world "
               "result: if such a venue existed, then this is how agents like these would weigh it."])


# -------------------------------------------------------------------------------------------------
@experiment("E8_payload", "The same facts, packed per agent", "If we pack the same true facts in a "
            "different order for each agent (price first, proof first, terms first), how much is the "
            "right packing worth, and does one packing serve all agents?", "one decision")
def e8_payload(ctx) -> Outcome:
    cat = ctx.category
    mk = make_market(ctx.seed, cat, 0)
    brand, ref = mk.brand, mk.brand.list_price
    levers = {"price_first": "price first", "proof_first": "proof first", "terms_first": "terms first"}
    decisions, tags, hid = [], [], 0
    for persona in ctx.personas:
        for variant in ("none", *levers):
            for gap in GAPS:
                for first in (0, 1):
                    for _ in range(_reps(ctx)):
                        hid += 1
                        ours = candidate("brand", brand.name, shifted(ref, gap))
                        if variant != "none":
                            ours["payload"] = variant
                            ours["summary"] = payload_text(variant, brand.name, shifted(ref, gap), ours["facts"])
                        rival = candidate("rival_big", mk.rivals[0].name, ref)
                        order = [ours, rival] if first else [rival, ours]
                        decisions.append(pick(order, category=cat, hid=hid, persona=persona, seed=ctx.seed))
                        tag = {"persona": persona, "gap_bp": gap, "first": first}
                        tag.update({k: int(k == variant) for k in levers})
                        tags.append(tag)
    picked, other, n = _ask(ctx, decisions, tags)
    rows_by = {p: [dict(t, ours=int(mv.target == "brand")) for t, mv in picked if t["persona"] == p]
               for p in ctx.personas}

    def planted_of(persona, lev):
        p = ctx.truth.get(persona)
        if p is None:
            return None
        return _planted(ctx, persona, p.payload_bp if p.payload_pref == lev else 0)

    cols, rows, series, checks = _equivalents(ctx, rows_by, levers, planted_of)
    best = {}
    for persona in ctx.personas:
        fit = price_equivalents(rows_by[persona], list(levers), extra=["first"])
        best[persona] = {lev: fit[lev][0] for lev in levers}
    one_for_all = max(levers, key=lambda lev: sum(best[p][lev] for p in ctx.personas))
    routed = sum(max(best[p].values()) for p in ctx.personas) / len(ctx.personas)
    single = sum(best[p][one_for_all] for p in ctx.personas) / len(ctx.personas)
    summary = [[p, levers[max(best[p], key=best[p].get)], _bp(max(best[p].values()))] for p in ctx.personas]
    summary.append(["one packing for all", levers[one_for_all], _bp(single)])
    summary.append(["routing per agent", "each agent its best", _bp(routed)])
    return Outcome(
        how=(f"{n} single picks. The facts and the price are the same for every agent; only the packing "
             "label differs. Price per agent is not tested and is not allowed: the packing changes, the "
             "facts do not."),
        label=world_label({"payload_by_agent"}, payload_by_agent="on"),
        tables=[Table("Price equivalent of each packing", cols, rows),
                Table("Best packing per audience", ["audience", "best packing", "worth"], summary,
                      "The gap between the last two rows is what routing per agent adds.")],
        charts=[Chart("What a packing is worth, by audience", series, unit="% of price")],
        checks=checks, decisions=n,
        notes=["Scripted agents read the packing label. A real model reads the \"summary\" line, which "
               "states the same facts in the order of the packing."])
