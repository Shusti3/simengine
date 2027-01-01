"""The sandbox experiment.

B1 puts the same agents behind a mock store and inbox that they have to use
through tools, and asks how much of a result is decided by how far the agent
looks: what it searches, how many products it opens.

The sandbox itself is in `simengine/sandbox/`.
"""

from __future__ import annotations

from ..actors.seller import load_playbook
from ..driver import ScriptedBackend, run_many
from ..engine import RunSpec
from ..llm import MockClient
from ..sandbox import Browser, SandboxBackend, ToolAgent
from .base import Chart, Check, Outcome, Table, ci, experiment, lift, money


def _lives(ctx, backend, pop, world, policy, tag):
    return run_many([RunSpec(hh, mk, world, policy, ctx.seed, ctx.horizon, "s0", tag) for hh, mk in pop], backend)


@experiment("B1_sandbox", "The same agents behind a store they have to use", "Every other experiment hands "
            "the agent the whole table. A deployed agent searches, opens some products and checks out. How "
            "much of what our playbook adds depends on how far the agent looks, and does the engine still "
            "give the same answer when the agent goes through tools and opens everything?", "sandbox")
def b1_sandbox(ctx) -> Outcome:
    """B1: the same lives with the agent behind a store and an inbox, by how far it looks."""
    from ..actors.seller import Silent
    world = ctx.world("today_gemini")
    pop = ctx.population()
    pop = pop[:min(len(pop), 300)]
    policy = load_playbook("club_proactive_v1")
    decisions = 0

    def arm(backend):
        nonlocal decisions
        res = _lives(ctx, backend, pop, world, policy, "sandbox")
        tw = _lives(ctx, backend, pop, world, Silent(), "twin")
        decisions += sum(r.counts["decisions"] for r in res) + sum(r.counts["decisions"] for r in tw)
        return res, tw

    direct, direct_tw = arm(ctx.backend)
    arms = [("handed the whole table (no sandbox)", None, direct, direct_tw)]
    for label, depth, page in (("through tools, opens every product", None, None),
                               ("through tools, pages of 2, reads every page", None, 2),
                               ("through tools, opens the first 2", 2, None),
                               ("through tools, opens only the first", 1, None)):
        be = SandboxBackend(Browser(ctx.backend, depth), page_size=page)
        res, tw = arm(be)
        arms.append((label, be, res, tw))

    rows, points, gate_rows = [], [], []
    for label, be, res, tw in arms:
        m, lo, hi, _ = lift(res, tw)
        points.append((label.replace("through tools, ", ""), m / 100, lo / 100, hi / 100))
        if be is None:
            rows.append([label, money(m), ci(lo, hi), "", "", "", "", ""])
            continue
        f = be.funnel["pick"]
        trips = max(1, f["sessions"])
        rows.append([label, money(m), ci(lo, hi), f"{f['opened'] / trips:.2f} of {f['available'] / trips:.2f}",
                     f"{100 * f['ours_opened'] / max(1, f['ours_available']):.0f}%",
                     f"{100 * f['ours_bought'] / max(1, f['bought']):.0f}%", f"{f['calls'] / trips:.1f}",
                     f["bought_unopened"]])
        g = be.funnel["gatekeep"]
        gate_rows.append([label, g["sessions"], f"{100 * g['opened'] / max(1, g['sessions']):.0f}%",
                          f"{g['calls'] / max(1, g['sessions']):.1f}", g["fallbacks"]])

    full, paged, first = arms[1], arms[2], arms[4]
    same = lambda a, b: [r.digest for r in a] == [r.digest for r in b]
    checks = [
        Check("through tools with every product opened, each member's life is the same as without the sandbox",
              same(full[2], direct) and same(full[3], direct_tw), f"{len(pop)} members and their twins, event "
              "by event"),
        Check("paging changes nothing when every page is read", same(paged[2], direct), "pages of 2 products"),
        Check("a product the agent never opened is never bought",
              all(be.funnel["pick"]["bought_unopened"] == 0 for _, be, _, _ in arms[1:]), "all sandbox arms"),
    ]
    if ctx.planted:
        checks.append(Check("every turn ended with a call of the agent, none by fallback",
                            all(be.funnel[k]["fallbacks"] == 0 for _, be, _, _ in arms[1:]
                                for k in ("pick", "talk", "gatekeep")), "all sandbox arms"))
        share = lambda be: be.funnel["pick"]["ours_bought"] / max(1, be.funnel["pick"]["bought"])
        checks.append(Check("planted: an agent that opens only the first product buys from us less often",
                            share(first[1]) < share(full[1]),
                            f"{100 * share(first[1]):.0f}% of purchases against {100 * share(full[1]):.0f}%"))
        # the whole tool loop, with a free stand-in in the model's seat, must reproduce the scripted path
        small = pop[:min(len(pop), 60)]
        loop = SandboxBackend(ToolAgent(MockClient()))
        a = _lives(ctx, loop, small, world, policy, "loop")
        b = _lives(ctx, ScriptedBackend(), small, world, policy, "plain")
        decisions += sum(r.counts["decisions"] for r in a) + sum(r.counts["decisions"] for r in b)
        checks.append(Check("the model tool loop, driven by a stand-in, reproduces the scripted lives",
                            same(a, b) and loop.funnel["pick"]["fallbacks"] == 0,
                            f"{len(small)} members; search, open, check out, one call per model turn"))
    trace = next((t for t in full[1].traces if t["kind"] == "pick"), None)
    gate = next((t for t in full[1].traces if t["kind"] == "gatekeep"), None)
    show = lambda t: "\n".join(f"{n}({a})" + ("" if ok else "  -> refused") for n, a, ok in t["calls"]) + \
        f"\n=> the engine receives {t['move']}"
    return Outcome(
        how=(f"{len(pop)} members live {ctx.horizon} days under the hand-written playbook, and again as twins "
             f"under a silent seller, five times over. Once the agent is handed each situation whole. Four "
             f"times it has to use a mock store and inbox through tool calls: search the catalog, open "
             f"products, create and complete a checkout; list and read the inbox. A harness does the "
             f"browsing by a fixed rule (how many products it opens) and the same agent decides on what was "
             f"opened. The store's answers are shaped after the public shopping protocols; it is not a "
             f"conformant endpoint."),
        label=world.label_for({"door_inbox", "seller_knows", "door_richer_answer"}), worlds=[world.name],
        tables=[
            Table("What the playbook adds, by how far the agent looks",
                  ["how the agent meets the store", "added profit per member", "95% interval",
                   "products opened per shopping trip", "trips in which our product was opened",
                   "share of purchases that went to us", "tool calls per trip", "bought without opening"], rows,
                  "The platform ranks the products; an agent that opens fewer of them decides among fewer."),
            Table("Seller messages in the sandbox inbox",
                  ["how the agent meets the store", "messages", "read before deciding", "tool calls per message",
                   "ended by fallback"], gate_rows)],
        charts=[Chart("Added profit per member, by how far the agent looks", [{"name": "playbook", "points": points}],
                      unit="currency units")],
        checks=checks,
        notes=["How far a deployed agent looks is not known here. The depth is a setting of the harness in "
               "this run (evidence level: Assumption). `--agent sandbox-tools:<provider:model>` hands the "
               "tools to a model and lets it choose what to open; that mode has not been run on a live "
               "model from the build environment.",
               "The sandbox is API-level. It is not a consumer app: the app's own retrieval, ranking and "
               "interface are not in it.",
               "Because the first check holds, every other experiment can be run through the sandbox "
               "(`--agent sandbox:<agent>@K`) and compared with its plain run: the difference is then the "
               "effect of looking less far, and nothing else."],
        examples=([("One shopping trip through the tools", show(trace))] if trace else [])
        + ([("One seller message through the tools", show(gate))] if gate else []),
        decisions=decisions)
