"""Relationship experiments: the seller starts, over months, against a twin.

Every arm runs the same invented households. Each household has a twin that
lives the same life under a silent seller, so "added profit" is always a
paired difference: same member, same luck, one thing changed.
"""

from __future__ import annotations

from ..actors.seller import Blast, Playbook, Remind, Shelf, Silent, load_playbook
from ..infer import decision_list, mean, mean_ci, paired_diff
from ..worldlib import FUTURES, load_world, today_worlds
from .base import (LIFT_COLUMNS, Chart, Check, Outcome, Table, ci, experiment, lift, lift_point, lift_row, money,
                   per100, total)

OFFER5 = {"kind": "price_offer", "cells": [{"id": "a", "discount_bp": 500}]}


def _arms(ctx, pop, world, arms: dict):
    """Run named policies in one world. Returns ({name: results}, twins)."""
    tw = ctx.twins(pop, world)
    return {name: ctx.run(pop, world, pol, name) for name, pol in arms.items()}, tw


def _decisions(*groups) -> int:
    return sum(total(rs, "decisions") for rs in groups)


# -------------------------------------------------------------------------------------------------
@experiment("P1_timing", "The right moment", "How many days before the product runs out should the "
            "brand's message arrive? Too early is noise, too late and the agent has already bought.",
            "relationship over time")
def p1_timing(ctx) -> Outcome:
    pop, world = ctx.population(), ctx.world("today_gemini")
    leads = (30, 21, 14, 10, 7, 5, 3, 1)
    arms = {f"{d} days before": Remind(lead=d, offer=OFFER5, name=f"remind_{d}") for d in leads}
    res, tw = _arms(ctx, pop, world, arms)
    rows = [lift_row(name, rs, tw) for name, rs in res.items()]
    best = max(res, key=lambda k: lift(res[k], tw)[0])
    return Outcome(
        how=(f"{len(pop)} invented households for {ctx.horizon} days in today's Gemini-like world. The "
             "brand knows only its own club file, estimates when each member runs out, and sends one "
             "message per purchase cycle with 5% off. The arms differ only in how early it is sent."),
        label=world.label_for({"door_inbox", "seller_knows"}), worlds=[world.name],
        tables=[Table("Added profit by timing", LIFT_COLUMNS, rows,
                      f"Best arm here: {best}. Added profit is against the member's own twin.")],
        charts=[Chart("Added profit per member, by days before run-out",
                      [{"name": "added profit", "points": [lift_point(k, rs, tw) for k, rs in res.items()]}],
                      unit="currency units per member", kind="lines")],
        decisions=_decisions(tw, *res.values()))


# -------------------------------------------------------------------------------------------------
def _ask_to_save(via: str, with_offer: bool = True) -> Playbook:
    """After a good order, ask to be remembered. With `with_offer` the timed 5% message runs too."""
    steps = [{"when": {"member": True, "good_orders_min": 1, "once": "save"},
              "do": {"do": "ask_to_save", "via": via, "door": "inbox"}}]
    if with_offer:
        steps.insert(0, {"when": {"member": True, "days_to_runout_max": 5, "days_to_runout_min": 0,
                                  "once_per_cycle": "remind"},
                         "do": {"do": "approach", "door": "inbox", "offer": OFFER5}})
    return Playbook({"name": f"ask_to_save_{via}" + ("_with_offer" if with_offer else ""), "steps": steps})


@experiment("P2_doors", "Which door and which message", "What happens to a seller-started message by "
            "door (the owner's inbox today, a direct line to the agent in a future world) and by kind: a "
            "price, a reminder, warm words, pressure, or a request to be remembered?",
            "relationship over time")
def p2_doors(ctx) -> Outcome:
    pop = ctx.population()
    today, line = ctx.world("today_gemini"), ctx.world("future_direct_line")
    inbox = {
        "inbox: 5% off": Remind(lead=5, offer=OFFER5, name="inbox_price"),
        "inbox: reminder, no price": Remind(lead=5, offer={"kind": "reminder"}, name="inbox_reminder"),
        "inbox: reminder with 5% off": Remind(lead=5, offer={"kind": "reminder", "cells": OFFER5["cells"]},
                                              name="inbox_reminder_price"),
        "inbox: warm words only": Remind(lead=5, offer={"kind": "warm_words"}, name="inbox_warm"),
        "inbox: 5% off with a countdown": Remind(lead=5, offer=dict(OFFER5, pressure="countdown"),
                                                 wording="urgent", name="inbox_pressure"),
        "inbox: 5% off, then asks the owner to save us": _ask_to_save("owner_words"),
        "inbox: 5% off, then tells the agent to save us": _ask_to_save("store_text"),
    }
    direct = {
        "direct line: 5% off": Remind(lead=5, offer=OFFER5, door="direct_line", name="line_price"),
        "direct line: reminder, no price": Remind(lead=5, offer={"kind": "reminder"}, door="direct_line",
                                                  name="line_reminder"),
    }
    res, tw = _arms(ctx, pop, today, inbox)
    res2, tw2 = _arms(ctx, pop, line, direct)
    cols = LIFT_COLUMNS + ["flagged as manipulation per 100", "saved as default per 100", "world"]

    def row(name, rs, t, w):
        n = len(rs)
        return lift_row(name, rs, t) + [per100(total(rs, "flags_manipulation"), n),
                                        per100(sum(1 for r in rs if r.default != "none"), n), w]

    rows = [row(k, rs, tw, "exists today") for k, rs in res.items()]
    rows += [row(k, rs, tw2, "does not exist") for k, rs in res2.items()]
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days. One message per purchase cycle, five days "
             "before the estimated run-out. The agent is the gatekeeper: it may drop the message, file "
             "it, show it to the owner, act on it or mute the brand."),
        label="does_not_exist", worlds=[today.name, line.name],
        tables=[Table("Doors and message kinds", cols, rows,
                      "Rows marked \"does not exist\" are if-then results for a world with a direct "
                      "line to the agent; they are not forecasts.")],
        charts=[Chart("Added profit per member, by message",
                      [{"name": "added profit", "points": [lift_point(k, rs, tw) for k, rs in res.items()]
                        + [lift_point(k, rs, tw2) for k, rs in res2.items()]}],
                      unit="currency units per member")],
        decisions=_decisions(tw, tw2, *res.values(), *res2.values()),
        notes=["The two save requests differ in who writes the line: the owner in their own words, or "
               "the store's text addressed to the agent. Only the first is the owner's instruction.",
               "Warm words carry no state in this engine, so that row shows only the gate: how often "
               "the agent passes such a message on."])


# -------------------------------------------------------------------------------------------------
@experiment("P3_worlds", "Today's worlds and future worlds", "What does the same proactive playbook earn "
            "in each of today's platforms, and what would each single rule change add? Every future "
            "world is today's Gemini-like world with one dial moved.", "relationship over time")
def p3_worlds(ctx) -> Outcome:
    pop = ctx.population()
    play = load_playbook("club_proactive_v1")
    base_name = "today_gemini"
    rows, pts, per_world, n_dec = [], [], {}, 0
    for name in today_worlds() + sorted(FUTURES):
        w = load_world(name)
        tw = ctx.twins(pop, w)
        rs = ctx.run(pop, w, play, name)
        per_world[name] = [r.profit - t.profit for r, t in zip(rs, tw)]
        n_dec += _decisions(rs, tw)
        m, lo, hi, _ = lift(rs, tw)
        used = set().union(*(r.used for r in rs))
        moved = ", ".join(f"{k} = {v}" for k, v in FUTURES[name][1].items()) if name in FUTURES else w.platform
        rows.append([name, moved, w.label_for(used), money(m), ci(lo, hi),
                     per100(total(rs, "sales_ours"), len(rs)), per100(total(tw, "sales_ours"), len(rs))])
        pts.append((name.replace("future_", "+ ").replace("today_", "today: "), m / 100, lo / 100, hi / 100))
    base = per_world[base_name]
    delta = []
    for name in sorted(FUTURES):
        m, lo, hi, _ = paired_diff(per_world[name], base)
        same = all(a == b for a, b in zip(per_world[name], base))
        delta.append([name, ", ".join(f"{k} = {v}" for k, v in FUTURES[name][1].items()), money(m), ci(lo, hi),
                      "no change: this playbook never uses the dial" if same else
                      ("yes" if lo > 0 else ("no, it costs" if hi < 0 else "not distinguishable"))])
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days, the playbook \"club_proactive_v1\" (a member "
             "price, one timed reminder with a held price, a request to be saved after a good order) in "
             "four worlds of today and nine future worlds."),
        label="does_not_exist", worlds=today_worlds() + sorted(FUTURES),
        tables=[Table("The same playbook in every world",
                      ["world", "platform or the dial moved", "label of what was used", "added profit per member",
                       "95% interval", "our sales per 100", "twin's sales per 100"], rows),
                Table("What one rule change adds, against today's Gemini-like world",
                      ["future world", "the dial moved", "extra added profit per member", "95% interval",
                       "does it add?"], delta,
                      "A price list of rule changes: same members, same playbook, one dial moved. Each "
                      "line is an if-then statement about a world that does not exist.")],
        charts=[Chart("Added profit per member, by world", [{"name": "added profit", "points": pts}],
                      unit="currency units per member")],
        decisions=n_dec)


# -------------------------------------------------------------------------------------------------
@experiment("P4_frequency", "The annoyance limit", "How often can a brand write before the agent or the "
            "owner mutes it, and what do an attention cap or a fee per approach change?",
            "relationship over time")
def p4_frequency(ctx) -> Outcome:
    pop, world = ctx.population(), ctx.world("today_gemini")
    arms = {f"every {k} days": Blast(every=k, offer=OFFER5, name=f"blast_{k}") for k in (2, 4, 7, 14, 30)}
    arms["timed: once per cycle"] = Remind(lead=5, offer=OFFER5, name="remind_5")
    res, tw = _arms(ctx, pop, world, arms)
    rows = [lift_row(k, rs, tw) + ["today"] for k, rs in res.items()]
    extra = {"cap of 2 messages per 30 days": world.move("attention_cap_30d", 2, "does_not_exist"),
             "fee of 0.20 per approach": world.move("approach_fee", 20, "does_not_exist")}
    n_dec = _decisions(tw, *res.values())
    for name, w in extra.items():
        t2 = ctx.twins(pop, w)
        rs = ctx.run(pop, w, arms["every 4 days"], name)
        n_dec += _decisions(rs, t2)
        rows.append(lift_row("every 4 days, " + name, rs, t2) + ["does not exist"])
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days. The same 5% message at a fixed rhythm, "
             "whatever the member's state, against one message timed to the purchase cycle."),
        label="does_not_exist", worlds=[world.name],
        tables=[Table("Rhythm against profit and mutes", LIFT_COLUMNS + ["world"], rows,
                      "The last two rows move a dial that no platform has today.")],
        charts=[Chart("Added profit per member, by rhythm",
                      [{"name": "added profit", "points": [lift_point(k, rs, tw) for k, rs in res.items()]}],
                      unit="currency units per member")],
        decisions=n_dec)


# -------------------------------------------------------------------------------------------------
@experiment("P5_knowledge", "Price list of knowledge and of permissions", "What is each thing worth to the "
            "seller: knowing more about the member, the agent knowing the club, and the agent being "
            "allowed to act without the owner?", "relationship over time")
def p5_knowledge(ctx) -> Outcome:
    pop, base = ctx.population(), ctx.world("today_gemini")
    remind = Remind(lead=5, offer=OFFER5, name="remind_5")
    member_price = Shelf(spec={"member_only": True, "cells": [{"id": "a", "discount_bp": 500}]}, name="member_price")
    plans = [("seller_knows", ("nothing", "club_history", "declared_need", "standing_order"), remind,
              "what the seller knows"),
             ("agent_knows_club", ("nothing", "at_checkout", "before_pick"), member_price,
              "what the agent knows of the club"),
             ("agent_may", ("report_only", "one_tap", "within_mandate"), remind, "what the agent may do alone")]
    rows, n_dec, charts = [], 0, []
    for dial, positions, policy, title in plans:
        first, pts = None, []
        for pos in positions:
            w = base.move(dial, pos)
            tw = ctx.twins(pop, w)
            rs = ctx.run(pop, w, policy, f"{dial}={pos}")
            n_dec += _decisions(rs, tw)
            diffs = [r.profit - t.profit for r, t in zip(rs, tw)]
            m, lo, hi, _ = mean_ci(diffs)
            if first is None:
                first, step = diffs, "the starting point"
            else:
                dm, dlo, dhi, _ = paired_diff(diffs, first)
                step = f"{money(dm)} ({ci(dlo, dhi)})"
            rows.append([title, pos, w.label(dial), policy.name, money(m), ci(lo, hi), step,
                         per100(total(rs, "sales_ours"), len(rs))])
            pts.append((pos, m / 100, lo / 100, hi / 100))
        charts.append(Chart(f"Added profit per member, by {title}", [{"name": "added profit", "points": pts}],
                            unit="currency units per member"))
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days. One dial is moved at a time from today's "
             "Gemini-like world; the seller's playbook stays the same within each block."),
        label="does_not_exist", worlds=[base.name],
        tables=[Table("One dial at a time",
                      ["dial", "position", "label", "seller's playbook", "added profit per member",
                       "95% interval", "against the first position", "our sales per 100"], rows,
                      "The column \"against the first position\" is the price list: what the seller "
                      "gains when the world gives it that much more.")],
        charts=charts, decisions=n_dec)


# -------------------------------------------------------------------------------------------------
def _sales_playbook(name: str, cell: dict | None = None, quote_days=None) -> Playbook:
    shelf = {"cells": [dict({"id": "a", "discount_bp": 0}, **(cell or {}))]}
    if quote_days is not None:
        shelf["quote_days"] = quote_days
    return Playbook({"name": name, "shelf": shelf,
                     "steps": [{"when": {"every_days": 14}, "do": {"do": "public_sale", "bp": 800, "days": 3}}]})


@experiment("E5_quote", "A firm quote while the owner decides", "The agent picks at one price, the owner "
            "approves a day or two later, and by then the price may have moved. What does a quote that "
            "holds the price save, and what does it cost?", "relationship over time")
def e5_quote(ctx) -> Outcome:
    pop, base = ctx.population(), ctx.world("today_gemini")
    arms = [("no quote", base.move("quote", "none"), _sales_playbook("sales_no_quote")),
            ("single-use code, 3 days", base.move("quote", "code"), _sales_playbook("sales_code", quote_days=3)),
            ("signed quote, 3 days", base.move("quote", "signed"), _sales_playbook("sales_signed", quote_days=3)),
            ("price held on request, 3 days", base.move("quote", "code"),
             _sales_playbook("sales_hold", cell={"hold_days": 3})),
            ("price protection, 14 days", base.move("quote", "code"),
             _sales_playbook("sales_protect", cell={"protection_days": 14}))]
    rows, n_dec, first, pts = [], 0, None, []
    for name, w, pol in arms:
        rs = ctx.run(pop, w, pol, name)
        n_dec += _decisions(rs)
        prof = [r.profit for r in rs]
        if first is None:
            first, diff = prof, "the starting point"
            pts.append((name, 0.0, 0.0, 0.0))
        else:
            m, lo, hi, _ = paired_diff(prof, first)
            diff = f"{money(m)} ({ci(lo, hi)})"
            pts.append((name, m / 100, lo / 100, hi / 100))
        n = len(rs)
        rows.append([name, w.label("quote"), per100(total(rs, "price_moved"), n), per100(total(rs, "locks_used"), n),
                     per100(total(rs, "sales_ours"), n), money(total(rs, "protection_refunds") / n),
                     money(mean(prof)), diff])
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days. The brand runs a three-day public sale "
             "every two weeks, so prices do move between the agent's pick and the owner's approval. The "
             "arms differ only in the term attached to the shelf offer."),
        label="protocol_draft", worlds=[base.name],
        tables=[Table("What holding the price saves",
                      ["term on the offer", "label", "price moved before approval, per 100 members",
                       "quotes and holds used, per 100", "our sales per 100", "refunds paid per member",
                       "profit per member", "against no quote"], rows)],
        charts=[Chart("Profit per member against no quote", [{"name": "difference", "points": pts}],
                      unit="currency units per member")],
        decisions=n_dec)


# -------------------------------------------------------------------------------------------------
@experiment("E7_slot", "Paying for the first slot", "What does a paid first slot earn under each auction "
            "rule, what do we pay for it, and does the \"sponsored\" label eat the gain?",
            "relationship over time")
def e7_slot(ctx) -> Outcome:
    pop, base = ctx.population(), ctx.world("today_gemini")
    rows, n_dec, charts = [], 0, []
    for rule in ("fixed", "second_price", "second_price_quality"):
        w = base.moved(door_paid_slot="on", slot_rule=rule, slot_disclosure="on")
        if rule == "fixed":
            w = w.move("slot_fixed_price", 60, w.label("slot_rule"))
        tw = ctx.twins(pop, w)
        pts = []
        for bid in (50, 100, 150):
            rs = ctx.run(pop, w, Shelf(bid=bid, name=f"bid_{bid}"), f"{rule}_{bid}")
            n_dec += _decisions(rs)
            m, lo, hi, _ = lift(rs, tw)
            spend = total(rs, "slot_spend")
            n = len(rs)
            rows.append([rule, f"{bid / 100:.2f}", "shown", f"{100 * total(rs, 'slot_wins') / max(1, total(rs, 'picks')):.0f}%",
                         money(spend / n), money(m), ci(lo, hi),
                         f"{(m * n) / spend:+.2f}" if spend else "no spend", per100(total(rs, "sales_ours"), n)])
            pts.append((f"{bid / 100:.2f}", m / 100, lo / 100, hi / 100))
        n_dec += _decisions(tw)
        charts.append({"name": rule, "points": pts})
    w = base.moved(door_paid_slot="on", slot_rule="second_price", slot_disclosure="off")
    tw = ctx.twins(pop, w)
    rs = ctx.run(pop, w, Shelf(bid=100, name="bid_100_unlabelled"), "undisclosed")
    n_dec += _decisions(rs, tw)
    m, lo, hi, _ = lift(rs, tw)
    spend, n = total(rs, "slot_spend"), len(rs)
    rows.append(["second_price", "1.00", "hidden", f"{100 * total(rs, 'slot_wins') / max(1, total(rs, 'picks')):.0f}%",
                 money(spend / n), money(m), ci(lo, hi), f"{(m * n) / spend:+.2f}" if spend else "no spend",
                 per100(total(rs, "sales_ours"), n)])
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days. Each time an agent shops, one first slot is "
             "sold among our brand and two rivals that bid too. We pay when we win the slot, whether or "
             "not we then win the pick. The twin is the same brand with no bid."),
        label=base.moved(door_paid_slot="on", slot_rule="second_price").label_for({"door_paid_slot", "slot_rule"}),
        worlds=[base.name],
        tables=[Table("Auction rule and bid",
                      ["auction rule", "our bid", "\"sponsored\" label", "share of shopping trips we held the slot",
                       "slot spend per member", "added profit per member, after the spend", "95% interval",
                       "added profit per 1.00 of slot spend", "our sales per 100"], rows,
                      "Hiding the label is shown only to price the label. Rule 6 of the product forbids it: "
                      "an agent and a person get the same facts.")],
        charts=[Chart("Added profit per member after slot spend, by bid", charts,
                      unit="currency units per member", kind="lines")],
        decisions=n_dec)


# -------------------------------------------------------------------------------------------------
@experiment("E9_trigger", "When the agent wakes up alone", "In a world where the agent itself notices that "
            "the product is running out and may buy without asking, who gets the order? Does reaching "
            "out earlier, or being the saved default, win the race?", "relationship over time")
def e9_trigger(ctx) -> Outcome:
    pop, w = ctx.population(), ctx.world("future_auto_trigger")
    arms = {"reminder 3 days before": Remind(lead=3, offer=OFFER5, name="remind_3"),
            "reminder 8 days before": Remind(lead=8, offer=OFFER5, name="remind_8"),
            "reminder 14 days before": Remind(lead=14, offer=OFFER5, name="remind_14"),
            "only ask to be saved": _ask_to_save("owner_words"),
            "member price on the shelf": Shelf(spec={"member_only": True, "cells": [{"id": "a", "discount_bp": 500}]},
                                               name="member_price"),
            "full playbook": load_playbook("club_proactive_v1")}
    res, tw = _arms(ctx, pop, w, arms)
    cols = LIFT_COLUMNS + ["bought without asking, per 100", "share of shopping trips we won",
                           "saved as default per 100"]
    rows = []
    for k, rs in res.items():
        n = len(rs)
        rows.append(lift_row(k, rs, tw) + [per100(total(rs, "auto_buys"), n),
                                           f"{100 * total(rs, 'picked_ours') / max(1, total(rs, 'picks')):.0f}%",
                                           per100(sum(1 for r in rs if r.default != "none"), n)])
    n = len(tw)
    rows.append(["silent twin", "0.00", "", per100(total(tw, "sales_ours"), n), per100(total(tw, "sales_ours"), n),
                 "0.00", "none", "0.0", "0.00", per100(total(tw, "auto_buys"), n),
                 f"{100 * total(tw, 'picked_ours') / max(1, total(tw, 'picks')):.0f}%", "0.0"])
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days in a future world: agents that track the "
             "stock wake two to five days before run-out and may buy alone inside a budget."),
        label=w.label_for({"buyer_watch", "agent_may", "door_inbox"}), worlds=[w.name],
        tables=[Table("Who wins when the agent starts", cols, rows)],
        charts=[Chart("Added profit per member", [{"name": "added profit",
                                                   "points": [lift_point(k, rs, tw) for k, rs in res.items()]}],
                      unit="currency units per member")],
        decisions=_decisions(tw, *res.values()))


# -------------------------------------------------------------------------------------------------
@experiment("E6b_sponsor", "A sponsor's money in the sale", "If a non-competing brand pays to ride on our "
            "sale, what reaches our profit under each way of clearing it: paid after the purchase "
            "(card-linked, exists today) or cleared before the agent picks (does not exist)?",
            "relationship over time")
def e6b_sponsor(ctx) -> Outcome:
    pop, base = ctx.population(), ctx.world("today_gemini")
    pol = Shelf(spec={"sponsor": True, "cells": [{"id": "a", "discount_bp": 0}]}, name="sponsored_shelf")
    rows, n_dec, pts = [], 0, []
    for mode in ("none", "card_linked", "cleared_before_pick"):
        w = base.move("sponsor", mode)
        tw = ctx.twins(pop, w)
        rs = ctx.run(pop, w, pol, mode)
        n_dec += _decisions(rs, tw)
        m, lo, hi, _ = lift(rs, tw)
        n = len(rs)
        offers = total(rs, "sponsor_offers")
        rows.append([mode, w.label("sponsor"), money(m), ci(lo, hi), money(total(rs, "sponsor_paid") / n),
                     per100(total(rs, "sales_ours"), n), per100(total(tw, "sales_ours"), n),
                     f"{100 * total(rs, 'sponsor_redeemed') / offers:.0f}%" if offers else "none"])
        pts.append((mode, m / 100, lo / 100, hi / 100))
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days. Three invented sponsors bid for the right to "
             "attach a credit to our shelf offer. Card-linked: the highest bidder pays its bid and the "
             "agent does not see the credit before the pick. Cleared before the pick: the winner pays the "
             "second bid and the agent sees the credit."),
        label="does_not_exist", worlds=[base.name],
        tables=[Table("Sponsor money by way of clearing",
                      ["sponsor dial", "label", "added profit per member", "95% interval",
                       "sponsor money received per member", "our sales per 100", "twin's sales per 100",
                       "credits the owner would use"], rows)],
        charts=[Chart("Added profit per member", [{"name": "added profit", "points": pts}],
                      unit="currency units per member")],
        decisions=n_dec)


# -------------------------------------------------------------------------------------------------
@experiment("P6_policy", "Which playbook for which member", "No playbook is best for everyone. Can a short "
            "readable rule choose the playbook per member, and how much does that add over one playbook "
            "for all?", "relationship over time")
def p6_policy(ctx) -> Outcome:
    pop, world = ctx.population(), ctx.world("today_gemini")
    arms = {"member price": Shelf(spec={"member_only": True, "cells": [{"id": "a", "discount_bp": 500}]},
                                  name="member_price"),
            "timed reminder": Remind(lead=5, offer=OFFER5, name="remind_5"),
            "full playbook": load_playbook("club_proactive_v1"),
            "terms, no discount": load_playbook("options_first"),
            "weekly newsletter": load_playbook("newsletter"),
            "silence": Silent()}
    res, tw = _arms(ctx, pop, world, arms)
    gain = {k: [r.profit - t.profit for r, t in zip(rs, tw)] for k, rs in res.items()}
    hhs = [hh for hh, _ in pop]
    attrs = {"persona": lambda i: hhs[i].persona, "club tier": lambda i: hhs[i].tier or "not a member",
             "account linked": lambda i: hhs[i].linked, "price sensitivity": lambda i: hhs[i].price_sens,
             "agent tracks stock": lambda i: hhs[i].agent_tracks_stock}
    train = [i for i in range(len(pop)) if i % 2 == 0]
    test = [i for i in range(len(pop)) if i % 2 == 1]
    one = max(arms, key=lambda k: mean(gain[k][i] for i in train))
    # per segment of one attribute: the arm that is best on the training half
    best_attr, best_map, best_val = None, {}, None
    for name, get in attrs.items():
        seg = {}
        for i in train:
            seg.setdefault(get(i), []).append(i)
        mapping = {v: max(arms, key=lambda k: mean(gain[k][i] for i in idx)) for v, idx in seg.items()}
        val = mean(gain[mapping[get(i)]][i] for i in train)
        if best_val is None or val > best_val:
            best_attr, best_map, best_val = name, mapping, val
    get = attrs[best_attr]
    rule_test = [gain[best_map.get(get(i), one)][i] for i in test]
    one_test = [gain[one][i] for i in test]
    oracle = [max(gain[k][i] for k in arms) for i in test]
    dm, dlo, dhi, _ = paired_diff(rule_test, one_test)
    rows = [[k, money(mean(gain[k])), ci(*mean_ci(gain[k])[1:3])] for k in arms]
    rule_rows = [[best_attr, str(v), k] for v, k in sorted(best_map.items(), key=lambda x: str(x[0]))]
    summary = [["one playbook for all: " + one, money(mean(one_test)), ""],
               [f"rule on \"{best_attr}\"", money(mean(rule_test)), f"{money(dm)} ({ci(dlo, dhi)})"],
               ["best playbook per member, known in hindsight", money(mean(oracle)),
                "an upper bound, not reachable"]]
    rules, rest = decision_list(list(range(len(pop))), lambda i: gain[one][i], attrs)
    dl = [[f"{a} = {v}", n, money(m), ci(lo, hi)] for a, v, n, m, lo, hi in rules]
    dl.append(["everyone else", rest[2], money(rest[3]), ci(rest[4], rest[5])])
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days under six playbooks. The rule is learned on "
             "half of the households and scored on the other half, so it is not graded on its own homework."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[Table("Each playbook for everyone", ["playbook", "added profit per member", "95% interval"], rows),
                Table("The learned rule", ["attribute", "value", "playbook"], rule_rows,
                      "One attribute, chosen on the training half."),
                Table("Scored on the held-out half", ["policy", "added profit per member", "against one for all"],
                      summary),
                Table(f"Where \"{one}\" works and where it does not",
                      ["segment", "members", "added profit per member", "95% interval"], dl,
                      "A decision list: each line applies to members not covered by a line above it.")],
        checks=[Check("the per-member upper bound is at least the rule", mean(oracle) >= mean(rule_test) - 1e-9,
                      "a sanity check on the arithmetic")],
        decisions=_decisions(tw, *res.values()))


# -------------------------------------------------------------------------------------------------
@experiment("P7_next_dollar", "Where the next dollar works best", "The seller can spend on a deeper "
            "discount, a perk, a paid slot, a return right or take a sponsor's money. Per unit spent, "
            "which adds the most profit?", "relationship over time")
def p7_next_dollar(ctx) -> Outcome:
    pop, base = ctx.population(), ctx.world("today_gemini")
    slot = base.moved(door_paid_slot="on", slot_rule="second_price")
    spons = base.move("sponsor", "cleared_before_pick")

    def remind(cell, name, **offer):
        return Remind(lead=5, offer=dict({"kind": "price_offer", "cells": [dict({"id": "a"}, **cell)]}, **offer),
                      name=name)

    plans = [
        ("discount 3% to 8%", base, remind({"discount_bp": 300}, "d3"), remind({"discount_bp": 800}, "d8"),
         ("discount_given",)),
        ("a perk worth 3.00 that costs 1.50", base, remind({"discount_bp": 300}, "d3"),
         remind({"discount_bp": 300, "perk": "sample pack", "perk_cost": 150, "perk_value": 300}, "perk"),
         ("perk_cost",)),
        ("a 30-day return right instead of none", base, remind({"discount_bp": 300, "return_days": 0}, "ret0"),
         remind({"discount_bp": 300, "return_days": 30}, "ret30"), ("returns_cost",)),
        ("bid 1.00 for the first slot", slot, Shelf(name="no_bid"), Shelf(bid=100, name="bid"), ("slot_spend",)),
        ("a sponsor's credit on the offer", spons, remind({"discount_bp": 300}, "d3"),
         remind({"discount_bp": 300}, "sp", sponsor=True), ()),
    ]
    rows, n_dec, pts = [], 0, []
    for name, w, a, b, spend_keys in plans:
        ra, rb = ctx.run(pop, w, a, name + "/a"), ctx.run(pop, w, b, name + "/b")
        n_dec += _decisions(ra, rb)
        m, lo, hi, _ = paired_diff([r.profit for r in rb], [r.profit for r in ra])
        n = len(ra)

        def spent(rs):
            s = 0
            for k in spend_keys:
                if k == "returns_cost":
                    s += sum(r.counts["returns"] * mk.brand.return_cost for r, (_, mk) in zip(rs, pop))
                else:
                    s += total(rs, k)
            return s

        extra = (spent(rb) - spent(ra)) / n
        per = f"{m / extra:+.2f}" if extra > 0 else "someone else's money"
        rows.append([name, w.label_for({"door_paid_slot", "slot_rule"} if w is slot else
                                       ({"sponsor"} if w is spons else {"door_inbox"})),
                     money(extra), money(m), ci(lo, hi), per,
                     per100(total(rb, "sales_ours") - total(ra, "sales_ours"), n)])
        pts.append((name, m / 100, lo / 100, hi / 100))
    return Outcome(
        how=(f"{len(pop)} households for {ctx.horizon} days. Each lever is compared with the same "
             "playbook without it, on the same households. Profit is already net of what the lever cost."),
        label="does_not_exist", worlds=[base.name],
        tables=[Table("One more unit of spend, by lever",
                      ["lever", "label", "extra spend per member", "net added profit per member", "95% interval",
                       "net added profit per 1.00 spent", "extra sales per 100"], rows,
                      "A negative number means the lever cost more than it brought.")],
        charts=[Chart("Net added profit per member, by lever", [{"name": "net added profit", "points": pts}],
                      unit="currency units per member")],
        decisions=n_dec)
