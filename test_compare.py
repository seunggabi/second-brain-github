import unittest
from unittest.mock import patch

import brain
import bundle
import compare
import test_models
from test_models import make_model

SENTENCES = (*compare.NOTES, *(query for query, _ in compare.QUERIES))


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


if __name__ == "__main__":
    unittest.main()
