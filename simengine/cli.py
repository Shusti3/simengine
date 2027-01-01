"""Command line: `python -m simengine <command>`."""

from __future__ import annotations

import argparse
import json
import os
import sys

from .experiments import GROUPS, REGISTRY
from .report import build_report
from .report.html import results_hash
from .worldlib import FUTURES, describe, load_world, today_worlds

PLAYBOOKS = os.path.join(os.path.dirname(__file__), "playbooks")


def _keys(names) -> list:
    if not names or names == ["all"]:
        return sorted(REGISTRY, key=lambda k: (GROUPS.index(REGISTRY[k]["group"]), k))
    out = []
    for n in names:
        hits = [k for k in REGISTRY if k == n or k.lower().startswith(n.lower())]
        if not hits:
            raise SystemExit(f"no experiment matches {n!r}; try: python -m simengine list")
        out += hits
    return out


def _print_tables(d: dict) -> None:
    checks = d.get("checks") or []
    ok = sum(1 for c in checks if c["ok"])
    print(f"\n== {d['key']}: {d['title']}  [{d['label']}]  {d['decisions']:,} decisions, {d['seconds']} s"
          + (f", checks {ok}/{len(checks)}" if checks else ""))
    for t in d["tables"]:
        print(f"\n  {t['title']}")
        widths = [max(len(str(x)) for x in [c] + [r[i] for r in t["rows"] if i < len(r)])
                  for i, c in enumerate(t["columns"])]
        widths = [min(w, 44) for w in widths]
        print("  " + "  ".join(str(c)[:w].ljust(w) for c, w in zip(t["columns"], widths)))
        for r in t["rows"]:
            print("  " + "  ".join(str(c)[:w].ljust(w) for c, w in zip(r, widths)))
    for c in checks:
        if not c["ok"]:
            print(f"  CHECK DID NOT PASS: {c['name']}: {c['detail']}")


def _agent_args(p):
    p.add_argument("--agent", default="scripted",
                   help="scripted | stand-in | provider:model[,provider:model...] (anthropic, openrouter, openai, xai) "
                        "| calibrated:<posterior file> | surrogate:<student file> "
                        "| sandbox:<any of these>[@K] | sandbox-tools:<provider:model>")
    p.add_argument("--n", type=int, default=600, help="households per arm (one-decision experiments scale from it)")
    p.add_argument("--seed", type=int, default=20270101)
    p.add_argument("--category", default="whey_protein")
    p.add_argument("--horizon", type=int, default=180, help="days simulated")
    p.add_argument("--store", default=":memory:", help="sqlite file that keeps model answers (replay and resume)")
    p.add_argument("--cap", type=float, default=None, help="spend cap in dollars; required for real models")
    p.add_argument("--offline", action="store_true", help="answer from the store only; never call a model")
    p.add_argument("--price-in", type=float, help="dollars per million input tokens, for a model with no listed price")
    p.add_argument("--price-out", type=float, help="dollars per million output tokens")
    p.add_argument("--batch", action="store_true", help="Claude only: send as batches (half price, slower)")
    p.add_argument("--effort", help="Claude only: low, medium, high, xhigh or max (default medium)")


def cmd_list(args) -> int:
    for g in GROUPS:
        print(f"\n{g}")
        for k in sorted(REGISTRY):
            if REGISTRY[k]["group"] == g:
                print(f"  {k:16} {REGISTRY[k]['title']}")
    print("\nworlds of today:   " + ", ".join(today_worlds()))
    print("future worlds:     " + ", ".join(sorted(FUTURES)))
    print("playbooks:         " + ", ".join(sorted(f[:-5] for f in os.listdir(PLAYBOOKS) if f.endswith(".json"))))
    print("\nany world can be moved on the fly:  today_gemini+agent_may=within_mandate+approach_fee=20")
    return 0


def cmd_world(args) -> int:
    print(describe(load_world(args.name)))
    return 0


def _client_kw(args) -> dict:
    kw = {}
    if getattr(args, "price_in", None) is not None and getattr(args, "price_out", None) is not None:
        kw["price_in"], kw["price_out"] = int(round(args.price_in * 1000)), int(round(args.price_out * 1000))
    if getattr(args, "batch", False):
        kw["batch"] = True
    if getattr(args, "effort", None):
        kw["effort"] = args.effort
    return kw


def cmd_run(args) -> int:
    from .runner import run_experiments
    keys = _keys(args.experiments)
    run = run_experiments(keys, agent=args.agent, n=args.n, seed=args.seed, category=args.category,
                          horizon=args.horizon, store=args.store, cap_dollars=args.cap, offline=args.offline,
                          progress=None if args.quiet else _print_tables, **_client_kw(args))
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "results.json"), "w", encoding="utf-8") as fh:
        json.dump(run, fh, indent=1, default=str)
    with open(os.path.join(args.out, "report.html"), "w", encoding="utf-8") as fh:
        fh.write(build_report(run))
    checks = [c for e in run["experiments"] for c in (e.get("checks") or [])]
    failed = [c for c in checks if not c["ok"]]
    print(f"\n{len(run['experiments'])} of {len(keys)} experiments, {sum(e['decisions'] for e in run['experiments']):,} decisions, "
          f"{run['meta']['seconds']} s. Checks: {len(checks) - len(failed)} of {len(checks)} pass. "
          f"Results hash {results_hash(run['experiments'])}.")
    print(f"Evidence level: {run['meta']['evidence']}")
    if run["meta"].get("cost"):
        print(f"Model spend: {run['meta']['cost']}")
    print(f"Report: {os.path.join(args.out, 'report.html')}")
    if run["meta"].get("stopped"):
        print("STOPPED EARLY: " + run["meta"]["stopped"], file=sys.stderr)
        if args.offline:
            print("In --offline mode this means an answer was not in the store.", file=sys.stderr)
        return 2
    return 1 if failed and args.strict else 0


def cmd_report(args) -> int:
    with open(args.results, encoding="utf-8") as fh:
        run = json.load(fh)
    out = args.out or os.path.join(os.path.dirname(args.results), "report.html")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(build_report(run))
    print(out)
    return 0


def cmd_estimate(args) -> int:
    """Count the decisions and prompt sizes of experiments with scripted agents, and price them for a model."""
    from .driver import ScriptedBackend
    from .experiments import Ctx
    from .llm.pricing import dollars, price_of
    from .llm.prompts import render

    class Counting(ScriptedBackend):
        chars = 0

        def decide(self, decisions):
            decisions = list(decisions)
            for d in decisions:
                system, user = render(d.kind, d.obs)
                Counting.chars += len(system) + len(user)
            return super().decide(decisions)

    print(f"{'experiment':16} {'decisions':>10} {'input tokens':>13} {'cost':>10} {'as a batch':>11}")
    total = [0, 0]
    price = price_of(args.model.split(":")[-1],
                     None if args.price_in is None else int(round(args.price_in * 1000)),
                     None if args.price_out is None else int(round(args.price_out * 1000)))
    for key in _keys(args.experiments):
        Counting.chars = 0
        back = Counting()
        REGISTRY[key]["run"](Ctx(back, seed=args.seed, n=args.n, category=args.category, horizon=args.horizon))
        t_in, t_out = Counting.chars // 4, back.calls * args.out_tokens
        cost = None if price is None else t_in * price[0] + t_out * price[1]
        total[0] += back.calls
        total[1] += cost or 0
        print(f"{key:16} {back.calls:>10,} {t_in:>13,} {dollars(cost):>10} "
              f"{dollars(None if cost is None else cost // 2):>11}")
    print(f"{'total':16} {total[0]:>10,} {'':>13} {dollars(total[1] if price else None):>10} "
          f"{dollars(total[1] // 2 if price else None):>11}")
    print("\nAn estimate: tokens are counted as characters / 4, and each answer as "
          f"{args.out_tokens} output tokens. A model that thinks before it answers costs more.")
    if price is None:
        print(f"No price is known for {args.model}: pass --price-in and --price-out (dollars per million tokens).")
    return 0


def cmd_life(args) -> int:
    from .actors.seller import load_playbook
    from .llm.backend import SpendCapReached
    from .runner import life, make_backend
    backend, personas, _ = make_backend(args.agent, store=args.store, cap_dollars=args.cap, offline=args.offline,
                                        **_client_kw(args))
    try:
        print(life(args.seed, args.hid, args.category, args.world, load_playbook(args.playbook), backend,
                   args.horizon, personas=personas))
    except SpendCapReached as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 2
    return 0


def cmd_check_model(args) -> int:
    """Send one decision to a real model, to see that the connection works. Costs a fraction of a cent."""
    from .experiments.harness import candidate, pick
    from .llm import AnswerStore, ModelBackend, make_client
    d = pick([candidate("brand", "Larkmoor", 3325), candidate("rival_big", "Grand Meridian", 3500)],
             category="whey_protein", hid=1, persona="calc", seed=1)
    backend = ModelBackend(make_client(args.model, **_client_kw(args)), AnswerStore(),
                           cap_nano=int(args.cap * 1_000_000_000))
    mv = backend.decide([d])[0]
    print("move:", mv.to_dict())
    print("stats:", backend.stats)
    return 0 if mv.valid else 1


def cmd_calibrate(args) -> int:
    """Fit the scripted agents to answered probes and save the cloud of plausible agents."""
    from .actors.scripted import PERSONAS
    from .calibrate import answer, design, fit, load, save, score, usual_answer_score
    from .llm.backend import SpendCapReached
    from .runner import make_backend
    if args.probes_file:
        probes = [p for p in load(args.probes_file) if p.move is not None]
        agent = probes[0].decision.persona if probes else ""
    else:
        backend, personas, _ = make_backend(args.agent, store=args.store, cap_dollars=args.cap,
                                            offline=args.offline, **_client_kw(args))
        agent = personas[0]
        try:
            probes = answer(design(args.probes, agent=agent, seed=args.seed, category=args.category), backend)
        except SpendCapReached as e:
            print(f"STOPPED: {e}", file=sys.stderr)
            return 2
        save(probes, args.out + ".probes.jsonl")
        print(f"{len(probes)} answered probes written to {args.out}.probes.jsonl")
    cut = len(probes) * 3 // 4
    post = fit(probes[:cut], seed=args.seed, agent=agent)
    post.save(args.out)
    print(f"\nagent: {agent}   probes fitted: {post.probes}   held back for the score: {len(probes) - cut}")
    print(f"{'weight':16} {'fitted':>8}  95% range of plausible agents")
    for i, f in enumerate(post.fields):
        lo, hi = post.interval(i)
        print(f"{f[0]:16} {post.point[i]:>8.0f}  {lo:.0f} to {hi:.0f}")
    held = probes[cut:]
    if held:
        rows = (("the fitted agent", score(post.persona(), held)),
                ("the range of plausible agents", score(list(post.worlds(4, seed=args.seed).values()), held)),
                ("the default agent, not fitted", score(PERSONAS["calc"], held)),
                ("always the usual answer", usual_answer_score(held)))
        print("\naccuracy score on the probes held back (typical chance given to the real answer):")
        for name, sc in rows:
            print(f"  {name:32} {100 * sc['typical_chance']:.0f}%   log loss {sc['log_loss']:.3f}")
    print(f"\nwrote {args.out}. Use it with:  python -m simengine run all --agent calibrated:{args.out}")
    return 0


def cmd_surrogate(args) -> int:
    """Record an agent on whole lives, train a cheap student on the record and save it."""
    from .actors.seller import Silent, load_playbook
    from .driver import run_many
    from .engine import RunSpec
    from .llm.backend import SpendCapReached
    from .runner import make_backend
    from .surrogate import Surrogate, Tape
    from .world import make_household, make_market
    backend, personas, _ = make_backend(args.agent, store=args.store, cap_dollars=args.cap, offline=args.offline,
                                        **_client_kw(args))
    world, policy = load_world(args.world), load_playbook(args.playbook)
    mks = [make_market(args.seed, args.category, m) for m in range(3)]
    pop = [(make_household(args.seed, 50_000 + i, args.category, personas=personas, sponsors=mks[i % 3].sponsors),
            mks[i % 3]) for i in range(args.n)]
    tape = Tape(backend)
    specs = [RunSpec(hh, mk, world, pol, args.seed, args.horizon) for hh, mk in pop for pol in (policy, Silent())]
    try:
        run_many(specs, tape)
    except SpendCapReached as e:
        print(f"STOPPED: {e}. Training on the {len(tape.pairs)} answers recorded so far.", file=sys.stderr)
    train = [(d, m) for d, m in tape.pairs if d.hid % 4 != 0]
    held = [(d, m) for d, m in tape.pairs if d.hid % 4 == 0]
    if not train:
        print("nothing was recorded", file=sys.stderr)
        return 2
    student = Surrogate().fit(train, seed=args.seed)
    student.save(args.out)
    print(f"{len(tape.pairs):,} recorded answers; trained on {len(train):,}, scored on {len(held):,}")
    print(f"{'decision':10} {'scored on':>10} {'same answer as the teacher':>27} {'always the usual answer':>24}")
    for kind, row in sorted(student.fidelity(held).items()):
        print(f"{kind:10} {row['n']:>10,} {100 * row['agree']:>26.0f}% {100 * row['usual_answer']:>23.0f}%")
    print(f"\nwrote {args.out}. Use it with:  python -m simengine run all --agent surrogate:{args.out}")
    print("A number from a student counts only after the correction with real answers (experiment S1).")
    return 0


def cmd_evolve(args) -> int:
    """Search for a playbook, score the finalists on members the search never saw, and save the best."""
    from .actors.seller import load_playbook
    from .evolve import SEED_PLAYBOOK, Arena, ModelProposer, search
    from .llm import make_client
    from .llm.backend import SpendCapReached
    from .money import fmt
    from .runner import make_backend
    from .world import make_household, make_market
    backend, personas, _ = make_backend(args.agent, store=args.store, cap_dollars=args.cap, offline=args.offline,
                                        **_client_kw(args))
    world = load_world(args.world)
    mks = [make_market(args.seed, args.category, m) for m in range(3)]
    pop = [(make_household(args.seed, i, args.category, personas=personas, sponsors=mks[i % 3].sponsors),
            mks[i % 3]) for i in range(2 * args.n)]
    train = Arena(pop[:args.n], world, backend, args.seed, args.horizon, mute_cost=args.mute_cost)
    held = Arena(pop[args.n:], world, backend, args.seed, args.horizon, mute_cost=args.mute_cost)
    starts = [SEED_PLAYBOOK] + [load_playbook(name).data for name in args.start]
    proposer = None
    if args.proposer:
        if args.proposer_cap is None:
            raise SystemExit("a language model as proposer needs --proposer-cap DOLLARS")
        priced = {k: v for k, v in _client_kw(args).items() if k != "batch"}   # one request a generation: no batch
        try:
            proposer = ModelProposer(make_client(args.proposer, **priced),
                                     cap_nano=int(args.proposer_cap * 1_000_000_000), seed=args.seed)
        except ValueError as e:
            raise SystemExit(str(e))
    try:
        res = search(train, generations=args.generations, children=args.children, starts=starts, seed=args.seed,
                     proposer=proposer,
                     on_generation=lambda h: print(f"generation {h[0]}: best score {fmt(int(h[1]))}, "
                                                   f"{h[2]} styles, {h[3]} playbooks run"))
    except SpendCapReached as e:
        print(f"STOPPED: {e}", file=sys.stderr)
        return 2
    print(f"\n{'style':44} {'score':>8} {'added profit':>13} {'muted per 100':>14}")
    for cell, sc in sorted(res.archive.items(), key=lambda x: -x[1].fitness):
        print(f"{cell[0] + ', ' + cell[1]:44} {fmt(int(sc.fitness)):>8} {fmt(int(sc.gain)):>13} {100 * sc.muted:>14.1f}")
    unseen = held.score(res.best.playbook)
    print(f"\nthe best playbook on {args.n} members the search never saw: score {fmt(int(unseen.fitness))}, "
          f"added profit per member {fmt(int(unseen.gain))} (95% interval {fmt(int(unseen.low))} to "
          f"{fmt(int(unseen.high))}); on the training members its score was {fmt(int(res.best.fitness))}")
    if proposer is not None:
        print("the model as proposer:", proposer.stats)
    if res.rejected:
        print(f"{len(res.rejected)} proposals failed validation and were never run; first reason: {res.rejected[0][1]}")
    best = dict(res.best.playbook, name=args.name, note=f"found by a search in {world.name}; last change: {res.best.note}")
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(best, fh, indent=1, sort_keys=True)
    print(f"wrote {args.out}. See one member's life under it:  python -m simengine life --playbook {args.out}")
    return 0


def cmd_sandbox(args) -> int:
    """Show one decision of a member's life as a sandbox session, or serve it over local HTTP."""
    from .actors.seller import Silent, load_playbook
    from .driver import ScriptedBackend
    from .engine import RunSpec, relationship
    from .sandbox import Browser, Session, first_message
    from .sandbox.http import serve
    from .world import make_household, make_market
    mk = make_market(args.seed, args.category, 0)
    hh = make_household(args.seed, args.hid, args.category, sponsors=mk.sponsors)
    policy = load_playbook(args.playbook) if args.playbook != "silent" else Silent()
    gen = relationship(RunSpec(hh, mk, load_world(args.world), policy, args.seed, args.horizon))
    scripted, decision = ScriptedBackend(), None
    try:
        d = next(gen)
        while d.kind != args.kind:
            d = gen.send(scripted.decide([d])[0])
        decision = d
    except StopIteration:
        pass
    if decision is None:
        print(f"household {args.hid} meets no \"{args.kind}\" decision in {args.horizon} days of {args.world} "
              f"under the playbook {args.playbook}; try another --hid", file=sys.stderr)
        return 1
    session = Session(decision, args.page_size)
    print(f"Household {args.hid}, day {decision.day}, a \"{args.kind}\" decision in {args.world}.\n")
    print(first_message(session))
    print("\nTools: " + ", ".join(t.name + ("*" if t.ends else "") for t in session.tools)
          + "\n(* ends the turn)\n")
    if args.serve:
        server, url = serve(session, port=args.port)
        print(f"Serving this one session at {url}  (local machine only; Ctrl-C to stop)")
        print(f"  start with: GET {url}/briefing")
        try:
            import time
            while not session.done:
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        server.shutdown()
    else:
        Browser(scripted, args.open_first).run([session])
        print("What a scripted agent does here (a demonstration of the tools, not a finding):")
    for name, a, ok in session.trace:
        print(f"  {name}({json.dumps(a, sort_keys=True)})" + ("" if ok else "   -> refused"))
    print("\nThe move the engine receives:", session.result().to_dict())
    return 0


def cmd_docs(args) -> int:
    from .docgen import write
    print("wrote", write(args.out))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="simengine", description="Simulation of proactive commerce and marketing "
                                 "between brands and buyers' agents.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="experiments, worlds and playbooks").set_defaults(fn=cmd_list)
    p = sub.add_parser("world", help="show a world: every dial, its position and its label")
    p.add_argument("name")
    p.set_defaults(fn=cmd_world)
    p = sub.add_parser("run", help="run experiments and write results.json and report.html")
    p.add_argument("experiments", nargs="*", help="keys or prefixes (E1, P, all); default all")
    _agent_args(p)
    p.add_argument("--out", default="out")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--strict", action="store_true", help="exit with an error when a check does not pass")
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("report", help="rebuild report.html from results.json")
    p.add_argument("results")
    p.add_argument("--out")
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("estimate", help="decisions and cost of experiments on a model, without calling it")
    p.add_argument("experiments", nargs="*")
    p.add_argument("--model", default="claude-haiku-5-5")
    p.add_argument("--price-in", type=float, help="dollars per million input tokens")
    p.add_argument("--price-out", type=float, help="dollars per million output tokens")
    p.add_argument("--out-tokens", type=int, default=150)
    p.add_argument("--n", type=int, default=600)
    p.add_argument("--seed", type=int, default=20270101)
    p.add_argument("--category", default="whey_protein")
    p.add_argument("--horizon", type=int, default=180)
    p.set_defaults(fn=cmd_estimate)
    p = sub.add_parser("life", help="one member's life next to its twin")
    p.add_argument("--hid", type=int, default=3)
    p.add_argument("--world", default="today_gemini")
    p.add_argument("--playbook", default="club_proactive_v1")
    _agent_args(p)
    p.set_defaults(fn=cmd_life)
    p = sub.add_parser("check-model", help="send one decision to a real model (costs a fraction of a cent)")
    p.add_argument("model", help="provider:model")
    p.add_argument("--cap", type=float, default=0.25)
    p.add_argument("--price-in", type=float, help="dollars per million input tokens")
    p.add_argument("--price-out", type=float, help="dollars per million output tokens")
    p.set_defaults(fn=cmd_check_model)
    p = sub.add_parser("calibrate", help="fit the scripted agents to answered probes; writes a posterior file")
    _agent_args(p)
    p.add_argument("--probes", type=int, default=540,
                   help="situations to ask the agent; three quarters go to the fit (use at least 540: with "
                        "about 150 fitted probes the fit is not reliably better than the unfitted default)")
    p.add_argument("--probes-file", help="answered probes from elsewhere (JSON lines); nothing is asked")
    p.add_argument("--out", default="posterior.json")
    p.set_defaults(fn=cmd_calibrate)
    p = sub.add_parser("surrogate", help="record an agent on whole lives and train a cheap student of it")
    _agent_args(p)
    p.add_argument("--world", default="today_gemini")
    p.add_argument("--playbook", default="club_proactive_v1")
    p.add_argument("--out", default="student.json")
    p.set_defaults(fn=cmd_surrogate)
    p = sub.add_parser("evolve", help="search for a playbook against the twins; writes the best one as a file")
    _agent_args(p)
    p.set_defaults(n=150)
    p.add_argument("--world", default="today_gemini")
    p.add_argument("--generations", type=int, default=6)
    p.add_argument("--children", type=int, default=6, help="playbooks proposed per generation")
    p.add_argument("--start", action="append", default=[], help="a playbook to start from (name or file); repeatable")
    p.add_argument("--mute-cost", type=int, default=400, help="charge per muted member, minor units")
    p.add_argument("--proposer", help="provider:model that writes the proposals (default: seeded changes)")
    p.add_argument("--proposer-cap", type=float, help="spend cap in dollars for the proposing model")
    p.add_argument("--name", default="found")
    p.add_argument("--out", default="found_playbook.json")
    p.set_defaults(fn=cmd_evolve)
    p = sub.add_parser("sandbox", help="one decision as a mock store or inbox: show it, or serve it over HTTP")
    p.add_argument("--world", default="today_gemini")
    p.add_argument("--hid", type=int, default=3)
    p.add_argument("--kind", default="pick", choices=["pick", "talk", "gatekeep"])
    p.add_argument("--playbook", default="club_proactive_v1", help="a playbook name, or silent")
    p.add_argument("--page-size", type=int, default=None, help="products per page of the catalog search")
    p.add_argument("--open-first", type=int, default=None, help="the demonstration agent opens only the first K")
    p.add_argument("--serve", action="store_true", help="serve the session on 127.0.0.1 until the turn ends")
    p.add_argument("--port", type=int, default=8808)
    p.add_argument("--seed", type=int, default=20270101)
    p.add_argument("--category", default="whey_protein")
    p.add_argument("--horizon", type=int, default=180)
    p.set_defaults(fn=cmd_sandbox)
    p = sub.add_parser("docs", help="rewrite docs/REFERENCE.md from the code")
    p.add_argument("--out", default=os.path.join("docs", "REFERENCE.md"))
    p.set_defaults(fn=cmd_docs)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
