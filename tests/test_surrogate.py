"""The surrogate agent and the prediction-powered estimate."""

import os
import tempfile
import unittest

from simengine.actors.seller import Silent, load_playbook
from simengine.driver import ScriptedBackend, run_many
from simengine.engine import RunSpec
from simengine.experiments import Ctx
from simengine.infer.ppi import ppi_mean
from simengine.rng import draw_int, draw_ppm
from simengine.surrogate import CLogit, Surrogate, SurrogateBackend, Tape, pick_alternatives, same_move


def _record(n=90, start=0):
    ctx = Ctx(ScriptedBackend(), n=start + n)
    pop = ctx.population()[start:]
    world = ctx.world("today_gemini")
    tape = Tape(ctx.backend)
    specs = [RunSpec(hh, mk, world, load_playbook("club_proactive_v1"), ctx.seed, 180) for hh, mk in pop]
    specs += [RunSpec(hh, mk, world, Silent(), ctx.seed, 180) for hh, mk in pop]
    results = run_many(specs, tape)
    return ctx, pop, world, tape, results


class Learner(unittest.TestCase):
    def _groups(self, n=600):
        # the planted rule: utility = 2 * quality - 3 * price, plus an extreme-value draw per alternative
        import math
        groups = []
        for g in range(n):
            alts, utils = [], []
            for j in range(3):
                q = draw_int(1, 0, 10, "q", g, j) / 10
                p = draw_int(1, 0, 10, "p", g, j) / 10
                u = (draw_ppm(1, "g", g, j) + 0.5) / 1_000_000
                alts.append({"quality": q, "price": p})
                utils.append(2 * q - 3 * p - math.log(-math.log(u)))
            groups.append((alts, max(range(3), key=lambda j: utils[j])))
        return groups

    def test_a_planted_rule_is_read_back(self):
        model = CLogit().fit(self._groups(), epochs=12)
        self.assertAlmostEqual(model.w["quality"], 2.0, delta=0.5)
        self.assertAlmostEqual(model.w["price"], -3.0, delta=0.6)
        p = model.probs([{"quality": 1.0, "price": 0.0}, {"quality": 0.0, "price": 1.0}])
        self.assertAlmostEqual(sum(p), 1.0)
        self.assertGreater(p[0], 0.95)

    def test_training_is_repeatable_and_lowers_the_loss(self):
        groups = self._groups(300)
        a, b = CLogit().fit(groups), CLogit().fit(groups)
        self.assertEqual(a.w, b.w)
        self.assertLess(a.loss(groups), CLogit().loss(groups))       # an untrained model guesses evenly


class Student(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx, cls.pop, cls.world, cls.tape, cls.results = _record(90)
        cls.student = Surrogate().fit(cls.tape.pairs)
        _, _, _, cls.fresh, _ = _record(40, start=90)

    def test_every_answer_of_the_teacher_has_its_alternative(self):
        for d, m in self.tape.pairs:
            if d.kind == "pick":
                _, moves = pick_alternatives(d.obs)
                self.assertTrue(any(same_move("pick", mv, m) for mv in moves), m)

    def test_the_student_copies_picks_it_never_saw_better_than_the_usual_answer(self):
        fid = self.student.fidelity(self.fresh.pairs)
        self.assertGreater(fid["pick"]["agree"], fid["pick"]["usual_answer"] + 0.1)
        self.assertGreater(fid["pick"]["agree"], 0.75)
        self.assertEqual(fid["pick"]["unseen"], 0)
        self.assertEqual(set(fid), {"pick", "gatekeep", "talk"})

    def test_the_student_plays_whole_lives_and_is_repeatable(self):
        specs = [RunSpec(hh, mk, self.world, load_playbook("club_proactive_v1"), self.ctx.seed, 180)
                 for hh, mk in self.pop[:30]]
        a = run_many(specs, SurrogateBackend(self.student))
        b = run_many(specs, SurrogateBackend(self.student))
        self.assertEqual([r.digest for r in a], [r.digest for r in b])
        self.assertGreater(sum(r.counts["decisions"] for r in a), 100)
        for r in a:
            self.assertEqual(r.counts["invalid_moves"], 0)

    def test_a_saved_student_answers_the_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "student.json")
            self.student.save(path)
            again = Surrogate.load(path)
        for d, _ in self.fresh.pairs[:200]:
            self.assertEqual(self.student.move(d), again.move(d))
        self.assertEqual(again.agents(), ("calc", "cautious", "social"))

    def test_unsure_decisions_can_go_to_the_teacher(self):
        decisions = [d for d, _ in self.fresh.pairs[:300]]
        alone = SurrogateBackend(self.student)
        alone.decide(decisions)
        self.assertEqual(alone.stats["routed"], 0)
        routed = SurrogateBackend(self.student, teacher=ScriptedBackend(), route_below=0.7)
        moves = routed.decide(decisions)
        self.assertEqual(len(moves), 300)
        self.assertTrue(0 < routed.stats["routed"] < 300, routed.stats)
        everything = SurrogateBackend(self.student, teacher=ScriptedBackend(), route_below=1.01)
        teacher = ScriptedBackend().decide(decisions)
        self.assertEqual(everything.decide(decisions), teacher)

    def test_an_agent_the_student_never_saw_is_refused(self):
        d, _ = self.fresh.pairs[0]
        stranger = type(d)(d.kind, d.obs, d.hid, d.day, d.step, d.sample, "unknown-model", d.seed)
        with self.assertRaises(KeyError):
            SurrogateBackend(self.student).decide([stranger])
        self.assertEqual(len(SurrogateBackend(self.student, teacher=ScriptedBackend(
            {"unknown-model": ScriptedBackend().personas["calc"]})).decide([stranger])), 1)

    def test_a_biased_copy_answers_differently(self):
        bad = self.student.biased("price", 0.0)
        picks = [d for d, _ in self.fresh.pairs if d.kind == "pick"][:200]
        self.assertGreater(sum(self.student.move(d) != bad.move(d) for d in picks), 5)


class PredictionPowered(unittest.TestCase):
    def _data(self, rep, n=60, big=600, bias=0, noise=30, useless=False):
        truth = [draw_int(rep, 0, 400, "y", i) for i in range(n + big)]
        if useless:
            f = [draw_int(rep, 0, 400, "f", i) for i in range(n + big)]
        else:
            f = [t + bias + draw_int(rep, -noise, noise, "e", i) for i, t in enumerate(truth)]
        return truth, f

    def test_a_good_stand_in_narrows_the_interval(self):
        y, f = self._data(1)
        est = ppi_mean(y[:60], f[:60], f[60:])
        self.assertLess(est["half_width"], est["classical_half_width"] * 0.5)
        self.assertGreater(est["worth_labelled"], 200)
        self.assertGreater(est["lam"], 0.7)

    def test_a_useless_stand_in_is_ignored(self):
        y, f = self._data(2, useless=True)
        est = ppi_mean(y[:60], f[:60], f[60:])
        self.assertLess(est["lam"], 0.25)
        self.assertLess(est["half_width"], est["classical_half_width"] * 1.05)

    def test_a_biased_stand_in_is_corrected_and_the_interval_holds(self):
        covered, naive_off = 0, 0
        for rep in range(200):
            y, f = self._data(rep, bias=80)
            truth = 200.0                                   # the mean of a draw between 0 and 400
            est = ppi_mean(y[:60], f[:60], f[60:])
            covered += est["low"] <= truth <= est["high"]
            naive_off += abs(est["stand_in_only"] - truth) > 40
        self.assertGreaterEqual(covered, 180)               # about 95% of 200
        self.assertEqual(naive_off, 200)                    # the stand-in alone is wrong every time

    def test_fixed_weights_and_bad_input(self):
        y, f = self._data(3)
        self.assertEqual(ppi_mean(y[:60], f[:60], f[60:], lam=0.0)["estimate"], sum(y[:60]) / 60)
        one = ppi_mean(y[:60], f[:60], f[60:], lam=1.0)
        self.assertAlmostEqual(one["estimate"], sum(y[:60]) / 60 + sum(f[60:]) / 600 - sum(f[:60]) / 60)
        self.assertEqual(ppi_mean(y[:60], f[:60], [])["lam"], 0.0)
        with self.assertRaises(ValueError):
            ppi_mean(y[:60], f[:59], f[60:])
        with self.assertRaises(ValueError):
            ppi_mean(y[:1], f[:1], f[60:])


if __name__ == "__main__":
    unittest.main()
