"""Run experiments and collect everything a report needs."""

from __future__ import annotations

import time

from . import __version__
from .actors.seller import Silent, load_playbook
from .driver import Recording, ScriptedBackend, run_many
from .engine import RunSpec
from .experiments import REGISTRY, Check, Ctx, Outcome
from .llm import AnswerStore, MockClient, ModelBackend, PanelBackend, make_client
from .llm.backend import SpendCapReached
from .llm.pricing import NANO, dollars
from .llm.prompts import PROMPT_VERSION, render
from .money import fmt
from .report import outcome_to_dict
from .world import make_household, make_market
from .worldlib import load_world


SCRIPTED = ("calc", "social", "cautious")


def make_backend(agent: str = "scripted", *, store: str = ":memory:", cap_dollars: float | None = None,
                 offline: bool = False, **client_kw):
    """Build the agents for a run from a short spec.

    `scripted`                 scripted personas, free and instant
    `stand-in`                 the same personas behind the model path (prompt, parse, store)
    `provider:model[,...]`     one or several real models; each is its own audience
    `calibrated:<file>`        scripted agents drawn from a fitted posterior (see simengine.calibrate)
    `surrogate:<file>`         a trained student of recorded answers (see simengine.surrogate)
    `sandbox:<any of the above>[@K]`   the same agent, but it has to use a mock store and inbox through
                               tools; a harness browses for it and opens the first K products (all
                               when @K is left out). See simengine.sandbox.
    `sandbox-tools:<provider:model | stand-in>`   the model drives the tools itself
    Returns (backend, personas, planted).
    """
    if agent.startswith("sandbox-tools:"):
        from .sandbox import SandboxBackend, ToolAgent
        spec = agent.split(":", 1)[1]
        if spec in ("stand-in", "mock"):
            return SandboxBackend(ToolAgent(MockClient(), AnswerStore(store))), SCRIPTED, True
        if cap_dollars is None and not offline:
            raise ValueError("a run on real models needs a spend cap: pass --cap DOLLARS")
        kw = dict(client_kw)
        kw.pop("batch", None)                         # a conversation with tools cannot go through a batch
        if not spec.startswith("anthropic:"):
            kw.pop("effort", None)
        tool_agent = ToolAgent(make_client(spec, **kw), AnswerStore(store),
                               cap_nano=0 if offline else int(cap_dollars * NANO))
        return SandboxBackend(tool_agent), (spec,), False
    if agent.startswith("sandbox:"):
        from .sandbox import Browser, SandboxBackend
        inner, _, depth = agent.split(":", 1)[1].rpartition("@")
        if not inner or not depth.isdigit():
            inner, depth = agent.split(":", 1)[1], ""
        brain, personas, planted = make_backend(inner, store=store, cap_dollars=cap_dollars, offline=offline,
                                                **client_kw)
        return SandboxBackend(Browser(brain, int(depth) if depth else None)), personas, planted
    if agent == "scripted":
        return ScriptedBackend(), SCRIPTED, True
    if agent.startswith("calibrated:"):
        from .calibrate import Posterior
        post = Posterior.load(agent.split(":", 1)[1])
        worlds = post.worlds(6)
        backend = ScriptedBackend(worlds)
        backend.name = "calibrated"
        backend.evidence = (f"Lab (scripted agents fitted to the answers of {post.agent or 'an agent'} on "
                            f"{post.probes} probes; a rehearsal on a fitted stand-in, not a measurement of "
                            "that agent)")
        return backend, tuple(worlds), False
    if agent.startswith("surrogate:"):
        from .surrogate import Surrogate, SurrogateBackend
        student = Surrogate.load(agent.split(":", 1)[1])
        return SurrogateBackend(student), student.agents(), False
    st = AnswerStore(store)
    if agent in ("stand-in", "mock"):
        return ModelBackend(MockClient(), st), SCRIPTED, True
    specs = [a.strip() for a in agent.split(",") if a.strip()]
    if cap_dollars is None and not offline:
        raise ValueError("a run on real models needs a spend cap: pass --cap DOLLARS")
    each = 0 if offline else int(cap_dollars * NANO) // len(specs)
    backends = {}
    for s in specs:
        kw = dict(client_kw)
        if not s.startswith("anthropic:"):
            kw.pop("batch", None)
            kw.pop("effort", None)
        backends[s] = ModelBackend(make_client(s, **kw), st, cap_nano=each)
    return PanelBackend(backends), tuple(specs), False


def _cost(backend) -> str:
    members = getattr(backend, "backends", None)
    items = members.values() if members else [backend]
    total, unknown = 0, 0
    for b in items:
        stats = getattr(b, "stats", None)
        if not stats:
            return ""
        total += stats.get("cost_nano", 0)
        unknown += stats.get("cost_unknown", 0)
    if total == 0 and unknown == 0:
        return ""
    return dollars(total) + (f" plus {unknown} answers with no known price" if unknown else "")


def life(seed: int, hid: int, category: str, world_name: str, policy, backend, horizon: int = 180,
         market_id: int = 0, personas=SCRIPTED) -> str:
    """One member's life next to its twin, as text. `personas` are the agents households are spread over:
    the scripted personas, or the model names of a real run."""
    mk = make_market(seed, category, market_id)
    hh = make_household(seed, hid, category, sponsors=mk.sponsors, personas=personas)
    world = load_world(world_name)
    a, b = run_many([RunSpec(hh, mk, world, policy, seed, horizon, keep_events=True),
                     RunSpec(hh, mk, world, Silent(), seed, horizon, keep_events=True)], backend)

    def lines(res):
        out = []
        for e in res.events:
            kind = e["kind"]
            d = f"day {e['day']:>3}  "
            if kind == "sale":
                who = mk.seller(e["seller"]).name
                out.append(d + f"SALE at {who} for {fmt(e['price'])} (came through: {e['via']})")
            elif kind == "approach":
                out.append(d + f"the brand writes ({e['msg']}, {e['door']})"
                           + (f", price {fmt(e['price'])}" if e.get("price") else ""))
            elif kind == "move" and e["of"] == "gatekeep":
                out.append(d + f"  the agent's answer: {e['action']}"
                           + (f" (flags: {', '.join(e['flags'])})" if e.get("flags") else ""))
            elif kind == "move" and e["of"] == "pick":
                who = mk.seller(e["target"]).name if e.get("target") else "nobody"
                out.append(d + f"the agent shops and answers: {e['action']} {who}")
            elif kind in ("ask_owner", "owner_declined", "owner_no_answer", "price_moved", "muted", "return",
                          "bad_order", "good_order", "default_saved", "hold", "approach_blocked",
                          "protection_refund", "public_sale", "talk_improve", "offer_changed_by_referee"):
                extra = {k: v for k, v in e.items() if k not in ("day", "kind")}
                out.append(d + f"{kind.replace('_', ' ')} {extra if extra else ''}".rstrip())
        return out

    head = (f"Household {hid}: {'club member (' + hh.tier + ')' if hh.member else 'not a member'}, "
            f"agent persona {hh.persona}, uses one unit in about {hh.use_days} days.\n"
            f"Brand {mk.brand.name}, list price {fmt(mk.brand.list_price)}. World {world.name}.\n")
    return (head + f"\n--- with the playbook \"{policy.name}\": profit {fmt(a.profit)}, "
            f"{a.counts['sales_ours']} sales to us ---\n" + "\n".join(lines(a))
            + f"\n\n--- the twin (silent seller): profit {fmt(b.profit)}, {b.counts['sales_ours']} sales to us ---\n"
            + "\n".join(lines(b)))


def _not_computable(e: Exception) -> Outcome:
    """An experiment whose estimate does not exist for these answers. It fails its own check with the
    reason; the experiments after it still run, so one degenerate estimate never costs a paid run."""
    return Outcome(
        how="This experiment could not be computed from the answers of this agent.",
        checks=[Check("the experiment could be computed from these answers", False, f"{type(e).__name__}: {e}")],
        notes=["The answers left nothing to estimate here. The usual cause: the choice never changed with "
               "what the experiment varies, for example an agent that sees a single product. The other "
               "experiments are not affected."])


def run_experiments(keys, *, agent: str = "scripted", n: int = 600, seed: int = 20270101,
                    category: str = "whey_protein", horizon: int = 180, store: str = ":memory:",
                    cap_dollars: float | None = None, offline: bool = False, progress=None, **client_kw) -> dict:
    backend, personas, planted = make_backend(agent, store=store, cap_dollars=cap_dollars, offline=offline,
                                              **client_kw)
    rec = Recording(backend, keep=3)
    ctx = Ctx(rec, seed=seed, n=n, category=category, horizon=horizon, personas=personas, planted=planted)
    t_all = time.time()
    out, stopped = [], ""
    for key in keys:
        entry = REGISTRY[key]
        t0 = time.time()
        try:
            outcome = entry["run"](ctx)
        except SpendCapReached as e:
            # Everything paid for is in the store, so the same command with a higher cap resumes for free.
            stopped = f"{key} did not finish and the experiments after it did not start. {e}"
            break
        except ArithmeticError as e:
            outcome = _not_computable(e)
        except ValueError as e:
            if "no difference to the choices" not in str(e):
                raise
            outcome = _not_computable(e)
        d = outcome_to_dict(entry, outcome, time.time() - t0)
        out.append(d)
        if progress:
            progress(d)
    examples = []
    for kind in ("gatekeep", "pick", "talk"):
        for d, mv in rec.seen[kind][:1]:
            system, user = render(kind, d.obs)
            examples.append({"title": f"A \"{kind}\" decision: the prompt and the answer",
                             "text": f"[system]\n{system}\n\n[user]\n{user}\n\n[answer]\n{mv.to_dict()}"})
    try:
        hid = next(i for i in range(200) if make_household(seed, i, category, personas=personas).member
                   and make_household(seed, i, category, personas=personas).prior_gap)
        examples.append({"title": "One member's life next to its twin",
                         "text": life(seed, hid, category, "today_gemini", load_playbook("club_proactive_v1"),
                                      backend, horizon, personas=personas)})
    except (StopIteration, SpendCapReached):
        pass
    meta = {"title": "simengine: proactive commerce simulation", "agent": agent, "evidence": backend.evidence,
            "n": n, "seed": seed, "category": category, "horizon": horizon, "planted": planted,
            "version": __version__, "prompt_version": PROMPT_VERSION, "seconds": round(time.time() - t_all, 1),
            "cost": _cost(backend), "backend": backend.describe(), "stopped": stopped}
    return {"meta": meta, "experiments": out, "examples": examples}
