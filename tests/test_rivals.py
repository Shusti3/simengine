"""Rivals that act: the engine path, the accounting, and the game theory on top."""

import unittest
from fractions import Fraction

from simengine import game
from simengine.actors.scripted import PERSONAS
from simengine.actors.seller import Blast, Playbook, Remind, Silent, load_playbook
from simengine.decisions import Decision
from simengine.driver import ScriptedBackend, run_many
from simengine.engine import RunSpec
from simengine.evolve import Arena, SEED_PLAYBOOK
from simengine.experiments.base import Ctx
from simengine.experiments.rivals import OFFER, RIVAL, strategies

SEED = 20270101


def _ctx(n=90):
    return Ctx(ScriptedBackend(), seed=SEED, n=n)


def _run(ctx, policy, rivals=None, keep=False, n=None):
    pop = ctx.population()[:n] if n else ctx.population()
    return run_many([RunSpec(hh, mk, ctx.world("today_gemini"), policy, SEED, 180, "s0", "t", (), keep, rivals)
                     for hh, mk in pop], ctx.backend)


class RivalPath(unittest.TestCase):
    def test_a_silent_policy_in_a_rivals_hands_changes_nothing(self):
        ctx = _ctx()
        ours = load_playbook("club_proactive_v1")
        a, b = _run(ctx, ours), _run(ctx, ours, {RIVAL: Silent()})
        self.assertEqual([r.digest for r in a], [r.digest for r in b])
        self.assertEqual([r.counts for r in a], [r.counts for r in b])

    def test_a_rival_is_counted_even_when_it_does_not_act(self):
        res = _run(_ctx(), Silent())
        self.assertTrue(any(r.rivals[RIVAL]["sales"] > 0 for r in res))
        for r in res:
            self.assertEqual(sum(v["sales"] for v in r.rivals.values()), r.counts["sales_rival"])
            self.assertEqual(r.rivals[RIVAL]["approaches"], 0)

    def test_an_acting_rival_approaches_sells_and_pays_for_it(self):
        ctx = _ctx(150)
        quiet = _run(ctx, Silent())
        loud = _run(ctx, Silent(), {RIVAL: Remind(lead=5, offer=OFFER)})
        self.assertGreater(sum(r.rivals[RIVAL]["approaches"] for r in loud), 50)
        self.assertGreater(sum(r.rivals[RIVAL]["relayed"] + r.rivals[RIVAL]["acted"] for r in loud), 0)
        self.assertGreater(sum(r.rivals[RIVAL]["discount_given"] for r in loud),
                           sum(r.rivals[RIVAL]["discount_given"] for r in quiet))
        for r in loud:                                   # the ledgers still agree with each other
            self.assertEqual(sum(v["sales"] for v in r.rivals.values()), r.counts["sales_rival"])

    def test_a_rival_writes_only_to_its_own_club(self):
        ctx = _ctx(150)
        res = _run(ctx, Silent(), {RIVAL: Blast(every=7, offer=OFFER)}, keep=True)
        wrote = sum(1 for r in res if r.rivals[RIVAL]["approaches"])
        blocked = sum(1 for r in res if r.rivals[RIVAL]["blocked"] and not r.rivals[RIVAL]["approaches"])
        self.assertGreater(wrote, 0)
        self.assertGreater(blocked, 0)                   # households outside its club: every message blocked
        for r in res:
            if not r.rivals[RIVAL]["approaches"]:
                self.assertFalse(any(e.get("kind") == "approach" and e.get("sender") == RIVAL
                                     for e in r.events if isinstance(e, dict)))

    def test_our_silence_still_adds_exactly_nothing_when_rivals_act(self):
        ctx = _ctx()
        rivals = {RIVAL: Blast(every=7, offer=OFFER)}
        a, b = _run(ctx, Silent(), rivals), _run(ctx, Silent(), rivals)
        self.assertEqual([r.digest for r in a], [r.digest for r in b])
        self.assertEqual(sum(x.profit - y.profit for x, y in zip(a, b)), 0)

    def test_an_unknown_rival_is_an_error(self):
        ctx = _ctx(3)
        with self.assertRaises(Exception):
            _run(ctx, Silent(), {"no_such_brand": Silent()})

    def test_a_blasting_rival_gets_muted_and_stops(self):
        res = _run(_ctx(150), Silent(), {RIVAL: Blast(every=7, offer=OFFER)})
        members = [r for r in res if r.rivals[RIVAL]["approaches"]]
        muted = [r for r in members if r.rivals[RIVAL]["muted"] or r.rivals[RIVAL]["muted_by_owner"]]
        self.assertGreater(len(muted), len(members) // 2)
        self.assertLess(max(r.rivals[RIVAL]["approaches"] for r in muted), 26)     # 26 weeks were on offer

    def test_the_scripted_agent_counts_other_senders_only_when_told(self):
        p = PERSONAS["calc"]
        msg = {"door": "inbox", "from": "b", "from_name": "B", "kind": "reminder", "wording": "plain", "text": "x"}
        base = {"kind": "gatekeep", "message": msg, "owner": {"may_buy_alone": False},
                "stock": {"days_left_estimate": 30}, "memory": {}, "approaches_30d": p.mute_after - 1,
                "ref_price": 1000, "need": {"product": "x"}}
        be = ScriptedBackend()
        alone = [m.action for m in be.decide([Decision("gatekeep", base, h, 5, 0, "s0", "calc", SEED)
                                              for h in range(300)])]
        crowd = [m.action for m in be.decide([Decision("gatekeep", dict(base, others_30d=6), h, 5, 0, "s0",
                                                       "calc", SEED) for h in range(300)])]
        self.assertNotIn("mute", alone)
        self.assertGreater(crowd.count("mute"), 30)


class Tables(unittest.TestCase):
    def test_pure_equilibrium_of_a_dilemma(self):
        A = [[3, 0], [5, 1]]
        B = [[3, 5], [0, 1]]
        self.assertEqual(game.pure_equilibria(A, B), [(1, 1)])
        self.assertEqual(game.dominant(A), 1)
        self.assertEqual(game.dominant(B, by_rows=False), 1)

    def test_matching_pennies_has_only_the_even_mix(self):
        A = [[1, -1], [-1, 1]]
        B = [[-1, 1], [1, -1]]
        self.assertEqual(game.pure_equilibria(A, B), [])
        eqs = game.mixed_equilibria(A, B)
        self.assertEqual(len(eqs), 1)
        self.assertEqual(eqs[0]["x"], [Fraction(1, 2)] * 2)
        self.assertEqual(eqs[0]["y"], [Fraction(1, 2)] * 2)
        self.assertEqual(game.exploitability(A, B, eqs[0]["x"], eqs[0]["y"]), (0, 0))

    def test_a_coordination_game_has_two_pure_and_one_mixed(self):
        A = [[2, 0], [0, 1]]
        B = [[1, 0], [0, 2]]
        eqs = game.mixed_equilibria(A, B)
        self.assertEqual(len(eqs), 3)
        mixed = [e for e in eqs if all(0 < p < 1 for p in e["x"])]
        self.assertEqual(mixed[0]["x"], [Fraction(2, 3), Fraction(1, 3)])
        self.assertEqual(mixed[0]["y"], [Fraction(1, 3), Fraction(2, 3)])
        for e in eqs:
            self.assertEqual(game.exploitability(A, B, e["x"], e["y"]), (0, 0))

    def test_rock_paper_scissors_needs_all_three(self):
        A = [[0, -1, 1], [1, 0, -1], [-1, 1, 0]]
        B = [[-v for v in row] for row in A]
        eqs = game.mixed_equilibria(A, B)
        self.assertEqual([e["x"] for e in eqs], [[Fraction(1, 3)] * 3])
        fp = game.fictitious_play(A, B, 3000)
        self.assertTrue(all(abs(float(p) - 1 / 3) < 0.05 for p in fp["x"] + fp["y"]))
        self.assertLess(float(fp["exploit_ours"]), 0.05)

    def test_fictitious_play_finds_the_dominant_cell(self):
        A = [[3, 0], [5, 1]]
        B = [[3, 5], [0, 1]]
        fp = game.fictitious_play(A, B, 200)
        self.assertGreater(float(fp["x"][1]), 0.98)
        self.assertGreater(float(fp["y"][1]), 0.98)


class PlayedGame(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = _ctx(120)
        S = strategies()
        cls.g = game.play(cls.ctx.population(), cls.ctx.world("today_gemini"), cls.ctx.backend, S, S, seed=SEED)

    def test_the_first_cell_is_the_plain_twin_run(self):
        twins = _run(self.ctx, Silent())
        self.assertEqual(self.g.cells[0, 0].ours, [r.profit for r in twins])
        self.assertEqual(self.g.our_edge(0, 0), (0.0, 0.0, 0.0))

    def test_every_equilibrium_found_holds_exactly(self):
        A, B = self.g.A(), self.g.B()
        eqs = game.mixed_equilibria(A, B)
        self.assertTrue(eqs)
        for e in eqs:
            self.assertEqual(game.exploitability(A, B, e["x"], e["y"]), (0, 0))
        for i, j in game.pure_equilibria(A, B):
            m = self.g.margin(i, j)
            self.assertGreaterEqual(m["ours"], 0)
            self.assertGreaterEqual(m["theirs"], 0)

    def test_the_game_is_repeatable(self):
        S = strategies()
        again = game.play(self.ctx.population(), self.ctx.world("today_gemini"), ScriptedBackend(), S, S, seed=SEED)
        self.assertEqual(again.A(), self.g.A())
        self.assertEqual(again.B(), self.g.B())


class Race(unittest.TestCase):
    def test_a_search_for_the_rival_scores_the_rivals_own_profit(self):
        ctx = _ctx(60)
        pop, world = ctx.population(), ctx.world("today_gemini")
        arena = Arena(pop, world, ctx.backend, SEED, side=RIVAL, ours=Silent(), rivals={})
        steps = {k: v for k, v in SEED_PLAYBOOK.items() if k not in ("shelf", "shelf_rules")}
        s = arena.score(steps)
        direct = _run(ctx, Silent(), {RIVAL: Playbook(steps)})
        base = _run(ctx, Silent())
        want = sum(a.rivals[RIVAL]["profit"] - b.rivals[RIVAL]["profit"] for a, b in zip(direct, base)) / len(pop)
        self.assertAlmostEqual(s.gain, want)
        self.assertEqual(arena.gains(steps), [a.rivals[RIVAL]["profit"] - b.rivals[RIVAL]["profit"]
                                              for a, b in zip(direct, base)])
        self.assertGreater(arena.ran, 0)

    def test_the_race_measures_on_other_members_and_is_repeatable(self):
        ctx = _ctx(80)
        pop, world = ctx.population(), ctx.world("today_gemini")
        hand = load_playbook("club_proactive_v1").data
        kw = dict(ours=hand, rounds=1, generations=1, children=2, seed=SEED, min_z=0.0)
        a = game.arms_race(pop[:40], pop[40:], world, ctx.backend, **kw)
        b = game.arms_race(pop[:40], pop[40:], world, ScriptedBackend(), **kw)
        self.assertEqual([s.our_gain for s in a.steps], [s.our_gain for s in b.steps])
        self.assertEqual([s.theirs for s in a.steps], [s.theirs for s in b.steps])
        self.assertEqual(a.steps[0].their_gain, (0.0, 0.0, 0.0))
        self.assertEqual((a.train, a.test), (40, 40))
        self.assertEqual([s.mover for s in a.steps], ["start", "rival", "ours"])

    def test_with_a_strict_guard_and_few_members_nobody_moves(self):
        ctx = _ctx(40)
        pop, world = ctx.population(), ctx.world("today_gemini")
        hand = load_playbook("club_proactive_v1").data
        r = game.arms_race(pop[:20], pop[20:], world, ctx.backend, ours=hand, rounds=2, generations=1, children=2,
                           seed=SEED, min_z=50.0)
        self.assertTrue(r.settled)
        self.assertEqual(len(r.steps), 3)                # the start and one round in which nothing changed
        self.assertFalse(any(s.changed for s in r.steps))
        self.assertEqual(r.steps[-1].ours, hand)


if __name__ == "__main__":
    unittest.main()
