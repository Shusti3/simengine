"""Calibration: probes, the auxiliary fit, recovery of a hidden agent, the accuracy score."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace

from simengine.actors.scripted import PERSONAS
from simengine.calibrate import (FIELDS, LEVERS, Posterior, answer, aux_alternatives, design, fit, load,
                                 persona_from, save, score, usual_answer_score)
from simengine.calibrate.fit import aux_fit
from simengine.cli import main
from simengine.driver import ScriptedBackend
from simengine.experiments.calibration import hidden_persona
from simengine.runner import make_backend, run_experiments

HIDDEN = replace(PERSONAS["calc"], name="hidden", rating_bp=210, reviews_bp=30, return_bp=600, default_bp=800,
                 known_bp=60, first_slot_bp=350, sponsored_bp=-250, scarcity_bp=-300, badge_bp=320, noise_bp=200)


def _answered(n, start=0, persona=HIDDEN):
    return answer(design(n, agent=persona.name, seed=5, start=start), ScriptedBackend({persona.name: persona}))


class Probes(unittest.TestCase):
    def test_the_design_rotates_every_lever_and_is_repeatable(self):
        a, b = design(100, agent="x", seed=1), design(100, agent="x", seed=1)
        self.assertEqual([p.to_json() for p in a], [p.to_json() for p in b])
        self.assertEqual({p.lever for p in a}, set(LEVERS))
        self.assertTrue(all(p.move is None and p.decision.kind == "pick" for p in a))
        fresh = design(100, agent="x", seed=1, start=500)
        self.assertEqual(fresh[0].decision.hid, 500)
        gaps = {p.decision.obs["candidates"][0]["offers"][0]["cells"][0]["price"] for p in a}
        self.assertGreater(len(gaps), 5)

    def test_one_lever_changes_one_thing(self):
        by = {p.lever: p.decision.obs for p in design(len(LEVERS), agent="x", seed=1)}
        ours = lambda obs: next(c for c in obs["candidates"] if c["seller"] == "brand")
        self.assertEqual(ours(by["rating"])["facts"]["rating"], 48)
        self.assertEqual(ours(by["none"])["facts"]["rating"], 45)
        self.assertEqual(by["default"]["owner"]["check_first"], "brand")
        self.assertIsNone(by["none"]["owner"]["check_first"])
        self.assertEqual(ours(by["scarcity"])["offers"][0]["pressure"], "scarcity")
        self.assertTrue(ours(by["sponsored"]).get("sponsored"))
        self.assertEqual(ours(by["first_slot"])["position"], 1)

    def test_answered_probes_survive_a_file(self):
        probes = _answered(40)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "probes.jsonl")
            save(probes, path)
            again = load(path)
        self.assertEqual(len(again), 40)
        for p, q in zip(probes, again):
            self.assertEqual((p.move.action, p.move.target, p.move.cell), (q.move.action, q.move.target, q.move.cell))
            self.assertEqual(p.decision.obs, q.decision.obs)
            self.assertEqual(p.lever, q.lever)


class Auxiliary(unittest.TestCase):
    def test_the_newton_fit_reads_back_a_planted_logit(self):
        import math
        from simengine.rng import draw_int, draw_ppm
        groups = []
        for g in range(700):
            alts, utils = [], []
            for j in range(3):
                q, p = draw_int(1, 0, 10, "q", g, j) / 10, draw_int(1, 0, 10, "p", g, j) / 10
                u = (draw_ppm(1, "g", g, j) + 0.5) / 1_000_000
                alts.append({"quality": q, "price": p})
                utils.append(2 * q - 3 * p - math.log(-math.log(u)))
            groups.append((alts, max(range(3), key=lambda j: utils[j])))
        names, beta, cov = aux_fit(groups)
        w = dict(zip(names, beta))
        se = {n: cov[i][i] ** 0.5 for i, n in enumerate(names)}
        self.assertAlmostEqual(w["quality"], 2.0, delta=3 * se["quality"])
        self.assertAlmostEqual(w["price"], -3.0, delta=3 * se["price"])
        self.assertTrue(0.05 < se["price"] < 0.5)

    def test_a_pick_becomes_alternatives_with_one_feature_per_lever(self):
        obs = design(len(LEVERS), agent="x", seed=1)[LEVERS.index("badge")].decision.obs
        alts, moves = aux_alternatives(obs)
        self.assertEqual(len(alts), len(moves))
        self.assertEqual({m.action for m in moves}, {"choose", "ask_owner", "wait", "none"})
        ours = next(a for a, m in zip(alts, moves) if m.action == "choose" and m.target == "brand")
        self.assertEqual(ours.get("badge"), 1.0)


class Fit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probes = _answered(300)
        cls.held = _answered(150, start=10_000)
        cls.post = fit(cls.probes, seed=3, agent="hidden")

    def test_a_hidden_agent_is_recovered_with_honest_ranges(self):
        inside = 0
        for i, f in enumerate(self.post.fields):
            lo, hi = self.post.interval(i)
            self.assertLessEqual(lo, hi)
            inside += lo <= getattr(HIDDEN, f[0]) <= hi
        self.assertGreaterEqual(inside, 7, inside)
        noise = self.post.point[[f[0] for f in self.post.fields].index("noise_bp")]
        self.assertAlmostEqual(noise, 200, delta=50)
        self.assertEqual(self.post.probes, 300)
        self.assertEqual(len(self.post.particles), 400)

    def test_the_95_percent_range_holds_the_truth_about_as_often_as_it_says(self):
        # Five hidden agents the fitter never sees, ten weights each. A range that is too narrow is the
        # usual way such a fit lies: with slopes left over from the search it held the truth 8 times in 10.
        inside = total = 0
        for seed in (1, 2, 3, 4, 5):
            hidden = hidden_persona(seed)
            probes = answer(design(120, agent="hidden", seed=seed), ScriptedBackend({"hidden": hidden}))
            post = fit(probes, seed=seed, agent="hidden")
            for i, f in enumerate(post.fields):
                lo, hi = post.interval(i)
                inside += lo <= getattr(hidden, f[0]) <= hi
                total += 1
        self.assertGreaterEqual(inside, 44, f"{inside} of {total}")

    def test_the_fit_is_repeatable(self):
        again = fit(self.probes, seed=3, agent="hidden")
        self.assertEqual(again.point, self.post.point)
        self.assertEqual(again.particles, self.post.particles)

    def test_the_fitted_agent_predicts_held_back_answers_nearly_as_well_as_the_truth(self):
        truth = score(HIDDEN, self.held)["log_loss"]
        fitted = score(self.post.persona(), self.held)["log_loss"]
        default = score(PERSONAS["calc"], self.held)["log_loss"]
        usual = usual_answer_score(self.held)["log_loss"]
        self.assertLess(fitted, truth + 0.05)
        self.assertLess(fitted, default)
        self.assertLess(truth, usual)
        worlds = self.post.worlds(4)
        self.assertLess(score(list(worlds.values()), self.held)["log_loss"], default)

    def test_the_score_cannot_be_won_by_being_sharp(self):
        # an agent with the right weights and almost no noise is confident and often wrong
        sharp = replace(HIDDEN, name="sharp", noise_bp=5)
        self.assertGreater(score(sharp, self.held)["log_loss"], score(HIDDEN, self.held)["log_loss"])

    def test_the_cloud_survives_a_file_and_gives_named_agents(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "post.json")
            self.post.save(path)
            again = Posterior.load(path)
            backend, personas, planted = make_backend("calibrated:" + path)
        self.assertEqual([round(v) for v in again.point], [round(v) for v in self.post.point])
        self.assertAlmostEqual(sum(again.weights), 1.0)
        worlds = again.worlds(3, seed=2)
        self.assertEqual(sorted(worlds), ["world0", "world1", "world2"])
        self.assertEqual(worlds["world0"].name, "world0")
        self.assertFalse(planted)
        self.assertEqual(len(personas), 6)
        self.assertIn("fitted to the answers of hidden", backend.evidence)
        self.assertGreater(again.effective_particles(), 30)

    def test_too_few_probes_and_wrong_files_are_refused(self):
        with self.assertRaises(ValueError):
            fit(self.probes[:10])
        with self.assertRaises(ValueError):
            Posterior.from_dict({"format": "something else"})

    def test_price_is_the_yardstick(self):
        # an agent with every weight and the noise halved gives the same answers to the same draws,
        # so only price equivalents can be learned; the fit keeps price fixed.
        self.assertNotIn("price_ppm", [f[0] for f in FIELDS])
        p = persona_from([100] * len(FIELDS))
        self.assertEqual(p.price_ppm, PERSONAS["calc"].price_ppm)
        self.assertEqual(p.rating_bp, 100)


class EndToEnd(unittest.TestCase):
    def test_the_hidden_agent_of_the_experiment_is_not_a_named_persona(self):
        h = hidden_persona(20270101)
        for name, lo, hi, _ in FIELDS:
            self.assertTrue(lo < getattr(h, name) < hi)
        self.assertNotIn(h, PERSONAS.values())
        self.assertNotEqual(hidden_persona(1), hidden_persona(2))

    def test_the_command_writes_a_posterior_that_a_run_accepts(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "post.json")
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(main(["calibrate", "--probes", "120", "--out", out]), 0)
            self.assertIn("accuracy score", buf.getvalue())
            self.assertTrue(os.path.isfile(out + ".probes.jsonl"))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["calibrate", "--probes-file", out + ".probes.jsonl", "--out", out]), 0)
            run = run_experiments(["P1_timing"], n=40, agent="calibrated:" + out)
        self.assertEqual(len(run["experiments"]), 1)
        self.assertIn("rehearsal", run["meta"]["evidence"])
        self.assertFalse(run["meta"]["planted"])


if __name__ == "__main__":
    unittest.main()
