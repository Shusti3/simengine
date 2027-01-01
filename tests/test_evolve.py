"""Automatic discovery of playbooks: the genome, the proposers, the search."""

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout

from simengine.actors.seller import Playbook, load_playbook
from simengine.cli import main
from simengine.driver import ScriptedBackend
from simengine.evolve import (SEED_PLAYBOOK, Arena, ModelProposer, MutationProposer, canonical, crossover, mutate,
                              search, validate)
from simengine.experiments import Ctx
from simengine.llm.clients import Answer

HAND = load_playbook("club_proactive_v1").data


def _arena(n=40, start=0):
    ctx = Ctx(ScriptedBackend(), n=start + n)
    return Arena(ctx.population()[start:], ctx.world("today_gemini"), ctx.backend, ctx.seed)


class Genome(unittest.TestCase):
    def test_the_shipped_playbooks_and_the_seed_are_valid(self):
        for name in ("club_proactive_v1", "newsletter", "options_first"):
            self.assertEqual(validate(load_playbook(name).data), [], name)
        self.assertEqual(validate(SEED_PLAYBOOK), [])

    def test_the_fence_names_what_is_wrong(self):
        bad = {
            "not an object": [],
            "too deep a discount": {"steps": [{"when": {"once": "a"}, "do": {"do": "approach", "offer": {
                "cells": [{"discount_bp": 9000}]}}}]},
            "a price instead of a discount": {"shelf": {"cells": [{"price": 1}]}},
            "an approach with no limit on how often": {"steps": [{"when": {"member": True},
                                                                  "do": {"do": "approach"}}]},
            "an unknown condition": {"steps": [{"when": {"phase_of_moon": 1, "once": "a"}, "do": {"do": "approach"}}]},
            "an unknown door": {"steps": [{"when": {"once": "a"}, "do": {"do": "approach", "door": "window"}}]},
            "pressure wording": {"shelf": {"pressure": "scarcity", "cells": [{}]}},
            "a made-up claim": {"shelf": {"claims": {"rating": 50}, "cells": [{}]}},
            "too many steps": {"steps": [{"when": {"once": str(i)}, "do": {"do": "approach"}} for i in range(9)]},
            "an unknown action": {"steps": [{"when": {"once": "a"}, "do": {"do": "spam"}}]},
            "a step without a condition": {"steps": [{"do": {"do": "approach"}}]},
        }
        for what, data in bad.items():
            self.assertTrue(validate(data), what)

    def test_every_mutation_of_a_valid_playbook_is_valid_and_runnable(self):
        data, notes = HAND, set()
        for i in range(400):
            data, note = mutate(data, 7, "fuzz", i)
            self.assertEqual(validate(data), [], (i, note, data))
            notes.add(note.split(":")[0].split(" ")[0])
            Playbook(data)                                   # the engine accepts it
        self.assertGreater(len(notes), 6)                    # many kinds of change were drawn

    def test_a_mutation_is_repeatable_and_leaves_the_parent_alone(self):
        before = json.dumps(HAND, sort_keys=True)
        a, note_a = mutate(HAND, 3, "x")
        b, note_b = mutate(HAND, 3, "x")
        self.assertEqual((a, note_a), (b, note_b))
        self.assertEqual(json.dumps(HAND, sort_keys=True), before)
        self.assertNotEqual({canonical(mutate(HAND, 3, "y", i)[0]) for i in range(20)}, {canonical(HAND)})

    def test_a_cross_of_two_valid_playbooks_is_valid(self):
        other = load_playbook("options_first").data
        for i in range(60):
            child, _ = crossover(HAND, other, 5, i)
            self.assertEqual(validate(child), [], child)
            tags = [s["when"].get("once_per_cycle") for s in child["steps"] if "once_per_cycle" in s["when"]]
            self.assertEqual(len(tags), len(set(tags)))

    def test_two_playbooks_that_act_alike_compare_equal(self):
        self.assertEqual(canonical(dict(HAND, name="x", note="y")), canonical(HAND))


class Scoring(unittest.TestCase):
    def test_silence_scores_zero_and_the_score_charges_for_mutes(self):
        arena = _arena(60)
        silent = arena.score({"steps": []})
        self.assertEqual((silent.gain, silent.fitness, silent.approaches, silent.muted), (0, 0, 0, 0))
        self.assertEqual(silent.cell, ("never writes", "no discount"))
        news = arena.score(load_playbook("newsletter").data)
        self.assertGreater(news.muted, 0.2)
        self.assertAlmostEqual(news.fitness, news.gain - arena.mute_cost * news.muted - arena.regret_cost * news.regret)
        self.assertLess(news.fitness, news.gain)
        self.assertGreater(news.approaches, 1.0)         # a weekly message until the agent mutes it

    def test_an_offer_the_owner_regrets_is_charged(self):
        arena = _arena(80)
        plain = {"shelf": {"cells": [{"id": "a", "discount_bp": 500}]}, "steps": []}
        opaque = {"shelf": {"cells": [{"id": "a", "discount_bp": 500, "opaque": True}]}, "steps": []}
        self.assertEqual(arena.score(plain).regret, 0.0)
        self.assertGreater(arena.score(opaque).regret, 0.0)


class Search(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.arena = _arena(40)
        cls.res = search(cls.arena, generations=3, children=5, starts=(SEED_PLAYBOOK, HAND), seed=11)

    def test_the_search_is_repeatable_and_never_loses_ground(self):
        again = search(_arena(40), generations=3, children=5, starts=(SEED_PLAYBOOK, HAND), seed=11)
        self.assertEqual(again.history, self.res.history)
        self.assertEqual(canonical(again.best.playbook), canonical(self.res.best.playbook))
        bests = [h[1] for h in self.res.history]
        self.assertEqual(bests, sorted(bests))
        self.assertGreaterEqual(self.res.best.fitness, max(self.arena.score(SEED_PLAYBOOK).fitness,
                                                           self.arena.score(HAND).fitness))

    def test_every_proposal_is_accounted_for_and_the_archive_is_valid(self):
        r = self.res
        self.assertEqual(r.proposed + 2, r.scored + len(r.rejected) + r.duplicates)
        self.assertEqual(r.proposed, 15)
        for cell, s in r.archive.items():
            self.assertEqual(s.cell, cell)
            self.assertEqual(validate(s.playbook), [])
        self.assertGreaterEqual(len(r.archive), 2)
        self.assertGreater(r.decisions, 1000)

    def test_a_proposal_that_fails_validation_is_never_run(self):
        class Bad:
            def propose(self, parents, count, generation):
                return [({"steps": [{"when": {"member": True}, "do": {"do": "approach"}}]}, "no limit")] * count

        arena = _arena(20)
        calls = []
        real = arena.score
        arena.score = lambda *a, **k: calls.append(1) or real(*a, **k)
        res = search(arena, generations=2, children=3, proposer=Bad(), seed=1)
        self.assertEqual(len(res.rejected), 6)
        self.assertEqual(len(calls), 1)                      # only the starting point
        self.assertIn("limits how often", res.rejected[0][1])
        with self.assertRaises(ValueError):
            search(arena, generations=1, starts=({"steps": [{"do": {}}]},))


class FakeModel:
    def __init__(self, texts, cost=1000):
        self.texts, self.cost, self.requests = list(texts), cost, []

    def complete_many(self, requests, store=None):
        self.requests += requests
        return [Answer(self.texts.pop(0) if self.texts else "", "fake", "end", 100, 100, self.cost) for _ in requests]


class Proposers(unittest.TestCase):
    def setUp(self):
        self.parents = [{"playbook": HAND, "fitness": 300.0, "gain": 320.0, "approaches": 1.5, "muted": 0.05},
                        {"playbook": SEED_PLAYBOOK, "fitness": 100.0, "gain": 120.0, "approaches": 2.0, "muted": 0.1}]

    def test_seeded_mutations_are_repeatable(self):
        a = MutationProposer(5).propose(self.parents, 6, 1)
        b = MutationProposer(5).propose(self.parents, 6, 1)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 6)
        self.assertNotEqual(a, MutationProposer(5).propose(self.parents, 6, 2))

    def test_a_model_is_shown_the_best_and_its_playbooks_are_taken(self):
        good = {"steps": [{"when": {"member": True, "once_per_cycle": "r", "days_to_runout_max": 4},
                           "do": {"do": "approach", "offer": {"cells": [{"discount_bp": 200}]}}}]}
        model = FakeModel(["Here are two ideas:\n```json\n" + json.dumps([good, {"playbook": good}]) + "\n```"])
        prop = ModelProposer(model, seed=3)
        out = prop.propose(self.parents, 4, 1)
        self.assertEqual(len(out), 4)
        self.assertEqual([note for _, note in out[:2]], ["proposed by the model"] * 2)
        self.assertEqual(out[1][0], good)
        self.assertEqual(prop.stats["proposed"], 2)
        self.assertEqual(prop.stats["from_fallback"], 2)
        user = model.requests[0].user
        self.assertIn("added_profit_per_member", user)
        self.assertLess(user.index('"score": 3.0'), user.index('"score": 1.0'))      # best first
        self.assertIn("never a price", model.requests[0].system)

    def test_an_unusable_answer_and_a_spent_cap_fall_back_to_mutations(self):
        model = FakeModel(["I would rather write a poem."], cost=5000)
        prop = ModelProposer(model, cap_nano=4000, seed=3)
        first = prop.propose(self.parents, 3, 1)
        self.assertEqual(len(first), 3)
        self.assertEqual(prop.stats["unusable_answers"], 1)
        second = prop.propose(self.parents, 3, 2)               # the cap is spent: the model is not asked
        self.assertEqual(len(second), 3)
        self.assertEqual(prop.stats["asked"], 1)
        self.assertEqual(len(model.requests), 1)

    def test_a_cap_is_refused_when_the_model_has_no_known_price(self):
        class Unpriced(FakeModel):
            model = "some-model"

            def price(self):
                return None
        with self.assertRaises(ValueError):
            ModelProposer(Unpriced([]), cap_nano=4000)
        ModelProposer(Unpriced([]))                             # no cap asked for: nothing to enforce

    def test_a_model_that_proposes_nonsense_cannot_get_it_run(self):
        junk = [{"steps": [{"when": {}, "do": {"do": "approach", "offer": {"pressure": "countdown", "cells": [{}]}}}]}]
        res = search(_arena(20), generations=1, children=1, proposer=ModelProposer(FakeModel([json.dumps(junk)])),
                     seed=1)
        self.assertEqual(len(res.rejected), 1)
        self.assertEqual(res.scored, 1)


class Command(unittest.TestCase):
    def test_the_command_writes_a_playbook_the_engine_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "found.json")
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = main(["evolve", "--n", "30", "--generations", "2", "--children", "3", "--start",
                             "club_proactive_v1", "--out", out])
            self.assertEqual(code, 0)
            self.assertIn("members the search never saw", buf.getvalue())
            found = load_playbook(out)
            self.assertEqual(validate(found.data), [])
            self.assertEqual(found.name, "found")
        with self.assertRaises(SystemExit):
            main(["evolve", "--proposer", "openrouter:some/model", "--n", "10"])


if __name__ == "__main__":
    unittest.main()
