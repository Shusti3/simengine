"""Every experiment runs, finds what was planted, and the report and command line work."""

import json
import os
import tempfile
import unittest

from simengine.cli import main
from simengine.driver import ScriptedBackend
from simengine.experiments import GROUPS, REGISTRY, Ctx
from simengine.report import build_report, chart_svg
from simengine.report.html import results_hash
from simengine.actors.scripted import PERSONAS
from simengine.actors.seller import load_playbook
from simengine.llm import AnswerStore, MockClient, ModelBackend, PanelBackend
from simengine.runner import life, make_backend, run_experiments

ONE = sorted(k for k, e in REGISTRY.items() if e["group"] == "one decision")
REST = sorted(k for k, e in REGISTRY.items() if e["group"] != "one decision")


class Experiments(unittest.TestCase):
    def test_the_registry_is_complete(self):
        self.assertEqual(len(REGISTRY), 26)
        for e in REGISTRY.values():
            self.assertIn(e["group"], GROUPS)
            self.assertTrue(e["title"] and e["question"])

    def test_one_decision_experiments_read_back_what_was_planted(self):
        ctx = Ctx(ScriptedBackend(), n=600)
        planted = 0
        for key in ONE:
            out = REGISTRY[key]["run"](ctx)
            self.assertTrue(out.tables and out.tables[0].rows, key)
            self.assertGreater(out.decisions, 0)
            for c in out.checks:
                planted += 1
                self.assertTrue(c.ok, f"{key}: {c.name}: {c.detail}")
        self.assertGreaterEqual(planted, 50)

    def test_every_other_experiment_runs_and_its_checks_pass(self):
        ctx = Ctx(ScriptedBackend(), n=150)
        for key in REST:
            out = REGISTRY[key]["run"](ctx)
            self.assertTrue(out.tables and out.tables[0].rows, key)
            self.assertIn(out.label, ("exists_today", "protocol_draft", "does_not_exist"))
            for chart in out.charts:
                self.assertLessEqual(len(chart.series), 3, key)
            for c in out.checks:
                self.assertTrue(c.ok, f"{key}: {c.name}: {c.detail}")

    def test_a_run_is_repeatable_down_to_the_hash(self):
        a = run_experiments(["E2_default", "P1_timing"], n=120)
        b = run_experiments(["E2_default", "P1_timing"], n=120)
        self.assertEqual(results_hash(a["experiments"]), results_hash(b["experiments"]))
        c = run_experiments(["E2_default", "P1_timing"], n=120, seed=99)
        self.assertNotEqual(results_hash(a["experiments"]), results_hash(c["experiments"]))

    def test_the_stand_in_model_path_reports_the_same_numbers_as_the_scripted_path(self):
        a = run_experiments(["E1_cues", "P1_timing"], n=90)
        b = run_experiments(["E1_cues", "P1_timing"], n=90, agent="stand-in")
        self.assertEqual(results_hash(a["experiments"]), results_hash(b["experiments"]))
        self.assertIn("Stand-in", b["meta"]["evidence"])

    def test_every_experiment_runs_on_the_route_real_models_take(self):
        # Two made-up model names, each answered by a stand-in. Households carry the model's name where a
        # scripted run carries a persona's, and nothing planted is known: the route a real run takes.
        store = AnswerStore()
        names = {"fake:a": "calc", "fake:b": "social"}
        panel = PanelBackend({k: ModelBackend(MockClient(personas={k: PERSONAS[v]}, model=k), store)
                              for k, v in names.items()})
        ctx = Ctx(panel, n=60, personas=tuple(names), planted=False)
        for key in sorted(REGISTRY):
            out = REGISTRY[key]["run"](ctx)
            self.assertTrue(out.tables and out.tables[0].rows, key)
            for table in out.tables:
                self.assertFalse(any("planted" in str(c) for c in table.columns), f"{key}: {table.columns}")
        self.assertEqual(sum(b.stats["invalid"] for b in panel.backends.values()), 0)

    def test_a_life_is_printed_for_a_real_model_name(self):
        backend = PanelBackend({"fake:a": ModelBackend(MockClient(personas={"fake:a": PERSONAS["calc"]}),
                                                       AnswerStore())})
        text = life(20270101, 3, "whey_protein", "today_gemini", load_playbook("club_proactive_v1"), backend, 90,
                    personas=("fake:a",))
        self.assertIn("the twin", text)

    def test_real_models_need_a_cap(self):
        with self.assertRaises(ValueError):
            make_backend("openrouter:some/model")

    def test_a_run_that_meets_its_cap_stops_cleanly_and_calls_nothing(self):
        # Offline with an empty store: the first request is refused before anything is sent.
        run = run_experiments(["E2_default", "E1_cues"], n=60, agent="openrouter:some/model", offline=True,
                              price_in=100, price_out=500)
        self.assertEqual(run["experiments"], [])
        self.assertIn("E2_default did not finish", run["meta"]["stopped"])
        self.assertEqual(run["meta"]["backend"]["members"]["openrouter:some/model"]["sent"], 0)
        self.assertIn("stopped early", build_report(run))


class ReportAndCli(unittest.TestCase):
    def test_the_report_holds_every_experiment_and_the_warning(self):
        run = run_experiments(["E1_cues", "P2_doors", "C1_checks"], n=120)
        html = build_report(run)
        for e in run["experiments"]:
            self.assertIn(e["title"], html)
        self.assertIn("not a finding about real shopping agents", html)
        self.assertIn("<svg", html)
        self.assertNotIn("NaN", html)
        self.assertNotIn("http://", html)            # self-contained: nothing is fetched
        again = build_report(json.loads(json.dumps(run, default=str)))
        self.assertEqual(html, again)

    def test_a_chart_takes_at_most_three_series(self):
        pts = [("a", 1.0, 0.5, 1.5), ("b", -2.0, -2.5, -1.5)]
        self.assertIn("<svg", chart_svg({"title": "t", "series": [{"name": "x", "points": pts}]}))
        self.assertIn("<svg", chart_svg({"title": "t", "kind": "lines", "series": [{"name": "x", "points": pts}]}))
        with self.assertRaises(ValueError):
            chart_svg({"title": "t", "series": [{"name": str(i), "points": pts} for i in range(4)]})

    def test_the_command_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main(["list"]), 0)
            self.assertEqual(main(["world", "future_mandate"]), 0)
            self.assertEqual(main(["run", "E2", "C1", "--n", "120", "--out", tmp, "--quiet", "--strict"]), 0)
            self.assertTrue(os.path.getsize(os.path.join(tmp, "report.html")) > 5000)
            out = os.path.join(tmp, "again.html")
            self.assertEqual(main(["report", os.path.join(tmp, "results.json"), "--out", out]), 0)
            with open(out, encoding="utf-8") as a, open(os.path.join(tmp, "report.html"), encoding="utf-8") as b:
                self.assertEqual(a.read(), b.read())
            self.assertEqual(main(["estimate", "E2", "--n", "60"]), 0)
            self.assertEqual(main(["life", "--hid", "3", "--horizon", "90"]), 0)
            store = os.path.join(tmp, "answers.sqlite")
            self.assertEqual(main(["run", "E2", "--n", "60", "--agent", "stand-in", "--store", store, "--out", tmp,
                                   "--quiet"]), 0)
            self.assertTrue(os.path.getsize(store) > 0)


if __name__ == "__main__":
    unittest.main()
