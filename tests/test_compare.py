import hashlib
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import bundle
import compare
from tests import test_models
from tests.test_models import make_model

SENTENCES = (*compare.NOTES, *(query for query, _ in compare.QUERIES))

# A test run in the background ignores SIGINT, and a child process inherits that.
signal.signal(signal.SIGINT, signal.default_int_handler)


class CompareTest(test_models.ModelTest):
    # The bundle tests run in test_models.
    test_export_import_and_vector_search_without_a_network = None
    test_a_damaged_bundle_says_what_to_do_and_installs_nothing = None

    def test_two_models_side_by_side(self):
        other = make_model(self.folder / "wide", 16, sentences=SENTENCES)
        report = compare.compare(str(self.model), str(other))["results"]
        self.assertEqual([r["dimensions"] for r in report], [8, 16])
        self.assertEqual([r["license"] for r in report], ["apache-2.0", "unknown: no model card in the folder"])
        with self.assertRaisesRegex(ValueError, "model.safetensors"):
            compare.compare(str(self.model), str(self.folder))

    def test_stopping_a_comparison_leaves_the_search_as_it_was(self):
        bundle.install(self.seed_bundle())
        active = brain.embedding_model()
        def stopped(model):
            # The search answers while the comparison runs.
            brain.remember("car tyre")
            self.assertEqual(len(brain.search_memories("tyre", mode="hybrid")), 1)
            raise KeyboardInterrupt

        with patch.object(compare, "evaluate", stopped), self.assertRaises(KeyboardInterrupt):
            compare.compare("active", str(self.model))
        self.assertIs(brain.embedding_model(), active)
        brain.remember("car engine oil")
        self.assertEqual(len(brain.search_memories("car", mode="hybrid")), 2)

    def test_an_interrupted_comparison_changes_nothing(self):
        def state():
            return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.folder.rglob("*") if p.is_file()}
        code = """
import sys, time, cli, compare
def slow(model):
    print("comparing", flush=True)
    while True:
        time.sleep(0.05)
compare.evaluate = slow
sys.exit(cli.main(["compare_models", sys.argv[1], sys.argv[1]]))
"""
        before = state()
        process = subprocess.Popen([sys.executable, "-c", code, str(self.model)], cwd=Path(compare.__file__).parent,
                                   stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline(), "comparing\n")
        process.send_signal(signal.SIGINT)
        self.assertEqual(process.wait(30), 130)
        self.assertEqual(state(), before)


if __name__ == "__main__":
    unittest.main()
