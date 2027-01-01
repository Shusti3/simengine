"""The loop over time: repeatability, twins, doors, limits, forks."""

import unittest

from simengine.actors.seller import Blast, Remind, Silent, load_playbook
from simengine.driver import ScriptedBackend, branch_of, run_many, twin_of
from simengine.engine import RunSpec
from simengine.world import make_household, make_market
from simengine.worldlib import load_world

SEED = 20270101
OFFER = {"kind": "price_offer", "cells": [{"id": "a", "discount_bp": 500}]}


def specs(world, policy, n=120, seed=SEED, keep=False, **kw):
    out = []
    for i in range(n):
        mk = make_market(seed, "whey_protein", i % 3)
        out.append(RunSpec(make_household(seed, i, "whey_protein", sponsors=mk.sponsors), mk, load_world(world)
                           if isinstance(world, str) else world, policy, seed, keep_events=keep, **kw))
    return out


def run(world, policy, **kw):
    return run_many(specs(world, policy, **kw), ScriptedBackend())


class Repeatable(unittest.TestCase):
    def test_the_same_run_twice_gives_the_same_ledgers(self):
        play = load_playbook("club_proactive_v1")
        a, b = run("today_gemini", play), run("today_gemini", play)
        self.assertEqual([r.digest for r in a], [r.digest for r in b])

    def test_another_seed_gives_another_world(self):
        play = load_playbook("club_proactive_v1")
        a, b = run("today_gemini", play, n=40), run("today_gemini", play, n=40, seed=5)
        self.assertNotEqual([r.digest for r in a], [r.digest for r in b])

    def test_every_counter_is_a_whole_number(self):
        for r in run("future_mandate", load_playbook("options_first"), n=60):
            for k, v in r.counts.items():
                self.assertIsInstance(v, int, k)


class Twins(unittest.TestCase):
    def test_a_silent_seller_adds_exactly_nothing_in_every_world(self):
        for world in ("today_gemini", "today_chatgpt", "future_auto_trigger", "future_standing_order"):
            ss = specs(world, Silent(), n=60)
            a = run_many(ss, ScriptedBackend())
            t = run_many([twin_of(s) for s in ss], ScriptedBackend())
            self.assertEqual([r.digest for r in a], [r.digest for r in t], world)

    def test_stopping_the_playbook_on_day_zero_equals_the_twin(self):
        ss = specs("today_gemini", load_playbook("club_proactive_v1"), n=60)
        stopped = run_many([branch_of(s, 0, {"policy": Silent(), "sample": "s0"}, "stop") for s in ss],
                           ScriptedBackend())
        t = run_many([twin_of(s) for s in ss], ScriptedBackend())
        self.assertEqual([r.counts for r in stopped], [r.counts for r in t])

    def test_the_playbook_changes_something(self):
        ss = specs("today_gemini", load_playbook("club_proactive_v1"))
        a = run_many(ss, ScriptedBackend())
        t = run_many([twin_of(s) for s in ss], ScriptedBackend())
        self.assertGreater(sum(r.counts["approaches"] for r in a), 0)
        self.assertNotEqual(sum(r.profit for r in a), sum(r.profit for r in t))


class DoorsAndLimits(unittest.TestCase):
    def test_a_closed_door_lets_nothing_through(self):
        world = load_world("today_gemini").move("door_inbox", "off")
        res = run(world, Remind(lead=5, offer=OFFER))
        self.assertEqual(sum(r.counts["approaches"] for r in res), 0)
        self.assertGreater(sum(r.counts["blocked"] for r in res), 0)

    def test_only_club_members_are_ever_approached(self):
        res = run("today_gemini", Blast(every=7, offer=OFFER), keep=True)
        for r, s in zip(res, specs("today_gemini", Silent())):
            if not s.hh.member:
                self.assertEqual(r.counts["approaches"], 0)

    def test_no_sale_below_the_brands_floor(self):
        deep = {"kind": "price_offer", "cells": [{"id": "a", "discount_bp": 9000}]}
        ss = specs("today_gemini", Remind(lead=5, offer=deep), keep=True)
        for r, s in zip(run_many(ss, ScriptedBackend()), ss):
            for e in r.events:
                if e["kind"] == "sale" and e["seller"] == "brand":
                    self.assertGreaterEqual(e["price"], s.market.brand.floor)

    def test_after_a_mute_the_brand_is_silent(self):
        res = run("today_gemini", Blast(every=2, offer=OFFER), keep=True)
        muted = 0
        for r in res:
            day = next((e["day"] for e in r.events if e["kind"] == "muted"), None)
            if day is None:
                continue
            muted += 1
            self.assertFalse([e for e in r.events if e["kind"] == "approach" and e["day"] > day])
        self.assertGreater(muted, 5)

    def test_the_attention_cap_holds_in_every_window(self):
        world = load_world("today_gemini").move("attention_cap_30d", 2).move("mute_allowed", "off")
        for r in run(world, Blast(every=3, offer=OFFER), n=60, keep=True):
            days = [e["day"] for e in r.events if e["kind"] == "approach"]
            for d in days:
                self.assertLessEqual(sum(1 for x in days if 0 <= d - x < 30), 2)

    def test_an_approach_fee_is_charged_per_approach(self):
        world = load_world("today_gemini").move("approach_fee", 20)
        for r in run(world, Remind(lead=5, offer=OFFER), n=60):
            self.assertEqual(r.counts["approach_fees"], 20 * r.counts["approaches"])

    def test_a_result_carries_the_weakest_label_it_used(self):
        play = load_playbook("club_proactive_v1")
        self.assertEqual({r.label for r in run("today_gemini", play, n=60)}, {"exists_today"})
        future = run("future_declared_need", play, n=60)
        used = {r.label for r in future if "seller_knows" in r.used}
        self.assertEqual(used, {"does_not_exist"})

    def test_a_member_price_at_checkout_is_paid_but_not_a_price_rise(self):
        from simengine.actors.seller import Shelf
        world = load_world("today_gemini").move("agent_knows_club", "at_checkout")
        pol = Shelf(spec={"member_only": True, "cells": [{"id": "a", "discount_bp": 500}]})
        ss = specs(world, pol, keep=True)
        res = run_many(ss, ScriptedBackend())
        tw = run_many([twin_of(s) for s in ss], ScriptedBackend())
        self.assertGreaterEqual(sum(r.counts["sales_ours"] for r in res), sum(r.counts["sales_ours"] for r in tw))
        self.assertGreater(sum(r.counts["discount_given"] for r in res), 0)


class Forks(unittest.TestCase):
    def test_a_fork_shares_its_past_with_the_original(self):
        ss = specs("today_gemini", load_playbook("club_proactive_v1"), n=40, keep=True)
        base = run_many(ss, ScriptedBackend())
        world = load_world("future_mandate")
        forked = run_many([branch_of(s, 90, {"world": world}, "fork") for s in ss], ScriptedBackend())
        differ = 0
        for a, b in zip(base, forked):
            self.assertEqual([e for e in a.events if e["day"] < 90], [e for e in b.events if e["day"] < 90])
            differ += a.digest != b.digest
        self.assertGreater(differ, 0)

    def test_fresh_answers_after_the_fork_change_some_lives(self):
        ss = specs("today_gemini", load_playbook("club_proactive_v1"), n=60)
        base = run_many(ss, ScriptedBackend())
        again = run_many([branch_of(s, 30, {}, "replay", 1) for s in ss], ScriptedBackend())
        self.assertGreater(sum(a.digest != b.digest for a, b in zip(base, again)), 0)


if __name__ == "__main__":
    unittest.main()
