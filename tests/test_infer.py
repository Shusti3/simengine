"""The inference layer on data with a known answer."""

import unittest

from simengine.infer import (FeatureSpace, LinearSVM, bootstrap_ci, decision_list, flip_point, kmeans, logit_fit,
                             mean_ci, move_features, paired_diff, price_equivalents, variance_split, wilson)
from simengine.rng import draw_int, draw_logistic


def planted_rows(n=6000, worth=300, noise=300):
    rows = []
    for i in range(n):
        gap = (-1500, -1000, -500, 0, 500, 1000, 1500)[i % 7]
        lever = (i // 7) % 2
        u = -gap + worth * lever + draw_logistic(5, noise, i)
        rows.append({"gap_bp": gap, "lever": lever, "ours": 1 if u > 0 else 0})
    return rows


class Logit(unittest.TestCase):
    def test_a_planted_price_equivalent_is_read_back(self):
        est, lo, hi = price_equivalents(planted_rows(), ["lever"])["lever"]
        self.assertTrue(lo <= 300 <= hi)
        self.assertLess(abs(est - 300), 60)

    def test_a_lever_worth_nothing_reads_as_nothing(self):
        est, lo, hi = price_equivalents(planted_rows(worth=0), ["lever"])["lever"]
        self.assertTrue(lo <= 0 <= hi)

    def test_the_flip_point_is_where_the_lever_puts_it(self):
        rows = [r for r in planted_rows() if r["lever"] == 1]
        flip, lo, hi, steep, n = flip_point(rows)
        self.assertTrue(lo <= 300 <= hi)
        self.assertGreater(steep, 0)
        self.assertEqual(n, len(rows))

    def test_a_column_that_never_varies_is_refused(self):
        with self.assertRaises(ValueError):
            logit_fit([[1.0, 1.0], [1.0, 1.0], [1.0, 1.0]], [1, 0, 1], l2=0.0)


class Stats(unittest.TestCase):
    def test_intervals(self):
        share, lo, hi = wilson(30, 100)
        self.assertTrue(lo < 0.30 < hi and 0.21 < lo and hi < 0.40)
        self.assertEqual(wilson(0, 0), (0.0, 0.0, 1.0))
        m, lo, hi, n = mean_ci([1, 2, 3, 4, 5])
        self.assertEqual((m, n), (3.0, 5))
        self.assertTrue(lo < 3 < hi)

    def test_pairing_removes_shared_luck(self):
        base = [draw_int(1, 0, 1000, i) for i in range(200)]
        m, lo, hi, _ = paired_diff([b + 5 for b in base], base)
        self.assertEqual((m, lo, hi), (5.0, 5.0, 5.0))
        with self.assertRaises(ValueError):
            paired_diff([1, 2], [1])

    def test_the_bootstrap_is_repeatable(self):
        xs = [draw_int(2, 0, 100, i) for i in range(80)]
        self.assertEqual(bootstrap_ci(xs, seed=3), bootstrap_ci(xs, seed=3))
        stat, lo, hi = bootstrap_ci(xs, seed=3)
        self.assertTrue(lo <= stat <= hi)


class Models(unittest.TestCase):
    def test_kmeans_finds_two_groups_and_is_repeatable(self):
        rows = [[draw_int(1, 0, 10, i) / 10, draw_int(1, 0, 10, i, "y") / 10] for i in range(60)]
        rows += [[5 + draw_int(1, 0, 10, i, "a") / 10, 5 + draw_int(1, 0, 10, i, "b") / 10] for i in range(60)]
        labels, centers = kmeans(rows, 2, seed=4)
        self.assertEqual(len(set(labels[:60])), 1)
        self.assertEqual(len(set(labels[60:])), 1)
        self.assertNotEqual(labels[0], labels[-1])
        self.assertEqual(labels, kmeans(rows, 2, seed=4)[0])

    def test_the_svm_learns_a_clear_boundary_and_points_at_the_unsure_cases(self):
        feats = [{"a": (i % 10) / 10.0, "b": ((i * 7) % 13) / 13.0} for i in range(400)]
        y = [1 if f["a"] + f["b"] > 0.9 else 0 for f in feats]
        space = FeatureSpace(feats, min_count=1)
        X = space.rows(feats)
        svm = LinearSVM(seed=1).fit(X, y)
        self.assertGreater(svm.accuracy(X, y), 0.93)
        near = svm.borderline(X, 20)
        far = sorted(range(len(X)), key=lambda i: -abs(svm.score(X[i])))[:20]
        gap = lambda idx: sum(abs(feats[i]["a"] + feats[i]["b"] - 0.9) for i in idx) / len(idx)
        self.assertLess(gap(near), gap(far))

    def test_move_features_count_moves_and_ordered_pairs(self):
        moves = [{"day": 1, "kind": "gatekeep", "action": "relay"},
                 {"day": 2, "kind": "pick", "action": "choose", "target": "brand"},
                 {"day": 9, "kind": "pick", "action": "choose", "target": "rival_big"}]
        f = move_features(moves, "brand")
        self.assertEqual(f["gatekeep:relay"], 1)
        self.assertEqual(f["pick:choose:ours"], 1)
        self.assertEqual(f["gatekeep:relay>pick:choose:ours"], 1)
        self.assertNotIn("pick:choose:rival", move_features(moves, "brand", until_day=5))

    def test_rules_find_the_planted_segment(self):
        units = [{"tier": "gold" if i % 4 == 0 else "base", "noise": i % 3,
                  "gain": (500 if i % 4 == 0 else 0) + draw_int(1, -50, 50, i)} for i in range(400)]
        attrs = {"tier": lambda u: u["tier"], "noise": lambda u: u["noise"]}
        rules, rest = decision_list(units, lambda u: u["gain"], attrs)
        self.assertEqual(rules[0][:2], ("tier", "gold"))
        split = variance_split(units, lambda u: u["gain"], attrs)
        self.assertEqual(split[0][0], "tier")
        self.assertGreater(split[0][1], 0.8)


if __name__ == "__main__":
    unittest.main()
