"""Causal learning from twins: the honest tree, the policy tree and the holdout test bed."""

import unittest

from simengine.infer.causal import (effect_tree, holdout_trial, members_needed, pairs_needed, policy_tree,
                                    policy_value)
from simengine.rng import draw_int


def _members(n, seed=5):
    return [{"tier": ("gold", "base", "none")[draw_int(seed, 0, 2, "tier", i)],
             "linked": bool(draw_int(seed, 0, 1, "linked", i)),
             "days": draw_int(seed, 20, 80, "days", i)} for i in range(n)]


def _noise(i, scale=40, seed=5, tag="n"):
    return draw_int(seed, -scale, scale, tag, i)


class EffectTree(unittest.TestCase):
    def test_a_planted_segment_is_found_and_estimated_on_the_other_half(self):
        rows = _members(800)
        effects = [(300 if r["tier"] == "gold" else 0) + _noise(i) for i, r in enumerate(rows)]
        tree = effect_tree(rows, effects, ("tier", "linked", "days"), depth=2, min_leaf=30)
        self.assertEqual(tree.rule, ("tier", "==", "gold"))
        gold = tree.find({"tier": "gold", "linked": True, "days": 50})
        rest = tree.find({"tier": "base", "linked": True, "days": 50})
        self.assertTrue(gold.low <= 300 <= gold.high, gold)
        self.assertTrue(rest.low <= 0 <= rest.high, rest)
        self.assertIn("tier = gold", gold.rule)
        # every member of the estimating half is in one leaf, and that half is about half of the members
        self.assertTrue(300 < sum(lf.n for lf in tree.leaves()) < 500)

    def test_in_pure_noise_the_honest_numbers_do_not_claim_an_effect(self):
        rows = _members(1200)
        effects = [_noise(i, 100) for i in range(len(rows))]
        tree = effect_tree(rows, effects, ("tier", "linked", "days"), depth=3, min_leaf=40)
        leaves = tree.leaves()
        covering = sum(1 for lf in leaves if lf.low <= 0 <= lf.high)
        self.assertGreaterEqual(covering, len(leaves) - 1, [(lf.rule, lf.effect) for lf in leaves])
        # the half that chose the splits tells a more exciting story than the half that did not
        spread = lambda xs: max(xs) - min(xs)
        if len(leaves) > 1:
            self.assertGreater(spread([lf.build_effect for lf in leaves]), 0)

    def test_the_tree_is_repeatable_and_the_seed_changes_the_halves(self):
        rows = _members(400)
        effects = [(100 if r["linked"] else 0) + _noise(i) for i, r in enumerate(rows)]
        a = effect_tree(rows, effects, ("tier", "linked"), seed=3)
        b = effect_tree(rows, effects, ("tier", "linked"), seed=3)
        c = effect_tree(rows, effects, ("tier", "linked"), seed=4)
        self.assertEqual([(lf.rule, lf.n, lf.effect) for lf in a.leaves()],
                         [(lf.rule, lf.n, lf.effect) for lf in b.leaves()])
        self.assertNotEqual([lf.n for lf in a.leaves()], [lf.n for lf in c.leaves()])

    def test_a_numeric_attribute_is_split_at_a_threshold(self):
        rows = _members(900)
        effects = [(200 if r["days"] <= 40 else 0) + _noise(i, 20) for i, r in enumerate(rows)]
        tree = effect_tree(rows, effects, ("days",), depth=1, min_leaf=30)
        self.assertEqual(tree.rule[:2], ("days", "<="))
        self.assertTrue(30 <= tree.rule[2] <= 50, tree.rule)


class PolicyTree(unittest.TestCase):
    def test_a_planted_rule_is_learned_and_pays_on_members_it_never_saw(self):
        rows = _members(800)
        gains = {"offer": [(150 if r["linked"] else -150) + _noise(i) for i, r in enumerate(rows)],
                 "silence": [0] * len(rows)}
        train = [i for i in range(len(rows)) if i % 2 == 0]
        test = [i for i in range(len(rows)) if i % 2 == 1]
        tree = policy_tree(rows, gains, ("tier", "linked", "days"), train, depth=2, min_leaf=30)
        self.assertEqual(tree.find({"tier": "gold", "linked": True, "days": 30}).arm, "offer")
        self.assertEqual(tree.find({"tier": "gold", "linked": False, "days": 30}).arm, "silence")
        value = sum(policy_value(tree, rows, gains, test)) / len(test)
        self.assertGreater(value, max(sum(gains["offer"][i] for i in test) / len(test), 0) + 40)

    def test_noise_gives_one_playbook_for_all(self):
        rows = _members(600)
        gains = {"a": [10 + _noise(i, 200, tag="a") for i in range(len(rows))],
                 "b": [_noise(i, 200, tag="b") for i in range(len(rows))]}
        tree = policy_tree(rows, gains, ("tier", "linked", "days"), range(0, 600, 2), depth=3, min_leaf=20)
        self.assertLessEqual(len(tree.leaves()), 2)       # the guard keeps it from carving noise

    def test_without_the_guard_the_same_tree_carves_noise(self):
        rows = _members(600)
        gains = {"a": [10 + _noise(i, 200, tag="a") for i in range(len(rows))],
                 "b": [_noise(i, 200, tag="b") for i in range(len(rows))]}
        loose = policy_tree(rows, gains, ("tier", "linked", "days"), range(0, 600, 2), depth=3, min_leaf=20,
                            min_z=0.0)
        self.assertGreater(len(loose.leaves()), 2)


class Holdout(unittest.TestCase):
    def setUp(self):
        n = 500
        self.base = [draw_int(9, 0, 1000, "base", i) for i in range(n)]
        self.control = [b + _noise(i, 100, tag="c") for i, b in enumerate(self.base)]
        self.treated = [c + 60 + _noise(i, 30, tag="t") for i, c in enumerate(self.control)]

    def test_the_estimate_is_right_on_average_and_the_interval_holds(self):
        t = holdout_trial(self.treated, self.control, holdout_ppm=300_000, reps=200, seed=2)
        self.assertAlmostEqual(t["truth"], 60, delta=4)
        self.assertLess(abs(t["bias"]), 4 * t["sd_estimate"] / 200 ** 0.5)
        self.assertGreaterEqual(t["coverage"], 0.9)
        self.assertEqual(t["replays"], 200)

    def test_a_covariate_from_before_the_test_tightens_the_interval_without_bias(self):
        plain = holdout_trial(self.treated, self.control, holdout_ppm=300_000, reps=120, seed=2)
        adj = holdout_trial(self.treated, self.control, holdout_ppm=300_000, reps=120, seed=2,
                            covariate=self.base)
        self.assertLess(adj["half_width"], plain["half_width"] * 0.6)
        self.assertGreater(adj["power"], plain["power"])
        self.assertLess(abs(adj["bias"]), 6)
        self.assertGreaterEqual(adj["coverage"], 0.9)

    def test_no_effect_is_rarely_called_an_effect(self):
        t = holdout_trial(self.control, self.control, holdout_ppm=500_000, reps=200, seed=3)
        self.assertEqual(t["truth"], 0)
        self.assertLessEqual(t["power"], 0.1)

    def test_members_needed(self):
        self.assertEqual(members_needed(1.0, 1.0, 1.0, holdout_share=0.5), 32)      # (1.96 + 0.84)^2 * 4
        self.assertGreater(members_needed(1.0, 1.0, 1.0, holdout_share=0.1),
                           members_needed(1.0, 1.0, 1.0, holdout_share=0.5))
        self.assertEqual(members_needed(1.0, 1.0, 0.5), 4 * 31 + 2)                 # quarter the effect^2
        self.assertEqual(pairs_needed(1.0, 1.0), 8)
        self.assertEqual(members_needed(1.0, 1.0, 0.0), 0)


if __name__ == "__main__":
    unittest.main()
