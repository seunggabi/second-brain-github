"""With local_copy off no text of a note and no vector of it is in the cache folder, whatever happens in between."""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

import brain
import care
import local_copy
import memo
import operations
import preferences
import store
from tests.test_history import HistoryCase

WORD = "zephyr"


class LocalCopyTest(HistoryCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(local_copy.HELD.clear)
        self.key = brain.remember(f"{WORD} note", "p")["id"]
        self.copy = store.cache_path(store.repository())

    def holding(self):
        """Return the files that hold text of a note or vectors, also temporary ones."""
        return sorted(p.name for p in self.copy.parent.rglob("*") if p.is_file() and (WORD.encode() in p.read_bytes() or p.suffix == ".vectors"))

    def off(self):
        return preferences.change("local_copy", False, apply=True)

    def vectors(self):
        place = memo.file("rule")
        if place:
            memo.write(place, "rule", {memo.key("x"): b"1234"})

    def test_turning_it_off_deletes_what_is_there_after_a_preview(self):
        self.vectors()
        operation = brain.operations.Operation("one", "append", {})
        operation.tries = {}
        operation.write(dict(texts=[WORD], data=None))
        self.assertEqual(len(self.holding()), 3)
        self.assertFalse(preferences.change("local_copy", False)["applied"])
        self.assertEqual(len(self.holding()), 3)
        self.assertTrue(self.off()["applied"])
        self.assertEqual(self.holding(), [])

    def test_nothing_comes_back_and_everything_works(self):
        self.off()
        for _ in range(2):
            brain.append(self.key, f"{WORD} more")
            self.assertEqual(brain.recall(WORD)["results"][0]["id"], self.key)
        self.vectors()
        token = operations.CURRENT.set(operation := operations.Operation("one", "append", {}))
        try:
            brain.append(self.key, "again")
        finally:
            operations.CURRENT.reset(token)
        operation.finish(dict(texts=[WORD], data=None))
        with self.assertRaises(operations.Repeated):
            operations.Operation("one", "append", {}).earlier()
        care.check_cache(repair=True)
        self.assertEqual(self.holding(), [])
        # A second read of the same state asks GitHub for no note again.
        with patch.object(store, "fetch_blobs", side_effect=AssertionError):
            store.load()
        # Another process starts from nothing.
        local_copy.HELD.clear()
        self.assertIn(self.key, store.load().entries)

    def test_an_interrupted_read_goes_on_from_memory(self):
        self.off()
        store.load()
        brain.remember("another", "p")
        row = store.load().entries[self.key]
        path = store.entry_path(self.key)
        self.github.files[path] = store.dump(dict(row, text=f"{WORD} elsewhere"))
        self.github.commits += 1

        def stopped(repo, sizes, found=None):
            found[store.blob_sha(self.github.files[path])] = self.github.files[path]
            raise KeyboardInterrupt
        with patch.object(store, "fetch_blobs", stopped), self.assertRaises(KeyboardInterrupt):
            store.load()
        self.assertEqual(self.holding(), [])
        with patch.object(store, "fetch_blobs", side_effect=lambda repo, sizes, found: self.assertEqual(sizes, {})):
            self.assertEqual(store.load().entries[self.key]["text"], f"{WORD} elsewhere")

    def test_a_copy_that_was_being_written_goes_too(self):
        real = store.write_file

        def late(path, data):
            real(path, data)
            # Another window turns it off in this moment, and its deletion has passed already.
            local_copy.file().parent.mkdir(parents=True, exist_ok=True)
            local_copy.file().write_text('{"on": false}')
        cached = store.read_cache(store.repository())
        with patch.object(store, "write_file", late):
            store.write_cache(store.repository(), cached["head"], cached["blobs"])
        self.assertFalse(self.copy.exists())

    def test_a_damaged_choice_writes_nothing(self):
        self.off()
        local_copy.file().write_text("{")
        brain.append(self.key, "more")
        self.assertEqual(self.holding(), [])
        self.assertTrue({s["name"]: s for s in preferences.listed()}["local_copy"]["problem"])

    def test_the_last_copy_of_a_lost_repository_stays(self):
        with patch.object(store, "repository_info", side_effect=store.NotFound("gone")), self.assertRaises(ValueError):
            self.off()
        self.assertTrue(self.copy.exists())
        self.assertTrue(local_copy.on())

    def test_unset_is_as_before(self):
        self.assertIs(local_copy.chosen(), True)
        self.assertIn(self.copy.name, self.holding())
        self.assertEqual(local_copy.HELD, {})


if __name__ == "__main__":
    unittest.main()
