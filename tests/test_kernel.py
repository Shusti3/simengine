"""The referee, money and seeded draws."""

import ast
import os
import unittest

from simengine import money, rng
from simengine.actors.seller import build_offer
from simengine.kernel import (DIALS, Bid, Ledger, Quote, check_approach, clear_slot, clear_sponsor, needs_owner,
                              quote_usable, sale_profit, validate_offer)
from simengine.world import make_market
from simengine.worldlib import FUTURES, load_world, today_worlds

ROOT = os.path.join(os.path.dirname(os.path.dirname(__file__)), "simengine")


class Money(unittest.TestCase):
    def test_whole_numbers_and_rounding(self):
        self.assertEqual(money.discounted(3500, 500), 3325)
        self.assertEqual(money.apply_bp(3333, 5000), 1667)      # half rounds away from zero
        self.assertEqual(money.div_round(-5, 2), -3)
        self.assertIsInstance(money.discounted(1999, 333), int)

    def test_kernel_and_engine_hold_no_float_clock_or_randomness(self):
        files = [os.path.join(ROOT, "kernel", f) for f in os.listdir(os.path.join(ROOT, "kernel"))]
        files += [os.path.join(ROOT, "money.py"), os.path.join(ROOT, "engine.py")]
        for path in files:
            if not path.endswith(".py"):
                continue
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                    for bad in ("random", "time", "datetime", "math", "socket", "urllib"):
                        self.assertNotIn(bad, names, f"{path} imports {bad}")
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                    self.fail(f"{path}:{node.lineno} uses true division")
                if isinstance(node, ast.Constant) and isinstance(node.value, float):
                    self.fail(f"{path}:{node.lineno} holds a float")
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "float":
                    self.fail(f"{path}:{node.lineno} calls float()")


class Draws(unittest.TestCase):
    def test_same_key_same_value_and_in_range(self):
        self.assertEqual(rng.draw_ppm(7, "a", 1), rng.draw_ppm(7, "a", 1))
        self.assertNotEqual(rng.draw_ppm(7, "a", 1), rng.draw_ppm(8, "a", 1))
        xs = [rng.draw_int(3, 5, 9, i) for i in range(500)]
        self.assertEqual((min(xs), max(xs)), (5, 9))
        share = sum(rng.draw_bool(3, 250_000, i) for i in range(4000)) / 4000
        self.assertAlmostEqual(share, 0.25, delta=0.03)


class Worlds(unittest.TestCase):
    def test_every_world_loads_and_labels_every_dial(self):
        names = today_worlds() + sorted(FUTURES)
        self.assertEqual(len(today_worlds()), 4)
        for name in names:
            w = load_world(name)
            self.assertEqual({d for d, _ in w.vector()}, set(DIALS))
            for dial, _ in w.vector():
                self.assertIn(w.label(dial), ("exists_today", "protocol_draft", "does_not_exist"))

    def test_a_future_is_today_with_the_named_dials_moved(self):
        today = dict(load_world("today_gemini").vector())
        for name, (root, changes) in FUTURES.items():
            future = dict(load_world(name).vector())
            diff = {k for k in today if today[k] != future[k]}
            self.assertEqual(root, "today_gemini")
            self.assertTrue(diff <= set(changes), name)

    def test_the_weakest_label_wins_and_only_for_dials_used(self):
        w = load_world("future_declared_need")
        self.assertEqual(w.label_for({"door_inbox"}), "exists_today")
        self.assertEqual(w.label_for({"door_inbox", "seller_knows"}), "does_not_exist")

    def test_moving_a_dial_on_the_fly_and_rejecting_a_bad_position(self):
        w = load_world("today_gemini+agent_may=within_mandate+approach_fee=20")
        self.assertEqual(w.get("agent_may"), "within_mandate")
        self.assertEqual(w.get("approach_fee"), 20)
        with self.assertRaises(Exception):
            load_world("today_gemini").move("agent_may", "anything_goes")


class Referee(unittest.TestCase):
    def setUp(self):
        self.mk = make_market(1, "whey_protein", 0)
        self.brand = self.mk.brand
        self.world = load_world("today_gemini")

    def _check(self, spec, world=None):
        offer = build_offer(spec, self.brand, 10, "o")
        return validate_offer(world or self.world, offer, list_price=self.brand.list_price,
                              floor=self.brand.floor, catalog_facts=self.brand.facts())

    def test_below_the_floor_the_list_price_stands(self):
        offer, notes = self._check({"cells": [{"discount_bp": 9000}]})
        self.assertEqual(offer.cells[0].price, self.brand.list_price)
        self.assertTrue(notes)

    def test_inside_the_limits_the_offer_passes_unchanged(self):
        offer, notes = self._check({"cells": [{"discount_bp": 500}]})
        self.assertEqual(offer.cells[0].price, money.discounted(self.brand.list_price, 500))
        self.assertFalse(notes)

    def test_a_quote_needs_a_world_with_quotes(self):
        none = self.world.move("quote", "none")
        offer, _ = self._check({"quote_days": 3, "cells": [{"hold_days": 3}]}, none)
        self.assertIsNone(offer.quote)
        self.assertEqual(offer.cells[0].terms.hold_days, 0)
        offer, _ = self._check({"quote_days": 3, "cells": [{}]}, self.world.move("quote", "signed"))
        self.assertIsNotNone(offer.quote)

    def test_an_ungrounded_claim_is_removed_when_claims_are_checked(self):
        spec = {"claims": {"rating": 50}, "cells": [{}]}
        offer, notes = self._check(spec, self.world.move("claim_check", "on"))
        self.assertEqual(dict(offer.claims), {})
        self.assertIn("ungrounded_claim_removed", notes)
        offer, _ = self._check(spec)
        self.assertEqual(dict(offer.claims), {"rating": 50})

    def test_slot_rules(self):
        bids = [Bid("a", 100, 500_000), Bid("b", 80, 900_000), Bid("c", 30, 900_000)]
        self.assertEqual(clear_slot("none", bids), (None, 0))
        self.assertEqual(clear_slot("fixed", bids, fixed_price=90), ("a", 90))
        self.assertEqual(clear_slot("fixed", bids, fixed_price=200), (None, 0))
        self.assertEqual(clear_slot("second_price", bids, reserve=20), ("a", 80))
        winner, paid = clear_slot("second_price_quality", bids, reserve=20)
        self.assertEqual(winner, "b")                       # 80 x 0.9 beats 100 x 0.5
        self.assertTrue(20 <= paid <= 80)
        self.assertEqual(clear_slot("second_price", [Bid("a", 10)], reserve=20), (None, 0))

    def test_sponsor_rules(self):
        bids = [Bid("x", 450), Bid("y", 380), Bid("z", 300)]
        self.assertEqual(clear_sponsor("none", bids), (None, 0))
        self.assertEqual(clear_sponsor("card_linked", bids), ("x", 450))
        self.assertEqual(clear_sponsor("cleared_before_pick", bids), ("x", 380))

    def test_doors_mute_and_attention_cap(self):
        w = self.world
        self.assertEqual(check_approach(w, "inbox", 10, [], False), (True, "ok"))
        self.assertEqual(check_approach(w, "direct_line", 10, [], False)[1], "door_not_in_world")
        self.assertEqual(check_approach(w, "carrier_pigeon", 10, [], False)[1], "unknown_door")
        self.assertEqual(check_approach(w, "inbox", 10, [], True)[1], "muted")
        capped = w.move("attention_cap_30d", 2)
        self.assertEqual(check_approach(capped, "inbox", 40, [20, 30], False)[1], "attention_cap")
        self.assertTrue(check_approach(capped, "inbox", 80, [20, 30], False)[0])

    def test_who_needs_the_owner(self):
        w = self.world
        self.assertTrue(needs_owner(w, price=100, budget=1000, seller_allowed=True))
        free = w.move("agent_may", "within_mandate")
        self.assertFalse(needs_owner(free, price=100, budget=1000, seller_allowed=True))
        self.assertTrue(needs_owner(free, price=2000, budget=1000, seller_allowed=True))

    def test_quote_use_and_profit_of_a_sale(self):
        q = Quote(expiry_day=12, single_use=True, bound_agent="7")
        self.assertTrue(quote_usable(q, 12, "7", False))
        self.assertFalse(quote_usable(q, 13, "7", False))
        self.assertFalse(quote_usable(q, 11, "7", True))
        self.assertFalse(quote_usable(q, 11, "8", False))
        self.assertEqual(sale_profit(price=3325, cost=2100, perk_cost=100, platform_fee_bp=200, sponsor_in=380),
                         3325 + 380 - 2100 - 100 - 67)

    def test_the_ledger_hash_follows_the_events(self):
        a, b = Ledger(), Ledger()
        a.add(1, "sale", price=10)
        b.add(1, "sale", price=10)
        self.assertEqual(a.digest(), b.digest())
        b.add(2, "sale", price=10)
        self.assertNotEqual(a.digest(), b.digest())


if __name__ == "__main__":
    unittest.main()
