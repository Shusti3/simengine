"""The repository as a whole: the reference page matches the code, and results have not moved."""

import os
import unittest

from simengine import __version__
from simengine.docgen import reference
from simengine.experiments import REGISTRY
from simengine.kernel import DIALS
from simengine.report.html import results_hash
from simengine.runner import run_experiments

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The results hash of a fixed small run with scripted agents. It changes whenever the engine, a persona,
# a world file, a playbook or one of these experiments changes what it computes. When the change is meant:
# run the line below, put the new hash here, and say why in CHANGELOG.md.
#   python -m simengine run E1 E5 P1 F2 C1 --n 120 --quiet
GOLDEN = ("E1_cues", "E5_quote", "P1_timing", "F2_stop", "C1_checks")
GOLDEN_HASH = "e0a95f0d5091c713"


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class Repository(unittest.TestCase):
    def test_results_have_not_moved(self):
        run = run_experiments(list(GOLDEN), n=120)
        self.assertEqual(results_hash(run["experiments"]), GOLDEN_HASH)

    def test_the_reference_page_matches_the_code(self):
        self.assertEqual(read("docs/REFERENCE.md"), reference(),
                         "docs/REFERENCE.md is out of date: run `python -m simengine docs`")

    def test_the_reference_names_every_dial_and_experiment(self):
        text = reference()
        for name in list(DIALS) + list(REGISTRY):
            self.assertIn(f"`{name}`", text)

    def test_the_version_is_the_same_everywhere(self):
        self.assertIn(f'version = "{__version__}"', read("pyproject.toml"))
        self.assertIn(f"## {__version__} ", read("CHANGELOG.md"))

    def test_no_key_is_in_the_tree(self):
        bad = ("sk-ant-", "sk-or-", "api_key =", "BEGIN PRIVATE KEY")
        for folder, _, files in os.walk(ROOT):
            if any(part in folder for part in (".git", "__pycache__", "egg-info", "/out", "/runs", "/build")):
                continue
            for name in files:
                if not name.endswith((".py", ".md", ".json", ".txt", ".toml", ".yml")):
                    continue
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    text = f.read()
                if name == "test_repo.py":
                    continue
                for word in bad:
                    self.assertNotIn(word, text, f"{word!r} in {name}")


if __name__ == "__main__":
    unittest.main()
