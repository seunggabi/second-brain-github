import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import numpy as np

import brain
import memo
from test_brain import RepositoryTest


class StubModel:
    tokenizer = None

    def __init__(self):
        self.seen = []

    def encode(self, texts):
        self.seen += texts
        return np.array([[len(t), t.count("a") + 1, 1] for t in texts], dtype=np.float32)


class MemoTest(RepositoryTest):
    def setUp(self):
        super().setUp()
        self.model = StubModel()
        for item in (patch.object(brain, "embedding_model", lambda: self.model),
                     patch.object(brain, "prepare", lambda text, tokenizer: text),
                     patch.object(brain, "model_state", return_value="ready")):
            item.start()
            self.addCleanup(item.stop)

    def search(self, query="q"):
        self.model.seen.clear()
        return brain.search_memories(query, mode="semantic", limit=100)

    def test_only_new_or_changed_notes_are_computed(self):
        a = brain.save_memory("alpha")["id"]
        brain.save_memory("banana bread")
        first = self.search()
        self.assertEqual(sorted(self.model.seen), ["alpha", "banana bread", "q"])
        self.assertEqual(self.search(), first)
        self.assertEqual(self.model.seen, ["q"])
        brain.update(a, "a changed note")
        brain.save_memory("cat")
        found = self.search()
        self.assertEqual(sorted(self.model.seen), ["a changed note", "cat", "q"])
        self.model = StubModel()
        self.assertEqual(self.search(), found)
        self.assertEqual(len(self.model.seen), 4)

    def test_gone_text_does_not_linger(self):
        a, b = (brain.save_memory(t)["id"] for t in ("alpha", "beta"))
        brain.save_memory("gamma")
        self.search()
        brain.forget(a)
        brain.delete_memory(b)
        brain.list_recent()
        self.assertEqual(set(memo._vectors), {memo.key("gamma")})

    def test_a_narrow_search_keeps_other_notes(self):
        brain.save_memory("alpha", "one")
        brain.save_memory("beta", "two")
        self.search()
        brain.search_memories("q", project="one", mode="semantic")
        self.search()
        self.assertEqual(self.model.seen, ["q"])

    def test_failed_computation_stores_nothing(self):
        brain.save_memory("alpha")
        with patch.object(self.model, "encode", side_effect=RuntimeError("broken")):
            with self.assertRaises(RuntimeError):
                brain.rank([dict(text="alpha", project="a")], "q", "", "semantic")
        self.assertEqual(memo._vectors, {})

    def test_parallel_searches_agree(self):
        rows = [dict(text="a" * i, project="a") for i in range(1, 200)]
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda _: brain.rank(rows, "q", "", "semantic"), range(32)))
        self.assertTrue(all(r == results[0] for r in results))


if __name__ == "__main__":
    unittest.main()
